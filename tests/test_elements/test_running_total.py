"""Running Total: adds up a rate over time."""
import random

import pytest

from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, RunningTotal, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_element, run_graph, run_settings


def test_running_total():
    el = RunningTotal("T", starting_value=1)
    assert run_element(el, {"rate": [2, 2, 2, 2]}, dt=0.5)["total"] == [2, 3, 4, 5]
    assert run_element(el, {"rate": [2, 2, 2, 2], "reset": [0, 0, 1, 0]}, dt=0.5)["total"] == [2, 3, 2, 3]


def test_only_a_reset_above_zero_counts():
    el = RunningTotal("T")
    out = run_element(el, {"rate": [1, 1, 1, 1], "reset": [0, -1, 0.1, 0]})
    assert out["total"] == [1, 2, 1, 2]


@pytest.mark.parametrize("kind, start, inflow", [
    (RunningTotal, "starting_value", "rate"), (WaterStore, "initial_storage", "inflow"),
])
@pytest.mark.parametrize("reader_first", [True, False])
def test_total_is_read_as_a_level(kind, start, inflow, reader_first):
    """The same as for a Water Store: a formula reads the level at the start of the step."""
    q, t, x = Constant("Q", 2.0), kind("T", **{start: 1}), Expression("X", "T")
    graph = ModelGraph()
    for element in ([x, q, t] if reader_first else [q, t, x]):
        editing.add(graph, element)
    editing.link(graph, q.id, "value", t.id, inflow)
    level = editing.main_output(t)
    assert run_graph(graph, run_settings(3), [(x, "value"), (t, level)]) == [[1, 3, 5], [3, 5, 7]]


def test_total_may_feed_back_into_its_rate():
    t, x = RunningTotal("T", starting_value=100), Expression("X", "T * 0.1")
    graph = ModelGraph()
    editing.add(graph, t)
    editing.add(graph, x)
    editing.link(graph, x.id, "value", t.id, "rate")
    assert run_graph(graph, run_settings(2), [(t, "total")])[0] == pytest.approx([110, 121])
    assert "FEEDBACK_DELAY" not in {w.code for w in ModelValidator(graph).get_warnings()}


@pytest.mark.parametrize("dt", [0.25, 1, 2])
def test_nothing_is_lost(dt):
    rng = random.Random(1)
    rates = [rng.uniform(-50, 100) for _ in range(300)]
    total = [7.0, *run_element(RunningTotal("T", starting_value=7), {"rate": rates}, dt)["total"]]
    for before, after, rate in zip(total, total[1:], rates):
        assert after - before == pytest.approx(rate * dt, rel=1e-9, abs=1e-9)


def test_ports_and_summary():
    total = RunningTotal("T", starting_value=5.0, units="ML")
    assert {p.name: (p.units, p.required) for p in total.input_ports.values()} == {
        "rate": ("ML/day", True), "reset": ("-", False)}
    assert {p.name: p.units for p in total.output_ports.values()} == {"total": "ML"}
    assert total.summary() == "starts at 5"
