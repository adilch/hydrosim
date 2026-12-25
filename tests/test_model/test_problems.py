"""What is wrong with a model, in plain words."""
import copy
import json
import math
import random
import time
from datetime import date

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import (
    CircularDependencyError, Connection, InterpolationType, SimulationError, SimulationSettings,
)
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Lag, LookupTable, Pool, RainGenerator, Reservoir, Routing, Selector,
    Splitter, Sum, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level, Problem, counted, problems_of
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_settings, words_of_a_programmer
from tests.test_engine.test_many_runs import model
from tests.test_model.test_examples import EXAMPLES
from tests.test_model.test_validator import _valid_graph

NOTE, WARNING, ERROR = Level
INF, NAN = math.inf, math.nan


def found(graph, settings=None, level=ERROR):
    """The problems of this level or above, as (text, advice, name of the element)."""
    problems = problems_of(graph, settings or run_settings(10))
    return [(p.text, p.advice, p.element_id and graph.get_element(p.element_id).name)
            for p in problems if p.level >= level]


def texts(graph, settings=None, level=ERROR):
    return [text for text, _, _ in found(graph, settings, level)]


def notes(graph, settings=None):
    """The notes, without those about descriptions."""
    return [p.text for p in problems_of(graph, settings or run_settings(10))
            if p.level == NOTE and "description" not in p.text]


def charted(element, *others):
    """A model with a chart of the first output of an element."""
    return model(element, *others, charts=[f"{element.name}.{editing.main_output(element)}"])


def link_by_hand(graph, source, target, port, output=None):
    """A link that the graph itself refuses, because it makes a loop."""
    source, target = graph.get_element_by_name(source), graph.get_element_by_name(target)
    link = Connection("", source.id, output or editing.main_output(source), target.id, port)
    graph._connections[link.id] = link
    graph._nx_graph.add_edge(source.id, target.id)


def ring(*names):
    """Formulas of which each uses the one before, and the first one the last."""
    graph = ModelGraph()
    for name, before in zip(names, (names[-1], *names)):
        graph.add_element(Expression(name, before))
    for name, before in zip(names, (names[-1], *names)):
        link_by_hand(graph, before, name, before)
    return graph


# ── No problems ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_the_examples_have_no_problems(path):
    graph, settings, _ = ModelSerialiser.load(path)
    assert counted(problems_of(graph, settings)) == 0


def test_a_right_model_has_no_problems():
    graph, *_ = _valid_graph()
    assert problems_of(graph, run_settings(10)) == []


def test_an_empty_model_has_no_problems():
    """Also with settings that cannot be used: there is nothing to run yet."""
    assert problems_of(ModelGraph(), run_settings(10)) == []
    assert problems_of(ModelGraph(), run_settings(0)) == []


def test_what_counts():
    problems = [Problem(level, "Something") for level in (ERROR, NOTE, WARNING, NOTE)]
    assert counted(problems) == 2 and counted(problems[1:2]) == counted([]) == 0
    assert NOTE < WARNING < ERROR and (problems[0].advice, problems[0].element_id) == ("", None)


# ── What stops a run ──────────────────────────────────────────────────────────

def test_a_missing_link_is_said_in_plain_words():
    """(The inflow of a Water Store may stay open. A Splitter needs one.)"""
    graph = charted(Splitter("Dam", outlets=[["Town", 1.0]]))
    assert found(graph) == [("'Dam' has nothing linked to its input 'inflow'", "Link an output to this input", "Dam")]


FINISH = 'The formula is not finished: something is missing after "("'
BY_LAG = "Put a Lag between them to break the loop"


