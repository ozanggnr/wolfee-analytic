"""Turkish gold quotes from bigpara, typed per API_CONTRACT §8.1 (REQ-43 c).

Source: ``https://bigpara.hurriyet.com.tr/altin/`` (Hürriyet's Bigpara). One page
lists every type in DATABASE_CONTRACT §4.5.1, each row linking to its own page
(``/altin/<slug>-fiyati/``), with columns Alış (buy), Satış (sell) and Fark (%)
(daily change). Checked 2026-12-05: the pages for the four types added by the
contract (Ata, Reşat, 22 ayar bilezik, ons) exist and are listed on that page.

Every price is read from its own row. Nothing is derived: a coin price is never
computed from the ons or gram price, and a row that cannot be read is left out
rather than estimated. bigpara's quotes are delayed (API_CONTRACT §8.1).

``fetch_turkish_gold`` in ``turkish_market`` keeps feeding the frozen
``/api/turkish-gold`` with its five TRY types and its dict shape unchanged; this
module is the typed source for the new market endpoints.

Pure fetch-and-parse: no database access.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

URL = "https://bigpara.hurriyet.com.tr/altin/"
SOURCE = "bigpara"
TIMEOUT_SECONDS = 15
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}


@dataclass(frozen=True)
class GoldType:
    gold_type: str      # the ``turkish_gold.gold_type`` key and ``instruments.provider_symbol``
    symbol: str         # ``instruments.symbol``
    display_name: str
    unit: str           # piece | gram | troy_oz
    currency: str       # TRY, or USD for ons


# Keyed by the bigpara page slug, matched exactly (``resat-altini`` must not
# match ``kulplu-resat-altini``). Order is the display order of §4.5.1.
GOLD_TYPES: dict[str, GoldType] = {
    "gram-altin": GoldType("gram_altin", "GRAM", "Gram Altın", "gram", "TRY"),
    "ceyrek-altin": GoldType("ceyrek_altin", "CEYREK", "Çeyrek Altın", "piece", "TRY"),
    "yarim-altin": GoldType("yarim_altin", "YARIM", "Yarım Altın", "piece", "TRY"),
    "tam-altin": GoldType("tam_altin", "TAM", "Tam Altın", "piece", "TRY"),
    "cumhuriyet-altini": GoldType("cumhuriyet_altini", "CUMHURIYET", "Cumhuriyet Altını", "piece", "TRY"),
    "ata-altin": GoldType("ata_altin", "ATA", "Ata Altın", "piece", "TRY"),
    "resat-altini": GoldType("resat_altini", "RESAT", "Reşat Altını", "piece", "TRY"),
    "22-ayar-bilezik": GoldType("bilezik_22_ayar", "BILEZIK22", "22 Ayar Bilezik", "gram", "TRY"),
    "altin-ons": GoldType("ons", "ONS", "Altın (Ons)", "troy_oz", "USD"),
}

ISTANBUL = ZoneInfo("Europe/Istanbul")
_TR_MONTHS = {
    "ocak": 1, "şubat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "haziran": 6,
    "temmuz": 7, "ağustos": 8, "eylül": 9, "ekim": 10, "kasım": 11, "aralık": 12,
}
_UPDATED = re.compile(r"Son Güncelleme\s+(\d{1,2})\s+(\w+),?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?")
_ROW_LINK = re.compile(r"^/altin/([a-z0-9_-]+)-fiyati/?$")
_HEADER_COLUMNS = {"Alış": "buy", "Satış": "sell", "Fark (%)": "change"}


@dataclass(frozen=True)
class GoldQuote:
    """One bigpara gold row.

    ``buy`` is alış (what a dealer pays a holder; valuation uses it) and
    ``sell`` satış (what a buyer pays; the market list shows it as ``price``).
    ``change_pct`` is the page's daily change, None when it shows none.
    ``as_of`` is the page's "Son Güncelleme" time in UTC (its ``<time>``
    element, else its text), or the fetch time when the page shows none.
    """

    gold_type: str
    symbol: str
    display_name: str
    unit: str
    currency: str
    buy: Decimal
    sell: Decimal
    change_pct: Decimal | None
    as_of: datetime
    source: str = SOURCE


def fetch_gold_quotes(*, transport: httpx.BaseTransport | None = None,
                      now: datetime | None = None) -> Optional[list[GoldQuote]]:
    """Every gold type in ``GOLD_TYPES`` found on the bigpara page, in contract order.

    None when the page cannot be fetched or no type can be read. A type the
    page does not list (or lists without a usable buy and sell) is absent.
    """
    try:
        with httpx.Client(headers=HEADERS, timeout=TIMEOUT_SECONDS, follow_redirects=True,
                          transport=transport) as client:
            response = client.get(URL)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("bigpara gold page failed: %s", type(exc).__name__)
        return None
    quotes = parse_gold_page(response.text, now=now or datetime.now(timezone.utc))
    missing = [t.gold_type for t in GOLD_TYPES.values() if t.gold_type not in {q.gold_type for q in quotes}]
    if missing:
        logger.warning("bigpara gold page lacks %s", ", ".join(missing))
    return quotes or None


def parse_gold_page(html: str, *, now: datetime) -> list[GoldQuote]:
    """Gold quotes from the page's price table; columns are located by their headers."""
    soup = BeautifulSoup(html, "html.parser")
    as_of = _time_element(soup) or page_updated_at(soup.get_text(" ", strip=True), now=now) or now
    found: dict[str, GoldQuote] = {}
    for table in soup.find_all("table"):
        columns = _column_positions(table)
        if columns is None:
            continue
        for row in table.find_all("tr"):
            quote = _parse_row(row, columns, as_of)
            if quote is not None and quote.gold_type not in found:
                found[quote.gold_type] = quote
    order = [t.gold_type for t in GOLD_TYPES.values()]
    return sorted(found.values(), key=lambda quote: order.index(quote.gold_type))


