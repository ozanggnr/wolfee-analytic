"""REQ-43 d–f: Yahoo, crypto and gold refreshers, and the scheduled tick.

Provider clients are replaced by fakes; nothing reaches the network. Each fake checks
that no write is in progress while it "fetches" (all DB writes outside network calls).
"""
import asyncio
import os
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import workers  # noqa: E402
from data_sources import crypto_market, gold_tr, yf_batch  # noqa: E402
from database import Base  # noqa: E402
from models import (ExchangeRate, GoldPriceSnapshot, Instrument, PriceHistory, StockData, User,  # noqa: E402
                    WatchlistItem)
from quant.types import DailyBar  # noqa: E402
from services import market_refresh, refresh_schedule as schedule  # noqa: E402

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)   # Wednesday: US 10:00 ET, BIST 18:00 TRT


def _instrument(symbol, provider, *, exchange, category, unit, currency, active=True, asset_class="equity"):
    return Instrument(symbol=symbol, exchange=exchange, provider_symbol=provider, currency=currency,
                      asset_class=asset_class, is_active=active, category=category, quantity_unit=unit,
                      name=symbol)


@pytest.fixture
def sessions(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def create():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            session.add_all([
                _instrument("AAPL", "AAPL", exchange="US", category="sp500", unit="share", currency="USD"),
                _instrument("OLDCO", "OLDCO", exchange="US", category="sp500", unit="share", currency="USD",
                            active=False),
                _instrument("GONE", "GONE", exchange="US", category="sp500", unit="share", currency="USD",
                            active=False),
                _instrument("BTC", "BTCUSDT", exchange="CRYPTO", category="crypto", unit="coin", currency="USDT",
                            asset_class="crypto"),
                _instrument("GRAM", "gram_altin", exchange="TR_GOLD", category="gold_tr", unit="gram",
                            currency="TRY", asset_class="gold"),
            ])
            # GONE: unlisted, last quoted 40 days ago, nobody holds or watches it.
            session.add(StockData(symbol="GONE", name="GONE", price=1.0, currency="USD", market_type="GLOBAL",
                                  updated_at=(NOW - timedelta(days=40)).replace(tzinfo=None)))
            await session.commit()

    asyncio.run(create())
    monkeypatch.setattr(workers, "AsyncSessionLocal", factory)
    yield factory
    asyncio.run(engine.dispose())


def _query(sessions, statement):
    async def run():
        async with sessions() as session:
            return (await session.execute(statement)).all()

    return asyncio.run(run())


def _no_write_in_progress():
    assert not workers._DB_WRITE_LOCK.locked(), "a network call ran while the write lock was held"


def _bar(day, close, **fields):
    return DailyBar(date=day, close=Decimal(close), **fields)


# ------------------------------------------------------------------ who is refreshed
def test_unlisted_symbols_stop_after_30_days_without_a_quote_unless_watched(sessions):
    async def groups():
        async with sessions() as session:
            return await market_refresh.refresh_groups(session, "sp500", "GLOBAL", NOW)

    found = asyncio.run(groups())
    assert [i.symbol for i in found[schedule.LISTED]] == ["AAPL"]
    assert [i.symbol for i in found[schedule.UNLISTED]] == ["OLDCO"]   # never quoted yet: still tried

    async def watch():
        async with sessions() as session:
            user = User(email="a@example.com", password_hash="x")
            session.add(user)
            await session.flush()
            session.add(WatchlistItem(user_id=user.id, ticker="GONE", market="US"))
            await session.commit()

    asyncio.run(watch())
    found = asyncio.run(groups())
    assert sorted(i.symbol for i in found[schedule.UNLISTED]) == ["GONE", "OLDCO"]
    assert [i.symbol for i in found[schedule.HELD]] == ["GONE"]


# ------------------------------------------------------------------ Yahoo
def test_intraday_refresh_stores_quotes_from_one_batched_call(sessions, monkeypatch):
    calls = []

    def fake_batched(listed, unlisted=(), **kwargs):
        _no_write_in_progress()
        calls.append(sorted(listed))
        return {"AAPL": yf_batch.BatchQuote("AAPL", Decimal("201.5"), Decimal("200"), Decimal("0.75"),
                                            date(2026, 12, 9), None, None, None, Decimal("1000"))}

    monkeypatch.setattr(yf_batch, "fetch_quotes_batched", fake_batched)
    result = asyncio.run(workers.refresh_market(schedule.US, frozenset({schedule.LISTED, schedule.UNLISTED}), NOW))

    assert calls == [["AAPL", "OLDCO"]]
    assert (result.requested, result.stored) == (2, 1)
    row = _query(sessions, select(StockData).where(StockData.symbol == "AAPL"))[0][0]
    assert (row.price, row.previous_close, row.change_pct, row.market_type, row.currency) == (
        201.5, 200.0, 0.75, "GLOBAL", "USD")
    assert _query(sessions, select(func.count(PriceHistory.id)))[0][0] == 0


def test_close_of_day_refresh_upserts_bars_and_quotes_the_last_close(sessions, monkeypatch):
    chunks = []

    def fake_chunk(chunk, **kwargs):
        _no_write_in_progress()
        chunks.append(chunk)
        return {"AAPL": [_bar(date(2026, 12, 8), "198"), _bar(date(2026, 12, 9), "202.4", volume=Decimal("5"))]}

    monkeypatch.setattr(yf_batch, "fetch_backfill_chunk", fake_chunk)
    after_close = datetime(2026, 12, 9, 21, 20, tzinfo=timezone.utc)
    asyncio.run(workers.refresh_market(schedule.US, frozenset({schedule.CLOSE}), after_close))
    asyncio.run(workers.refresh_market(schedule.US, frozenset({schedule.CLOSE}), after_close))  # idempotent

    assert chunks[0].end == date(2026, 12, 10) and chunks[0].start == date(2026, 11, 29)
    bars = _query(sessions, select(PriceHistory.date, PriceHistory.close, PriceHistory.source)
                  .order_by(PriceHistory.date))
    assert [(d, Decimal(c), s) for d, c, s in bars] == [
        (date(2026, 12, 8), Decimal("198"), "yfinance"), (date(2026, 12, 9), Decimal("202.4"), "yfinance")]
    row = _query(sessions, select(StockData).where(StockData.symbol == "AAPL"))[0][0]
    assert (row.price, row.previous_close, row.change_pct) == (202.4, 198.0, 2.22)


# ------------------------------------------------------------------ crypto
def _ticker(pair, price, currency="USDT", source="binance"):
    return crypto_market.CryptoTicker(
        pair=pair, base_asset=pair[:3], currency=currency, last_price=Decimal(price),
        change_pct=Decimal("1.25"), high_24h=None, low_24h=None, volume_24h=Decimal("10"),
        quote_volume_24h=None, as_of=NOW, source=source)


def test_crypto_refresh_stores_exact_prices_and_usdt_try(sessions, monkeypatch):
    def fake_tickers(pairs, **kwargs):
        _no_write_in_progress()
        assert pairs == ["BTCUSDT", "USDTTRY"]
        return {"BTCUSDT": _ticker("BTCUSDT", "98765.12345678"), "USDTTRY": _ticker("USDTTRY", "42.1834")}

    monkeypatch.setattr(crypto_market, "fetch_crypto_tickers", fake_tickers)
    asyncio.run(workers.refresh_crypto())
    asyncio.run(workers.refresh_crypto())

    rows = _query(sessions, select(StockData).where(StockData.market_type == "CRYPTO"))
    assert len(rows) == 1
    row = rows[0][0]
    assert (row.symbol, row.currency) == ("BTCUSDT", "USDT")
    assert row.extra_data["price"] == "98765.12345678" and row.extra_data["source"] == "binance"
    rate = _query(sessions, select(ExchangeRate).where(ExchangeRate.pair == "USDT/TRY"))[0][0]
    assert (rate.selling, rate.source) == (42.1834, "binance")


def test_crypto_fallback_is_usd_and_never_writes_usdt_try(sessions, monkeypatch):
    def failing(pairs, **kwargs):
        raise crypto_market.BinanceError("down")

    monkeypatch.setattr(crypto_market, "fetch_crypto_tickers", failing)
    monkeypatch.setattr(crypto_market, "fetch_crypto_quote_fallback",
                        lambda base: _ticker("BTC-USD", "98000", currency="USD", source="yfinance"))
    monkeypatch.setattr(workers, "_last_crypto_fallback", float("-inf"))
    asyncio.run(workers.refresh_crypto())

    row = _query(sessions, select(StockData).where(StockData.market_type == "CRYPTO"))[0][0]
    assert (row.currency, row.extra_data["source"], row.extra_data["price_usdt"]) == ("USD", "yfinance", None)
    assert _query(sessions, select(ExchangeRate)) == []


def test_crypto_history_fetches_only_missing_utc_days(sessions, monkeypatch):
    starts = []

    def fake_klines(pair, *, start=None, limit=365, now=None, **kwargs):
        _no_write_in_progress()
        starts.append(start)
        return [_bar(date(2026, 12, 7), "97000"), _bar(date(2026, 12, 8), "98000")] if start is None else []

    monkeypatch.setattr(crypto_market, "fetch_daily_klines", fake_klines)
    asyncio.run(workers.refresh_crypto_history(NOW))
    asyncio.run(workers.refresh_crypto_history(NOW))                      # 12-09 unfinished: no call
    asyncio.run(workers.refresh_crypto_history(NOW + timedelta(days=1)))

    assert starts == [None, date(2026, 12, 9)]
    bars = _query(sessions, select(PriceHistory.date, PriceHistory.source, PriceHistory.currency))
    assert sorted(bars) == [(date(2026, 12, 7), "binance", "USDT"), (date(2026, 12, 8), "binance", "USDT")]


# ------------------------------------------------------------------ gold
def _gold(buy, sell, as_of):
    return gold_tr.GoldQuote(gold_type="gram_altin", symbol="GRAM", display_name="Gram Altın", unit="gram",
                             currency="TRY", buy=Decimal(buy), sell=Decimal(sell), change_pct=None, as_of=as_of)


def test_gold_snapshot_per_day_and_one_history_row_per_finished_day_at_the_buy_price(sessions, monkeypatch):
    day1 = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)   # 12:00 Istanbul
    day2 = datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)
    quotes = {"now": [_gold("4100.10", "4120.50", day1)]}

    def fake_quotes():
        _no_write_in_progress()
        return quotes["now"]

    monkeypatch.setattr(gold_tr, "fetch_gold_quotes", fake_quotes)
    asyncio.run(workers.refresh_gold_snapshots(day1))
    quotes["now"] = [_gold("4105.25", "4125.00", day1 + timedelta(hours=5))]
    asyncio.run(workers.refresh_gold_snapshots(day1 + timedelta(hours=5)))
    assert _query(sessions, select(func.count(PriceHistory.id)))[0][0] == 0   # day 1 not finished

    quotes["now"] = [_gold("4200", "4220", day2)]
    asyncio.run(workers.refresh_gold_snapshots(day2))
    asyncio.run(workers.refresh_gold_snapshots(day2))

    snapshots = _query(sessions, select(GoldPriceSnapshot.date, GoldPriceSnapshot.buying_price)
                       .order_by(GoldPriceSnapshot.date))
    assert [(d, Decimal(b)) for d, b in snapshots] == [(date(2026, 12, 8), Decimal("4105.25")),
                                                       (date(2026, 12, 9), Decimal("4200"))]
    history = _query(sessions, select(PriceHistory))
    assert len(history) == 1
    row = history[0][0]
    assert (row.date, Decimal(row.close), row.source, row.open, row.high, row.low, row.volume) == (
        date(2026, 12, 8), Decimal("4105.25"), "bigpara_snapshot", None, None, None, None)


