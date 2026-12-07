"""`GET /api/v1/market` and `/api/v1/market/categories` (API_CONTRACT §8.1, D10).

Served from the cache tables (`instruments`, `stock_data`, `gold_price_snapshots`,
`exchange_rates`); never calls a provider. The universe is small (~750 instruments),
so a request reads the whole of it and filters, folds and sorts in Python: one code
path for SQLite and PostgreSQL, and Turkish case folding that SQL `lower()` lacks.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import INSTRUMENT_CATEGORIES, ExchangeRate, GoldPriceSnapshot, Instrument, StockData
from repositories import gold_repository
from services import refresh_schedule as schedule
from services.errors import ServiceError

LABELS = {"gold_tr": "Turkish gold", "commodity": "Commodities", "bist100": "BIST 100", "sp500": "S&P 500",
          "crypto": "Crypto"}
MARKET_TYPES = {"bist100": "BIST", "sp500": "GLOBAL", "commodity": "COMMODITY", "crypto": "CRYPTO"}
MARKETS = {"bist100": schedule.BIST, "sp500": schedule.US, "commodity": schedule.COMMODITIES}
SORTS = ("symbol", "name", "change_pct_desc", "change_pct_asc")
DEFAULT_LIMIT, MAX_LIMIT, MAX_QUERY = 50, 200, 40
CLOSED_STALE_AFTER = timedelta(days=4)   # a closed market's last quote older than a long weekend
CRYPTO_TRY_PLACES = Decimal("0.00000001")
REALTIME_SOURCES = frozenset({"binance"})


class MarketQueryError(ServiceError):
    """An invalid query parameter; the router answers 400."""


# ------------------------------------------------------------------ text
def fold(text: str) -> str:
    """Case- and accent-insensitive key; Turkish İ/ı/I/i fold together."""
    text = text.replace("İ", "i").replace("ı", "i").replace("I", "i").lower()
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _dec(value) -> Optional[str]:
    """A cached float or Decimal as a plain decimal string; None stays None."""
    if value is None:
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(repr(float(value)))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return format(number, "f") if number.is_finite() else None


def _iso(moment: Optional[datetime]) -> Optional[str]:
    if moment is None:
        return None
    aware = moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment
    return aware.astimezone(timezone.utc).isoformat()


def _utc(moment: Optional[datetime]) -> Optional[datetime]:
    if moment is None:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


# ------------------------------------------------------------------ freshness
def freshness(category: str, source: str, as_of: Optional[datetime], listed: bool, now: datetime) -> str:
    """§8.1: binance realtime, others delayed; older than 2 × the market's refresh
    interval while it is open: stale; a closed market's last quote: end_of_day."""
    if as_of is None:
        return "stale"
    if category == "crypto":
        is_open, minutes = True, schedule.CRYPTO_MINUTES
    elif category == "gold_tr":
        is_open, minutes = schedule.gold_fx_active(now), schedule.GOLD_FX_MINUTES
    else:
        market = MARKETS[category]
        is_open = market.is_open(now.astimezone(market.tz))
        minutes = market.listed_minutes if listed else (market.unlisted_minutes or market.listed_minutes)
    age = now - as_of
    if not is_open:
        return "end_of_day" if age <= CLOSED_STALE_AFTER else "stale"
    if age > timedelta(minutes=2 * minutes):
        return "stale"
    return "realtime" if source in REALTIME_SOURCES else "delayed"


CATEGORY_OF_MARKET_TYPE = {**{market_type: category for category, market_type in MARKET_TYPES.items()},
                           "US": "sp500", "BIST100": "bist100"}


def quote_freshness(market_type: Optional[str], updated_at: Optional[datetime], now: Optional[datetime] = None,
                    *, source: Optional[str] = None, listed: bool = True) -> dict:
    """``as_of`` and ``freshness`` (§8.1 labels) for a ``stock_data`` quote, for routes
    outside /api/v1/market (watchlist, opportunities). Unknown market types count as US."""
    now = now or datetime.now(timezone.utc)
    category = CATEGORY_OF_MARKET_TYPE.get((market_type or "GLOBAL").upper(), "sp500")
    source = source or ("binance" if category == "crypto" else "yfinance")
    as_of = _utc(updated_at)
    return {"as_of": _iso(as_of), "freshness": freshness(category, source, as_of, listed, now)}


