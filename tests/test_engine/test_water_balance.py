"""The water balance of the stores, which a run adds up."""
import logging
import math
import random

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.elements import ELEMENT_TYPES, Constant, Pool, Reservoir, TimeSeries, WaterStore
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.graph import ModelGraph
from tests.helpers import run_element, run_settings


class Tank(FieldElement):
    """A store that is known only here. It leaks, and a wrong one also loses water."""
    CATEGORY    = ElementCategory.STOCK
    LEVEL_PORTS = frozenset({"content"})
    LOST        = 0.0

    def _define_ports(self):
        self._add_input_port("filling", "L/day", "")
        self._add_output_port("content", "L", "")
        self._add_output_port("leak", "L/day", "")

    def balance_ports(self):
        return "content", {"filling": 1, "leak": -1}

    def initialise(self, state):
        state.set(self.id, "content", 5.0)

    def compute(self, state, connections_in):
        content = state.get(self.id, "content") + (connections_in["filling"] - 2) * state.dt
        state.set(self.id, "content", content - self.LOST)
        state.set(self.id, "leak", 2.0)


def model(store, **feeds):
    """A model of one store, with a Constant or a Time Series linked to each of these inputs."""
    graph = ModelGraph()
    editing.add(graph, store)
    for port, value in feeds.items():
        feed = (TimeSeries(f"to_{port}", data=[[float(t), v] for t, v in enumerate(value)])
                if isinstance(value, list) else Constant(f"to_{port}", value))
        editing.add(graph, feed)
        editing.link(graph, feed.id, "value", store.id, port)
    return graph


def balance_of(store, settings, **feeds):
    return SimulationRunner(model(store, **feeds), settings).run().balances[store.id]


def dam():
    return Pool("Dam", initial=50, lower=10, upper=60, units="ML",
                outlets=[["Town", 1, 40], ["Farm", 2, 50], ["River", 3, 0]])


# ── What the run adds up ──────────────────────────────────────────────────────

def test_a_pool_with_all_its_inflows_and_outlets():
    """Volumes, not rates. No chart is needed, and what is not linked is left out."""
    balance = balance_of(dam(), run_settings(2, 0.5), inflow_1=20, inflow_2=10, River_demand=8)
    assert (balance.start, balance.end) == (50, 10)
    assert balance.volumes == {"inflow_1": 20, "inflow_2": 10, "Town": -40, "Farm": -26, "River": -4,
                               "overflow": 0}
    assert balance.closes


def test_a_water_store():
    """What was asked for and was not there is the deficit. It makes up for the outflow."""
    store = WaterStore("Lake", initial_storage=5, upper_bound=20)
    balance = balance_of(store, run_settings(3), inflow=[30.0, 0.0, 0.0], outflow=12)
    assert (balance.start, balance.end) == (5, 0)
    assert balance.volumes == {"inflow": 30, "outflow": -36, "overflow": -3, "deficit": 4}
    assert balance.steps["overflow"] == 1 and balance.closes


def test_a_reservoir():
    lake = Reservoir("Lake", initial_volume=5, max_volume=20)
    balance = balance_of(lake, run_settings(3), inflow=[30.0, 0.0, 0.0], outflow=12)
    assert (balance.start, balance.end) == (5, 0)
    assert balance.volumes == {"inflow": 30, "outflow": -36, "overflow": -3, "deficit": 4}
    assert balance.steps["overflow"] == 1 and balance.closes


def test_a_store_that_joins_by_itself():
    balance = balance_of(Tank("Tank"), run_settings(4), filling=3)
    assert (balance.start, balance.end, balance.volumes) == (5, 9, {"filling": 12, "leak": -8})


@pytest.mark.parametrize("name", ELEMENT_TYPES)
def test_the_ports_of_a_balance_exist(name):
    element = ELEMENT_TYPES[name]("E")
    if element.balance_ports():
        stored, flows = element.balance_ports()
        assert stored in element.LEVEL_PORTS and stored in element.output_ports
        assert flows.keys() <= element.all_ports.keys() - element.LEVEL_PORTS
        assert set(flows.values()) == {1, -1}


