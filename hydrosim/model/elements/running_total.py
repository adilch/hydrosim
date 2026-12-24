"""RunningTotal element — adds up a rate over time, without limits."""
from __future__ import annotations

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, number_text


class RunningTotal(FieldElement):
    """
    The sum of rate × time step so far, for example the rain since the start.
    Like the storage of a Water Store, 'total' is a level: other elements read it at
    its value from the start of the step.
    """

    CATEGORY    = ElementCategory.STOCK
    LEVEL_PORTS = frozenset({"total"})
    FIELDS = (
        Field("starting_value", "Starting value", "number", 0,
              help="The total at the start of the run and after a reset."),
        Field("units", "Units", "text", "m3", help="Units of the total. The rate is per day."),
    )

    def is_stock(self) -> bool:
        return True

    def _define_ports(self) -> None:
        self._add_input_port("rate", f"{self.units}/day", "Rate to add up", required=True)
        self._add_input_port("reset", "-", "Above 0: start again from the starting value")
        self._add_output_port("total", self.units, "Total so far")

    def summary(self) -> str:
        return f"starts at {number_text(self.starting_value)}"

    def initialise(self, state: SimState) -> None:
        self._set_total(state, self.starting_value)

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        reset  = connections_in.get("reset", 0.0) > 0
        before = self.starting_value if reset else state.memory[self.id]
        self._set_total(state, before + connections_in["rate"] * state.dt)

    def _set_total(self, state: SimState, total: float) -> None:
        state.memory[self.id] = total
        state.set(self.id, "total", total)
