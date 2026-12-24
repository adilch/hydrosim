"""Routing element — a flow on its way downstream, delayed and spread, with none of it lost."""
from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from hydrosim.model.base import (
    ERR_INVALID_PARAMETER,
    ElementCategory,
    SimState,
    SimulationSettings,
    ValidationError,
    whole_minutes,
)
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, days_text, number_text, step_text

# What is only rounding, each as a part of 1
_WHOLE_STEPS   = 1e-9       # a delay this near to a whole number of steps is one
_NO_DELAY      = 1e-9       # a travel time below this part of a step is none
_NO_SHARE      = 1e-9       # a share of Muskingum below this is 0
_AT_THE_LIMIT  = 1e-9       # a step may be this far beyond a limit of Muskingum
_NOTHING_LATER = 1e-12      # a smaller share that leaves after the run is none
_NOTHING_LEFT  = 1e-16      # a smaller share that is still on its way is none


# ── The shares that leave in each step ────────────────────────────────────────
#
# Every method is a list of weights: the share of the inflow of one step that leaves 0, 1,
# 2 … steps later. The lists have length n. What would leave after that is missing in them.

def delay_weights(days: float, dt: float, n: int) -> np.ndarray:
    """All of it leaves after this time, divided between two steps if the time ends in a step."""
    steps = min(days / dt, n)           # a longer delay is as good as one of n steps
    if abs(steps - round(steps)) < _WHOLE_STEPS:
        steps = round(steps)            # 0.3 / 0.1 is a hair less than 3
    whole = math.floor(steps)
    weights = np.zeros(n + 2)
    weights[whole:whole + 2] = 1 - (steps - whole), steps - whole
    return weights[:n]


def cascade_weights(days: float, count: int, dt: float, n: int) -> np.ndarray:
    """
    Reservoirs in series: each gives off its content / (days / count) per day. Exact for a
    flow that is steady within a step.
    """
    if days / dt < _NO_DELAY:
        return delay_weights(0, dt, n)
    from scipy.special import gammainc, gammaincc

    k = days / count
    t = np.arange(-1, n + 1) * dt
    x = np.maximum(t, 0.0)
    # The S-curve is the part of a drop that has left after x days. The weights are the
    # second differences of its integral from 0 to x. Those of the integral of what is still
    # there, from x on, are the same, and only they go down to 0 after a long time. The
    # first would leave rounding of the size of x in every later step.
    left  = x * gammainc(count, x / k) - days * gammainc(count + 1, x / k)
    still = days * gammaincc(count + 1, x / k) - x * gammaincc(count, x / k)
    weights = np.where(t[1:-1] <= days, np.diff(left, 2), np.diff(still, 2)) / dt
    return np.maximum(weights, 0.0)


def muskingum_weights(days: float, x: float, dt: float, n: int) -> np.ndarray:
    """
    For steps from 2·days·x to 2·days·(1 - x). With a shorter or longer one, some of the
    weights would be below 0.
    """
    def share(part: float) -> float:
        return 0.0 if abs(part) < _NO_SHARE else part       # at the limits of the step

    days = whole_minutes(days)
    d  = 2 * days * (1 - x) + dt
    c0 = share((dt - 2 * days * x) / d)
    c2 = share((2 * days * (1 - x) - dt) / d)
    c1 = 1 - c0 - c2
    weights = np.full(n, c0)
    weights[1:] = (c0 * c2 + c1) * c2 ** np.arange(len(weights[1:]))
    return weights


def muskingum_steps(days: float, x: float) -> tuple[float, float]:
    """The shortest and the longest step for which no weight is below 0."""
    return 2 * days * x, 2 * days * (1 - x)


def muskingum_takes(days: float, x: float, dt: float) -> bool:
    """
    True also a hair beyond a limit such as 0.8, which must be allowed as people write it.
    With an x of 0.5 only the travel time itself is a step that fits. One of 0.041666 is an
    hour then, since such a step is one.
    """
    low, high = muskingum_steps(whole_minutes(days), x)
    return low * (1 - _AT_THE_LIMIT) <= dt <= high * (1 + _AT_THE_LIMIT)


def table_weights(shares: Sequence[float], n: int) -> np.ndarray:
    """A unit hydrograph: these shares, scaled to add up to 1."""
    scaled = np.array(shares, dtype=float) / max(shares)    # or large ones add up to infinity
    weights = np.zeros(max(n, len(scaled)))
    weights[:len(scaled)] = scaled / scaled.sum()
    return weights[:n]


# ── The element ───────────────────────────────────────────────────────────────

