"""Lag element — gives a value as it was some days ago."""
from __future__ import annotations

import math
from collections import deque

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, number_text


class Lag(FieldElement):
    """
    Gives its input as it was a number of steps ago. The output is known at the start
    of a step, before the input is, which is why a Lag can break a loop.
    It does not conserve water: what is still on its way when the run ends is lost.
    """

    CATEGORY       = ElementCategory.EXPRESSION
    READY_AT_START = True
    FIELDS = (
        Field("days", "Delay (days)", "number", 1, help=(
            "Rounded to whole time steps, at least one. To delay a flow of water "
            "without losing any, use Routing.")),
        Field("starting_value", "Starting value", "number", 0,
              help="Given until the delay has passed for the first time."),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        self._add_input_port("input", self.units, "Value to delay", required=True)
        self._add_output_port("value", self.units, "The input as it was before the delay")

    def check(self) -> list[str]:
        return [] if self.days > 0 else ["Delay (days) must be above 0"]

    def summary(self) -> str:
        return f"{number_text(self.days)} {'day' if self.days == 1 else 'days'}"

    def initialise(self, state: SimState) -> None:
        # A delay longer than the run is as good as one of the whole run
        steps = math.floor(min(self.days / state.dt + 0.5, state.run.n_steps))
        state.memory[self.id] = deque(maxlen=max(1, steps))     # the last inputs, oldest first
        state.set(self.id, "value", self.starting_value)

    def start_step(self, state: SimState) -> None:
        inputs = state.memory[self.id]
        delayed = inputs[0] if len(inputs) == inputs.maxlen else self.starting_value
        state.set(self.id, "value", delayed)

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        """Remember the input. The output was set in start_step()."""
        state.memory[self.id].append(connections_in["input"])
