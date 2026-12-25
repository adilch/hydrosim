"""Lookup Table: a value read from a table of points, by a linked value or by the time."""
import copy
import math
from datetime import date

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import RunInfo, SimState, SimulationError, SimulationSettings
from hydrosim.model.elements import Constant, LookupTable, RandomValue, TimeHistoryResult, lookup_table
from hydrosim.model.graph import ModelGraph
from tests.helpers import run_element, run_graph, run_settings

T = [[10, 100], [0, 0], [20, 150]]              # any order
MONTHS = [[month, month] for month in range(1, 13)]


def messages(**parameters):
    return [e.message for e in LookupTable("Curve", **parameters).validate()]


def read(table, *inputs):
    """What the table gives for these inputs, also for some that a Time Series does not hold."""
    state = SimState(0, 1, 0, {}, {}, run=RunInfo(run_settings(len(inputs)), {}))
    table.prepare_run(state.run)
    table.initialise(state)
    values = []
    for state.step, x in enumerate(inputs):
        table.compute(state, {"input": x})
        values.append(state.get(table.id, "value"))
    return values


# ── Reading the points ────────────────────────────────────────────────────────

@pytest.mark.parametrize("between, outside, x, y", [
    ("line", "hold", 5, 50), ("line", "hold", 15, 125), ("line", "hold", 25, 150), ("line", "hold", -2, 0),
    ("line", "extend", 25, 175), ("line", "extend", -2, -20), ("line", "hold", 10, 100),
    ("previous", "hold", 19.9, 100), ("previous", "hold", 20, 150), ("previous", "hold", -2, 0), ("previous", "hold", 99, 150),
])
def test_lookup(between, outside, x, y):
    table = LookupTable("Curve", points=T, between=between, outside=outside)
    assert run_element(table, {"input": [x]}) == {"value": [pytest.approx(y)]}


@pytest.mark.parametrize("between, outside", [("line", "hold"), ("line", "extend"), ("previous", "hold")])
def test_a_point_gives_exactly_its_value(between, outside):
    """Whatever the points between which it is."""
    points = [[-0.3, 0.7], [0.1, 0.1], [0.7, 0.3], [1.1, 0.3], [1e9, -7.7]]
    table = LookupTable("Curve", points=points, between=between, outside=outside)
    assert read(table, *(x for x, _ in points)) == [y for _, y in points]
    assert read(table, 0.9) == [0.3]


@pytest.mark.parametrize("between", ["line", "previous"])
def test_one_point_is_a_constant(between):
    assert read(LookupTable("Curve", points=[[5, 3]], between=between), -1e300, 0, 5, 9) == [3, 3, 3, 3]


def test_the_line_goes_on_only_where_that_applies():
    """What was chosen for "Outside the points" is hidden for the previous value."""
    assert read(LookupTable("Curve", points=T, between="previous", outside="extend"), 25, -2) == [150, 0]
    assert messages(points=[[5, 3]], between="previous", outside="extend") == []


@pytest.mark.parametrize("between, outside", [("line", "hold"), ("line", "extend"), ("previous", "hold")])
@pytest.mark.parametrize("points", [T, T[:2]])
def test_what_is_no_number_gives_none(between, outside, points):
    """And not a value at an end of the table, which would look like a right one."""
    table = LookupTable("Curve", points=points, between=between, outside=outside)
    *unknown, known = read(table, math.nan, math.inf, -math.inf, 10)
    assert all(math.isnan(value) for value in unknown) and math.isfinite(known)


def test_every_run_starts_anew():
    """It reads the points of now, and changes none of them."""
    table  = LookupTable("Curve", points=copy.deepcopy(T))
    before = table.to_dict()
    first  = read(table, 5, 25)
    assert table.points == T and table.to_dict() == before
    table.set_parameters({"points": [[0, 1], [10, 2]]})
    assert first == [50, 150] and read(table, 5, 25) == [1.5, 2]


def test_many_runs_prepare_the_points_once(monkeypatch):
    """With some thousand rows this takes longer than the run."""
    made = []

    class Counted(lookup_table._Curve):
        def __init__(self, *args):
            made.append(self)
            super().__init__(*args)

    monkeypatch.setattr(lookup_table, "_Curve", Counted)
    graph = ModelGraph()
    table = LookupTable("Curve", read_with="elapsed", between="previous", points=T)
    rain  = RandomValue("Rain", low=0, high=1, drawn="step")
    chart = TimeHistoryResult("Chart")
    for element in (table, rain, chart):
        editing.add(graph, element)
    editing.link(graph, table.id, "value", chart.id, "series_1")
    editing.link(graph, rain.id, "value", chart.id, "series_2")
    settings = SimulationSettings(0, 30, 1, "elapsed", None, runs=5)
    results  = SimulationRunner(graph, settings).run()
    assert results.get_runs(table.id, "value").tolist() == [[0] * 10 + [100] * 10 + [150] * 10] * 5
    assert len(made) == 1


