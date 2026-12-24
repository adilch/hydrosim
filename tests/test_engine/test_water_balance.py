"""The water balance of the stores, which a run adds up."""
import logging
import random

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import ElementCategory
from hydrosim.model.elements import ELEMENT_TYPES, Constant, Pool, TimeSeries, WaterStore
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
        ):
            balance = balance_of(store, run_settings(count, dt), **dict(zip(ports, flows)))
            assert balance.closes and balance.end != balance.start
    assert not caplog.records


def test_a_balance_that_does_not_close_is_a_warning(monkeypatch, caplog):
    monkeypatch.setattr(Tank, "LOST", 1e-3)
    assert not balance_of(Tank("Tank"), run_settings(4), filling=3).closes
    (record,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "'Tank'" in record.getMessage()
