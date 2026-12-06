"""Lens facts and stances on synthetic series whose expected values are worked out by hand.

Each bar is one session; dates are consecutive days. Expected decimals are at
the internal scale (10 places, half-even), with the arithmetic in the comments.
"""
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from quant.lenses import (
    HISTORY, Stance, applies_to, compute_lens, darvas_box, minervini_vcp, pullback_depths,
    seykota_trend, turtle_trading,
)
from quant.lenses import _series
from quant.types import DailyBar, DailyClose

START = date(2025, 1, 1)


def bar(i, close, high=None, low=None, volume=None):
    return DailyBar(date=START + timedelta(days=i), close=D(close),
                    high=None if high is None else D(high), low=None if low is None else D(low),
                    volume=None if volume is None else D(volume))


def banded(closes, spread="0.5", volume="1000"):
    """Bars with high = close + spread and low = close - spread."""
    return [bar(i, c, c + D(spread), c - D(spread), volume) for i, c in enumerate(closes)]


# ----------------------------------------------------------------------------- Darvas

def darvas_series(last):
    """251 sessions rising 0.1 a day from 100 (high/low ±0.5, volume 1000), then ``last``."""
    return banded([D(100) + D("0.1") * i for i in range(251)]) + [bar(251, *last)]


def test_darvas_aligned_with_hand_checked_facts():
    result = darvas_box(darvas_series(("127", "127.5", "125", "2000")))

    f = result.features
    assert f["close"] == D("127")
    assert f["high_252"] == D("127.5")                 # the latest high
    assert f["pct_from_high_252"] == D("-0.3921568627")  # (127 - 127.5) / 127.5 = -0.392156862745 %
    assert f["box_high_20"] == D("125.5")              # session 250: 125.0 + 0.5
    assert f["box_low_20"] == D("122.6")               # session 231: 123.1 - 0.5
    assert f["box_depth_pct"] == D("2.3107569721")     # 2.9 / 125.5 = 2.31075697211 %
    assert f["volume_ratio_50"] == D("2")              # 2000 / 1000
    assert result.stance is Stance.ALIGNED
    assert result.as_of == START + timedelta(days=251)
    assert result.missing_required == ()


def test_darvas_not_aligned_below_the_box():
    result = darvas_box(darvas_series(("120", "125", "119.5", "1000")))

    assert result.conditions["close_below_box_low_20"] is True     # 120 < 122.6
    assert result.stance is Stance.NOT_ALIGNED


def test_darvas_not_aligned_more_than_25pct_below_the_52_week_high():
    series = darvas_series(("125.2", "125.4", "124.9", "1000"))
    series[10] = bar(10, "101", "200", "100.5", "1000")             # one 200 high early in the year

    result = darvas_box(series)

    assert result.features["high_252"] == D("200")
    assert result.conditions["close_below_box_low_20"] is False
    assert result.conditions["close_more_than_25pct_below_high_252"] is True   # 125.2 < 150
    assert result.stance is Stance.NOT_ALIGNED


def test_darvas_mixed_inside_the_box():
    result = darvas_box(darvas_series(("125.2", "125.4", "124.9", "1000")))

    assert result.conditions["close_within_5pct_of_high_252"] is True   # 125.2 >= 0.95 x 125.5
    assert result.conditions["close_above_box_high_20"] is False
    assert result.stance is Stance.MIXED


def test_darvas_insufficient_below_252_sessions_and_without_volume():
    short = darvas_box(darvas_series(("127", "127.5", "125", "2000"))[1:])
    no_volume = darvas_box(darvas_series(("127", "127.5", "125", None)))

    assert short.stance is Stance.INSUFFICIENT_DATA
    assert short.missing_required == (HISTORY, "high_252", "pct_from_high_252")
    assert no_volume.stance is Stance.INSUFFICIENT_DATA
    assert no_volume.missing_required == ("volume_ratio_50",)
    assert no_volume.features["box_high_20"] == D("125.5")   # the other facts are still reported


# ----------------------------------------------------------------------------- Turtle

def turtle_series(last, sessions=55):
    """``sessions`` flat sessions (close 100, high 101, low 99), then ``last``."""
    return [bar(i, "100", "101", "99") for i in range(sessions)] + [bar(sessions, *last)]