@pytest.mark.parametrize("element, text", [
    (Constant("X", INF), "'X': Value must be a number"),
    (Constant("X", NAN), "'X': Value must be a number"),
    (Constant("X", 10 ** 400), "'X': Value must be a number"),
    (Expression("X", " "), "'X': Formula is empty"),
    (Expression("X", "2 * ("), f"'X': {FINISH}"),
    (TimeSeries("X"), "'X': Time series must have at least one row"),
    (TimeSeries("X", data=[[0, 1], [2, 1], [2, 3]]), "'X': Time values must be strictly increasing (row 3)"),
    (TimeSeries("X", data=[[0, 1], [INF, 1], [2, 3]]), "'X': Row 2 must have a number for its time and for its value"),
    (TimeSeries("X", data=[[0, NAN], [1, 1]]), "'X': Row 1 must have a number for its time and for its value"),
    (TimeSeries("X", data=[[0, 0], [1, 10 ** 400]]), "'X': Row 2 must have a number for its time and for its value"),
    (WaterStore("X", 5, lower_bound=NAN), "'X': Lower bound must be a number"),
    (WaterStore("X", 5, lower_bound=-INF, upper_bound=9), "'X': Lower bound must be a number"),
    (WaterStore("X", 5, upper_bound=INF), "'X': Upper bound must be a number"),
    (WaterStore("X", NAN, upper_bound=9), "'X': Initial storage must be a number"),
    (WaterStore("X", 5, 10, 10), "'X': Upper bound (10) must be greater than lower bound (10)"),
    (WaterStore("X", 50, 0, 20.5), "'X': Initial storage (50) must be from 0 to 20.5"),
    (WaterStore("X", 5, 10), "'X': Initial storage (5) must be 10 or more"),
    (Reservoir("X", NAN), "'X': Initial volume must be a number"),
    (Reservoir("X", 5, min_volume=NAN, max_volume=9), "'X': Minimum volume must be a number"),
    (Reservoir("X", 5, max_volume=INF), "'X': Maximum volume must be a number"),
    (Reservoir("X", 5, 10, 8), "'X': Maximum volume (8) must be greater than minimum volume (10)"),
    (Reservoir("X", 50, 0, 20), "'X': Initial volume (50) must be from 0 to 20"),
    (Reservoir("X", 5, 10), "'X': Initial volume (5) must be 10 or more"),
    (Reservoir("X", 5, bathymetry=[[1, 1], [1, 2]]), "'X': Elevations must be strictly increasing"),
    (Reservoir("X", 5, bathymetry=[[1, 2], [2, 1]]), "'X': Volumes must be non-decreasing with elevation"),
    (Selector("X", otherwise=""), "'X': Otherwise: Formula is empty"),
], ids=lambda value: value if isinstance(value, str) else "")
def test_a_value_that_cannot_be_used(element, text):
    """One text for each. Without a link to the element it is a note, and says the same."""
    assert found(charted(element)) == [(text, "", "X")]
    alone = model(element)
    assert counted(problems_of(alone, run_settings(10))) == 0
    assert notes(alone)[0] == (
        f"'X' is not linked and is left out. It also needs attention: {text.removeprefix(chr(39) + 'X' + chr(39) + ': ')}")


def test_a_chart_with_its_axis_upside_down():
    graph = charted(Constant("Rain", 1.0))
    chart = graph.get_element_by_name("Chart_0")
    chart.y_min, chart.y_max = 150.0, 100
    assert found(graph) == [("'Chart_0': Y-axis minimum (150) must be less than maximum (100)", "", "Chart_0")]


@pytest.mark.parametrize("formula, text, advice", [
    ("Dma * 2", "The formula uses 'Dma', but no element has that name", "Did you mean 'Dam'?"),
    ("Dma + dma + Dma.storage", "The formula uses 'Dma', but no element has that name", "Did you mean 'Dam'?"),
    ("Evaporation", "The formula uses 'Evaporation', but no element has that name",
     "Correct the name, or add an element with this name"),
    # It never proposes the element itself, a chart, or a name that no formula can use
    ("Losse", "The formula uses 'Losse', but no element has that name",
     "Correct the name, or add an element with this name"),
    ("Chart_1", "The formula uses 'Chart_1', but no element has that name",
     "Correct the name, or add an element with this name"),
    ("Dam.spill", "The formula uses 'Dam.spill', but 'Dam' has no output 'spill'",
     "Use one of its outputs: 'storage', 'overflow', 'deficit'"),
    ("Chart_0", "The formula uses 'Chart_0', but 'Chart_0' has no output", "Use an element that has one"),
    ("Losses + 1", "The formula uses 'Losses' itself",
     "For its value in the step before, link it to a Lag and use the Lag in the formula"),
    ("losses.value + LOSSES", "The formula uses 'Losses' itself",
     "For its value in the step before, link it to a Lag and use the Lag in the formula"),
])
def test_a_name_in_a_formula_that_cannot_be_used(formula, text, advice):
    """One problem for one cause: nothing is said of the input, which has no link then."""
    graph = charted(Expression("Losses", "1"), WaterStore("Dam"))
    graph.add_element(Constant("Los se", 1.0))
    graph.get_element_by_name("Losses").set_formula(formula)
    assert found(graph) == [(f"'Losses': {text}", advice, "Losses")]


