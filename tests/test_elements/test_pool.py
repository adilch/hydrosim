"""Pool: a store with several inflows, whose users are served by priority."""
import math
import random

import pytest

from hydrosim.model import editing
from hydrosim.model.base import SimState
from hydrosim.model.elements import Constant, Expression, Pool
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_element, run_graph, run_settings


def pool(**kw):
    return Pool("Dam", outlets=[["Town", 1, 40], ["Farm", 2, 50]], **kw)


def messages(**parameters):
    return [e.message for e in Pool("Dam", **parameters).validate()]


def model(*elements):
    """A model of these, in this order. Links that a formula names are drawn."""
    graph = ModelGraph()
    for element in elements:
        editing.add(graph, element)
    return graph


def links_to(graph, element):
    return {c.to_port_name: graph.get_element(c.from_element_id).name
            for c in graph.get_connections_to(element.id)}


# ── The water ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw, dt, inflows, expected", [
    (dict(initial=50, lower=10), 1.0, (20, 10), dict(storage=[10, 10], Town=[40, 30], Farm=[30, 0], unmet=[20, 60], overflow=[0, 0])),
    (dict(initial=50, lower=10), 0.5, (20, 10), dict(storage=[20, 10], Town=[40, 40], Farm=[50, 10], unmet=[0, 40], overflow=[0, 0])),
    (dict(initial=95, upper=100), 1.0, (100, 20), dict(storage=[100, 100], Town=[40, 40], Farm=[50, 50], unmet=[0, 0], overflow=[25, 30])),
])
def test_pool(kw, dt, inflows, expected):
    feeds = {f"inflow_{n}": [flow, flow] for n, flow in enumerate(inflows, 1)}
    out = run_element(pool(**kw), feeds, dt)
    assert out.keys() == expected.keys()
    for name, values in expected.items():
        assert out[name] == pytest.approx(values), name


@pytest.mark.parametrize("sharing, farm, mill", [("equal", 10, 10), ("proportional", 15, 5)])
def test_equal_priorities(sharing, farm, mill):
    dam = Pool("Dam", outlets=[["Farm", 1, 60], ["Mill", 1, 20]], sharing=sharing)
    out = run_element(dam, {"inflow_1": [20]})
    assert (out["Farm"], out["Mill"]) == ([pytest.approx(farm)], [pytest.approx(mill)])


def test_linked_demand_replaces_the_number():
    """In every step, also when it is 0. A negative one counts as 0, and brings no water."""
    out = run_element(pool(), {"inflow_1": [60] * 4, "Town_demand": [10, 0, -30, 100]})
    assert out == {"storage": [0, 10, 20, 0], "Town": [10, 0, 0, 80], "Farm": [50, 50, 50, 0],
                   "overflow": [0] * 4, "unmet": [0, 0, 0, 70]}


def random_pool(rng):
    """A Pool and its number of inflows. Limits, flows and sizes of all kinds."""
    size  = 10 ** rng.uniform(-3, 6)
    lower = rng.choice([0, size * rng.random()])
    upper = rng.choice([None, lower + size * rng.uniform(0.1, 3)])
    dam = Pool(
        "Dam", initial=rng.choice([lower, lower + ((upper or lower + size) - lower) * rng.random()]),
        lower=lower, upper=upper, sharing=rng.choice(["equal", "proportional"]),
        outlets=[[f"U{n}", rng.randint(1, 3), rng.choice([0, 0.1, size * rng.random()])]
                 for n in range(rng.randint(0, 5))])
    assert dam.validate() == []
    return dam, size, rng.randint(1, 4)


