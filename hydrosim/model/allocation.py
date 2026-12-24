"""Sharing an amount of water among users by priority. Zero PyQt6 dependencies."""
from __future__ import annotations

from collections.abc import Sequence


def allocate(
    available:    float,
    requests:     Sequence[tuple[float, float]],
    proportional: bool = False,
) -> list[float]:
    """
    What each request gets, in the order given. A request is (priority, amount), and
    priority 1 is served before 2. Requests of the same priority that cannot all be met
    share what is left in proportion to their amounts, or else equally: nobody gets more
    than asked, and what one leaves goes to the others. An amount below 0, or one that
    is no number, counts as 0.
    """
    asked = [max(0.0, float(amount)) for _, amount in requests]
    left  = max(0.0, available)
    if sum(asked) <= left:
        return asked            # exactly, whatever the rounding below would do
    given = [0.0] * len(asked)
    for priority in sorted({priority for priority, _ in requests}):
        group = [n for n, (p, _) in enumerate(requests) if p == priority]
        total = sum(asked[n] for n in group)
        if total <= left:
            for n in group:
                given[n] = asked[n]
            left -= total
            continue
        if proportional:
            for n in group:
                given[n] = asked[n] * (left / total)
        else:
            group.sort(key=lambda n: asked[n])
            for waiting, n in zip(range(len(group), 0, -1), group):
                given[n] = min(asked[n], left / waiting)
                left -= given[n]
        break                   # nothing is left for a later priority
    return given
