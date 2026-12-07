"""REQ-47 gaps: /api/chart/{symbol}/{period}[?category=] for every category.

A symbol is resolved through the instruments table (never by appending .IS). Daily-or-
longer periods come from price_history only; intraday periods call Yahoo through a short
in-process cache and exist for equities and commodities only. Gold is close-only.
"""
import asyncio
import secrets
from datetime import date, timedelta
from decimal import Decimal

import pytest
from starlette.testclient import TestClient

import data_sources.global_market as global_market
import data_sources.turkish_market as turkish_market
from database import AsyncSessionLocal
from main import app
from models import Instrument, PriceHistory
from services import chart_service

client = TestClient(app)
LAST_DAY = date(2026, 12, 4)
KINDS = {
    "bist100": ("BIST", "equity", "share", "TRY"), "sp500": ("US", "equity", "share", "USD"),
    "commodity": ("CMDTY", "commodity", "unit", "USD"), "crypto": ("CRYPTO", "crypto", "coin", "USDT"),
    "gold_tr": ("TR_GOLD", "gold", "gram", "TRY"),
}


@pytest.fixture(autouse=True)
def no_upstream(monkeypatch):
    """Any Yahoo call fails the test unless a test replaces it on purpose."""
    def refuse(*args, **kwargs):
        raise AssertionError("unexpected upstream call")

    for module, name in ((turkish_market, "_fetch_yahoo_chart"), (global_market, "_fetch_yahoo_chart_global"),
                         (turkish_market, "fetch_bist_history"), (global_market, "fetch_global_history")):
        monkeypatch.setattr(module, name, refuse)
    chart_service._intraday_cache.clear()
    yield
    chart_service._intraday_cache.clear()


def _add(*objects):
    async def run():
        async with AsyncSessionLocal() as session:
            session.add_all(objects)
            await session.commit()
            return [o.id for o in objects]

    return asyncio.run(run())


def _instrument(category, symbol=None, provider=None):
    symbol = symbol or f"C{secrets.token_hex(3).upper()}"
    exchange, asset_class, unit, currency = KINDS[category]
    provider = provider or {"bist100": f"{symbol}.IS", "crypto": f"{symbol}USDT",
                            "gold_tr": symbol.lower()}.get(category, symbol)
    instrument_id = _add(Instrument(symbol=symbol, exchange=exchange, provider_symbol=provider, currency=currency,
                                    asset_class=asset_class, category=category, quantity_unit=unit, name=symbol))[0]
    return symbol, instrument_id


def _history(instrument_id, days, close_only=False, currency="USD"):
    rows = []
    for back in range(days):
        day = LAST_DAY - timedelta(days=back)
        close = Decimal("100.5") + back
        extra = {} if close_only else {"open": close - 1, "high": close + 1, "low": close - 2,
                                       "volume": Decimal("1234.5")}
        rows.append(PriceHistory(instrument_id=instrument_id, date=day, close=close, currency=currency,
                                 source="test", **extra))
    _add(*rows)


@pytest.mark.parametrize("category", ["bist100", "sp500", "commodity", "crypto"])
def test_daily_periods_come_from_price_history_for_every_category(category):
    symbol, instrument_id = _instrument(category)
    _history(instrument_id, 40)

    response = client.get(f"/api/chart/{symbol}/1mo", params={"category": category})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["symbol"], body["category"], body["source"], body["interval"], body["close_only"]) == (
        symbol, category, "price_history", "1d", False)
    assert body["history"][-1] == {"time": "2026-12-04", "open": 99.5, "high": 101.5, "low": 98.5,
                                   "close": 100.5, "volume": 1234.5}
    assert body["history"][0]["time"] == (LAST_DAY - timedelta(days=31)).isoformat()
    assert body["as_of"] == "2026-12-04"


def test_without_category_a_known_symbol_is_resolved_not_suffixed():
    symbol, instrument_id = _instrument("sp500")
    _history(instrument_id, 10)
    assert client.get(f"/api/chart/{symbol}/1wk").json()["category"] == "sp500"


def test_the_provider_symbol_resolves_too():
    symbol, instrument_id = _instrument("bist100")
    _history(instrument_id, 5, currency="TRY")
    assert client.get(f"/api/chart/{symbol}.IS/1y").json()["symbol"] == symbol


def test_gold_is_close_only():
    symbol, instrument_id = _instrument("gold_tr")
    _history(instrument_id, 10, close_only=True, currency="TRY")
    body = client.get(f"/api/chart/{symbol}/1y", params={"category": "gold_tr"}).json()
    assert body["close_only"] is True
    assert body["history"][-1] == {"time": "2026-12-04", "open": None, "high": None, "low": None,
                                   "close": 100.5, "volume": None}


def test_a_symbol_in_two_categories_needs_category():
    symbol = f"G{secrets.token_hex(3).upper()}"
    _, coin_id = _instrument("crypto", symbol)
    _, gold_id = _instrument("gold_tr", symbol)
    _history(coin_id, 3)
    _history(gold_id, 3, close_only=True, currency="TRY")

    response = client.get(f"/api/chart/{symbol}/1mo")
    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "ambiguous_symbol", "categories": ["crypto", "gold_tr"]}
    assert client.get(f"/api/chart/{symbol}/1mo", params={"category": "gold_tr"}).json()["close_only"] is True


def test_bad_category_400_unknown_in_category_404_nothing_stored_404():
    symbol, _ = _instrument("sp500")
    assert client.get(f"/api/chart/{symbol}/1mo", params={"category": "nasdaq"}).status_code == 400
    assert client.get(f"/api/chart/{symbol}/1mo", params={"category": "crypto"}).status_code == 404
    assert client.get(f"/api/chart/{symbol}/1mo", params={"category": "sp500"}).status_code == 404   # no history


@pytest.mark.parametrize("category", ["crypto", "gold_tr"])
def test_intraday_for_crypto_and_gold_is_422(category):
    symbol, _ = _instrument(category)
    response = client.get(f"/api/chart/{symbol}/1d", params={"category": category})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "intraday_not_available", "category": category}


def test_intraday_calls_yahoo_once_per_cache_window_with_the_provider_symbol(monkeypatch):
    symbol, _ = _instrument("bist100")
    calls = []

    def fake(provider_symbol, yahoo_range, interval):
        calls.append((provider_symbol, yahoo_range, interval))
        return [{"time": "2026-12-04 14:45", "open": 1.0, "high": 1.2, "low": 0.9, "close": 1.1, "volume": 10}]

    monkeypatch.setattr(turkish_market, "_fetch_yahoo_chart", fake)
    first = client.get(f"/api/chart/{symbol}/1d", params={"category": "bist100"}).json()
    second = client.get(f"/api/chart/{symbol}/1d", params={"category": "bist100"}).json()

    assert first == second and calls == [(f"{symbol}.IS", "5d", "15m")]
    assert (first["source"], first["interval"], first["as_of"]) == ("yahoo", "15m", "2026-12-04 14:45")


def test_a_failed_intraday_fetch_is_404_and_not_cached(monkeypatch):
    symbol, _ = _instrument("sp500")
    calls = []
    monkeypatch.setattr(global_market, "_fetch_yahoo_chart_global", lambda *a: calls.append(a))
    assert client.get(f"/api/chart/{symbol}/5d").status_code == 404
    assert client.get(f"/api/chart/{symbol}/5d").status_code == 404
    assert len(calls) == 2