def test_a_formula_that_only_lacks_the_link():
    graph = charted(Expression("Losses", "dam + Dam.overflow"), WaterStore("Dam"), Constant("Flow", 1.0))
    editing.link(graph, graph.get_element_by_name("Flow").id, "value", graph.get_element_by_name("Dam").id, "inflow")
    assert texts(graph) == []
    editing.delete(graph, [], [c.id for c in graph.get_connections_from(graph.get_element_by_name("Dam").id)])
    assert found(graph) == [
        ("'Losses': The formula uses 'dam', but the link is missing",
         "Draw a link from the output 'storage' of 'Dam' to the input 'dam' of 'Losses'", "Losses"),
        ("'Losses': The formula uses 'Dam.overflow', but the link is missing",
         "Draw a link from the output 'overflow' of 'Dam' to the input 'Dam.overflow' of 'Losses'", "Losses")]


def test_an_element_that_only_lacks_the_link_of_a_formula_is_told_once():
    """The error tells of it. A note would tell of the same link, unless more is wrong."""
    graph = charted(Expression("Losses", "Rain"), Constant("Rain", 1.0))
    editing.delete(graph, [], [c.id for c in graph.get_connections_from(graph.get_element_by_name("Rain").id)])
    assert texts(graph) == ["'Losses': The formula uses 'Rain', but the link is missing"] and notes(graph) == []
    graph.get_element_by_name("Rain").value = INF
    assert len(texts(graph)) == 1
    assert notes(graph) == ["'Rain' is not linked and is left out. It also needs attention: Value must be a number"]


def test_a_selector_has_several_formulas():
    graph = charted(Selector("Pick", cases=[["Dma > 1", "Dma"], ["Dam > 1", "2"]], otherwise="dma"), WaterStore("Dam"))
    assert found(graph) == [
        ("'Pick': A formula uses 'Dma', but no element has that name", "Did you mean 'Dam'?", "Pick")]


@pytest.mark.parametrize("formula", ["Foo(3)", "Foo (3) + 1", "Dam(3)", "2 * Dam (1, 2)"])
def test_a_name_that_is_used_as_a_function(formula):
    """What is wrong is the formula. The name in it is no element, so it needs no link."""
    graph = charted(Expression("Losses", "1"), WaterStore("Dam"))
    graph.get_element_by_name("Losses").set_formula(formula)
    (text,) = texts(graph)
    assert "is not a function" in text


def test_an_unknown_name_beside_a_wrong_formula():
    """Two causes are two problems."""
    graph = charted(Expression("Losses", "Foo(3) + Dma"), WaterStore("Dam"))
    assert len(texts(graph)) == 2 and "'Dma'" in texts(graph)[1]


def test_an_unknown_name_with_a_link_is_still_refused():
    """A file can have such a link."""
    graph = charted(Expression("Losses", "Dma * 2"), Constant("Dam", 1.0))
    editing.link(graph, graph.get_element_by_name("Dam").id, "value", graph.get_element_by_name("Losses").id, "Dma")
    assert found(graph) == [
        ("'Losses': The formula uses 'Dma', but no element has that name", "Did you mean 'Dam'?", "Losses")]