# ── By the time ───────────────────────────────────────────────────────────────

def test_month_and_day():
    """At the start of each step. Without dates the year has 365 days and begins on day 0."""
    start = date(2020, 2, 28)
    by_month = LookupTable("Pattern", read_with="month", points=MONTHS)
    assert run_element(by_month, {}, start_date=start, steps=3) == {"value": [2, 2, 3]}
    assert run_element(by_month, {}, 0.5, start, steps=5) == {"value": [2, 2, 2, 2, 3]}
    assert run_element(by_month, {}, steps=366)["value"][30:32] == [1, 2]
    assert run_element(by_month, {}, steps=366)["value"][-2:] == [12, 1]

    by_day = LookupTable("Pattern", read_with="day_of_year", points=[[1, 1], [366, 366]])
    assert run_element(by_day, {}, start_date=start, steps=3) == {"value": [59, 60, 61]}
    assert run_element(by_day, {}, start_date=date(2020, 12, 30), steps=3) == {"value": [365, 366, 1]}
    assert run_element(by_day, {}, steps=366)["value"][-2:] == [365, 1]


def test_days_since_the_start():
    table = LookupTable("Fill", read_with="elapsed", points=[[0, 0], [10, 100]])
    assert run_element(table, {}, 2.5, steps=6) == {"value": [0, 25, 50, 75, 100, 100]}


def test_a_run_that_starts_later():
    """The days are those of the run settings, as in a Time Series."""
    table = LookupTable("Fill", read_with="elapsed", points=[[0, 0], [200, 200]])
    graph = ModelGraph()
    graph.add_element(table)
    settings = SimulationSettings(100.0, 103.0, 1.0, "elapsed", None)
    assert run_graph(graph, settings, [(table, "value")]) == [[100, 101, 102]]


@pytest.mark.parametrize("dt, apart", [(0.29, 100), (0.1, 10), (0.1, 3), (1 / 24, 24), (1 / 24, 1)])
def test_a_step_on_a_point_reads_that_point(dt, apart):
    """Step 100 of 0.29 days is at 28.999999999999996, and the point at 29."""
    steps = 36_500
    table = LookupTable("Rule", read_with="elapsed", between="previous",
                        points=[[round(step * dt, 9), step] for step in range(0, steps, apart)])
    value = run_element(table, {}, dt, steps=steps)["value"]
    assert value == [step - step % apart for step in range(steps)]


@pytest.mark.parametrize("dt", [1 / 24, 1 / 7, 1 / 3])
def test_a_table_with_times_of_six_decimals(dt):
    """Such as exported results: the point of step 1 is at 0.041667, a hair after 1/24."""
    steps  = 8_760
    points = [[round(step * dt, 6), step] for step in range(steps)]
    table  = LookupTable("Rule", read_with="elapsed", between="previous", points=points)
    assert run_element(table, {}, dt, steps=steps)["value"] == list(range(steps))


def test_only_a_time_is_read_with_a_tolerance():
    """A linked value just below a point is below it, and a line has no jump."""
    assert read(LookupTable("Curve", points=T, between="previous"), 10 - 5e-7) == [0]
    line = LookupTable("Fill", read_with="elapsed", points=[[0, 0], [1, 1e6]])
    assert run_element(line, {}, 0.5, steps=2) == {"value": [0, 500_000]}


def test_a_pattern_is_not_joined_at_the_end_of_the_year():
    table = LookupTable("Pattern", read_with="month", points=[[1, 10], [4, 40], [7, 70], [10, 100]])
    value = run_element(table, {}, start_date=date(2021, 1, 1), steps=365)["value"]
    by_month = {date(2021, 1, 1).fromordinal(date(2021, 1, 1).toordinal() + day).month: v
                for day, v in enumerate(value)}
    assert [round(v) for v in by_month.values()] == [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 100, 100]


@pytest.mark.parametrize("read_with", ["month", "day_of_year"])
def test_a_run_beyond_the_last_year_is_refused(read_with):
    """There are no dates after the year 9999."""
    table, chart, graph = LookupTable("Pattern", read_with=read_with, points=[[1, 1]]), TimeHistoryResult("C"), ModelGraph()
    for element in (table, chart):
        editing.add(graph, element)
    editing.link(graph, table.id, "value", chart.id, "series_1")
    start = date(9999, 12, 30)
    assert SimulationRunner(graph, run_settings(4, 0.5, start)).run().completed_steps == 4
    for settings in (run_settings(5, 0.5, start), run_settings(3_000_000, 1, date(9999, 1, 1))):
        with pytest.raises(SimulationError) as refused:
            SimulationRunner(graph, settings).run()
        (error,) = refused.value.errors
        assert error.message == "'Pattern': The run goes on after the year 9999, where the calendar ends"
        assert error.suggestion == "Use an earlier start date or end time"


