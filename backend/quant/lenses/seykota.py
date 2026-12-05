"""Seykota systematic trend lens (API_CONTRACT §8.3). All categories; closes only.

- ``sma_50`` / ``sma_200``: simple averages of the latest 50 / 200 closes.
- ``sma_200_slope_20``: percent change of ``sma_200`` against its value 20 sessions earlier.
- ``volatility_20_annualised``: ``quant.indicators.annualized_volatility_pct`` over 20 returns.
"""
from __future__ import annotations

from typing import Sequence

from quant._math import ZERO, fixed_context, scaled
from quant.indicators import annualized_volatility_pct
from quant.lenses import _series as s
from quant.lenses.types import SEYKOTA, LensResult, all_known, compare, decide

MINIMUM = 220
FAST, SLOW, SLOPE_SESSIONS, VOLATILITY_WINDOW = 50, 200, 20, 20

REQUIRED = ("close", "sma_50", "sma_200", "sma_200_slope_20")


@fixed_context()
def seykota_trend(history: Sequence[object]) -> LensResult:
    bars = s.ordered_bars(history)
    closes = [bar.close for bar in bars]
    close = closes[-1] if closes else None
    sma_50, sma_200 = s.sma_at(closes, FAST), s.sma_at(closes, SLOW)
    slope = s.pct_change(sma_200, s.sma_at(closes, SLOW, SLOPE_SESSIONS))
    volatility = annualized_volatility_pct(closes, VOLATILITY_WINDOW) if len(closes) > VOLATILITY_WINDOW else None
    features = {
        "close": close,
        "sma_50": sma_50,
        "sma_200": sma_200,
        "sma_200_slope_20": slope,
        "volatility_20_annualised": scaled(volatility) if volatility is not None else None,
    }
    conditions = {
        "close_above_sma_50": compare(close, ">", sma_50),
        "sma_50_above_sma_200": compare(sma_50, ">", sma_200),
        "sma_200_slope_20_positive": None if slope is None else slope > ZERO,
        "close_below_sma_50": compare(close, "<", sma_50),
        "sma_50_below_sma_200": compare(sma_50, "<", sma_200),
        "sma_200_slope_20_negative": None if slope is None else slope < ZERO,
    }
    return decide(
        SEYKOTA, as_of=bars[-1].date if bars else None, observations=len(bars), minimum=MINIMUM,
        features=features, required=REQUIRED, conditions=conditions,
        aligned=all_known(conditions["close_above_sma_50"], conditions["sma_50_above_sma_200"],
                          conditions["sma_200_slope_20_positive"]),
        not_aligned=all_known(conditions["close_below_sma_50"], conditions["sma_50_below_sma_200"],
                              conditions["sma_200_slope_20_negative"]),
    )
