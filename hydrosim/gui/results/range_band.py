"""The range of several runs in a chart, as a band behind the line of their median."""
from __future__ import annotations

import numpy as np
from matplotlib.axes import Axes
from matplotlib.collections import PolyCollection
from matplotlib.transforms import Bbox

# For so many places in each pixel of the width the band is worked out, if there are more steps
_PER_PIXEL = 4


class RangeBand(PolyCollection):
    """
    What Axes.fill_between() makes, with a gap where an end of the range is no number or is
    infinite, for a run of any length: ten of these with 100 years of days would take most of the
    time of a drawing. So it only fills what is in view, and where many steps fall into a pixel,
    from the lowest to the highest of them. It is worked out again in every drawing, because the
    view, the size and the dots per inch of a saved picture can be others.
    """

    def __init__(self, times: np.ndarray, low: np.ndarray, high: np.ndarray, **look):
        super().__init__([], linewidth=0, **look)
        unknown = ~(np.isfinite(low) & np.isfinite(high))
        self._times = times
        self._low   = np.where(unknown, np.nan, low)
        self._high  = np.where(unknown, np.nan, high)

    def add_to(self, axes: Axes, scale: Axes) -> None:
        """
        Draw it in `axes` with the Y axis of `scale`, which has the same X axis. All that is in
        the axes on the right is drawn over all in the left ones, so its bands belong there.
        """
        self.set_transform(scale.transData)
        axes.add_collection(self, autolim=False)
        known = np.flatnonzero(~np.isnan(self._low))
        if len(known):
            scale.update_datalim([(self._times[known[0]], np.nanmin(self._low)),
                                  (self._times[known[-1]], np.nanmax(self._high))])

    def draw(self, renderer) -> None:
        self.set_verts(self._outlines())
        super().draw(renderer)

    def get_datalim(self, transData) -> Bbox:
        return Bbox.null()      # see add_to()

    def _outlines(self) -> list[np.ndarray]:
        """Around each part without a gap: along the low ends, and back along the high ones."""
        times, low, high = self._times, self._low, self._high
        if self.axes.get_xscale() == "linear":
            start, end = sorted(self.axes.get_xlim())
            in_view = slice(max(0, np.searchsorted(times, start) - 1), np.searchsorted(times, end, "right") + 1)
            times, low, high = times[in_view], low[in_view], high[in_view]
            in_one = len(times) // max(1, int(_PER_PIXEL * self.axes.bbox.width))
            if in_one > 1:
                firsts = np.arange(0, len(times), in_one)
                times  = times[firsts]
                low    = np.fmin.reduceat(low, firsts)      # which passes over what is no number
                high   = np.fmax.reduceat(high, firsts)
        edges = np.flatnonzero(np.diff(~np.isnan(low), prepend=False, append=False)).reshape(-1, 2)
        return [np.column_stack([np.concatenate([times[a:b], times[a:b][::-1]]),
                                 np.concatenate([low[a:b], high[a:b][::-1]])]) for a, b in edges]