@pytest.mark.parametrize("name", ["Dam.spill", "Dam"])
def test_a_link_that_reads_another_output_still_runs(name):
    graph = charted(Expression("Losses", f"{name} * 2"), WaterStore("Dam"))
    losses, dam = (graph.get_element_by_name(name) for name in ("Losses", "Dam"))
    editing.delete(graph, [], [c.id for c in graph.get_connections_to(losses.id)])
    editing.link(graph, dam.id, "deficit", losses.id, name)
    assert counted(problems_of(graph, run_settings(3))) == 0
    assert SimulationRunner(graph, run_settings(3)).run().is_complete


@pytest.mark.parametrize("settings, text, advice", [
    (dict(runs=0), "The number of runs must be a whole number from 1 to 1,000", "Change it in Run > Settings"),
    (dict(seed=-1), "The random seed must be a whole number from 0 to 999,999,999", "Change it in Run > Settings"),
    (dict(end_time=1e9), "The run settings give too many steps. With 1 charted output at most 50,000,000 are possible",
     "Enter an earlier end time or a longer timestep"),
    (dict(end_time=1e7, runs=1000), "1,000 runs of 10,000,000 steps with 1 charted output give 10,000,000,000 values, "
     "and at most 50,000,000 can be kept", "Make at most 5 runs, or use a longer timestep or fewer outputs in charts"),
    *((dict(end_time=end), "The run settings give no timestep",
       "Enter a later end time or a smaller timestep in Run > Settings") for end in (0.0, 0.4, -5.0)),
    (dict(dt=INF), "The run settings give no timestep",
     "Enter a later end time or a smaller timestep in Run > Settings"),
])
def test_run_settings_that_cannot_be_used(settings, text, advice):
    settings = SimulationSettings(**dict(start_time=0.0, end_time=10.0, dt=1.0, time_mode="elapsed",
                                         start_date=None) | settings)
    assert found(charted(RainGenerator("Rain")), settings, WARNING) == [(text, advice, None)]


def test_what_a_run_with_these_settings_cannot_do():
    """As the elements say it."""
    graph = charted(LookupTable("Pan", points=[[1, 1], [12, 2]], read_with="month"))
    assert found(graph, SimulationSettings(0.0, 4e6, 1.0, "calendar", date(2020, 1, 1))) == [
        ("'Pan': The run goes on after the year 9999, where the calendar ends",
         "Use an earlier start date or end time", "Pan")]
    graph = model(Constant("Flow", 1.0), Routing("Reach", method="muskingum", days=1.0, x=0.2),
                  links=["Flow.value > Reach.inflow"])
    (text, advice, name), = found(graph, run_settings(3, 10.0))
    assert text.startswith("'Reach': With a travel time of 1 day and a weight X of 0.2, Muskingum needs a time step ")
    assert advice.startswith("Use a time step of ") and name == "Reach"


# ── Loops ─────────────────────────────────────────────────────────────────────

def test_many_loops_are_found_quickly():
    """12 formulas that each use all others have some 100 million loops."""
    names, graph = [f"F{i}" for i in range(12)], ModelGraph()
    for name in names:
        graph.add_element(Expression(name, " + ".join(other for other in names if other != name)))
    for name in names:
        for other in names:
            if other != name:
                link_by_hand(graph, other, name, other)
    start  = time.perf_counter()
    errors = [p for p in problems_of(graph, run_settings(10)) if p.level == ERROR]
    with pytest.raises(CircularDependencyError) as refused:
        graph.get_execution_order()
    with pytest.raises(SimulationError):
        SimulationRunner(graph, run_settings(10)).run()
    seconds = time.perf_counter() - start
    assert seconds < 1 and len(errors) == 1 and "F0" in errors[0].text
    assert found(graph) == [("'F0' → 'F1' → 'F0' is a loop, so none of them can be calculated first", BY_LAG, "F0")]
    assert refused.value.cycles == [[graph.get_element_by_name(name).id for name in ("F0", "F1")]]


