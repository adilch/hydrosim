"""Allocator: a supply shared among users by priority."""
import math
import random

import pytest

from hydrosim.model import editing
from hydrosim.model.base import SimState
from hydrosim.model.elements import Allocator, Constant, Expression
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_element, run_graph, run_settings

USERS = [["City", 1, 75], ["Farm", 2, 20], ["Mill", 2, 10], ["Park", 2, 5]]


def messages(**parameters):
    return [e.message for e in Allocator("Share", **parameters).validate()]


@pytest.mark.parametrize("sharing, supply, expected", [
    ("equal",        100, dict(City=75, Farm=10, Mill=10, Park=5, unused=0, unmet=10)),
    ("proportional", 100, dict(City=75, Farm=100/7, Mill=50/7, Park=25/7, unused=0, unmet=10)),
    ("equal",        200, dict(City=75, Farm=20, Mill=10, Park=5, unused=90, unmet=0)),
    ("equal",        -10, dict(City=0, Farm=0, Mill=0, Park=0, unused=0, unmet=110)),
])
def test_allocator(sharing, supply, expected):
    out = run_element(Allocator("Share", demands=USERS, sharing=sharing), {"supply": [supply]})
    assert {name: values[0] for name, values in out.items()} == pytest.approx(expected)


def test_linked_demand_replaces_the_number():
    """In every step, also when it is 0. A negative one counts as 0."""
    share = Allocator("Share", demands=[["Town", 1, 40], ["Farm", 2, 50]])
    out = run_element(share, {"supply": [60] * 4, "Town_demand": [10, 0, -30, 100]})
    assert out == {"Town": [10, 0, 0, 60], "Farm": [50, 50, 50, 0], "unused": [0, 10, 10, 0],
                   "unmet": [0, 0, 0, 90]}


@pytest.mark.parametrize("dt", [0.25, 1, 2])
@pytest.mark.parametrize("sharing", ["equal", "proportional"])
def test_no_water_is_made_or_lost(sharing, dt):
    rng = random.Random(1)
    for _ in range(50):
        users  = [[f"U{n}", rng.randint(1, 3), rng.choice([0, 0.1, rng.uniform(0, 50)])]
                  for n in range(rng.randint(1, 6))]
        asked  = sum(demand for *_, demand in users)
        supply = [0.0, asked, asked / 3, asked * 0.9999999, asked * 2, 1e9, 1e-9]
        out = run_element(Allocator("Share", demands=users, sharing=sharing), {"supply": supply}, dt)
        for step, flow in enumerate(supply):
            parts = {name: series[step] for name, series in out.items()}
            unmet = parts.pop("unmet")
            assert sum(parts.values()) == pytest.approx(flow, rel=1e-9, abs=0)
            assert min(*parts.values(), unmet) >= 0
            assert unmet == pytest.approx(max(0, asked - flow), rel=1e-9, abs=1e-9)
            assert parts["unused"] == 0 or unmet == 0


def test_rounding_is_no_shortage():
    """Flows with one decimal add up to just what the users need. Nothing is missing, or left."""
    rng = random.Random(1)
    for _ in range(5000):
        flows, users = ([rng.randint(0, 500) for _ in range(3)] for _ in range(2))
        users.append(max(0, sum(flows) - sum(users)))
        flows.append(sum(users) - sum(flows))
        share = Allocator("Share", demands=[[f"U{n}", n, need / 10] for n, need in enumerate(users, 1)])
        out = after_one_step(share, supply=sum(flow / 10 for flow in flows))
        assert (out["unused"], out["unmet"]) == (0, 0), (flows, users)


@pytest.mark.parametrize("small", [1e-6, -1e-6])
def test_a_small_shortage_is_a_shortage(small):
    out = after_one_step(Allocator("Share", demands=[["Town", 1, 1], ["Farm", 2, 2]]), supply=3 + small)
    assert out["unused"] - out["unmet"] == pytest.approx(small, rel=1e-6)


