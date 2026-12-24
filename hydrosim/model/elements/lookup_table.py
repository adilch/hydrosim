"""LookupTable element — a value read from a table of points."""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import replace

from hydrosim.model.base import (
    ERR_INVALID_PARAMETER,
    ElementCategory,
    RunInfo,
    SimState,
    SimulationSettings,
    ValidationError,
)
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field

_READ_AT = Field("at", "Read at", "number", 0)
_VALUE   = Field("value", "Value", "number", 0)

# The last number that a table by the calendar can be read at. The first is 1.
_LAST = {"month": 12, "day_of_year": 366}

# Steps that add up to the day of a point can end so many days below it
_HAIR = 1e-9


class LookupTable(FieldElement):
    """
    The value of a rating curve, a pump curve or a pattern. The table is read with a
    linked value, or with the time at which a step begins.
    """

    CATEGORY = ElementCategory.INPUT
    FIELDS = (
        Field("read_with", "Read with", "choice", "input", options=(
            ("input", "A linked value"), ("month", "The month (1 to 12)"),
            ("day_of_year", "The day of the year (1 to 366)"),
            ("elapsed", "Days since the start")), help=(
                "A month or a day is the one at the start of each step. In a run without "
                "dates, day 0 is 1 January of a year with 365 days.\n"
                "For the days since the start, day 0 is the start date, or time 0.\n"
                "Only a linked value needs the input. Any other choice removes it and its link.")),
        Field("points", "Points", "table", (), columns=(_READ_AT, _VALUE), help=(
            "In any order. A pattern is not joined from December to January: with points for "
            "the months 1, 4, 7 and 10, November and December have the value of month 10.")),
        Field("between", "Between the points", "choice", "line",
              options=(("line", "Straight line"), ("previous", "Previous value"))),
        Field("outside", "Outside the points", "choice", "hold",
              options=(("hold", "Hold the end value"), ("extend", "Continue the line")),
              when=("between", ("line",))),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        if self.read_with == "input":
            self._add_input_port("input", "-", "Where the table is read", required=True)
        self._add_output_port("value", self.units, "What the table gives")

    def present_fields(self) -> tuple[Field, ...]:
        last = _LAST.get(self.read_with) if isinstance(self.read_with, str) else None
        if last is None:
            return self.FIELDS
        columns = replace(_READ_AT, low=1, high=last), _VALUE
        return tuple(replace(field, columns=columns) if field.key == "points" else field
                     for field in self.FIELDS)

    def check(self) -> list[str]:
        if not self.points:
            return ["Points must have at least one row"]
        rows: dict[float, int] = {}
        for n, (at, _) in enumerate(self.points, 1):
            if at in rows:
                return [f"Points, row {n}: Read at must not be the same as in row {rows[at]}"]
            rows[at] = n
        if self._continues() and len(self.points) == 1:
            return ["Points must have at least two rows to continue the line"]
        return []

    def check_run(self, settings: SimulationSettings) -> list[ValidationError]:
        """A run must not need a date that the calendar does not have."""
        if self.read_with not in _LAST:
            return []
        last_step = max(settings.exact_start, settings.runs_to - settings.dt)
        try:
            RunInfo(settings, {}).date_at(last_step)
        except OverflowError:
            return [ValidationError(
                code=ERR_INVALID_PARAMETER,
                element_id=self.id,
                message=f"'{self.name}': The run goes on after the year 9999, where the calendar ends",
                suggestion="Use an earlier start date or end time",
            )]
        return []

    def summary(self) -> str:
        count = len(self.points) if isinstance(self.points, list) else 0
        how = {"month": " by month", "day_of_year": " by day of year", "elapsed": " by day"}
        return f"{count} {'point' if count == 1 else 'points'}{how.get(str(self.read_with), '')}"

    def initialise(self, state: SimState) -> None:
        ahead = 0.0 if self.between == "line" else _HAIR + state.run.settings.typed_late
        state.memory[self.id] = _Curve(self.points, self.between == "line", self._continues(), ahead)

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        curve = state.memory[self.id]
        if self.read_with == "input":
            at = connections_in["input"]
        elif self.read_with == "elapsed":
            at = state.t + curve.ahead
        else:
            day = state.run.date_at(state.t)
            at  = day.month if self.read_with == "month" else day.timetuple().tm_yday
        state.set(self.id, "value", curve.value(at))

    # ── Private helpers ───────────────────────────────────────────────────────

    def _continues(self) -> bool:
        return self.between == "line" and self.outside == "extend"


class _Curve:
    """The points in order, as a run needs them."""

    def __init__(self, points: Sequence[Sequence[float]], by_line: bool, continues: bool, ahead: float):
        points = sorted(points)
        self.ahead      = ahead     # how far after a step begins its time is read
        self._at        = [float(at) for at, _ in points]
        self._values    = [float(value) for _, value in points]
        self._by_line   = by_line
        self._continues = continues

    def value(self, at: float) -> float:
        """No number if `at` is none. Else a value at an end would hide that."""
        if not math.isfinite(at):
            return math.nan
        last = len(self._at) - 1
        n = bisect_right(self._at, at) - 1      # the last point that is not after it
        if self._continues:
            n = min(max(n, 0), last - 1)
        elif n < 0 or n == last or not self._by_line:
            return self._values[max(n, 0)]
        (x0, x1), (y0, y1) = self._at[n:n + 2], self._values[n:n + 2]
        return y1 if at == x1 else y0 + (y1 - y0) * (at - x0) / (x1 - x0)
