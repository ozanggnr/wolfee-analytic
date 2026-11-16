"""DATABASE_URL sslmode handling for asyncpg (Fly Postgres gives sslmode=disable)."""
import pytest

from database import asyncpg_ssl_args

BASE = "postgresql+asyncpg://u:p@db.flycast:5432/app"


def test_sslmode_disable_is_kept_not_upgraded_to_require():
    url, args = asyncpg_ssl_args(BASE + "?sslmode=disable")
    assert url == BASE
    assert args == {"ssl": "disable"}


def test_sslmode_require_is_kept():
    assert asyncpg_ssl_args(BASE + "?sslmode=require") == (BASE, {"ssl": "require"})


def test_other_query_params_survive():
    url, args = asyncpg_ssl_args(BASE + "?sslmode=disable&application_name=wolfee")
    assert url == BASE + "?application_name=wolfee"
    assert args == {"ssl": "disable"}
    url, args = asyncpg_ssl_args(BASE + "?application_name=wolfee&sslmode=verify-full")
    assert url == BASE + "?application_name=wolfee"
    assert args == {"ssl": "verify-full"}


def test_no_sslmode_leaves_asyncpg_default():
    assert asyncpg_ssl_args(BASE) == (BASE, {})


def test_unknown_sslmode_is_rejected():
    with pytest.raises(ValueError):
        asyncpg_ssl_args(BASE + "?sslmode=bogus")
