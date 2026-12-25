"""
The median and the range of several runs.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import numpy as np

# The range of several runs goes from the first to the last of these percentiles
_PERCENTILES = (5, 50, 95)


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
