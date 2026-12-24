"""Selector element — one of several formulas, chosen by conditions."""
from __future__ import annotations

from hydrosim.engine.parser import ExpressionParser
from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.expression import value_or_zero
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field


class Selector(FieldElement):
    """
    Gives the value of the first case whose condition is true, or the otherwise. As in
    if_(), a condition is true if it is not 0. Only the conditions up to that one and the
    chosen formula are worked out, so the others may be formulas that fail in this step.
    """

    CATEGORY = ElementCategory.EXPRESSION
    FIELDS = (
        Field("cases", "Cases", "table", (), columns=(
            Field("if", "If", "formula", "", help="A condition, such as Storage < 20 and Rain > 0"),
            Field("then", "Then", "formula", "", help="The value if this is the first true condition")),
            help="From the top, the first row with a true condition gives the value."),
        Field("otherwise", "Otherwise", "formula", "0", help="The value if no condition is true."),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        for formula in self.formulas():
            for name in ExpressionParser.extract_references(formula):
                self._add_input_port(name, "-", f"Input from {name}", required=True)
        self._add_output_port("value", self.units, "The value of the chosen formula")

    def summary(self) -> str:
        count = len(self.cases) if isinstance(self.cases, list) else 0
        return f"{count or 'no'} case{'' if count == 1 else 's'}"

    def initialise(self, state: SimState) -> None:
        """Each formula is prepared once in a run, with its place in the element for the log."""
        *cases, otherwise = [
            (ExpressionParser(text, state.run.name_to_id), f"Selector '{self.name}', {place}")
            for place, text in self.formulas_by_place()]
        state.memory[self.id] = list(zip(cases[::2], cases[1::2])), otherwise

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        cases, chosen = state.memory[self.id]
        for (condition, place), then in cases:
            if value_or_zero(condition, connections_in, state, place) != 0:
                chosen = then
                break
        formula, place = chosen
        state.set(self.id, "value", value_or_zero(formula, connections_in, state, place))
