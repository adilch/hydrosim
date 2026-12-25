"""Allocator element — shares a supply among users by priority."""
from __future__ import annotations

from collections.abc import Mapping

from hydrosim.model.allocation import allocate
from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.field_element import DEMAND, FieldElement
from hydrosim.model.fields import Field
from hydrosim.model.rounding import is_nothing, without_rounding
from hydrosim.model.troubles import THERE


class SharingElement(FieldElement):
    """
    The base of elements that share water among users by priority. The table named by
    OUTLETS has a row [name, priority, demand] for each user. An element adds SHARING to
    its fields and the ports made here to its own, and calls _serve() in compute().
    """

    USERS = (
        Field("name", "Name", "text", ""),
        Field("priority", "Priority", "integer", 1, low=1, help="1 is served before 2"),
        Field("demand", "Demand", "number", 0, low=0, help="Used when nothing is linked"),
    )
    SHARING = Field(
        "sharing", "Sharing", "choice", "equal",
        options=(("equal", "Equal amounts"), ("proportional", "In proportion to demand")), help=(
            "What users of the same priority get if there is not enough for all of them."))

    def _add_demand_inputs(self, units: str) -> None:
        for name in self.outlet_names():
            self._add_input_port(name + DEMAND, units, "Demand, used in place of the number in the table")

    def _add_user_outputs(self, units: str) -> None:
        for name in self.outlet_names():
            self._add_output_port(name, units, "What this user gets")

    def _serve(self, state: SimState, available: float, connections_in: Mapping[str, float],
               limit: float = 0.0, moved: float = 0.0) -> float:
        """
        Share this flow among the users, and set their outputs and "unmet". Returns what
        they get together, which is never more than there is. `limit` and `moved` are what
        the flow was calculated from, as without_rounding() takes them.
        """
        users = getattr(self, self.OUTLETS)
        asked = [connections_in.get(name + DEMAND, demand) for name, _, demand in users]
        given = allocate(available, [(priority, amount) for (_, priority, _), amount in zip(users, asked)],
                         self.sharing == "proportional")
        for (name, *_), amount in zip(users, given):
            state.set(self.id, name, amount)
        demand = sum(max(0.0, want) for want in asked)
        # A demand that is no number gets nothing. Here it stays one, for everybody to see.
        unmet = sum((0.0 if want <= 0 else want - got for want, got in zip(asked, given)), 0.0)
        state.set(self.id, "unmet", without_rounding(unmet, limit, moved + demand))
        return min(available, demand)


class Allocator(SharingElement):
    """
    Shares its supply among users by priority. What they do not need is the output
    "unused", and what they do not get is "unmet".
    """

    CATEGORY = ElementCategory.EXPRESSION
    OUTLETS  = "demands"
    FIELDS = (
        Field("demands", "Demands", "table", (), columns=SharingElement.USERS, help=(
            "Each name becomes an output, as in Share.Town. Priority 1 is served before 2. "
            "What is linked to Town_demand replaces the demand here.")),
        SharingElement.SHARING,
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        self._add_input_port("supply", self.units, "Flow to share", required=True)
        self._add_demand_inputs(self.units)
        self._add_user_outputs(self.units)
        self._add_output_port("unused", self.units, "What nobody needs")
        self._add_output_port("unmet", self.units, "Demand that is not served")

    def check(self) -> list[str]:
        return [] if self.demands else ["Demands must have at least one row"]

    def summary(self) -> str:
        count = len(self.outlet_names())
        return f"{count} {'user' if count == 1 else 'users'} by priority"

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        supply = connections_in["supply"]
        given  = self._serve(state, max(0.0, supply), connections_in)
        # What is unmet is then all that is asked for, which tells the size of the flows here
        if supply < 0 and not is_nothing(supply, state.get(self.id, "unmet")):
            state.troubles.add(f"'{self.name}': the supply was below 0", f", and was taken as 0 {THERE}.")
        # A supply that is no number stays one here
        unused = 0.0 if supply <= 0 else supply - given
        state.set(self.id, "unused", without_rounding(unused, 0, supply))
