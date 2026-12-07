"""One instrument's current quote for ``GET /api/live-price/{symbol}`` (REQ-47 gaps).

The body is the /api/v1/market item (API_CONTRACT §8.1) for the instrument:

- bist100, sp500, commodity: the stored quote while its freshness is realtime, delayed
  or end_of_day; otherwise one live Yahoo fetch through a short in-process cache, so
  repeated opens of the same sheet stay inside the refresh budget (DEPLOYMENT §12.3).
- crypto: the stored Binance quote. gold_tr: the stored buy/sell snapshot. Never fetched.

A live fetch never carries indicators: analyze_stock's single-day estimates must not be
shown as rsi / ma_20 / volatility (D4), so those stay null until the workers compute them.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from models import Instrument
from services import market_service

LIVE_CATEGORIES = frozenset({"bist100", "sp500", "commodity"})
FRESH = frozenset({"realtime", "delayed", "end_of_day"})
LIVE_CACHE_SECONDS = 120
LIVE_CACHE_MAX = 256


@dataclass
class _Entry:
    expires: float
    fetched_at: datetime
    data: dict


_live_cache: dict[str, _Entry] = {}


@dataclass(frozen=True)
class LiveQuote:
    item: dict
    fetched: Optional[dict]   # the raw live result, for the background cache update; None when stored


def _default_fetch(provider_symbol: str, is_commodity: bool) -> Optional[dict]:
    from analysis import analyze_stock
    return analyze_stock(provider_symbol, is_commodity, detailed=True)


async def fetch_cached(provider_symbol: str, is_commodity: bool,
                       fetch: Optional[Callable[[str, bool], Optional[dict]]] = None) -> Optional[_Entry]:
    """One Yahoo fetch per symbol per LIVE_CACHE_SECONDS; a failed fetch is not cached."""
    now = time.monotonic()
    entry = _live_cache.get(provider_symbol)
    if entry is not None and entry.expires > now:
        return entry
    data = await asyncio.to_thread(fetch or _default_fetch, provider_symbol, is_commodity)
    if not data or not data.get("price"):
        return None
    if len(_live_cache) >= LIVE_CACHE_MAX:
        _live_cache.pop(min(_live_cache, key=lambda key: _live_cache[key].expires))
    entry = _Entry(now + LIVE_CACHE_SECONDS, datetime.now(timezone.utc), data)
    _live_cache[provider_symbol] = entry
    return entry


def _live_item(item: dict, entry: _Entry) -> dict:
    data, dec = entry.data, market_service._dec
    return {**item, "currency": data.get("currency") or item["currency"], "price": dec(data.get("price")),
            "change_pct": dec(data.get("change_pct")), "as_of": entry.fetched_at.isoformat(),
            "freshness": "delayed", "source": "yfinance",
            "equity": {"volume": dec(data.get("volume")), "day_high": dec(data.get("day_high")),
                       "day_low": dec(data.get("day_low")), "open": dec(data.get("open")),
                       "previous_close": dec(data.get("previous_close")),
                       "rsi": None, "ma_20": None, "volatility": None, "volatility_pct": None,
                       "indicators_as_of": None, "indicator_method": None, "prediction": None}}


async def live_quote(db: AsyncSession, instrument: Instrument, now: Optional[datetime] = None,
                     fetch: Optional[Callable[[str, bool], Optional[dict]]] = None) -> LiveQuote:
    now = now or datetime.now(timezone.utc)
    cache = await market_service.load_one(db, instrument)
    item = market_service.market_item(cache, instrument, now)
    if instrument.category not in LIVE_CATEGORIES or item["freshness"] in FRESH:
        return LiveQuote(item, None)
    entry = await fetch_cached(instrument.provider_symbol, instrument.category == "commodity", fetch)
    if entry is None:   # no live quote either: the stored one (stale) or nulls
        return LiveQuote(item, None)
    return LiveQuote(_live_item(item, entry), entry.data)
