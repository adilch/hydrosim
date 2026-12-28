"""What is wrong with a model, in plain words."""
import copy
import json
import math
import random
import re
import time
from dataclasses import replace
from datetime import date, timedelta

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import (
    WARN_FEEDBACK_DELAY, CircularDependencyError, Connection, InterpolationType, SimulationError, SimulationSettings,
)
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Lag, LookupTable, Pool, RainGenerator, RandomValue, Reservoir, Routing, Selector,
    Splitter, Sum, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level, Problem, counted, element_named_in, problems_of
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_settings, series_of, set_formula, words_of_a_programmer
from tests.test_engine.test_many_runs import feed, many, model
from tests.test_engine.test_water_balance import Tank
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
BY_LAG = ("Put a Lag between them to break the loop. If the element after the Lag has a formula, "
          "use the Lag in the formula")
DMA    = "Did you mean 'Dam'? If not, add an element with the name 'Dma'"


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
    ("Dma * 2", "The formula uses 'Dma', but no element has that name", DMA),
    ("Dma + dma + Dma.storage", "The formula uses 'Dma', but no element has that name", DMA),
    ("Evaporation", "The formula uses 'Evaporation', but no element has that name",
     "Correct the name, or add an element with this name"),
    # It never proposes the element itself, a chart, or a name that no formula can use
    ("Losse", "The formula uses 'Losse', but no element has that name",
     "Correct the name, or add an element with this name"),
    ("Chart_1", "The formula uses 'Chart_1', but no element has that name",
     "Correct the name, or add an element with this name"),
    ("Dam.spill", "The formula uses 'Dam.spill', but 'Dam' has no output 'spill'",
     "Use one of the outputs of 'Dam': 'storage', 'overflow', 'deficit'"),
    ("Chart_0", "The formula uses 'Chart_0', but 'Chart_0' has no output", "Use an element that has an output"),
    ("Losses + 1", "The formula uses 'Losses' itself",
     "For its value in the step before, link it to a Lag with a delay of 1 day and use the Lag in the formula"),
    ("losses.value + LOSSES", "The formula uses 'Losses' itself",
     "For its value in the step before, link it to a Lag with a delay of 1 day and use the Lag in the formula"),
])
def test_a_name_in_a_formula_that_cannot_be_used(formula, text, advice):
    """One problem for one cause: nothing is said of the input, which has no link then."""
    graph = charted(Expression("Losses", "1"), WaterStore("Dam"))
    graph.add_element(Constant("Los se", 1.0))
    graph.get_element_by_name("Losses").set_formula(formula)
    assert found(graph) == [(f"'Losses': {text}", advice, "Losses")]


def test_a_name_that_is_gone_is_not_only_a_misspelt_one():
    """The user deleted Inflow. To use Outflow in its place would make a wrong model."""
    graph = charted(Expression("Losses", "Inflow * 2"), Constant("Inflow", 1.0), Constant("Outflow", 1.0))
    editing.delete(graph, [graph.get_element_by_name("Inflow").id])
    assert found(graph) == [("'Losses': The formula uses 'Inflow', but no element has that name",
                             "Did you mean 'Outflow'? If not, add an element with the name 'Inflow'", "Losses")]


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
        ("'Pick': A formula uses 'Dma', but no element has that name", DMA, "Pick")]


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
        ("'Losses': The formula uses 'Dma', but no element has that name", DMA, "Losses")]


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
        "'F0' → 'F1' → 'F2' → … → 'F299' → 'F0' is a loop of 300 elements, "
        "so none of them can be calculated first", BY_LAG, "F0")]


@pytest.mark.parametrize("names, loop", [
    ("ABCDE", "'A' → 'B' → 'C' → 'D' → 'E' → 'A' is a loop"),
    ("ABCDEF", "'A' → 'B' → 'C' → … → 'F' → 'A' is a loop of 6 elements"),
])
def test_a_loop_is_shown_with_at_most_5_elements(names, loop):
    assert texts(ring(*names)) == [f"{loop}, so none of them can be calculated first"]


