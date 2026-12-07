"""`GET /api/ai/lens/{symbol}?lens=<name>[&category=<c>]` (API_CONTRACT §8.2, REQ-45). No session needed."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

import database
from models import User
from security_middleware import get_client_ip, get_optional_user
from services import lens_service
from services.errors import NotFoundError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ai/lens", tags=["AI lenses"])


def _client_key(request: Request, user: Optional[User]) -> str:
    return f"user:{user.id}" if user is not None else f"ip:{get_client_ip(request)}"


@router.get("/{symbol}")
async def get_lens(
    symbol: str,
    request: Request,
    lens: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    user: Optional[User] = Depends(get_optional_user),
):
    from workers import _DB_WRITE_LOCK

    try:
        return await lens_service.lens_view(
            database.AsyncSessionLocal, _DB_WRITE_LOCK, symbol=symbol, lens=lens, category=category,
            client_key=_client_key(request, user))
    except lens_service.LensRequestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except lens_service.LensAmbiguous as exc:
        raise HTTPException(status_code=409, detail={"code": "ambiguous_symbol",
                                                     "categories": exc.categories}) from exc
    except lens_service.LensNotApplicableError as exc:
        raise HTTPException(status_code=422, detail={"code": "lens_not_applicable", "lens": exc.lens,
                                                     "category": exc.category}) from exc
    except lens_service.LensRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc),
                            headers={"Retry-After": str(exc.retry_after)}) from exc
    except Exception as exc:  # a defect, not the caller's input; never leak its text
        logger.exception("Lens %s for %s failed", lens, symbol)
        raise HTTPException(status_code=500, detail="The lens view is unavailable.") from exc
