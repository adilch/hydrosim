"""Splitter: one flow divided among outlets."""
import math

import pytest

from hydrosim.model import editing
from hydrosim.model.base import ModelFileError, SimState
from hydrosim.model.elements import Constant, Expression, Splitter
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_element, run_graph, run_settings


def messages(**parameters):
    return [e.message for e in Splitter("Weir", **parameters).validate()]


@pytest.mark.parametrize("mode, outlets, inflow, expected", [
    ("share",  [["A", 0.2], ["B", 0.3]],            100, {"A": 20, "B": 30, "remainder": 50}),
    ("share",  [["A", 0.2], ["B", 0.3]],            -10, {"A": -2, "B": -3, "remainder": -5}),
    ("amount", [["A", 30], ["B", 50], ["C", 40]],   100, {"A": 30, "B": 50, "C": 20, "remainder": 0}),
    ("amount", [["A", 30]],                          45, {"A": 30, "remainder": 15}),
    ("amount", [["A", 30]],                         -10, {"A": 0, "remainder": -10}),
])
def test_splitter(mode, outlets, inflow, expected):
    out = run_element(Splitter("Weir", mode=mode, outlets=outlets), {"inflow": [inflow]})
    assert {k: v[0] for k, v in out.items()} == pytest.approx(expected)


THIRDS = [["A", 1 / 3], ["B", 1 / 3], ["C", 1 / 3]]
TENTHS = [[f"T{n}", 0.1] for n in range(10)]        # 0.9999999999999999
OVER   = [["A", 0.7], ["B", 0.2], ["C", 0.1 + 1e-12]]
TYPED  = [["A", 0.3333333333], ["B", 0.3333333333], ["C", 0.3333333333]]
MOST   = [["A", 0.5], ["B", 0.500000001]]           # as far above 1 as is accepted


@pytest.mark.parametrize("mode, outlets", [
    ("share", THIRDS), ("share", TENTHS), ("share", OVER), ("share", TYPED),
    ("share", MOST), ("share", [["A", 1]]),
    ("share", [["A", 0]]), ("share", [["A", 0.15], ["B", 0.35], ["C", 0.123]]),
    ("amount", [["A", 0.1], ["B", 0.2], ["C", 7]]), ("amount", [["A", 0]]),
])
@pytest.mark.parametrize("dt", [0.25, 1, 2])
def test_no_water_is_made_or_lost(mode, outlets, dt):
    inflow = [0.0, 1e-9, 0.3, 1.1, 100 / 3, 1e12, -7.7]
    out = run_element(Splitter("Weir", mode=mode, outlets=outlets), {"inflow": inflow}, dt=dt)
    for step, flow in enumerate(inflow):
        parts = [series[step] for series in out.values()]
        assert sum(parts) == pytest.approx(flow, rel=1e-9, abs=0)
        assert all(part * flow >= 0 for part in parts)      # never against the inflow


@pytest.mark.parametrize("outlets", [THIRDS, TENTHS, OVER, TYPED, MOST, [["A", 1]]])
def test_nothing_remains_of_whole_shares(outlets):
    splitter = Splitter("Weir", outlets=outlets)
    assert splitter.validate() == []
    remainder = run_element(splitter, {"inflow": [100, 0.7, -3]})["remainder"]
    assert repr(remainder) == "[0.0, 0.0, 0.0]"     # and not -0.0


@pytest.mark.parametrize("parameters, message", [
    (dict(outlets=[["A", 0.7], ["B", 0.4]]), "Outlets: The shares add up to 1.1, and must not be more than 1"),
    (dict(outlets=[["A", 0.5], ["B", 0.5001]]), "Outlets: The shares add up to 1.0001, and must not be more than 1"),
    (dict(outlets=[["A", -0.1]]), "Outlets, row 1: Share must be 0 or more"),
    (dict(outlets=[["A", -0.1]], mode="amount"), "Outlets, row 1: Amount must be 0 or more"),
    (dict(outlets=[["A", ""]], mode="amount"), "Outlets, row 1: Amount needs a number"),
    (dict(), "Outlets must have at least one row"),
    (dict(mode="half", outlets=[["A", 1]]), "Method must be one of: By share, By amount"),
])
def test_refused(parameters, message):
    assert messages(**parameters) == [f"'Weir': {message}"]


