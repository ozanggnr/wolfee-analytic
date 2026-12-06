"""When each market is refreshed (REQ-43, D11 as changed by the user on 2026-12-06).

Pure functions, no I/O. The worker ticks every ``TICK_MINUTES`` and asks ``due_groups``
which symbol groups of a market are due; the same code computes the daily request
budget (``weekday_budget``), so the reported numbers are the schedule's own.

During each market's trading hours:

- held or watched symbols every 15 min;
- the full S&P 500 every 60 min, the full BIST 100 every 30 min, commodities every 30 min;
- unlisted symbols (D10) hourly;
- one close-of-day refresh per market, which also stores the completed daily bars;
- crypto every 5 min through Binance (one request), all week.

Yahoo is one HTTP request per symbol per refresh (DEPLOYMENT §12.3).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Mapping, Optional
from zoneinfo import ZoneInfo

TICK_MINUTES = 5
HELD_MINUTES = 15
CRYPTO_MINUTES = 5
GOLD_FX_MINUTES = 30

LISTED, UNLISTED, HELD, CLOSE = "listed", "unlisted", "held", "close"
GROUPS = (LISTED, UNLISTED, HELD, CLOSE)

NEW_YORK = ZoneInfo("America/New_York")
ISTANBUL = ZoneInfo("Europe/Istanbul")
SATURDAY, SUNDAY, FRIDAY = 5, 6, 4


@dataclass(frozen=True)
class Market:
    """One Yahoo-refreshed market. ``market_type`` is the stock_data value."""

    name: str
    category: str
    market_type: str
    tz: ZoneInfo
    opens: time
    closes: time
    listed_minutes: int
    unlisted_minutes: Optional[int]
    close_of_day: time
    overnight: bool = False  # commodities: Sunday 18:00 to Friday 17:00 with a daily break

    def is_open(self, local: datetime) -> bool:
        weekday, now = local.weekday(), local.time()
        if not self.overnight:
            return weekday < SATURDAY and self.opens <= now < self.closes
        # CME Globex: Sun 18:00 - Fri 17:00 ET, closed 17:00-18:00 every weekday.
        if weekday == SATURDAY or (weekday == SUNDAY and now < self.opens):
            return False
        if weekday == FRIDAY and now >= self.closes:
            return False
        return not (self.closes <= now < self.opens)

    def anchor(self, local: datetime) -> datetime:
        start = self.opens if not self.overnight else time(0, 0)
        return local.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)

    def is_trading_day(self, local: datetime) -> bool:
        return local.weekday() < SATURDAY


US = Market("us", "sp500", "GLOBAL", NEW_YORK, time(9, 30), time(16, 0), 60, 60, time(16, 15))
BIST = Market("bist", "bist100", "BIST", ISTANBUL, time(10, 0), time(18, 0), 30, 60, time(18, 20))
COMMODITIES = Market("commodity", "commodity", "COMMODITY", NEW_YORK, time(18, 0), time(17, 0), 30, None,
                     time(17, 15), overnight=True)
MARKETS = (US, BIST, COMMODITIES)


def _slot(market: Market, local: datetime, minutes: int) -> tuple[date, int]:
    elapsed = (local - market.anchor(local)).total_seconds()
    return local.date(), int(elapsed // (minutes * 60))


def due_groups(market: Market, now: datetime,
               last: Mapping[str, object]) -> tuple[frozenset[str], dict[str, object]]:
    """Groups of ``market`` due at ``now`` (aware), and the updated ``last`` (a new dict).

    ``last`` maps a group to the slot it last ran in; a group is due once per slot.
    After a restart ``last`` is empty, so every open group runs once at the first tick.
    """
    local = now.astimezone(market.tz)
    due, updated = set(), dict(last)
    if market.is_open(local):
        intervals = {LISTED: market.listed_minutes, HELD: HELD_MINUTES}
        if market.unlisted_minutes:
            intervals[UNLISTED] = market.unlisted_minutes
        for group, minutes in intervals.items():
            slot = _slot(market, local, minutes)
            if last.get(group) != slot:
                due.add(group)
                updated[group] = slot
    if (market.is_trading_day(local) and local.time() >= market.close_of_day
            and last.get(CLOSE) != local.date()):
        due.add(CLOSE)
        updated[CLOSE] = local.date()
    return frozenset(due), updated


@dataclass
class ScheduleState:
    """Last slot per market and group, plus the last crypto, gold/FX and crypto-history runs."""

    markets: dict[str, dict[str, object]] = field(default_factory=dict)
    crypto_slot: Optional[int] = None
    gold_fx_slot: Optional[tuple[date, int]] = None
    crypto_history_day: Optional[date] = None
    bootstrapped: set[str] = field(default_factory=set)


def crypto_due(now: datetime, last_slot: Optional[int]) -> tuple[bool, int]:
    slot = int(now.timestamp() // (CRYPTO_MINUTES * 60))
    return slot != last_slot, slot


def gold_fx_active(now: datetime) -> bool:
    """Turkish gold and TCMB FX: Monday to Friday 09:00 to 19:00 Istanbul (unchanged)."""
    local = now.astimezone(ISTANBUL)
    return local.weekday() < SATURDAY and 9 <= local.hour < 19


def gold_fx_due(now: datetime, last_slot: Optional[tuple[date, int]]) -> tuple[bool, tuple[date, int]]:
    local = now.astimezone(ISTANBUL)
    slot = (local.date(), (local.hour * 60 + local.minute) // GOLD_FX_MINUTES)
    return gold_fx_active(now) and slot != last_slot, slot


def crypto_history_due(now: datetime, last_day: Optional[date]) -> tuple[bool, date]:
    """Once per UTC day: Binance daily candles close at 00:00 UTC."""
    today = now.astimezone(timezone.utc).date()
    return today != last_day, today


# ------------------------------------------------------------------ request budget
@dataclass(frozen=True)
class MarketBudget:
    market: str
    listed_refreshes: int
    unlisted_refreshes: int
    close_refreshes: int
    base_requests: int
    extra_held_ticks: int  # 15-min ticks with no full refresh: each costs one request per held symbol


def weekday_budget(market: Market, day: date, listed: int, unlisted: int) -> MarketBudget:
    """Yahoo requests ``market`` makes on ``day`` (a weekday), stepping the real schedule
    in TICK_MINUTES ticks through the market's local day. The close-of-day refresh
    fetches listed and unlisted symbols once and also stores their daily bars."""
    start = datetime(day.year, day.month, day.day, tzinfo=market.tz)
    last: dict[str, object] = {}
    counts = {group: 0 for group in GROUPS}
    extra_held = 0
    tick = start
    while tick < start + timedelta(days=1):
        due, last = due_groups(market, tick, last)
        for group in due:
            counts[group] += 1
        if HELD in due and LISTED not in due and CLOSE not in due:
            extra_held += 1
        tick += timedelta(minutes=TICK_MINUTES)
    requests = counts[LISTED] * listed + counts[UNLISTED] * unlisted + counts[CLOSE] * (listed + unlisted)
    return MarketBudget(market.name, counts[LISTED], counts[UNLISTED], counts[CLOSE], requests, extra_held)
