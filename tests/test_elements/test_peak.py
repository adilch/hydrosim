"""Peak: the highest or lowest value so far."""
import random

import pytest

from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Expression, Peak
from hydrosim.model.graph import ModelGraph
from tests.helpers import compute_steps, run_element, run_graph

NAN, INF = float("nan"), float("inf")


def test_peak():
    assert run_element(Peak("M"), {"input": [3, 1, 5, 5]}) == {"value": [3, 3, 5, 5], "time": [0, 0, 2, 2]}
    assert run_element(Peak("M", keep="lowest"), {"input": [3, 1, 5, 2]})["value"] == [3, 1, 1, 1]
    assert run_element(Peak("M"), {"input": [3, 1, 5, 2], "reset": [0, 0, 0, 1]}) == {
        "value": [3, 3, 5, 2], "time": [0, 0, 2, 3]}


def test_values_below_zero():
    assert run_element(Peak("M"), {"input": [-3, -5, -1]}) == {"value": [-3, -3, -1], "time": [0, 0, 2]}


def test_only_a_reset_above_zero_counts():
    out = run_element(Peak("M", keep="lowest"), {"input": [1, 2, 3, 4], "reset": [0, -1, 0.1, 0]})
    assert out == {"value": [1, 1, 3, 3], "time": [0, 0, 2, 2]}


@pytest.mark.parametrize("nothing", [NAN, INF, -INF])
def test_a_value_that_is_not_a_number_is_left_out(nothing):
    out = compute_steps(Peak("M"), {"input": [nothing, 2, nothing, 1, 3, nothing],
                                    "reset": [0, 0, 0, 0, 0, 1]})
    assert out == {"value": [0, 2, 2, 2, 3, 0], "time": [-1, 1, 1, 1, 4, -1]}


@pytest.mark.parametrize("dt", [0.25, 1, 2])
def test_time_is_the_start_of_the_step(dt):
    graph = ModelGraph()
    wave, peak = Expression("Wave", "0 - (t - 13) ** 2"), Peak("M")
    for element in (wave, peak):
        editing.add(graph, element)
    editing.link(graph, wave.id, "value", peak.id, "input")
    settings = SimulationSettings(5.0, 25.0, dt, "elapsed", None)
    ((*_, value), (*_, time)) = run_graph(graph, settings, [(peak, "value"), (peak, "time")])
    assert (value, time) == (0, 13)


@pytest.mark.parametrize("keep, best", [("highest", max), ("lowest", min)])
def test_random_values(keep, best):
    rng = random.Random(1)
    values = [rng.randint(-20, 20) for _ in range(300)]
    out = run_element(Peak("M", keep=keep), {"input": values})
    assert out["value"] == [best(values[:n + 1]) for n in range(300)]
    assert out["time"] == [values.index(best(values[:n + 1])) for n in range(300)]


def test_ports_and_summary():
    peak = Peak("M", units="ML")
    assert {p.name: (p.units, p.required) for p in peak.input_ports.values()} == {
        "input": ("ML", True), "reset": ("-", False)}
    assert {p.name: p.units for p in peak.output_ports.values()} == {"value": "ML", "time": "days"}
    assert (peak.summary(), Peak("M", keep="lowest").summary()) == ("highest so far", "lowest so far")
    assert Peak("M", keep=None).summary() == "?"
