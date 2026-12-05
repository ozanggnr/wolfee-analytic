"""Minervini Trend Template and VCP contraction lens (API_CONTRACT §8.3). Equities only.

Trend Template facts: ``sma_50``, ``sma_150``, ``sma_200`` (simple averages of
closes), ``sma_200_slope_21`` (percent change of ``sma_200`` against 21
sessions earlier), ``low_252`` / ``high_252`` (lowest low / highest high of the
latest 252 sessions).

Contractions (swing rule, fixed here):

1. Take the latest ``PULLBACK_WINDOW`` (60) sessions; every one needs a high and a low.
2. A session is a swing high when its high is >= each of the ``SWING_ORDER`` (5)
   highs before it and > each of the 5 highs after it, both inside the window.
   (Of equal highs the later one counts; the first and last 5 sessions cannot
   be swing highs.)
3. Each swing high's pullback runs to the lowest low after it, up to the next
   swing high (or the latest session for the last one). Its depth is
   ``(swing high - that low) / swing high`` in percent; a zero depth is ignored.
4. ``pullback_depths_60`` lists the depths oldest first. They contract when there
   are at least two and each is smaller than the one before.

``volume_ratio_10_50``: average volume of the latest 10 sessions ÷ that of the latest 50.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional, Sequence

from quant._math import ZERO, fixed_context
from quant.lenses import _series as s
from quant.lenses.types import MINERVINI, LensResult, compare, decide

MINIMUM = 273
YEAR = 252
SLOPE_SESSIONS = 21
PULLBACK_WINDOW = 60
SWING_ORDER = 5
ABOVE_LOW = Decimal("1.30")       # close at least 30 % above the 52-week low
NEAR_HIGH = Decimal("0.75")       # close within 25 % of the 52-week high
FAILED_CHECKS_FOR_NOT_ALIGNED = 3

TREND_TEMPLATE = (
    "close_above_sma_150_and_sma_200",
    "sma_150_above_sma_200",
    "sma_200_slope_21_positive",
    "sma_50_above_sma_150_above_sma_200",
    "close_above_sma_50",
    "close_at_least_30pct_above_low_252",
    "close_within_25pct_of_high_252",
)
REQUIRED = ("close", "sma_50", "sma_150", "sma_200", "sma_200_slope_21", "low_252", "high_252")


@fixed_context()
def minervini_vcp(history: Sequence[object]) -> LensResult:
    bars = s.ordered_bars(history)
    closes = [bar.close for bar in bars]
    close = closes[-1] if closes else None
    sma_50, sma_150, sma_200 = s.sma_at(closes, 50), s.sma_at(closes, 150), s.sma_at(closes, 200)
    slope = s.pct_change(sma_200, s.sma_at(closes, 200, SLOPE_SESSIONS))
    year = s.window(bars, YEAR)
    low_252, high_252 = s.lowest(year, "low"), s.highest(year, "high")
    depths = pullback_depths(bars)
    features = {
        "close": close, "sma_50": sma_50, "sma_150": sma_150, "sma_200": sma_200,
        "sma_200_slope_21": slope, "low_252": low_252, "high_252": high_252,
        "volume_ratio_10_50": s.ratio(s.average(s.window(bars, 10), "volume"),
                                      s.average(s.window(bars, 50), "volume")),
    }
    checks = {
        TREND_TEMPLATE[0]: _both(compare(close, ">", sma_150), compare(close, ">", sma_200)),
        TREND_TEMPLATE[1]: compare(sma_150, ">", sma_200),
        TREND_TEMPLATE[2]: None if slope is None else slope > ZERO,
        TREND_TEMPLATE[3]: _both(compare(sma_50, ">", sma_150), compare(sma_150, ">", sma_200)),
        TREND_TEMPLATE[4]: compare(close, ">", sma_50),
        TREND_TEMPLATE[5]: compare(close, ">=", None if low_252 is None else low_252 * ABOVE_LOW),
        TREND_TEMPLATE[6]: compare(close, ">=", None if high_252 is None else high_252 * NEAR_HIGH),
    }
    contracting = None if depths is None else contractions_tighten(depths)
    conditions = {**checks, "pullbacks_contracting": contracting}
    known = [value for value in checks.values() if value is not None]
    all_pass = None if len(known) < len(checks) else all(known)
    failed = sum(1 for value in known if value is False)
    return decide(
        MINERVINI, as_of=bars[-1].date if bars else None, observations=len(bars), minimum=MINIMUM,
        features=features, required=REQUIRED, conditions=conditions,
        aligned=None if all_pass is None or contracting is None else (all_pass and contracting),
        not_aligned=None if all_pass is None else failed >= FAILED_CHECKS_FOR_NOT_ALIGNED,
        pullback_depths=depths,
        parameters={"swing_order": SWING_ORDER, "pullback_window": PULLBACK_WINDOW},
    )


def pullback_depths(bars: Sequence[s.Bar]) -> Optional[tuple[Decimal, ...]]:
    """Swing pullback depths (percent, oldest first) over the latest 60 sessions; see the module rule."""
    recent = s.window(bars, PULLBACK_WINDOW)
    if recent is None or any(bar.high is None or bar.low is None for bar in recent):
        return None
    highs, lows = [bar.high for bar in recent], [bar.low for bar in recent]
    swings = [
        index for index in range(SWING_ORDER, len(recent) - SWING_ORDER)
        if highs[index] >= max(highs[index - SWING_ORDER:index])
        and highs[index] > max(highs[index + 1:index + SWING_ORDER + 1])
    ]
    depths = []
    for position, top in enumerate(swings):
        end = swings[position + 1] if position + 1 < len(swings) else len(recent)
        after = lows[top + 1:end]
        if not after:
            continue
        depth = s.depth_pct(highs[top], min(after))
        if depth > ZERO:
            depths.append(depth)
    return tuple(depths)


def contractions_tighten(depths: Sequence[Decimal]) -> bool:
    """At least two pullbacks, each shallower than the one before."""
    return len(depths) >= 2 and all(later < earlier for earlier, later in zip(depths, depths[1:]))


def _both(first: Optional[bool], second: Optional[bool]) -> Optional[bool]:
    return None if first is None or second is None else first and second
