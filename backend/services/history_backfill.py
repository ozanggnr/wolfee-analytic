"""Manual, resumable daily-history back-fill for the Yahoo markets (REQ-43, DEPLOYMENT §12.2).

Never run on startup or by the worker. Run it by hand, e.g. on Fly:

    fly ssh console -C "sh -c 'cd /app/backend && python -m services.history_backfill'"
    python -m services.history_backfill --dry-run          # the plan only, no requests
    python -m services.history_backfill --limit 50          # one chunk (to measure)

Agent 3's ``yf_batch.backfill_history`` fetches one chunk of at most ``--chunk-size``
symbols per download and calls ``store`` for each symbol before the next chunk, so
one chunk of history is in memory at a time. ``store`` is an upsert on
(instrument_id, date): re-running after an interruption repeats at most the chunk in
flight. A symbol counts as complete when its stored history reaches back to
``days`` (less COMPLETE_SLACK_DAYS for weekends and holidays); otherwise it is asked
for the whole period again, because the worker's close-of-day refresh stores only
the last days. Crypto history comes from Binance in the worker; gold has no history
source (its rows are written from snapshots).
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Mapping, Optional, Sequence

from sqlalchemy import func, select

from models import Instrument, PriceHistory, utc_now_naive
from repositories import price_history_repository

logger = logging.getLogger(__name__)

YAHOO_CATEGORIES = ("bist100", "sp500", "commodity")
COMPLETE_SLACK_DAYS = 7
SOURCE = "yfinance"


@dataclass(frozen=True)
class Target:
    instrument_id: int
    provider_symbol: str
    currency: str


@dataclass(frozen=True)
class Span:
    earliest: date
    latest: date


def latest_for_plan(targets: Sequence[str], spans: Mapping[str, Span], today: date,
                    days: int) -> dict[str, Optional[date]]:
    """``backfill_history``'s input: the latest stored day, or None when the stored
    history does not reach back ``days`` (then the whole period is fetched)."""
    reaches_back_to = today - timedelta(days=days - COMPLETE_SLACK_DAYS)
    plan = {}
    for symbol in targets:
        span = spans.get(symbol)
        plan[symbol] = span.latest if span is not None and span.earliest <= reaches_back_to else None
    return plan


async def load_targets(session, categories: Sequence[str]) -> tuple[dict[str, Target], dict[str, Span]]:
    """Every instrument of ``categories`` (listed and unlisted: both are valued, D10)."""
    instruments = (await session.execute(
        select(Instrument.id, Instrument.provider_symbol, Instrument.currency)
        .where(Instrument.category.in_(list(categories)))
        .order_by(Instrument.category, Instrument.symbol))).all()
    targets = {row.provider_symbol: Target(row.id, row.provider_symbol, row.currency) for row in instruments}
    by_id = {target.instrument_id: symbol for symbol, target in targets.items()}
    rows = (await session.execute(
        select(PriceHistory.instrument_id, func.min(PriceHistory.date), func.max(PriceHistory.date))
        .where(PriceHistory.instrument_id.in_(list(by_id)))
        .group_by(PriceHistory.instrument_id))).all()
    spans = {by_id[row[0]]: Span(row[1], row[2]) for row in rows}
    return targets, spans


async def _store(sessions, target: Target, bars) -> None:
    async with sessions() as session:
        await price_history_repository.upsert_bars(
            session, target.instrument_id, target.currency, SOURCE,
            [{"date": b.date, "open": b.open, "high": b.high, "low": b.low, "close": b.close, "volume": b.volume}
             for b in bars],
            utc_now_naive())
        await session.commit()


async def plan(sessions, categories: Sequence[str], today: date, days: int,
               limit: Optional[int]) -> tuple[dict[str, Target], dict[str, Optional[date]]]:
    from data_sources import yf_batch

    async with sessions() as session:
        targets, spans = await load_targets(session, categories)
    latest = latest_for_plan(list(targets), spans, today, days)
    if limit is not None:
        needing = [s for chunk in yf_batch.plan_backfill(latest, today, days=days) for s in chunk.symbols]
        latest = {symbol: latest[symbol] for symbol in needing[:limit]}
    return targets, latest


async def run(sessions, *, categories: Sequence[str] = YAHOO_CATEGORIES, days: Optional[int] = None,
              chunk_size: Optional[int] = None, limit: Optional[int] = None, today: Optional[date] = None,
              pause_seconds: Optional[float] = None, sleep: Callable[[float], None] = time.sleep):
    """Fetch and store the missing history. Network calls run in a worker thread; each
    symbol's bars are written (in the event loop) before the next chunk is fetched."""
    from data_sources import yf_batch

    today = today or datetime.now(timezone.utc).date()
    days = days or yf_batch.BACKFILL_DAYS
    targets, latest = await plan(sessions, categories, today, days, limit)
    loop = asyncio.get_running_loop()

    def store(symbol, bars):
        asyncio.run_coroutine_threadsafe(_store(sessions, targets[symbol], bars), loop).result()

    return await asyncio.to_thread(
        yf_batch.backfill_history, latest, store, today, days=days,
        chunk_size=chunk_size or yf_batch.BACKFILL_CHUNK,
        pause_seconds=yf_batch.BACKFILL_PAUSE_SECONDS if pause_seconds is None else pause_seconds,
        sleep=sleep)


def peak_rss_mb() -> Optional[float]:
    """Peak resident memory of this process (Linux reports KiB); None where unavailable."""
    try:
        import resource
    except ImportError:
        return None
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m services.history_backfill", description=__doc__.split("\n")[0])
    parser.add_argument("--category", action="append", choices=YAHOO_CATEGORIES,
                        help="repeatable; default: all Yahoo categories")
    parser.add_argument("--days", type=int, default=None, help="history length (default 365)")
    parser.add_argument("--chunk-size", type=int, default=None, help="symbols per download (default 50, max 100)")
    parser.add_argument("--limit", type=int, default=None, help="only the first N symbols that need history")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; no requests, no writes")
    return parser


async def _main(args, sessions) -> int:
    from data_sources import yf_batch

    categories = tuple(args.category or YAHOO_CATEGORIES)
    today = datetime.now(timezone.utc).date()
    days = args.days or yf_batch.BACKFILL_DAYS
    if args.dry_run:
        targets, latest = await plan(sessions, categories, today, days, args.limit)
        chunks = yf_batch.plan_backfill(latest, today, days=days,
                                        chunk_size=args.chunk_size or yf_batch.BACKFILL_CHUNK)
        print(f"{len(targets)} instruments; {sum(len(c.symbols) for c in chunks)} need history "
              f"in {len(chunks)} chunks; {len(latest) - sum(len(c.symbols) for c in chunks)} up to date")
        return 0
    started = time.monotonic()
    report = await run(sessions, categories=categories, days=days, chunk_size=args.chunk_size, limit=args.limit,
                       today=today)
    print(f"chunks={report.chunks} stored_symbols={report.symbols_fetched} bars={report.bars} "
          f"without_bars={len(report.symbols_without_bars)} up_to_date={report.up_to_date} "
          f"seconds={time.monotonic() - started:.1f} peak_rss_mb={peak_rss_mb()}")
    if report.symbols_without_bars:
        print("without bars: " + " ".join(report.symbols_without_bars))
    return 0


def main(argv: Optional[Sequence[str]] = None, sessions=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _parser().parse_args(argv)
    if sessions is None:
        from database import AsyncSessionLocal as sessions
    return asyncio.run(_main(args, sessions))


if __name__ == "__main__":
    sys.exit(main())
