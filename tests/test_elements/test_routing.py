"""Routing: a flow on its way downstream, delayed and spread, with none of it lost."""
import copy
import itertools
import math
import random
import re

import numpy as np
import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import RunInfo, SimState, SimulationError, exact_time
from hydrosim.model.elements import Constant, Expression, Pool, Routing, TimeSeries
from hydrosim.model.elements.routing import cascade_weights, delay_weights, muskingum_weights
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_element, run_graph, run_settings

METHODS = {     # each with a travel time that all steps of 0.25, 1 and 2 days allow
    "delay":           dict(days=2.7),
    "reservoirs":      dict(days=4.5, count=3),
    "muskingum":       dict(days=1.25, x=0.1),
    "unit_hydrograph": dict(shares=[[1], [0], [3], [2]]),
}
EVERY_METHOD = pytest.mark.parametrize("method", METHODS)
EVERY_STEP   = pytest.mark.parametrize("dt", [0.25, 1, 2])


def reach(method="delay", **parameters):
    return Routing("Reach", method=method, **(METHODS[method] | parameters))


def travel_time(method, dt):
    """By hand. The mean of the shares 1, 0, 3 and 2 is 12/6 steps."""
    return METHODS[method].get("days", 2 * dt)


def messages(**parameters):
    return [e.message for e in Routing("Reach", **parameters).validate()]


# ── The shares that leave in each step ────────────────────────────────────────

@pytest.mark.parametrize("weights, start", [
    (delay_weights(2.5, 1, 400), [0, 0, .5, .5]),
    (cascade_weights(3, 2, 1, 400), [.053668, .210649, .229709, .180346]),
    (muskingum_weights(2, .2, 1, 400), [.047619, .453515, .237555, .124434]),
])
def test_weights(weights, start):
    assert weights[:4] == pytest.approx(start, abs=1e-6)
    assert weights.sum() == pytest.approx(1) and weights.min() > -1e-9


@pytest.mark.parametrize("dt", [0.25, 1, 2])
@pytest.mark.parametrize("make", [
    lambda dt, n: delay_weights(5.3, dt, n), lambda dt, n: cascade_weights(5.3, 3, dt, n)])
def test_mean_delay_is_the_travel_time(make, dt):
    w = make(dt, 2000)
    assert (w * np.arange(2000)).sum() * dt == pytest.approx(5.3)


@pytest.mark.parametrize("dt", [0.8, 1, 2, 3.2])
def test_mean_delay_of_muskingum(dt):
    assert (muskingum_weights(2, .2, dt, 2000) * np.arange(2000)).sum() * dt == pytest.approx(2)


@pytest.mark.parametrize("days, count, dt", [
    (3, 1, 1), (3, 2, 0.25), (0.4, 3, 1), (20, 7, 2), (40, 50, 1), (400, 5, 1)])
def test_reservoirs_by_another_formula(days, count, dt):
    """
    Each share is the mean, over the moments in which a drop can flow in, of the part that
    leaves in a step. For whole numbers of reservoirs the S-curve is a sum of a few terms.
    """
    def left_after(t):
        y = np.maximum(t, 0) * count / days
        return 1 - np.exp(-y) * sum(y ** n / math.factorial(n) for n in range(count))

    n, moments = 60, (np.arange(2000) + 0.5) / 2000 * dt
    expected = [(left_after((j + 1) * dt - moments) - left_after(j * dt - moments)).mean() for j in range(n)]
    assert cascade_weights(days, count, dt, n) == pytest.approx(expected, abs=2e-7)


@pytest.mark.parametrize("count", [1, 2, 5, 20, 50])
def test_more_reservoirs_spread_less(count):
    """
    The variance of the delay is days² / count, by the book. Counting in whole steps adds
    dt² / 6, or a little more or less since the response starts with a bend.
    """
    weights, j = cascade_weights(10, count, 1, 2000), np.arange(2000)
    assert (weights * (j - 10) ** 2).sum() == pytest.approx(10 ** 2 / count + 1 / 6, abs=1e-3)


