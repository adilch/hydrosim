"""Lag: a value as it was some days ago."""
import pytest

from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, Lag, TimeSeries, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_element, run_graph, run_settings


def model(*elements):
    """These elements, with every formula linked to what it names."""
    graph = ModelGraph()
    for element in elements:
        editing.add(graph, element)
    return graph


@pytest.mark.parametrize("days, dt, expected", [
    (2, 1.0, [9, 9, 1, 2, 3]), (1.2, 0.5, [9, 9, 1, 2, 3]), (0.1, 1.0, [9, 1, 2, 3, 4]), (500, 1.0, [9] * 5),
    (1e308, 0.25, [9] * 5),     # more steps than a number can hold
    (5, 1.0, [9] * 5), (4, 1.0, [9, 9, 9, 9, 1]),
])
def test_lag(days, dt, expected):
    out = run_element(Lag("L", days=days, starting_value=9), {"input": [1, 2, 3, 4, 5]}, dt=dt)
    assert out["value"] == expected


@pytest.mark.parametrize("lag_first", [True, False])
def test_lag_breaks_a_loop(lag_first):
    lag, x = Lag("L"), Expression("X", "L + 1")
    graph = model(*([lag, x] if lag_first else [x, lag]))
    editing.link(graph, x.id, "value", lag.id, "input")
    assert run_graph(graph, run_settings(4), [(x, "value"), (lag, "value")]) == [
        [1, 2, 3, 4], [0, 1, 2, 3]]
    assert "FEEDBACK_DELAY" not in {w.code for w in ModelValidator(graph).get_warnings()}


def test_link_to_the_input_first_then_from_the_output():
    lag, x = Lag("L"), Expression("X", "Y + 1")
    graph = model(lag, x)
    editing.link(graph, x.id, "value", lag.id, "input")
    assert not graph.would_loop(lag.id, x.id)
    editing.link(graph, lag.id, "value", x.id, "Y")
    assert not graph.has_cycle()


def test_spill_that_returns_through_a_lag():
    """The Lag takes this step's spill, so the loop needs no further delay."""
    q = Constant("Q", 10.0)
    store, lag = WaterStore("S", 0.0, upper_bound=15.0), Lag("L")
    inflow = Expression("In", "Q + L")
    graph = model(q, store, lag, inflow)
    editing.link(graph, store.id, "overflow", lag.id, "input")
    editing.link(graph, inflow.id, "value", store.id, "inflow")
    assert run_graph(graph, run_settings(4), [(store, "overflow"), (lag, "value")]) == [
        [0, 5, 15, 25], [0, 0, 5, 15]]
    assert "FEEDBACK_DELAY" not in {w.code for w in ModelValidator(graph).get_warnings()}


def test_lag_of_a_level():
    """A formula reads 100, 110, 120 from this store, and so does the Lag."""
    q, store = Constant("Q", 10.0), WaterStore("S", 100.0)
    lag, x = Lag("L", starting_value=-1), Expression("X", "S")
    graph = model(q, store, lag, x)
    editing.link(graph, q.id, "value", store.id, "inflow")
    editing.link(graph, store.id, "storage", lag.id, "input")
    assert run_graph(graph, run_settings(3), [(x, "value"), (lag, "value")]) == [
        [100, 110, 120], [-1, 100, 110]]


def test_two_lags_in_a_row():
    rain = TimeSeries("Rain", data=[[0, 1], [1, 2], [2, 3], [3, 4]])
    first, second = Lag("A"), Lag("B")
    graph = model(second, first, rain)
    editing.link(graph, rain.id, "value", first.id, "input")
    editing.link(graph, first.id, "value", second.id, "input")
    assert run_graph(graph, run_settings(4), [(second, "value")]) == [[0, 0, 1, 2]]


@pytest.mark.parametrize("days", [0, -1, float("nan"), float("inf"), "x"])
def test_messages(days):
    (error,) = Lag("L", days=days).validate()
    assert error.message.startswith("'L': Delay (days) must be ")
    assert not any(word in error.message for word in ("nan", "inf", "Lag", "float"))


@pytest.mark.parametrize("days, text", [(1, "1 day"), (2.0, "2 days"), (0.5, "0.5 days")])
def test_summary(days, text):
    assert Lag("L", days=days).summary() == text


def test_ports():
    lag = Lag("L", units="ML/day")
    assert {p.name: (p.units, p.required) for p in lag.input_ports.values()} == {
        "input": ("ML/day", True)}
    assert {p.name: p.units for p in lag.output_ports.values()} == {"value": "ML/day"}
