"""What counts as rounding in the water balance of an element. Zero PyQt6 dependencies."""
from __future__ import annotations

import sys

# Every step is rounded at the size of what a store holds, and a steady flow that fills or
# empties the store adds that up. Over 365 equal steps it comes to 4e-14 of the limit where
# it ends, or, if that is 0, to 4e-12 of the volume of one step. Over 1000 steps it can be
# more than these.
_OF_THE_LIMIT = 1e-13
_OF_THE_FLOWS = 1e-11


def without_rounding(difference: float, limit: float, moved: float) -> float:
    """
    By how much an amount of water differs from `limit`, or 0 if that is only because a
    computer rounds every number. Such a difference is no event: no shortage, no overflow
    and no delivery. All three are volumes, or all three are flows. `moved` is what moves
    in the step, where every flow counts by its size, in or out.

    A trickle into a full store can be as small in one step, and is real all the same. So
    the store keeps what is beyond its limit, though it shows the limit, until that adds up
    to more than rounding. Else water would be lost in every step. It keeps nothing that
    is_on() calls rounding: that is small only beside the flows of this step, and would be
    an event in the next one, if less flows then.
    """
    is_rounding = abs(difference) < _OF_THE_LIMIT * abs(limit) + _OF_THE_FLOWS * moved
    return 0.0 if is_rounding else difference


def is_on(limit: float, storage: float, moved: float) -> bool:
    """
    True if the storage is on the limit but for rounding, and a store then holds just the
    limit. The part for the size of the limit is only that of a few steps here, so that a
    small loss from a large store shows, and a trickle into a full one adds up. Of a trickle
    beside large flows, less than 1e-11 of these is dropped.
    """
    return abs(storage - limit) < 4 * sys.float_info.epsilon * abs(limit) + _OF_THE_FLOWS * moved