@pytest.mark.parametrize("dt", [0.25, 1, 2])
def test_pool_keeps_every_drop(dt):
    rng = random.Random(1)
    for _ in range(50):
        dam, size, count = random_pool(rng)
        feeds = {f"inflow_{n}": [rng.choice([0, 0.1, size * rng.random(), -size * rng.random()])
                                 for _ in range(30)] for n in range(1, count + 1)}
        if dam.outlets:
            feeds["U0_demand"] = [size * rng.uniform(-0.5, 2) for _ in range(30)]
        out = run_element(dam, feeds, dt)
        storage, overflow, unmet = (out.pop(name) for name in ("storage", "overflow", "unmet"))
        for step, (before, after) in enumerate(zip([dam.initial, *storage], storage)):
            inflows = [feeds[f"inflow_{n}"][step] for n in range(1, count + 1)]
            inflow  = sum(inflows)
            given   = [series[step] for series in out.values()]
            change  = (inflow - sum(given) - overflow[step]) * dt
            # Relative to the water that is moved or held
            scale = abs(before) + abs(after) + (sum(map(abs, inflows)) + sum(given) + overflow[step]) * dt
            assert after - before == pytest.approx(change, rel=1e-9, abs=1e-9 * scale)
            # Never a hair off the limits, and no flow a hair below 0. Below the lower
            # limit only after a real loss, and then nobody gets anything.
            for limit in (dam.lower, dam.upper):
                assert limit is None or after == limit or abs(after - limit) > 1e-12 * scale
            assert dam.upper is None or after <= dam.upper
            assert after >= dam.lower or sum(given) == 0 and before + inflow * dt < dam.lower
            assert min([*given, overflow[step], unmet[step]]) >= 0
            assert unmet[step] == 0 or after <= dam.lower
            assert overflow[step] == 0 or after == dam.upper


@pytest.mark.parametrize("initial, lower, inflow, demand, dt", [
    (2.5, 0.3, 0.7, 2.9, 1), (0.9, 0.1, 0.7, 3.9, 0.25),    # just what there is, or a hair less
    (0.7, 0.1, 0.1, 0.7, 1), (1, 0, 0.1, 10.1, 0.1),
])
def test_never_a_hair_off_the_lower_limit(initial, lower, inflow, demand, dt):
    dam = Pool("Dam", initial=initial, lower=lower, outlets=[["Town", 1, demand]])
    out = run_element(dam, {"inflow_1": [inflow] * 2}, dt)
    assert out["storage"] == pytest.approx([lower, lower]) and min(out["storage"]) >= lower
    assert out["Town"] == pytest.approx([demand, inflow])


STEPS = [1, 0.25, 0.1, 1 / 24]


def run_with_flows(dam, dt, *formulas, steps=2):
    """
    The storage and the overflow of a Pool whose inflows are these formulas. In them,
    LOWER, UPPER and DT are the numbers of this run.
    """
    graph = model(dam)
    for n, formula in enumerate(formulas, 1):
        for name, number in (("LOWER", dam.lower), ("UPPER", dam.upper), ("DT", dt)):
            formula = formula.replace(name, f"({number!r})")
        flow = Expression(f"Flow_{n}", formula)
        editing.add(graph, flow)
        editing.link(graph, flow.id, "value", dam.id, f"inflow_{n}")
    return run_graph(graph, run_settings(steps, dt), [(dam, "storage"), (dam, "overflow")])


@pytest.mark.parametrize("dt", STEPS)
@pytest.mark.parametrize("lower", [0, 0.1, 0.3])
def test_never_a_hair_off_the_lower_limit_after_a_loss(lower, dt):
    """Evaporation that takes all there is. The limit is reached exactly, as in a Water Store."""
    for initial in (n / 10 for n in range(3, 400)):
        dam = Pool("Dam", initial=initial, lower=lower)
        storage, _ = run_with_flows(dam, dt, "-min(1000, (Dam.storage - LOWER) / DT)")
        assert storage == [lower, lower], initial


@pytest.mark.parametrize("dt", STEPS)
def test_never_a_hair_off_the_upper_limit(dt):
    """Filled up to it, or full while losses and a user take what comes in. Nothing flows over."""
    for upper in (n / 10 for n in range(3, 400)):
        dam = Pool("Dam", initial=0.2, upper=upper)
        assert run_with_flows(dam, dt, "(UPPER - Dam.storage) / DT") == [[upper, upper], [0, 0]], upper
        dam = Pool("Dam", initial=upper, upper=upper, outlets=[["Town", 1, 0.2]])
        assert run_with_flows(dam, dt, "0.3", "-0.1") == [[upper, upper], [0, 0]], upper