@pytest.mark.parametrize("n", [1, 5, 400, 36_500])
def test_no_share_is_below_0(n):
    """And they never add up to more than 1, for reaches of all sizes."""
    rng = random.Random(1)
    for _ in range(60):
        days, dt = 10 ** rng.uniform(-4, 5), rng.choice([1 / 24, 0.1, 0.25, 1, 2, 30])
        x    = rng.choice([0, 0.5, rng.uniform(0, 0.5)])
        step = days * rng.choice([2 * x, 2 * (1 - x), rng.uniform(2 * x, 2 * (1 - x))]) or days
        for weights in (delay_weights(days, dt, n), cascade_weights(days, rng.randint(1, 50), dt, n),
                        muskingum_weights(days, x, step, n)):
            assert len(weights) == n and weights.min() >= 0 and weights.sum() <= 1 + 1e-9


def test_the_shares_of_reservoirs_go_to_0():
    """Rounding must not leave a hair of water to each of the thousands of steps after it."""
    weights = cascade_weights(5, 3, 1, 36_500)
    assert weights[:200].sum() == pytest.approx(1, abs=1e-12) and 0 <= weights[200:].max() < 1e-40


@pytest.mark.parametrize("days, dt, step", [(0.3, 0.1, 3), (0.7, 0.1, 7), (5, 1 / 24, 120), (1.1, 0.1, 11)])
def test_a_delay_of_whole_steps(days, dt, step):
    """0.3 / 0.1 is a hair less than 3 for a computer. Nothing arrives a step too early."""
    assert np.flatnonzero(delay_weights(days, dt, 400)).tolist() == [step]


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("days", [0, 5e-324, 1e-300, 1e-12])
def test_a_travel_time_that_is_next_to_nothing(days):
    for weights in (delay_weights(days, 1, 4), cascade_weights(days, 2, 1, 4)):
        assert weights == pytest.approx([1, 0, 0, 0])


def test_muskingum_at_the_limits_of_the_step():
    """At the lower limit nothing leaves in the first step, and at the upper one nothing after the second."""
    for k, x in itertools.product((n / 10 for n in range(1, 60)), (0, 0.05, 0.1, 0.2, 0.3, 0.45, 0.5)):
        low, high = round(2 * k * x, 6), round(2 * k * (1 - x), 6)
        if low:
            assert muskingum_weights(k, x, low, 9)[0] == 0, (k, x)
        assert not muskingum_weights(k, x, high, 9)[2:].any(), (k, x)
    assert muskingum_weights(3, 0.5, 3, 5).tolist() == [0, 1, 0, 0, 0]


# ── The water ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("method, parameters, shares", [
    ("delay", dict(days=1.25), [0, .75, .25, 0, 0]),
    ("reservoirs", dict(days=3, count=2), cascade_weights(3, 2, 1, 5)),
    ("muskingum", dict(days=2, x=0.2), muskingum_weights(2, 0.2, 1, 5)),
    ("unit_hydrograph", dict(shares=[[1], [2], [1]]), [.25, .5, .25, 0, 0]),
])
def test_methods_in_a_run(method, parameters, shares):
    out = run_element(Routing("Reach", method=method, **parameters), {"inflow": [10, 0, 0, 0, 0]})
    assert out["outflow"] == pytest.approx([10 * share for share in shares])
    assert out["in_transit"] == pytest.approx([10 * (1 - part) for part in np.cumsum(shares)])


def test_a_flood_wave():
    """The overlap of the waves of every step."""
    out = run_element(Routing("Reach", days=1.5), {"inflow": [0, 10, 30, 20, 0, 0, 0]})
    assert out["outflow"] == pytest.approx([0, 0, 5, 20, 25, 10, 0])
    assert out["in_transit"] == pytest.approx([0, 10, 35, 35, 10, 0, 0])


@EVERY_METHOD
@EVERY_STEP
def test_nothing_is_lost(method, dt):
    rng = random.Random(1)
    inflow = [rng.choice([0, 0.1, rng.uniform(0, 100)]) for _ in range(100)] + [0] * 400
    out = run_element(reach(method, starting_flow=20), {"inflow": inflow}, dt)
    stored = [20 * travel_time(method, dt), *out["in_transit"]]
    for q_in, q_out, before, after in zip(inflow, out["outflow"], stored, stored[1:]):
        assert after - before == pytest.approx((q_in - q_out) * dt, rel=1e-9, abs=1e-11 * (before + after))
        assert q_out >= 0 and after >= 0
    assert stored[-1] == 0 and out["outflow"][-1] == 0      # after a long dry time


