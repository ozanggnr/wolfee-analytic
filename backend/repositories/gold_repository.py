"""Queries on `gold_price_snapshots` (DATABASE_CONTRACT §4.5.3). Not user-owned."""
from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import GoldPriceSnapshot


async def latest_snapshots(db: AsyncSession,
                           instrument_ids: Optional[Iterable[int]] = None) -> dict[int, GoldPriceSnapshot]:
    """The latest day's snapshot per gold instrument (all of them when ``instrument_ids`` is None)."""
    latest = select(GoldPriceSnapshot.instrument_id, func.max(GoldPriceSnapshot.date).label("day"))
    if instrument_ids is not None:
        ids = list(instrument_ids)
        if not ids:
            return {}
        latest = latest.where(GoldPriceSnapshot.instrument_id.in_(ids))
    latest = latest.group_by(GoldPriceSnapshot.instrument_id).subquery()
    rows = (await db.scalars(select(GoldPriceSnapshot).join(
        latest, (GoldPriceSnapshot.instrument_id == latest.c.instrument_id)
        & (GoldPriceSnapshot.date == latest.c.day)))).all()
    return {row.instrument_id: row for row in rows}