def test_the_lag_of_the_advice_breaks_the_loop():
    """Only if the formula uses it. The names of the Lag and of what it delays are both in the model."""
    graph = charted(Expression("X", "Y + 1"), Expression("Y", "1"))
    ids = {element.name: element.id for element in graph.elements.values()}
    graph.get_element_by_name("Y").set_formula("X * 2")
    (loop,) = found(graph)
    assert loop == ("'X' → 'Y' → 'X' is a loop, so none of them can be calculated first", BY_LAG, "X")
    late = Lag("Late")
    editing.add(graph, late)
    editing.link(graph, ids["X"], "value", late.id, "input")
    assert found(graph) == [loop]
    set_formula(graph, ids["Y"], "Late * 2")
    assert counted(problems_of(graph, run_settings(5))) == 0


def test_the_lag_of_the_advice_also_breaks_a_loop_without_formulas():
    graph = model(Sum("S"), Splitter("Weir", outlets=[["Town", 1.0]]), charts=["S.total"])
    link_by_hand(graph, "S", "Weir", "inflow")
    link_by_hand(graph, "Weir", "S", "in_1", "Town")
    assert found(graph) == [("'S' → 'Weir' → 'S' is a loop, so none of them can be calculated first", BY_LAG, "S")]
    graph = model(Sum("S"), Splitter("Weir", outlets=[["Town", 1.0]]), Lag("Late"), charts=["S.total"],
                  links=["S.total > Late.input", "Late.value > Weir.inflow", "Weir.Town > S.in_1"])
    assert counted(problems_of(graph, run_settings(5))) == 0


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


def every(distance, last, first=0.0, decimals=6):
    """Rows at these distances, with times as they are typed or exported. The last one is at `last`."""
    count = round((last - first) / distance)
    return [[round(last - n * distance, decimals), n % 3] for n in range(count, -1, -1)]


def too_short(rows, settings, interpolation=InterpolationType.STEP):
    """(the day that the data end on, the day that the run goes on to, the day up to which rows are needed) or None."""
    warnings = found(charted(TimeSeries("Rain", data=rows, interpolation=interpolation)), settings, WARNING)
    if not warnings:
        return None
    ((text, advice, name),) = warnings
    said = re.fullmatch("The data of 'Rain' end on day (.+), and the run goes on to day (.+) with the last value", text)
    needed = re.fullmatch("Add rows up to day (.+), or enter an earlier end time in Run > Settings", advice)
    assert name == "Rain"
    return (*said.groups(), needed[1])


@pytest.mark.parametrize("data_end, settings, expected", [
    (300, run_settings(365), ("300", "365", "364")),
    (363, run_settings(365), ("363", "365", "364")),
    (364, run_settings(365), None),             # the last step begins with the last row
    (400, run_settings(365), None),
    (356, SimulationSettings(0, 365, 7, "elapsed", None), ("356", "364", "357")),
    (357, SimulationSettings(0, 365, 7, "elapsed", None), None),
])
@pytest.mark.parametrize("interpolation", InterpolationType)
def test_daily_data_that_are_too_short(data_end, settings, expected, interpolation):
    assert too_short(every(1, data_end), settings, interpolation) == expected


@pytest.mark.parametrize("dt", [1 / 4, 1 / 24, 1 / 96, 1 / 1440])
def test_with_step_the_last_row_holds_for_its_whole_day(dt):
    """And so daily data are complete with the last day, however short the steps are."""
    settings = SimulationSettings(0, 365, dt, "elapsed", None)
    assert too_short(every(1, 364), settings) is None
    assert too_short(every(1, 363), settings) == ("363", "365", "364")
    assert too_short(every(1, 300), settings) == ("300", "365", "364")


@pytest.mark.parametrize("decimals", [4, 6, 12])
@pytest.mark.parametrize("dt", [1 / 24, 1 / 96])
def test_hourly_data(decimals, dt):
    """Rounded times add up to the same limit."""
    settings = SimulationSettings(0, 40, dt, "elapsed", None)
    hour = 1 / 24
    assert too_short(every(hour, 40 - hour, decimals=decimals), settings) is None
    lacks_one = too_short(every(hour, 40 - 2 * hour, decimals=decimals), settings)
    assert lacks_one[1:] == ("40", "39.95833333")
    # The last row that is needed is not found by adding up a month of rounded hours
    lacks_720 = too_short(every(hour, 10 - hour, decimals=decimals), settings)
    assert lacks_720[1:] == ("40", "39.95833333")