@pytest.mark.parametrize("steps", range(5, 45))
def test_nothing_is_lost_at_the_end_of_a_run(steps):
    """Also not the part, however small, that would leave after it."""
    river = Routing("Reach", method="reservoirs", days=1, count=1)
    out = run_element(river, {"inflow": [10] + [0] * (steps - 1)})
    assert sum(out["outflow"]) + out["in_transit"][-1] == pytest.approx(10, rel=1e-14)


@EVERY_METHOD
def test_a_long_run_closes(method):
    rng = random.Random(1)
    graph, river = ModelGraph(), reach(method, starting_flow=7)
    rain = TimeSeries("Rain", data=[[float(t), rng.uniform(0, 1e6)] for t in range(5000)])
    for element in (rain, river):
        editing.add(graph, element)
    editing.link(graph, rain.id, "value", river.id, "inflow")
    balance = SimulationRunner(graph, run_settings(5000)).run().balances[river.id]
    assert balance.start == pytest.approx(7 * travel_time(method, 1)) and balance.closes
    assert balance.volumes.keys() == {"inflow", "outflow"}
    assert abs(balance.error) < 1e-13 * balance.volumes["inflow"]


@EVERY_METHOD
@EVERY_STEP
def test_starting_flow(method, dt):
    """As if it had always run: with the same inflow nothing changes, whatever the step."""
    out = run_element(reach(method, starting_flow=8), {"inflow": [8] * 40}, dt)
    assert out["outflow"] == pytest.approx([8] * 40)
    assert out["in_transit"] == pytest.approx([8 * travel_time(method, dt)] * 40)


@EVERY_METHOD
def test_the_reach_before_the_first_step(method):
    river = reach(method, starting_flow=8)
    state = SimState(0, 1, 0, {}, {}, run=RunInfo(run_settings(3), {}))
    river.initialise(state)
    assert state.values[river.id] == {
        "outflow": 8, "in_transit": pytest.approx(8 * travel_time(method, 1))}


@pytest.mark.parametrize("steps", range(5, 45))
def test_the_reach_starts_full_however_long_the_run(steps):
    """Also with the part, however small, that leaves after the run."""
    river = Routing("Reach", method="reservoirs", days=1, count=1, starting_flow=8)
    state = SimState(0, 1, 0, {}, {}, run=RunInfo(run_settings(steps), {}))
    river.initialise(state)
    assert state.get(river.id, "in_transit") == pytest.approx(8, rel=1e-10)


@EVERY_METHOD
def test_the_starting_flow_runs_out(method):
    """Without inflow just the water that was in the reach leaves it."""
    out = run_element(reach(method, starting_flow=8), {"inflow": [0] * 300})
    assert sum(out["outflow"]) == pytest.approx(8 * travel_time(method, 1))
    assert all(a >= b for a, b in zip([8, *out["outflow"]], out["outflow"]))


@pytest.mark.parametrize("parameters", [
    dict(days=500), dict(days=500, method="reservoirs", count=50),
    dict(days=1e300, method="reservoirs", count=1),
])
def test_travel_time_longer_than_the_run(parameters):
    """What flows in stays in the reach, and what leaves is the starting flow."""
    out = run_element(Routing("Reach", starting_flow=3, **parameters), {"inflow": [10] * 10})
    assert out["outflow"] == pytest.approx([3] * 10)
    assert out["in_transit"] == pytest.approx([3 * parameters["days"] + 7 * n for n in range(1, 11)])


