"""Market refreshers for the categories universe (REQ-43 d–f, DEPLOYMENT §12.3).

Each refresher fetches first (in a thread, no session open) and then writes in one
short transaction under the worker's write lock: no database work happens during a
network call. Provider clients are Agent 3's pure functions in ``data_sources``.

- Yahoo (BIST 100, S&P 500, commodities): ``yf_batch.fetch_quotes_batched`` for the
  groups ``refresh_schedule`` says are due; the close-of-day refresh fetches the last
  ``CLOSE_WINDOW_DAYS`` of daily bars instead, upserts them into ``price_history`` and
  takes the quote from the last bar.
- Crypto: one Binance ``ticker/24hr`` call for the USDT pairs and ``USDTTRY``; rows in ``stock_data`` (market_type ``CRYPTO``, keyed by the pair) with the
  exact decimal strings in ``extra_data``; USDT/TRY into ``exchange_rates`` (source
  ``binance``). When Binance fails, the yfinance fallback is in USD and labelled so.
- Gold: ``gold_tr.fetch_gold_quotes`` -> ``gold_price_snapshots`` (today's row upserted),
  then one ``price_history`` row per finished Istanbul day at the buying price.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Iterable, Optional, Sequence

from sqlalchemy import and_, select
from sqlalchemy.dialects import postgresql, sqlite

from models import (ExchangeRate, GoldPriceSnapshot, Instrument, PriceHistory, StockData, Transaction,
                    WatchlistItem, utc_now_naive)
from repositories import price_history_repository
from services import refresh_schedule as schedule

logger = logging.getLogger(__name__)

CRYPTO_MARKET_TYPE = "CRYPTO"
USDT_TRY = "USDT/TRY"
CLOSE_WINDOW_DAYS = 10          # close-of-day refresh re-reads (and repairs) the last 10 days
UNLISTED_STOP_AFTER = timedelta(days=30)   # D10: delisted -> stop refreshing
CRYPTO_FALLBACK_MINUTES = 15    # yfinance fallback at most this often (25 Yahoo requests each)
GOLD_HISTORY_SOURCE = "bigpara_snapshot"
CRYPTO_HISTORY_DAYS = 365


# ------------------------------------------------------------------ helpers
def _insert_for(session):
    return postgresql.insert if session.bind.dialect.name == "postgresql" else sqlite.insert


def _text(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else format(value, "f")


def _float(value: Optional[Decimal]) -> Optional[float]:
    return None if value is None else float(value)


def _bar_dict(bar) -> dict:
    return {"date": bar.date, "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close,
            "volume": bar.volume}


@dataclass(frozen=True)
class RefreshResult:
    label: str
    requested: int      # symbols (Yahoo: one request each) or calls (Binance, bigpara)
    stored: int
    seconds: float

    def log(self) -> None:
        logger.info("refresh %s: %d requested, %d stored in %.1fs", self.label, self.requested, self.stored,
                    self.seconds)


# ------------------------------------------------------------------ who is refreshed
async def held_or_watched_ids(session) -> set[int]:
    """Instruments in any ledger or on any watchlist (always refreshed, D10)."""
    in_ledgers = set((await session.scalars(
        select(Transaction.instrument_id).where(Transaction.instrument_id.is_not(None)).distinct())).all())
    tickers = {t.upper() for t in (await session.scalars(select(WatchlistItem.ticker).distinct())).all()}
    if not tickers:
        return in_ledgers
    watched = (await session.scalars(select(Instrument.id).where(
        (Instrument.symbol.in_(tickers)) | (Instrument.provider_symbol.in_(tickers))))).all()
    return in_ledgers | set(watched)


async def _last_quote_times(session, market_type: str, symbols: Iterable[str]) -> dict[str, datetime]:
    rows = (await session.execute(select(StockData.symbol, StockData.updated_at).where(
        StockData.market_type == market_type, StockData.symbol.in_(list(symbols))))).all()
    return {row.symbol: row.updated_at for row in rows if row.updated_at is not None}


async def refresh_groups(session, category: str, market_type: str, now: datetime) -> dict[str, list[Instrument]]:
    """``{listed, unlisted, held}`` instruments of one category. An unlisted instrument
    with no successful quote for 30 days that nobody holds or watches is left out
    (delisted, DATABASE_CONTRACT §4.6); it stays searchable with its last price."""
    rows = (await session.scalars(select(Instrument).where(Instrument.category == category)
                                  .order_by(Instrument.symbol))).all()
    held = await held_or_watched_ids(session)
    quoted = await _last_quote_times(session, market_type, [r.symbol for r in rows if not r.is_active])
    naive_now = now.astimezone(timezone.utc).replace(tzinfo=None)
    unlisted = [r for r in rows if not r.is_active and (
        r.id in held or r.symbol not in quoted or naive_now - quoted[r.symbol] <= UNLISTED_STOP_AFTER)]
    return {
        schedule.LISTED: [r for r in rows if r.is_active],
        schedule.UNLISTED: unlisted,
        schedule.HELD: [r for r in rows if r.id in held],
    }


def select_instruments(groups: dict[str, list[Instrument]], due: Iterable[str]) -> list[Instrument]:
    """Union of the due groups, each instrument once, in a stable order."""
    chosen: dict[int, Instrument] = {}
    due = set(due)
    if schedule.CLOSE in due:
        due |= {schedule.LISTED, schedule.UNLISTED, schedule.HELD}
    for group in (schedule.LISTED, schedule.UNLISTED, schedule.HELD):
        if group in due:
            for instrument in groups.get(group, ()):
                chosen.setdefault(instrument.id, instrument)
    return list(chosen.values())


# ------------------------------------------------------------------ Yahoo quotes
def quote_dict(instrument: Instrument, market_type: str, *, price: Decimal, previous_close: Optional[Decimal],
               change_pct: Optional[Decimal], open_: Optional[Decimal], high: Optional[Decimal],
               low: Optional[Decimal], volume: Optional[Decimal]) -> dict:
    """The worker's stock_data shape (see workers._upsert_stock)."""
    return {
        "symbol": instrument.symbol, "name": instrument.name or instrument.symbol,
        "price": float(price), "previous_close": _float(previous_close),
        "change_pct": _float(change_pct), "open": _float(open_), "day_high": _float(high),
        "day_low": _float(low), "volume": _float(volume) or 0, "currency": instrument.currency,
        "market_type": market_type,
    }


