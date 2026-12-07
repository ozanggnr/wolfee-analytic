"""REQ-43: the manual, resumable history back-fill command (fake downloads, no network)."""
import asyncio
import os
import sys
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from data_sources import yf_batch  # noqa: E402
from database import Base  # noqa: E402
from models import Instrument, PriceHistory  # noqa: E402
from quant.types import DailyBar  # noqa: E402
from services import history_backfill  # noqa: E402

TODAY = date(2026, 12, 9)
SYMBOLS = ("AAPL", "MSFT", "THYAO.IS")


@pytest.fixture
def sessions():
    engine = create_async_engine("sqlite+aiosqlite://")
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def create():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            session.add_all([
                Instrument(symbol="AAPL", exchange="US", provider_symbol="AAPL", currency="USD",
                           asset_class="equity", category="sp500", quantity_unit="share"),
                Instrument(symbol="MSFT", exchange="US", provider_symbol="MSFT", currency="USD",
                           asset_class="equity", category="sp500", quantity_unit="share", is_active=False),
                Instrument(symbol="THYAO", exchange="BIST", provider_symbol="THYAO.IS", currency="TRY",
                           asset_class="equity", category="bist100", quantity_unit="share"),
                Instrument(symbol="BTC", exchange="CRYPTO", provider_symbol="BTCUSDT", currency="USDT",
                           asset_class="crypto", category="crypto", quantity_unit="coin"),
            ])
            await session.commit()

    asyncio.run(create())
    yield factory
    asyncio.run(engine.dispose())


def _weekdays(start, end):
    day = start
    while day < end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


@pytest.fixture
def downloads(monkeypatch):
    calls = []
    failing = set()

    def fake_chunk(chunk, **kwargs):
        calls.append(chunk)
        if failing & set(chunk.symbols):
            raise RuntimeError("Yahoo refused")
        return {s: [DailyBar(date=d, close=Decimal("10.5")) for d in _weekdays(chunk.start, chunk.end)]
                for s in chunk.symbols}

    monkeypatch.setattr(yf_batch, "fetch_backfill_chunk", fake_chunk)
    return calls, failing


def _run(sessions, **kwargs):
    return asyncio.run(history_backfill.run(sessions, today=TODAY, pause_seconds=0, sleep=lambda s: None,
                                            **kwargs))


def _count(sessions, symbol=None):
    async def run():
        async with sessions() as session:
            query = select(func.count(PriceHistory.id)).join(Instrument, Instrument.id == PriceHistory.instrument_id)
            if symbol:
                query = query.where(Instrument.provider_symbol == symbol)
            return (await session.execute(query)).scalar()

    return asyncio.run(run())


def test_first_run_stores_a_year_and_a_rerun_requests_nothing(sessions, downloads):
    calls, _ = downloads
    report = _run(sessions)
    assert report.symbols_fetched == 3 and report.chunks == 1
    assert sorted(calls[0].symbols) == sorted(SYMBOLS)            # crypto is not a Yahoo category
    assert calls[0].start == TODAY - timedelta(days=365) and calls[0].end == TODAY
    per_symbol = _count(sessions, "AAPL")
    assert per_symbol == len(list(_weekdays(TODAY - timedelta(days=365), TODAY)))

    calls.clear()
    report = _run(sessions)
    assert calls == [] and report.up_to_date == 3
    assert _count(sessions) == 3 * per_symbol


def test_recent_rows_only_still_get_the_whole_year(sessions, downloads):
    calls, _ = downloads

    async def recent():
        async with sessions() as session:
            instrument_id = (await session.execute(
                select(Instrument.id).where(Instrument.provider_symbol == "AAPL"))).scalar_one()
            session.add_all(PriceHistory(instrument_id=instrument_id, date=d, close=Decimal("9"), currency="USD",
                                         source="yfinance") for d in _weekdays(TODAY - timedelta(days=10), TODAY))
            await session.commit()

    asyncio.run(recent())
    _run(sessions, categories=("sp500",))
    assert [c.start for c in calls] == [TODAY - timedelta(days=365)]
    assert "AAPL" in calls[0].symbols


def test_an_interrupted_run_resumes_with_only_the_failed_chunk(sessions, downloads):
    calls, failing = downloads
    failing.add("MSFT")
    report = _run(sessions, chunk_size=1)
    assert report.symbols_fetched == 2 and report.symbols_without_bars == ("MSFT",)

    failing.clear()
    calls.clear()
    report = _run(sessions, chunk_size=1)
    assert [c.symbols for c in calls] == [("MSFT",)]
    assert report.up_to_date == 2


def test_limit_takes_the_first_symbols_that_need_history(sessions, downloads):
    calls, _ = downloads
    report = _run(sessions, limit=1)
    assert report.symbols_fetched == 1 and len(calls) == 1 and len(calls[0].symbols) == 1


def test_dry_run_makes_no_request(sessions, downloads, capsys):
    calls, _ = downloads
    assert history_backfill.main(["--dry-run"], sessions=sessions) == 0
    assert calls == []
    assert "3 instruments; 3 need history in 1 chunks; 0 up to date" in capsys.readouterr().out


def test_not_run_on_startup():
    import inspect

    import main
    import workers

    for module in (main, workers):
        assert "history_backfill" not in inspect.getsource(module).replace(
            "(services.history_backfill), never run here", "")
