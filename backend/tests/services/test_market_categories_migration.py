"""REQ-42, DATABASE_CONTRACT §4.5.6: the market-categories migration (f5b1d9a3c742).

Runs alembic as a subprocess, the way the release command does. SQLite always runs
(a temporary file). PostgreSQL runs when WOLFEE_TEST_MIGRATION_POSTGRES_URL names an
empty, disposable database (TESTING §2.1: wolfee_migrations_agent2); the tests drop
and recreate its schema.
"""
import asyncio
import os
import subprocess
import sys
from decimal import Decimal

import pytest
import sqlalchemy as sa

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BEFORE = "e4a8c2f6b1d3"
THIS = "f5b1d9a3c742"
PG_URL = os.getenv("WOLFEE_TEST_MIGRATION_POSTGRES_URL")


def alembic(url: str, *args: str, ok: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": url}, capture_output=True, text=True, timeout=180,
    )
    if ok:
        assert result.returncode == 0, result.stdout + result.stderr
    return result


def _pg_sync(url: str) -> str:
    return url.replace("postgresql://", "postgresql+psycopg2://", 1)


def _reset_pg_schema() -> None:
    engine = sa.create_engine(_pg_sync(PG_URL))
    with engine.begin() as connection:
        connection.execute(sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    engine.dispose()


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request, tmp_path):
    """(alembic URL, sync SQLAlchemy URL) of an empty database at revision BEFORE."""
    if request.param == "sqlite":
        path = (tmp_path / "migration.db").as_posix()
        url, sync_url = f"sqlite+aiosqlite:///{path}", f"sqlite:///{path}"
    else:
        if not PG_URL:
            pytest.skip("WOLFEE_TEST_MIGRATION_POSTGRES_URL not set")
        _reset_pg_schema()
        url, sync_url = PG_URL, _pg_sync(PG_URL)
    alembic(url, "upgrade", BEFORE)
    return url, sync_url


def run(sync_url: str, statement: str, params=None):
    engine = sa.create_engine(sync_url)
    try:
        with engine.begin() as connection:
            result = connection.execute(sa.text(statement), params or {})
            return result.all() if result.returns_rows else None
    finally:
        engine.dispose()


def insert_old_instrument(sync_url, symbol, exchange, provider, currency, asset_class):
    run(sync_url, "INSERT INTO instruments (symbol, exchange, provider_symbol, currency, asset_class, "
                  "is_active) VALUES (:s, :e, :p, :c, :a, true)",
        params={"s": symbol, "e": exchange, "p": provider, "c": currency, "a": asset_class})


def insert_usdt_crypto(sync_url):
    run(sync_url,
        "INSERT INTO instruments (symbol, exchange, provider_symbol, currency, asset_class, is_active, "
        "category, quantity_unit) VALUES ('SHIB', 'CRYPTO', 'SHIBUSDT', 'USDT', 'crypto', true, 'crypto', 'coin')")


def test_upgrade_back_fills_exactly_the_contract_table(database):
    url, sync_url = database
    insert_old_instrument(sync_url, "THYAO", "BIST", "THYAO.IS", "TRY", "equity")
    insert_old_instrument(sync_url, "AAPL", "US", "AAPL", "USD", "equity")
    insert_old_instrument(sync_url, "GC=F", "CMDTY", "GC=F", "USD", "commodity")

    alembic(url, "upgrade", THIS)

    rows = run(sync_url, "SELECT exchange, category, asset_class, quantity_unit, currency, is_active "
                         "FROM instruments ORDER BY exchange")
    assert [tuple(row) for row in rows] == [
        ("BIST", "bist100", "equity", "share", "TRY", True),
        ("CMDTY", "commodity", "commodity", "unit", "USD", True),
        ("US", "sp500", "equity", "share", "USD", True),
    ]


def test_upgrade_refuses_an_exchange_without_a_category(database):
    url, sync_url = database
    insert_old_instrument(sync_url, "USDTRY=X", "FX", "USDTRY=X", "TRY", "fx")

    result = alembic(url, "upgrade", THIS, ok=False)

    assert result.returncode != 0
    assert "no category" in result.stdout + result.stderr


def test_checks_reject_unknown_category_and_unit(database):
    url, sync_url = database
    alembic(url, "upgrade", THIS)
    insert = ("INSERT INTO instruments (symbol, exchange, provider_symbol, currency, asset_class, is_active, "
              "category, quantity_unit) VALUES ('X', 'CRYPTO', 'XUSDT', 'USDT', 'crypto', true, :c, :u)")

    with pytest.raises(sa.exc.IntegrityError):
        run(sync_url, insert, params={"c": "forex", "u": "coin"})
    with pytest.raises(sa.exc.IntegrityError):
        run(sync_url, insert, params={"c": "crypto", "u": "lot"})
    run(sync_url, insert, params={"c": "crypto", "u": "coin"})  # USDT fits the widened currency


def test_downgrade_refuses_when_a_usdt_row_exists_and_changes_nothing(database):
    url, sync_url = database
    alembic(url, "upgrade", THIS)
    insert_usdt_crypto(sync_url)

    result = alembic(url, "downgrade", BEFORE, ok=False)

    assert result.returncode != 0
    assert "refusing to downgrade" in result.stdout + result.stderr
    assert run(sync_url, "SELECT count(*) FROM instruments WHERE currency = 'USDT'")[0][0] == 1
    assert alembic(url, "current").stdout.strip().startswith(THIS)


def test_downgrade_refuses_a_price_with_seven_decimals(database):
    url, sync_url = database
    insert_old_instrument(sync_url, "AAPL", "US", "AAPL", "USD", "equity")
    alembic(url, "upgrade", THIS)
    run(sync_url, "INSERT INTO price_history (instrument_id, date, close, currency, source) "
                  "SELECT id, '2026-12-01', 1.1234567, 'USD', 'yfinance' FROM instruments")

    result = alembic(url, "downgrade", BEFORE, ok=False)

    assert result.returncode != 0
    assert "more than 6 decimals" in result.stdout + result.stderr


def test_downgrade_without_new_data_restores_the_old_schema(database):
    url, sync_url = database
    insert_old_instrument(sync_url, "AAPL", "US", "AAPL", "USD", "equity")
    alembic(url, "upgrade", THIS)

    alembic(url, "downgrade", BEFORE)

    engine = sa.create_engine(sync_url)
    try:
        inspector = sa.inspect(engine)
        assert "gold_price_snapshots" not in inspector.get_table_names()
        assert {c["name"] for c in inspector.get_columns("instruments")}.isdisjoint({"category", "quantity_unit"})
        assert "source" not in {c["name"] for c in inspector.get_columns("exchange_rates")}
    finally:
        engine.dispose()


@pytest.mark.skipif(not PG_URL, reason="WOLFEE_TEST_MIGRATION_POSTGRES_URL not set")
def test_twelve_decimals_round_trip_through_asyncpg():
    from sqlalchemy.ext.asyncio import create_async_engine

    _reset_pg_schema()
    alembic(PG_URL, "upgrade", "head")
    insert_usdt_crypto(_pg_sync(PG_URL))
    value = Decimal("0.000012345678")

    async def round_trip():
        engine = create_async_engine(PG_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
        try:
            async with engine.begin() as connection:
                await connection.execute(sa.text(
                    "INSERT INTO price_history (instrument_id, date, close, currency, source) "
                    "SELECT id, '2026-12-01', :v, 'USDT', 'binance' FROM instruments"), {"v": value})
                return (await connection.execute(sa.text("SELECT close FROM price_history"))).scalar_one()
        finally:
            await engine.dispose()

    assert asyncio.run(round_trip()) == value