def _change(price: Decimal, previous: Optional[Decimal]) -> Optional[Decimal]:
    if previous is None or previous <= 0:
        return None
    return ((price - previous) / previous * 100).quantize(Decimal("0.01"))


async def fetch_yahoo_quotes(instruments: Sequence[Instrument], market_type: str) -> list[dict]:
    """Intraday quotes, one Yahoo request per symbol, batched by Agent 3's client."""
    from data_sources import yf_batch

    by_provider = {i.provider_symbol: i for i in instruments}
    quotes = await asyncio.to_thread(yf_batch.fetch_quotes_batched, list(by_provider))
    return [quote_dict(by_provider[s], market_type, price=q.price, previous_close=q.previous_close,
                       change_pct=q.change_pct, open_=q.open, high=q.high, low=q.low, volume=q.volume)
            for s, q in quotes.items() if s in by_provider]


async def fetch_close_of_day(instruments: Sequence[Instrument], local_today: date) -> dict[int, list]:
    """Completed daily bars of the last CLOSE_WINDOW_DAYS up to and including today's
    (the market has closed), one request per symbol, in chunks of yf_batch.MAX_BATCH."""
    from data_sources import yf_batch

    by_provider = {i.provider_symbol: i for i in instruments}
    providers = list(by_provider)
    start, end = local_today - timedelta(days=CLOSE_WINDOW_DAYS), local_today + timedelta(days=1)
    bars: dict[int, list] = {}
    for index in range(0, len(providers), yf_batch.MAX_BATCH):
        chunk = yf_batch.BackfillChunk(start=start, end=end, symbols=tuple(providers[index:index + yf_batch.MAX_BATCH]))
        try:
            result = await asyncio.to_thread(yf_batch.fetch_backfill_chunk, chunk)
        except Exception as exc:  # one chunk must not stop the others; the next close retries
            logger.error("close-of-day chunk of %d failed: %s", len(chunk.symbols), type(exc).__name__)
            continue
        for provider, symbol_bars in result.items():
            if symbol_bars:
                bars[by_provider[provider].id] = symbol_bars
    return bars


def quotes_from_bars(instruments: Sequence[Instrument], bars: dict[int, list], market_type: str) -> list[dict]:
    by_id = {i.id: i for i in instruments}
    quotes = []
    for instrument_id, symbol_bars in bars.items():
        last = symbol_bars[-1]
        previous = symbol_bars[-2].close if len(symbol_bars) > 1 else None
        quotes.append(quote_dict(by_id[instrument_id], market_type, price=last.close, previous_close=previous,
                                 change_pct=_change(last.close, previous), open_=last.open, high=last.high,
                                 low=last.low, volume=last.volume))
    return quotes


async def store_bars(session, instruments: Sequence[Instrument], bars: dict[int, list], source: str,
                     fetched_at: datetime) -> int:
    by_id = {i.id: i for i in instruments}
    stored = 0
    for instrument_id, symbol_bars in bars.items():
        stored += await price_history_repository.upsert_bars(
            session, instrument_id, by_id[instrument_id].currency, source,
            [_bar_dict(bar) for bar in symbol_bars], fetched_at)
    return stored


