"""REQ-45: GET /api/ai/lens/{symbol}?lens= (API_CONTRACT §8.2).

The route resolves the instrument, runs Agent 3's compute_lens + lens_response in a
thread, caches one body per (instrument, lens) until the next daily close is stored,
and rate-limits generations per user. The model is replaced by a counting fake.
"""
import asyncio
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from starlette.testclient import TestClient

import workers
from database import AsyncSessionLocal
from main import app
from models import Instrument, PriceHistory
from services import ai_insight_service, lens_service

client = TestClient(app)
LAST_DAY = date(2026, 12, 4)


@pytest.fixture(autouse=True)
def model(monkeypatch):
    calls = []

    def fake_generate(prompt, **kwargs):
        calls.append(prompt)
        return None   # no usable answer: the rule-based template is served

    monkeypatch.setattr(ai_insight_service, "generate_text", fake_generate)
    lens_service.lens_rate_limiter.requests.clear()
    yield calls
    lens_service.lens_rate_limiter.requests.clear()


@pytest.fixture
def computed(monkeypatch):
    """Counts lens computations (cache misses)."""
    calls = []
    real = lens_service._generate

    def counting(*args, **kwargs):
        calls.append(args[0])
        return real(*args, **kwargs)

    monkeypatch.setattr(lens_service, "_generate", counting)
    return calls


def _add(*objects):
    async def run():
        async with AsyncSessionLocal() as session:
            session.add_all(objects)
            await session.commit()
            return [o.id for o in objects]

    return asyncio.run(run())


def _instrument(category, symbol=None, *, currency="USD", active=True):
    symbol = symbol or f"L{secrets.token_hex(3).upper()}"
    exchange, asset_class, unit = {
        "bist100": ("BIST", "equity", "share"), "sp500": ("US", "equity", "share"),
        "commodity": ("CMDTY", "commodity", "unit"), "crypto": ("CRYPTO", "crypto", "coin"),
        "gold_tr": ("TR_GOLD", "gold", "gram")}[category]
    provider = {"crypto": f"{symbol}USDT", "gold_tr": symbol.lower()}.get(category, symbol)
    instrument_id = _add(Instrument(symbol=symbol, exchange=exchange, provider_symbol=provider, currency=currency,
                                    asset_class=asset_class, category=category, quantity_unit=unit,
                                    is_active=active, name=symbol))[0]
    return symbol, instrument_id


def _history(instrument_id, sessions, last=LAST_DAY, close_only=False):
    days, day = [], last
    while len(days) < sessions:
        if day.weekday() < 5:
            days.insert(0, day)
        day -= timedelta(days=1)
    rows = []
    for index, d in enumerate(days):
        close = Decimal(100) + Decimal(index) / 4
        extra = {} if close_only else {"open": close - 1, "high": close + 1, "low": close - 2,
                                       "volume": Decimal(1000 + index)}
        rows.append(PriceHistory(instrument_id=instrument_id, date=d, close=close, currency="USD", source="test",
                                 **extra))
    _add(*rows)


def _get(symbol, **params):
    return client.get(f"/api/ai/lens/{symbol}", params=params)


@pytest.mark.parametrize("params", [{}, {"lens": "graham-value"}, {"lens": "darvas-box", "category": "nasdaq"}])
def test_bad_lens_or_category_is_400(params):
    symbol, _ = _instrument("sp500")
    assert _get(symbol, **params).status_code == 400


def test_bad_symbol_is_400_and_unknown_symbol_404():
    assert _get("BAD$SYM", lens="darvas-box").status_code == 400
    assert _get("NOSUCHLENSSYM", lens="darvas-box").status_code == 404


def test_symbol_in_two_categories_needs_category_409():
    symbol = f"L{secrets.token_hex(3).upper()}"
    _instrument("crypto", symbol, currency="USDT")
    _instrument("gold_tr", symbol, currency="TRY")
    response = _get(symbol, lens="seykota-systematic-trend")
    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "ambiguous_symbol", "categories": ["crypto", "gold_tr"]}
    response = _get(symbol, lens="seykota-systematic-trend", category="gold_tr")
    assert response.status_code == 200 and response.json()["category"] == "gold_tr"


