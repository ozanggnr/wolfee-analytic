"""Category-aware chart series for ``GET /api/chart/{symbol}/{period}`` (REQ-47 gaps).

Daily-or-longer periods come only from ``price_history`` (no upstream call). Intraday
periods (1d, 5d) call Yahoo for equities and commodities through a short in-process
cache; crypto and gold have no intraday source here, so they answer 422. Gold history
holds closes only, so its series is close-only (open/high/low null, ``close_only``).
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Instrument, PriceHistory
from services.errors import NotFoundError, ServiceError

PERIODS = ("1d", "5d", "1wk", "1mo", "3mo", "6mo", "1y", "5y", "max")
# Calendar days back from the latest stored bar; None: everything stored.
DAILY_PERIOD_DAYS = {"1wk": 7, "1mo": 31, "3mo": 92, "6mo": 183, "1y": 366, "5y": 1827, "max": None}
# Yahoo (range, interval) per intraday period, as the legacy chart used them.
INTRADAY_PERIODS = {"1d": ("5d", "15m"), "5d": ("5d", "15m")}
INTRADAY_CATEGORIES = frozenset({"bist100", "sp500", "commodity"})
INTRADAY_CACHE_SECONDS = 120
INTRADAY_CACHE_MAX = 256


class IntradayNotAvailable(ServiceError):
    """No intraday source for this category (422)."""

    def __init__(self, category: str):
        super().__init__("intraday_not_available")
        self.category = category


@dataclass
class _Entry:
    expires: float
    rows: list


_intraday_cache: dict[tuple[str, str], _Entry] = {}


def _number(value) -> Optional[float]:
    return None if value is None else float(value)


def _volume(value) -> Optional[float | int]:
    if value is None:
        return None
    exact = Decimal(value)
    return int(exact) if exact == exact.to_integral_value() else float(exact)


def _daily_row(bar) -> dict:
    return {"time": bar.date.isoformat(), "open": _number(bar.open), "high": _number(bar.high),
            "low": _number(bar.low), "close": float(bar.close), "volume": _volume(bar.volume)}


async def daily_rows(db: AsyncSession, instrument_id: int, period: str) -> list[dict]:
    latest: Optional[date] = await db.scalar(
        select(func.max(PriceHistory.date)).where(PriceHistory.instrument_id == instrument_id))
    if latest is None:
        return []
    query = select(PriceHistory).where(PriceHistory.instrument_id == instrument_id)
    days = DAILY_PERIOD_DAYS[period]
    if days is not None:
        query = query.where(PriceHistory.date >= latest - timedelta(days=days))
    return [_daily_row(bar) for bar in (await db.scalars(query.order_by(PriceHistory.date))).all()]


def _yahoo_fetcher(provider_symbol: str) -> Callable[[str, str, str], Optional[list]]:
    if provider_symbol.upper().endswith(".IS"):
        from data_sources.turkish_market import _fetch_yahoo_chart
        return _fetch_yahoo_chart
    from data_sources.global_market import _fetch_yahoo_chart_global
    return _fetch_yahoo_chart_global


async def intraday_rows(instrument: Instrument, period: str) -> list[dict]:
    if instrument.category not in INTRADAY_CATEGORIES:
        raise IntradayNotAvailable(instrument.category)
    key = (instrument.provider_symbol, period)
    now = time.monotonic()
    entry = _intraday_cache.get(key)
    if entry is not None and entry.expires > now:
        return entry.rows
    yahoo_range, interval = INTRADAY_PERIODS[period]
    rows = await asyncio.to_thread(_yahoo_fetcher(instrument.provider_symbol), instrument.provider_symbol,
                                   yahoo_range, interval) or []
    if rows:   # a failed fetch is not cached, so the next request retries
        if len(_intraday_cache) >= INTRADAY_CACHE_MAX:
            _intraday_cache.pop(min(_intraday_cache, key=lambda k: _intraday_cache[k].expires))
        _intraday_cache[key] = _Entry(now + INTRADAY_CACHE_SECONDS, rows)
    return rows


async def chart(db: AsyncSession, instrument: Instrument, period: str) -> dict:
    """The chart body; NotFoundError when nothing is stored (or fetched) for the period."""
    intraday = period in INTRADAY_PERIODS
    rows = await intraday_rows(instrument, period) if intraday else await daily_rows(db, instrument.id, period)
    if not rows:
        raise NotFoundError("No chart data available for this period.")
    close_only = all(row["open"] is None and row["high"] is None and row["low"] is None for row in rows)
    return {
        "symbol": instrument.symbol,
        "category": instrument.category,
        "currency": (instrument.currency or "").strip(),
        "period": period,
        "interval": INTRADAY_PERIODS[period][1] if intraday else "1d",
        "source": "yahoo" if intraday else "price_history",
        "close_only": close_only,
        "as_of": rows[-1]["time"],
        "history": rows,
    }
