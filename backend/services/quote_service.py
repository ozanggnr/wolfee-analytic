"""Builds quant PriceQuotes from the latest-quote cache, with honest provenance.

The cache (`stock_data`) is filled by the refresh worker from yfinance and HTML
scrapes. None of them is an exchange real-time feed, so a quote is labelled
`delayed` at best and `stale` once it is older than QUOTE_DELAYED_MAX_AGE.
The cache records no provider per row, so `source` names the cache itself.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable, Mapping, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from models import Instrument, StockData
from quant.types import Freshness, PriceQuote
from repositories import quote_repository

QUOTE_SOURCE = "wolfee_quote_cache"
QUOTE_DELAYED_MAX_AGE = timedelta(hours=1)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def freshness_for(as_of: datetime, now: datetime) -> Freshness:
    return Freshness.DELAYED if now - as_of <= QUOTE_DELAYED_MAX_AGE else Freshness.STALE


def _price(row: StockData) -> Optional[Decimal]:
    """The cached float as the Decimal it prints as; None if unusable. Never a placeholder."""
    if row.price is None or row.price <= 0:
        return None
    try:
        price = Decimal(repr(float(row.price)))
    except (InvalidOperation, ValueError):
        return None
    return price if price.is_finite() else None


def _to_quote(key: str, row: StockData, now: datetime) -> Optional[PriceQuote]:
    price = _price(row)
    if price is None or row.updated_at is None or not row.currency:
        return None
    as_of = _as_utc(row.updated_at)
    return PriceQuote(
        symbol=key,
        price=price,
        currency=row.currency.strip(),
        as_of=as_of,
        freshness=freshness_for(as_of, now),
        source=QUOTE_SOURCE,
    )


CRYPTO_MARKET_TYPE = "CRYPTO"
CRYPTO, GOLD = "crypto", "gold_tr"


def _crypto_quote(key: str, row: StockData, now: datetime) -> Optional[PriceQuote]:
    """Crypto is marked at price_usdt (API_CONTRACT §8.4). A USD fallback quote is not
    used: USD is never treated as USDT, so the position is reported without a quote."""
    from services.market_service import freshness

    extra = row.extra_data or {}
    try:
        price = Decimal(extra["price_usdt"]) if extra.get("price_usdt") else None
        as_of = _as_utc(datetime.fromisoformat(extra["as_of"])) if extra.get("as_of") else None
    except (InvalidOperation, ValueError, TypeError):
        return None
    if price is None or price <= 0 or as_of is None:
        return None
    source = extra.get("source") or "binance"
    return PriceQuote(symbol=key, price=price, currency="USDT", as_of=as_of,
                      freshness=Freshness(freshness(CRYPTO, source, as_of, True, now)), source=source)


async def _crypto_quotes(db: AsyncSession, instruments: Mapping[str, Instrument],
                         now: datetime) -> dict[str, PriceQuote]:
    by_pair = {instrument.provider_symbol.upper(): key for key, instrument in instruments.items()}
    quotes = {}
    for row in await quote_repository.rows_for_symbols(db, by_pair, market_type=CRYPTO_MARKET_TYPE):
        key = by_pair.get((row.symbol or "").upper())
        if key is not None and key not in quotes:
            quote = _crypto_quote(key, row, now)
            if quote is not None:
                quotes[key] = quote
    return quotes


async def _gold_quotes(db: AsyncSession, instruments: Mapping[str, Instrument],
                       now: datetime) -> dict[str, PriceQuote]:
    """Gold is marked at the latest buying (alış) price (API_CONTRACT §8.4)."""
    from repositories import gold_repository
    from services.market_service import freshness

    keys = {instrument.id: key for key, instrument in instruments.items()}
    quotes = {}
    for instrument_id, snapshot in (await gold_repository.latest_snapshots(db, keys)).items():
        as_of = _as_utc(snapshot.captured_at)
        quotes[keys[instrument_id]] = PriceQuote(
            symbol=keys[instrument_id], price=Decimal(snapshot.buying_price), currency=snapshot.currency.strip(),
            as_of=as_of, freshness=Freshness(freshness(GOLD, snapshot.source, as_of, True, now)),
            source=snapshot.source)
    return quotes


async def latest_quotes(
    db: AsyncSession, instruments: Mapping[str, Instrument], now: datetime
) -> dict[str, PriceQuote]:
    """The newest usable cached quote per position key. Keys without one are absent.

    Crypto comes from its own cache rows (by pair), gold from its snapshots; the rest
    from the equity cache, which is keyed by bare symbol only. A spelling shared by two
    held instruments cannot be attributed to either, so it is not used for them.
    """
    by_category = {CRYPTO: {}, GOLD: {}, None: {}}
    for key, instrument in instruments.items():
        category = instrument.category if instrument.category in (CRYPTO, GOLD) else None
        by_category[category][key] = instrument
    quotes = await _crypto_quotes(db, by_category[CRYPTO], now)
    quotes.update(await _gold_quotes(db, by_category[GOLD], now))
    quotes.update(await _equity_quotes(db, by_category[None], now))
    return quotes


async def _equity_quotes(
    db: AsyncSession, instruments: Mapping[str, Instrument], now: datetime
) -> dict[str, PriceQuote]:
    owners: dict[str, set[str]] = {}
    for key, instrument in instruments.items():
        for spelling in (instrument.symbol, instrument.provider_symbol):
            owners.setdefault(spelling.upper(), set()).add(key)
    spellings = {spelling: next(iter(keys)) for spelling, keys in owners.items() if len(keys) == 1}

    quotes: dict[str, PriceQuote] = {}
    for row in await quote_repository.rows_for_symbols(db, spellings, exclude_market_type=CRYPTO_MARKET_TYPE):
        key = spellings.get((row.symbol or "").upper())
        if key is None or key in quotes:
            continue  # rows arrive newest first; keep the first usable one
        quote = _to_quote(key, row, now)
        if quote is not None:
            quotes[key] = quote
    return quotes