# ------------------------------------------------------------------ crypto
def crypto_pairs(instruments: Sequence[Instrument]) -> list[str]:
    """The USDT pairs plus USDTTRY. TRY pairs are not asked for: one pair Binance does
    not list makes it reject the request and send every pair instead (weight 80)."""
    from data_sources.crypto_market import USDT_TRY_PAIR

    return list(dict.fromkeys([*(i.provider_symbol for i in instruments), USDT_TRY_PAIR]))


def crypto_row(instrument: Instrument, ticker) -> dict:
    """stock_data values for one coin. ``extra_data`` keeps the exact decimal strings."""
    fallback = ticker.currency != "USDT"
    extra = {
        "source": ticker.source,
        "as_of": ticker.as_of.isoformat(),
        "price": _text(ticker.last_price),
        "price_usdt": None if fallback else _text(ticker.last_price),
        "change_pct": _text(ticker.change_pct),
        "high_24h": _text(ticker.high_24h),
        "low_24h": _text(ticker.low_24h),
        "volume_24h": _text(ticker.volume_24h),
        "quote_volume_24h": _text(ticker.quote_volume_24h),
    }
    return {
        "symbol": instrument.provider_symbol, "name": instrument.name or instrument.symbol,
        "price": float(ticker.last_price), "change_pct": _float(ticker.change_pct),
        "volume": _float(ticker.volume_24h) or 0, "day_high": _float(ticker.high_24h),
        "day_low": _float(ticker.low_24h), "currency": ticker.currency, "market_type": CRYPTO_MARKET_TYPE,
        "extra_data": extra,
    }


async def upsert_crypto_rows(session, rows: Sequence[dict]) -> int:
    symbols = [row["symbol"] for row in rows]
    existing = {r.symbol: r for r in (await session.scalars(select(StockData).where(
        StockData.market_type == CRYPTO_MARKET_TYPE, StockData.symbol.in_(symbols)))).all()}
    for row in rows:
        target = existing.get(row["symbol"])
        if target is None:
            session.add(StockData(**row, updated_at=utc_now_naive()))
            continue
        for key, value in row.items():
            setattr(target, key, value)
        target.updated_at = utc_now_naive()
    return len(rows)


async def upsert_rate(session, pair: str, rate: Decimal, change_pct: Optional[Decimal], source: str) -> None:
    """One exchange_rates row; a USDT/TRY row is never filled from USD/TRY (§4.5.5)."""
    row = await session.scalar(select(ExchangeRate).where(ExchangeRate.pair == pair))
    if row is None:
        row = ExchangeRate(pair=pair, display_name=pair)
        session.add(row)
    row.buying = row.selling = float(rate)
    row.change_pct = _float(change_pct)
    row.source = source
    row.updated_at = utc_now_naive()


# ------------------------------------------------------------------ gold
def istanbul_day(moment: datetime) -> date:
    return moment.astimezone(schedule.ISTANBUL).date()


async def upsert_gold_snapshots(session, quotes: Sequence, instruments: dict[str, Instrument]) -> int:
    """Today's (the quote's Istanbul day) row per gold instrument, replaced on every refresh."""
    rows = []
    for quote in quotes:
        instrument = instruments.get(quote.gold_type)
        if instrument is None:
            continue
        rows.append({"instrument_id": instrument.id, "date": istanbul_day(quote.as_of),
                     "buying_price": quote.buy, "selling_price": quote.sell, "change_pct": quote.change_pct,
                     "currency": quote.currency, "source": quote.source, "captured_at": quote.as_of})
    if not rows:
        return 0
    insert = _insert_for(session)(GoldPriceSnapshot).values(rows)
    replaced = {c: insert.excluded[c] for c in
                ("buying_price", "selling_price", "change_pct", "currency", "source", "captured_at")}
    await session.execute(insert.on_conflict_do_update(index_elements=["instrument_id", "date"], set_=replaced))
    return len(rows)


async def write_gold_history(session, today: date, fetched_at: datetime) -> int:
    """For every finished Istanbul day with a snapshot and no history row: close = the
    day's last buying price, other fields NULL (DATABASE_CONTRACT §4.5.3). Today waits."""
    missing = (await session.execute(
        select(GoldPriceSnapshot, Instrument.currency)
        .join(Instrument, Instrument.id == GoldPriceSnapshot.instrument_id)
        .outerjoin(PriceHistory, and_(PriceHistory.instrument_id == GoldPriceSnapshot.instrument_id,
                                      PriceHistory.date == GoldPriceSnapshot.date))
        .where(GoldPriceSnapshot.date < today, PriceHistory.id.is_(None))
    )).all()
    for snapshot, currency in missing:
        await price_history_repository.upsert_bars(
            session, snapshot.instrument_id, snapshot.currency or currency, GOLD_HISTORY_SOURCE,
            [{"date": snapshot.date, "open": None, "high": None, "low": None,
              "close": Decimal(snapshot.buying_price), "volume": None}], fetched_at)
    return len(missing)


def elapsed_since(started: float) -> float:
    return time.monotonic() - started