@pytest.mark.parametrize("method, parameters", [
    ("reservoirs", dict(days=30, count=1)), ("muskingum", dict(days=30, x=0)),
    ("unit_hydrograph", dict(shares=[[1]] * 30)), ("delay", dict(days=9.5)),
])
def test_a_run_that_ends_before_the_wave_has_passed(method, parameters):
    inflow = [100, 0, 50, 0, 0, 0, 0, 0, 0, 0]
    river  = Routing("Reach", method=method, starting_flow=4, **parameters)
    short, long = (run_element(river, {"inflow": inflow + [0] * dry}, 2) for dry in (0, 1000))
    for name in ("outflow", "in_transit"):
        assert short[name] == pytest.approx(long[name][:10]) and long[name][-1] == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize("method", ["delay", "reservoirs"])
@EVERY_STEP
def test_zero_travel_time(method, dt):
    out = run_element(reach(method, days=0, starting_flow=5), {"inflow": [3.3, 0, 0.1, 7]}, dt)
    assert out == {"outflow": [3.3, 0, 0.1, 7], "in_transit": [0] * 4}


def test_the_table_is_per_step_and_scaled():
    """The first share leaves in the step of the inflow. The size of the numbers does not matter."""
    for size in (1, 0.25, 1e-300, 1e308):
        out = run_element(Routing("Reach", method="unit_hydrograph", shares=[[0], [size], [size]]),
                          {"inflow": [10, 0, 0, 0]}, 0.25)
        assert out == {"outflow": [0, 5, 5, 0], "in_transit": [2.5, 1.25, 0, 0]}


def step_by_step(river, inflows):
    """All outputs, for flows that a Time Series does not hold."""
    state = SimState(0, 1, 0, {}, {}, run=RunInfo(run_settings(len(inflows)), {}))
    river.initialise(state)
    out = {name: [] for name in river.output_ports}
    for state.step, inflow in enumerate(inflows):
        river.compute(state, {"inflow": inflow})
        for name, values in out.items():
            values.append(state.get(river.id, name))
    return out


def test_a_negative_inflow_runs_through():
    """As in a Splitter by share: it takes water away downstream, so that the balance closes."""
    assert step_by_step(Routing("Reach", days=1), [10, -4, 0, 0]) == {
        "outflow": [0, 10, -4, 0], "in_transit": [10, -4, 0, 0]}


@pytest.mark.parametrize("days, unknown", [(2, 1), (2.5, 2)])
def test_what_is_no_number_stays_visible(days, unknown):
    """For as long as that water is on its way and leaves. What comes after it is known again."""
    out = step_by_step(Routing("Reach", days=days), [1, math.nan, 1, 1, 1, 1, 1])
    assert np.isnan(out["outflow"]).tolist() == [False] * 3 + [True] * unknown + [False] * (4 - unknown)
    assert np.isnan(out["in_transit"]).tolist() == [False] + [True] * (1 + unknown) + [False] * (5 - unknown)
    assert (out["outflow"][-1], out["in_transit"][-1]) == (1, days)


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("unknown", [math.nan, math.inf])
def test_what_is_no_number_stays_out_of_steps_without_a_share(unknown):
    """Half of it leaves at once, half two steps later, and nothing between."""
    river = Routing("Reach", method="unit_hydrograph", shares=[[1], [0], [1]])
    out = step_by_step(river, [1, unknown, 1, 1, 1, 1])
    assert np.isfinite(out["outflow"]).tolist() == [True, False, True, False, True, True]
    assert np.isfinite(out["in_transit"]).tolist() == [True, False, False, True, True, True]
    assert (out["outflow"][2], out["outflow"][-1], out["in_transit"][-1]) == (1, 1, 1)


@EVERY_METHOD
def test_every_run_starts_anew(method):
    """Nothing of a run stays on the element."""
    river  = reach(method, starting_flow=2)
    before = copy.deepcopy(vars(river))
    first, second = (step_by_step(river, [10, 5, 0, 7, 0]) for _ in range(2))
    assert first == second and repr(vars(river)) == repr(before)


# ── In a model ────────────────────────────────────────────────────────────────

def model(*elements):
    """A model of these, in this order. Links that a formula names are drawn."""
    graph = ModelGraph()
    for element in elements:
        editing.add(graph, element)
    return graph


def late_links(graph):
    return [w.message for w in ModelValidator(graph).get_warnings() if w.code == "FEEDBACK_DELAY"]


