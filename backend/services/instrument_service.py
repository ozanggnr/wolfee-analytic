"""Loads the instrument registry from a seed list (DATABASE_CONTRACT §4.5.1, §4.6).

A seed needs the attributes of `InstrumentSeedLike` (symbol, exchange, provider_symbol,
currency, asset_class, name). Seeds from `services.universe` also carry `category`,
`quantity_unit` and `listed`; older seeds without them get the category and unit of
their exchange (the §4.5.1 back-fill table) and leave `is_active` alone.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from models import Instrument
from repositories import instrument_repository


class InstrumentSeedLike(Protocol):
    symbol: str
    exchange: str
    provider_symbol: str
    currency: str
    asset_class: str
    name: Optional[str]


@dataclass(frozen=True)
class SyncResult:
    inserted: int
    updated: int
    deactivated: tuple[str, ...] = ()   # "SYMBOL (category)" newly set inactive
    reactivated: tuple[str, ...] = ()   # back in their list


@dataclass(frozen=True)
class _Seed:
    symbol: str
    exchange: str
    provider_symbol: str
    currency: str
    asset_class: str
    name: Optional[str]
    category: str
    quantity_unit: str
    listed: Optional[bool]  # None: the seed says nothing about list membership


def _normalized(seed: InstrumentSeedLike) -> _Seed:
    """Upper-case identity fields so lookups (which match upper case) always find the row.
    Gold keeps its provider key as written (`gram_altin`, the turkish_gold key)."""
    from services.universe import EXCHANGE_CATEGORY

    exchange = seed.exchange.strip().upper()
    category = getattr(seed, "category", None)
    unit = getattr(seed, "quantity_unit", None)
    if category is None or unit is None:
        if exchange not in EXCHANGE_CATEGORY:
            raise ValueError(f"seed {seed.symbol!r} on {exchange} needs a category and quantity_unit")
        category, unit = EXCHANGE_CATEGORY[exchange]
    provider = seed.provider_symbol.strip()
    return _Seed(
        symbol=seed.symbol.strip().upper(),
        exchange=exchange,
        provider_symbol=provider if category == "gold_tr" else provider.upper(),
        currency=seed.currency.strip().upper(),
        asset_class=seed.asset_class.strip(),
        name=seed.name,
        category=category,
        quantity_unit=unit,
        listed=getattr(seed, "listed", None),
    )


def _refresh_descriptive_fields(row: Instrument, seed: _Seed) -> bool:
    """Update name and provider symbol only. Identity, currency, category and unit are
    fixed once transactions may reference the row (a deactivated row keeps its category)."""
    changed = False
    if seed.name and row.name != seed.name:
        row.name = seed.name
        changed = True
    if row.provider_symbol != seed.provider_symbol:
        row.provider_symbol = seed.provider_symbol
        changed = True
    return changed


async def sync_instruments(
    db: AsyncSession,
    seeds: Iterable[InstrumentSeedLike],
    *,
    list_driven_categories: Iterable[str] = (),
) -> SyncResult:
    """Insert missing instruments, refresh descriptive fields and apply list membership,
    in one transaction. Never deletes a row (ledgers reference instruments with RESTRICT).

    - A seed with ``listed`` sets ``is_active`` to it: a symbol that left its list becomes
      inactive (D10: hidden from the category list, still searchable and refreshed); a
      symbol back in its list becomes active again.
    - A row of a category in ``list_driven_categories`` that no seed names has left its
      list and is set inactive.

    Idempotent: a second run with the same seed changes nothing. Raises ValueError, before
    writing anything, if the seed lists one (symbol, exchange) twice.
    """
    normalized = [_normalized(seed) for seed in seeds]
    identities = [(seed.symbol, seed.exchange) for seed in normalized]
    if len(set(identities)) != len(identities):
        raise ValueError("instrument seed lists the same (symbol, exchange) more than once")

    rows = await instrument_repository.all_instruments(db)
    existing = {(row.symbol, row.exchange): row for row in rows}
    inserted = updated = 0
    deactivated: list[str] = []
    reactivated: list[str] = []
    for seed in normalized:
        row = existing.get((seed.symbol, seed.exchange))
        if row is None:
            db.add(Instrument(
                symbol=seed.symbol,
                exchange=seed.exchange,
                provider_symbol=seed.provider_symbol,
                name=seed.name,
                currency=seed.currency,
                asset_class=seed.asset_class,
                category=seed.category,
                quantity_unit=seed.quantity_unit,
                is_active=True if seed.listed is None else seed.listed,
            ))
            inserted += 1
            continue
        changed = _refresh_descriptive_fields(row, seed)
        if seed.listed is not None and row.is_active != seed.listed:
            row.is_active = seed.listed
            (reactivated if seed.listed else deactivated).append(f"{row.symbol} ({row.category})")
            changed = True
        updated += changed

    named = set(identities)
    driven = set(list_driven_categories)
    for row in rows:
        if row.category in driven and row.is_active and (row.symbol, row.exchange) not in named:
            row.is_active = False
            deactivated.append(f"{row.symbol} ({row.category})")
            updated += 1
    await db.commit()
    return SyncResult(inserted, updated, tuple(sorted(deactivated)), tuple(sorted(reactivated)))


async def sync_universe() -> SyncResult:
    """Apply the reviewed universe (services.universe) to the configured database."""
    from database import AsyncSessionLocal
    from services.universe import list_driven_categories, universe_seeds

    async with AsyncSessionLocal() as db:
        return await sync_instruments(db, universe_seeds(),
                                      list_driven_categories=list_driven_categories())


def main() -> None:
    """Command line: `python -m services.instrument_service`, run from backend/ after
    `alembic upgrade head` (the release command). Safe to run on every deploy."""
    import asyncio

    from services.universe import collisions, universe_seeds

    result = asyncio.run(sync_universe())
    print(f"instruments synced: {result.inserted} inserted, {result.updated} updated")
    if result.deactivated:
        print(f"set inactive (left their list, kept and still refreshed): {', '.join(result.deactivated)}")
    if result.reactivated:
        print(f"active again (back in their list): {', '.join(result.reactivated)}")
    found = collisions(universe_seeds())
    if found:
        print("symbols listed in more than one category (category required): "
              + ", ".join(f"{s} ({'/'.join(c)})" for s, c in found.items()))


if __name__ == "__main__":
    main()