def test_formulas_that_use_each_other_without_a_link():
    """No window and no file can make the last link of a loop. It is the loop that is told, not each open input."""
    names = [f"F{i}" for i in range(12)]
    data = ModelSerialiser.to_dict(charted(*(Expression(name, "1") for name in names)), run_settings(10))
    for element in data["elements"][:12]:
        element["parameters"]["formula"] = " + ".join(name for name in names if name != element["name"])
    graph, settings, _ = ModelSerialiser.from_dict(data)
    assert found(graph) == [("'F0' → 'F1' → 'F0' is a loop, so none of them can be calculated first", BY_LAG, "F0")]
    assert notes(graph) == []


def test_each_group_has_one_loop():
    """C and D are two loops with B, and E and F are one apart. What only follows a loop is in none."""
    graph = ring("B", "C")
    for name, uses in (("D", "B"), ("After", "D"), ("F", "E"), ("E", "F")):
        graph.add_element(Expression(name, uses))
    graph.get_element_by_name("B").set_formula("C + D")
    for source, target in ("DB", "BD", "EF", "FE", ("D", "After")):
        link_by_hand(graph, source, target, source)
    assert found(graph) == [
        ("'B' → 'C' → 'B' is a loop, so none of them can be calculated first", BY_LAG, "B"),
        ("'F' → 'E' → 'F' is a loop, so none of them can be calculated first", BY_LAG, "F")]


def test_the_shortest_loop_is_told_whatever_the_order_of_the_links():
    """A → B → C → D → A, and also C → B. It begins with the first of its own elements."""
    pairs = ["AB", "BC", "CD", "DA", "CB"]
    said = set()
    for number in range(20):
        random.Random(number).shuffle(pairs)
        graph = ModelGraph()
        for name, formula in zip("ABCD", ("D", "A + C", "B", "C")):
            graph.add_element(Expression(name, formula))
        for source, target in pairs:
            link_by_hand(graph, source, target, source)
        said.add(tuple(found(graph)))
    assert said == {(("'B' → 'C' → 'B' is a loop, so none of them can be calculated first", BY_LAG, "B"),)}


def test_a_long_loop_is_shortened():
    graph = ring(*(f"F{i}" for i in range(300)))
    assert found(graph) == [(
        "'F0' → 'F1' → 'F2' → 'F3' → … → 'F298' → 'F299' → 'F0' is a loop of 300 elements, "
        "so none of them can be calculated first", BY_LAG, "F0")]


def test_a_level_or_a_lag_makes_no_loop():
    """Only the link is missing then."""
    graph = charted(Expression("Pump", "1"), WaterStore("Tank"), Lag("Late"))
    pump = graph.get_element_by_name("Pump")
    for name, port in (("Tank", "inflow"), ("Late", "input")):
        editing.link(graph, pump.id, "value", graph.get_element_by_name(name).id, port)
    pump.set_formula("Tank + Late")
    assert texts(graph) == ["'Pump': The formula uses 'Tank', but the link is missing",
                            "'Pump': The formula uses 'Late', but the link is missing"]


# ── What does not stop a run ──────────────────────────────────────────────────

@pytest.mark.parametrize("output, target, text", [
    ("mm/day", "ML", "Units do not match: 'Rain.value' is in mm/day, and 'Dam.inflow' is in ML/day"),
    ("", "ML", "Units do not match: 'Rain.value' has no units, and 'Dam.inflow' is in ML/day"),
    ("mm/day", "", "Units do not match: 'Rain.value' is in mm/day, and 'Dam.inflow' has no units"),
])
def test_units_that_do_not_match(output, target, text):
    graph = model(Constant("Rain", 1.0, units=output), WaterStore("Dam", units=target),
                  links=["Rain.value > Dam.inflow"], charts=["Dam.storage"])
    assert found(graph, level=WARNING) == [(text, "Check the numbers and the units, as nothing is converted", "Dam")]


