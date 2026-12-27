"""
What a run comes to, such as its highest value, and the median and the range of several runs.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import numpy as np

from hydrosim.model.rounding import largest_noise

# The range of several runs goes from the first to the last of these percentiles
_PERCENTILES = (5, 50, 95)

# So many values at a time are looked at by summarise(). That needs little memory besides them
_AT_ONCE = 1_000_000


def summarise(runs: np.ndarray, dt: float) -> dict[str, tuple[float, float | None, float | None]]:
    """
    Of the values of a series, with a row for each run and a column for each step of `dt` days:
    the lowest, the highest, the mean, the last, their sum x dt, and in how many days there is
    any, for which rounding does not count.

    Each of these is worked out for every run. Of a single one this is the value, with twice None
    after it. Of several it is the median over the runs, then the 5th and the 95th percentile.

    A run with something that is no number has none of the values, not even a last one, and
    median_and_range() then says the same of all runs. Infinite values count like others.
    """
    names  = ("Lowest", "Highest", "Mean", "Last", "Total", "Days above 0")
    steps  = runs.shape[1]
    found  = np.empty((len(names), len(runs)))
    lowest, highest, mean, last, total, days = found
    at_once = max(1, _AT_ONCE // steps)
    with np.errstate(invalid="ignore", over="ignore"):      # a value can be infinite, or huge
        for first in range(0, len(runs), at_once):
            here = slice(first, first + at_once)
            part = runs[here]
            part.min(axis=1, out=lowest[here])
            part.max(axis=1, out=highest[here])
            part.sum(axis=1, out=total[here])
            last[here] = part[:, -1]
            noise      = largest_noise(np.maximum(np.abs(lowest[here]), np.abs(highest[here])))
            days[here] = np.count_nonzero(part > noise[:, None], axis=1)
        mean[:] = total / steps
        total  *= dt
        days   *= dt
    found[:, np.isnan(lowest)] = np.nan
    if len(runs) == 1:
        return {name: (float(value), None, None) for name, (value,) in zip(names, found)}
    low, median, high = median_and_range(found).tolist()
    return dict(zip(names, zip(median, low, high)))


def median_and_range(rows: np.ndarray) -> np.ndarray:
    """
    The 5th percentile, the median and the 95th of each row, as three rows. The values of a row
    are in another order afterwards.

    A percentile lies between two values of the row, or just on one. If one of the two is
    infinite, so is the percentile. A row with something that is no number has none of the three.
    """
    last   = rows.shape[1] - 1
    places = [divmod(percent * last, 100) for percent in _PERCENTILES]
    used   = {last, *(place + more for place, rest in places for more in (0, rest > 0))}
    rows.partition(sorted(used), axis=1)

    found = np.empty((len(places), len(rows)))
    with np.errstate(invalid="ignore", over="ignore"):      # a value can be infinite, or huge
        for row, (place, rest) in zip(found, places):
            low, high, part = rows[:, place], rows[:, place + (rest > 0)], rest / 100
            row[:] = low + (high - low) * part
            odd = ~np.isfinite(row)     # "inf - inf" is no number, and a difference can be too large
            low, high = low[odd], high[odd]
            row[odd] = np.where(low == high, low, low * (1 - part) + high * part)
    found[:, np.isnan(rows[:, last])] = np.nan      # which comes after all numbers
    return found
