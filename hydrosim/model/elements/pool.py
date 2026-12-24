"""Pool element — a store with several inflows, whose users are served by priority."""
from __future__ import annotations

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.allocator import SharingElement
from hydrosim.model.fields import Field, number_text


class Pool(SharingElement):
    """
    Stores what flows in and serves its users by priority, from what is above the lower
    limit and from the inflow of the step. What is above the upper limit after that is
    the overflow. Change in storage = (inflows - deliveries - overflow) x dt.

    As in a Water Store, "storage" is a level, and all other outputs are flows.
    """

    CATEGORY      = ElementCategory.STOCK
    LEVEL_PORTS   = frozenset({"storage"})
    GROWING_INPUT = ("inflow_", 20)
    OUTLETS       = "outlets"
    FIELDS = (
        Field("initial", "Initial storage", "number", 0),
        Field("lower", "Lower limit", "number", 0, help=(
            "Users get only what is above it. If losses, linked as a negative inflow, take the "
            "storage lower, inflow first fills it up to here.")),
        Field("upper", "Upper limit", "number", optional=True,
              help="What is above it after the users are served flows over."),
        Field("outlets", "Outlets", "table", (), columns=SharingElement.USERS, help=(
            "Each name becomes an output, as in Dam.Town. Priority 1 is served before 2. "
            "What is linked to Town_demand replaces the demand here.")),
        SharingElement.SHARING,
        Field("units", "Units", "text", "m3", help="Units of the storage. Flows are per day."),
    )

    def _define_ports(self) -> None:
        flow = f"{self.units}/day"
        self._add_input_port("inflow_1", flow, "Flow into the store")
        self._add_demand_inputs(flow)
        self._add_output_port("storage", self.units, "What is stored")
        self._add_user_outputs(flow)
        self._add_output_port("overflow", flow, "What is above the upper limit")
        self._add_output_port("unmet", flow, "Demand that is not served")

    def check(self) -> list[str]:
        if self.upper is not None and self.upper <= self.lower:
            return ["Upper limit must be above the lower limit"]
        if self.initial < self.lower:
            return ["Initial storage must not be below the lower limit"]
        if self.upper is not None and self.initial > self.upper:
            return ["Initial storage must not be above the upper limit"]
        return []

    def summary(self) -> str:
        limit = "" if self.upper is None else f" of {number_text(self.upper)}"
        return f"starts at {number_text(self.initial)}{limit}"

    def initialise(self, state: SimState) -> None:
        self._set_storage(state, self.initial)

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        before    = state.storage[self.id]
        inflow    = sum(connections_in.get(name, 0.0) for name in self.growing_inputs())
        available = max(0.0, (before - self.lower) / state.dt + inflow)
        given     = self._serve(state, available, connections_in)

        after = before + (inflow - given) * state.dt
        if available > 0:           # rounding must not leave a hair above or below the limit
            after = self.lower if given >= available else max(self.lower, after)
        overflow = 0.0
        if self.upper is not None and after > self.upper:
            overflow = (after - self.upper) / state.dt
            after    = self.upper
        self._set_storage(state, after)
        state.set(self.id, "overflow", overflow)

    def balance_ports(self) -> tuple[str, dict[str, int]]:
        inflows  = dict.fromkeys(self.growing_inputs(), 1)
        outflows = dict.fromkeys([*self.outlet_names(), "overflow"], -1)
        return "storage", inflows | outflows

    def _set_storage(self, state: SimState, storage: float) -> None:
        state.storage[self.id] = storage
        state.set(self.id, "storage", storage)