def _time_element(soup) -> datetime | None:
    """The machine-readable ``<time datetime=...>`` next to "Son Güncelleme", in UTC."""
    label = soup.find(string=re.compile(r"Son Güncelleme"))
    container = label.find_parent("div") if label else None
    stamp = container.find("time") if container else None
    value = stamp.get("datetime", "") if stamp else ""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def page_updated_at(text: str, *, now: datetime) -> datetime | None:
    """The page's "Son Güncelleme 05 Aralık, 15:02:31" as a UTC datetime.

    The page omits the year: it is the year (in Istanbul) that puts the time
    no more than a day after ``now``. None when the text is absent or invalid.
    """
    match = _UPDATED.search(text)
    if not match:
        return None
    day, month_name, hour, minute, second = match.groups()
    month = _TR_MONTHS.get(month_name.lower())
    if month is None:
        return None
    local_now = now.astimezone(ISTANBUL)
    for year in (local_now.year, local_now.year - 1):
        try:
            stamp = datetime(year, month, int(day), int(hour), int(minute), int(second or 0), tzinfo=ISTANBUL)
        except ValueError:
            return None
        if stamp <= local_now + timedelta(days=1):
            return stamp.astimezone(timezone.utc)
    return None


def parse_tr_number(text: str) -> Decimal | None:
    """``"6.207,42"`` -> 6207.42 and ``"%+1,40"`` -> 1.40; None for ``"-"`` or anything unreadable."""
    cleaned = text.replace("%", "").replace(" ", "").replace(".", "").replace(",", ".")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", cleaned):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:  # pragma: no cover - the pattern already excludes it
        return None


def _column_positions(table) -> dict[str, int] | None:
    headers = [th.get_text(" ", strip=True) for th in table.find_all("th")]
    positions = {}
    for label, key in _HEADER_COLUMNS.items():
        if label in headers:
            positions[key] = headers.index(label)
    if "buy" not in positions or "sell" not in positions:
        return None
    return positions


def _parse_row(row, columns: dict[str, int], now: datetime) -> GoldQuote | None:
    link = row.find("a")
    match = _ROW_LINK.match(link.get("href", "")) if link else None
    gold = GOLD_TYPES.get(match.group(1)) if match else None
    cells = row.find_all("td")
    if gold is None or len(cells) <= max(columns.values()):
        return None
    buy = parse_tr_number(cells[columns["buy"]].get_text(strip=True))
    sell = parse_tr_number(cells[columns["sell"]].get_text(strip=True))
    if buy is None or sell is None or buy <= 0 or sell <= 0:
        logger.warning("bigpara row %s has no usable buy and sell; left out", gold.gold_type)
        return None
    change = None
    if "change" in columns:
        change = parse_tr_number(cells[columns["change"]].get_text(strip=True))
    return GoldQuote(
        gold_type=gold.gold_type, symbol=gold.symbol, display_name=gold.display_name,
        unit=gold.unit, currency=gold.currency, buy=buy, sell=sell, change_pct=change, as_of=now,
    )