def test_turtle_aligned_and_wilder_atr_by_hand():
    result = turtle_trading(turtle_series(("102", "102.5", "100")))

    f = result.features
    assert (f["donchian_high_20"], f["donchian_low_20"]) == (D("101"), D("99"))
    assert (f["donchian_high_55"], f["donchian_low_55"]) == (D("101"), D("99"))
    assert f["exit_low_10"] == D("99")
    # 54 true ranges of 2 (101 - 99), then max(2.5, |102.5 - 100|, |100 - 100|) = 2.5:
    # seed 2, smoothing keeps 2, last step (2 x 19 + 2.5) / 20 = 2.025.
    assert f["atr_20"] == D("2.025")
    assert result.stance is Stance.ALIGNED


def test_turtle_not_aligned_below_the_10_session_low():
    result = turtle_trading(turtle_series(("98.5", "100", "98")))

    assert result.conditions["close_below_exit_low_10"] is True
    assert result.features["atr_20"] == D("2")
    assert result.stance is Stance.NOT_ALIGNED


def test_turtle_mixed_inside_the_channel():
    assert turtle_trading(turtle_series(("100.5", "101", "99.5"))).stance is Stance.MIXED


def test_turtle_insufficient_below_56_sessions():
    result = turtle_trading(turtle_series(("102", "102.5", "100"), sessions=54))

    assert result.stance is Stance.INSUFFICIENT_DATA
    assert result.missing_required == (HISTORY, "donchian_high_55", "donchian_low_55")


def test_turtle_close_only_history_is_insufficient_not_computed_from_closes():
    gold = [DailyClose(date=START + timedelta(days=i), close=D("3000") + i) for i in range(300)]

    result = turtle_trading(gold)

    assert result.stance is Stance.INSUFFICIENT_DATA
    assert result.missing_required == ("donchian_high_20", "donchian_low_20", "donchian_high_55",
                                       "donchian_low_55", "exit_low_10")
    assert result.features["atr_20"] is None


# ----------------------------------------------------------------------------- Seykota

def closes_only(values):
    return [DailyClose(date=START + timedelta(days=i), close=D(v)) for i, v in enumerate(values)]


def test_seykota_aligned_with_hand_checked_averages():
    result = seykota_trend(closes_only([100 + i for i in range(220)]))   # 100 .. 319

    f = result.features
    assert f["sma_50"] == D("294.5")              # mean of 270..319
    assert f["sma_200"] == D("219.5")             # mean of 120..319
    assert f["sma_200_slope_20"] == D("10.0250626566")   # 20 sessions earlier: 199.5; 20 / 199.5
    assert f["volatility_20_annualised"] is not None
    assert result.stance is Stance.ALIGNED


def test_seykota_not_aligned_in_a_falling_series():
    result = seykota_trend(closes_only([400 - i for i in range(220)]))   # 400 .. 181

    f = result.features
    assert (f["sma_50"], f["sma_200"]) == (D("205.5"), D("280.5"))
    assert f["sma_200_slope_20"] == D("-6.6555740433")   # (280.5 - 300.5) / 300.5
    assert result.stance is Stance.NOT_ALIGNED


def test_seykota_mixed_when_the_close_drops_below_a_rising_average():
    values = [100 + i for i in range(219)] + [200]

    result = seykota_trend(closes_only(values))

    assert result.features["sma_50"] == D("292.12")     # (270 + ... + 318 + 200) / 50 = 14606 / 50
    assert result.features["sma_200"] == D("218.905")   # (120 + ... + 318 + 200) / 200 = 43781 / 200
    assert result.stance is Stance.MIXED


def test_seykota_works_on_close_only_gold_history_once_long_enough():
    assert seykota_trend(closes_only([100 + i for i in range(219)])).stance is Stance.INSUFFICIENT_DATA
    assert seykota_trend(closes_only([100 + i for i in range(220)])).stance is Stance.ALIGNED


# ----------------------------------------------------------------------------- Minervini

# Highs of the latest 60 sessions, linear between these (session, high) knots.
# Swing highs at 10, 30 and 50; lows are high - 2 and closes high - 1.
KNOTS = [(0, "230"), (10, "250"), (20, "227"), (30, "252"), (40, "241.4"), (50, "253"), (59, "250.48")]


def vcp_window(offset):
    highs = {}
    for (start, low_high), (end, high_high) in zip(KNOTS, KNOTS[1:]):
        step = (D(high_high) - D(low_high)) / (end - start)
        for k in range(start, end + 1):
            highs[k] = D(low_high) + step * (k - start)
    return [bar(offset + k, highs[k] - 1, highs[k], highs[k] - 2, "1000") for k in range(60)]


def vcp_series():
    """213 sessions rising 0.6 a day from 100 (high/low ±1), then the 60-session window."""
    base = banded([D(100) + D("0.6") * i for i in range(213)], spread="1")
    return base + vcp_window(213)


