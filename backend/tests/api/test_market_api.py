"""REQ-44: GET /api/v1/market and /api/v1/market/categories (API_CONTRACT §8.1, D10).

The database is shared with other API tests, so each test searches for its own
random symbols and only asserts about them.
"""
import asyncio
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from starlette.testclient import TestClient

from database import AsyncSessionLocal
from main import app
from models import GoldPriceSnapshot, Instrument, StockData
from services import market_service

client = TestClient(app)
NOW_NAIVE = datetime.now(timezone.utc).replace(tzinfo=None)


def _prefix() -> str:
    return f"QM{secrets.token_hex(3).upper()}"


def _add(*objects):
    async def run():
        async with AsyncSessionLocal() as session:
            session.add_all(objects)
            await session.commit()
            return [o.id for o in objects]

    return asyncio.run(run())


def _instrument(symbol, category, *, active=True, name=None, currency="USD", unit=None, provider=None):
    exchange, asset_class, default_unit = {
        "bist100": ("BIST", "equity", "share"), "sp500": ("US", "equity", "share"),
        "commodity": ("CMDTY", "commodity", "unit"), "crypto": ("CRYPTO", "crypto", "coin"),
        "gold_tr": ("TR_GOLD", "gold", "piece")}[category]
    return Instrument(symbol=symbol, exchange=exchange, provider_symbol=provider or symbol, currency=currency,
                      asset_class=asset_class, is_active=active, category=category,
                      quantity_unit=unit or default_unit, name=name or f"Test {symbol}")


def _search(q, **params):
    response = client.get("/api/v1/market", params={"q": q, **params})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("params", [
    {}, {"category": "nasdaq"}, {"category": "sp500", "sort": "price"}, {"category": "sp500", "limit": "0"},
    {"category": "sp500", "limit": "201"}, {"category": "sp500", "limit": "abc"},
    {"category": "sp500", "offset": "-1"}, {"q": "x" * 41}, {"q": "   "},
])
def test_invalid_parameters_are_400(params):
    response = client.get("/api/v1/market", params=params)
    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str)


def test_categories_in_contract_order_with_labels():
    body = client.get("/api/v1/market/categories").json()
    assert [(i["category"], i["label"]) for i in body["items"]] == [
        ("gold_tr", "Turkish gold"), ("commodity", "Commodities"), ("bist100", "BIST 100"),
        ("sp500", "S&P 500"), ("crypto", "Crypto")]
    assert all(isinstance(i["count"], int) for i in body["items"])


def test_category_lists_listed_only_and_search_finds_unlisted():
    prefix = _prefix()
    _add(_instrument(f"{prefix}A", "sp500"), _instrument(f"{prefix}B", "sp500", active=False))

    listed, offset = [], 0
    while True:
        page = client.get("/api/v1/market", params={"category": "sp500", "limit": 200, "offset": offset}).json()
        listed += [i["symbol"] for i in page["items"]]
        offset += 200
        if offset >= page["total"]:
            break
    assert f"{prefix}A" in listed and f"{prefix}B" not in listed

    found = _search(prefix)
    assert [(i["symbol"], i["listed"]) for i in found["items"]] == [(f"{prefix}A", True), (f"{prefix}B", False)]
    assert found["total"] == 2 and found["category"] is None


def test_search_order_exact_then_prefix_then_name_and_turkish_folding():
    prefix = _prefix()
    _add(_instrument(f"{prefix}X", "sp500", name="Something"),
         _instrument(prefix, "bist100", currency="TRY", active=False),
         _instrument(f"Q{prefix}", "gold_tr", currency="TRY", name=f"Cumhuriyet Altını {prefix}"))
    symbols = [i["symbol"] for i in _search(prefix.lower())["items"]]
    assert symbols == [prefix, f"{prefix}X", f"Q{prefix}"]
    assert [i["symbol"] for i in _search(f"CUMHURİYET ALTINI {prefix}")["items"]] == [f"Q{prefix}"]
    assert [i["symbol"] for i in _search(f"cumhuriyet altini {prefix}", category="gold_tr")["items"]] == [
        f"Q{prefix}"]
    assert _search(f"cumhuriyet altini {prefix}", category="crypto")["items"] == []