_HAS_TRAVEL_TIME = ("method", ("delay", "reservoirs", "muskingum"))


class Routing(FieldElement):
    """
    What flows in leaves later, in the shares of the chosen method. The rest is in transit:
    inflow - outflow, times dt, is the change of "in_transit" in every step.

    "in_transit" is a level, as the storage of a Water Store. "outflow" is a flow of this
    step, since a part of the inflow can leave in the step in which it comes.
    """

    CATEGORY    = ElementCategory.STOCK
    LEVEL_PORTS = frozenset({"in_transit"})
    FIELDS = (
        Field("method", "Method", "choice", "delay", options=(
            ("delay", "Delay"), ("reservoirs", "Reservoirs in series"),
            ("muskingum", "Muskingum"), ("unit_hydrograph", "Unit hydrograph")), help=(
                "Delay: translation only, a wave keeps its shape.\n"
                "Reservoirs in series: storage in a channel, which flattens a wave.\n"
                "Muskingum: a flood wave in a river reach.\n"
                "Unit hydrograph: a response that was measured.")),
        Field("days", "Travel time (days)", "number", 1, low=0, when=_HAS_TRAVEL_TIME, help=(
            "How long the water takes on average. In Muskingum this is K.")),
        Field("count", "Number of reservoirs", "integer", 2, low=1, high=50,
              when=("method", ("reservoirs",)), help=(
                  "More of them flatten a wave less. The travel time is that of all together.")),
        Field("x", "Weight X", "number", 0.2, low=0, high=0.5, when=("method", ("muskingum",)), help=(
            "From 0, where the reach flattens a wave as a reservoir does, to 0.5, where a wave "
            "keeps its shape. Often 0.1 to 0.3 for rivers.")),
        Field("shares", "Shares", "table", (), columns=(Field("share", "Share", "number", 0, low=0),),
              when=("method", ("unit_hydrograph",)), help=(
                  "One row for each time step. The first share leaves in the step in which the "
                  "water flows in. They are scaled to add up to 1.")),
        Field("starting_flow", "Starting flow", "number", 0,
              help="At the start the reach is as if this flow had always run."),
        Field("units", "Units", "text", "m3", help="Units of the water in transit. Flows are per day."),
    )

    def _define_ports(self) -> None:
        flow = f"{self.units}/day"
        self._add_input_port("inflow", flow, "Flow into the reach", required=True)
        self._add_output_port("outflow", flow, "Flow out of the reach")
        self._add_output_port("in_transit", self.units, "Water on its way in the reach")

    def check(self) -> list[str]:
        if self.method == "muskingum" and self.days == 0:
            return ["Travel time (days) must be above 0 for Muskingum"]
        if self.method == "unit_hydrograph":
            if not self.shares:
                return ["Shares must have at least one row"]
            if not any(share > 0 for (share,) in self.shares):
                return ["Shares: At least one of them must be above 0"]
        return []

    def check_run(self, settings: SimulationSettings) -> list[ValidationError]:
        """Muskingum works only for steps that fit the reach. Else water would flow upstream."""
        if self.method != "muskingum":
            return []
        if muskingum_takes(self.days, self.x, settings.dt):
            return []
        low, high = muskingum_steps(self.days, self.x)
        if number_text(low) == number_text(high):
            needed = f"of {days_text(low)}"
        elif low == 0:
            needed = f"of at most {days_text(high)}"
        else:
            needed = f"from {number_text(low)} to {days_text(high)}"
        return [ValidationError(
            code=ERR_INVALID_PARAMETER,
            element_id=self.id,
            message=(f"'{self.name}': With a travel time of {days_text(self.days)} and a weight X of "
                     f"{number_text(self.x)}, Muskingum needs a time step {needed}. "
                     f"It is {step_text(settings.dt)}"),
            suggestion=self._advice(settings.dt),
        )]

    def summary(self) -> str:
        if self.method == "unit_hydrograph":
            count = len(self.shares) if isinstance(self.shares, list) else 0
            return f"unit hydrograph, {count} {'step' if count == 1 else 'steps'}"
        if self.method == "reservoirs":
            reservoirs = "reservoir" if self.count == 1 else "reservoirs"
            return f"{days_text(self.days)}, {number_text(self.count)} {reservoirs}"
        return f"{days_text(self.days)}{', Muskingum' if self.method == 'muskingum' else ''}"

    def initialise(self, state: SimState) -> None:
        weights, travel_time = self._weights(state.dt, state.run.n_steps)
        water = _WaterOnItsWay(weights, travel_time, self.starting_flow, state.dt)
        state.memory[self.id] = water
        state.set(self.id, "outflow", self.starting_flow)
        state.set(self.id, "in_transit", water.volume_after(-1))

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        water = state.memory[self.id]
        water.add(state.step, connections_in["inflow"])
        state.set(self.id, "outflow", water.outflow(state.step))
        state.set(self.id, "in_transit", water.volume_after(state.step))

    def balance_ports(self) -> tuple[str, dict[str, int]]:
        return "in_transit", {"inflow": 1, "outflow": -1}

    # ── Private helpers ───────────────────────────────────────────────────────

    def _advice(self, dt: float) -> str:
        """What to do if Muskingum does not take this step."""
        low, high = muskingum_steps(self.days, self.x)
        if not math.isfinite(high / dt):
            return ""
        if dt < low:
            # A reach cut into parts takes shorter steps. Near an X of 0.5 there can be a gap
            # between the steps for one number of parts and those for the next.
            fewest = max(2, math.floor(low / dt))
            for count in (fewest, fewest + 1):
                each = float(number_text(self.days / count))    # as people will type it
                if muskingum_takes(each, self.x, dt):
                    return f"Use {count} Routings in a row, each with a travel time of {days_text(each)}"
        # The longest step with as few decimals as possible. The run settings take six.
        for n in range(7):
            step = math.floor(high * 10 ** n + 1e-6) / 10 ** n
            if step and muskingum_takes(self.days, self.x, whole_minutes(step)):
                return f"Use a time step of {days_text(step)}"
        # An X of 0.5 or nearly so, and a travel time with more decimals
        step = round(self.days, 6)
        return f"Use a time step and a travel time of {days_text(step)}" if step else ""

    def _weights(self, dt: float, n: int) -> tuple[np.ndarray, float]:
        """The weights for n steps, and their mean delay in days, also if it is longer than that."""
        if self.method == "unit_hydrograph":
            shares = [share for (share,) in self.shares]
            whole  = table_weights(shares, len(shares))
            return table_weights(shares, n), float(whole @ np.arange(len(whole))) * dt
        if self.method == "reservoirs":
            return cascade_weights(self.days, self.count, dt, n), self.days
        if self.method == "muskingum":
            return muskingum_weights(self.days, self.x, dt, n), whole_minutes(self.days)
        return delay_weights(self.days, dt, n), self.days


