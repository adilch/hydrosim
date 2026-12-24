"""Splitter element — divides one flow among outlets."""
from __future__ import annotations

from dataclasses import replace

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, number_text

_NAME   = Field("name", "Name", "text", "")
_SHARE  = Field("share", "Share", "number", 0, low=0)
_AMOUNT = replace(_SHARE, label="Amount")

# Shares such as three times 1/3 do not add up to exactly 1. Closer than this is 1.
_ROUNDING = 1e-9


class Splitter(FieldElement):
    """
    Divides its inflow among outlets, by share or by amount. What they do not get is the
    output "remainder", so that no water is made or lost.
    """

    CATEGORY = ElementCategory.EXPRESSION
    OUTLETS  = "outlets"
    FIELDS = (
        Field("mode", "Method", "choice", "share",
              options=(("share", "By share"), ("amount", "By amount")), help=(
                  "By share: each outlet gets its part of the inflow, such as 0.25. "
                  "By amount: each outlet in turn takes up to its amount from what is left.")),
        Field("outlets", "Outlets", "table", (), columns=(_NAME, _SHARE), help=(
            "Each name becomes an output, and a formula can use it as in Weir.Town. "
            'What is left goes to the output "remainder".')),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        self._add_input_port("inflow", self.units, "Flow to divide", required=True)
        for name in self.outlet_names():
            self._add_output_port(name, self.units, "What this outlet gets")
        self._add_output_port("remainder", self.units, "What the outlets do not get")

    def present_fields(self) -> tuple[Field, ...]:
        if self.mode != "amount":
            return self.FIELDS
        return tuple(replace(field, columns=(_NAME, _AMOUNT)) if field.key == "outlets" else field
                     for field in self.FIELDS)

    def check(self) -> list[str]:
        if not self.outlets:
            return ["Outlets must have at least one row"]
        total = self._total()
        if self.mode == "share" and total > 1 + _ROUNDING:
            return [f"Outlets: The shares add up to {number_text(total)}, and must not be more than 1"]
        return []

    def summary(self) -> str:
        count = len(self.outlet_names())
        how = {"share": " by share", "amount": " by amount"}.get(str(self.mode), "")
        return f"{count} {'outlet' if count == 1 else 'outlets'}{how}"

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        inflow = connections_in["inflow"]
        divide = self._by_share if self.mode == "share" else self._by_amount
        parts, remainder = divide(inflow)
        for (name, _), part in zip(self.outlets, parts):
            state.set(self.id, name, part)
        state.set(self.id, "remainder", remainder)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _total(self) -> float:
        return sum((number for _, number in self.outlets), 0.0)

    def _by_share(self, inflow: float) -> tuple[list[float], float]:
        """The parts, and what is left."""
        total = self._total()
        # Or a hair of the flow would remain, or be missing. check() refuses a larger total.
        if total >= 1 - _ROUNDING:
            return [inflow * share / total for _, share in self.outlets], 0.0
        parts = [inflow * share for _, share in self.outlets]
        return parts, inflow - sum(parts)

    def _by_amount(self, inflow: float) -> tuple[list[float], float]:
        """The parts, and what is left. The outlets get nothing of a negative flow."""
        if not inflow > 0:
            return [0.0] * len(self.outlets), inflow
        parts, left = [], inflow
        for _, amount in self.outlets:
            parts.append(min(float(amount), left))
            left -= parts[-1]
        return parts, left
