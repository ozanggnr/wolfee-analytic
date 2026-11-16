from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

import os
import sys

# Ensure backend directory is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from database import Base, DATABASE_URL, engine_kwargs
import models

# Set target metadata for alembic autogenerate
target_metadata = Base.metadata

# Convert async URLs to sync equivalents for standard alembic migration runs
sync_url = DATABASE_URL
if "postgresql+asyncpg://" in sync_url:
    # Name the driver: SQLAlchemy 2.1 maps a bare postgresql:// to psycopg 3, but
    # requirements.txt installs psycopg2-binary.
    sync_url = sync_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    # database.py moved sslmode out of the URL for asyncpg; give it back to libpq.
    sslmode = engine_kwargs.get("connect_args", {}).get("ssl")
    if sslmode:
        sync_url += ("&" if "?" in sync_url else "?") + f"sslmode={sslmode}"
elif "sqlite+aiosqlite:///" in sync_url:
    sync_url = sync_url.replace("sqlite+aiosqlite:///", "sqlite:///")

config.set_main_option("sqlalchemy.url", sync_url)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
