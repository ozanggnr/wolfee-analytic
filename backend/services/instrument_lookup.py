"""Resolve a request's symbol to one instrument through the instruments table.

Used by the legacy chart and analyze routes (REQ-47 gaps). A symbol is matched on the
canonical ``symbol`` or on ``provider_symbol`` (``THYAO.IS``, ``BRK-B``), never by
appending a suffix. With ``category`` the match is limited to that category; without
it, a listed row wins over unlisted ones (D10), and a symbol listed in two categories
(GRAM: crypto and gold_tr) needs ``category``.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import INSTRUMENT_CATEGORIES, Instrument
from services.errors import ConflictError, NotFoundError, ServiceError


class InvalidCategory(ServiceError):
    """``category`` is not one of INSTRUMENT_CATEGORIES (400)."""


class AmbiguousSymbol(ConflictError):
    """The symbol exists in more than one category and none was given (409)."""

    def __init__(self, categories: list[str]):
        super().__init__("ambiguous_symbol")
        self.categories = categories


def check_category(category: Optional[str]) -> Optional[str]:
    if category is not None and category not in INSTRUMENT_CATEGORIES:
        raise InvalidCategory(f"category must be one of: {', '.join(INSTRUMENT_CATEGORIES)}")
    return category


async def resolve(db: AsyncSession, symbol: str, category: Optional[str]) -> Optional[Instrument]:
    """The instrument for ``symbol``; None when nothing matches and no category was given.

    Raises InvalidCategory, NotFoundError (a category was given but nothing matches in it)
    or AmbiguousSymbol.
    """
    check_category(category)
    wanted = symbol.strip().upper()
    query = select(Instrument).where(or_(Instrument.symbol == wanted,
                                         func.upper(Instrument.provider_symbol) == wanted))
    if category is not None:
        query = query.where(Instrument.category == category)
    rows = list((await db.scalars(query.order_by(Instrument.id))).all())
    if not rows:
        if category is not None:
            raise NotFoundError("Unknown symbol in this category.")
        return None
    if category is None and len({row.category for row in rows}) > 1:
        listed = [row for row in rows if row.is_active]
        if len({row.category for row in listed}) != 1:
            raise AmbiguousSymbol(sorted({row.category for row in rows}))
        rows = listed
    # Prefer the exact canonical symbol, then a listed row.
    rows.sort(key=lambda row: (row.symbol != wanted, not row.is_active, row.id))
    return rows[0]
