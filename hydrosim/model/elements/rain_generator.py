"""RainGenerator element — made-up rain for each day, with wet and dry spells as real rain has."""
from __future__ import annotations

import math
from calendar import monthrange

import numpy as np

from hydrosim.model import distributions
from hydrosim.model.base import (
    ElementCategory,
    RunInfo,
    SimState,
    SimulationSettings,
    ValidationError,
)
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field

# Steps that add up to a whole day can miss it by so many days
_HAIR = 1e-9
# The rain of all days of a step is added up, and no step has more of them
_MOST_DAYS = 1e12

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")


class RainGenerator(FieldElement):
    """
    A day is wet with a chance that depends on the day before, and a wet day has an amount
    from a gamma distribution. The rain is made for calendar days, so it is the same with
    every time step.
    """

    CATEGORY    = ElementCategory.INPUT
    USES_RANDOM = True
    FIELDS = (
        Field("months", "Months", "table", ((0.2, 0.6, 8),) * 12, row_labels=_MONTHS, columns=(
            Field("after_dry", "Chance of rain after a dry day", "number", 0.2, low=0, high=1),
            Field("after_wet", "Chance of rain after a wet day", "number", 0.6, low=0, high=1),
            Field("mean", "Mean rain on a wet day", "number", 8, low=0)), help=(
                "Count the wet days in the record of a rain gauge. The chances are from 0 to 1. "
                "Without dates, day 0 is 1 January.")),
        Field("shape", "Shape", "number", 0.75, low=0, help=(
            "How uneven the wet days are. With 0.75, most have little rain and a few have a lot. "
            "With a high one, all are close to the mean.")),
        Field("units", "Units", "text", "mm/day", help=(
            "A rate per day. A step longer than a day gets the mean of its days.")),
    )

    def _define_ports(self) -> None:
        self._add_output_port("value", self.units, "Rain in this step, as a rate per day")

    def check(self) -> list[str]:
        if not self.shape > 0:
            return ["Shape must be above 0"]
        with np.errstate(over="ignore"):
            most = self._amounts(max(mean for *_, mean in self.months), 1 - 2.0 ** -53) * _MOST_DAYS
        return [] if np.isfinite(most) else ["The values would be too large to calculate with"]

    def check_run(self, settings: SimulationSettings) -> list[ValidationError]:
        """Every day has the chances of its month, also the last one of a long step."""
        if settings.n_steps <= 0:
            return []
        return self.calendar_problems(settings, math.ceil(settings.runs_to - _HAIR) - 1)

    def summary(self) -> str:
        return "daily rain by month"

    def initialise(self, state: SimState) -> None:
        settings = state.run.settings
        edges = np.append(settings.timesteps, settings.runs_to)
        whole = np.rint(edges)
        edges = np.where(np.abs(edges - whole) < _HAIR, whole, edges)
        start = math.floor(edges[0])
        rain  = self._rain_of_days(state.run, start, max(math.ceil(edges[-1]) - start, 1))
        state.memory[self.id] = _mean_of_steps(rain, edges - start).tolist()

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        state.set(self.id, "value", state.memory[self.id][state.step])

    # ── Private helpers ───────────────────────────────────────────────────────

    def _rain_of_days(self, run: RunInfo, first: int, count: int) -> np.ndarray:
        """The rain of so many days from this one on. Each takes two numbers from the stream."""
        for_wet, for_amount = distributions.chances(run.random(self.id), 2 * count).reshape(count, 2).T
        after_dry, after_wet, mean = np.array(self.months, dtype=float)[_months(run, first, count)].T
        wet  = _wet_days(after_dry.tolist(), after_wet.tolist(), for_wet.tolist())
        rain = np.zeros(count)
        rain[wet] = self._amounts(mean[wet], for_amount[wet])
        return rain

    def _amounts(self, mean: np.ndarray | float, chances: np.ndarray | float) -> np.ndarray | float:
        """The rain of a wet day of a month with this mean, for a number between 0 and 1."""
        return mean * distributions.gamma(1.0, self.shape).at_below(chances)


def _months(run: RunInfo, first: int, count: int) -> np.ndarray:
    """The month of each of so many days from this one on, from 0 to 11."""
    months, day = np.empty(count, dtype=int), 0
    while day < count:
        date = run.date_at(int(first) + day)
        rest = monthrange(date.year, date.month)[1] - date.day + 1
        months[day:day + rest] = date.month - 1
        day += rest
    return months


def _wet_days(after_dry: list[float], after_wet: list[float], chances: list[float]) -> np.ndarray:
    """Which days are wet, with the chances of each day after a dry and after a wet one."""
    # The first day is wet as often as any day of a long time with its chances. If no dry day is
    # ever followed by rain it is dry, also if every wet day were followed by another one
    begins = after_dry[0]
    first  = begins / (begins + (1 - after_wet[0])) if begins else 0.0
    is_wet, wet = False, []
    for if_dry, if_wet, number in zip([first, *after_dry[1:]], [first, *after_wet[1:]], chances):
        is_wet = number < (if_wet if is_wet else if_dry)
        wet.append(is_wet)
    return np.array(wet)


def _mean_of_steps(rain: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """
    The rain of each step: that of its day, or the mean of its days by the time that it covers
    of each. The edges between the steps are in days from the beginning of the first day.
    """
    first = np.minimum(np.floor(edges[:-1]).astype(int), len(rain) - 1)
    last  = np.maximum(np.ceil(edges[1:]).astype(int) - 1, first)
    count = last - first + 1
    # One entry for each day of each step
    step    = np.repeat(np.arange(len(count)), count)
    day     = first[step] + np.arange(len(step)) - np.repeat(np.cumsum(count) - count, count)
    covered = np.minimum(edges[step + 1], day + 1) - np.maximum(edges[step], day)
    fallen  = np.bincount(step, covered * rain[day], len(count))
    return np.divide(fallen, np.bincount(step, covered, len(count)), out=rain[first], where=count > 1)
