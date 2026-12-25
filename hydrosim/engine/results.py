"""
ResultsStore — holds the complete time history of tracked output ports.
Pre-allocated at simulation start; populated by record() at each timestep.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

import numpy as np

from hydrosim.engine.statistics import median_and_range
from hydrosim.model.base import SimState


class WaterBalance:
    """
    What a store held at the start and at the end of a run, and the volume that each
    flow added to it, below 0 for water that left. Filled while the run goes on.
    """

    def __init__(self, stored: str, flows: Mapping[str, int], start: float):
        self._stored = stored               # as in ElementBase.balance_ports()
        self._flows  = flows
        self.start   = start
        self.end     = start
        self.volumes: dict[str, float] = {}     # by input or output, without unlinked inputs
        self.steps:   dict[str, int]   = {}     # in how many steps the flow was above 0

    def add_step(self, values: Mapping[str, float], dt: float) -> None:
        """Add a step, given the values of the linked inputs and of the outputs."""
        self.end = values[self._stored]
        for port, sign in self._flows.items():
            if port in values:
                self.volumes[port] = self.volumes.get(port, 0.0) + sign * values[port] * dt
                self.steps[port]   = self.steps.get(port, 0) + (values[port] > 0)

    @property
    def error(self) -> float:
        """The water that came from nowhere, below 0 if some is missing."""
        return self.end - self.start - sum(self.volumes.values())

    @property
    def closes(self) -> bool:
        """True if there is no error but for rounding. False if a value was no number."""
        moved = abs(self.start) + abs(self.end) + sum(map(abs, self.volumes.values()))
        return abs(self.error) <= 1e-9 * moved

    def gap(self, units: str) -> str:
        """The error in words: "2 L are missing"."""
        amount = f"{abs(self.error):.3g}" + ("" if units in ("", "-") else f" {units}")
        return f"{amount} {'are missing' if self.error < 0 else 'came from nowhere'}"


# The median and the range of several runs are worked out for a part of the steps at a time, with
# so many values in it. That needs little memory besides the results, and a stop can come between
_AT_ONCE = 1_000_000


class ResultsStore:
    """
    Stores simulation output as pre-allocated NumPy arrays, with a row for each run.
    Only ports that feed into a TimeHistoryResult are tracked (memory efficiency).

    What is shown of several runs is the median of each step, and the range between its 5th
    and 95th percentile, in which 9 of 10 runs are.
    """

    def __init__(
        self,
        timesteps:     np.ndarray,
        tracked:       list[tuple[str, str]],   # [(element_id, port_name), ...]
        element_names: dict[str, str],           # {element_id: element_name}
        runs:          int = 1,
        dt:            float = 1.0,              # days in a step
    ):
        self.timesteps     = timesteps
        self.element_names = element_names
        self.runs          = runs
        self.dt            = dt
        self._n            = len(timesteps)

        # Pre-allocate one float64 array of (runs, steps) per tracked (element_id, port_name) pair
        self._arrays: dict[tuple[str, str], np.ndarray] = {
            key: np.zeros((runs, self._n), dtype=np.float64)
            for key in tracked
        }
        # The 5th percentile, the median and the 95th of each step, once they were worked out
        self._ranges: dict[tuple[str, str], np.ndarray] = {}

        # The water balance of each store that took part, by element id. Only of a single run
        self.balances: dict[str, WaterBalance] = {}
        # What went wrong in some steps or runs, in plain sentences
        self.warnings: list[str] = []

        # Runtime metadata
        self.completed_steps: int   = 0         # of the present run, or of each when all are done
        self.was_stopped:     bool  = False
        self.run_duration_s:  float = 0.0       # of all runs

        self.begin_run(0)

    # ── Write ─────────────────────────────────────────────────────────────────

    def begin_run(self, index: int) -> None:
        """From now on, record() is about this run. The first one is number 0."""
        self._run  = index
        self._rows = {key: array[index] for key, array in self._arrays.items()}
        self.completed_steps = 0

    def record(self, step: int, state: SimState) -> None:
        """
        Record all tracked port values from state at the given step index.
        Called once per timestep by the runner.
        """
        for (element_id, port_name), row in self._rows.items():
            row[step] = state.get(element_id, port_name)
        self.completed_steps = step + 1

    def work_out_ranges(self, before_each_part: Callable[[], None] = lambda: None) -> None:
        """
        The median and the range of every series, to call once after the last run. It can take
        seconds: before_each_part is called again and again, and can raise to end it.
        """
        if self.runs > 1:
            for key in self._arrays:
                self._ranges[key] = self._range(key, before_each_part)

    # ── Read ──────────────────────────────────────────────────────────────────

    def get_series(self, element_id: str, port_name: str) -> np.ndarray:
        """
        What is shown for a specific port: the recorded values of a single run, or the median
        of each step of several. Raises KeyError if not tracked.
        """
        runs = self.get_runs(element_id, port_name)
        return runs[0] if self.runs == 1 else self._range_of(element_id, port_name)[1]

    def get_band(self, element_id: str, port_name: str) -> tuple[np.ndarray, np.ndarray] | None:
        """The 5th and the 95th percentile of each step, or None for a single run."""
        if self.runs == 1:
            return None
        low, _, high = self._range_of(element_id, port_name)
        return low, high

    def get_runs(self, element_id: str, port_name: str) -> np.ndarray:
        """The recorded values of a specific port, with a row for each run. Raises KeyError if not tracked."""
        key = (element_id, port_name)
        if key not in self._arrays:
            raise KeyError(
                f"Port ({element_id!r}, {port_name!r}) is not tracked. "
                f"Tracked ports: {list(self._arrays)}"
            )
        return self._arrays[key]

    def get_series_by_name(self, element_name: str, port_name: str) -> np.ndarray:
        """Lookup by human-readable element name instead of UUID."""
        element_id = next(
            (eid for eid, name in self.element_names.items() if name == element_name),
            None,
        )
        if element_id is None:
            raise KeyError(f"No element named {element_name!r} in results")
        return self.get_series(element_id, port_name)

    def get_all_series(self) -> dict[str, dict[str, np.ndarray]]:
        """
        Return all tracked series as a nested dict:
        {element_name: {port_name: np.ndarray}}
        """
        result: dict[str, dict[str, np.ndarray]] = {}
        for element_id, port_name in self._arrays:
            name = self.element_names.get(element_id, element_id)
            result.setdefault(name, {})[port_name] = self.get_series(element_id, port_name)
        return result

    def get_completed_timesteps(self) -> np.ndarray:
        """Return only the timesteps that were actually completed (handles early stop)."""
        return self.timesteps[: self.completed_steps]

    def export_dataframe(
        self, series: Iterable[tuple[str, str]] | None = None
    ) -> "pd.DataFrame":  # type: ignore[name-defined]
        """
        Export these series, given as (element_id, port_name), or all that are tracked as a
        Pandas DataFrame. Of several runs it has the median under the name of the series, and
        the range with "_p5" and "_p95" after that name.
        """
        import pandas as pd
        # No dict: an outlet can be called "Town_p5", next to one called "Town"
        names, columns = ["time_days"], [self.get_completed_timesteps()]
        for eid, port in self._arrays if series is None else series:
            name = f"{self.element_names.get(eid, eid)}.{port}"
            band = self.get_band(eid, port)
            for ending, values in (("", self.get_series(eid, port)), *zip(("_p5", "_p95"), band or ())):
                names.append(name + ending)
                columns.append(values[: self.completed_steps])
        table = pd.DataFrame(dict(enumerate(columns)))
        table.columns = names
        return table

    # ── State ─────────────────────────────────────────────────────────────────

    @property
    def is_complete(self) -> bool:
        return self._run == self.runs - 1 and self.completed_steps >= self._n and not self.was_stopped

    @property
    def tracked_ports(self) -> list[tuple[str, str]]:
        return list(self._arrays.keys())

    # ── Private helpers ───────────────────────────────────────────────────────

    def _range_of(self, element_id: str, port_name: str) -> np.ndarray:
        """Worked out only once, when all runs are there."""
        key = (element_id, port_name)
        if key in self._ranges:
            return self._ranges[key]
        found = self._range(key)
        if self.is_complete:
            self._ranges[key] = found
        return found

    def _range(
        self, key: tuple[str, str], before_each_part: Callable[[], None] = lambda: None
    ) -> np.ndarray:
        """The 5th percentile, the median and the 95th of each step of a series, as three rows."""
        values = self._arrays[key]
        found  = np.empty((3, self._n))
        steps  = max(1, _AT_ONCE // self.runs)
        for first in range(0, self._n, steps):
            before_each_part()
            here = slice(first, first + steps)
            # A copy with the values of a step next to each other, which numpy can put in order
            found[:, here] = median_and_range(values[:, here].T.copy())
        return found
