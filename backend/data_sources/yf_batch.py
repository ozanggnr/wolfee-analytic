"""Batched yfinance quotes and a throttled, resumable daily-history back-fill (REQ-43 a).

One ``yfinance.download`` call per batch of at most ``MAX_BATCH`` symbols
(DEPLOYMENT §12.3) instead of one call per symbol. Note: yfinance 1.8 still
sends one Yahoo chart request per ticker inside ``download`` (with at most
``DOWNLOAD_THREADS`` in flight); batching bounds the calls, threads and memory
on our side, not the number of HTTP requests Yahoo sees.

Values are exactly as supplied: a missing open/high/low/volume stays None, a
day without a close is left out, nothing is filled forward or estimated. Prices
are unadjusted closes (``auto_adjust=False``), the same basis as the Yahoo chart
data already in ``price_history``, at 6 decimals like ``services.daily_bars``.
Dates are the exchange-local trading day.

The back-fill does no database work: the caller passes the latest stored date
per symbol and stores each chunk before the next one is fetched, so an
interrupted back-fill resumes from what was stored (only missing days are
asked for). History is held one chunk at a time (DEPLOYMENT §12.2).
"""
from __future__ import annotations

import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from quant.types import DailyBar

logger = logging.getLogger(__name__)

SOURCE = "yfinance"
MAX_BATCH = 100
DOWNLOAD_THREADS = 4            # today's fetch concurrency (DEPLOYMENT §12.2)
QUOTE_PERIOD = "5d"             # enough to hold the previous session across a long weekend
BACKFILL_DAYS = 365
BACKFILL_CHUNK = 50
BACKFILL_PAUSE_SECONDS = 2.0
SATURDAY = 5

_PRICE_PLACES = Decimal("0.000001")
_VOLUME_PLACES = Decimal("0.00000001")
_CHANGE_PLACES = Decimal("0.01")
_SYMBOL = re.compile(r"\^?[A-Z0-9]+(?:[.\-=][A-Z0-9]+)*")

Download = Callable[..., Any]


@dataclass(frozen=True)
class BatchQuote:
    """The latest daily row of one symbol from a batch download.

    ``price`` is the close of ``session_date``'s row: during a session that is
    the delayed last price, afterwards the day's close. ``change_pct`` is
    against the previous row's close, None when there is no previous row.
    """

    symbol: str
    price: Decimal
    previous_close: Decimal | None
    change_pct: Decimal | None
    session_date: date
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    volume: Decimal | None
    source: str = SOURCE


@dataclass(frozen=True)
class BackfillChunk:
    """Symbols that all miss every completed day from ``start`` up to (not including) ``end``."""

    start: date
    end: date
    symbols: tuple[str, ...]


@dataclass(frozen=True)
class BackfillReport:
    chunks: int
    symbols_fetched: int
    symbols_without_bars: tuple[str, ...]
    bars: int
    up_to_date: int


# --------------------------------------------------------------------------- batching

def quote_batches(listed: Iterable[str], unlisted: Iterable[str] = (),
                  size: int = MAX_BATCH) -> list[list[str]]:
    """Batches of at most ``size`` symbols: listed ones first, then the unlisted
    ones that are still refreshed (D10), each symbol once."""
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= MAX_BATCH:
        raise ValueError(f"size must be between 1 and {MAX_BATCH}")
    symbols = _valid_symbols([*listed, *unlisted])
    return [symbols[index:index + size] for index in range(0, len(symbols), size)]