@pytest.mark.parametrize("dt", STEPS)
def test_a_store_filled_in_a_day_is_full(dt):
    """The rounding of all the steps adds up."""
    steps = round(1 / dt)
    for limit in (n / 10 for n in range(3, 400)):
        storage, overflow = run_with_flows(Pool("Dam", upper=limit), dt, "UPPER", steps=steps)
        assert (storage[-1], overflow[-1]) == (limit, 0), limit


@pytest.mark.parametrize("dt", STEPS)
@pytest.mark.parametrize("steps", [7, 24, 48, 168])
def test_a_store_that_a_steady_loss_empties(steps, dt):
    """The rounding of all the steps adds up here too, and the last one moves only a small part."""
    for limit in (0, 0.3):
        for depth in (n / 10 for n in range(1, 400)):
            dam = Pool("Dam", initial=limit + depth, lower=limit)
            storage = run_element(dam, {"inflow_1": [-depth / steps / dt] * steps}, dt)["storage"]
            assert storage[-1] == limit, (limit, depth)


@pytest.mark.parametrize("dt", STEPS)
def test_nobody_gets_a_hair_of_water(dt):
    """Two losses take all there is above the limit. What rounding leaves of it is no delivery."""
    for lower in (0, 0.1, 0.3):
        for initial in (n / 10 for n in range(4, 400)):
            dam = Pool("Dam", initial=initial, lower=lower, outlets=[["Town", 1, 5]])
            dam.set_input_count(2)
            losses = {f"inflow_{n}": -part * (initial - lower) / dt for n, part in ((1, 0.3), (2, 0.7))}
            out = after_one_step(dam, dt, **losses)
            assert out == {"storage": lower, "Town": 0, "overflow": 0, "unmet": 5}, (lower, initial)


@pytest.mark.parametrize("dt", STEPS)
def test_several_losses_at_the_limits(dt):
    """Stores of all sizes. Two losses take the water above the limit and what flows in."""
    rng = random.Random(1)
    for _ in range(50):
        size  = 10 ** rng.uniform(-3, 9)
        lower = rng.choice([0, size * rng.random(), -size * rng.random()])
        dam = Pool("Dam", initial=lower + size * rng.random(), lower=lower)
        rain = f"{size * rng.random()!r}"
        storage, _ = run_with_flows(dam, dt, rain, "-0.3 * (Dam.storage - LOWER) / DT",
                                    f"-0.7 * (Dam.storage - LOWER) / DT - {rain}")
        assert storage == [lower, lower]


@pytest.mark.parametrize("dt", STEPS)
@pytest.mark.parametrize("lower, room", [
    (0, 1e9), (0, 1), (0, 0.001), (0.1, 0.3), (1e9, 1e9), (1e9, 1), (-5, 3)])
def test_a_small_loss_is_a_loss(lower, room, dt):
    """0.001 % of the water shows, whatever the size: below the lower limit and below the upper one."""
    full, small = lower + room, 1e-5 * room
    rounding = dict(rel=0, abs=0.05 * small)
    dam = Pool("Dam", initial=full, lower=lower, upper=full)
    (after,), _ = run_with_flows(dam, dt, "-1.00001 * (Dam.storage - LOWER) / DT", steps=1)
    assert after - lower == pytest.approx(-small, **rounding)
    (after,), _ = run_with_flows(dam, dt, "-0.00001 * (Dam.storage - LOWER) / DT", steps=1)
    assert after - full == pytest.approx(-small, **rounding)


def test_below_the_lower_limit():
    """
    Losses, as a negative inflow, can take more than there is above the lower limit. Then
    nobody gets anything until inflow has filled the store up to the limit again.
    """
    out = run_element(pool(initial=20, lower=10), {"inflow_1": [-30, 5, 10, 25, 100]})
    assert out == {"storage": [-10, -5, 5, 10, 20], "Town": [0, 0, 0, 20, 40], "Farm": [0, 0, 0, 0, 50],
                   "overflow": [0] * 5, "unmet": [90, 90, 90, 70, 0]}