@pytest.mark.parametrize("data_end, settings, text, advice", [
    (300, run_settings(365), "The data of 'Rain' end on day 300, and the run goes on to day 365 with the last value",
     "Add rows up to day 364, or enter an earlier end time in Run > Settings"),
    (363, run_settings(365), "The data of 'Rain' end on day 363, and the run goes on to day 365 with the last value",
     "Add rows up to day 364, or enter an earlier end time in Run > Settings"),
    (364, run_settings(365), None, None),           # the last step begins with the last row
    (400, run_settings(365), None, None),
    (356, SimulationSettings(0, 365, 7, "elapsed", None),
     "The data of 'Rain' end on day 356, and the run goes on to day 364 with the last value",
     "Add rows up to day 357, or enter an earlier end time in Run > Settings"),
    (1.142857, SimulationSettings(0, 9 / 7, 1 / 7, "elapsed", None), None, None),       # with six decimals, as exported
])
@pytest.mark.parametrize("interpolation", InterpolationType)
def test_a_time_series_that_is_too_short(data_end, settings, text, advice, interpolation):
    graph = charted(TimeSeries("Rain", data=[[0, 1], [data_end, 2]], interpolation=interpolation))
    assert found(graph, settings, WARNING) == ([] if text is None else [(text, advice, "Rain")])


def test_a_time_series_with_wrong_rows_is_not_too_short_as_well():
    graph = charted(TimeSeries("Rain", data=[[0, 1], [400, 2], [30, 4]]))
    assert texts(graph, run_settings(365), WARNING) == ["'Rain': Time values must be strictly increasing (row 3)"]


def test_a_flow_that_a_loop_delays():
    """Told once for each element that receives it."""
    graph = model(WaterStore("A"), WaterStore("B"), links=["A.overflow > B.inflow", "B.overflow > A.inflow"],
                  charts=["A.storage"])
    advice = "Use a shorter timestep if this delay matters"
    assert found(graph, level=WARNING) == [
        ("'B.overflow' → 'A' is part of a loop, so it arrives one timestep late", advice, "A"),
        ("'A.overflow' → 'B' is part of a loop, so it arrives one timestep late", advice, "B")]
    graph = model(Pool("P"), Sum("S"), links=["P.overflow > S.in_1", "P.overflow > S.in_2", "S.total > P.inflow_1"],
                  charts=["P.storage"])
    assert found(graph, level=WARNING) == [
        ("'P.overflow' → 'S' is part of a loop, so it arrives one timestep late", advice, "S")]


APART = "so that formulas and results can tell them apart"


@pytest.mark.parametrize("names, expected", [
    (["Snow", "Ice"], []),
    (["Snow", "snow", "SNOW"], [("3 elements have the name 'Snow'", f"Give each a name of its own, {APART}", 1)]),
    (["Snow", ""], [("An element has no name", "Give it one, so that formulas and results can name it", 1)]),
    (["", "Snow", " "], [("2 elements have no name", "Give each one, so that formulas and results can name it", 0)]),
    (["Snow", "max"], [("'max' needs another name",
                        "Name 'max' has its own meaning in formulas and cannot be used", 1)]),
    (["my dam", "Snow"], [("'my dam' needs another name", "Name must start with a letter/underscore and contain "
                           "only letters, digits, underscores", 0)]),
])
def test_names(names, expected):
    """The second of two elements with the same name can be shown, and so it is the one to change."""
    graph, *_ = _valid_graph()
    new = [Constant(name, 1.0) for name in names]
    for element in new:
        graph.add_element(element)
    problems = [p for p in problems_of(graph, run_settings(10)) if p.level > NOTE]
    assert [(p.text, p.advice, p.element_id) for p in problems] == [
        (text, advice, new[at].id) for text, advice, at in expected]
    assert {p.level for p in problems} <= {WARNING}


# ── Notes ─────────────────────────────────────────────────────────────────────

