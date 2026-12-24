"""Schedule element — a value that applies at set times."""
from __future__ import annotations

import math
from dataclasses import dataclass

from hydrosim.model.base import ElementCategory, SimState, exact_time
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, days_text, number_text

_REPEATS = ("repeats", (True,))

# Steps that add up to a day can miss it by so many days, which is no part of a step
_HAIR = 1e-9


class Schedule(FieldElement):
    """
    Gives a value from a first day on for some days, once or every so many days, and
    another one at all other times. A step that is covered in part gets the value in
    proportion, so that value × time step adds up to the same volume for every step.
    """

    CATEGORY = ElementCategory.INPUT
    FIELDS = (
        Field("amount", "Value", "number", 1, help=(
            "A step that is covered only in part gets that share of it, so that the volume "
            "does not depend on the time step.")),
        Field("other", "Value at other times", "number", 0),
        Field("first_day", "First day", "number", 0, help="Day 0 is the start date, or time 0."),
        Field("lasts", "Lasts (days)", "number", 1),
        Field("repeats", "Repeats", "yes_no", False),
        Field("every", "Every (days)", "number", 7, when=_REPEATS,
              help="From one start to the next, so 7 is once a week."),
        Field("times", "How many times", "integer", None, low=1, optional=True, when=_REPEATS),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        self._add_output_port("value", self.units, "The value in this step")
        self._add_output_port("on", "-", "1 if a part of this step is covered, else 0")
        self._add_output_port("count", "-", "How many times it has begun so far")

    def check(self) -> list[str]:
        if self.lasts <= 0:
            return ["Lasts (days) must be above 0"]
        if self.repeats and self.every <= 0:
            return ["Every (days) must be above 0"]
        if self.repeats and exact_time(self.lasts) > exact_time(self.every):
            return ["Lasts (days) must not be more than Every (days)"]
        return []

    def summary(self) -> str:
        text = f"{number_text(self.amount)} for {days_text(self.lasts)}"
        return f"{text}, every {days_text(self.every)}" if self.repeats is True else text

    def initialise(self, state: SimState) -> None:
        state.memory[self.id] = _Times(
            state.run.settings.exact_point(self.first_day), exact_time(self.lasts),
            exact_time(self.every) if self.repeats else math.inf,
            1 if not self.repeats else math.inf if self.times is None else self.times)

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        times = state.memory[self.id]
        start = state.t - times.first_day
        end   = start + state.dt
        covered = times.days_on(end) - times.days_on(start)
        if covered < _HAIR:
            covered = 0.0
        elif covered > state.dt - _HAIR:
            covered = state.dt
        share = covered / state.dt
        state.set(self.id, "value", self.amount * share + self.other * (1 - share))
        state.set(self.id, "on", float(share > 0))
        state.set(self.id, "count", times.begun(end - _HAIR))


@dataclass(frozen=True)
class _Times:
    """
    When a Schedule is on during a run, with exact times. Days count from the first day. One
    that does not repeat has one time only.
    """
    first_day: float
    lasts:     float
    every:     float
    count:     float

    def days_on(self, days: float) -> float:
        """For how long it was on in so many days."""
        whole, rest = divmod(max(0.0, days), self.every)
        return self.count * self.lasts if whole >= self.count else whole * self.lasts + min(rest, self.lasts)

    def begun(self, days: float) -> float:
        """How many times it has begun in so many days."""
        return float(min(days // self.every + 1, self.count)) if days > 0 else 0.0