@pytest.mark.parametrize("parameters, message", [
    (dict(), "Demands must have at least one row"),
    (dict(demands=[["Town", 0, 5]]), "Demands, row 1: Priority must be 1 or more"),
    (dict(demands=[["Town", 1.5, 5]]), "Demands, row 1: Priority must be a whole number"),
    (dict(demands=[["Town", 1, -5]]), "Demands, row 1: Demand must be 0 or more"),
    (dict(demands=[["Town", 1]]), "Demands, row 1 must have 3 values"),
    (dict(demands=USERS, sharing="fair"),
     "Sharing must be one of: Equal amounts, In proportion to demand"),
])
def test_refused(parameters, message):
    assert messages(**parameters) == [f"'Share': {message}"]


@pytest.mark.parametrize("name", ["supply", "Supply", "unused", "unmet", "UNMET"])
def test_a_name_that_is_taken(name):
    assert messages(demands=[["Town", 1, 5], [name, 1, 5]]) == [
        f"'Share': Demands, row 2 ({name}): Name is already used for another input or output"]


@pytest.mark.parametrize("name", ["storage", "overflow", "inflow_1", "real", "Share"])
def test_a_good_name(name):
    assert messages(demands=[[name, 1, 5]]) == []


def test_ports_and_summary():
    share = Allocator("Share", demands=[["Town", 1, 40], ["Farm", 2, 50]], units="ML/d")
    assert {p.name: (p.units, p.required) for p in share.input_ports.values()} == {
        "supply": ("ML/d", True), "Town_demand": ("ML/d", False), "Farm_demand": ("ML/d", False)}
    assert [(p.name, p.units) for p in share.output_ports.values()] == [
        (name, "ML/d") for name in ("Town", "Farm", "unused", "unmet")]
    assert share.summary() == "2 users by priority"
    assert Allocator("Share", demands=[["Town", 1, 40]]).summary() == "1 user by priority"


def test_renaming_a_user_keeps_its_demand():
    graph = ModelGraph()
    feed, share = Constant("Feed", 60), Allocator("Share", demands=[["Town", 1, 40], ["Farm", 2, 50]])
    x = Expression("X", "Share.Town + Share.unused")
    for element in (feed, share, x):
        editing.add(graph, element)
    for port in ("supply", "Town_demand"):
        editing.link(graph, feed.id, "value", share.id, port)
    assert editing.set_parameters(graph, share.id, {"demands": [["City", 1, 40], ["Farm", 2, 50]]}) == []
    assert x.formula == "Share.City + Share.unused"
    assert {c.to_port_name for c in graph.get_connections_to(share.id)} == {"supply", "City_demand"}
    assert run_graph(graph, run_settings(1), [(x, "value")]) == [[60]]


def test_a_new_one_names_what_is_missing():
    graph, share, feed = ModelGraph(), Allocator("Share"), Constant("Feed", 1)
    for element in (share, feed):
        editing.add(graph, element)
    editing.link(graph, feed.id, "value", share.id, "supply")
    assert [e.message for e in ModelValidator(graph).validate_all()] == [
        "'Share': Demands must have at least one row"]


def after_one_step(share, **inputs):
    state = SimState(0, 1, 0, {}, {})
    share.compute(state, inputs)
    return state.values[share.id]


def test_what_is_no_number_stays_visible():
    """As in a Splitter it reaches one output, and not the users."""
    share = Allocator("Share", demands=[["Town", 1, 40], ["Farm", 2, 50]])
    out = after_one_step(share, supply=math.nan)
    assert math.isnan(out.pop("unused")) and out == {"Town": 0, "Farm": 0, "unmet": 90}
    out = after_one_step(share, supply=60, Town_demand=math.nan)
    assert math.isnan(out.pop("unmet")) and out == {"Town": 0, "Farm": 50, "unused": 10}
