"""Switch element — turns on at one level and off at another, like a pump with a float."""
from __future__ import annotations

import math
from dataclasses import dataclass

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, number_text

# A store that gets to 80 in 365 equal steps ends 2e-13 below it, because a computer rounds
# every number. In the 525,600 minutes of a year this gets to 3.0e-11 of the highest level
# that the store had, however low the level is that it falls to.
_HAIR = 1e-10


class Switch(FieldElement):
    """
    Turns on when the level gets to one value, and stays on until it has passed another one.
    Between the two it stays as it is, so that a pump does not start and stop all the time.

    It goes by the level in this step. The storage of a store is the one at the start of the
    step, so a pump can fill or empty the store that it watches.
    """

    CATEGORY = ElementCategory.EXPRESSION
    FIELDS = (
        Field("turns_on", "Turns on", "choice", "above", options=(
            ("above", "When the level is at or above"), ("below", "When the level is at or below"))),
        Field("on_at", "On at", "number", 1, help="The level at which it turns on."),
        Field("off_at", "Off at", "number", 0, help="It stays on until the level has passed this one."),
        Field("on_at_start", "On at the start", "yes_no", False, help=(
            "Tick this if it was on before the run. It then stays on until the level has passed "
            "Off at, and this is not counted as a start. Without the tick it is off before the "
            "run. If the level is already at On at, it turns on in the first step, which counts "
            "as a start.")),
    )

    def _define_ports(self) -> None:
        self._add_input_port("level", "-", "The level that it goes by", required=True)
        self._add_output_port("on", "-", "1 if it is on in this step, else 0")
        self._add_output_port("starts", "-", "How many times it has turned on so far")
        self._add_output_port("days_on", "days", "For how long it has been on so far")
        self._add_output_port("first_on", "days", "The time at which it was first on, -1 until then")

    def check(self) -> list[str]:
        on, off = self.on_at, self.off_at
        if self.turns_on == "above" and off > on:
            wrong = "higher"
        elif self.turns_on == "below" and off < on:
            wrong = "lower"
        else:
            return []
        return [f"Off at ({number_text(off)}) must not be {wrong} than On at ({number_text(on)})"]

    def summary(self) -> str:
        return f"on at {number_text(self.on_at)}, off at {number_text(self.off_at)}"

    def initialise(self, state: SimState) -> None:
        state.memory[self.id] = _SoFar(is_on=self.on_at_start)

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        so_far, level = state.memory[self.id], connections_in["level"]
        if math.isfinite(level):
            so_far.highest = max(so_far.highest, abs(level))
        was_on, so_far.is_on = so_far.is_on, self._is_on(level, so_far)
        if so_far.is_on:
            so_far.starts   += not was_on
            so_far.steps_on += 1
            if so_far.first_on is None:
                so_far.first_on = state.t
        state.set(self.id, "on", float(so_far.is_on))
        state.set(self.id, "starts", float(so_far.starts))
        state.set(self.id, "days_on", so_far.steps_on * state.dt)
        state.set(self.id, "first_on", -1.0 if so_far.first_on is None else so_far.first_on)

    def _is_on(self, level: float, so_far: _SoFar) -> bool:
        if math.isnan(level):
            return so_far.is_on
        # Everything the other way round for one that turns on below a level
        side = 1 if self.turns_on == "above" else -1
        limit = self.off_at if so_far.is_on else self.on_at
        hair  = _HAIR * max(abs(self.on_at), abs(self.off_at), so_far.highest)
        if limit:
            hair = min(hair, abs(limit) / 2)    # an empty store is below every level above 0
        return side * (level - limit) >= -hair


@dataclass
class _SoFar:
    """What a Switch did in a run."""
    is_on:    bool
    starts:   int = 0
    steps_on: int = 0
    first_on: float | None = None
    highest:  float = 0.0       # level, whatever its sign