def rate_freshness(rate: ExchangeRate, now: Optional[datetime] = None) -> dict:
    """``as_of`` and ``freshness`` for an exchange rate: Binance's USDT/TRY follows the crypto
    rules (realtime, every 5 min); other rates the gold/FX refresh (30 min, Istanbul hours)."""
    now = now or datetime.now(timezone.utc)
    as_of = _utc(rate.updated_at)
    if rate.source == "binance":
        return {"as_of": _iso(as_of), "freshness": freshness("crypto", "binance", as_of, True, now)}
    return {"as_of": _iso(as_of), "freshness": freshness("gold_tr", rate.source or "tcmb", as_of, True, now)}


# ------------------------------------------------------------------ loading
@dataclass
class Cache:
    instruments: list
    stock: dict          # (market_type, SYMBOL) -> StockData (newest)
    gold: dict           # instrument_id -> GoldPriceSnapshot (latest day)
    rates: dict          # pair -> Decimal (selling)


async def load(db: AsyncSession) -> Cache:
    instruments = (await db.scalars(select(Instrument))).all()
    stock = {}
    rows = (await db.scalars(select(StockData).order_by(StockData.updated_at.asc(), StockData.id.asc()))).all()
    for row in rows:   # oldest first, so the newest row per key wins
        if row.symbol:
            stock[(row.market_type, row.symbol.upper())] = row
    gold = await gold_repository.latest_snapshots(db)
    rates = {}
    for rate in (await db.scalars(select(ExchangeRate).where(ExchangeRate.pair.in_(["USDT/TRY", "USD/TRY"])))).all():
        value = _dec(rate.selling)
        if value is not None and Decimal(value) > 0:
            rates[rate.pair] = Decimal(value)
    return Cache(instruments, stock, gold, rates)


async def load_one(db: AsyncSession, instrument: Instrument) -> Cache:
    """A Cache holding only what ``market_item`` needs for one instrument."""
    stock, gold = {}, {}
    if instrument.category == "gold_tr":
        gold = await gold_repository.latest_snapshots(db, [instrument.id])
    else:
        spellings = {instrument.symbol.upper(), instrument.provider_symbol.upper()}
        rows = (await db.scalars(
            select(StockData).where(StockData.market_type == MARKET_TYPES[instrument.category],
                                    func.upper(StockData.symbol).in_(spellings))
            .order_by(StockData.updated_at.asc(), StockData.id.asc()))).all()
        for row in rows:   # oldest first, so the newest row per key wins
            stock[(row.market_type, row.symbol.upper())] = row
    rates = {}
    if instrument.category == "crypto":
        for rate in (await db.scalars(select(ExchangeRate).where(ExchangeRate.pair.in_(["USDT/TRY", "USD/TRY"])))).all():
            value = _dec(rate.selling)
            if value is not None and Decimal(value) > 0:
                rates[rate.pair] = Decimal(value)
    return Cache([instrument], stock, gold, rates)


def _stock_row(cache: Cache, instrument: Instrument) -> Optional[StockData]:
    market_type = MARKET_TYPES[instrument.category]
    for spelling in (instrument.symbol, instrument.provider_symbol):
        row = cache.stock.get((market_type, spelling.upper()))
        if row is not None:
            return row
    return None


def stored_row(cache: Cache, instrument: Instrument) -> Optional[StockData]:
    """The newest stored ``stock_data`` row of an equity, commodity or crypto instrument."""
    return _stock_row(cache, instrument)