class _WaterOnItsWay:
    """
    What a Routing remembers during a run: the outflow of every coming step, as far as it is
    known from the water that has flowed in.

    The volume in transit is the sum of these flows. It is not carried on from step to step,
    because rounding would add up in it, and leave a hair of water, or of less than none, in
    a reach that has run dry.
    """

    def __init__(self, weights: np.ndarray, travel_time: float, starting_flow: float, dt: float):
        n     = len(weights)
        after = max(0.0, 1.0 - float(weights.sum()))    # the share that leaves after the run
        if after < _NOTHING_LATER:
            weights, after = weights / weights.sum(), 0.0

        # The share that is still on its way after each step, and leaves during the run
        still = np.cumsum(np.append(weights, 0.0)[:0:-1])[::-1]
        # A run can have thousands of steps after the last share that counts
        used  = np.flatnonzero(weights[:np.count_nonzero(still > _NOTHING_LEFT) + 1])
        first, end = (int(used[0]), int(used[-1]) + 1) if len(used) else (0, 0)

        self._dt, self._after  = dt, after
        self._first, self._end = first, end
        self._weights = weights[first:end]

        # A steady flow fills the reach with travel time x flow. In every step the part of
        # it leaves that is older than the run.
        old = still + after
        self._outflows = np.zeros(n + end)
        self._outflows[:n] = starting_flow * old
        # The volume that leaves after the run
        self._later = 0.0
        if after:
            self._later = starting_flow * max(0.0, travel_time - dt * float(old.sum()))
        # In so many steps all water that is there now leaves, but for `_later`
        self._window = n + end if after else end

    def add(self, step: int, inflow: float) -> None:
        coming = self._outflows[step + self._first:step + self._end]
        if math.isfinite(inflow):
            coming += inflow * self._weights
        else:
            coming[self._weights > 0] += inflow     # 0 x unknown would be unknown
        if self._after:
            self._later += inflow * self._after * self._dt

    def outflow(self, step: int) -> float:
        return float(self._outflows[step])

    def volume_after(self, step: int) -> float:
        """The water that is in transit at the end of this step."""
        coming = self._outflows[step + 1:step + 1 + self._window]
        return float(coming.sum()) * self._dt + self._later