@pytest.mark.parametrize("order", list(itertools.permutations(range(5))))
def test_flow_of_this_step_and_level_of_its_start(order):
    """The pool below the reach gets in every step what leaves the reach in that step."""
    rain, river, dam = Constant("Rain", 10), Routing("Reach", days=0.25), Pool("Dam")
    flow, level = Expression("Flow", "Reach"), Expression("Level", "Reach.in_transit")
    elements = rain, river, dam, flow, level
    graph = model(*(elements[n] for n in order))
    editing.link(graph, rain.id, "value", river.id, "inflow")
    editing.link(graph, river.id, "outflow", dam.id, "inflow_1")
    assert run_graph(graph, run_settings(3), [(dam, "storage"), (flow, "value"), (level, "value")]) == [
        [7.5, 17.5, 27.5], [7.5, 10, 10], [0, 2.5, 2.5]]
    assert late_links(graph) == []


@pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
def test_a_return_flow(order):
    """
    Half of what the town gets comes back through a reach. In the loop the flows of the
    pool and of the reach arrive one step late, as those of two Water Stores do.
    """
    dam = Pool("Dam", initial=1000, outlets=[["Town", 1, 40]])
    back, river = Expression("Back", "Dam.Town / 2"), Routing("Reach", days=1)
    elements = dam, back, river
    graph = model(*(elements[n] for n in order))
    editing.link(graph, back.id, "value", river.id, "inflow")
    editing.link(graph, river.id, "outflow", dam.id, "inflow_1")
    late = late_links(graph)
    assert len(late) == 2 and any("Dam.Town" in m for m in late) and any("Reach.outflow" in m for m in late)

    outputs = [(back, "value"), (river, "outflow"), (river, "in_transit"), (dam, "storage")]
    assert run_graph(graph, run_settings(5), outputs) == [
        [0, 20, 20, 20, 20], [0, 0, 20, 20, 20], [0, 20, 20, 20, 20], [960, 920, 880, 860, 840]]


def test_the_starting_flow_reaches_a_loop():
    """
    In the first step the pool gets what left the reach just before the run. The reach gets
    nothing in that step, since no water left the pool before: a gap that then goes round.
    """
    dam, river = Pool("Dam", outlets=[["Weir", 1, 12]]), Routing("Reach", days=2, starting_flow=12)
    graph = model(dam, river)
    editing.link(graph, dam.id, "Weir", river.id, "inflow")
    editing.link(graph, river.id, "outflow", dam.id, "inflow_1")
    outputs = [(dam, "Weir"), (river, "outflow")]
    assert run_graph(graph, run_settings(5), outputs) == [[12, 12, 12, 0, 12], [12, 12, 0, 12, 12]]


def test_a_level_that_steers_the_inflow():
    """A formula that reads what is in transit makes no loop, since it reads the start of the step."""
    river, rule = Routing("Reach", days=2), Expression("Rule", "10 - Reach.in_transit / 4")
    graph = model(river, rule)
    editing.link(graph, rule.id, "value", river.id, "inflow")
    assert run_graph(graph, run_settings(3), [(rule, "value")]) == [[10, 7.5, 5.625]]
    assert late_links(graph) == []


# ── What it is set to ─────────────────────────────────────────────────────────

def test_muskingum_step_limits():
    """K = 2 and X = 0.2 allow steps from 0.8 to 3.2 days."""
    river = Routing("Reach", method="muskingum", days=2, x=0.2)
    for dt in (0.8, 1, 3.2):
        assert river.check_run(run_settings(10, dt)) == []
    for dt, shown in ((0.5, "0.5 days"), (0.799, "0.799 days"), (3.21, "3.21 days"), (4, "4 days")):
        (error,) = river.check_run(run_settings(10, dt))
        assert error.message == (
            "'Reach': With a travel time of 2 days and a weight X of 0.2, Muskingum needs a time step "
            f"from 0.8 to 3.2 days. It is {shown}")
        assert error.element_id == river.id