def fetch_quotes_batched(listed: Iterable[str], unlisted: Iterable[str] = (), *,
                         batch_size: int = MAX_BATCH,
                         download: Download | None = None) -> dict[str, BatchQuote]:
    """Latest quote of every symbol, one download per batch; failed symbols are absent.

    A batch that raises is logged and skipped, so the other batches still return.
    """
    download = download or _yf_download
    quotes: dict[str, BatchQuote] = {}
    for batch in quote_batches(listed, unlisted, batch_size):
        try:
            frame = download(batch, period=QUOTE_PERIOD)
        except Exception as exc:  # yfinance raises many types; one batch must not stop the rest
            logger.error("yfinance batch of %d failed: %s", len(batch), type(exc).__name__)
            continue
        for symbol, bars in _bars_by_symbol(frame, batch).items():
            quote = _latest_quote(symbol, bars)
            if quote is not None:
                quotes[symbol] = quote
        missing = [s for s in batch if s not in quotes]
        if missing:
            logger.warning("yfinance returned no quote for %d of %d: %s", len(missing), len(batch),
                           ", ".join(missing[:10]))
    return quotes


# --------------------------------------------------------------------------- back-fill

def plan_backfill(latest_stored: Mapping[str, Optional[date]], today: date, *,
                  days: int = BACKFILL_DAYS, chunk_size: int = BACKFILL_CHUNK) -> list[BackfillChunk]:
    """Chunks that fetch only the missing completed days of each symbol.

    A symbol with no stored day starts ``days`` before ``today``; otherwise the
    day after its latest stored day. ``end`` is ``today`` (exclusive), so the
    unfinished session is never asked for. A symbol whose gap holds no weekday
    is up to date and gets no request. Symbols sharing a start date share chunks.
    """
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or not 1 <= chunk_size <= MAX_BATCH:
        raise ValueError(f"chunk_size must be between 1 and {MAX_BATCH}")
    by_start: dict[date, list[str]] = {}
    for symbol in _valid_symbols(latest_stored):
        latest = latest_stored[symbol]
        start = today - timedelta(days=days) if latest is None else latest + timedelta(days=1)
        if _has_weekday(start, today):
            by_start.setdefault(start, []).append(symbol)
    chunks = []
    for start in sorted(by_start):
        symbols = by_start[start]
        for index in range(0, len(symbols), chunk_size):
            chunks.append(BackfillChunk(start=start, end=today, symbols=tuple(symbols[index:index + chunk_size])))
    return chunks


def fetch_backfill_chunk(chunk: BackfillChunk, *, download: Download | None = None) -> dict[str, list[DailyBar]]:
    """Completed bars of one chunk from one download, oldest first, only inside [start, end).

    Raises what the download raises, so the caller can retry the chunk later;
    nothing has been stored for it then.
    """
    download = download or _yf_download
    frame = download(list(chunk.symbols), start=chunk.start.isoformat(), end=chunk.end.isoformat())
    return {
        symbol: [bar for bar in bars if chunk.start <= bar.date < chunk.end]
        for symbol, bars in _bars_by_symbol(frame, chunk.symbols).items()
    }


