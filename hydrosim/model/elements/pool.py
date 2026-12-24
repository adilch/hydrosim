"""Pool element — a store with several inflows, whose users are served by priority."""
from __future__ import annotations

import sys

from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements.allocator import SharingElement
from hydrosim.model.fields import Field, number_text

# What counts as rounding, relative to the numbers of a step. A step with inflows and
# losses from formulas is off by less than 2 times the precision of a number, and a
# store that fills up in 24 equal steps by less than 4 times.
ROUNDING = 4 * sys.float_info.epsilon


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
        inflows   = [connections_in.get(name, 0.0) for name in self.growing_inputs()]
        inflow    = sum(inflows)
        available = max(0.0, (before - self.lower) / state.dt + inflow)
        given     = self._serve(state, available, connections_in)

        after = before + (inflow - given) * state.dt
        if available > 0:
            after = self.lower if given >= available else max(self.lower, after)
        after = self._without_rounding(after, (sum(map(abs, inflows)) + given) * state.dt)
        overflow = 0.0
        if self.upper is not None and after > self.upper:
            overflow = (after - self.upper) / state.dt
            after    = self.upper
        self._set_storage(state, after)
        state.set(self.id, "overflow", overflow)

    def _without_rounding(self, storage: float, moved: float) -> float:
        """
        The limit, if only rounding keeps the storage off it. This is judged by the size
        of the limit and of the volume moved in the step, so a small real loss remains.
        """
        limits  = [self.lower] if self.upper is None else [self.lower, self.upper]
        nearest = min(limits, key=lambda limit: abs(storage - limit))
        is_rounding = abs(storage - nearest) < ROUNDING * (abs(nearest) + moved)
        return nearest if is_rounding else storage

    def balance_ports(self) -> tuple[str, dict[str, int]]:
        inflows  = dict.fromkeys(self.growing_inputs(), 1)
        outflows = dict.fromkeys([*self.outlet_names(), "overflow"], -1)
        return "storage", inflows | outflows

    def _set_storage(self, state: SimState, storage: float) -> None:
        state.storage[self.id] = storage
        state.set(self.id, "storage", storage)
