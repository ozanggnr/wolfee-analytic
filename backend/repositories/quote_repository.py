"""Read-only access to the latest-quote cache (`stock_data`, written by workers.py)."""
from __future__ import annotations

from typing import Iterable, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import StockData


async def rows_for_symbols(db: AsyncSession, symbols: Iterable[str], *, market_type: Optional[str] = None,
                           exclude_market_type: Optional[str] = None) -> Sequence[StockData]:
    """Cached rows whose symbol is any of `symbols`, newest first, optionally of one
    `market_type` or without `exclude_market_type` (crypto pairs never price an equity).

    BIST rows may be stored as `THYAO` or `THYAO.IS` (DATABASE_CONTRACT §2.6), so
    callers pass both spellings and pick the newest row per instrument.
    """
    wanted = sorted(set(symbols))
    if not wanted:
        return []
    query = select(StockData).where(StockData.symbol.in_(wanted))
    if market_type is not None:
        query = query.where(StockData.market_type == market_type)
    if exclude_market_type is not None:
        query = query.where((StockData.market_type != exclude_market_type) | StockData.market_type.is_(None))
    rows = await db.scalars(query.order_by(StockData.updated_at.desc(), StockData.id.desc()))
    return rows.all()