def test_notes():
    graph = model(Constant("Rain", 1.0), WaterStore("Dam"), Constant("Spare", 2.0), TimeHistoryResult("Plot"),
                  links=["Rain.value > Dam.inflow"])
    graph.get_element_by_name("Dam").description = "Behind the weir"
    left_out, no_words = "Link it, or delete it if it is not needed", "Write what it stands for, for others who read the model"
    assert found(graph, level=NOTE) == [
        ("'Rain' has no description", no_words, "Rain"),
        ("'Spare' is not linked and is left out", left_out, "Spare"),
        ("'Spare' has no description", no_words, "Spare"),
        ("'Plot' is not linked and is left out", left_out, "Plot"),
        ("'Plot' has no description", no_words, "Plot"),
        ("No output is linked to a Time History, so there will be nothing to show",
         "Link the outputs that you want to see to one", None)]
    assert counted(problems_of(graph, run_settings(10))) == 0


@pytest.mark.parametrize("formula, reason", [
    ("Dma * 2", ". It also needs attention: The formula uses 'Dma', but no element has that name"),
    ("Dam.spill", ". It also needs attention: The formula uses 'Dam.spill', but 'Dam' has no output 'spill'"),
    ("X + 1", ". It also needs attention: The formula uses 'X' itself"),
    ("Dam * 2", ""), ("Y", ""),         # they lack a link, and nothing else
])
def test_what_is_wrong_with_a_formula_that_is_not_linked(formula, reason):
    graph = charted(WaterStore("Dam"))
    graph.add_element(Expression("X", formula))
    graph.add_element(Expression("Y", "X"))
    problems = [p for p in problems_of(graph, run_settings(10)) if "description" not in p.text]
    assert [(p.level, p.text) for p in problems] == [
        (NOTE, f"'X' is not linked and is left out{reason}"), (NOTE, "'Y' is not linked and is left out")]


# ── All together ──────────────────────────────────────────────────────────────

def test_the_order_of_the_problems():
    """Errors first, then by element. Those without an element are the last of their kind."""
    graph = ModelGraph()
    for element in (Constant("Rain", INF, units="mm"), Splitter("Weir", outlets=[["Town", 1.0]]), Constant("weir", 1.0),
                    Expression("X", "Dma"), WaterStore("Dam", 5, 10), TimeHistoryResult("Chart")):
        graph.add_element(element)
    ids = {element.name: element.id for element in graph.elements.values()}
    for source, output, target, port in (("X", "value", "Dam", "inflow"), ("Rain", "value", "Dam", "outflow"),
                                         ("Weir", "Town", "Chart", "series_1")):
        editing.link(graph, ids[source], output, ids[target], port)
    settings = SimulationSettings(0.0, 10.0, 1.0, "elapsed", None, runs=0, seed=-1)
    problems = problems_of(graph, settings)
    place = {element_id: n for n, element_id in enumerate(graph.elements)} | {None: 99}
    assert [(-p.level, place[p.element_id]) for p in problems] == sorted(
        (-p.level, place[p.element_id]) for p in problems)
    assert [p.element_id for p in problems if p.level == ERROR] == [
        ids["Rain"], ids["Weir"], ids["X"], ids["Dam"], None, None]
    assert [p.element_id for p in problems if p.level == WARNING] == [ids["weir"], ids["Dam"]]


def test_the_errors_are_those_of_the_model_check():
    graph = charted(Expression("Losses", "Dma"), Constant("Rain", INF))
    validator, settings = ModelValidator(graph), run_settings(10)
    assert [(p.text, p.advice) for p in problems_of(graph, settings) if p.level == ERROR] == [
        (e.message, e.suggestion) for e in validator.validate_all(settings)]
    with pytest.raises(SimulationError) as refused:
        SimulationRunner(graph, settings).run()
    assert refused.value.errors == validator.validate_all(settings)


# ── Files that were made by hand ──────────────────────────────────────────────

STRANGE = [None, NAN, INF, -INF, 10 ** 400, -10 ** 400, 0, -1, 1e308, True, "", " ", "abc", "a b", "Dam", "Dam.x", "max",
           "__a", "ä", "\n", [], {}, [[]], [[1]], [[1, 2]], [[2, 1], [1, 2]], [[NAN, 1], [1, INF]], [["", 1]],
           [[10 ** 400, 1]], [["1", "Dam +"]], "Dam(", "Dam(3)", "X.y + X", "1" * 300, "(" * 300]


