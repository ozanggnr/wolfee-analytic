"""Ledger rules: append and void only, scoped to the caller's portfolio.

This module stores what the user recorded. It does no portfolio arithmetic:
holdings, cost basis and profit or loss are derived from these rows by the quant layer.
Before a write is committed, the whole ledger including the new row is replayed by
the quant layer, so a write that would make the ledger unreplayable (selling more
than is held, now or at any earlier date) is rejected instead of stored.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models import Instrument, Transaction
from repositories import instrument_repository, transaction_repository
from schemas.common import Page
from schemas.transaction import CRYPTO_CURRENCIES, TransactionCreate, TransactionOut
from services import ledger_adapter, portfolio_service
from services.errors import ConflictError, InvalidInputError, NotFoundError, is_unique_violation

ONE = Decimal(1)
SOURCE_MANUAL = "manual"
# The instrument's own currency is the only valid trade currency for these types.
INSTRUMENT_CURRENCY_TYPES = frozenset({"BUY", "SELL", "SPLIT"})

NOT_FOUND = "Transaction not found."
ALREADY_VOIDED = "This transaction has already been voided."
REVERSAL_NOT_VOIDABLE = "A reversal cannot be voided. Record the transaction again instead."
# API_CONTRACT §8.4: quantity rules by quantity_unit on BUY / SELL.
WHOLE_UNITS = frozenset({"piece"})
MAX_QUANTITY_PLACES = {"gram": 3}
NO_INCOME_CATEGORIES = frozenset({"crypto", "gold_tr"})
CRYPTO_CATEGORY = "crypto"
WHOLE_PIECES = "Gold coins are recorded in whole pieces."
LEDGER_FULL = (
    f"This portfolio has reached the limit of {ledger_adapter.MAX_TRANSACTIONS_PER_PORTFOLIO} transactions."
)


async def _ensure_ledger_accepts(
    db: AsyncSession, user_id: int, portfolio_id: int, candidate: Transaction, *, enforce_cap: bool
) -> None:
    """Reject `candidate` if the ledger is full or would no longer replay with it.

    The size cap applies to new entries only, so a full ledger can still be corrected by voids.

    Called while load_writable holds the portfolio row lock, so concurrent writes to
    one portfolio are checked one at a time on Postgres.
    """
    rows = await transaction_repository.all_for_portfolio(db, user_id, portfolio_id)
    if enforce_cap and len(rows) >= ledger_adapter.MAX_TRANSACTIONS_PER_PORTFOLIO:
        raise ConflictError(LEDGER_FULL)
    next_id = max((row.id for row in rows), default=0) + 1  # new rows get the highest id
    ledger = [ledger_adapter.to_quant(row) for row in rows]
    ledger.append(ledger_adapter.to_quant(candidate, id_override=next_id))
    reason = await ledger_adapter.first_replay_error(ledger)
    if reason is not None:
        raise ConflictError(f"The ledger would become inconsistent: {reason}")


def _to_schema(row: Transaction, voided_by: Optional[int] = None) -> TransactionOut:
    instrument = row.instrument
    return TransactionOut(
        id=row.id,
        portfolio_id=row.portfolio_id,
        type=row.type,
        symbol=instrument.symbol if instrument else None,
        exchange=instrument.exchange if instrument else None,
        quantity=row.quantity,
        price=row.price,
        fee=row.fee,
        currency=row.currency,
        fx_rate_to_base=row.fx_rate_to_base,
        trade_date=row.trade_date,
        executed_at=row.executed_at,
        note=row.note,
        source=row.source,
        voids_transaction_id=row.voids_transaction_id,
        voided_by_transaction_id=voided_by,
        created_at=row.created_at,
    )


async def _resolve_instrument(db: AsyncSession, symbol: str, exchange: Optional[str]) -> Instrument:
    """Exactly one instrument, or an error. A symbol is never guessed.

    Listed instruments first; an unlisted one (outside its category's current list)
    is still tradable when nothing listed matches (D10).
    """
    matches = await instrument_repository.find_active(db, symbol, exchange)
    if not matches:
        matches = await instrument_repository.find_active(db, symbol, exchange, active=False)
    if not matches:
        where = f" on {exchange}" if exchange else ""
        raise InvalidInputError(f"Unknown instrument: {symbol}{where}.")
    if len(matches) > 1:
        exchanges = ", ".join(sorted({match.exchange for match in matches}))
        raise InvalidInputError(f"{symbol} is listed on several exchanges ({exchanges}); specify exchange.")
    return matches[0]


def _trade_currency(payload: TransactionCreate, instrument: Optional[Instrument]) -> str:
    if instrument is None:
        return payload.currency  # the schema guarantees it is present without a symbol
    if payload.currency is None:
        return instrument.currency
    if payload.type in INSTRUMENT_CURRENCY_TYPES and payload.currency != instrument.currency:
        raise InvalidInputError(
            f"{instrument.symbol} trades in {instrument.currency}, not {payload.currency}."
        )
    return payload.currency


def _decimal_places(value: Decimal) -> int:
    exponent = value.normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def _check_asset_rules(payload: TransactionCreate, instrument: Optional[Instrument], currency: str) -> None:
    """API_CONTRACT §8.4: units, USDT for crypto only, no dividends or splits on crypto and gold."""
    category = instrument.category if instrument is not None else None
    if currency in CRYPTO_CURRENCIES and category != CRYPTO_CATEGORY:
        raise InvalidInputError(f"{currency} is only accepted for crypto.")
    if instrument is None:
        return
    if category in NO_INCOME_CATEGORIES and payload.type in {"DIVIDEND", "SPLIT"}:
        raise InvalidInputError(f"{payload.type} is not recorded for {instrument.symbol} ({category}).")
    if payload.type not in {"BUY", "SELL"}:
        return
    unit = instrument.quantity_unit
    if unit in WHOLE_UNITS and (payload.quantity < ONE or _decimal_places(payload.quantity) > 0):
        raise InvalidInputError(WHOLE_PIECES)
    places = MAX_QUANTITY_PLACES.get(unit)
    if places is not None and _decimal_places(payload.quantity) > places:
        raise InvalidInputError(f"Quantities in {unit}s take at most {places} decimals.")


def _fx_rate_to_base(given: Optional[Decimal], currency: str, base_currency: str) -> Optional[Decimal]:
    """The rate stored with the row. A missing foreign rate stays unknown; it is never looked up."""
    if currency != base_currency:
        return given
    if given is not None and given != ONE:
        raise InvalidInputError(
            f"fx_rate_to_base must be 1 when the trade currency equals the base currency ({base_currency})."
        )
    return ONE


async def list_transactions(
    db: AsyncSession, user_id: int, portfolio_id: int, *, limit: int, offset: int
) -> Page[TransactionOut]:
    await portfolio_service.load_owned(db, user_id, portfolio_id)
    rows, total = await transaction_repository.list_for_portfolio(
        db, user_id, portfolio_id, limit=limit, offset=offset
    )
    reversals = await transaction_repository.reversals_of(db, [row.id for row in rows])
    items = [_to_schema(row, reversals.get(row.id)) for row in rows]
    return Page[TransactionOut](items=items, total=total, limit=limit, offset=offset)


async def record_transaction(
    db: AsyncSession, user_id: int, portfolio_id: int, payload: TransactionCreate
) -> TransactionOut:
    portfolio = await portfolio_service.load_writable(db, user_id, portfolio_id)
    instrument = (
        await _resolve_instrument(db, payload.symbol, payload.exchange) if payload.symbol else None
    )
    currency = _trade_currency(payload, instrument)
    _check_asset_rules(payload, instrument, currency)
    row = Transaction(
        portfolio_id=portfolio.id,
        instrument=instrument,
        type=payload.type,
        quantity=payload.quantity,
        price=payload.price,
        fee=payload.fee,
        currency=currency,
        fx_rate_to_base=_fx_rate_to_base(payload.fx_rate_to_base, currency, portfolio.base_currency),
        trade_date=payload.trade_date,
        executed_at=payload.executed_at,
        note=payload.note,
        source=SOURCE_MANUAL,
        created_at=datetime.now(timezone.utc),
        created_by_user_id=user_id,
    )
    await _ensure_ledger_accepts(db, user_id, portfolio.id, row, enforce_cap=True)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_schema(row)


async def void_transaction(
    db: AsyncSession, user_id: int, portfolio_id: int, transaction_id: int, note: Optional[str]
) -> TransactionOut:
    """Append a reversal row. The original row is never edited or deleted."""
    portfolio = await portfolio_service.load_writable(db, user_id, portfolio_id)
    original = await transaction_repository.get_in_portfolio(db, user_id, portfolio.id, transaction_id)
    if original is None:
        raise NotFoundError(NOT_FOUND)
    if original.voids_transaction_id is not None:
        raise ConflictError(REVERSAL_NOT_VOIDABLE)
    if await transaction_repository.reversals_of(db, [original.id]):
        raise ConflictError(ALREADY_VOIDED)

    reversal = Transaction(
        portfolio_id=original.portfolio_id,
        instrument=original.instrument,
        type=original.type,
        quantity=original.quantity,
        price=original.price,
        fee=original.fee,
        currency=original.currency,
        fx_rate_to_base=original.fx_rate_to_base,
        trade_date=original.trade_date,
        executed_at=original.executed_at,
        note=note,
        source=SOURCE_MANUAL,
        voids_transaction_id=original.id,
        created_at=datetime.now(timezone.utc),
        created_by_user_id=user_id,
    )
    await _ensure_ledger_accepts(db, user_id, portfolio.id, reversal, enforce_cap=False)
    db.add(reversal)
    try:
        await db.commit()
    except IntegrityError as exc:  # a concurrent request voided it first
        await db.rollback()
        if not is_unique_violation(
            exc, "uq_transactions_voids_transaction_id", "transactions.voids_transaction_id"
        ):
            raise
        raise ConflictError(ALREADY_VOIDED) from exc
    await db.refresh(reversal)
    return _to_schema(reversal)
