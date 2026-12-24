"""What counts as rounding in the water balance of an element. Zero PyQt6 dependencies."""
from __future__ import annotations

import sys


def without_rounding(difference: float, limit: float, moved: float) -> float:
    """
    By how much an amount of water differs from `limit`, or 0 if that is only because a
    computer rounds every number. Such a difference is no water: no shortage, no overflow
    and no delivery. All three are volumes, or all three are flows.

    What rounding can do depends on the size of the limit and on what `moved` in the step,
    where every flow counts by its size, in or out. A single step is off by less than 2
    times the precision of its numbers. But a steady flow that fills or empties a store
    adds up the rounding of all its steps, and the last one moves only a small part of the
    water: after 168 steps the rounding is almost 1e-12 of that part.
    """
    rounding = 4 * sys.float_info.epsilon * abs(limit) + 1e-12 * moved
    return 0.0 if abs(difference) < rounding else difference