def opened(data):
    """The model in a file, or None if it cannot be opened."""
    try:
        return ModelSerialiser.from_dict(json.loads(json.dumps(data)), [])
    except Exception:
        return None


def file_of(element, settings=None):
    """A file with an element that has a link, and the same one without."""
    graph = model(Constant("Rain", 1.0), WaterStore("Dam"), element, TimeHistoryResult("Plot"))
    output, inputs = editing.main_output(element), element.input_ports
    if output:
        editing.link(graph, element.id, output, graph.get_element_by_name("Plot").id, "series_1")
    else:
        editing.link(graph, graph.get_element_by_name("Rain").id, "value", element.id, next(iter(inputs)))
    data = ModelSerialiser.to_dict(graph, settings or run_settings(10))
    alone = copy.deepcopy(next(e for e in data["elements"] if e["id"] == element.id))
    data["elements"].append(alone | {"id": "alone", "name": "Alone"})
    return data


def assert_can_be_checked(data):
    """The check answers, in plain words, and leaves the model as it was."""
    model_and_settings = opened(data)
    if model_and_settings is None:
        return False
    graph, settings, _ = model_and_settings
    before   = repr([vars(element) for element in graph.elements.values()]), repr(graph.connections), repr(settings)
    problems = problems_of(graph, settings)
    assert problems == problems_of(graph, settings)
    assert (repr([vars(element) for element in graph.elements.values()]), repr(graph.connections),
            repr(settings)) == before
    assert all(p.element_id is None or p.element_id in graph.elements for p in problems)
    # Units, and what the parser shows of a formula, can be anything
    assert not [p for p in problems if words_of_a_programmer(p.text.split(" is in ")[0])]
    return True


@pytest.mark.parametrize("name", ELEMENT_TYPES)
def test_no_value_in_a_file_stops_the_check(name):
    """Each value of each element in turn, and the name and the description."""
    data = file_of(ELEMENT_TYPES[name]("X"))
    number = next(n for n, element in enumerate(data["elements"]) if element["name"] == "X")
    checked = 0
    for place in ("name", "description", *data["elements"][number]["parameters"]):
        for value in STRANGE:
            changed = copy.deepcopy(data)
            for element in (changed["elements"][number], changed["elements"][-1]):
                holder = element if place in ("name", "description") else element["parameters"]
                holder[place] = value
            checked += assert_can_be_checked(changed)
    assert checked > 10


@pytest.mark.parametrize("key", ["start_time", "end_time", "dt", "start_date"])
def test_no_run_settings_in_a_file_stop_the_check(key):
    elements = [RainGenerator("X"), Routing("X", method="muskingum"), TimeSeries("X", data=[[0, 1], [3, 2]]),
                LookupTable("X", read_with="month"), LookupTable("X", read_with="elapsed")]
    checked = 0
    for element in elements:
        data = file_of(element, SimulationSettings(0.0, 10.0, 1.0, "calendar", date(2020, 1, 1)))
        for value in (*STRANGE[:9], 0.4, 1e-9, 1e-320, 1e18, 1e300, "9999-12-31", "0001-01-01"):
            for other in (5.0, 0.0556):
                changed = copy.deepcopy(data)
                changed["simulation_settings"] |= {"start_time": other, key: value}
                checked += assert_can_be_checked(changed)
    assert checked > 20


def test_series_without_rows_and_formulas_that_cannot_be_read():
    """All at once, with names that are empty and settings that make no steps."""
    graph = ModelGraph()
    for element in (Expression("", ") + ("), TimeSeries(""), Selector(" ", cases=[["", ""]]), Constant("", NAN)):
        graph.add_element(element)
    chart = TimeHistoryResult("")
    graph.add_element(chart)
    for number, element in enumerate(list(graph.elements.values())[:4], 1):
        editing.link(graph, element.id, "value", chart.id, f"series_{number}")
    problems = problems_of(graph, run_settings(0))
    assert [p.level for p in problems].count(ERROR) == 5
    assert problems[4] == Problem(ERROR, "The run settings give no timestep",
                                  "Enter a later end time or a smaller timestep in Run > Settings")