def test_the_limits_of_a_step_are_not_missed_by_rounding():
    for k, x in itertools.product((n / 10 for n in range(1, 60)), (0, 0.05, 0.1, 0.2, 0.3, 0.45, 0.5)):
        river = Routing("Reach", method="muskingum", days=k, x=x)
        for dt in {round(2 * k * x, 6), round(2 * k * (1 - x), 6)} - {0}:
            assert river.check_run(run_settings(10, dt)) == [], (k, x, dt)
            out = run_element(river, {"inflow": [10, 0, 0, 0]}, dt)
            assert min(out["outflow"]) >= 0 and min(out["in_transit"]) >= 0


@pytest.mark.parametrize("x, dt, needs", [
    (0.5, 1, "a time step of 3 days. It is 1 day"),         # only one is possible
    (0, 7, "a time step of at most 6 days. It is 7 days"),  # no step is too short
])
def test_muskingum_at_the_ends_of_x(x, dt, needs):
    (error,) = Routing("Reach", method="muskingum", days=3, x=x).check_run(run_settings(10, dt))
    assert error.message.endswith(f"Muskingum needs {needs}")


def advice(river, dt):
    (error,) = river.check_run(run_settings(10, dt))
    return error.suggestion


@pytest.mark.parametrize("days, x, dt, text", [
    (3, 0.2, 1, "Use 2 Routings in a row, each with a travel time of 1.5 days"),
    (10, 0.3, 1, "Use 6 Routings in a row, each with a travel time of 1.666666667 days"),
    (2, 0.5, 1, "Use 2 Routings in a row, each with a travel time of 1 day"),
    (3, 0.2, 7, "Use a time step of 4 days"),               # 4.8 is the largest
    (0.05, 0.2, 1, "Use a time step of 0.08 days"),
    (3, 0.5, 7, "Use a time step of 3 days"),               # the only one
    (3, 0.45, 2, "Use a time step of 3 days"),              # 1.35 to 1.65 days for two of them
    (1.041667, 0.5, 7, "Use a time step of 1.04166 days"),      # 25 hours
    (1 / 24, 0.5, 1, "Use a time step of 0.04166 days"),
    (1 / 7, 0.5, 1, "Use a time step of 0.14285 days"),
    (2 / 7, 0.5, 1, "Use a time step and a travel time of 0.285714 days"),  # no box takes 2/7
    (2e-7, 0.5, 1, ""),
])
def test_advice_for_muskingum(days, x, dt, text):
    assert advice(Routing("Reach", method="muskingum", days=days, x=x), dt) == text


def test_the_advice_for_muskingum_can_be_typed():
    """The box for the time step cuts off after six decimals, and what it takes for minutes is minutes."""
    rng, seen = random.Random(2), set()
    for _ in range(4000):
        days = rng.choice([rng.randint(1, 60) / 24, rng.randint(1, 300) / 288, 10 ** rng.uniform(-2, 1.5)])
        days = rng.choice([days, round(days, 6), math.floor(days * 1e6) / 1e6, float(f"{days:.3g}")])
        x    = rng.choice([0, 0.2, 1 / 3, 0.45, 0.49, 0.5, 0.5])
        dt   = rng.choice([0.041666, 0.333333, 0.25, 1, 7])
        river = Routing("Reach", method="muskingum", days=days, x=x)
        for error in river.check_run(run_settings(10, dt)):
            how = re.fullmatch(r"Use (\d+ Routings.* time|a time step|a time step and a travel time) of (\S+) days?",
                               error.suggestion)
            typed = float(re.match(r"\d+(\.\d{1,6})?", how[2])[0])
            if how[1] != "a time step":
                river.days = float(how[2])
            assert river.check_run(run_settings(10, dt if "Routings" in how[1] else typed)) == [], (days, x, dt)
            seen.add(how[1].split(" ", 1)[1].partition(",")[0])
    assert seen == {"Routings in a row", "time step", "time step and a travel time"}


@pytest.mark.parametrize("days", [1 / 24, 0.041666, 0.041667, 0.0417])
@pytest.mark.parametrize("dt", [0.041666, 0.041667, 0.0417])
def test_an_hour_of_travel_in_steps_of_an_hour(days, dt):
    """An X of 0.5 takes no other step, so it must not matter how the hour was rounded."""
    out = run_element(Routing("Reach", method="muskingum", days=days, x=0.5, starting_flow=24),
                      {"inflow": [48, 0, 0]}, dt)
    assert out["outflow"] == [24, 48, 0]
    assert out["in_transit"] == [pytest.approx(2, rel=1e-12), 0, 0]


