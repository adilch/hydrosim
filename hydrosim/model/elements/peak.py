"""Peak element — the highest or lowest value so far, and when it was."""
from __future__ import annotations

import math

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field

# Before there was any number
_NONE_YET = (0.0, -1.0)


class Peak(FieldElement):
    """
    Keeps the highest or lowest value so far, and the time at which the step with it began.
    Of equal values the first one counts. A value that is not a number is left out.
    """

    CATEGORY = ElementCategory.EXPRESSION
    FIELDS = (
        Field("keep", "Keeps", "choice", "highest", options=(
            ("highest", "The highest value"), ("lowest", "The lowest value"))),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        self._add_input_port("input", self.units, "The value to follow", required=True)
        self._add_input_port("reset", "-", "Above 0: begin again with the value of this step")
        self._add_output_port("value", self.units, "The highest or lowest value so far")
        self._add_output_port("time", "days", "When that value first came, -1 until there is one")

    def summary(self) -> str:
        return f"{self.keep} so far" if self.keep in ("highest", "lowest") else "?"

    def initialise(self, state: SimState) -> None:
        state.memory[self.id] = _NONE_YET

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        best = _NONE_YET if connections_in.get("reset", 0.0) > 0 else state.memory[self.id]
        value = connections_in["input"]
        if math.isfinite(value) and (best is _NONE_YET or self._is_beyond(value, best[0])):
            best = (value, state.t)
        state.memory[self.id] = best
        state.set(self.id, "value", best[0])
        state.set(self.id, "time", best[1])

    def _is_beyond(self, value: float, best: float) -> bool:
        return value > best if self.keep == "highest" else value < best
