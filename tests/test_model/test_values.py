"""The values of every kind of element, read, checked and set in one way (hydrosim.model.editing)."""
import copy
import gc
import math
import time

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing, snapshot
from hydrosim.model.base import InterpolationType, TimeSeriesType
from hydrosim.model.elements import (
    ELEMENT_TYPES, Allocator, Constant, Expression, LookupTable, Pool, Reservoir, Routing, Selector, Splitter,
    TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.fields import is_same
from hydrosim.model.graph import ModelGraph
from tests.helpers import run_settings, series_of, words_of_a_programmer

NAN, INF, TOO_LARGE = math.nan, math.inf, 10 ** 400

# Each of the older kinds with values that are not the defaults, and what a file has for it
OLDER = {
    "Constant": (dict(value=2.5, units="mm"), {"value": 2.5, "units": "mm"}),
    "TimeSeries": (
        dict(units="mm/day", data_type=TimeSeriesType.INSTANTANEOUS,
             interpolation=InterpolationType.LINEAR, data=[[0.0, 1.0], [2.0, 3.0]]),
        {"units": "mm/day", "data_type": "instantaneous", "interpolation": "linear",
         "data": [[0.0, 1.0], [2.0, 3.0]]}),
    "WaterStore": (
        dict(initial_storage=5.0, lower_bound=1.0, upper_bound=9.0, units="ML"),
        {"initial_storage": 5.0, "lower_bound": 1.0, "upper_bound": 9.0, "units": "ML"}),
    "Reservoir": (
        dict(initial_volume=5.0, min_volume=1.0, max_volume=9.0, volume_units="ML",
             flow_units="ML/day", bathymetry=[[0.0, 0.0], [1.0, 10.0, 5.0], [2.0, 30.0, None]]),
        {"initial_volume": 5.0, "min_volume": 1.0, "max_volume": 9.0, "volume_units": "ML",
         "flow_units": "ML/day", "bathymetry": [[0.0, 0.0], [1.0, 10.0, 5.0], [2.0, 30.0, None]]}),
    "Expression": (
        dict(formula="Rain * 2", output_units="mm"), {"formula": "Rain * 2", "output_units": "mm"}),
    "TimeHistoryResult": (
        dict(title="Flows", y_axis_label="Flow", y_axis_units="m3/day", show_grid=False,
             y_min=1.0, y_max=9.0),
        {"title": "Flows", "y_axis_label": "Flow", "y_axis_units": "m3/day", "show_grid": False,
         "y_min": 1.0, "y_max": 9.0}),
}


def made(type_name, **further):
    """The older kind of this name, with the values above."""
    return ELEMENT_TYPES[type_name]("Elm", **(OLDER[type_name][0] | further))


def model(*elements):
    graph = ModelGraph()
    for element in elements:
        editing.add(graph, element)
    return graph


def links(graph):
    names = {el.id: el.name for el in graph.elements.values()}
    return {(names[c.from_element_id], c.from_port_name, names[c.to_element_id], c.to_port_name)
            for c in graph.connections.values()}


# ── Reading ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cls", ELEMENT_TYPES.values(), ids=ELEMENT_TYPES)
def test_every_kind_lists_its_values(cls):
    elements = [cls("Elm")] + ([made(cls.__name__)] if cls.__name__ in OLDER else [])
    for element in elements:
        values = element.parameters()
        assert list(values) == [field.key for field in cls.FIELDS] != []
        assert cls.from_dict(element.to_dict()).parameters() == values
        assert not any(field.wrong_kind(values[field.key]) for field in cls.FIELDS)


@pytest.mark.parametrize("type_name", OLDER)
def test_the_defaults_of_the_fields_are_those_of_a_new_element(type_name):
    cls = ELEMENT_TYPES[type_name]
    assert cls("Elm").parameters() == {field.key: field.stored(field.default) for field in cls.FIELDS}


@pytest.mark.parametrize("type_name", OLDER)
def test_what_a_form_asks_of_an_older_kind(type_name):
    element = made(type_name)
    assert element.OUTLETS is None and element.present_fields() == element.FIELDS
    assert all(element.applies(field) for field in element.FIELDS)
    assert element.formulas_by_place() == (
        [("Formula", "Rain * 2")] if type_name == "Expression" else [])
    for text in (word for field in element.FIELDS for part in (field, *field.columns)
                 for word in (part.label, *(label for _, label in part.options))):
        assert words_of_a_programmer(text) == []


def test_what_no_value_is_called():
    empty = {field.label: field.empty for cls in ELEMENT_TYPES.values()
             for field in cls.FIELDS if field.optional}
    assert empty.pop("Y-axis minimum") == empty.pop("Y-axis maximum") == "Automatic"
    assert set(empty.values()) == {"No limit"}


@pytest.mark.parametrize("type_name", OLDER)
def test_a_file_is_written_as_before(type_name):
    element = made(type_name, description="Of the plan", element_id="id-1", position=(3.0, 4.0))
    expected = {"id": "id-1", "type": type_name, "name": "Elm", "description": "Of the plan",
                "position": [3.0, 4.0], "parameters": OLDER[type_name][1]}
    assert repr(element.to_dict()) == repr(expected)


@pytest.mark.parametrize("type_name", OLDER)
def test_a_value_that_stays_is_written_as_before(type_name):
    """Also a row without an area, and one with an empty one."""
    element = made(type_name)
    before  = repr(element.to_dict())
    element.set_parameters(element.parameters())
    assert repr(element.to_dict()) == before


def test_parameters_are_a_copy():
    series, lake = made("TimeSeries"), made("Reservoir")
    series.parameters()["data"][0][1] = 7
    lake.parameters()["bathymetry"][0][1] = 7
    assert series.data[0] == [0.0, 1.0] and lake.bathymetry[0] == [0.0, 0.0]


def test_a_curve_of_an_old_file():
    """It can have nan for an area that was missing, or parts of rows. Other values can still be set."""
    curve = [[0.0, 0.0, NAN], [1.0, 10.0], [2.0], [3.0, 20.0, 5.0, 6.0]]
    lake  = Reservoir("Lake", bathymetry=copy.deepcopy(curve))
    graph = model(lake)
    assert lake.parameters()["bathymetry"] == [
        [0.0, 0.0, None], [1.0, 10.0, None], [2.0, None, None], [3.0, 20.0, 5.0]]
    editing.set_parameters(graph, lake.id, lake.parameters() | {"initial_volume": 5.0})
    assert lake.initial_volume == 5.0 and repr(lake.bathymetry) == repr(curve)

    editing.set_parameters(graph, lake.id, {"bathymetry": [[0, 0, None], [1, 10, 4]]})
    assert lake.bathymetry == [[0, 0], [1, 10, 4]]      # as its dialog writes it


@pytest.mark.parametrize("type_name, values", [
    ("Expression", {"formula": 5}),
    ("Reservoir", {"bathymetry": [[0, 0], [1, TOO_LARGE]]}),
    ("Reservoir", {"bathymetry": [5]}),
    ("TimeSeries", {"interpolation": "cubic"}),
])
def test_a_file_that_cannot_be_read_is_still_refused(type_name, values):
    """A wrong value is only taken by set_parameters(), for as long as it is checked."""
    data = made(type_name).to_dict()
    data["parameters"] |= values
    with pytest.raises((TypeError, ValueError, AttributeError, OverflowError)):
        ELEMENT_TYPES[type_name].from_dict(data)


# ── Setting ───────────────────────────────────────────────────────────────────

def test_a_value_is_set():
    store = WaterStore("Tank", initial_storage=20.0, lower_bound=5.0, units="ML")
    graph = model(store)
    before = store.parameters()
    assert editing.set_parameters(graph, store.id, {"upper_bound": 120.0}) == []
    assert store.upper_bound == 120.0
    assert store.parameters() == before | {"upper_bound": 120.0}


def test_an_enum_is_given_and_taken_as_its_value():
    series = made("TimeSeries")
    editing.set_parameters(model(series), series.id, {"interpolation": "step"})
    assert series.interpolation is InterpolationType.STEP
    assert series.parameters()["interpolation"] == "step"
    assert series.data_type is TimeSeriesType.INSTANTANEOUS     # no field, and kept


def test_new_units_keep_the_links():
    rain, double = Constant("Rain", 3.0), Expression("Double", "Rain * 2")
    graph = model(rain, double)
    before = links(graph)
    assert editing.set_parameters(graph, rain.id, {"units": "mm"}) == []
    assert links(graph) == before == {("Rain", "value", "Double", "Rain")}
    assert rain.output_ports["value"].units == "mm"


def test_a_chart_keeps_its_series():
    one, two, chart = Constant("One"), Constant("Two"), TimeHistoryResult("Chart")
    graph = model(one, two, chart)
    editing.link(graph, one.id, "value", chart.id, "series_1")
    editing.link(graph, two.id, "value", chart.id, "series_2")
    inputs, before = list(chart.input_ports), links(graph)
    assert editing.set_parameters(graph, chart.id, {"title": "Flows", "y_max": 9.0}) == []
    assert list(chart.input_ports) == inputs and links(graph) == before and len(before) == 2


def test_the_outputs_of_a_reservoir_follow_its_curve():
    lake, level = Reservoir("Lake"), Expression("Level", "Lake.level")
    graph = model(lake, level)
    assert links(graph) == set()
    curve = {"bathymetry": [[0.0, 0.0], [10.0, 100.0]]}
    assert editing.set_parameters(graph, lake.id, curve) == []
    assert links(graph) == {("Lake", "level", "Level", "Lake.level")}
    assert editing.set_parameters(graph, lake.id, {"bathymetry": []}) == ["Lake.level → Level"]
    assert "level" not in lake.output_ports and links(graph) == set()


def test_the_links_of_an_expression_follow_its_formula():
    for text, read in (
        ("Rain * 2", {"Rain": ("Rain", "value")}),
        ("Tank.overflow + rain", {"Tank.overflow": ("Tank", "overflow"), "rain": ("Rain", "value")}),
        ("Tank", {"Tank": ("Tank", "storage")}),
        ("3", {}),
    ):
        x = Expression("X", "Rain + Gone")
        graph = model(Constant("Rain"), WaterStore("Tank"), x, Expression("Y", "X"))
        assert editing.set_parameters(graph, x.id, {"formula": text}) == []
        assert x.formula == text and list(x.input_ports) == list(read)
        assert links(graph) == {("X", "value", "Y", "X"), *(
            (*output, "X", name) for name, output in read.items())}

    x = Expression("X", "Rain")
    graph = model(Constant("Rain"), x, Expression("Y", "X"))
    before = links(graph)
    for text in ("Snow + 1", "Rain.depth"):
        assert (editing.parameters_problem(graph, x.id, {"formula": text})
                == editing.unknown_names(graph, text) != "")
    for text in ("", "Rain +", "X", "Y"):
        assert (editing.parameters_problem(graph, x.id, {"formula": text})
                == editing.formula_problem(graph, x.id, text) != "")
    with pytest.raises(editing.EditError, match=r"^'X': Unknown element\(s\): Snow$"):
        editing.set_parameters(graph, x.id, {"formula": "Snow + 1"})
    assert x.formula == "Rain" and links(graph) == before


@pytest.mark.parametrize("formula", ["", "Rain +", "Snow"])
def test_a_formula_that_is_left_alone_is_no_reason(formula):
    """As in its dialog: the units of an Expression can be set before its formula."""
    x = Expression("X", formula)
    graph = model(x)
    assert editing.set_parameters(graph, x.id, x.parameters() | {"output_units": "mm"}) == []
    assert x.output_ports["value"].units == "mm" and x.formula == formula


# ── Checking ──────────────────────────────────────────────────────────────────

def test_a_formula_that_names_nothing_is_refused_in_every_kind():
    pick  = Selector("Pick", cases=[["Rain > 1", "Rain"], ["Rain > 0", "2"]], otherwise="3")
    graph = model(Constant("Rain", 1.0), Constant("Snow", 1.0), Expression("Runoff", "Rain"), pick)
    before = snapshot.take(graph, run_settings(1))
    for of, values, place in (
        (graph.get_element_by_name("Runoff"), {"formula": "Nope + 1"}, ""),
        (pick, {"otherwise": "Nope + 1"}, "Otherwise: "),
        (pick, {"cases": [["Rain > 1", "Rain"], ["Nope > 0", "2"]]}, "Cases, row 2, If: "),
        (pick, {"cases": [["Rain > 1", "Rain"], ["Rain > 0", "Nope"]]}, "Cases, row 2, Then: "),
    ):
        reason = f"{place}Unknown element(s): Nope"
        assert editing.parameters_problem(graph, of.id, values) == reason
        with pytest.raises(editing.EditError) as refused:
            editing.set_parameters(graph, of.id, values)
        assert str(refused.value) == f"'{of.name}': {reason}"
        assert snapshot.take(graph, run_settings(1)) == before
    assert editing.parameters_problem(graph, pick.id, {"otherwise": "Rain.level"}) == (
        "Otherwise: 'Rain' has no output 'level'")

    # What a formula names can be deleted afterwards. That is no reason to refuse the other values
    editing.set_parameters(graph, pick.id, {"otherwise": "Snow"})
    editing.delete(graph, [graph.get_element_by_name("Snow").id])
    editing.set_parameters(graph, pick.id, {"units": "mm"})
    editing.set_parameters(graph, pick.id, {"cases": [["Rain > 5", "Rain"]]})
    assert (pick.units, pick.otherwise, pick.cases) == ("mm", "Snow", [["Rain > 5", "Rain"]])


@pytest.mark.parametrize("type_name, values, reason", [
    ("TimeSeries", {"data": [[0, 1], [0, 2]]}, "Time values must be strictly increasing (row 2)"),
    ("TimeSeries", {"data": []}, "Time series must have at least one row"),
    ("Reservoir", {"bathymetry": [[0, 0, None], [0, 10, None]]}, "Elevations must be strictly increasing"),
    ("Reservoir", {"bathymetry": [[0, 10], [1, 5]]}, "Volumes must be non-decreasing with elevation"),
])
def test_reasons_are_those_of_the_checks(type_name, values, reason):
    element = made(type_name)
    graph, before = model(element), repr(element.to_dict())
    assert editing.parameters_problem(graph, element.id, values) == reason
    with pytest.raises(editing.EditError) as refusal:
        editing.set_parameters(graph, element.id, values)
    assert str(refusal.value) == f"'Elm': {reason}"
    assert repr(element.to_dict()) == before


REFUSED = [
    # What _validate() of the dialogs refuses. A name is no value: name_problem() is for it
    ("Constant", {"value": NAN}, "Value must be a number"),
    ("Constant", {"value": INF}, "Value must be a number"),
    ("TimeSeries", {"data": []}, "Time series must have at least one row"),
    ("TimeSeries", {"data": [[0, 1], ["", 2]]}, "Data, row 2: Time [days] needs a number"),
    ("TimeSeries", {"data": [[0, 1], [1, None]]}, "Data, row 2: Value must be a number"),
    ("TimeSeries", {"data": [[0, 1], [1, "x"]]}, "Data, row 2: Value must be a number"),
    ("TimeSeries", {"data": [[0, 1], [1, NAN]]}, "Row 2 must have a number for its time and for its value"),
    ("TimeSeries", {"data": [[1, 1], [0, 1]]}, "Time values must be strictly increasing (row 2)"),
    ("WaterStore", {"upper_bound": 1.0}, "Upper bound (1) must be greater than lower bound (1)"),
    ("WaterStore", {"initial_storage": 10.0}, "Initial storage (10) must be from 1 to 9"),
    ("WaterStore", {"initial_storage": 0.0, "upper_bound": None}, "Initial storage (0) must be 1 or more"),
    ("Reservoir", {"max_volume": 1.0}, "Maximum volume (1) must be greater than minimum volume (1)"),
    ("Reservoir", {"initial_volume": 10.0}, "Initial volume (10) must be from 1 to 9"),
    ("Reservoir", {"initial_volume": 0.0, "max_volume": None}, "Initial volume (0) must be 1 or more"),
    ("Reservoir", {"bathymetry": [[0, 0], ["", 5]]}, "Bathymetry, row 2: Elevation needs a number"),
    ("Reservoir", {"bathymetry": [[0, 0], [1, None]]}, "Bathymetry, row 2: Volume must be a number"),
    ("Reservoir", {"bathymetry": [[0, 0], [1, 5, "x"]]}, "Bathymetry, row 2: Area must be a number"),
    ("Reservoir", {"bathymetry": [[0, 0], [1, 5, NAN]]}, "Bathymetry, row 2: Area must be a number"),
    ("Reservoir", {"bathymetry": [[NAN, 0], [1, 5]]}, "Bathymetry, row 1: Elevation must be a number"),
    ("Reservoir", {"bathymetry": [[1, 0], [1, 5]]}, "Elevations must be strictly increasing"),
    ("Reservoir", {"bathymetry": [[1, 0], [0, 5]]}, "Volumes must be non-decreasing with elevation"),
    ("Expression", {"formula": ""}, "Formula is empty"),
    ("Expression", {"formula": "Elm + 1"}, "'Elm' cannot use its own value"),
    ("Expression", {"formula": "Snow"}, "Unknown element(s): Snow"),
    ("TimeHistoryResult", {"y_min": 9.0}, "Y-axis minimum (9) must be less than maximum (9)"),
    # What the boxes of the dialogs cannot even hold
    ("Constant", {"value": ""}, "Value needs a number"),
    ("Constant", {"value": None}, "Value must be a number"),
    ("Constant", {"value": TOO_LARGE}, "Value must be a number"),
    ("Constant", {"units": 5}, "Units must be text"),
    ("TimeSeries", {"interpolation": "cubic"}, "Interpolation must be one of: Linear, Step"),
    ("TimeSeries", {"interpolation": ["step"]}, "Interpolation must be one of: Linear, Step"),
    ("TimeSeries", {"data": "x"}, "Data must be a table"),
    ("TimeSeries", {"data": [[0, 1, 2]]}, "Data, row 1 must have 2 values"),
    ("TimeSeries", {"data": [[0.0, 1.0, 5.0], [2.0, 3.0]]}, "Data, row 1 must have 2 values"),
    ("WaterStore", {"lower_bound": "x"}, "Lower bound must be a number"),
    ("WaterStore", {"initial_storage": NAN, "upper_bound": None}, "Initial storage must be a number"),
    ("WaterStore", {"units": ["m3"]}, "Units must be text"),
    ("Reservoir", {"volume_units": "gal"},
     "Volume units must be one of: m3, ML, GL, Mm3, acre-ft, ft3"),
    ("Reservoir", {"bathymetry": 5}, "Bathymetry must be a table"),
    ("Reservoir", {"bathymetry": [5]}, "Bathymetry, row 1 must have 3 values"),
    ("Reservoir", {"bathymetry": [[1]]}, "Bathymetry, row 1 must have 3 values"),
    ("Reservoir", {"bathymetry": [[0, 0], [1, TOO_LARGE]]}, "Bathymetry, row 2: Volume must be a number"),
    ("Expression", {"formula": 5}, "Formula must be a formula"),
    ("Expression", {"output_units": None}, "Output units must be text"),
    ("TimeHistoryResult", {"show_grid": "no"}, "Show grid lines must be yes or no"),
    ("TimeHistoryResult", {"y_min": NAN}, "Y-axis minimum must be a number"),
]


@pytest.mark.parametrize("type_name, values, reason", REFUSED)
def test_what_a_dialog_refuses_is_refused(type_name, values, reason):
    element = made(type_name)
    graph, before = model(Constant("Rain"), element), repr(element.to_dict())
    assert editing.parameters_problem(graph, element.id, values) == reason
    assert words_of_a_programmer(reason) == []
    with pytest.raises(editing.EditError):
        editing.set_parameters(graph, element.id, values)
    assert repr(element.to_dict()) == before


@pytest.mark.parametrize("type_name, values", [
    ("TimeSeries", {"units": "mm"}),
    ("TimeSeries", {"interpolation": "linear"}),
    ("Expression", {"output_units": "mm"}),
    ("Splitter", {"units": "mm"}),
    ("Allocator", {"units": "mm"}),
    ("LookupTable", {"units": "mm"}),
])
def test_what_is_wrong_already_is_no_reason(type_name, values):
    """Values are set one at a time, and these are wrong when they are new."""
    element = ELEMENT_TYPES[type_name]("Elm")
    graph, wrong = model(element), [error.message for error in element.validate()]
    assert wrong != []
    assert editing.set_parameters(graph, element.id, values) == []
    assert element.parameters().items() >= values.items()
    assert [error.message for error in element.validate()] == wrong     # the list of problems still has it

    series = TimeSeries("Rain", data=[[0, 1], [0, 2]])      # from a file
    graph  = model(series)
    assert editing.set_parameters(graph, series.id, {"units": "mm"}) == []
    assert series.output_ports["value"].units == "mm" and series.data == [[0, 1], [0, 2]]


def test_a_new_reason_is_one():
    series = TimeSeries("Rain", data=[[0, 1], [0, 2]])
    store  = WaterStore("Tank", initial_storage=3.0, lower_bound=5.0, upper_bound=1.0)
    graph  = model(series, store)
    values = {"data": [[0, 1], [1, 2], [1, 3]]}
    assert editing.parameters_problem(graph, series.id, values) == (
        "Time values must be strictly increasing (row 3)")
    with pytest.raises(editing.EditError):
        editing.set_parameters(graph, series.id, values)
    assert series.data == [[0, 1], [0, 2]]

    assert editing.set_parameters(graph, store.id, {"initial_storage": 7.0}) == []
    assert editing.parameters_problem(graph, store.id, {"upper_bound": 6.0}) == (
        "Initial storage (7) must be from 5 to 6")
    assert editing.set_parameters(graph, store.id, {"upper_bound": 9.0}) == []
    assert store.validate() == [] and (store.initial_storage, store.upper_bound) == (7.0, 9.0)


@pytest.mark.parametrize("wrong, values, reason", [
    (TimeSeries("Elm", data=[[0, 1], [0, 2]]), {"data": [[5, 1], [4, 2]]},
     "Time values must be strictly increasing (row 2)"),
    (TimeSeries("Elm", data=[[0, 1], [1, NAN]]), {"data": [[0, 7], [1, NAN]]},
     "Row 2 must have a number for its time and for its value"),
    (Reservoir("Elm", bathymetry=[[0, 0], [0, 1], [1, 5]]), {"bathymetry": [[0, 0], [1, 1], [1, 5]]},
     "Elevations must be strictly increasing"),
    (Reservoir("Elm", bathymetry=[[0, 5], [1, 4]]), {"bathymetry": [[0, 5], [1, 6], [2, 3]]},
     "Volumes must be non-decreasing with elevation"),
])
def test_a_table_that_stays_wrong_is_not_taken(wrong, values, reason):
    """Though it is so in the same words as before. Its units can still be set."""
    element = copy.deepcopy(wrong)
    graph, before = model(element), repr(element.to_dict())
    assert editing.parameters_problem(graph, element.id, values) == reason
    with pytest.raises(editing.EditError):
        editing.set_parameters(graph, element.id, values)
    assert repr(element.to_dict()) == before
    units = {"units": "mm"} if isinstance(element, TimeSeries) else {"volume_units": "GL"}
    assert editing.set_parameters(graph, element.id, units) == []
    assert element.parameters().items() >= units.items()


def test_what_is_wrong_with_a_table_by_itself():
    """The check of the element says the same of the table that it has."""
    empty, late = "Time series must have at least one row", "Time values must be strictly increasing (row 2)"
    series, dam = TimeSeries("Rain", data=[[0, 1], [0, 2]]), Reservoir("Dam", bathymetry=[[2, 5], [2, 9], [3, 1]])
    assert series.table_problem("data", series.data) == late and series.table_problem("data", [[0, 1]]) == ""
    assert series.table_problem("data", []) == empty
    assert [error.message for error in series.validate()] == [f"'Rain': {late}"]
    both = ["Elevations must be strictly increasing", "Volumes must be non-decreasing with elevation"]
    assert dam.table_problem("bathymetry", dam.bathymetry) == both[0]
    assert dam.table_problem("bathymetry", [[1, 5], [2, 4]]) == both[1]
    assert dam.table_problem("bathymetry", []) == dam.table_problem("bathymetry", [[3, 5], [2, 4, None]]) == ""
    assert [error.message for error in dam.validate()] == [f"'Dam': {problem}" for problem in both]
    assert Constant("Rain").table_problem("data", []) == ""


@pytest.mark.parametrize("element, key, rows, reason", [
    (TimeSeries("Elm"), "data", [], "Time series must have at least one row"),
    (TimeSeries("Elm", data=[[0, 1], [0, 2]]), "data", [[0, 1], [0, 2]],
     "Time values must be strictly increasing (row 2)"),
    (Reservoir("Elm", bathymetry=[[None, 5]]), "bathymetry", [[None, 5, None]],
     "Bathymetry, row 1: Elevation must be a number"),
    (Splitter("Elm", outlets=[["A", 0.8], ["B", 0.4]]), "outlets", [["A", 0.7], ["B", 0.5]],
     "Outlets: The shares add up to 1.2, and must not be more than 1"),
    (LookupTable("Elm"), "points", [], "Points must have at least one row"),
    (Pool("Elm", lower=5, initial=0), "outlets", [["Town", 1, 5]], ""),     # the other values are not looked at
    (TimeSeries("Elm"), "data", [[0, 1]], ""),
])
def test_what_is_wrong_with_a_table_that_need_not_change(element, key, rows, reason):
    """Unlike that of the other values, a reason counts also if the element has it already."""
    element = copy.deepcopy(element)
    assert editing.table_problem(model(element), element.id, key, rows) == reason


def test_values_are_the_same_if_they_are_written_the_same():
    for value in (2, 2.0, True, None, "a", [], [[1, 2.0], [None, "a"]], [[NAN]], NAN):
        assert is_same(value, copy.deepcopy(value))
    for first, second in ((True, 1), (2, 2.0), ([[1]], [[True]]), ([[1, 2]], [[1, 2.0]]), ([[1]], [[1], [2]]),
                          ([[1], [2]], [[1], [3]]), ([], None)):
        assert not is_same(first, second) and not is_same(second, first)


def test_a_volume_of_a_reservoir_below_zero_is_refused():
    new = Reservoir("New")
    graph = model(new)
    for key, label in (("min_volume", "Minimum volume"), ("initial_volume", "Initial volume")):
        lake = Reservoir("Lake", initial_volume=5.0, min_volume=-9.0)
        assert editing.parameters_problem(model(lake), lake.id, {key: -1.0}) == f"{label} must be 0 or more"
    assert editing.parameters_problem(graph, new.id, {"min_volume": -1.0}) == "Minimum volume must be 0 or more"
    assert editing.parameters_problem(graph, new.id, {"max_volume": -1.0}) != ""

    old = Reservoir("Old", initial_volume=-2.0, min_volume=-5.0, max_volume=-1.0)
    graph = model(old)
    assert old.validate() == []
    assert editing.set_parameters(graph, old.id, old.parameters() | {"flow_units": "ML/day"}) == []
    assert editing.set_parameters(graph, old.id, {"max_volume": 5.0}) == []
    assert (old.initial_volume, old.min_volume, old.max_volume) == (-2.0, -5.0, 5.0)


@pytest.mark.parametrize("rows", [
    [["Town", -1, 5], ["Farm", 1, ""]],     # what a file cannot have
    [["Town", -1, 5], ["Town", 1, 5]],      # two links would lead to one input
])
def test_an_old_reason_hides_none_that_would_break_the_file(rows):
    """The check stops at the first thing that is wrong in a table, here in row 1 from the start."""
    share = Allocator("Share", demands=[["Town", -1, 5], ["Farm", 1, 5]])
    one, two = Constant("One"), Constant("Two")
    graph = model(share, one, two)
    editing.link(graph, one.id, "value", share.id, "Town_demand")
    editing.link(graph, two.id, "value", share.id, "Farm_demand")
    before = snapshot.take(graph, run_settings(2))
    assert editing.parameters_problem(graph, share.id, {"demands": rows}) == (
        "Demands, row 1: Priority must be 1 or more")
    with pytest.raises(editing.EditError):
        editing.set_parameters(graph, share.id, {"demands": rows}, [0, 1])
    assert snapshot.take(graph, run_settings(2)) == before


def test_an_old_reason_hides_no_wrong_name_of_an_outlet():
    """The names are looked at only once every value is right, and here the way of sharing is not."""
    weir  = Splitter("Weir", mode="halves", outlets=[["Town", 0.1], ["Farm", 0.2]])
    graph = model(weir)
    assert len(weir.validate()) == 1
    assert editing.parameters_problem(graph, weir.id, {"outlets": [["Town", 0.1], ["town", 0.2]]}) == (
        "Outlets, row 2 (town): Name is already used in row 1, even if capital letters differ")
    assert editing.set_parameters(graph, weir.id, {"outlets": [["Town", 0.1], ["Mill", 0.2]]}) == []
    assert list(weir.output_ports) == ["Town", "Mill", "remainder"]


def test_one_wrong_value_does_not_take_the_place_of_another():
    river = Routing("Reach", days=-2)
    share = Allocator("Share", demands=[["Town", -1, 5], ["Farm", 1, 5]])
    graph = model(river, share)
    assert editing.parameters_problem(graph, river.id, {"days": -1}) == "Travel time (days) must be 0 or more"
    with pytest.raises(editing.EditError):
        editing.set_parameters(graph, river.id, {"days": -1})
    assert river.days == -2
    assert editing.set_parameters(graph, river.id, {"days": 3}) == [] and river.days == 3

    demands = [["Town", -1, 5], ["Farm", 1, 8]]
    assert editing.parameters_problem(graph, share.id, {"demands": demands}) == (
        "Demands, row 1: Priority must be 1 or more")
    assert editing.set_parameters(graph, share.id, {"units": "ML"}) == []       # the table stays as it is
    demands[0][1] = 1
    assert editing.set_parameters(graph, share.id, {"demands": demands}) == []
    assert share.demands == demands and share.validate() == []


def test_units_of_a_file_that_are_not_in_the_list_can_stay():
    lake = Reservoir("Lake", volume_units="gal")
    graph = model(lake)
    assert editing.set_parameters(graph, lake.id, lake.parameters() | {"initial_volume": 5.0}) == []
    assert lake.volume_units == "gal" and lake.initial_volume == 5.0


# ── The next run ──────────────────────────────────────────────────────────────

def test_a_run_uses_the_new_table():
    series, lake = TimeSeries("Rain", data=[[0, 1], [1, 2]]), Reservoir(
        "Lake", initial_volume=5.0, bathymetry=[[0, 0, 1], [10, 10, 1]])
    graph = model(series, lake, Expression("Double", "Rain * 2"))
    for name, port in (("Rain", "value"), ("Double", "value"), ("Lake", "level"), ("Lake", "area")):
        chart = TimeHistoryResult(f"{name}_{port}")
        editing.add(graph, chart)
        editing.link(graph, graph.get_element_by_name(name).id, port, chart.id, "series_1")

    def run():
        results = SimulationRunner(graph, run_settings(2)).run()
        return [list(series_of(results, name, port)[:2])
                for name, port in (("Rain", "value"), ("Double", "value"), ("Lake", "level"), ("Lake", "area"))]

    assert run() == [[1, 2], [2, 4], [5, 5], [1, 1]]
    editing.set_parameters(graph, series.id, {"data": [[0, 7], [1, 8]]})
    editing.set_parameters(graph, lake.id, {"bathymetry": [[0, 0, 3], [20, 10, 3]]})
    editing.set_parameters(graph, graph.get_element_by_name("Double").id, {"formula": "Rain * 3"})
    assert series.get_value_at(0.0) == 7
    assert lake.get_level_at(5.0) == 10 and lake.get_area_at(5.0) == 3
    assert run() == [[7, 8], [21, 24], [10, 10], [3, 3]]


def test_a_curve_without_areas_forgets_those_it_had():
    lake = Reservoir("Lake", bathymetry=[[0, 0, 1], [10, 10, 1]])
    assert lake.get_area_at(5.0) == 1
    lake.set_parameters({"bathymetry": [[0, 0], [10, 10]]})
    assert lake.get_area_at(5.0) == 0


@pytest.mark.parametrize("type_name", OLDER)
def test_an_unknown_key_changes_nothing(type_name):
    element = made(type_name)
    graph, before = model(element), element.parameters()
    key = element.FIELDS[-1].key
    for values in ({key: None, "colour": 1}, {"data_type": "instantaneous"}):
        with pytest.raises(TypeError):
            editing.set_parameters(graph, element.id, values)
        with pytest.raises(TypeError):
            element.set_parameters(values)
        assert element.parameters() == before


# ── The tables that stay as they are ──────────────────────────────────────────

WITH_A_TABLE = [name for name, cls in ELEMENT_TYPES.items() if any(field.kind == "table" for field in cls.FIELDS)]
WRONG = {"number": "x", "integer": "x", "text": 5, "choice": "none of them", "yes_no": "x", "formula": "1 +"}


def rows_of(field):
    """Rows that the table of a field can have, one as a damaged file has it if a cell can be left out."""
    def cell(column, n):
        if column.kind == "text":
            return f"Out{n}"
        return str(n) if column.kind == "formula" else min((column.low or 0) + n, column.high or math.inf)

    rows = [[cell(column, n) for column in field.columns] for n in range(len(field.row_labels) or 3)]
    for c, column in enumerate(field.columns):
        if column.optional:
            rows[1][c] = NAN
    return rows


def another(field, value):
    """A value for this field that is right, and not the one that it has."""
    if field.kind == "choice":
        return next(option for option, _ in field.options if option != value)
    if field.kind == "yes_no":
        return not value
    if field.kind in ("number", "integer"):
        lowest = field.low or 0
        return lowest if value != lowest else lowest + 1
    return "2" if field.kind == "formula" else "mm"


@pytest.mark.parametrize("type_name", WITH_A_TABLE)
def test_another_value_leaves_the_tables_alone(type_name):
    """Also while it is only looked at, and where it is refused: they are shared with what is checked then."""
    cls    = ELEMENT_TYPES[type_name]
    tables = {field.key: rows_of(field) for field in cls.FIELDS if field.kind == "table"}
    others = [field for field in cls.FIELDS if field.kind != "table"]
    refused, taken = [], []
    for field in others:
        element = cls("Elm", **copy.deepcopy(tables))
        graph   = model(element)
        written = repr(tables)      # with the kinds of the numbers
        before  = snapshot.take(graph, run_settings(1))

        def assert_as_before():
            assert repr({key: getattr(element, key) for key in tables}) == written
            restored, _ = snapshot.restore(before)
            assert snapshot.take(restored, run_settings(1)) == before

        for value in (WRONG[field.kind], another(field, getattr(element, field.key))):
            problem = editing.parameters_problem(graph, element.id, {field.key: value})
            assert_as_before()
            assert snapshot.take(graph, run_settings(1)) == before
            if problem:
                with pytest.raises(editing.EditError):
                    editing.set_parameters(graph, element.id, {field.key: value})
                assert snapshot.take(graph, run_settings(1)) == before
                refused.append(field.key)
            else:
                editing.set_parameters(graph, element.id, {field.key: value})
                taken.append(field.key)
                before = snapshot.take(graph, run_settings(1))
            assert_as_before()
    assert not others or refused and taken


def test_new_units_of_a_long_series_are_set_as_fast_as_it_is_kept_for_undo():
    """
    The two are timed here side by side, so that a slow machine is no reason to fail. The garbage
    collector is off meanwhile, as its turn depends on what the tests before have left, not on the edit.
    """
    rain  = TimeSeries("Rain", data=[[n / 24, 1.0] for n in range(100_000)])
    graph = model(rain)

    def best_of_three(act):
        taken = []
        for n in range(3):
            start = time.perf_counter()
            act(n)
            taken.append(time.perf_counter() - start)
        return min(taken)

    collecting = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        keep = best_of_three(lambda n: snapshot.take(graph, run_settings(1)))
        edit = best_of_three(lambda n: editing.set_parameters(graph, rain.id, {"units": f"mm{n}"}))
    finally:
        if collecting:
            gc.enable()
    assert rain.units == "mm2"
    assert edit < 1.25 * keep, f"{1000 * edit:.0f} ms, and {1000 * keep:.0f} ms for the undo state"