def test_swing_rule_by_hand_on_the_vcp_window():
    bars = _series.ordered_bars(vcp_series())

    depths = pullback_depths(bars)

    # 250 -> 225: 10 %;  252 -> 239.4: 12.6 / 252 = 5 %;  253 -> 248.48: 4.52 / 253 = 1.78656126482 %
    assert depths == (D("10"), D("5"), D("1.7865612648"))


def test_minervini_aligned_when_template_passes_and_pullbacks_contract():
    result = minervini_vcp(vcp_series())

    f = result.features
    assert f["close"] == D("249.48")
    assert f["high_252"] == D("253")
    assert f["low_252"] == D("111.6")          # session 21 of the base: 112.6 - 1
    assert f["volume_ratio_10_50"] == D("1")
    assert all(result.conditions[name] for name in (
        "close_above_sma_150_and_sma_200", "sma_150_above_sma_200", "sma_200_slope_21_positive",
        "sma_50_above_sma_150_above_sma_200", "close_above_sma_50",
        "close_at_least_30pct_above_low_252", "close_within_25pct_of_high_252"))
    assert result.conditions["pullbacks_contracting"] is True
    assert result.stance is Stance.ALIGNED


def test_minervini_mixed_when_the_template_passes_without_contractions():
    result = minervini_vcp(banded([D(100) + D("0.5") * i for i in range(273)], spread="1"))

    assert result.pullback_depths == ()            # a straight line has no swing highs
    assert result.conditions["pullbacks_contracting"] is False
    assert result.stance is Stance.MIXED


def test_minervini_not_aligned_when_three_or_more_checks_fail():
    result = minervini_vcp(banded([D(400) - D("0.5") * i for i in range(273)], spread="1"))

    failed = [name for name, passed in result.conditions.items() if passed is False and name != "pullbacks_contracting"]
    assert len(failed) >= 3
    assert result.stance is Stance.NOT_ALIGNED


def test_minervini_insufficient_below_273_sessions_or_without_highs():
    short = minervini_vcp(vcp_series()[1:])
    close_only = minervini_vcp(closes_only([100 + i for i in range(273)]))

    assert short.stance is Stance.INSUFFICIENT_DATA and short.missing_required[0] == HISTORY
    assert close_only.stance is Stance.INSUFFICIENT_DATA
    assert close_only.missing_required == ("low_252", "high_252")
    assert close_only.pullback_depths is None


def test_swing_tie_counts_the_later_high():
    highs = [D(100)] * 60
    highs[20] = highs[21] = D(110)
    window = [bar(i, h - 1, h, D(95), "1") for i, h in enumerate(highs)]

    # One swing high (session 21), falling to the 95 low after it: 15 / 110 = 13.6363636364 %.
    assert pullback_depths(_series.ordered_bars(window)) == (D("13.6363636364"),)


# ----------------------------------------------------------------------------- shared

def test_lens_applicability_follows_the_contract_table():
    assert applies_to("darvas-box", "bist100") and applies_to("darvas-box", "sp500")
    assert not applies_to("darvas-box", "crypto") and not applies_to("minervini-vcp", "gold_tr")
    assert all(applies_to("turtle-trading", c) and applies_to("seykota-systematic-trend", c)
               for c in ("gold_tr", "commodity", "bist100", "sp500", "crypto"))
    assert not applies_to("unknown", "bist100")


def test_compute_lens_dispatches_and_rejects_unknown_names():
    assert compute_lens("turtle-trading", turtle_series(("102", "102.5", "100"))).lens == "turtle-trading"
    with pytest.raises(ValueError):
        compute_lens("graham-value", [])


def test_empty_history_is_insufficient_for_every_lens():
    for lens in ("darvas-box", "turtle-trading", "seykota-systematic-trend", "minervini-vcp"):
        result = compute_lens(lens, [])
        assert result.stance is Stance.INSUFFICIENT_DATA and result.as_of is None


@pytest.mark.parametrize("history", [
    [bar(0, "100"), bar(0, "101")],                       # same date twice
    [bar(0, "100", high="99", low="100")],                # high below low
    [bar(0, "0")],                                        # non-positive close
    [bar(0, "100", volume="-1")],                         # negative volume
    [DailyClose(date=START, close=100.5)],                # float, not Decimal
])
def test_invalid_history_is_rejected(history):
    with pytest.raises(ValueError):
        seykota_trend(history)


def test_results_do_not_depend_on_input_order():
    series = darvas_series(("127", "127.5", "125", "2000"))

    assert darvas_box(list(reversed(series))) == darvas_box(series)
