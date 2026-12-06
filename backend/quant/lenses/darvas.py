"""Darvas Box lens (API_CONTRACT §8.3). Equities only; needs high, low and volume.

- ``high_252``: highest high of the latest 252 sessions (the 52-week high).
- ``box_high_20`` / ``box_low_20``: highest high / lowest low of the 20 sessions
  before the latest (the box the latest close is compared with).
- ``volume_ratio_50``: latest volume ÷ average volume of the 50 sessions before it.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from quant._math import fixed_context
from quant.lenses import _series as s
from quant.lenses.types import DARVAS, LensResult, all_known, any_known, compare, decide

MINIMUM = 252
YEAR = 252
BOX = 20
VOLUME_AVERAGE = 50
NEAR_HIGH = Decimal("0.95")          # within 5 % of the 52-week high
FAR_BELOW_HIGH = Decimal("0.75")     # more than 25 % below it
VOLUME_SURGE = Decimal("1.5")

REQUIRED = ("close", "high_252", "pct_from_high_252", "box_high_20", "box_low_20",
            "box_depth_pct", "volume_ratio_50")


@fixed_context()
def darvas_box(history: Sequence[object]) -> LensResult:
    bars = s.ordered_bars(history)
    latest = bars[-1] if bars else None
    close = latest.close if latest else None
    high_252 = s.highest(s.window(bars, YEAR), "high")
    prior_box = s.window(bars, BOX, prior=True)
    box_high = s.highest(prior_box, "high")
    box_low = s.lowest(prior_box, "low")
    average_volume = s.average(s.window(bars, VOLUME_AVERAGE, prior=True), "volume")
    features = {
        "close": close,
        "high_252": high_252,
        "pct_from_high_252": s.pct_change(close, high_252),
        "box_high_20": box_high,
        "box_low_20": box_low,
        "box_depth_pct": None if box_high is None or box_low is None else s.depth_pct(box_high, box_low),
        "volume_ratio_50": s.ratio(latest.volume if latest else None, average_volume),
    }
    conditions = {
        "close_within_5pct_of_high_252": compare(close, ">=", _times(high_252, NEAR_HIGH)),
        "close_above_box_high_20": compare(close, ">", box_high),
        "volume_ratio_50_at_least_1_5": compare(features["volume_ratio_50"], ">=", VOLUME_SURGE),
        "close_below_box_low_20": compare(close, "<", box_low),
        "close_more_than_25pct_below_high_252": compare(close, "<", _times(high_252, FAR_BELOW_HIGH)),
    }
    return decide(
        DARVAS, as_of=latest.date if latest else None, observations=len(bars), minimum=MINIMUM,
        features=features, required=REQUIRED, conditions=conditions,
        aligned=all_known(conditions["close_within_5pct_of_high_252"], conditions["close_above_box_high_20"],
                          conditions["volume_ratio_50_at_least_1_5"]),
        not_aligned=any_known(conditions["close_below_box_low_20"],
                              conditions["close_more_than_25pct_below_high_252"]),
        parameters={"near_high": NEAR_HIGH, "far_below_high": FAR_BELOW_HIGH, "volume_surge": VOLUME_SURGE},
    )


def _times(value, factor):
    return None if value is None else value * factor
