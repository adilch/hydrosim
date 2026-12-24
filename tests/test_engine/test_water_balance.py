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
from tests.helpers import run_settings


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
    assert not caplog.records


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

def after_one_step(kind, initial, upper, inflows, demand, dt):
    """What a store of this kind holds, what flows over, and how much of the demand is missing."""
    state = SimState(0, dt, 0, {}, {})
    if kind is Pool:
        store  = Pool("S", initial=initial, upper=upper, outlets=[["Town", 1, demand]])
        inputs = {f"inflow_{n}": flow for n, flow in enumerate(inflows, 1)}
        store.set_input_count(len(inflows))
        ports  = "storage", "overflow", "unmet"
    else:
        names  = ("initial_storage", "upper_bound") if kind is WaterStore else ("initial_volume", "max_volume")
        store  = kind("S", **dict(zip(names, (initial, upper))))
        inputs = {"inflow": sum(inflows), "outflow": demand}
        ports  = "storage" if kind is WaterStore else "volume", "overflow", "deficit"
    store.initialise(state)
    store.compute(state, inputs)
    return [state.get(store.id, port) for port in ports]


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
