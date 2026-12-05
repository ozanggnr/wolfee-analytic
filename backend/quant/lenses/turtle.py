"""Turtle Trading lens (API_CONTRACT §8.3). All categories; the channels need high and low.

- ``donchian_high_20`` / ``donchian_low_20`` / ``donchian_high_55`` /
  ``donchian_low_55``: highest high / lowest low of the 20 or 55 sessions before
  the latest.
- ``exit_low_10``: lowest low of the 10 sessions before the latest.
- ``atr_20``: Wilder's average true range over the latest ``ATR_BARS`` sessions
  (seeded with the plain average of the first 20 true ranges, then smoothed);
  reported, not required for the stance.

A close-only history (gold, DATABASE_CONTRACT §4.5.3) has no high or low, so the
channels are None and the stance is ``insufficient_data``; they are never
computed from closes instead.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional, Sequence

from quant._math import ZERO, divide, fixed_context, scaled
from quant.lenses import _series as s
from quant.lenses.types import TURTLE, LensResult, any_known, compare, decide

MINIMUM = 56
FAST = 20
SLOW = 55
EXIT = 10
ATR_PERIOD = 20
ATR_BARS = 56        # 55 true ranges: 20 to seed, 35 smoothed; available at the minimum

REQUIRED = ("close", "donchian_high_20", "donchian_low_20", "donchian_high_55", "donchian_low_55", "exit_low_10")


@fixed_context()
def turtle_trading(history: Sequence[object]) -> LensResult:
    bars = s.ordered_bars(history)
    latest = bars[-1] if bars else None
    close = latest.close if latest else None
    fast, slow = s.window(bars, FAST, prior=True), s.window(bars, SLOW, prior=True)
    features = {
        "close": close,
        "donchian_high_20": s.highest(fast, "high"),
        "donchian_low_20": s.lowest(fast, "low"),
        "donchian_high_55": s.highest(slow, "high"),
        "donchian_low_55": s.lowest(slow, "low"),
        "exit_low_10": s.lowest(s.window(bars, EXIT, prior=True), "low"),
        "atr_20": wilder_atr(bars[-ATR_BARS:]),
    }
    conditions = {
        "close_above_donchian_high_20": compare(close, ">", features["donchian_high_20"]),
        "close_above_donchian_high_55": compare(close, ">", features["donchian_high_55"]),
        "close_below_exit_low_10": compare(close, "<", features["exit_low_10"]),
    }
    return decide(
        TURTLE, as_of=latest.date if latest else None, observations=len(bars), minimum=MINIMUM,
        features=features, required=REQUIRED, conditions=conditions,
        aligned=any_known(conditions["close_above_donchian_high_20"], conditions["close_above_donchian_high_55"]),
        not_aligned=conditions["close_below_exit_low_10"],
    )


def wilder_atr(bars: Sequence[s.Bar], period: int = ATR_PERIOD) -> Optional[Decimal]:
    """Wilder ATR of the latest bar over ``bars``; None with fewer than ``period + 1`` bars or a missing high/low."""
    if len(bars) < period + 1 or any(bar.high is None or bar.low is None for bar in bars):
        return None
    ranges = [
        max(bar.high - bar.low, abs(bar.high - previous.close), abs(bar.low - previous.close))
        for previous, bar in zip(bars, bars[1:])
    ]
    span = Decimal(period)
    atr = divide(sum(ranges[:period], ZERO), span)
    for true_range in ranges[period:]:
        atr = divide(atr * (span - 1) + true_range, span)
    return scaled(atr)
