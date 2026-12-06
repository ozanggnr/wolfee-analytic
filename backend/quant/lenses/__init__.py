"""Deterministic lens facts and stances (API_CONTRACT §8.3, REQ-46 a).

Each lens turns completed daily bars from ``price_history`` (``DailyBar``, or
``DailyClose`` for close-only history) into named facts and a stance. The
parameters are fixed in the lens modules; nothing here reads the vendored
``backend/ai/skills`` files, a user's holdings or any model output.
"""
from __future__ import annotations

from typing import Callable, Sequence

from quant.lenses.darvas import darvas_box
from quant.lenses.minervini import minervini_vcp, pullback_depths
from quant.lenses.seykota import seykota_trend
from quant.lenses.turtle import turtle_trading, wilder_atr
from quant.lenses.types import (
    ALL_CATEGORIES, DARVAS, HISTORY, LENS_CATEGORIES, LENSES, MINERVINI, SEYKOTA, TURTLE,
    LensResult, Stance, applies_to,
)

_COMPUTE: dict[str, Callable[[Sequence[object]], LensResult]] = {
    DARVAS: darvas_box,
    TURTLE: turtle_trading,
    SEYKOTA: seykota_trend,
    MINERVINI: minervini_vcp,
}


def compute_lens(lens: str, history: Sequence[object]) -> LensResult:
    """Facts and stance of ``lens`` for ``history``; ValueError for an unknown lens."""
    try:
        compute = _COMPUTE[lens]
    except KeyError:
        raise ValueError(f"unknown lens {lens!r}") from None
    return compute(history)


__all__ = [
    "ALL_CATEGORIES", "DARVAS", "HISTORY", "LENS_CATEGORIES", "LENSES", "MINERVINI", "SEYKOTA", "TURTLE",
    "LensResult", "Stance", "applies_to", "compute_lens", "darvas_box", "minervini_vcp",
    "pullback_depths", "seykota_trend", "turtle_trading", "wilder_atr",
]