def test_gold_refresh_without_quotes_still_writes_finished_days(sessions, monkeypatch):
    monkeypatch.setattr(gold_tr, "fetch_gold_quotes", lambda: [_gold("4100", "4120", NOW - timedelta(days=1))])
    asyncio.run(workers.refresh_gold_snapshots(NOW - timedelta(days=1)))
    monkeypatch.setattr(gold_tr, "fetch_gold_quotes", lambda: None)
    asyncio.run(workers.refresh_gold_snapshots(NOW))
    assert _query(sessions, select(func.count(PriceHistory.id)))[0][0] == 1


# ------------------------------------------------------------------ the tick
def test_tick_runs_what_is_due_and_bootstraps_an_empty_closed_market(sessions, monkeypatch):
    calls = []

    async def fake_market(market, due, now=None):
        calls.append((market.name, due))

    async def record(label):
        calls.append(label)

    monkeypatch.setattr(workers, "refresh_market", fake_market)
    monkeypatch.setattr(workers, "refresh_crypto", lambda: record("crypto"))
    monkeypatch.setattr(workers, "refresh_crypto_history", lambda now=None: record("crypto_history"))
    monkeypatch.setattr(workers, "refresh_gold_snapshots", lambda now=None: record("gold_snapshots"))
    monkeypatch.setattr(workers, "refresh_turkish_gold", lambda: record("gold"))
    monkeypatch.setattr(workers, "refresh_exchange_rates", lambda: record("exchange"))
    monkeypatch.setattr(workers, "refresh_ai_insight", lambda force=False: record("ai"))

    saturday = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    state = schedule.ScheduleState()
    asyncio.run(workers.run_tick(state, saturday))
    # GLOBAL has a (stale) row, so the US market is not bootstrapped; BIST and commodities are.
    assert ("bist", frozenset({schedule.CLOSE})) in calls
    assert ("commodity", frozenset({schedule.CLOSE})) in calls
    assert not any(isinstance(c, tuple) and c[0] == "us" for c in calls)
    assert {"crypto", "crypto_history", "gold", "gold_snapshots", "exchange", "ai"} <= set(calls)

    calls.clear()
    asyncio.run(workers.run_tick(state, saturday + timedelta(minutes=2)))
    assert calls == []   # nothing due again within the same slots, no second bootstrap


def test_legacy_card_rows_exclude_crypto(sessions):
    import main

    async def run():
        async with sessions() as session:
            session.add(StockData(symbol="BTCUSDT", name="BTC", price=1.0, currency="USDT", market_type="CRYPTO"))
            await session.commit()
            return (await session.execute(main._card_rows())).scalars().all()

    assert [row.symbol for row in asyncio.run(run())] == ["GONE"]