# ------------------------------------------------------------------ items
def _base(instrument: Instrument) -> dict:
    return {"symbol": instrument.symbol, "name": instrument.name or instrument.symbol,
            "category": instrument.category, "listed": bool(instrument.is_active),
            "currency": instrument.currency, "quantity_unit": instrument.quantity_unit,
            "price": None, "change_pct": None, "as_of": None, "freshness": "stale", "source": None,
            "equity": None, "gold": None, "crypto": None}


def _equity_item(item: dict, row: StockData, category: str, now: datetime) -> dict:
    extra = row.extra_data or {}
    as_of = _utc(row.updated_at)
    return {**item, "currency": row.currency or item["currency"], "price": _dec(row.price) if row.price else None,
            "change_pct": _dec(row.change_pct), "as_of": _iso(as_of), "source": "yfinance",
            "freshness": freshness(category, "yfinance", as_of, item["listed"], now),
            "equity": {"volume": _dec(row.volume), "day_high": _dec(row.day_high), "day_low": _dec(row.day_low),
                       "open": _dec(row.open_price), "previous_close": _dec(row.previous_close),
                       "rsi": _dec(row.rsi), "ma_20": _dec(row.ma_20), "volatility": _dec(row.volatility),
                       "volatility_pct": _dec(extra.get("volatility_pct")),
                       "indicators_as_of": extra.get("indicators_as_of"),
                       "indicator_method": extra.get("indicator_method"), "prediction": row.prediction}}


def _crypto_item(item: dict, row: StockData, rates: dict, now: datetime) -> dict:
    extra = row.extra_data or {}
    source = extra.get("source") or "binance"
    as_of = _utc(datetime.fromisoformat(extra["as_of"])) if extra.get("as_of") else _utc(row.updated_at)
    price_usdt = extra.get("price_usdt")
    price_try = try_basis = rate_used = None
    if price_usdt is not None and "USDT/TRY" in rates:
        rate_used = rates["USDT/TRY"]
        price_try, try_basis = (Decimal(price_usdt) * rate_used).quantize(CRYPTO_TRY_PLACES), "usdt_try_rate"
    elif row.currency == "USD" and extra.get("price") and "USD/TRY" in rates:
        price_try = (Decimal(extra["price"]) * rates["USD/TRY"]).quantize(CRYPTO_TRY_PLACES)
        try_basis = "usd_try_rate"
    return {**item, "currency": row.currency, "price": extra.get("price") or _dec(row.price),
            "change_pct": extra.get("change_pct", _dec(row.change_pct)), "as_of": _iso(as_of), "source": source,
            "freshness": freshness("crypto", source, as_of, item["listed"], now),
            "crypto": {"price_usdt": price_usdt, "price_try": _dec(price_try), "try_basis": try_basis,
                       "usdt_try_rate": _dec(rate_used), "high_24h": extra.get("high_24h"),
                       "low_24h": extra.get("low_24h"), "volume_24h": extra.get("volume_24h"),
                       "quote_volume_24h": extra.get("quote_volume_24h"), "change_pct_basis": "rolling_24h"}}


def _gold_item(item: dict, snapshot: GoldPriceSnapshot, now: datetime) -> dict:
    as_of = _utc(snapshot.captured_at)
    change = _dec(snapshot.change_pct)
    return {**item, "currency": snapshot.currency, "price": _dec(snapshot.selling_price), "change_pct": change,
            "as_of": _iso(as_of), "source": snapshot.source,
            "freshness": freshness("gold_tr", snapshot.source, as_of, item["listed"], now),
            "gold": {"buy": _dec(snapshot.buying_price), "sell": _dec(snapshot.selling_price), "change_pct": change,
                     "unit": item["quantity_unit"], "currency": snapshot.currency}}


def market_item(cache: Cache, instrument: Instrument, now: datetime) -> dict:
    item = _base(instrument)
    if instrument.category == "gold_tr":
        snapshot = cache.gold.get(instrument.id)
        return _gold_item(item, snapshot, now) if snapshot is not None else item
    row = _stock_row(cache, instrument)
    if row is None:
        return item
    if instrument.category == "crypto":
        return _crypto_item(item, row, cache.rates, now)
    return _equity_item(item, row, instrument.category, now)