def after_one_step(dam, dt=1, **inputs):
    state = SimState(0, dt, 0, {}, {})
    dam.initialise(state)
    dam.compute(state, inputs)
    return state.values[dam.id]


def test_what_is_no_number_stays_visible():
    """An inflow makes the storage unknown, as in a Water Store. The users get nothing."""
    dam = pool(initial=50, upper=60)
    dam.set_input_count(2)
    out = after_one_step(dam, inflow_1=math.nan, inflow_2=5)
    assert math.isnan(out.pop("storage")) and out == {"Town": 0, "Farm": 0, "overflow": 0, "unmet": 90}
    out = after_one_step(pool(initial=80), Town_demand=math.nan)
    assert math.isnan(out.pop("unmet")) and out == {"storage": 30, "Town": 0, "Farm": 50, "overflow": 0}


# ── In a model ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("readers_first", [True, False])
def test_pool_level_and_flows(readers_first):
    """As with a Water Store: storage is read at the start of the step, flows are of this step."""
    dam = pool(initial=100)
    level, flow = Expression("Level", "Dam"), Expression("Flow", "Dam.Town + Dam.unmet")
    graph = model(*[level, flow, dam] if readers_first else [dam, level, flow])
    outputs = [(level, "value"), (flow, "value"), (dam, "storage"), (dam, "Town")]
    assert run_graph(graph, run_settings(3), outputs) == [
        [100, 10, 0], [40, 90, 90], [10, 0, 0], [40, 10, 0]]
    assert "FEEDBACK_DELAY" not in {w.code for w in ModelValidator(graph).get_warnings()}


def test_a_demand_that_follows_the_level():
    """Half of what is stored at the start of the step. This is no loop."""
    dam, rule = pool(initial=80), Expression("Rule", "Dam.storage * 0.5")
    graph = model(dam, rule)
    editing.link(graph, rule.id, "value", dam.id, "Town_demand")
    editing.set_parameters(graph, dam.id, {"outlets": [["Town", 1, 40]]})
    assert run_graph(graph, run_settings(3), [(dam, "Town"), (dam, "storage")]) == [
        [40, 20, 10], [40, 20, 10]]
    assert "FEEDBACK_DELAY" not in {w.code for w in ModelValidator(graph).get_warnings()}


def test_pool_in_a_loop():
    """Half of what the town gets comes back. In a loop that is possible only one step late."""
    dam, back = pool(initial=100), Expression("Back", "Dam.Town / 2")
    graph = model(dam, back)
    editing.link(graph, back.id, "value", dam.id, "inflow_1")
    (warning,) = [w for w in ModelValidator(graph).get_warnings() if w.code == "FEEDBACK_DELAY"]
    assert "Dam.Town" in warning.message
    assert run_graph(graph, run_settings(3), [(back, "value"), (dam, "Town"), (dam, "storage")]) == [
        [0, 20, 15], [40, 30, 15], [10, 0, 0]]


def test_inflows_grow_beside_demands():
    dam, rule = pool(), Constant("Rule", 5)
    feeds = [Constant(name, 1) for name in "ABC"]
    graph = model(dam, rule, *feeds)
    editing.link(graph, feeds[0].id, "value", dam.id, "inflow_1")       # Town_demand is not linked
    assert list(dam.input_ports) == ["inflow_1", "inflow_2", "Town_demand", "Farm_demand"]

    editing.link(graph, rule.id, "value", dam.id, "Town_demand")
    editing.link(graph, feeds[1].id, "value", dam.id, "inflow_2")
    editing.link(graph, feeds[2].id, "value", dam.id, "inflow_3")
    assert links_to(graph, dam) == {
        "inflow_1": "A", "inflow_2": "B", "inflow_3": "C", "Town_demand": "Rule"}
    first = next(c.id for c in graph.get_connections_to_port(dam.id, "inflow_1"))
    editing.delete(graph, [], [first])
    assert links_to(graph, dam) == {"inflow_1": "B", "inflow_2": "C", "Town_demand": "Rule"}
    assert dam.growing_inputs() == ["inflow_1", "inflow_2", "inflow_3"]