@pytest.mark.parametrize("end, dt, start, is_refused", [
    (11, 4, date(9999, 12, 23), False), (11, 4, date(9999, 12, 24), True),      # begins on day 0, 4 and 8
    (365, 30, date(9999, 2, 4), False), (365, 30, date(9999, 2, 5), True),      # the last one on day 330
])
def test_the_last_step_of_a_run_that_is_no_whole_number_of_steps(end, dt, start, is_refused):
    table = LookupTable("Pattern", read_with="month", points=[[1, 1]])
    graph = ModelGraph()
    graph.add_element(table)
    settings = SimulationSettings(0.0, end, dt, "calendar", start)
    assert bool(table.check_run(settings)) == is_refused
    if not is_refused:
        run_graph(graph, settings, [(table, "value")])


def test_a_run_without_steps_is_no_error():
    table = LookupTable("Pattern", points=T, read_with="month")
    assert table.check_run(run_settings(0, 1, date(2020, 1, 1))) == []


def test_a_long_run_without_need_of_a_date_is_not_refused():
    beyond = run_settings(3, 1, date(9999, 12, 30))
    assert LookupTable("Curve", points=T).check_run(beyond) == []
    assert LookupTable("Fill", points=T, read_with="elapsed").check_run(beyond) == []
    assert LookupTable("Pattern", points=T, read_with="month").check_run(run_settings(10 ** 7)) == []


# ── What it is set to ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("parameters, message", [
    (dict(points=[]), "Points must have at least one row"),
    (dict(points=[[1, 2], [3, 4], [1.0, 5]]), "Points, row 3: Read at must not be the same as in row 1"),
    (dict(points=[[5, 3]], outside="extend"), "Points must have at least two rows to continue the line"),
    (dict(points=[[1, 2], ["", 4]]), "Points, row 2: Read at needs a number"),
    (dict(points=[[1, 2], [math.inf, 4]]), "Points, row 2: Read at must be a number"),
    (dict(points=[[1, 2], [13, 4]], read_with="month"), "Points, row 2: Read at must be from 1 to 12"),
    (dict(points=[[0, 2]], read_with="day_of_year"), "Points, row 1: Read at must be from 1 to 366"),
    (dict(points=T, between="cubic"), "Between the points must be one of: Straight line, Previous value"),
])
def test_refused(parameters, message):
    assert messages(**parameters) == [f"'Curve': {message}"]


@pytest.mark.parametrize("parameters", [
    dict(points=T), dict(points=T, outside="extend"), dict(points=[[-5, 0], [400, 1]], read_with="elapsed"),
    dict(points=[[1, 0], [12, 1]], read_with="month"), dict(points=[[1, 0], [366, 1]], read_with="day_of_year"),
])
def test_allowed(parameters):
    assert messages(**parameters) == []


@pytest.mark.parametrize("read_with", ["input", "month", "day_of_year", "elapsed"])
def test_ports(read_with):
    """Only a linked value needs an input."""
    table = LookupTable("Curve", read_with=read_with, units="ML/day")
    assert [(p.name, p.required) for p in table.input_ports.values()] == (
        [("input", True)] if read_with == "input" else [])
    assert [(p.name, p.units) for p in table.output_ports.values()] == [("value", "ML/day")]
    assert LookupTable("Curve").parameters() == dict(
        read_with="input", points=[], between="line", outside="hold", units="-")


def test_another_way_of_reading_removes_the_link():
    feed, table = Constant("Stage", 5), LookupTable("Curve", points=[[1, 10], [9, 90]])
    graph = ModelGraph()
    for element in (feed, table):
        editing.add(graph, element)
    editing.link(graph, feed.id, "value", table.id, "input")
    assert editing.set_parameters(graph, table.id, {"read_with": "month"}) == ["Stage.value → Curve"]
    assert not table.input_ports and not graph.connections
    assert editing.set_parameters(graph, table.id, {"read_with": "input"}) == []
    assert list(table.input_ports) == ["input"] and not graph.connections
    editing.link(graph, feed.id, "value", table.id, "input")


@pytest.mark.parametrize("parameters, text", [
    (dict(points=T), "3 points"), (dict(points=[[1, 1]]), "1 point"), (dict(), "0 points"),
    (dict(points=MONTHS, read_with="month"), "12 points by month"),
    (dict(points=T, read_with="day_of_year"), "3 points by day of year"),
    (dict(points=T, read_with="elapsed"), "3 points by day"),
])
def test_summary(parameters, text):
    assert LookupTable("Curve", **parameters).summary() == text
