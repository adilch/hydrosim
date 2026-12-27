"""A formula that divides by 0 is 0 in that step, and the log says after the run how often that was."""
import pytest

from hydrosim.model import editing
from hydrosim.model.base import SimState
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Peak, Selector, TimeHistoryResult, TimeSeries,
)
from tests.helpers import run_settings
from tests.test_engine.test_many_runs import REMEMBERING, feed, many, model, of, run, runs_of, warnings


def series(name, values):
    return TimeSeries(name, data=[[float(day), float(value)] for day, value in enumerate(values)])


def told(formula, steps=4, **values):
    """The values of this formula, and what is said after the run. Each name is a Time Series."""
    graph = model(*(series(name, given) for name, given in values.items()), Expression("Ratio", formula), charts=["Ratio.value"])
    results = run(graph, run_settings(steps))
    return [float(value) for value in results.get_series(*of(results, "Ratio.value"))], results.warnings


def test_the_log_says_in_how_many_steps_a_formula_divides_by_0(caplog):
    area = [0 if day % 30 == 3 else 2 for day in range(365)]
    values, lines = told("Rain / Area", 365, Rain=[6] * 365, Area=area)
    assert values == [0 if each == 0 else 3 for each in area]
    assert lines == ["Expression 'Ratio': a division by 0 in 13 of 365 steps. The whole formula was taken as 0 there."]
    assert warnings(caplog) == lines


@pytest.mark.parametrize("formula, steps", [
    ("5 + 1 / x", 2), ("1 / x + 2 / x + 3 % x", 2), ("max(7, 1 / x)", 2), ("7 % x", 2), ("x ** -1", 2), ("x ** -0.5", 2),
    ("log(8, x + 1)", 2), ("if_(x == 0, 1 / x, 5)", 2), ("if_(1 / x, 5, 5)", 2), ("not 1 / x", 2),
    ("if_(x > 0, 1 / x, 5)", 0), ("1 / x if x else 5", 0), ("x > 0 and 1 / x", 0), ("x == 0 or 1 / x", 0),
    ("Selected / x if x > 0 else 0", 0), ("0 / (x + 1)", 0), ("x ** 0", 0), ("1 / max(x, 1e-300)", 0),
])
def test_what_is_a_division_by_0(formula, steps):
    """The steps are counted and not the divisions. One that an "if" avoids is none."""
    others = {"Selected": [1] * 4} if "Selected" in formula else {}
    values, lines = told(formula, x=[1, 0, 2, 0], **others)
    assert lines == ([f"Expression 'Ratio': a division by 0 in {steps} of 4 steps. The whole formula was taken as 0 there."]
                     if steps else [])
    assert (values[1], values[3]) == (0, 0) or not steps


def test_the_steps_are_counted_as_everywhere():
    def line(steps):
        return told("1 / x", steps, x=[0, 0])[1]

    assert line(1) == ["Expression 'Ratio': a division by 0 in 1 of 1 step. The whole formula was taken as 0 there."]
    assert line(1500) == ["Expression 'Ratio': a division by 0 in 1,500 of 1,500 steps. The whole formula was taken as 0 there."]


@pytest.mark.parametrize("formula", ["5 / t", "min(10, 5 / t)", "1 + 5 % t", "1 / (1 + 1 / t)"])
def test_the_time_is_a_number_like_the_others(formula):
    """At 0 it gives 0 as well, and not the 10 of min(10, infinite), and the log says so."""
    values, lines = told(formula)
    assert values[0] == 0 and 0 not in values[1:]
    assert lines == ["Expression 'Ratio': a division by 0 in 1 of 4 steps. The whole formula was taken as 0 there."]


