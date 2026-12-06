"""market_categories_crypto_gold

DATABASE_CONTRACT §4.5 (approved by the user 2026-12-05, REQ-42). Nothing is dropped or
renamed; four column types are widened and no stored value changes:

- instruments: category and quantity_unit (added nullable, back-filled from exchange,
  then NOT NULL with CHECKs), currency CHAR(3) -> VARCHAR(5), index (category, is_active)
- transactions: price NUMERIC(20,6) -> NUMERIC(28,12), currency CHAR(3) -> VARCHAR(5)
- price_history: open/high/low/close -> NUMERIC(28,12), volume -> NUMERIC(30,8),
  currency -> VARCHAR(5)
- new table gold_price_snapshots
- exchange_rates.source (nullable)

downgrade narrows the types back only when no row would lose digits or characters; it
raises instead of truncating (§4.5.2).

Revision ID: f5b1d9a3c742
Revises: e4a8c2f6b1d3
Create Date: 2026-12-06

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f5b1d9a3c742'
down_revision: Union[str, Sequence[str], None] = 'e4a8c2f6b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_big_id = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')

# Kept in step with models.INSTRUMENT_CATEGORIES / QUANTITY_UNITS; migrations do not import models.
_CATEGORY_CHECK = "category IN ('gold_tr', 'commodity', 'bist100', 'sp500', 'crypto')"
_UNIT_CHECK = "quantity_unit IN ('share', 'unit', 'piece', 'gram', 'troy_oz', 'coin')"

# §4.5.1 back-fill: exchange -> (category, asset_class, quantity_unit).
_BACKFILL = {
    'BIST': ('bist100', 'equity', 'share'),
    'US': ('sp500', 'equity', 'share'),
    'CMDTY': ('commodity', 'commodity', 'unit'),
}

_PRICE = sa.Numeric(28, 12)
_OLD_PRICE = sa.Numeric(20, 6)


def _backfill_instruments(bind) -> None:
    unknown = bind.execute(sa.text(
        "SELECT DISTINCT exchange FROM instruments WHERE exchange NOT IN ('BIST', 'US', 'CMDTY')"
    )).scalars().all()
    if unknown:
        raise RuntimeError(
            f"instruments with exchange {sorted(unknown)} have no category in DATABASE_CONTRACT "
            "§4.5.1; add them to the back-fill table before upgrading"
        )
    for exchange, (category, asset_class, unit) in _BACKFILL.items():
        bind.execute(
            sa.text("UPDATE instruments SET category = :c, asset_class = :a, quantity_unit = :u "
                    "WHERE exchange = :e"),
            {"c": category, "a": asset_class, "u": unit, "e": exchange},
        )


def upgrade() -> None:
    with op.batch_alter_table('instruments') as batch:
        batch.add_column(sa.Column('category', sa.String(length=10), nullable=True))
        batch.add_column(sa.Column('quantity_unit', sa.String(length=10), nullable=True))
    _backfill_instruments(op.get_bind())
    with op.batch_alter_table('instruments') as batch:
        batch.alter_column('category', existing_type=sa.String(length=10), nullable=False)
        batch.alter_column('quantity_unit', existing_type=sa.String(length=10), nullable=False)
        batch.alter_column('currency', existing_type=sa.CHAR(length=3), type_=sa.String(length=5),
                           existing_nullable=False)
        batch.create_check_constraint('ck_instruments_category', _CATEGORY_CHECK)
        batch.create_check_constraint('ck_instruments_quantity_unit', _UNIT_CHECK)
        batch.create_index('ix_instruments_category_active', ['category', 'is_active'])

    with op.batch_alter_table('transactions') as batch:
        batch.alter_column('price', existing_type=_OLD_PRICE, type_=_PRICE, existing_nullable=True)
        batch.alter_column('currency', existing_type=sa.CHAR(length=3), type_=sa.String(length=5),
                           existing_nullable=False)

    with op.batch_alter_table('price_history') as batch:
        for column in ('open', 'high', 'low'):
            batch.alter_column(column, existing_type=_OLD_PRICE, type_=_PRICE, existing_nullable=True)
        batch.alter_column('close', existing_type=_OLD_PRICE, type_=_PRICE, existing_nullable=False)
        batch.alter_column('volume', existing_type=sa.Numeric(24, 2), type_=sa.Numeric(30, 8),
                           existing_nullable=True)
        batch.alter_column('currency', existing_type=sa.CHAR(length=3), type_=sa.String(length=5),
                           existing_nullable=False)

    op.create_table(
        'gold_price_snapshots',
        sa.Column('id', _big_id, autoincrement=True, nullable=False),
        sa.Column('instrument_id', sa.Integer(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('buying_price', sa.Numeric(20, 6), nullable=False),
        sa.Column('selling_price', sa.Numeric(20, 6), nullable=False),
        sa.Column('change_pct', sa.Numeric(10, 4), nullable=True),
        sa.Column('currency', sa.String(length=5), nullable=False),
        sa.Column('source', sa.String(length=30), nullable=False),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['instrument_id'], ['instruments.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('instrument_id', 'date', name='uq_gold_snapshot_instrument_date'),
        sa.CheckConstraint('buying_price > 0 AND selling_price > 0', name='ck_gold_snapshot_prices'),
    )

    with op.batch_alter_table('exchange_rates') as batch:
        batch.add_column(sa.Column('source', sa.String(length=30), nullable=True))


# Rows the narrower types cannot hold (§4.5.2). Each query counts offending rows.
_DOWNGRADE_BLOCKERS = (
    ("instruments in category crypto or gold_tr",
     "SELECT count(*) FROM instruments WHERE category IN ('crypto', 'gold_tr') "
     "OR exchange IN ('CRYPTO', 'TR_GOLD')"),
    ("currency codes longer than 3 letters (e.g. USDT)",
     "SELECT (SELECT count(*) FROM instruments WHERE length(currency) > 3)"
     " + (SELECT count(*) FROM transactions WHERE length(currency) > 3)"
     " + (SELECT count(*) FROM price_history WHERE length(currency) > 3)"),
    ("prices with more than 6 decimals",
     "SELECT (SELECT count(*) FROM transactions WHERE price IS NOT NULL AND price <> round(price, 6))"
     " + (SELECT count(*) FROM price_history WHERE close <> round(close, 6)"
     " OR open <> round(open, 6) OR high <> round(high, 6) OR low <> round(low, 6))"),
    ("volumes with more than 2 decimals",
     "SELECT count(*) FROM price_history WHERE volume <> round(volume, 2)"),
)


def _refuse_lossy_downgrade(bind) -> None:
    problems = []
    for what, query in _DOWNGRADE_BLOCKERS:
        count = bind.execute(sa.text(query)).scalar() or 0
        if count:
            problems.append(f"{count} row(s): {what}")
    if problems:
        raise RuntimeError(
            "refusing to downgrade f5b1d9a3c742: the narrower column types would lose data ("
            + "; ".join(problems)
            + "). Remove or migrate those rows first; nothing was changed."
        )


def downgrade() -> None:
    _refuse_lossy_downgrade(op.get_bind())

    with op.batch_alter_table('exchange_rates') as batch:
        batch.drop_column('source')

    op.drop_table('gold_price_snapshots')

    with op.batch_alter_table('price_history') as batch:
        batch.alter_column('currency', existing_type=sa.String(length=5), type_=sa.CHAR(length=3),
                           existing_nullable=False)
        batch.alter_column('volume', existing_type=sa.Numeric(30, 8), type_=sa.Numeric(24, 2),
                           existing_nullable=True)
        batch.alter_column('close', existing_type=_PRICE, type_=_OLD_PRICE, existing_nullable=False)
        for column in ('low', 'high', 'open'):
            batch.alter_column(column, existing_type=_PRICE, type_=_OLD_PRICE, existing_nullable=True)

    with op.batch_alter_table('transactions') as batch:
        batch.alter_column('currency', existing_type=sa.String(length=5), type_=sa.CHAR(length=3),
                           existing_nullable=False)
        batch.alter_column('price', existing_type=_PRICE, type_=_OLD_PRICE, existing_nullable=True)

    with op.batch_alter_table('instruments') as batch:
        batch.drop_index('ix_instruments_category_active')
        batch.drop_constraint('ck_instruments_quantity_unit', type_='check')
        batch.drop_constraint('ck_instruments_category', type_='check')
        batch.alter_column('currency', existing_type=sa.String(length=5), type_=sa.CHAR(length=3),
                           existing_nullable=False)
        batch.drop_column('quantity_unit')
        batch.drop_column('category')