def test_equity_item_with_indicators_and_sort_by_change_nulls_last():
    prefix = _prefix()
    _add(_instrument(f"{prefix}UP", "sp500"), _instrument(f"{prefix}DN", "sp500"),
         _instrument(f"{prefix}NA", "sp500"),
         StockData(symbol=f"{prefix}UP", name="Up", price=101.25, change_pct=1.25, currency="USD",
                   market_type="GLOBAL", rsi=55.5, updated_at=NOW_NAIVE,
                   extra_data={"volatility_pct": "1.9", "indicators_as_of": "2026-12-08", "indicator_method": "m"}),
         StockData(symbol=f"{prefix}DN", name="Down", price=50.0, change_pct=-2.0, currency="USD",
                   market_type="GLOBAL", updated_at=NOW_NAIVE))
    items = _search(prefix, category="sp500", sort="change_pct_desc")["items"]
    assert [i["symbol"] for i in items] == [f"{prefix}UP", f"{prefix}DN", f"{prefix}NA"]
    assert [i["symbol"] for i in _search(prefix, sort="change_pct_asc")["items"]] == [
        f"{prefix}DN", f"{prefix}UP", f"{prefix}NA"]

    up = items[0]
    assert (up["price"], up["change_pct"], up["currency"], up["source"]) == ("101.25", "1.25", "USD", "yfinance")
    assert up["equity"]["rsi"] == "55.5" and up["equity"]["volatility_pct"] == "1.9"
    assert up["gold"] is None and up["crypto"] is None
    assert up["freshness"] in {"delayed", "end_of_day"}
    missing = items[2]
    assert (missing["price"], missing["change_pct"], missing["as_of"], missing["freshness"]) == (
        None, None, None, "stale")


def test_crypto_item_via_usdt_try_and_usd_fallback(fx_rate):
    prefix = _prefix()
    fx_rate("USDT/TRY", 42.5)
    fx_rate("USD/TRY", 42.0)
    _add(_instrument(f"{prefix}C", "crypto", currency="USDT", provider=f"{prefix}CUSDT"),
         _instrument(f"{prefix}D", "crypto", currency="USDT", provider=f"{prefix}DUSDT"),
         StockData(symbol=f"{prefix}CUSDT", name="C", price=2.5, currency="USDT", market_type="CRYPTO",
                   updated_at=NOW_NAIVE,
                   extra_data={"source": "binance", "as_of": datetime.now(timezone.utc).isoformat(),
                               "price": "2.12345678", "price_usdt": "2.12345678", "change_pct": "-1.50",
                               "high_24h": "2.2", "low_24h": "2", "volume_24h": "10", "quote_volume_24h": "21"}),
         StockData(symbol=f"{prefix}DUSDT", name="D", price=3.0, currency="USD", market_type="CRYPTO",
                   updated_at=NOW_NAIVE,
                   extra_data={"source": "yfinance", "as_of": datetime.now(timezone.utc).isoformat(),
                               "price": "3", "price_usdt": None, "change_pct": None}))
    items = {i["symbol"]: i for i in _search(prefix, category="crypto")["items"]}

    binance = items[f"{prefix}C"]
    assert (binance["currency"], binance["price"], binance["source"], binance["freshness"]) == (
        "USDT", "2.12345678", "binance", "realtime")
    assert binance["crypto"]["price_try"] == format(
        (Decimal("2.12345678") * Decimal("42.5")).quantize(Decimal("0.00000001")), "f")
    assert (binance["crypto"]["try_basis"], binance["crypto"]["usdt_try_rate"]) == ("usdt_try_rate", "42.5")
    assert binance["crypto"]["change_pct_basis"] == "rolling_24h"

    fallback = items[f"{prefix}D"]
    assert (fallback["currency"], fallback["crypto"]["price_usdt"], fallback["crypto"]["try_basis"]) == (
        "USD", None, "usd_try_rate")
    assert fallback["crypto"]["price_try"] == "126.00000000"


