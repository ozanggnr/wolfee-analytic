"""Fixed wording of the lens responses (API_CONTRACT §8.2, REQ-46 b).

Everything here is written for Wolfee from the method descriptions reviewed in
``backend/ai/skills/PROVENANCE.md``; nothing is loaded from those files. The
template items are built from the computed conditions only, and every number
an item states is the formatted value of a fact it cites, or appears in that
fact's fixed label (a window length or a rule threshold).
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Callable, Mapping

from quant.lenses import DARVAS, MINERVINI, SEYKOTA, TURTLE, LensResult, Stance

METHOD_SOURCE = "questflowai/investorskills@2844d78, MIT"

PRICE, PERCENT, RATIO, COUNT = "price", "percent", "ratio", "count"


@dataclass(frozen=True)
class Item:
    text: str
    fact_refs: tuple[str, ...]


@dataclass(frozen=True)
class Method:
    name: str
    summary: str


METHODS: Mapping[str, Method] = MappingProxyType({
    DARVAS: Method("Darvas Box", (
        "Looks for a price that has formed a trading range (a box) near its 52-week high and then "
        "closes above that range on above-average volume. Wolfee measures the box over the 20 "
        "sessions before the latest close and compares volume with its 50-session average.")),
    TURTLE: Method("Turtle Trading", (
        "A rule-based trend method built on price channels: a close above the highest high of the "
        "previous 20 or 55 sessions marks a breakout, and a close below the lowest low of the "
        "previous 10 sessions marks its end. Wolfee reports the channels and the 20-session "
        "average true range; the method's sizing rules are left out.")),
    SEYKOTA: Method("Seykota Systematic Trend", (
        "A systematic trend view that compares the close with its 50- and 200-session simple "
        "averages and checks the direction of the 200-session average over 20 sessions. "
        "Volatility is shown for context.")),
    MINERVINI: Method("Minervini Trend Template and VCP", (
        "Checks seven Trend Template conditions on the 50-, 150- and 200-session averages and the "
        "52-week range, then looks for a volatility contraction pattern: successive pullbacks "
        "over the latest 60 sessions, each shallower than the one before.")),
})

STANCE_LABELS: Mapping[str, Mapping[Stance, str]] = MappingProxyType({
    DARVAS: MappingProxyType({
        Stance.ALIGNED: "Close is above the 20-session box, near the 52-week high, on high volume",
        Stance.MIXED: "Some Darvas Box conditions are met, not all",
        Stance.NOT_ALIGNED: "Close is below the box or far below the 52-week high",
        Stance.INSUFFICIENT_DATA: "Not enough price history for the Darvas Box view",
    }),
    TURTLE: MappingProxyType({
        Stance.ALIGNED: "Close is above the prior 20- or 55-session high",
        Stance.MIXED: "Close is inside the price channels",
        Stance.NOT_ALIGNED: "Close is below the prior 10-session low",
        Stance.INSUFFICIENT_DATA: "Not enough price history for the Turtle Trading view",
    }),
    SEYKOTA: MappingProxyType({
        Stance.ALIGNED: "Close, 50- and 200-session averages are in a rising order",
        Stance.MIXED: "The averages do not point in one direction",
        Stance.NOT_ALIGNED: "Close, 50- and 200-session averages are in a falling order",
        Stance.INSUFFICIENT_DATA: "Not enough price history for the trend view",
    }),
    MINERVINI: MappingProxyType({
        Stance.ALIGNED: "All Trend Template checks pass and pullbacks are contracting",
        Stance.MIXED: "Some Trend Template or contraction conditions are not met",
        Stance.NOT_ALIGNED: "Three or more Trend Template checks fail",
        Stance.INSUFFICIENT_DATA: "Not enough price history for the Trend Template view",
    }),
})

# (lens, category) pairs the method can never cover, whatever history is stored (API_CONTRACT §8.3,
# D11 (2), REQ-48): Turkish gold has closing prices only, and the Turtle channels need daily highs
# and lows. They are never built from closes.
NOT_AVAILABLE: Mapping[tuple[str, str], str] = MappingProxyType({
    (TURTLE, "gold_tr"): "Not available for this asset: needs daily highs and lows",
})


def stance_label(lens: str, category: str, stance: Stance) -> str:
    """The fixed label of ``stance``; the not-available sentence for a pair in NOT_AVAILABLE."""
    if stance is Stance.INSUFFICIENT_DATA and (lens, category) in NOT_AVAILABLE:
        return NOT_AVAILABLE[(lens, category)]
    return STANCE_LABELS[lens][stance]

# Fact id -> (label, kind). Thresholds appear in labels so items may state them.
FACT_SPECS: Mapping[str, tuple[str, str]] = MappingProxyType({
    "sessions_stored": ("Daily sessions stored", COUNT),
    "sessions_required": ("Daily sessions this method uses", COUNT),
    "close": ("Latest close", PRICE),
    "high_252": ("Highest high, 252 sessions (52 weeks)", PRICE),
    "low_252": ("Lowest low, 252 sessions (52 weeks)", PRICE),
    "pct_from_high_252": ("Close versus the 252-session high (aligned within 5, not aligned beyond 25)", PERCENT),
    "box_high_20": ("Box high: highest high of the 20 sessions before the latest", PRICE),
    "box_low_20": ("Box low: lowest low of the 20 sessions before the latest", PRICE),
    "box_depth_pct": ("Box depth, 20 sessions", PERCENT),
    "volume_ratio_50": ("Latest volume as a multiple of its 50-session average (the method looks for 1.5 or more)",
                        RATIO),
    "donchian_high_20": ("Highest high of the 20 sessions before the latest", PRICE),
    "donchian_low_20": ("Lowest low of the 20 sessions before the latest", PRICE),
    "donchian_high_55": ("Highest high of the 55 sessions before the latest", PRICE),
    "donchian_low_55": ("Lowest low of the 55 sessions before the latest", PRICE),
    "exit_low_10": ("Lowest low of the 10 sessions before the latest", PRICE),
    "atr_20": ("Average true range, 20 sessions (Wilder)", PRICE),
    "sma_50": ("50-session simple average", PRICE),
    "sma_150": ("150-session simple average", PRICE),
    "sma_200": ("200-session simple average", PRICE),
    "sma_200_slope_20": ("Change of the 200-session average over 20 sessions", PERCENT),
    "sma_200_slope_21": ("Change of the 200-session average over 21 sessions", PERCENT),
    "volatility_20_annualised": ("Volatility of 20 daily returns, annualised", PERCENT),
    "volume_ratio_10_50": ("Average volume of 10 sessions as a multiple of 50 sessions", RATIO),
    "trend_template_passed": ("Trend Template checks passed, of 7", COUNT),
    "pullback_count_60": ("Swing pullbacks in the latest 60 sessions", COUNT),
})

# Labels that carry a lens's own thresholds.
LABEL_OVERRIDES: Mapping[str, Mapping[str, str]] = MappingProxyType({
    MINERVINI: MappingProxyType({
        "low_252": "Lowest low, 252 sessions (52 weeks); the template wants the close at least 30% above it",
        "high_252": "Highest high, 252 sessions (52 weeks); the template wants the close within 25% of it",
    }),
})


def fact_label(lens: str, fact_id: str) -> str:
    return LABEL_OVERRIDES.get(lens, {}).get(fact_id) or FACT_SPECS[fact_id][0]


def pullback_spec(index: int, count: int) -> tuple[str, str]:
    """Fact id and label of the ``index``-th (1-based) of ``count`` pullbacks, oldest first; a percent."""
    return f"pullback_depths_60_{index}", f"Pullback {index} of {count} in the latest 60 sessions, depth"


ALWAYS_MISSING: Mapping[str, tuple[str, ...]] = MappingProxyType({
    DARVAS: ("Relative strength versus a benchmark or industry",),
    TURTLE: ("Portfolio heat and unit sizing (left out on purpose)",),
    SEYKOTA: ("Backtest of the rule on this instrument", "Portfolio heat and unit sizing (left out on purpose)"),
    MINERVINI: ("Earnings and sales growth", "Relative strength versus a benchmark or industry"),
})

_PRICE_ONLY = Item("This view uses price and volume history only; news and company results are not part of it.", ())

Values = Mapping[str, str]
Items = tuple[tuple[Item, ...], tuple[Item, ...], tuple[Item, ...]]


def template_items(result: LensResult, values: Values) -> Items:
    """Reasons, what-would-change and risk items for ``result``; ``values`` are the formatted facts."""
    if result.stance is Stance.INSUFFICIENT_DATA:
        return _insufficient(result)
    return _BUILDERS[result.lens](result, values)


def _insufficient(result: LensResult) -> Items:
    if result.observations < result.minimum:
        reason = Item(f"{result.observations} daily sessions are stored; this method uses at least "
                      f"{result.minimum}.", ("sessions_stored", "sessions_required"))
        change = (Item(f"The view can be formed once {result.minimum} daily sessions are stored.",
                       ("sessions_required",)),)
    else:
        reason = Item(f"The {result.observations} stored sessions lack the high, low or volume data this "
                      "method uses.", ("sessions_stored",))
        change = ()
    return (reason,), change, (_PRICE_ONLY,)


def not_available_items(result: LensResult) -> Items:
    """Items for a NOT_AVAILABLE pair: no "once N sessions are stored", since more history never helps."""
    reason = Item(f"The {result.observations} stored sessions for this asset have closing prices only; "
                  "this method uses daily highs and lows.", ("sessions_stored",))
    return (reason,), (), (_PRICE_ONLY,)


def _darvas(result: LensResult, v: Values) -> Items:
    c = result.conditions
    if c["close_above_box_high_20"]:
        box = Item(f"The close of {v['close']} is above the box high of {v['box_high_20']}.", ("close", "box_high_20"))
    elif c["close_below_box_low_20"]:
        box = Item(f"The close of {v['close']} is below the box low of {v['box_low_20']}.", ("close", "box_low_20"))
    else:
        box = Item(f"The close of {v['close']} is inside the box, between {v['box_low_20']} and "
                   f"{v['box_high_20']}.", ("close", "box_low_20", "box_high_20"))
    reasons = (
        box,
        Item(f"The close is {v['pct_from_high_252']}% from the 52-week high of {v['high_252']}.",
             ("pct_from_high_252", "high_252")),
        Item(f"Latest volume is {v['volume_ratio_50']} times its 50-session average.", ("volume_ratio_50",)),
        Item(f"The box is {v['box_depth_pct']}% deep.", ("box_depth_pct",)),
    )
    if result.stance is Stance.ALIGNED:
        change = (Item(f"A close below the box low of {v['box_low_20']} would change this view.", ("box_low_20",)),)
    elif result.stance is Stance.NOT_ALIGNED:
        change = (Item(f"A close back inside or above the box, whose high is {v['box_high_20']}, would change "
                       "this view.", ("box_high_20",)),)
    else:
        change = (Item(f"A close above the box high of {v['box_high_20']} with volume at least 1.5 times its "
                       "50-session average would make this aligned.", ("box_high_20", "volume_ratio_50")),)
    risks = (Item("A close above a box can fall back into it; the box levels are past prices, not forecasts.",
                  ("box_high_20", "box_low_20")), _PRICE_ONLY)
    return reasons, change, risks


def _turtle(result: LensResult, v: Values) -> Items:
    c = result.conditions
    if c["close_above_donchian_high_55"]:
        first = Item(f"The close of {v['close']} is above the 55-session high of {v['donchian_high_55']}.",
                     ("close", "donchian_high_55"))
    elif c["close_above_donchian_high_20"]:
        first = Item(f"The close of {v['close']} is above the 20-session high of {v['donchian_high_20']}.",
                     ("close", "donchian_high_20"))
    elif c["close_below_exit_low_10"]:
        first = Item(f"The close of {v['close']} is below the 10-session low of {v['exit_low_10']}.",
                     ("close", "exit_low_10"))
    else:
        first = Item(f"The close of {v['close']} is inside the 20-session channel from {v['donchian_low_20']} "
                     f"to {v['donchian_high_20']}.", ("close", "donchian_low_20", "donchian_high_20"))
    reasons = [first, Item(f"The 55-session channel runs from {v['donchian_low_55']} to {v['donchian_high_55']}.",
                           ("donchian_low_55", "donchian_high_55"))]
    if "atr_20" in v:
        reasons.append(Item(f"The 20-session average true range is {v['atr_20']}.", ("atr_20",)))
    above = Item(f"A close above the 20-session high of {v['donchian_high_20']} would make this aligned.",
                 ("donchian_high_20",))
    below = Item(f"A close below the 10-session low of {v['exit_low_10']} would make this not aligned.",
                 ("exit_low_10",))
    change = {Stance.ALIGNED: (below,), Stance.NOT_ALIGNED: (above,)}.get(result.stance, (above, below))
    risks = (Item("Channel breaks often reverse; the channels are past prices, not forecasts.",
                  ("donchian_high_20", "donchian_low_20")), _PRICE_ONLY)
    return tuple(reasons), change, risks


def _seykota(result: LensResult, v: Values) -> Items:
    c = result.conditions
    close_side = "above" if c["close_above_sma_50"] else "below" if c["close_below_sma_50"] else "at"
    average_side = "above" if c["sma_50_above_sma_200"] else "below" if c["sma_50_below_sma_200"] else "level with"
    reasons = [
        Item(f"The close of {v['close']} is {close_side} the 50-session average of {v['sma_50']}.", ("close", "sma_50")),
        Item(f"The 50-session average of {v['sma_50']} is {average_side} the 200-session average of {v['sma_200']}.",
             ("sma_50", "sma_200")),
        Item(f"The 200-session average changed by {v['sma_200_slope_20']}% over 20 sessions.", ("sma_200_slope_20",)),
    ]
    if "volatility_20_annualised" in v:
        reasons.append(Item(f"Annualised volatility of the last 20 daily returns is {v['volatility_20_annualised']}%.",
                            ("volatility_20_annualised",)))
    if result.stance is Stance.MIXED:
        change = (Item("The view would be aligned with the close above the 50-session average, that average above "
                       "the 200-session average, and the 200-session average rising over 20 sessions.",
                       ("sma_50", "sma_200", "sma_200_slope_20")),)
    else:
        change = (Item(f"A close on the other side of the 50-session average of {v['sma_50']} would change this "
                       "view.", ("sma_50",)),)
    risks = (Item("Moving averages lag: they turn only after prices have turned.", ("sma_50", "sma_200")),
             Item("A backtest of this rule on this instrument is not available.", ()))
    return tuple(reasons), change, risks


_CHECK_CHANGES: Mapping[str, tuple[str, tuple[str, ...]]] = MappingProxyType({
    "close_above_sma_150_and_sma_200": ("A close above the 150- and 200-session averages would meet one more check.",
                                        ("sma_150", "sma_200")),
    "sma_150_above_sma_200": ("The 150-session average rising above the 200-session average would meet one more "
                              "check.", ("sma_150", "sma_200")),
    "sma_200_slope_21_positive": ("A rising 200-session average over 21 sessions would meet one more check.",
                                  ("sma_200_slope_21",)),
    "sma_50_above_sma_150_above_sma_200": ("The 50-session average above the 150-session average, and that above the "
                                           "200-session average, would meet one more check.",
                                           ("sma_50", "sma_150", "sma_200")),
    "close_above_sma_50": ("A close above the 50-session average would meet one more check.", ("sma_50",)),
    "close_at_least_30pct_above_low_252": ("A close at least 30% above the 52-week low would meet one more check.",
                                           ("low_252",)),
    "close_within_25pct_of_high_252": ("A close within 25% of the 52-week high would meet one more check.",
                                       ("high_252",)),
})


def _minervini(result: LensResult, v: Values) -> Items:
    depth_refs = tuple(sorted((k for k in v if k.startswith("pullback_depths_60_")), key=lambda k: int(k.rsplit("_", 1)[1])))
    if not depth_refs:
        pullbacks = Item("No swing pullback was found in the latest 60 sessions.", ("pullback_count_60",))
    else:
        shape = ("each shallower than the one before" if result.conditions["pullbacks_contracting"]
                 else "not each shallower than the one before")
        depths = ", ".join(f"{v[ref]}%" for ref in depth_refs)
        pullbacks = Item(f"Pullbacks in the latest 60 sessions measured {depths}, {shape}.",
                         ("pullback_count_60", *depth_refs))
    reasons = (
        Item(f"{v['trend_template_passed']} of 7 Trend Template checks pass.", ("trend_template_passed",)),
        Item(f"The close is {v['close']}; the 50-, 150- and 200-session averages are {v['sma_50']}, {v['sma_150']} "
             f"and {v['sma_200']}.", ("close", "sma_50", "sma_150", "sma_200")),
        Item(f"The 52-week range runs from {v['low_252']} to {v['high_252']}.", ("low_252", "high_252")),
        pullbacks,
        Item(f"Average volume over 10 sessions is {v['volume_ratio_10_50']} times the 50-session average.",
             ("volume_ratio_10_50",)),
    )
    failed = [name for name in _CHECK_CHANGES if result.conditions.get(name) is False]
    if failed:
        change = tuple(Item(*_CHECK_CHANGES[name]) for name in failed[:3])
    elif result.stance is Stance.MIXED:
        change = (Item("A further pullback shallower than the last one would complete the contraction pattern.",
                       ("pullback_count_60",)),)
    else:
        change = (Item(f"A close below the 50-session average of {v['sma_50']} would fail a Trend Template check.",
                       ("sma_50",)),)
    risks = (Item("Earnings and sales growth, which this method also uses, are not available here.", ()),
             Item("Contraction patterns can fail; the pullback depths describe the past only.", depth_refs))
    return reasons, change, risks


_BUILDERS: Mapping[str, Callable[[LensResult, Values], Items]] = MappingProxyType({
    DARVAS: _darvas, TURTLE: _turtle, SEYKOTA: _seykota, MINERVINI: _minervini,
})
