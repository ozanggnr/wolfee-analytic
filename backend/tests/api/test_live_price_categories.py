"""REQ-47 gaps: /api/live-price, /api/history and /api/ai/analyze by category.

A symbol is resolved through the instruments table (never by appending .IS). Live price
returns the §8.1 market item: equities and commodities use the stored quote while fresh,
else one live Yahoo fetch through a short cache; crypto and gold use stored quotes only.
"""
import asyncio
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from starlette.testclient import TestClient

import main
from database import AsyncSessionLocal
from models import GoldPriceSnapshot, Instrument, PriceHistory, StockData
from services import ai_insight_service, live_quote_service

client = TestClient(main.app)
FRESH = {"realtime", "delayed", "end_of_day"}
KINDS = {
    "bist100": ("BIST", "equity", "share", "TRY"), "sp500": ("US", "equity", "share", "USD"),
    "commodity": ("CMDTY", "commodity", "unit", "USD"), "crypto": ("CRYPTO", "crypto", "coin", "USDT"),
    "gold_tr": ("TR_GOLD", "gold", "gram", "TRY"),
}
MARKET_TYPE = {"bist100": "BIST", "sp500": "GLOBAL", "commodity": "COMMODITY", "crypto": "CRYPTO"}


class Calls(list):
    """Recorded calls, with the fake and the background store calls attached."""


@pytest.fixture(autouse=True)
def fetches(monkeypatch):
    """Counts live fetches; answers with a quote unless a test sets ``fetches.fake.answer = None``."""
    calls = Calls()

    def fake(provider_symbol, is_commodity):
        calls.append((provider_symbol, is_commodity))
        return fake.answer

    fake.answer = {"price": 12.5, "change_pct": 1.5, "currency": "USD", "volume": 100, "rsi": 70.0,
                   "ma_20": 11.0, "prediction": "Bullish"}
    calls.fake = fake
    monkeypatch.setattr(live_quote_service, "_default_fetch", fake)
    stored = []
    monkeypatch.setattr(main, "_store_live_quote", lambda sym, data: stored.append(sym))
    calls.stored = stored
    live_quote_service._live_cache.clear()
    yield calls
    live_quote_service._live_cache.clear()


def _add(*objects):
    async def run():
        async with AsyncSessionLocal() as session:
            session.add_all(objects)
            await session.commit()
            return [o.id for o in objects]

    return asyncio.run(run())


def _instrument(category, symbol=None, provider=None):
    symbol = symbol or f"L{secrets.token_hex(3).upper()}"
    exchange, asset_class, unit, currency = KINDS[category]
    provider = provider or {"bist100": f"{symbol}.IS", "crypto": f"{symbol}USDT",
                            "gold_tr": symbol.lower()}.get(category, symbol)
    instrument_id = _add(Instrument(symbol=symbol, exchange=exchange, provider_symbol=provider, currency=currency,
                                    asset_class=asset_class, category=category, quantity_unit=unit, name=symbol))[0]
    return symbol, provider, instrument_id


def _quote(category, stored_symbol, age, **extra):
    updated = datetime.now(timezone.utc) - age
    _add(StockData(symbol=stored_symbol, name=stored_symbol, price=10.0, change_pct=0.5,
                   currency=KINDS[category][3], market_type=MARKET_TYPE[category],
                   updated_at=updated.replace(tzinfo=None), **extra))
    return updated


# ------------------------------------------------------------------ /api/live-price
def test_a_fresh_stored_sp500_quote_is_served_without_a_fetch(fetches):
    symbol, provider, _ = _instrument("sp500")
    updated = _quote("sp500", provider, timedelta(minutes=5))

    body = client.get(f"/api/live-price/{symbol}", params={"category": "sp500"}).json()

    assert (body["symbol"], body["category"], Decimal(body["price"]), body["source"]) == (
        symbol, "sp500", Decimal("10"), "yfinance")
    assert body["as_of"] == updated.isoformat() and body["freshness"] in FRESH
    assert fetches == [] and fetches.stored == []


def test_a_bist_quote_stored_under_the_provider_symbol_is_found(fetches):
    symbol, provider, _ = _instrument("bist100")
    _quote("bist100", provider, timedelta(minutes=5))
    assert Decimal(client.get(f"/api/live-price/{symbol}").json()["price"]) == Decimal("10")
    assert fetches == []


def test_a_stale_quote_is_fetched_once_per_cache_window(fetches):
    token = secrets.token_hex(3).upper()   # a class-share symbol: BRK.B is fetched as BRK-B
    symbol, provider, _ = _instrument("sp500", f"K{token}.B", provider=f"K{token}-B")
    _quote("sp500", provider, timedelta(days=10))

    first = client.get(f"/api/live-price/{symbol}").json()
    second = client.get(f"/api/live-price/{symbol}").json()

    assert fetches == [(provider, False)] and first == second
    assert (Decimal(first["price"]), first["freshness"], first["source"]) == (Decimal("12.5"), "delayed", "yfinance")
    assert first["as_of"] is not None
    # no single-day estimates as indicators (D4)
    assert (first["equity"]["rsi"], first["equity"]["ma_20"], first["equity"]["prediction"]) == (None, None, None)
    assert fetches.stored == [provider, provider]