def test_lens_not_applicable_is_422():
    symbol, _ = _instrument("crypto", currency="USDT")
    response = _get(symbol, lens="darvas-box")
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "lens_not_applicable", "lens": "darvas-box", "category": "crypto"}


def test_without_history_the_template_says_insufficient_data_and_no_model_call(model):
    symbol, _ = _instrument("sp500")
    body = _get(symbol, lens="darvas-box").json()
    assert (body["symbol"], body["category"], body["lens"], body["stance"]) == (
        symbol, "sp500", "darvas-box", "insufficient_data")
    assert (body["generated_by"], body["is_fallback"]) == ("template", True)
    assert body["disclaimer"] and model == []


def _gold_turtle():
    symbol, instrument_id = _instrument("gold_tr", currency="TRY")
    _history(instrument_id, 300, close_only=True)
    response = _get(symbol, lens="turtle-trading")
    assert response.status_code == 200   # §8.3: 200, not 422, so the UI can say why
    return response.json()


def test_turtle_on_gold_is_200_and_insufficient_data():
    assert _gold_turtle()["stance"] == "insufficient_data"


@pytest.mark.xfail(strict=True, reason="REQ-48 (Agent 3): the gold + Turtle wording is not implemented yet")
def test_turtle_on_gold_says_it_is_never_available():
    assert _gold_turtle()["stance_label"] == "Not available for this asset: needs daily highs and lows"


def test_cached_until_the_next_daily_close(computed, model):
    symbol, instrument_id = _instrument("sp500")
    _history(instrument_id, 260)
    first = _get(symbol, lens="seykota-systematic-trend").json()
    second = _get(symbol, lens="seykota-systematic-trend").json()
    assert first == second and len(computed) == 1 and len(model) == 1
    assert first["stance"] != "insufficient_data" and first["inputs_as_of"].startswith(LAST_DAY.isoformat())

    _add(PriceHistory(instrument_id=instrument_id, date=LAST_DAY + timedelta(days=3), close=Decimal("170"),
                      open=Decimal("169"), high=Decimal("171"), low=Decimal("168"), volume=Decimal("5000"),
                      currency="USD", source="test"))
    third = _get(symbol, lens="seykota-systematic-trend").json()
    assert len(computed) == 2
    assert third["inputs_as_of"].startswith((LAST_DAY + timedelta(days=3)).isoformat())
    assert _get(symbol, lens="darvas-box").status_code == 200 and len(computed) == 3   # per lens


def test_generations_are_rate_limited_per_user_but_cached_answers_are_not(monkeypatch, make_user):
    monkeypatch.setattr(lens_service.lens_rate_limiter, "max_requests", 1)
    user, other = make_user(), make_user()
    first, _ = _instrument("sp500")
    second, _ = _instrument("sp500")

    assert user.get(f"/api/ai/lens/{first}?lens=darvas-box").status_code == 200
    assert user.get(f"/api/ai/lens/{first}?lens=darvas-box").status_code == 200   # cached
    limited = user.get(f"/api/ai/lens/{second}?lens=darvas-box")
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) >= 1
    assert other.get(f"/api/ai/lens/{second}?lens=darvas-box").status_code == 200


def test_concurrent_first_requests_generate_once(computed):
    symbol, _ = _instrument("sp500")

    async def both():
        return await asyncio.gather(*(lens_service.lens_view(
            AsyncSessionLocal, workers._DB_WRITE_LOCK, symbol=symbol, lens="minervini-vcp", category=None,
            client_key=f"test:{n}") for n in range(3)))

    bodies = asyncio.run(both())
    assert len(computed) == 1 and bodies[0] == bodies[1] == bodies[2]


def test_seykota_insight_type_fits_the_column():
    assert all(len(value) <= 20 for value in lens_service.INSIGHT_TYPES.values())


@pytest.mark.xfail(strict=True, reason="Agent 3: ai.lenses symbol check rejects '=' in commodity symbols (GC=F)")
def test_a_commodity_lens_answers():
    symbol, instrument_id = _instrument("commodity", f"Z{secrets.token_hex(2).upper()}=F")
    _history(instrument_id, 260)
    assert _get(symbol, lens="seykota-systematic-trend").status_code == 200
