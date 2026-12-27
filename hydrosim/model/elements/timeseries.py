"""TimeSeries element — time-varying input from a table of (time, value) pairs."""
from __future__ import annotations

import math
import operator

import numpy as np
from scipy.interpolate import interp1d

from hydrosim.model.base import (
    ElementCategory,
    ERR_EMPTY_TIMESERIES,
    ERR_INVALID_PARAMETER,
    InterpolationType,
    POINT_TOLERANCE,
    RunInfo,
    SimState,
    SimulationSettings,
    TimeSeriesType,
    ValidationError,
)
from hydrosim.model.elements.plain_element import PlainElement
from hydrosim.model.fields import Field, is_finite


class TimeSeries(PlainElement):
    """
    Provides a time-varying scalar from a user-supplied table.
    Call prepare() once before the simulation loop; compute() uses the
    pre-built interpolator for O(log n) lookup each timestep.

    data_type has no effect on a run. It is no field, and only kept for the file.
    """

    FIELDS = (
        Field("units", "Units", "text", "-"),
        Field("interpolation", "Interpolation", "choice", "step",
              options=(("linear", "Linear"), ("step", "Step"))),
        Field("data", "Data", "table", (), columns=(
            Field("time", "Time [days]", "number", 0.0, counts_on=True),
            Field("value", "Value", "number", 0.0))),
    )
    ENUMS = {"interpolation": InterpolationType}

    def __init__(
        self,
        name:          str,
        units:         str                      = "-",
        data_type:     TimeSeriesType           = TimeSeriesType.PERIOD_TOTAL,
        interpolation: InterpolationType        = InterpolationType.STEP,
        data:          list[list[float]] | None = None,
        description:   str                      = "",
        element_id:    str | None               = None,
        position:      tuple[float, float]      = (0.0, 0.0),
    ):
        self.units         = units
        self.data_type     = data_type
        self.interpolation = interpolation
        self.data:  list[list[float]] = data if data is not None else []
        self._prepared     = False
        self._interpolator = None
        super().__init__(name=name, description=description,
                         element_id=element_id, position=position)

    # ── ElementBase interface ─────────────────────────────────────────────────

    @property
    def category(self) -> ElementCategory:
        return ElementCategory.INPUT

    def _define_ports(self) -> None:
        self._add_output_port("value", self.units,
                              "Interpolated value at the current timestep")

    def _forget_run(self) -> None:
        self._prepared     = False
        self._interpolator = None

    def validate(self) -> list[ValidationError]:
        code    = ERR_INVALID_PARAMETER if self.data else ERR_EMPTY_TIMESERIES
        problem = self.table_problem("data", self.data)
        return [ValidationError(code, self.id, f"'{self.name}': {problem}")] if problem else []

    def table_problem(self, key: str, rows: list) -> str:
        """The first row that cannot be used, or "". The rows are looked at one by one only if there is one."""
        if not rows:
            return "Time series must have at least one row"
        times  = [row[0] for row in rows]
        values = [row[1] for row in rows]
        try:
            are_numbers = all(map(math.isfinite, times)) and all(map(math.isfinite, values))
        except OverflowError:       # see is_finite()
            are_numbers = False
        if not are_numbers:
            row = next(n for n, cells in enumerate(zip(times, values), 1) if not all(map(is_finite, cells)))
            return f"Row {row} must have a number for its time and for its value"
        if not all(map(operator.lt, times, times[1:])):
            row = next(n for n, (before, time) in enumerate(zip(times, times[1:]), 2) if time <= before)
            return f"Time values must be strictly increasing (row {row})"
        return ""

    def prepare(self, settings: SimulationSettings | None = None) -> None:
        """
        Build the SciPy interpolator from self.data.
        Must be called after data is set and before compute().
        With the settings of a run, Step takes the rows at their exact times. A line has no
        jump that a rounded time could move to another step, and keeps the typed ones.
        """
        if not self.data:
            # Empty — prepare a zero-returning fallback
            self._interpolator = lambda t: 0.0
            self._prepared = True
            return

        rows = [(row[0], row[1]) for row in self.data]
        is_stepped, late = self.interpolation == InterpolationType.STEP, 0.0
        if is_stepped and settings is not None:
            exact  = settings.exact_points([time for time, _ in rows])
            rows   = list(dict(zip(exact, (value for _, value in rows))).items())   # the later one holds
            late   = settings.typed_late
        times  = np.array([time for time, _ in rows], dtype=np.float64)
        values = np.array([value for _, value in rows], dtype=np.float64)

        read = interp1d(
            times, values,
            kind="previous" if is_stepped else "linear",
            bounds_error=False,
            fill_value=(values[0], values[-1]),  # flat extrapolation at both ends
        )
        # The sum is taken in this order, from the left. A row can be exactly this far from a
        # step, and then the last digit decides: with another order some results would change.
        self._interpolator = (lambda t: read(t + POINT_TOLERANCE + late)) if is_stepped else read
        self._prepared = True

    def prepare_run(self, run: RunInfo) -> None:
        self.prepare(run.settings)

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        if not self._prepared:
            raise RuntimeError(
                f"TimeSeries '{self.name}': prepare() must be called before compute()"
            )
        value = float(self._interpolator(state.t))
        state.set(self.id, "value", value)

    def get_value_at(self, t: float) -> float:
        """Direct query used by the GUI preview. Calls prepare() if needed."""
        if not self._prepared:
            self.prepare()
        return float(self._interpolator(t))

    def to_dict(self) -> dict:
        return {
            "id":          self.id,
            "type":        "TimeSeries",
            "name":        self.name,
            "description": self.description,
            "position":    list(self.position),
            "parameters": {
                "units":         self.units,
                "data_type":     self.data_type.value,
                "interpolation": self.interpolation.value,
                "data":          [list(row) for row in self.data],
            },
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TimeSeries":
        p = data["parameters"]
        return cls(
            name=data["name"],
            units=p.get("units", "-"),
            data_type=TimeSeriesType(p.get("data_type", "period_total")),
            interpolation=InterpolationType(p.get("interpolation", "step")),
            data=[list(row) for row in p.get("data", [])],
            description=data.get("description", ""),
            element_id=data.get("id"),
            position=tuple(data.get("position", [0.0, 0.0])),
        )
