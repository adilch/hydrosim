"""
ResultsStore — holds the complete time history of tracked output ports.
Pre-allocated at simulation start; populated by record() at each timestep.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

from collections.abc import Mapping

import numpy as np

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


class ResultsStore:
    """
    Stores simulation output as pre-allocated NumPy arrays.
    Only ports that feed into a TimeHistoryResult are tracked (memory efficiency).
    """

    def __init__(
        self,
        timesteps:     np.ndarray,
        tracked:       list[tuple[str, str]],   # [(element_id, port_name), ...]
        element_names: dict[str, str],           # {element_id: element_name}
    ):
        self.timesteps     = timesteps
        self.element_names = element_names
        self._n            = len(timesteps)

        # Pre-allocate one float64 array per tracked (element_id, port_name) pair
        self._arrays: dict[tuple[str, str], np.ndarray] = {
            key: np.zeros(self._n, dtype=np.float64)
            for key in tracked
        }

        # The water balance of each store that took part in the run, by element id
        self.balances: dict[str, WaterBalance] = {}

        # Runtime metadata
        self.completed_steps: int   = 0
        self.was_stopped:     bool  = False
        self.run_duration_s:  float = 0.0

    # ── Write ─────────────────────────────────────────────────────────────────

    def record(self, step: int, state: SimState) -> None:
        """
        Record all tracked port values from state at the given step index.
        Called once per timestep by the runner.
        """
        for (element_id, port_name), array in self._arrays.items():
            array[step] = state.get(element_id, port_name)
        self.completed_steps = step + 1

    # ── Read ──────────────────────────────────────────────────────────────────

    def get_series(self, element_id: str, port_name: str) -> np.ndarray:
        """Return the recorded array for a specific port. Raises KeyError if not tracked."""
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
        for (element_id, port_name), array in self._arrays.items():
            name = self.element_names.get(element_id, element_id)
            result.setdefault(name, {})[port_name] = array
        return result

    def get_completed_timesteps(self) -> np.ndarray:
        """Return only the timesteps that were actually completed (handles early stop)."""
        return self.timesteps[: self.completed_steps]

    def export_dataframe(self) -> "pd.DataFrame":  # type: ignore[name-defined]
        """Export all tracked series as a Pandas DataFrame."""
        import pandas as pd
        data: dict[str, np.ndarray] = {
            "time_days": self.get_completed_timesteps()
        }
        for (eid, port), array in self._arrays.items():
            name = self.element_names.get(eid, eid)
            data[f"{name}.{port}"] = array[: self.completed_steps]
        return pd.DataFrame(data)

    # ── State ─────────────────────────────────────────────────────────────────

    @property
    def is_complete(self) -> bool:
        return self.completed_steps >= self._n and not self.was_stopped

    @property
    def tracked_ports(self) -> list[tuple[str, str]]:
        return list(self._arrays.keys())
