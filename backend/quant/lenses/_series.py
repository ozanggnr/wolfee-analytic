"""Validated daily series and the window helpers the lenses share.

Windows are counted in sessions (stored bars), oldest first. "Prior" windows
end before the latest bar. Every helper returns None when the window is not
fully covered, or when a value it needs is missing: nothing is filled in from
another field (a missing high is never replaced by the close).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, Sequence

from quant._math import CONTEXT, HUNDRED, ZERO, divide, scaled, to_decimal


@dataclass(frozen=True)
class Bar:
    date: date
    close: Decimal
    high: Optional[Decimal]
    low: Optional[Decimal]
    volume: Optional[Decimal]


def ordered_bars(history: Sequence[object]) -> list[Bar]:
    """``history`` (``DailyBar`` or ``DailyClose``) validated and sorted oldest first.

    Raises ValueError for non-date dates, duplicate dates, non-positive prices,
    negative volume or a high below the low.
    """
    bars = []
    for point in history:
        day = getattr(point, "date", None)
        if not isinstance(day, date) or isinstance(day, datetime):
            raise ValueError("history dates must be calendar dates")
        close = _positive(getattr(point, "close", None), "close")
        high = _optional_positive(getattr(point, "high", None), "high")
        low = _optional_positive(getattr(point, "low", None), "low")
        volume = getattr(point, "volume", None)
        if volume is not None:
            volume = to_decimal(volume, "volume")
            if volume < ZERO:
                raise ValueError("volume must not be negative")
        if high is not None and low is not None and high < low:
            raise ValueError("high must not be below low")
        bars.append(Bar(date=day, close=close, high=high, low=low, volume=volume))
    bars.sort(key=lambda bar: bar.date)
    if any(earlier.date == later.date for earlier, later in zip(bars, bars[1:])):
        raise ValueError("history has more than one bar for the same date")
    return bars


def window(bars: Sequence[Bar], length: int, *, prior: bool = False) -> Optional[list[Bar]]:
    """The last ``length`` bars, or the ``length`` bars before the latest when ``prior``."""
    end = len(bars) - 1 if prior else len(bars)
    if length <= 0 or end < length:
        return None
    return list(bars[end - length:end])


def highest(bars: Optional[Sequence[Bar]], field: str) -> Optional[Decimal]:
    values = _field(bars, field)
    return max(values) if values else None


def lowest(bars: Optional[Sequence[Bar]], field: str) -> Optional[Decimal]:
    values = _field(bars, field)
    return min(values) if values else None


def average(bars: Optional[Sequence[Bar]], field: str) -> Optional[Decimal]:
    values = _field(bars, field)
    return scaled(divide(sum(values, ZERO), Decimal(len(values)))) if values else None


def sma_at(closes: Sequence[Decimal], length: int, sessions_ago: int = 0) -> Optional[Decimal]:
    """Simple average of ``length`` closes ending ``sessions_ago`` sessions before the latest."""
    end = len(closes) - sessions_ago
    if end < length or length <= 0:
        return None
    return scaled(divide(sum(closes[end - length:end], ZERO), Decimal(length)))


def pct_change(now: Optional[Decimal], then: Optional[Decimal]) -> Optional[Decimal]:
    """``(now - then) / then`` in percent; None if either is missing or ``then`` is zero."""
    if now is None or then is None or then == ZERO:
        return None
    return scaled(divide(CONTEXT.multiply(CONTEXT.subtract(now, then), HUNDRED), then))


def ratio(numerator: Optional[Decimal], denominator: Optional[Decimal]) -> Optional[Decimal]:
    if numerator is None or denominator is None or denominator == ZERO:
        return None
    return scaled(divide(numerator, denominator))


def depth_pct(top: Decimal, bottom: Decimal) -> Decimal:
    """How far ``bottom`` lies below ``top``, in percent of ``top``."""
    return scaled(divide(CONTEXT.multiply(CONTEXT.subtract(top, bottom), HUNDRED), top))


def _field(bars: Optional[Sequence[Bar]], field: str) -> Optional[list[Decimal]]:
    if not bars:
        return None
    values = [getattr(bar, field) for bar in bars]
    if any(value is None for value in values):
        return None
    return values


def _positive(value: object, name: str) -> Decimal:
    number = to_decimal(value, name)
    if number <= ZERO:
        raise ValueError(f"{name} must be positive")
    return number


def _optional_positive(value: object, name: str) -> Optional[Decimal]:
    return None if value is None else _positive(value, name)