# ------------------------------------------------------------------ queries
def _match_rank(instrument: Instrument, folded_query: str) -> Optional[int]:
    symbol = fold(instrument.symbol)
    if symbol == folded_query:
        return 0
    if symbol.startswith(folded_query):
        return 1
    if folded_query in fold(instrument.name or ""):
        return 2
    return None


def _sort_key(sort: str):
    def change(item, descending):
        value = item["change_pct"]
        if value is None:
            return (1, Decimal(0))
        return (0, -Decimal(value) if descending else Decimal(value))

    return {
        "symbol": lambda item: (item["symbol"],),
        "name": lambda item: (fold(item["name"]), item["symbol"]),
        "change_pct_desc": lambda item: (change(item, True), item["symbol"]),
        "change_pct_asc": lambda item: (change(item, False), item["symbol"]),
    }[sort]


def validate(category: Optional[str], q: Optional[str], sort: Optional[str], limit: Optional[str],
             offset: Optional[str]) -> tuple[Optional[str], Optional[str], str, int, int]:
    if category is not None and category not in INSTRUMENT_CATEGORIES:
        raise MarketQueryError(f"category must be one of: {', '.join(INSTRUMENT_CATEGORIES)}")
    if q is not None:
        q = q.strip()
        if not 1 <= len(q) <= MAX_QUERY or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in q):
            raise MarketQueryError(f"q must be 1 to {MAX_QUERY} printable characters")
    if category is None and q is None:
        raise MarketQueryError("category or q is required")
    sort = sort or "symbol"
    if sort not in SORTS:
        raise MarketQueryError(f"sort must be one of: {', '.join(SORTS)}")
    limit_value = _int(limit, DEFAULT_LIMIT, "limit")
    offset_value = _int(offset, 0, "offset")
    if not 1 <= limit_value <= MAX_LIMIT:
        raise MarketQueryError(f"limit must be between 1 and {MAX_LIMIT}")
    if offset_value < 0:
        raise MarketQueryError("offset must be 0 or more")
    return category, q, sort, limit_value, offset_value


def _int(value: Optional[str], default: int, name: str) -> int:
    if value is None:
        return default
    if not value.isascii() or not value.lstrip("-").isdigit() or len(value) > 9:
        raise MarketQueryError(f"{name} must be a whole number")
    return int(value)


def _newest(items) -> Optional[str]:
    stamps = [item["as_of"] for item in items if item["as_of"]]
    return max(stamps, key=lambda s: datetime.fromisoformat(s)) if stamps else None


async def list_market(db: AsyncSession, *, category=None, q=None, sort=None, limit=None, offset=None,
                      now: Optional[datetime] = None) -> dict:
    category, q, sort, limit, offset = validate(category, q, sort, limit, offset)
    now = now or datetime.now(timezone.utc)
    cache = await load(db)
    candidates = [i for i in cache.instruments if category is None or i.category == category]
    if q is None:
        ranked = [(0, i) for i in candidates if i.is_active]      # category only: listed instruments
    else:
        folded = fold(q)
        ranked = [(rank, i) for i in candidates if (rank := _match_rank(i, folded)) is not None]
    items = [(rank, market_item(cache, i, now)) for rank, i in ranked]
    key = _sort_key(sort)
    items.sort(key=lambda pair: (pair[0], not pair[1]["listed"], key(pair[1])))
    matched = [item for _, item in items]
    return {"items": matched[offset:offset + limit], "total": len(matched), "limit": limit, "offset": offset,
            "category": category, "as_of": _newest(matched)}


async def categories(db: AsyncSession, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    cache = await load(db)
    result = []
    for category in INSTRUMENT_CATEGORIES:
        listed = [market_item(cache, i, now) for i in cache.instruments if i.category == category and i.is_active]
        result.append({"category": category, "label": LABELS[category], "count": len(listed),
                       "as_of": _newest(listed)})
    return {"items": result}