def test_a_commodity_without_a_quote_is_fetched_as_a_commodity(fetches):
    symbol, provider, _ = _instrument("commodity", f"Z{secrets.token_hex(2).upper()}=F")
    assert client.get(f"/api/live-price/{symbol}", params={"category": "commodity"}).status_code == 200
    assert fetches == [(provider, True)]


def test_nothing_stored_and_no_live_quote_is_200_with_nulls(fetches):
    fetches.fake.answer = None
    symbol, _, _ = _instrument("sp500")
    body = client.get(f"/api/live-price/{symbol}").json()
    assert (body["price"], body["as_of"], body["freshness"]) == (None, None, "stale")


def test_crypto_uses_the_stored_binance_quote_only(fetches):
    symbol, provider, _ = _instrument("crypto")
    _quote("crypto", provider, timedelta(minutes=1),
           extra_data={"source": "binance", "as_of": datetime.now(timezone.utc).isoformat(),
                       "price": "0.000012345678", "price_usdt": "0.000012345678"})
    body = client.get(f"/api/live-price/{symbol}", params={"category": "crypto"}).json()
    assert (body["crypto"]["price_usdt"], body["freshness"]) == ("0.000012345678", "realtime")
    assert fetches == []


def test_gold_uses_the_stored_buy_and_sell_quote(fetches):
    symbol, _, instrument_id = _instrument("gold_tr")
    _add(GoldPriceSnapshot(instrument_id=instrument_id, date=date.today(), buying_price=Decimal("3500.5"),
                           selling_price=Decimal("3510.25"), currency="TRY", source="bigpara",
                           captured_at=datetime.now(timezone.utc)))
    body = client.get(f"/api/live-price/{symbol}", params={"category": "gold_tr"}).json()
    assert (Decimal(body["gold"]["buy"]), Decimal(body["gold"]["sell"])) == (Decimal("3500.5"), Decimal("3510.25"))
    assert body["as_of"] is not None and body["freshness"] in FRESH | {"stale"}
    assert fetches == []


def test_ambiguous_409_bad_category_400_unknown_in_category_404():
    symbol = f"G{secrets.token_hex(3).upper()}"
    _instrument("crypto", symbol)
    _instrument("gold_tr", symbol)
    response = client.get(f"/api/live-price/{symbol}")
    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "ambiguous_symbol", "categories": ["crypto", "gold_tr"]}
    assert client.get(f"/api/live-price/{symbol}", params={"category": "nasdaq"}).status_code == 400
    assert client.get(f"/api/live-price/{symbol}", params={"category": "sp500"}).status_code == 404


def test_an_unknown_symbol_keeps_the_legacy_bist_guess(monkeypatch, fetches):
    calls = []
    monkeypatch.setattr(main, "analyze_stock", lambda symbol, *args, **kwargs: calls.append(symbol) or
                        {"symbol": symbol, "price": 3.0})
    assert client.get("/api/live-price/NOTINTABLE").json()["price"] == 3.0
    assert calls == ["NOTINTABLE.IS"] and fetches.stored == ["NOTINTABLE.IS"]


# ------------------------------------------------------------------ /api/history
def test_history_of_a_known_symbol_comes_from_price_history():
    symbol, _, instrument_id = _instrument("sp500")
    _add(PriceHistory(instrument_id=instrument_id, date=date(2026, 12, 4), close=Decimal("5"), currency="USD",
                      source="test"))
    body = client.get(f"/api/history/{symbol}", params={"period": "1y"}).json()
    assert (body["symbol"], body["name"], body["source"], body["history"][0]["close"]) == (
        symbol, symbol, "price_history", 5.0)


# ------------------------------------------------------------------ /api/ai/analyze
@pytest.fixture
def described(monkeypatch):
    calls = []

    async def fake(symbol, stock_data, inputs_as_of):
        calls.append((symbol, stock_data.get("price")))
        return {"symbol": symbol}

    monkeypatch.setattr(ai_insight_service, "stock_response", fake)
    return calls


def test_ai_analyze_uses_the_stored_quote_of_the_resolved_instrument(described, fetches):
    symbol, provider, _ = _instrument("bist100")
    _quote("bist100", provider, timedelta(minutes=5))
    assert client.get(f"/api/ai/analyze/{symbol}").status_code == 200
    assert described == [(symbol, 10.0)] and fetches == []


def test_ai_analyze_without_a_stored_quote_fetches_through_the_cache(described, fetches):
    symbol, provider, _ = _instrument("sp500")
    client.get(f"/api/ai/analyze/{symbol}")
    client.get(f"/api/ai/analyze/{symbol}")
    assert described == [(symbol, 12.5), (symbol, 12.5)] and fetches == [(provider, False)]


@pytest.mark.parametrize("category", ["crypto", "gold_tr"])
def test_ai_analyze_of_crypto_or_gold_is_422(described, category):
    symbol, _, _ = _instrument(category)
    response = client.get(f"/api/ai/analyze/{symbol}", params={"category": category})
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "analysis_not_available", "category": category}
    assert described == []