@pytest.mark.parametrize("dt", [0.25, 1, 2])
def test_balances_close(dt, caplog):
    rng = random.Random(1)
    for _ in range(20):
        size, count = 10 ** rng.uniform(-3, 6), 200
        flows = [[size * rng.uniform(-0.1, 1) for _ in range(count)] for _ in range(3)]
        for store, ports in (
            (Pool("Dam", initial=size, upper=2 * size, outlets=[["Town", 1, size / 2], ["Farm", 1, size]]),
             ("inflow_1", "inflow_2", "Farm_demand")),
            (WaterStore("Lake", initial_storage=size, upper_bound=2 * size), ("inflow", "outflow")),
            (Reservoir("Lake", initial_volume=size, max_volume=2 * size), ("inflow", "outflow")),
        ):
            balance = balance_of(store, run_settings(count, dt), **dict(zip(ports, flows)))
            assert balance.closes and balance.end != balance.start
    assert not any("balance" in record.getMessage() for record in caplog.records)


def test_a_balance_that_does_not_close_is_a_warning(monkeypatch, caplog):
    monkeypatch.setattr(Tank, "LOST", 1e-3)
    assert not balance_of(Tank("Tank"), run_settings(4), filling=3).closes
    (record,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "'Tank'" in record.getMessage()


def test_a_flow_that_is_no_number_is_a_warning(caplog):
    """Two flows near the largest number there is add up to infinity. As in the log of the window."""
    balance = balance_of(Pool("Dam"), run_settings(2), inflow_1=1e308, inflow_2=1e308)
    assert not math.isfinite(balance.error)
    (record,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert record.getMessage() == "The water balance of 'Dam' is unknown, since a flow was not a number"


# ── Rounding is no water ──────────────────────────────────────────────────────

def make_store(kind, initial, lower, upper):
    """
    A store of this kind, and the names of its inflow, of what is asked for, of what it
    holds, of what flows over and of what is missing.
    """
    if kind is Pool:
        store = Pool("S", initial=initial, lower=lower, upper=upper, outlets=[["Town", 1, 0]])
        return store, "inflow_1", "Town_demand", "storage", "overflow", "unmet"
    if kind is WaterStore:
        store = WaterStore("S", initial, lower_bound=lower, upper_bound=upper)
        return store, "inflow", "outflow", "storage", "overflow", "deficit"
    store = Reservoir("S", initial, min_volume=lower, max_volume=upper)
    return store, "inflow", "outflow", "volume", "overflow", "deficit"


def after_one_step(kind, initial, upper, inflows, demand, dt):
    """What a store of this kind holds, what flows over, and how much of the demand is missing."""
    state = SimState(0, dt, 0, {}, {})
    store, inflow, asked, *ports = make_store(kind, initial, 0, upper)
    inputs = {inflow: sum(inflows), asked: demand}
    if kind is Pool:
        store.set_input_count(len(inflows))
        inputs |= {f"inflow_{n}": flow for n, flow in enumerate(inflows, 1)}
    store.initialise(state)
    store.compute(state, inputs)
    return [state.get(store.id, port) for port in ports]


def run_store(kind, initial, lower, upper, inflow, demand, dt=1):
    """The same for every step of a run, given the inflow and the demand of each step."""
    store, inflow_port, asked, *ports = make_store(kind, initial, lower, upper)
    out = run_element(store, {inflow_port: inflow, asked: demand}, dt)
    return [out[port] for port in ports]


EVERY_STORE = pytest.mark.parametrize("kind", [Pool, WaterStore, Reservoir])
STEPS       = pytest.mark.parametrize("dt", [1, 0.25, 0.1, 1 / 24])


@EVERY_STORE
@STEPS
def test_rounding_is_no_event(kind, dt):
    """
    Numbers with one decimal, which a computer does not hold exactly. The water fills the
    store just up to its limit, or is just what the user needs.
    """
    rng = random.Random(1)
    for _ in range(2000):
        initial, *inflows = (rng.randint(0, 500) / 10 for _ in range(4))
        full = initial + round(sum(inflows), 1) * dt
        if full > 0:
            assert after_one_step(kind, initial, full, inflows, 0, dt) == [pytest.approx(full), 0, 0]
        demand = round(sum(inflows), 1) + initial / dt
        assert after_one_step(kind, initial, None, inflows, demand, dt) == [pytest.approx(0, abs=1e-12), 0, 0]


EQUAL_STEPS = pytest.mark.parametrize("steps", [24, 168, 365])


def limits_and_depths():
    """A limit, and water of about its size, much less or much more, to fill in or to take out."""
    rng = random.Random(1)
    for size in (0.3, 1, 7.7, 100, 1234.5, 1e-3 / 3, 1e9 / 7):
        for part in (0.01, 0.1, rng.random(), 0.5, 1):
            yield size, size * part


@EVERY_STORE
@EQUAL_STEPS
@pytest.mark.parametrize("dt", [1, 0.25])
def test_a_store_filled_in_equal_steps_flows_over_only_after_that(kind, steps, dt):
    """The rounding of every step is that of what the store holds, and adds up."""
    for limit, room in limits_and_depths():
        flow = room / steps / dt
        held, over, _ = run_store(kind, limit - room, 0, limit, [flow] * (steps + 1), [0] * (steps + 1), dt)
        assert [q > 0 for q in over] == [False] * steps + [True], (limit, room)
        assert over[-1] == pytest.approx(flow, rel=1e-6) and max(held) == held[-1] == limit


@EVERY_STORE
@EQUAL_STEPS
@pytest.mark.parametrize("dt", [1, 0.25])
def test_a_store_emptied_in_equal_steps_lacks_water_only_after_that(kind, steps, dt):
    for size, depth in limits_and_depths():
        for lower in (0, size):
            flow = depth / steps / dt
            held, _, missing = run_store(
                kind, lower + depth, lower, None, [0] * (steps + 1), [flow] * (steps + 1), dt)
            assert [q > 0 for q in missing] == [False] * steps + [True], (lower, depth)
            assert missing[-1] == pytest.approx(flow, rel=1e-6)
            assert held[-1] == pytest.approx(lower, rel=1e-12, abs=1e-12 * depth) and min(held) >= lower


@EVERY_STORE
@pytest.mark.parametrize("initial, limit, inflow, demand", [
    (0.3, None, [0] * 5, [0.1, 0.2, 0, 0, 0]),
    (50, None, [0] * 27, [50 / 24] * 24 + [0] * 3),
    (3.9, 6.1, [7805.6, 0, 0], [7803.4, 0, 0]),     # much more flows through than the store holds
])
def test_nothing_happens_in_a_store_that_rests(kind, initial, limit, inflow, demand):
    """Full or empty after the last flow. What rounding left is no event later on either."""
    held, over, missing = run_store(kind, initial, 0, limit, inflow, demand)
    assert not any(over) and not any(missing)
    assert held[-1] == held[-3] == pytest.approx(limit or 0, abs=1e-12)


SMALL = 1e-6
AFTER = pytest.mark.parametrize("inflow_after, demand_after", [(0, 0), (SMALL, 0), (0, SMALL)])


@EVERY_STORE
@EQUAL_STEPS
@AFTER
def test_steps_after_a_store_was_filled(kind, steps, inflow_after, demand_after):
    """It rests, or a millionth of the flow goes on. Only what flows into a full store flows over."""
    for limit, room in limits_and_depths():
        flow = room / steps
        _, over, missing = run_store(kind, limit - room, 0, limit, [flow] * steps + [flow * inflow_after] * 3,
                                     [0] * steps + [flow * demand_after] * 3)
        assert not any(over[:steps]) and not any(missing), (limit, room)
        assert over[steps:] == pytest.approx([flow * inflow_after] * 3, rel=0, abs=1e-13 * limit)
        assert [q > 0 for q in over[steps:]] == [inflow_after > 0] * 3, (limit, room)


@EVERY_STORE
@EQUAL_STEPS
@AFTER
def test_steps_after_a_store_was_emptied(kind, steps, inflow_after, demand_after):
    for size, depth in limits_and_depths():
        for lower in (0, size):
            flow = depth / steps
            _, _, missing = run_store(
                kind, lower + depth, lower, None, [0] * steps + [flow * inflow_after] * 3,
                [flow] * steps + [flow * demand_after] * 3)
            assert not any(missing[:steps]), (lower, depth)
            assert missing[steps:] == pytest.approx(
                [flow * demand_after] * 3, rel=0, abs=1e-13 * lower + 1e-11 * flow)
            assert [q > 0 for q in missing[steps:]] == [demand_after > 0] * 3, (lower, depth)


@EVERY_STORE
@pytest.mark.parametrize("has_limit", [True, False])
def test_a_year_of_weeks(kind, has_limit):
    """Filled on the first day, used up in the next five, at rest on the last. Never short, never too full."""
    rng = random.Random(1)
    for _ in range(40):
        content = rng.randint(5, 5000)                      # in tenths, as are the uses
        cuts    = sorted(rng.randint(0, content) for _ in range(4))
        uses    = [(b - a) / 10 for a, b in zip([0, *cuts], [*cuts, content])]
        full    = content / 10
        held, over, missing = run_store(kind, 0, 0, full if has_limit else None,
                                        [full, 0, 0, 0, 0, 0, 0] * 52, [0, *uses, 0] * 52)
        assert not any(over) and not any(missing), uses
        assert held[::7] == pytest.approx([full] * 52)
        assert held[6::7] == pytest.approx([0] * 52, abs=1e-13 * full)


@pytest.mark.parametrize("kind", [WaterStore, Reservoir])
def test_a_store_between_its_limits_holds_what_it_shows(kind):
    """Only at a limit is there rounding to drop. Large flows leave the small rest alone."""
    small = 1e-9
    held, over, missing = run_store(kind, small, 0, 100, [1e6, 0], [1e6, small / 2])
    assert held == pytest.approx([small, small / 2]) and not any(over) and not any(missing)


@EQUAL_STEPS
@pytest.mark.parametrize("dt", [1, 0.25])
def test_a_loss_in_equal_steps_leaves_no_delivery(steps, dt):
    """Evaporation empties a Pool. After it the user asks for water, and gets none."""
    for size, depth in limits_and_depths():
        for lower in (0, size):
            dam = Pool("Dam", initial=lower + depth, lower=lower, outlets=[["Town", 1, 0]])
            out = run_element(dam, {"inflow_1": [-depth / steps / dt] * steps + [0],
                                    "Town_demand": [0] * steps + [5]}, dt)
            assert (out["Town"][-1], out["unmet"][-1]) == (0, 5), (lower, depth)


@EVERY_STORE
@pytest.mark.parametrize("trickle", [1e-15, 1e-14, 5e-14, 2e-13])
def test_a_trickle_into_a_full_store_is_not_lost(kind, trickle):
    """
    In one step it is no more than rounding, but it adds up. The store does not show more
    than its limit, and all of the water flows over in the end, but for a last part of
    1e-13 of the limit and the rounding of the 3000 steps.
    """
    limit, steps = 100, 3000
    held, over, _ = run_store(kind, limit, 0, limit, [trickle * limit] * steps, [0] * steps)
    assert set(held) == {limit}
    assert sum(over) == pytest.approx(steps * trickle * limit, rel=0, abs=4e-13 * limit)


@pytest.mark.parametrize("kind", [WaterStore, Reservoir])
@pytest.mark.parametrize("trickle", [1e-15, 1e-14, 5e-14, 2e-13])
def test_a_trickle_out_of_an_empty_store_is_not_lost(kind, trickle):
    limit, steps = 100, 3000
    held, _, missing = run_store(kind, limit, limit, None, [0] * steps, [trickle * limit] * steps)
    assert set(held) == {limit}
    assert sum(missing) == pytest.approx(steps * trickle * limit, rel=0, abs=4e-13 * limit)


@EVERY_STORE
def test_what_is_too_much_for_a_number_is_no_rounding(kind):
    """Two flows near the largest number there is add up to infinity."""
    assert after_one_step(kind, 5, 10, [1e308, 1e308], 1, 1)[:2] == [10, math.inf]
    assert after_one_step(kind, 5, 10, [1, 1], math.inf, 1) == [0, 0, math.inf]


@EVERY_STORE
@STEPS
@pytest.mark.parametrize("size", [1e-3, 1, 1e9])
def test_a_small_event_is_an_event(kind, dt, size):
    """A millionth of the water that moves."""
    small = 1e-6 * size
    _, overflow, _ = after_one_step(kind, 0, size, [size / dt, small / dt], 0, dt)
    assert overflow == pytest.approx(small / dt, rel=1e-6)
    _, _, missing = after_one_step(kind, size, None, [0, 0], (size + small) / dt, dt)
    assert missing == pytest.approx(small / dt, rel=1e-6)