def test_a_time_that_an_element_gives_is_a_number_like_the_others():
    """The highest value is that of the first step, so that its time is 0."""
    graph = model(series("Flow", [9, 3, 3, 3]), Peak("Flood"), Expression("Ratio", "min(10, 5 / Flood.time)"),
                  links=["Flow.value > Flood.input"], charts=["Ratio.value"])
    results = run(graph, run_settings(4))
    assert list(results.get_series(*of(results, "Ratio.value"))) == [0, 0, 0, 0]
    assert results.warnings == ["Expression 'Ratio': a division by 0 in 4 of 4 steps. The whole formula was taken as 0 there."]


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("type_name, parameters", [
    (name, parameters) for name in ELEMENT_TYPES for parameters in REMEMBERING.get(name, [{}])])
def test_every_output_is_a_plain_number(monkeypatch, type_name, parameters):
    """One of NumPy gives infinity in a division by 0, and no error that could be counted."""
    given, keep = [], SimState.set
    monkeypatch.setattr(SimState, "set", lambda state, eid, port, value: (
        given.append((eid, port, type(value))), keep(state, eid, port, value))[1])
    graph = model(feed(low=0, high=4), ELEMENT_TYPES[type_name](name="X", element_id="x", **parameters))
    chart = TimeHistoryResult("All")
    editing.add(graph, chart)
    for port in set(graph.get_element("x").input_ports) - {conn.to_port_name for conn in graph.get_connections_to("x")}:
        editing.link(graph, "feed", "value", "x", port)
    for source, port in [("feed", "value"), *(("x", port) for port in graph.get_element("x").output_ports)]:
        editing.link(graph, source, port, chart.id, chart.growing_inputs()[-1])
    run(graph, many(1, 12, 0.25))
    assert given and [each for each in given if each[2] not in (int, float, bool)] == []


def test_the_conditions_and_values_of_a_selector():
    """Each formula has a line of its own, since the others can be right in the same step."""
    x = [0, 0, 0, 5, 1, 1]
    pick = Selector("Pick", cases=[["1 / x > 0.5", "7"], ["x == 0", "3 / x"], ["x > 2", "x"]], otherwise="1 / x")
    results = run(model(series("x", x), pick, charts=["Pick.value"]), run_settings(6))
    assert list(results.get_series(*of(results, "Pick.value"))) == [0, 0, 0, 5, 7, 7]
    assert results.warnings == [
        f"Selector 'Pick', Cases, row {place}: a division by 0 in 3 of 6 steps. The whole formula was taken as 0 there."
        for place in ("1, If", "2, Then")]


def test_a_formula_that_nobody_reads():
    graph = model(series("x", [0, 1, 2]), Expression("Alone", "1 / x"), charts=["x.value"])
    assert run(graph, run_settings(3)).warnings == [
        "Expression 'Alone': a division by 0 in 1 of 3 steps. The whole formula was taken as 0 there."]


def test_every_run_counts_anew():
    graph = model(series("x", [0, 1, 2]), Expression("Ratio", "1 / x"), charts=["Ratio.value"])
    assert run(graph, run_settings(3)).warnings == run(graph, run_settings(3)).warnings != []


def test_many_runs_tell_it_once(caplog):
    graph = model(feed(low=0, high=2, drawn="once"), Constant("Zero", 0), Expression("Loss", "1 / max(0, Feed - 1)"),
                  Selector("Pick", cases=[["Feed > 1", "1"]], otherwise="Feed / Zero"),
                  Expression("Root", "sqrt(Feed - 1)"), charts=["Loss.value", "Pick.value", "Root.value", "Feed.value"])
    results = run(graph, many(100, steps=20))
    count = int((runs_of(results, "Feed.value")[:, 0] <= 1).sum())
    assert 30 < count < 70 and results.warnings == warnings(caplog)
    assert sorted(line for line in results.warnings if "Root" not in line) == [
        f"Expression 'Loss': a division by 0 in {count} of 100 runs. The whole formula was taken as 0 in those steps.",
        f"Selector 'Pick', Otherwise: a division by 0 in {count} of 100 runs. The whole formula was taken as 0 in those steps."]
    assert len(results.warnings) == 3
