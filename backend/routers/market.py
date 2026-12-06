"""Market browse and search across the five categories (API_CONTRACT §8.1). No session."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from services import market_service

router = APIRouter(prefix="/api/v1/market", tags=["Market"])


@router.get("")
async def get_market(
    category: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    sort: Optional[str] = Query(None),
    limit: Optional[str] = Query(None),
    offset: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Parameters arrive as text so every invalid value is a 400 (§8.1), not FastAPI's 422."""
    try:
        return await market_service.list_market(db, category=category, q=q, sort=sort, limit=limit, offset=offset)
    except market_service.MarketQueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/categories")
async def get_categories(db: AsyncSession = Depends(get_db)):
    return await market_service.categories(db)
