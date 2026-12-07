"""REQ-47 gaps: as_of and freshness (the /api/v1/market fields and §8.1 labels) on
exchange rates, the watchlist and opportunities."""
import asyncio
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete
from starlette.testclient import TestClient

import main
import watchlist_routes
from database import AsyncSessionLocal
from models import ExchangeRate, StockData, WatchlistItem
from services import market_service

client = TestClient(main.app)
LABELS = {"realtime", "delayed", "end_of_day", "stale"}
WEDNESDAY_NOON_ISTANBUL = datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)   # 12:00 in Istanbul
SATURDAY = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)


def _naive(moment):
    return moment.replace(tzinfo=None)   # the caches store naive UTC


# ------------------------------------------------------------------ the helpers
@pytest.mark.parametrize("market_type, age, now, label", [
    ("BIST", timedelta(minutes=10), WEDNESDAY_NOON_ISTANBUL, "delayed"),
    ("BIST", timedelta(hours=2), WEDNESDAY_NOON_ISTANBUL, "stale"),      # > 2 × 30 min while open
    ("BIST100", timedelta(minutes=10), WEDNESDAY_NOON_ISTANBUL, "delayed"),   # watchlist market name
    ("BIST", timedelta(days=1), SATURDAY, "end_of_day"),
    ("GLOBAL", timedelta(days=6), SATURDAY, "stale"),
    ("CRYPTO", timedelta(minutes=2), SATURDAY, "realtime"),
])
def test_quote_freshness(market_type, age, now, label):
    result = market_service.quote_freshness(market_type, _naive(now - age), now)
    assert result == {"as_of": (now - age).isoformat(), "freshness": label}


def test_quote_freshness_without_a_time_is_stale():
    assert market_service.quote_freshness("BIST", None) == {"as_of": None, "freshness": "stale"}


@pytest.mark.parametrize("source, age, label", [
    ("binance", timedelta(minutes=3), "realtime"),
    ("tcmb", timedelta(minutes=20), "delayed"),
    (None, timedelta(hours=3), "stale"),
])
def test_rate_freshness(source, age, label):
    rate = ExchangeRate(pair="X/TRY", source=source, updated_at=_naive(WEDNESDAY_NOON_ISTANBUL - age))
    assert market_service.rate_freshness(rate, WEDNESDAY_NOON_ISTANBUL)["freshness"] == label


# ------------------------------------------------------------------ the routes
def test_exchange_rates_carry_as_of_and_freshness():
    pair = f"Q{secrets.token_hex(2).upper()}/TRY"
    updated = datetime.now(timezone.utc) - timedelta(minutes=1)

    async def add():
        async with AsyncSessionLocal() as session:
            session.add(ExchangeRate(pair=pair, display_name=pair, buying=1.0, selling=1.1, source="binance",
                                     updated_at=_naive(updated)))
            await session.commit()

    async def remove():
        async with AsyncSessionLocal() as session:
            await session.execute(delete(ExchangeRate).where(ExchangeRate.pair == pair))
            await session.commit()

    asyncio.run(add())
    try:
        rate = next(r for r in client.get("/api/exchange-rates").json()["rates"] if r["pair"] == pair)
    finally:
        asyncio.run(remove())
    assert rate["as_of"] == updated.isoformat() and rate["freshness"] == "realtime"


async def _watch(user_id, ticker, cached):
    async with AsyncSessionLocal() as session:
        session.add(WatchlistItem(user_id=user_id, ticker=ticker, market="BIST100",
                                  added_at=datetime.now(timezone.utc)))
        if cached:
            session.add(StockData(symbol=f"{ticker}.IS", name=ticker, price=10.0, currency="TRY", market_type="BIST",
                                  updated_at=_naive(datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc))))
        await session.commit()


def test_watchlist_items_carry_as_of_and_freshness(user, monkeypatch):
    cached, live, missing = (f"W{secrets.token_hex(3).upper()}" for _ in range(3))
    for ticker, stored in ((cached, True), (live, False), (missing, False)):
        asyncio.run(_watch(user.user_id, ticker, stored))
    monkeypatch.setattr(watchlist_routes, "analyze_stock",
                        lambda symbol, **kwargs: {"name": live, "price": 5.0} if symbol == f"{live}.IS" else None)

    items = {item["ticker"]: item for item in user.get("/api/watchlist").json()["items"]}

    assert items[cached]["as_of"] == "2026-12-04T15:00:00+00:00"
    assert items[cached]["freshness"] in LABELS
    assert items[live]["freshness"] == "delayed" and items[live]["as_of"] is not None
    assert (items[missing]["as_of"], items[missing]["freshness"]) == (None, "stale")


def test_opportunities_carry_the_stored_quote_time(monkeypatch):
    symbol = f"O{secrets.token_hex(3).upper()}"
    updated = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)

    async def add():
        async with AsyncSessionLocal() as session:
            session.add(StockData(symbol=f"{symbol}.IS", name=symbol, price=10.0, currency="TRY", market_type="BIST",
                                  updated_at=_naive(updated)))
            await session.commit()

    asyncio.run(add())
    monkeypatch.setattr(main, "get_market_opportunities",
                        lambda cached_data: [{"symbol": f"{symbol}.IS"}, {"symbol": "NOSTOREDROW"}])

    opportunities = {o["symbol"]: o for o in client.get("/api/opportunities").json()["opportunities"]}

    assert opportunities[f"{symbol}.IS"]["as_of"] == updated.isoformat()
    assert opportunities[f"{symbol}.IS"]["freshness"] in LABELS
    assert (opportunities["NOSTOREDROW"]["as_of"], opportunities["NOSTOREDROW"]["freshness"]) == (None, "stale")