def test_the_limits_are_those_of_the_travel_time_that_is_meant():
    """0.0417 is an hour. At an X of 0 the longest step is 2 hours, and not 0.0834 days."""
    river = Routing("Reach", method="muskingum", days=0.0417, x=0)
    assert river.check_run(run_settings(10, 0.0833)) == []
    (error,) = river.check_run(run_settings(10, 0.0834))
    assert error.message == (
        "'Reach': With a travel time of 0.0417 days and a weight X of 0, Muskingum needs a time step "
        "of at most 0.08333333333 days. It is 0.0834 days")


@pytest.mark.parametrize("typed, exact", [
    (0.0417, 1 / 24), (0.041666, 1 / 24), (0.3333, 1 / 3), (0.1429, 1 / 7), (5.208333, 125 / 24),
    (2.37, 2.37), (0.04, 0.04)])
@pytest.mark.parametrize("method, parameters", [
    ("delay", {}), ("reservoirs", dict(count=1)), ("reservoirs", dict(count=3)), ("muskingum", dict(x=0.2))])
def test_a_rounded_travel_time(method, parameters, typed, exact):
    """It gives the same as the time that it was rounded from, to the last digit."""
    dt = exact if method == "muskingum" else 1 / 24
    inflow = {"inflow": [5, 0, 30, 7] * 100}
    rounded, right = (run_element(Routing("Reach", method=method, days=days, starting_flow=3, **parameters),
                                  inflow, dt) for days in (typed, exact))
    assert rounded == right


def test_the_time_step_in_a_message_can_be_read():
    (error,) = Routing("Reach", method="muskingum", days=3, x=0.5).check_run(run_settings(10, 1 / 24))
    assert error.message.endswith("Muskingum needs a time step of 3 days. It is 0.041667 days")


def test_the_advice_for_muskingum_works():
    """What it says is accepted, and no smaller number of Routings would be."""
    rng, seen = random.Random(1), set()
    for _ in range(4000):
        days, x = float(f"{10 ** rng.uniform(-2, 2):.3g}"), round(rng.choice([rng.uniform(0, 0.5), 0.5]), 2)
        dt = rng.choice([1 / 24, 0.1, 0.25, 0.5, 1, 2, 7, 30])

        def fits(travel_time, step=dt):
            river = Routing("Reach", method="muskingum", days=travel_time, x=x)
            return not river.check_run(run_settings(10, step))

        if fits(days):
            continue
        too_small = dt < 2 * days * x
        text = advice(Routing("Reach", method="muskingum", days=days, x=x), dt)
        in_a_row = re.fullmatch(r"Use (\d+) Routings in a row, each with a travel time of (\S+) days?", text)
        if in_a_row:
            count, each = int(in_a_row[1]), float(in_a_row[2])
            assert too_small and fits(each) and each * count == pytest.approx(days)
            # One of 2139 for 89.2 days is taken for an hour, but so many hours are less than that
            assert not any(fits(days / n) for n in range(1, count) if abs(exact_time(days / n) - days / n) < 1e-6)
        else:
            step = float(re.fullmatch(r"Use a time step of (\S+) days?", text)[1])
            assert fits(days, step) and (step > dt) == too_small
            assert not any(fits(days / n) for n in range(1, 100))
        seen.add((bool(in_a_row), too_small))
    assert seen == {(True, True), (False, True), (False, False)}


@pytest.mark.parametrize("days, dt", [(1e308, 1), (1e300, 1e-6), (1e-300, 1)])
def test_a_travel_time_of_any_size_is_refused_without_an_error(days, dt):
    assert Routing("Reach", method="muskingum", days=days, x=0.3).check_run(run_settings(10, dt))


@pytest.mark.parametrize("method", ["delay", "reservoirs", "unit_hydrograph"])
def test_the_other_methods_take_any_step(method):
    for dt in (0.001, 0.5, 400):
        assert reach(method).check_run(run_settings(10, dt)) == []