def test_a_file_is_refused_in_the_same_words():
    graph = ModelGraph()
    graph.add_element(Splitter("Weir", mode="amount", outlets=[["A", "much"]]))
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.from_dict(ModelSerialiser.to_dict(graph, run_settings(1)))
    assert str(error.value).endswith("Outlets, row 1: Amount must be a number")


def test_amounts_can_add_up_to_anything():
    assert messages(mode="amount", outlets=[["A", 0.7], ["B", 400]]) == []


@pytest.mark.parametrize("names", [["2nd"], ["max"], ["a b"], ["remainder"], ["inflow"], ["x_demand"], ["Town", "town"], [""]])
def test_bad_outlet_names(names):
    (message,) = messages(outlets=[[name, 0.1] for name in names])
    assert message.startswith(f"'Weir': Outlets, row {len(names)}") and names[-1] in message


@pytest.mark.parametrize("names, reason", [
    (["Farm", "2nd"], "row 2 (2nd): Name must start with a letter/underscore and contain only "
                      "letters, digits, underscores"),
    (["max"], "row 1 (max): Name 'max' has its own meaning in formulas and cannot be used"),
    (["__A"], "row 1 (__A): Name must not start with two underscores"),
    (["Remainder"], "row 1 (Remainder): Name is already used for another input or output"),
    (["INFLOW"], "row 1 (INFLOW): Name is already used for another input or output"),
    (["Town_Demand"], "row 1 (Town_Demand): Name must not end in _demand"),
    (["Town", "Farm", "town"], "row 3 (town): Name is already used in row 1, even if capital letters differ"),
    (["", "Farm"], "row 1: Name is required"),
])
def test_the_reason_against_a_name(names, reason):
    assert messages(outlets=[[name, 0.1] for name in names]) == [f"'Weir': Outlets, {reason}"]


@pytest.mark.parametrize("name", ["real", "storage", "Weir", "in_1", "demand", "_Town", "Ab_9"])
def test_good_outlet_names(name):
    assert messages(outlets=[[name, 0.1]]) == []


def test_ports_and_summary():
    splitter = Splitter("Weir", outlets=[["Town", 0.2], ["Farm", 0.3]], units="ML/d")
    assert splitter.outlet_names() == ["Town", "Farm"]
    assert {p.name: (p.units, p.required) for p in splitter.input_ports.values()} == {"inflow": ("ML/d", True)}
    assert {p.name: p.units for p in splitter.output_ports.values()} == dict.fromkeys(
        ["Town", "Farm", "remainder"], "ML/d")
    assert splitter.summary() == "2 outlets by share"
    assert Splitter("Weir", mode="amount", outlets=[["Town", 5]]).summary() == "1 outlet by amount"


@pytest.mark.parametrize("outlets", [None, 5, "abc", [5], [[]], [[None, 1]], [[5, 1]], [["", 1]], [{}], {}])
def test_a_damaged_table_gives_no_outlets(outlets):
    splitter = Splitter("Weir", outlets=outlets)
    assert splitter.outlet_names() == [] and list(splitter.output_ports) == ["remainder"]
    assert splitter.validate() and splitter.summary() is not None


def test_an_outlet_called_real():
    """Every number in Python has a "real" of its own."""
    graph = ModelGraph()
    feed = Constant("Feed", 100)
    weir = Splitter("Weir", outlets=[["Town", 0.2], ["real", 0.3]])
    x = Expression("X", "Weir + Weir.real")
    for element in (feed, weir, x):
        editing.add(graph, element)
    editing.link(graph, feed.id, "value", weir.id, "inflow")
    assert run_graph(graph, run_settings(1), [(x, "value")]) == [[pytest.approx(50)]]


def test_a_new_one_names_what_is_missing():
    graph, weir, feed = ModelGraph(), Splitter("Weir"), Constant("Feed", 1)
    for element in (weir, feed):
        editing.add(graph, element)
    editing.link(graph, feed.id, "value", weir.id, "inflow")
    assert [e.message for e in ModelValidator(graph).validate_all()] == ["'Weir': Outlets must have at least one row"]


def test_an_inflow_that_is_no_number_stays_one():
    """It must not turn into a flow of 0 without a word."""
    for mode in ("share", "amount"):
        splitter, state = Splitter("Weir", mode=mode, outlets=[["A", 0.5]]), SimState(0, 1, 0, {}, {})
        splitter.compute(state, {"inflow": math.nan})
        assert math.isnan(state.get(splitter.id, "remainder"))
