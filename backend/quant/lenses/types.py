"""Result types shared by the four lenses (API_CONTRACT §8.2–8.3)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional

DARVAS = "darvas-box"
TURTLE = "turtle-trading"
SEYKOTA = "seykota-systematic-trend"
MINERVINI = "minervini-vcp"
LENSES = (DARVAS, TURTLE, SEYKOTA, MINERVINI)

ALL_CATEGORIES = ("gold_tr", "commodity", "bist100", "sp500", "crypto")
LENS_CATEGORIES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    DARVAS: ("bist100", "sp500"),
    TURTLE: ALL_CATEGORIES,
    SEYKOTA: ALL_CATEGORIES,
    MINERVINI: ("bist100", "sp500"),
})

# The entry that means "not enough sessions", as opposed to a missing fact id.
HISTORY = "history"


class Stance(str, Enum):
    ALIGNED = "aligned"
    MIXED = "mixed"
    NOT_ALIGNED = "not_aligned"
    INSUFFICIENT_DATA = "insufficient_data"


def applies_to(lens: str, category: str) -> bool:
    """Whether ``lens`` is defined for ``category`` (§8.3); unknown names are False."""
    return category in LENS_CATEGORIES.get(lens, ())


@dataclass(frozen=True)
class LensResult:
    """Facts and stance of one lens for one instrument.

    ``features`` holds the scalar facts in contract order (None when the
    history cannot give them). ``conditions`` records each rule that decided
    the stance (None when its inputs are missing). ``missing_required`` names
    the required fact ids that are None, or ``"history"`` when there are fewer
    than ``minimum`` sessions; it is empty unless the stance is
    ``insufficient_data``. ``pullback_depths`` is the Minervini contraction
    series (percent, oldest first), None for the other lenses or without
    high/low data.
    """

    lens: str
    stance: Stance
    as_of: Optional[date]
    observations: int
    minimum: int
    features: Mapping[str, Optional[Decimal]]
    conditions: Mapping[str, Optional[bool]]
    missing_required: tuple[str, ...]
    pullback_depths: Optional[tuple[Decimal, ...]] = None
    parameters: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))


def decide(
    lens: str,
    *,
    as_of: Optional[date],
    observations: int,
    minimum: int,
    features: dict[str, Optional[Decimal]],
    required: tuple[str, ...],
    conditions: dict[str, Optional[bool]],
    aligned: Optional[bool],
    not_aligned: Optional[bool],
    pullback_depths: Optional[tuple[Decimal, ...]] = None,
    parameters: Optional[dict[str, object]] = None,
) -> LensResult:
    """Apply the shared stance order: insufficient, then aligned, then not aligned, else mixed."""
    missing = tuple(fact for fact in required if features.get(fact) is None)
    if observations < minimum:
        missing = (HISTORY, *missing)
    if missing or aligned is None or not_aligned is None:
        stance = Stance.INSUFFICIENT_DATA
    elif aligned:
        stance = Stance.ALIGNED
    elif not_aligned:
        stance = Stance.NOT_ALIGNED
    else:
        stance = Stance.MIXED
    return LensResult(
        lens=lens, stance=stance, as_of=as_of, observations=observations, minimum=minimum,
        features=MappingProxyType(dict(features)), conditions=MappingProxyType(dict(conditions)),
        missing_required=missing if stance is Stance.INSUFFICIENT_DATA else (),
        pullback_depths=pullback_depths, parameters=MappingProxyType(dict(parameters or {})),
    )


def all_known(*values: Optional[bool]) -> Optional[bool]:
    """``all(values)``, or None when any value is unknown."""
    return None if any(value is None for value in values) else all(values)


def any_known(*values: Optional[bool]) -> Optional[bool]:
    """``any(values)`` when a known value is True or all are known; otherwise None."""
    if any(value is True for value in values):
        return True
    return None if any(value is None for value in values) else False


def compare(left: Optional[Decimal], op: str, right: Optional[Decimal]) -> Optional[bool]:
    """A comparison that is None when either side is missing."""
    if left is None or right is None:
        return None
    return {">": left > right, ">=": left >= right, "<": left < right, "<=": left <= right}[op]
