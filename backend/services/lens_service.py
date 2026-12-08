"""`GET /api/ai/lens/{symbol}?lens=` (API_CONTRACT §8.2, REQ-45).

Agent 3's ``quant.lenses.compute_lens`` computes the facts and stance from stored
daily bars; ``ai.lenses.lens_response`` builds the body (and asks the model only to
rephrase). Both are synchronous and run in a worker thread.

Cache: one stored body per (instrument, lens) in ``ai_insights``, valid while the
instrument's latest stored daily bar is the one it was computed from, i.e. until
the next daily close is stored (§8.2 rule 7). Concurrent first requests generate
once. Generations are rate limited per user (per client IP when signed out);
cached answers are not counted.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import INSTRUMENT_CATEGORIES, AIInsight, Instrument, PriceHistory
from security_middleware import IPRateLimiter
from services.errors import ConflictError, NotFoundError, ServiceError

logger = logging.getLogger(__name__)

SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9]+(?:[.\-=][A-Za-z0-9]+)*$")   # API_CONTRACT §1.5
MAX_SYMBOL_LENGTH = 20
LENS_GENERATIONS_PER_MINUTE = 10
lens_rate_limiter = IPRateLimiter(window_seconds=60, max_requests=LENS_GENERATIONS_PER_MINUTE)

# ai_insights.insight_type is VARCHAR(20) and §8.2 allows no DDL; "lens:seykota-systematic-trend"
# is 29 characters, so that one lens is stored under a shorter code (reported to Agent 1).
INSIGHT_TYPES = {
    "darvas-box": "lens:darvas-box",
    "turtle-trading": "lens:turtle-trading",
    "seykota-systematic-trend": "lens:seykota",
    "minervini-vcp": "lens:minervini-vcp",
}

_generation_locks: dict[tuple[int, str], asyncio.Lock] = {}


class LensRequestError(ServiceError):
    """An invalid parameter (400)."""


class LensAmbiguous(ConflictError):
    def __init__(self, categories: list[str]):
        super().__init__("ambiguous_symbol")
        self.categories = categories


class LensNotApplicableError(ServiceError):
    def __init__(self, lens: str, category: str):
        super().__init__("lens_not_applicable")
        self.lens, self.category = lens, category


class LensRateLimited(ServiceError):
    def __init__(self, retry_after: int):
        super().__init__("Too many lens requests; try again shortly.")
        self.retry_after = retry_after


@dataclass(frozen=True)
class Request:
    symbol: str
    lens: str
    category: Optional[str]


def validate(symbol: str, lens: Optional[str], category: Optional[str]) -> Request:
    from quant.lenses import LENSES

    if lens not in LENSES:
        raise LensRequestError(f"lens must be one of: {', '.join(LENSES)}")
    if category is not None and category not in INSTRUMENT_CATEGORIES:
        raise LensRequestError(f"category must be one of: {', '.join(INSTRUMENT_CATEGORIES)}")
    if not symbol or len(symbol) > MAX_SYMBOL_LENGTH or not SYMBOL_PATTERN.match(symbol):
        raise LensRequestError("Invalid symbol.")
    return Request(symbol.upper(), lens, category)


async def resolve(db: AsyncSession, symbol: str, category: Optional[str]) -> Instrument:
    """The instrument by canonical symbol: within ``category`` if given; otherwise the
    listed one, or the single unlisted one (D10). Two categories without ``category``: 409."""
    rows = (await db.scalars(select(Instrument).where(Instrument.symbol == symbol))).all()
    if category is not None:
        rows = [row for row in rows if row.category == category]
    else:
        rows = [row for row in rows if row.is_active] or rows
    if not rows:
        raise NotFoundError("Unknown symbol.")
    if len(rows) > 1:
        raise LensAmbiguous(sorted({row.category for row in rows}))
    return rows[0]


async def daily_bars(db: AsyncSession, instrument_id: int) -> list:
    from quant.types import DailyBar

    rows = (await db.execute(
        select(PriceHistory.date, PriceHistory.close, PriceHistory.open, PriceHistory.high, PriceHistory.low,
               PriceHistory.volume)
        .where(PriceHistory.instrument_id == instrument_id).order_by(PriceHistory.date))).all()

    def number(value):
        return None if value is None else Decimal(value)

    return [DailyBar(date=row.date, close=Decimal(row.close), open=number(row.open), high=number(row.high),
                     low=number(row.low), volume=number(row.volume)) for row in rows]


def _inputs_day(body: dict) -> Optional[date]:
    value = body.get("inputs_as_of")
    return None if value is None else datetime.fromisoformat(value).date()


async def cached(db: AsyncSession, instrument: Instrument, lens: str, latest: Optional[date]) -> Optional[dict]:
    """The stored body for this instrument and lens if it was computed from ``latest``."""
    rows = (await db.scalars(
        select(AIInsight).where(AIInsight.insight_type == INSIGHT_TYPES[lens], AIInsight.symbol == instrument.symbol,
                                AIInsight.generated_by.is_not(None), AIInsight.insight_text.is_not(None))
        .order_by(AIInsight.id.desc()))).all()
    for row in rows:
        try:
            body = json.loads(row.insight_text)
        except ValueError:
            continue
        if body.get("category") == instrument.category and body.get("lens") == lens:
            return body if _inputs_day(body) == latest else None
    return None


async def store(db: AsyncSession, instrument: Instrument, lens: str, body: dict) -> None:
    """Replace the stored body of this (instrument, lens) with ``body``."""
    insight_type = INSIGHT_TYPES[lens]
    old = (await db.scalars(select(AIInsight).where(AIInsight.insight_type == insight_type,
                                                    AIInsight.symbol == instrument.symbol))).all()
    stale = [row.id for row in old if _category_of(row) in (instrument.category, None)]
    if stale:
        await db.execute(delete(AIInsight).where(AIInsight.id.in_(stale)))
    db.add(AIInsight(
        insight_type=insight_type, symbol=instrument.symbol, insight_text=json.dumps(body),
        generated_by=body["generated_by"], generated_at=datetime.fromisoformat(body["generated_at"]),
        inputs_as_of=None if body["inputs_as_of"] is None else datetime.fromisoformat(body["inputs_as_of"]),
        is_fallback=bool(body["is_fallback"])))


def _category_of(row: AIInsight) -> Optional[str]:
    try:
        return json.loads(row.insight_text or "").get("category")
    except (ValueError, AttributeError):
        return None


def _keep(body: dict) -> bool:
    """Whether ``body`` may be cached until the next daily close.

    A model answer, an insufficient-data view and the template of a server without a
    model key are final. The template served because a configured model failed
    (quota, timeout, bad output) is not: caching it kept the template up all day after
    the model had recovered (production, 2026-12-08)."""
    import ai_service

    return (not body.get("is_fallback") or body.get("stance") == "insufficient_data"
            or not ai_service.model_configured())


def _generate(lens: str, bars: list, instrument: Instrument, now: datetime) -> dict:
    from ai.lenses import lens_response
    from quant.lenses import compute_lens
    from services.ai_insight_service import generate_text

    result = compute_lens(lens, bars)
    return lens_response(result, symbol=instrument.symbol, category=instrument.category,
                         currency=instrument.currency.strip(), now=now, generate=generate_text)


async def lens_view(sessions, write_lock: asyncio.Lock, *, symbol: str, lens: Optional[str],
                    category: Optional[str], client_key: str, now: Optional[datetime] = None) -> dict:
    """The §8.2 body. No session is held during the model call."""
    from ai.lenses import LensNotApplicable
    from quant.lenses import applies_to

    request = validate(symbol, lens, category)
    async with sessions() as db:
        instrument = await resolve(db, request.symbol, request.category)
        if not applies_to(request.lens, instrument.category):
            raise LensNotApplicableError(request.lens, instrument.category)
        bars = await daily_bars(db, instrument.id)
        latest = bars[-1].date if bars else None
        body = await cached(db, instrument, request.lens, latest)
    if body is not None:
        return body

    key = (instrument.id, request.lens)
    lock = _generation_locks.setdefault(key, asyncio.Lock())
    async with lock:
        async with sessions() as db:
            body = await cached(db, instrument, request.lens, latest)
        if body is not None:
            return body
        allowed, retry_after = lens_rate_limiter.is_allowed(client_key)
        if not allowed:
            raise LensRateLimited(retry_after)
        try:
            body = await asyncio.to_thread(_generate, request.lens, bars, instrument,
                                           now or datetime.now(timezone.utc))
        except LensNotApplicable as exc:
            raise LensNotApplicableError(exc.lens, exc.category) from exc
        if not _keep(body):
            return body
        async with write_lock, sessions() as db:
            await store(db, instrument, request.lens, body)
            await db.commit()
    return body
