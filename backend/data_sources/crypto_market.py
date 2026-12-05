"""Crypto quotes and daily history from Binance's public market data (REQ-43 b).

Source: ``https://data-api.binance.vision``, Binance's market-data-only host. It
needs no API key and serves public data only. Prices are in the pair's quote
asset: ``BTCUSDT`` is in USDT, ``BTCTRY`` in TRY.

Request weights (Binance spot REST docs, confirmed against the
``x-mbx-used-weight-1m`` header on 2026-12-05): ``/api/v3/ticker/24hr`` costs 2
for 1–20 symbols, 40 for 21–100, 80 for more or for all pairs;
``/api/v3/klines`` costs 2. The IP limit is 6,000 per minute; this client stays
under half of it, waits for the next minute when a request would pass that, and
backs off on HTTP 429. HTTP 418 means the IP is banned: no request is sent again
until the ban's ``Retry-After`` has passed.

Fallback: when Binance fails, ``fetch_crypto_quote_fallback`` reads yfinance's
``BTC-USD``. That quote is in **USD** and says so; it is never relabelled as
USDT (API_CONTRACT §8.1), and it is never written to crypto history
(DATABASE_CONTRACT §4.5.3).

Pure fetch-and-parse: no database access. The model is not involved.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable, Iterable, Optional

import httpx

from quant.types import DailyBar

logger = logging.getLogger(__name__)

BASE_URL = "https://data-api.binance.vision"
SOURCE = "binance"
FALLBACK_SOURCE = "yfinance"
USDT_TRY_PAIR = "USDTTRY"

# Binance's IP limit is 6,000 weight per minute; keep well below it.
WEIGHT_LIMIT_PER_MINUTE = 6000
WEIGHT_BUDGET_PER_MINUTE = 3000
KLINES_WEIGHT = 2
KLINES_MAX_LIMIT = 1000
MAX_RETRIES_ON_429 = 2
DEFAULT_RETRY_AFTER_SECONDS = 60
TIMEOUT_SECONDS = 15
INVALID_SYMBOL_CODE = -1121

_PAIR = re.compile(r"[A-Z0-9]{5,20}")
_QUOTE_ASSETS = ("USDT", "USDC", "TRY", "BTC")


class BinanceError(Exception):
    """Binance could not answer; the caller falls back or keeps the last quote."""


class BinanceBanned(BinanceError):
    """HTTP 418: the IP is banned until ``until``. No request is sent before then."""

    def __init__(self, until: datetime):
        super().__init__(f"Binance has banned this IP until {until.isoformat()}")
        self.until = until


class _InvalidSymbol(BinanceError):
    """HTTP 400 with code -1121: a requested pair is not listed."""


@dataclass(frozen=True)
class CryptoTicker:
    """A rolling 24-hour ticker of one pair.

    ``currency`` is the pair's quote asset (``USDT`` for ``BTCUSDT``), or
    ``USD`` for a yfinance fallback quote. ``change_pct`` is the rolling 24 h
    change, not a change since a daily close. ``as_of`` is the ticker's close
    time at the source (fetch time for the fallback).
    """

    pair: str
    base_asset: str
    currency: str
    last_price: Decimal
    change_pct: Decimal | None
    high_24h: Decimal | None
    low_24h: Decimal | None
    volume_24h: Decimal | None
    quote_volume_24h: Decimal | None
    as_of: datetime
    source: str = SOURCE


def ticker_weight(symbol_count: int | None) -> int:
    """Weight of one ``/api/v3/ticker/24hr`` call; ``None`` means all pairs."""
    if symbol_count is None or symbol_count > 100:
        return 80
    if symbol_count > 20:
        return 40
    return 2


class BinanceClient:
    """HTTP access with weight accounting and back-off. One instance per process.

    ``transport``, ``clock``, ``sleep`` and ``now`` exist for tests.
    """

    def __init__(
        self,
        base_url: str = BASE_URL,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        weight_budget: int = WEIGHT_BUDGET_PER_MINUTE,
    ):
        self._base_url = base_url
        self._transport = transport
        self._clock = clock
        self._sleep = sleep
        self._now = now
        self._budget = weight_budget
        self._used_weight = 0
        self._window_started = clock()
        self._banned_until: datetime | None = None
        self.requests_sent = 0

    def get_json(self, path: str, params: dict, weight: int) -> object:
        """GET ``path`` and return its JSON; raises ``BinanceError`` on failure."""
        self._check_ban()
        self._reserve(weight)
        for attempt in range(MAX_RETRIES_ON_429 + 1):
            response = self._send(path, params)
            self._record_weight(response)
            if response.status_code == 418:
                self._banned_until = self._now() + timedelta(seconds=_retry_after(response))
                raise BinanceBanned(self._banned_until)
            if response.status_code == 429:
                if attempt == MAX_RETRIES_ON_429:
                    raise BinanceError("Binance rate limit (HTTP 429) persisted after back-off")
                wait = _retry_after(response) * (2 ** attempt)
                logger.warning("Binance HTTP 429 on %s; waiting %s s", path, wait)
                self._sleep(wait)
                continue
            return _json_or_raise(response)
        raise BinanceError("unreachable")  # pragma: no cover

    def _send(self, path: str, params: dict) -> httpx.Response:
        try:
            with httpx.Client(base_url=self._base_url, timeout=TIMEOUT_SECONDS,
                              transport=self._transport) as client:
                self.requests_sent += 1
                return client.get(path, params=params)
        except httpx.HTTPError as exc:
            raise BinanceError(f"Binance request failed: {type(exc).__name__}") from exc

    def _check_ban(self) -> None:
        if self._banned_until is not None and self._now() < self._banned_until:
            raise BinanceBanned(self._banned_until)
        self._banned_until = None

    def _reserve(self, weight: int) -> None:
        elapsed = self._clock() - self._window_started
        if elapsed >= 60:
            self._window_started, self._used_weight = self._clock(), 0
        elif self._used_weight + weight > self._budget:
            wait = 60 - elapsed
            logger.info("Binance weight budget reached (%s used); waiting %.0f s", self._used_weight, wait)
            self._sleep(wait)
            self._window_started, self._used_weight = self._clock(), 0
        self._used_weight += weight

    def _record_weight(self, response: httpx.Response) -> None:
        reported = response.headers.get("x-mbx-used-weight-1m", "")
        if reported.isdigit():
            # The server's count includes other clients on this IP; trust the larger figure.
            self._used_weight = max(self._used_weight, int(reported))


_default_client: BinanceClient | None = None


def default_client() -> BinanceClient:
    """The process-wide client, so weight accounting and a ban are shared by every caller."""
    global _default_client
    if _default_client is None:
        _default_client = BinanceClient()
    return _default_client


# --------------------------------------------------------------------------- tickers

def fetch_crypto_tickers(
    pairs: Iterable[str], *, client: BinanceClient | None = None
) -> dict[str, CryptoTicker]:
    """Rolling 24 h tickers for ``pairs`` (e.g. ``["BTCUSDT", "BTCTRY", "USDTTRY"]``) in one call.

    A pair Binance does not list is absent from the result. One unknown pair
    makes Binance reject a ``symbols`` request (code -1121), so the client then
    asks once for all pairs (weight 80) and keeps the requested ones. Raises
    ``BinanceError`` when Binance cannot answer.
    """
    wanted = _valid_pairs(pairs)
    if not wanted:
        return {}
    client = client or default_client()
    params = {"symbols": json.dumps(wanted, separators=(",", ":"))}
    try:
        payload = client.get_json("/api/v3/ticker/24hr", params, ticker_weight(len(wanted)))
    except _InvalidSymbol:
        logger.warning("Binance rejected one of %d pairs as unknown; reading all pairs once", len(wanted))
        payload = client.get_json("/api/v3/ticker/24hr", {}, ticker_weight(None))

    wanted_set = set(wanted)
    tickers = {}
    for row in payload if isinstance(payload, list) else []:
        ticker = parse_ticker(row)
        if ticker is not None and ticker.pair in wanted_set:
            tickers[ticker.pair] = ticker
    return tickers


def fetch_usdt_try_rate(*, client: BinanceClient | None = None) -> Optional[CryptoTicker]:
    """Binance's ``USDTTRY`` ticker: the USDT/TRY rate for ``exchange_rates`` (source ``binance``).

    None when Binance does not list the pair. USD/TRY is never used in its place.
    """
    return fetch_crypto_tickers([USDT_TRY_PAIR], client=client).get(USDT_TRY_PAIR)


def parse_ticker(row: object) -> Optional[CryptoTicker]:
    """One ``/api/v3/ticker/24hr`` entry as a ``CryptoTicker``; None if it has no usable price."""
    if not isinstance(row, dict):
        return None
    pair = row.get("symbol")
    price = _positive(row.get("lastPrice"))
    close_time = row.get("closeTime")
    if not isinstance(pair, str) or not _PAIR.fullmatch(pair) or price is None:
        return None
    if isinstance(close_time, bool) or not isinstance(close_time, int):
        return None
    try:
        base, quote = split_pair(pair)
    except ValueError:
        return None
    return CryptoTicker(
        pair=pair,
        base_asset=base,
        currency=quote,
        last_price=price,
        change_pct=_decimal(row.get("priceChangePercent")),
        high_24h=_positive(row.get("highPrice")),
        low_24h=_positive(row.get("lowPrice")),
        volume_24h=_non_negative(row.get("volume")),
        quote_volume_24h=_non_negative(row.get("quoteVolume")),
        as_of=_from_millis(close_time),
    )


def split_pair(pair: str) -> tuple[str, str]:
    """``BTCUSDT`` -> ``("BTC", "USDT")``; raises ``ValueError`` for an unsupported quote asset."""
    for quote in _QUOTE_ASSETS:
        if pair.endswith(quote) and len(pair) > len(quote):
            return pair[: -len(quote)], quote
    raise ValueError(f"unsupported quote asset in {pair!r}")


# --------------------------------------------------------------------------- daily klines

def fetch_daily_klines(
    pair: str,
    *,
    start: date | None = None,
    limit: int = 365,
    client: BinanceClient | None = None,
    now: datetime | None = None,
) -> list[DailyBar]:
    """Completed daily candles of ``pair``, oldest first, in its quote asset.

    ``date`` is the candle's UTC calendar day (Binance's daily candle). The
    candle whose close time is still in the future is dropped. ``start`` asks
    for candles from that UTC day on (to fill only missing days); ``limit`` is
    at most 1,000.
    """
    if not isinstance(pair, str) or not _PAIR.fullmatch(pair):
        raise ValueError("pair must be a Binance symbol such as BTCUSDT")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= KLINES_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {KLINES_MAX_LIMIT}")
    client = client or default_client()
    params: dict = {"symbol": pair, "interval": "1d", "limit": limit}
    if start is not None:
        midnight = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
        params["startTime"] = int(midnight.timestamp() * 1000)
    payload = client.get_json("/api/v3/klines", params, KLINES_WEIGHT)
    return parse_klines(payload, now=now or datetime.now(timezone.utc))


def parse_klines(payload: object, *, now: datetime) -> list[DailyBar]:
    """Completed candles from a ``/api/v3/klines`` body, oldest first; malformed rows are skipped."""
    bars = {}
    now_millis = int(now.timestamp() * 1000)
    for row in payload if isinstance(payload, list) else []:
        if not isinstance(row, list) or len(row) < 7:
            continue
        open_time, close_time = row[0], row[6]
        if not all(isinstance(t, int) and not isinstance(t, bool) for t in (open_time, close_time)):
            continue
        if close_time >= now_millis:
            continue  # the current day's candle is not finished
        close = _positive(row[4])
        if close is None:
            continue
        day = _from_millis(open_time).date()
        bars[day] = DailyBar(
            date=day,
            close=close,
            open=_positive(row[1]),
            high=_positive(row[2]),
            low=_positive(row[3]),
            volume=_non_negative(row[5]),
        )
    return [bars[day] for day in sorted(bars)]


# --------------------------------------------------------------------------- yfinance fallback

def fetch_crypto_quote_fallback(base_asset: str) -> Optional[CryptoTicker]:
    """yfinance quote for ``base_asset`` (``BTC`` reads ``BTC-USD``), in **USD**.

    Only for when Binance fails. ``currency`` is ``USD`` and ``source``
    ``yfinance``; the rolling 24 h fields are None because yfinance does not
    give them on the same basis. None when yfinance has no price.
    """
    if not isinstance(base_asset, str) or not re.fullmatch(r"[A-Z0-9]{2,10}", base_asset):
        raise ValueError("base_asset must be a coin code such as BTC")
    try:
        import yfinance as yf

        info = yf.Ticker(f"{base_asset}-USD").fast_info
        price = _positive(_as_text(info.last_price))
        previous = _positive(_as_text(info.previous_close))
    except Exception as exc:  # yfinance raises many types; the caller only needs "no quote"
        logger.warning("yfinance fallback failed for %s-USD: %s", base_asset, exc)
        return None
    if price is None:
        return None
    change = None
    if previous is not None:
        change = ((price - previous) / previous * 100).quantize(Decimal("0.01"))
    return CryptoTicker(
        pair=f"{base_asset}-USD", base_asset=base_asset, currency="USD", last_price=price,
        change_pct=change, high_24h=None, low_24h=None, volume_24h=None, quote_volume_24h=None,
        as_of=datetime.now(timezone.utc), source=FALLBACK_SOURCE,
    )


# --------------------------------------------------------------------------- helpers

def _json_or_raise(response: httpx.Response) -> object:
    try:
        body = response.json()
    except ValueError as exc:
        raise BinanceError(f"Binance returned HTTP {response.status_code} without JSON") from exc
    if response.status_code == 400 and isinstance(body, dict) and body.get("code") == INVALID_SYMBOL_CODE:
        raise _InvalidSymbol("Binance rejected an unknown symbol")
    if response.status_code != 200:
        code = body.get("code") if isinstance(body, dict) else None
        raise BinanceError(f"Binance returned HTTP {response.status_code} (code {code})")
    return body


def _retry_after(response: httpx.Response) -> int:
    value = response.headers.get("Retry-After", "")
    return int(value) if value.isdigit() and int(value) > 0 else DEFAULT_RETRY_AFTER_SECONDS


def _valid_pairs(pairs: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for pair in pairs:
        if not isinstance(pair, str) or not _PAIR.fullmatch(pair):
            raise ValueError(f"not a Binance pair: {pair!r}")
        seen.setdefault(pair, None)
    return list(seen)


def _from_millis(millis: int) -> datetime:
    return datetime.fromtimestamp(millis / 1000, tz=timezone.utc)


def _as_text(value: object) -> str | None:
    """A float from yfinance as text, so Decimal keeps its shortest repr (not binary noise)."""
    return None if value is None else repr(float(value))


def _decimal(value: object) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _positive(value: object) -> Decimal | None:
    number = _decimal(value)
    return number if number is not None and number > 0 else None


def _non_negative(value: object) -> Decimal | None:
    number = _decimal(value)
    return number if number is not None and number >= 0 else None
