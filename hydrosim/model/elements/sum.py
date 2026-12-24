"""Sum element — adds up everything that is linked to it."""
from __future__ import annotations

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field


class Sum(FieldElement):
    """The total of its inputs. There is always a free one, up to 20."""

    CATEGORY      = ElementCategory.EXPRESSION
    GROWING_INPUT = ("in_", 20)
    FIELDS        = (Field("units", "Units", "text", "-"),)

    def _define_ports(self) -> None:
        self._add_input_port("in_1", self.units, "Value to add", required=True)
        self._add_output_port("total", self.units, "All inputs added up")

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        state.set(self.id, "total", sum(connections_in.values(), 0.0))