def test_a_run_is_refused_with_the_message():
    rain, river = Constant("Rain", 1), Routing("Reach", method="muskingum", days=2, x=0.2)
    graph = model(rain, river)
    editing.link(graph, rain.id, "value", river.id, "inflow")
    with pytest.raises(SimulationError) as refused:
        SimulationRunner(graph, run_settings(10, 4)).run()
    (error,) = refused.value.errors
    assert "from 0.8 to 3.2 days" in error.message


@pytest.mark.parametrize("shares, message", [
    ([], "Shares must have at least one row"),
    ([[1], [-0.5]], "Shares, row 2: Share must be 0 or more"),
    ([[0], [0]], "Shares: At least one of them must be above 0"),
    ([[1], [""]], "Shares, row 2: Share needs a number"),
    ([[1], [math.inf]], "Shares, row 2: Share must be a number"),
])
def test_shares_must_make_sense(shares, message):
    assert messages(method="unit_hydrograph", shares=shares) == [f"'Reach': {message}"]
    assert messages(method="delay", shares=shares) == []        # there they do not apply


@pytest.mark.parametrize("parameters, message", [
    (dict(days=-1), "Travel time (days) must be 0 or more"),
    (dict(days=math.nan), "Travel time (days) must be a number"),
    (dict(method="reservoirs", count=0), "Number of reservoirs must be from 1 to 50"),
    (dict(method="reservoirs", count=2.5), "Number of reservoirs must be a whole number"),
    (dict(method="muskingum", x=0.6), "Weight X must be from 0 to 0.5"),
    (dict(method="muskingum", days=0), "Travel time (days) must be above 0 for Muskingum"),
    (dict(starting_flow=None), "Starting flow must be a number"),
    (dict(method="kinematic"),
     "Method must be one of: Delay, Reservoirs in series, Muskingum, Unit hydrograph"),
])
def test_refused(parameters, message):
    assert messages(**parameters) == [f"'Reach': {message}"]


@pytest.mark.parametrize("parameters", [
    dict(), dict(days=0), dict(method="reservoirs", days=0), dict(method="reservoirs", count=1),
    dict(method="reservoirs", count=50), dict(method="muskingum", x=0), dict(method="muskingum", x=0.5),
    dict(method="unit_hydrograph", shares=[[0], [5]], days=-1, count=0, x=9),
])
def test_allowed(parameters):
    assert messages(**parameters) == []


@pytest.mark.parametrize("method, keys", [
    ("delay", {"days"}), ("reservoirs", {"days", "count"}),
    ("muskingum", {"days", "x"}), ("unit_hydrograph", {"shares"}),
])
def test_only_fields_of_the_method_apply(method, keys):
    river = Routing("Reach", method=method)
    assert {field.key for field in river.FIELDS if river.applies(field)} == {
        "method", "starting_flow", "units", *keys}


def test_ports():
    river = Routing("Reach", units="ML")
    assert {p.name: (p.units, p.required) for p in river.input_ports.values()} == {"inflow": ("ML/day", True)}
    assert [(p.name, p.units) for p in river.output_ports.values()] == [
        ("outflow", "ML/day"), ("in_transit", "ML")]
    assert river.LEVEL_PORTS == {"in_transit"} and river.is_stock()
    assert Routing("Reach").parameters() == dict(
        method="delay", days=1, count=2, x=0.2, shares=[], starting_flow=0, units="m3")


@pytest.mark.parametrize("parameters, text", [
    (dict(), "1 day"), (dict(days=2.50), "2.5 days"), (dict(method="reservoirs"), "1 day, 2 reservoirs"),
    (dict(method="reservoirs", days=3, count=1), "3 days, 1 reservoir"),
    (dict(method="muskingum", days=2), "2 days, Muskingum"),
    (dict(method="unit_hydrograph", shares=[[1]]), "unit hydrograph, 1 step"),
    (dict(method="unit_hydrograph", shares=[[1], [2]]), "unit hydrograph, 2 steps"),
    (dict(method="unit_hydrograph", shares=[[1]] * 1000), "unit hydrograph, 1,000 steps"),
])
def test_summary(parameters, text):
    assert Routing("Reach", **parameters).summary() == text