def backfill_history(
    latest_stored: Mapping[str, Optional[date]],
    store: Callable[[str, list[DailyBar]], None],
    today: date,
    *,
    days: int = BACKFILL_DAYS,
    chunk_size: int = BACKFILL_CHUNK,
    pause_seconds: float = BACKFILL_PAUSE_SECONDS,
    download: Download | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BackfillReport:
    """Fetch and ``store`` the missing days of every symbol, one chunk at a time.

    ``store(symbol, bars)`` runs for each symbol of a chunk before the next
    chunk is fetched; it must be idempotent (an upsert), so a re-run after an
    interruption repeats at most the chunk in flight. ``pause_seconds`` is the
    wait between chunks. A chunk whose download fails is logged and skipped;
    its symbols are picked up by the next run.
    """
    chunks = plan_backfill(latest_stored, today, days=days, chunk_size=chunk_size)
    up_to_date = len(latest_stored) - sum(len(chunk.symbols) for chunk in chunks)
    fetched, empty, bars_stored = 0, [], 0
    for index, chunk in enumerate(chunks):
        if index:
            sleep(pause_seconds)
        try:
            result = fetch_backfill_chunk(chunk, download=download)
        except Exception as exc:  # retried on the next run; the stored days are untouched
            logger.error("Back-fill chunk %d/%d (%d symbols from %s) failed: %s",
                         index + 1, len(chunks), len(chunk.symbols), chunk.start, type(exc).__name__)
            empty.extend(chunk.symbols)
            continue
        for symbol in chunk.symbols:
            bars = result.get(symbol) or []
            if not bars:
                empty.append(symbol)
                continue
            store(symbol, bars)
            fetched += 1
            bars_stored += len(bars)
        del result  # keep one chunk in memory at a time
    report = BackfillReport(chunks=len(chunks), symbols_fetched=fetched, symbols_without_bars=tuple(empty),
                            bars=bars_stored, up_to_date=up_to_date)
    logger.info("Back-fill: %d chunks, %d symbols stored (%d bars), %d without bars, %d up to date",
                report.chunks, report.symbols_fetched, report.bars, len(report.symbols_without_bars),
                report.up_to_date)
    return report


# --------------------------------------------------------------------------- parsing

def _yf_download(symbols: Sequence[str], **kwargs) -> Any:
    import yfinance as yf

    return yf.download(
        list(symbols), interval="1d", group_by="ticker", auto_adjust=False, actions=False,
        threads=DOWNLOAD_THREADS, progress=False, multi_level_index=True, **kwargs,
    )


def _bars_by_symbol(frame: Any, symbols: Sequence[str]) -> dict[str, list[DailyBar]]:
    """Per-symbol bars from a ``group_by="ticker"`` frame; symbols without a column are absent."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    columns = frame.columns
    result = {}
    for symbol in symbols:
        if getattr(columns, "nlevels", 1) == 2:
            if symbol not in columns.get_level_values(0):
                continue
            table = frame[symbol]
        elif len(symbols) == 1:
            table = frame
        else:
            continue
        bars = [bar for bar in (_bar(index, row) for index, row in table.iterrows()) if bar is not None]
        if bars:
            result[symbol] = sorted(bars, key=lambda bar: bar.date)
    return result


def _bar(index: Any, row: Any) -> DailyBar | None:
    close = _price(row.get("Close"))
    if close is None:
        return None
    high, low = _price(row.get("High")), _price(row.get("Low"))
    if high is not None and low is not None and high < low:
        logger.warning("Dropped a bar with high below low on %s", index)
        return None
    day = index.date() if hasattr(index, "date") else index
    return DailyBar(date=day, close=close, open=_price(row.get("Open")), high=high, low=low,
                    volume=_number(row.get("Volume"), _VOLUME_PLACES, allow_zero=True))


def _latest_quote(symbol: str, bars: list[DailyBar]) -> BatchQuote | None:
    if not bars:
        return None
    latest = bars[-1]
    previous = bars[-2].close if len(bars) > 1 else None
    change = None
    if previous is not None:
        change = ((latest.close - previous) / previous * 100).quantize(_CHANGE_PLACES, rounding=ROUND_HALF_EVEN)
    return BatchQuote(symbol=symbol, price=latest.close, previous_close=previous, change_pct=change,
                      session_date=latest.date, open=latest.open, high=latest.high, low=latest.low,
                      volume=latest.volume)


def _price(value: Any) -> Decimal | None:
    return _number(value, _PRICE_PLACES, allow_zero=False)


def _number(value: Any, places: Decimal, *, allow_zero: bool) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        as_float = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(as_float):
        return None
    try:
        number = Decimal(repr(as_float)).quantize(places, rounding=ROUND_HALF_EVEN)
    except InvalidOperation:
        return None
    if number < 0 or (number == 0 and not allow_zero):
        return None
    return number


def _has_weekday(start: date, end: date) -> bool:
    day = start
    while day < end:
        if day.weekday() < SATURDAY:
            return True
        day += timedelta(days=1)
    return False


def _valid_symbols(symbols: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for symbol in symbols:
        if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol) or len(symbol) > 20:
            raise ValueError(f"not a provider symbol: {symbol!r}")
        seen.setdefault(symbol, None)
    return list(seen)