def test_twenty_inflows():
    dam, feed = Pool("Dam"), Constant("Feed", 1)
    graph = model(dam, feed)
    for n in range(1, 21):
        editing.link(graph, feed.id, "value", dam.id, f"inflow_{n}")
    assert len(dam.growing_inputs()) == 20
    assert run_graph(graph, run_settings(2), [(dam, "storage")]) == [[20, 40]]


def test_renaming_an_outlet_keeps_its_demand():
    dam, feed = pool(), Constant("Feed", 60)
    x = Expression("X", "Dam.Town + Dam")
    graph = model(dam, feed, x)
    for port in ("inflow_1", "inflow_2", "Town_demand"):
        editing.link(graph, feed.id, "value", dam.id, port)
    removed = editing.set_parameters(graph, dam.id, {"outlets": [["City", 1, 40], ["Farm", 2, 50]]})
    assert removed == [] and x.formula == "Dam.City + Dam"
    assert links_to(graph, dam) == {"inflow_1": "Feed", "inflow_2": "Feed", "City_demand": "Feed"}
    assert links_to(graph, x) == {"Dam.City": "Dam", "Dam": "Dam"}
    assert run_graph(graph, run_settings(1), [(dam, "City"), (dam, "Farm")]) == [[60], [50]]


# ── What it is set to ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("parameters, message", [
    (dict(initial=5, lower=10), "Initial storage must not be below the lower limit"),
    (dict(initial=5, lower=10, upper=20), "Initial storage must not be below the lower limit"),
    (dict(initial=30, upper=20), "Initial storage must not be above the upper limit"),
    (dict(lower=10, upper=10, initial=10), "Upper limit must be above the lower limit"),
    (dict(lower=10, upper=5, initial=7), "Upper limit must be above the lower limit"),
    (dict(lower=None), "Lower limit must be a number"),
    (dict(upper=math.inf), "Upper limit must be a number"),
    (dict(outlets=[["Town", 1, -5]]), "Outlets, row 1: Demand must be 0 or more"),
    (dict(sharing="fair"), "Sharing must be one of: Equal amounts, In proportion to demand"),
])
def test_refused(parameters, message):
    assert messages(**parameters) == [f"'Dam': {message}"]


@pytest.mark.parametrize("parameters", [
    dict(), dict(initial=10, lower=10), dict(initial=20, upper=20), dict(initial=-3, lower=-5, upper=0),
])
def test_allowed(parameters):
    assert messages(**parameters) == []


@pytest.mark.parametrize("name", ["storage", "overflow", "Overflow", "unmet", "inflow_1", "inflow_20", "INFLOW_7"])
def test_a_name_that_is_taken(name):
    assert messages(outlets=[["Town", 1, 5], [name, 1, 5]]) == [
        f"'Dam': Outlets, row 2 ({name}): Name is already used for another input or output"]


@pytest.mark.parametrize("name", ["supply", "unused", "inflow", "inflow_21", "real", "Dam"])
def test_a_good_name(name):
    assert messages(outlets=[[name, 1, 5]]) == []


def test_ports_and_summary():
    dam = pool(units="ML", initial=50.0)
    assert {p.name: (p.units, p.required) for p in dam.input_ports.values()} == dict.fromkeys(
        ["inflow_1", "Town_demand", "Farm_demand"], ("ML/day", False))
    assert [(p.name, p.units) for p in dam.output_ports.values()] == [
        ("storage", "ML"), ("Town", "ML/day"), ("Farm", "ML/day"), ("overflow", "ML/day"), ("unmet", "ML/day")]
    assert editing.main_output(dam) == "storage"
    assert dam.summary() == "starts at 50"
    assert pool(initial=50, upper=200).summary() == "starts at 50 of 200"