def test_crypto_without_usdt_try_has_no_try_price(fx_rate):
    prefix = _prefix()
    fx_rate("USDT/TRY", None)
    _add(_instrument(f"{prefix}E", "crypto", currency="USDT", provider=f"{prefix}EUSDT"),
         StockData(symbol=f"{prefix}EUSDT", name="E", price=1.0, currency="USDT", market_type="CRYPTO",
                   updated_at=NOW_NAIVE, extra_data={"source": "binance", "price": "1", "price_usdt": "1"}))
    item = _search(prefix)["items"][0]
    assert (item["crypto"]["price_try"], item["crypto"]["try_basis"]) == (None, None)


def test_gold_item_price_is_the_selling_price():
    prefix = _prefix()
    instrument_id = _add(_instrument(prefix, "gold_tr", currency="TRY", unit="piece", provider=prefix.lower()))[0]
    captured = datetime.now(timezone.utc)
    _add(GoldPriceSnapshot(instrument_id=instrument_id, date=date.today() - timedelta(days=1), buying_price=1,
                           selling_price=2, currency="TRY", source="bigpara", captured_at=captured),
         GoldPriceSnapshot(instrument_id=instrument_id, date=date.today(), buying_price=Decimal("6950.5"),
                           selling_price=Decimal("7010.25"), change_pct=Decimal("0.42"), currency="TRY",
                           source="bigpara", captured_at=captured))
    item = _search(prefix, category="gold_tr")["items"][0]
    assert (Decimal(item["price"]), Decimal(item["change_pct"]), item["quantity_unit"], item["source"]) == (
        Decimal("7010.25"), Decimal("0.42"), "piece", "bigpara")
    gold = item["gold"]
    assert (Decimal(gold["buy"]), Decimal(gold["sell"]), gold["unit"], gold["currency"]) == (
        Decimal("6950.5"), Decimal("7010.25"), "piece", "TRY")


def test_change_sort_puts_unknown_last():
    item = lambda symbol, change: {"symbol": symbol, "change_pct": change, "name": symbol}  # noqa: E731
    items = [item("A", None), item("B", "-1"), item("C", "2")]
    assert [i["symbol"] for i in sorted(items, key=market_service._sort_key("change_pct_desc"))] == ["C", "B", "A"]
    assert [i["symbol"] for i in sorted(items, key=market_service._sort_key("change_pct_asc"))] == ["B", "C", "A"]


def test_freshness_rules():
    wednesday_open = datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc)   # 11:00 ET, 19:00 TRT
    f = market_service.freshness
    assert f("sp500", "yfinance", wednesday_open - timedelta(minutes=100), True, wednesday_open) == "delayed"
    assert f("sp500", "yfinance", wednesday_open - timedelta(minutes=130), True, wednesday_open) == "stale"
    assert f("bist100", "yfinance", wednesday_open - timedelta(hours=2), True, wednesday_open) == "end_of_day"
    assert f("crypto", "binance", wednesday_open - timedelta(minutes=9), True, wednesday_open) == "realtime"
    assert f("crypto", "binance", wednesday_open - timedelta(minutes=11), True, wednesday_open) == "stale"
    assert f("crypto", "yfinance", wednesday_open - timedelta(minutes=1), True, wednesday_open) == "delayed"
    assert f("sp500", "yfinance", None, True, wednesday_open) == "stale"
    saturday = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    assert f("sp500", "yfinance", saturday - timedelta(days=1), True, saturday) == "end_of_day"
    assert f("sp500", "yfinance", saturday - timedelta(days=9), True, saturday) == "stale"