def dates(months):
    """The first days of every so many months from 2015 to 2030, and the day after them."""
    return [date(2015 + n // 12, n % 12 + 1, 1) for n in range(0, 16 * 12, months)] + [date(2031, 1, 1)]


@pytest.mark.parametrize("months", [1, 3, 12])
def test_months_quarters_and_years_are_not_equally_long(months):
    """The run ends with the last month. Whichever that is, its row is enough, and without it the data are too short."""
    days, cases = [(day - date(2015, 1, 1)).days for day in dates(months)], 0
    for count in range(5, len(days)):
        rows, end = [[day, 1.0] for day in days[:count]], days[count]
        assert too_short(rows, run_settings(end)) is None, count
        ends_on, _, needed = too_short(rows[:-1], run_settings(end))
        assert (ends_on, needed) == (str(rows[-2][0]), str(end - 1))
        cases += 1
    assert cases == {1: 188, 3: 60, 12: 12}[months]


def test_the_rows_that_are_needed_are_enough():
    """Whoever adds rows up to the day of the advice does not read it again."""
    days = [(day - date(2015, 1, 1)).days for day in dates(1)]
    for end in range(400, 1400, 7):
        *_, needed = too_short([[day, 1.0] for day in days[:12]], run_settings(end))
        assert too_short([[day, 1.0] for day in days if day <= float(needed)], run_settings(end)) is None


def test_the_longest_of_the_last_distances_counts():
    """The last five rows, and so four distances. A hole in the data long ago tells nothing."""
    assert too_short([[0, 1], [3, 1], [4, 1], [5, 1], [6, 1]], run_settings(9)) is None
    assert too_short([[0, 1], [3, 1], [4, 1], [5, 1], [6, 1], [7, 1]], run_settings(10)) == ("7", "10", "9")
    assert too_short([[0, 1], [10, 1]], run_settings(20)) is None
    assert too_short([[0, 1], [10, 1]], run_settings(21)) == ("10", "21", "20")


def test_linear_and_a_single_row_have_no_time_after_the_last_row():
    """A line needs a row at its end, and one row has no distance."""
    quarters = SimulationSettings(0, 365, 1 / 4, "elapsed", None)
    assert too_short(every(1, 364), quarters, InterpolationType.LINEAR) == ("364", "365", "364.75")
    assert too_short(every(1, 365), quarters, InterpolationType.LINEAR) is None
    for interpolation in InterpolationType:
        assert too_short([[5, 1]], run_settings(10), interpolation) == ("5", "10", "9")
        assert too_short([[5, 1]], run_settings(6), interpolation) is None


@pytest.mark.parametrize("interpolation", InterpolationType)
def test_times_with_six_decimals_and_rows_of_a_few_seconds(interpolation):
    assert too_short(every(1 / 7, 8 / 7), SimulationSettings(0, 9 / 7, 1 / 7, "elapsed", None), interpolation) is None
    seconds = 5 / 86400     # shorter than what rounded times are allowed
    settings = SimulationSettings(0, 100 * seconds, seconds, "elapsed", None)
    assert too_short(every(seconds, 99 * seconds, decimals=12), settings, interpolation) is None
    assert too_short(every(seconds, 98 * seconds, decimals=12), settings, interpolation) == (
        "0.005671296296", "0.005787037037", "0.005729166667")
    # So close together that they are the same time in a run
    assert too_short([[0.5, 1], [0.5000001, 2]], run_settings(4), interpolation) == ("0.5000001", "4", "3")


def test_a_time_series_with_wrong_rows_is_not_too_short_as_well():
    graph = charted(TimeSeries("Rain", data=[[0, 1], [40, 2], [30, 4]]))
    assert texts(graph, run_settings(365), WARNING) == ["'Rain': Time values must be strictly increasing (row 3)"]
    graph = charted(TimeSeries("Rain", data=[[0, 1], [10 ** 400, 2], [30, 4]]))
    assert texts(graph, run_settings(365), WARNING) == ["'Rain': Row 2 must have a number for its time and for its value"]


def late(receiver_has_a_formula=False, delay="1 day", starting_value=""):
    """The advice for a flow that arrives one timestep late."""
    use = " and use it in the formula" if receiver_has_a_formula else ""
    if starting_value:
        delay += f" and a starting value of {starting_value}"
        use = use and f",{use}"
    return (f"If the delay is right, put a Lag there with a delay of {delay}{use}. "
            "If not, use a shorter timestep to make it smaller")


def test_a_flow_that_a_loop_delays():
    """Told once for each element that receives it."""
    graph = model(WaterStore("A"), WaterStore("B"), links=["A.overflow > B.inflow", "B.overflow > A.inflow"],
                  charts=["A.storage"])
    assert found(graph, level=WARNING) == [
        ("'B.overflow' → 'A' is part of a loop, so it arrives one timestep late", late(), "A"),
        ("'A.overflow' → 'B' is part of a loop, so it arrives one timestep late", late(), "B")]
    graph = model(Pool("P"), Sum("S"), links=["P.overflow > S.in_1", "P.overflow > S.in_2", "S.total > P.inflow_1"],
                  charts=["P.storage"])
    assert found(graph, level=WARNING) == [
        ("'P.overflow' → 'S' is part of a loop, so it arrives one timestep late", late(), "S")]


def returning():
    """Half of what a store spills comes back to it, by a formula."""
    return model(Constant("Rain", 4.0), Pool("Dam", initial=9, upper=10), Expression("Recycle", "Dam.overflow * 0.5"),
                 links=["Rain.value > Dam.inflow_1", "Recycle.value > Dam.inflow_2"],
                 charts=["Dam.storage", "Dam.overflow", "Recycle.value"])


def returning_without_a_formula():
    return model(Constant("Rain", 4.0), WaterStore("Dam", 9, upper_bound=10), Splitter("Weir", outlets=[["Back", 0.5]]),
                 Sum("All"),
                 links=["Rain.value > All.in_1", "Weir.Back > All.in_2", "All.total > Dam.inflow",
                        "Dam.overflow > Weir.inflow"], charts=["Dam.storage", "Dam.overflow", "Weir.Back"])


def returning_by_two_stores():
    """Two flows of one loop are late, each by a step."""
    return model(Constant("Rain", 4.0), Pool("Upper", initial=9, upper=10), Pool("Lower", initial=9, upper=10),
                 Splitter("Weir", outlets=[["Back", 0.5]]),
                 links=["Rain.value > Upper.inflow_1", "Weir.Back > Upper.inflow_2", "Upper.overflow > Lower.inflow_1",
                        "Lower.overflow > Weir.inflow"], charts=["Upper.overflow", "Lower.overflow", "Weir.Back"])


def returning_by_a_river():
    """A flow that is not 0 at the start, with more digits than a number is shown with elsewhere."""
    return model(Constant("Rain", 4.0), Routing("River", method="reservoirs", days=0.5, starting_flow=3.3333333333),
                 Sum("All"),
                 Selector("Recycle", cases=[["River.outflow > 1e9", "0"]], otherwise="River.outflow * 0.5"),
                 links=["Rain.value > All.in_1", "Recycle.value > All.in_2", "All.total > River.inflow"],
                 charts=["River.outflow", "Recycle.value"])


def lag_of(advice):
    """The Lag that an advice asks for, with its numbers typed as they are shown. The rest is as in a new one."""
    lag = Lag("Late")
    for name, words in (("days", r"a delay of (\S+) days?"), ("starting_value", r"a starting value of (\S+?)[.,]? ")):
        number = re.search(words, advice)
        if number:
            setattr(lag, name, float(number[1]))
    return lag


def follow(graph, problem):
    """Do what the advice for a late flow says, and no more."""
    source, output = re.match(r"'(\w+)\.(\w+)' → ", problem.text).groups()
    source, receiver = graph.get_element_by_name(source), graph.get_element(problem.element_id)
    links = [link for link in graph.get_connections_to(receiver.id)
             if (link.from_element_id, link.from_port_name) == (source.id, output)]
    lag = lag_of(problem.advice)
    lag.name = f"Late_{source.name}"
    editing.add(graph, lag)
    editing.link(graph, source.id, output, lag.id, "input")
    assert ("use it in the formula" in problem.advice) == bool(receiver.formulas())
    if isinstance(receiver, Expression):
        set_formula(graph, receiver.id, receiver.formula.replace(f"{source.name}.{output}", lag.name))
    elif isinstance(receiver, Selector):
        def by_the_lag(formula):
            return formula.replace(f"{source.name}.{output}", lag.name)
        editing.set_parameters(graph, receiver.id, {
            "cases": [[by_the_lag(formula) for formula in row] for row in receiver.cases],
            "otherwise": by_the_lag(receiver.otherwise)})
    else:
        for link in links:
            graph.remove_connection(link.id)
            editing.link(graph, lag.id, "value", receiver.id, link.to_port_name)


# As they are typed: a day, 6 hours, 4 hours, an hour, 10 minutes, a minute, others, and what only a file can have
STEPS = [1, 0.25, 0.1667, 0.0417, 0.006944, 0.000694, 2.5, 0.3, 0.1429, 1e-6, 1.5e-6, 6e-7]


@pytest.mark.parametrize("dt", STEPS)
@pytest.mark.parametrize("build", [
    returning, returning_without_a_formula, returning_by_two_stores, returning_by_a_river])
def test_a_lag_says_that_the_delay_is_right(build, dt):
    """Who does what the advice says has the same results, to the last bit, and no warning."""
    graph    = build()
    steps    = min(round(10 / dt), 300) if dt >= 0.001 else 300
    settings = run_settings(max(steps, 20), dt)
    # Of a short run with short steps only the first flows are seen, so they are made large
    graph.get_element_by_name("Rain").value = 4.0 if dt >= 0.001 else 4.0 / dt
    before   = SimulationRunner(graph, settings).run()
    problems = [p for p in problems_of(graph, settings) if p.level > NOTE]
    assert problems and all(p.text.endswith("is part of a loop, so it arrives one timestep late") for p in problems)
    for problem in problems:
        follow(graph, problem)
    assert counted(problems_of(graph, settings)) == 0

    after = SimulationRunner(graph, settings).run()
    for element_id, port in graph.get_charted_outputs():
        values = before.get_series(element_id, port)
        assert values.tobytes() == after.get_series(element_id, port).tobytes()
    assert len(set(values)) > 3     # what comes back changes, so that another delay would be seen


@pytest.mark.parametrize("dt, delay", [
    (1, "1 day"), (0.25, "0.25 days"), (0.0417, "0.041667 days"), (0.006944, "0.006944 days"),
    (5e-5, "0.00005 days"), (1e-6, "0.000001 days"), (6e-7, "0.0000006 days"), (1.23456789012e-7, "0.0000001235 days"),
    (1e-10, "0.0000000001 days"), (1e-11, "one timestep")])     # the box has no number for it
def test_the_delay_of_the_advice_is_the_timestep_as_it_is_shown(dt, delay):
    late_flow = "'Dam.overflow' → 'Recycle' is part of a loop, so it arrives one timestep late"
    assert found(returning(), run_settings(20, dt), WARNING) == [(late_flow, late(True, delay), "Recycle")]
    graph = returning_by_a_river()
    graph.get_element_by_name("River").starting_flow = 3.0
    assert [advice for _, advice, _ in found(graph, run_settings(20, dt), WARNING)] == [late(True, delay, "3")]
    graph = model(Routing("River", starting_flow=3), Sum("S"), charts=["S.total"],
                  links=["River.outflow > S.in_1", "S.total > River.inflow"])
    assert [advice for _, advice, _ in found(graph, run_settings(20, dt), WARNING)] == [late(False, delay, "3")]


@pytest.mark.parametrize("flow, start", [
    (5e-5, "0.00005"), (-2.5e-7, "-0.00000025"), (10 / 3, "3.3333333333"), (0.1 + 0.2, "0.3"), (1200, "1200"),
    (1e16, "10000000000000000"), (1e-10, "0.0000000001"), (1e-11, ""), (-1e-11, ""), (0.0, "")])
def test_the_starting_value_of_the_advice_can_be_typed(flow, start):
    """The box of the dialog takes ten decimals, and leaves out the "e-" of 5e-05."""
    graph = returning_by_a_river()
    graph.get_element_by_name("River").starting_flow = flow
    assert [advice for _, advice, _ in found(graph, run_settings(20), WARNING)] == [late(True, "1 day", start)]


def test_the_delay_of_the_advice_without_run_settings():
    """The validator can be asked without them."""
    (warning,) = [w for w in ModelValidator(returning()).get_warnings() if w.code == WARN_FEEDBACK_DELAY]
    assert warning.suggestion == late(True, "one timestep")
    graph = charted(Expression("X", "1"))
    graph.get_element_by_name("X").set_formula("X + 1")
    (error,) = ModelValidator(graph).validate_all()
    assert error.suggestion == ("For its value in the step before, link it to a Lag with a delay of one timestep "
                                "and use the Lag in the formula")


@pytest.mark.parametrize("dt", STEPS)
def test_the_lag_of_the_advice_gives_an_element_its_value_of_the_step_before(dt):
    graph = model(Constant("Rain", 4.0), Expression("Wetness", "Rain"), charts=["Wetness.value"])
    wetness, settings = graph.get_element_by_name("Wetness"), run_settings(40, dt)
    wetness.set_formula("Wetness * 0.9 + Rain")
    ((text, advice, _),) = found(graph, settings, WARNING)
    assert text == "'Wetness': The formula uses 'Wetness' itself"

    lag = lag_of(advice)
    editing.add(graph, lag)
    editing.link(graph, wetness.id, "value", lag.id, "input")
    set_formula(graph, wetness.id, "Late * 0.9 + Rain")
    assert counted(problems_of(graph, settings)) == 0
    expected = [0.0]
    for _ in range(40):
        expected.append(expected[-1] * 0.9 + 4.0)
    assert list(series_of(SimulationRunner(graph, settings).run(), "Wetness", "value")) == expected[1:]


APART = "so that formulas and results can tell them apart"


@pytest.mark.parametrize("names, expected", [
    (["Snow", "Ice"], []),
    (["Snow", "snow", "SNOW"], [("3 elements have the name 'Snow'", f"Give each a name of its own, {APART}", 1)]),
    (["Snow", ""], [("An element has no name", "Give it one, so that formulas and results can name it", 1)]),
    (["", "Snow", " "], [("2 elements have no name", "Give each one, so that formulas and results can name it", 0)]),
    (["Snow", "max"], [("'max' has its own meaning in formulas and cannot be used", "Give it another name", 1)]),
    (["my dam", "Snow"], [("'my dam': Name must start with a letter/underscore and contain only letters, digits, "
                           "underscores", "Give it another name", 0)]),
    (["__a"], [("'__a': Name must not start with two underscores", "Give it another name", 0)]),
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


def test_several_runs_of_a_model_without_anything_random():
    """The user asked for them, and gets one."""
    def about_the_runs(runs):
        return [p for p in problems_of(graph, replace(run_settings(10), runs=runs)) if "run once" in p.text]

    graph = charted(Constant("Rain", 1.0))
    assert about_the_runs(1) == []
    assert about_the_runs(100) == [Problem(
        NOTE, "100 runs are asked for, but nothing in the model is random, so it is run once",
        "Add a Random Value or a Rain Generator, or set the number of runs to 1 in Run > Settings")]
    assert about_the_runs(1000)[0].text.startswith("1,000 runs are asked for")
    for runs in (1001, 0, 2.5):     # an error says that this is not possible
        assert about_the_runs(runs) == []

    editing.add(graph, RandomValue("Spare"))        # what is not linked takes no part
    assert about_the_runs(100) == [Problem(
        NOTE, "100 runs are asked for, but nothing random is linked, so the model is run once",
        "Link the random elements, or set the number of runs to 1 in Run > Settings")]
    chart = graph.get_element_by_name("Chart_0")
    editing.link(graph, graph.get_element_by_name("Spare").id, "value", chart.id, chart.growing_inputs()[-1])
    assert about_the_runs(100) == []

    graph = ModelGraph()
    assert problems_of(graph, replace(run_settings(10), runs=100)) == []


@pytest.mark.parametrize("formula, reason, advice", [
    ("Dma * 2", "The formula uses 'Dma', but no element has that name", f"{DMA}. "),
    ("Dam.spill", "The formula uses 'Dam.spill', but 'Dam' has no output 'spill'",
     "Use one of the outputs of 'Dam': 'storage', 'overflow', 'deficit'. "),
    ("X + 1", "The formula uses 'X' itself",
     "For its value in the step before, link it to a Lag with a delay of 1 day and use the Lag in the formula. "),
    ("Dma + Damm", "The formula uses 'Dma', but no element has that name; "
     "The formula uses 'Damm', but no element has that name",
     f"{DMA}. Did you mean 'Dam'? If not, add an element with the name 'Damm'. "),
    ("2 * (", FINISH, ""),
    ("Dam * 2", "", ""), ("Y", "", ""),         # they lack a link, and nothing else
])
def test_what_is_wrong_with_a_formula_that_is_not_linked(formula, reason, advice):
    """With the advice for it, as if the element was linked."""
    graph = charted(WaterStore("Dam"))
    graph.add_element(Expression("X", formula))
    graph.add_element(Expression("Y", "X"))
    problems = [p for p in problems_of(graph, run_settings(10)) if "description" not in p.text]
    assert [(p.level, p.text, p.advice) for p in problems] == [
        (NOTE, "'X' is not linked and is left out" + (f". It also needs attention: {reason}" if reason else ""),
         f"{advice}Link {chr(39) + 'X' + chr(39) if advice else 'it'}, or delete it if it is not needed"),
        (NOTE, "'Y' is not linked and is left out", "Link it, or delete it if it is not needed")]


def test_the_faults_of_an_element_that_is_left_out_are_also_given_one_by_one():
    graph = model(RandomValue("Random_1", distribution="triangular", high=0.3))
    of    = graph.get_element_by_name("Random_1")
    (note,) = [p for p in problems_of(graph, run_settings(10)) if "left out" in p.text]
    assert (note.level, note.text, note.advice) == (
        NOTE, "'Random_1' is not linked and is left out. It also needs attention: Most likely must be from Low to High",
        "Link it, or delete it if it is not needed")
    assert note.also == (Problem(WARNING, "Most likely must be from Low to High", "", of.id),)


def test_each_fault_that_is_also_given_is_the_error_of_the_linked_element():
    """In the same words, without the name before them, and with the same advice."""
    def expression():
        return Expression("X", "Gone + Damm * X")

    alone = model(expression(), WaterStore("Dam"))
    (note,) = [p for p in problems_of(alone, run_settings(10)) if p.text.startswith("'X' is not linked")]
    linked  = [(text.removeprefix("'X': "), advice) for text, advice, _ in found(charted(expression(), WaterStore("Dam")))]
    assert [(p.text, p.advice) for p in note.also] == linked and len(linked) == 3
    assert all((p.level, p.element_id, p.also) == (WARNING, note.element_id, ()) for p in note.also)
    assert note.text.endswith("It also needs attention: " + "; ".join(p.text for p in note.also))
    assert counted(problems_of(alone, run_settings(10))) == 0


def test_a_problem_has_nothing_else_by_itself():
    assert Problem(ERROR, "Something").also == ()
    graph = charted(Expression("Losses", "Rain"))
    assert [p.also for p in problems_of(graph, run_settings(0)) if p.level == ERROR] == [(), ()]


def test_an_element_that_is_left_out_without_a_fault_has_none():
    graph = model(Constant("Spare", 2.0))
    (note,) = [p for p in problems_of(graph, run_settings(10)) if "left out" in p.text]
    assert note.also == ()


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
    assert str(refused.value) == " ".join(
        f"{text}." for e in refused.value.errors for text in (e.message, e.suggestion) if text)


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


@pytest.mark.parametrize("flow", [NAN, INF, -INF, 10 ** 400])
def test_a_starting_flow_that_is_no_number_is_not_a_part_of_the_advice(flow):
    """It has its own error."""
    graph = returning_by_a_river()
    graph.get_element_by_name("River").starting_flow = flow
    assert assert_can_be_checked(ModelSerialiser.to_dict(graph, run_settings(10)))
    assert [(text, advice) for text, advice, _ in found(graph, level=WARNING)] == [
        ("'River': Starting flow must be a number", ""),
        ("'River.outflow' → 'Recycle' is part of a loop, so it arrives one timestep late", late(True))]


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


# ── The element of a line of a run ────────────────────────────────────────────

def lines_of(graph, settings=None):
    """What a run of this model says, warnings and notes."""
    results = SimulationRunner(graph, settings or run_settings(10)).run()
    return results.warnings + results.notes


def named(graph, line):
    """The name of the element that a line is about."""
    element_id = element_named_in(graph, line)
    return element_id and graph.get_element(element_id).name


def with_names(*names):
    graph = ModelGraph()
    for number, name in enumerate(names):
        graph.add_element(Constant(name, element_id=f"id_{number}"))
    return graph


@pytest.mark.parametrize("make, settings, begins, name", [
    (lambda: model(Constant("Zero", 0.0), Expression("Loss", "1 / Zero"), charts=["Loss.value"]), None,
     "Expression 'Loss': a division by 0 in 10 of 10 steps", "Loss"),
    (lambda: model(Constant("Zero", 0.0), Expression("Loss", "log(Zero)"), charts=["Loss.value"]), None,
     "Expression 'Loss' could not be worked out", "Loss"),
    (lambda: model(Constant("Zero", 0.0), Selector("Pick", otherwise="1 / Zero"), charts=["Pick.value"]), None,
     "Selector 'Pick', Otherwise: a division by 0", "Pick"),
    (lambda: model(Constant("Loss", -3.0), Pool("Pool_1"), links=["Loss.value > Pool_1.inflow_1"]), None,
     "'Pool_1' was below 0", "Pool_1"),
    (lambda: model(Constant("Feed", 3.0), WaterStore("Lake", 5.0, upper_bound=8.0), links=["Feed.value > Lake.inflow"]), None,
     "'Lake' overflowed in", "Lake"),
    (lambda: model(Constant("Feed", 3.0), Tank("Tank"), links=["Feed.value > Tank.filling"]), None,
     "The water balance of 'Tank' does not close", "Tank"),
    (lambda: model(feed(), Expression("Loss", "log(Feed - 5)"), charts=["Loss.value"]), many(4, 10),
     "Expression 'Loss' could not be worked out in 4 of 4 runs", "Loss"),
], ids=lambda value: value if isinstance(value, str) else "")
def test_the_element_of_each_line_that_a_run_writes(monkeypatch, make, settings, begins, name):
    monkeypatch.setattr(Tank, "LOST", 0.5)
    graph = make()
    (line,) = lines_of(graph, settings)
    assert line.startswith(begins) and named(graph, line) == name


@pytest.mark.parametrize("line", [
    "'Tank': the supply was below 0 in 3 of 5 steps, and was taken as 0 there.",
    "In run 3 of 100: Expression 'Tank': a division by 0",
    "The run failed: In run 3 of 100: 'Tank' went wrong",
    "Words that no run writes today: 'Tank'",
])
def test_what_stands_before_the_name_does_not_matter(line):
    assert named(with_names("Rain", "Tank"), line) == "Tank"


@pytest.mark.parametrize("line", [
    "", "The run failed: division by zero", "Tank overflowed", "'", "It ends with '", "'Tank", "Tank'", "'Tank overflowed",
    "'tank' overflowed", "'Tank 'overflowed", "' Tank' overflowed", "'Tan' overflowed", "''",
    "'Gone' overflowed", "'Gone' takes from 'Tank'", "It can't be worked out in 'Tank'",
])
def test_a_line_that_names_no_element(line):
    """What comes first in quotes has to be the whole name, in the same letters."""
    assert element_named_in(with_names("Rain", "Tank"), line) is None


def test_of_two_elements_in_a_line_the_first_counts():
    graph = with_names("Rain", "Tank")
    assert named(graph, "'Tank' takes from 'Rain'") == "Tank" and named(graph, "'Rain' fills 'Tank'") == "Rain"


def test_a_name_that_two_elements_have_is_no_answer():
    graph = with_names("Tank", "Rain", "Tank")
    assert element_named_in(graph, "'Tank' overflowed") is None and element_named_in(graph, "'Rain' overflowed") == "id_1"


@pytest.mark.parametrize("names", [("Farmer", "Farmer's tank", "Farmer's"), ("Farmer's tank", "Farmer's", "Farmer")])
def test_a_name_with_a_quote_in_it(names):
    graph = with_names(*names)
    for name in names:
        assert named(graph, f"'{name}' overflowed") == name


def test_the_longest_name_counts():
    """Both fit here: the shorter one, and the one that has a quote where the shorter one ends."""
    names = "Dam", "Dam' of 'Bob"
    for graph in (with_names(*names), with_names(*reversed(names))):
        assert named(graph, "'Dam' of 'Bob' overflowed") == "Dam' of 'Bob"
        assert named(graph, "'Dam' of 'Eve' overflowed") == "Dam"
    twins = with_names("Dam", "Dam' of 'Bob", "Dam' of 'Bob")
    assert element_named_in(twins, "'Dam' of 'Bob' overflowed") is None


def test_one_name_begins_the_other():
    graph = with_names("Dam", "Dam 2")
    assert named(graph, "'Dam' overflowed") == "Dam" and named(graph, "'Dam 2' overflowed") == "Dam 2"


def test_a_line_and_a_model_without_elements():
    assert element_named_in(ModelGraph(), "'Tank' overflowed") is None
