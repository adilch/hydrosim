"""Selector: the first formula whose condition is true."""
import logging

import pytest

from hydrosim.engine.parser import ExpressionParser
from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, Selector, Splitter
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import compute_steps, run_element

CASES = [["Storage < 20", "0"], ["Storage < 50 and Rain > 0", "Rain * 2"]]


def warnings(caplog):
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]


@pytest.mark.parametrize("storage, rain, expected", [(10, 5, 0), (30, 5, 10), (30, 0, 10.5), (90, 5, 10.5)])
def test_selector(storage, rain, expected):
    pick = Selector("Pick", cases=CASES, otherwise="10.5")
    assert run_element(pick, {"Storage": [storage], "Rain": [rain]}) == {"value": [expected]}


def test_the_first_true_case_counts():
    pick = Selector("Pick", cases=[["x > 1", "1"], ["x > 2", "2"], ["x > 0", "3"]], otherwise="4")
    assert run_element(pick, {"x": [3, 1, 0]}) == {"value": [1, 3, 4]}


def test_only_the_chosen_formula_is_worked_out(caplog):
    pick = Selector("Pick", cases=[["x > 0", "log(x)"]], otherwise="5")
    assert run_element(pick, {"x": [0]}) == {"value": [5]}
    assert warnings(caplog) == []


def test_no_condition_after_the_first_true_one_is_worked_out(caplog):
    pick = Selector("Pick", cases=[["x < 1", "7"], ["log(x) > 0", "8"]], otherwise="sqrt(0 - 1)")
    assert run_element(pick, {"x": [0, 3]}) == {"value": [7, 8]}
    assert warnings(caplog) == []


def test_without_cases_it_is_the_otherwise():
    assert run_element(Selector("Pick", otherwise="t * 2"), {}, steps=3) == {"value": [0, 2, 4]}
    assert run_element(Selector("Pick"), {}, steps=1) == {"value": [0]}


def test_the_result_is_always_a_number():
    """A comparison gives yes or no in a formula."""
    pick = Selector("Pick", cases=[["x > 1", "x > 0"]], otherwise="x > 0")
    assert repr(compute_steps(pick, {"x": [2.0, 0.0, 1.0]})) == "{'value': [1.0, 0.0, 1.0]}"


@pytest.mark.parametrize("condition, is_true", [
    ("1", True), ("0", False), ("x", True), ("0 - x", True), ("x / 0", False), ("x > 1 or x / 0", True)])
def test_what_counts_as_true(condition, is_true):
    """As in if_(): everything but 0. A division by 0 is 0, as in every formula."""
    pick = Selector("Pick", cases=[[condition, "1"]])
    assert run_element(pick, {"x": [2]} if pick.input_ports else {}, steps=1) == {"value": [is_true]}


def test_formulas_that_fail(caplog):
    """As in an Expression: 0, and a line in the log, here with the place of the formula."""
    pick = Selector("Pick", cases=[["log(x) > 0", "1"], ["x < 1", "sqrt(x - 1)"]], otherwise="log(x - 2)")
    assert run_element(pick, {"x": [0, 2]}) == {"value": [0, 1]}
    caplog.clear()
    assert run_element(pick, {"x": [0, 1]}) == {"value": [0, 0]}
    of_a_selector = warnings(caplog)
    caplog.clear()
    run_element(Expression("Pick", "log(x)"), {"x": [0]})
    (of_an_expression,) = warnings(caplog)
    reason = of_an_expression.removeprefix("Expression 'Pick' at t=0.000: ")
    assert of_a_selector[0] == f"Selector 'Pick', Cases, row 1, If at t=0.000: {reason}"
    assert reason.endswith(" — using 0.0")
    assert [text.partition(":")[0] for text in of_a_selector] == [
        "Selector 'Pick', Cases, row 1, If at t=0.000", "Selector 'Pick', Cases, row 2, Then at t=0.000",
        "Selector 'Pick', Otherwise at t=1.000"]


def test_inputs_are_the_names_in_all_formulas():
    pick = Selector("Pick", cases=[["Dam.Town > Rain", "Dam.Town"], ["rain > t", "max(Snow, 1)"]],
                    otherwise="Rain + Dam")
    assert list(pick.input_ports) == ["Dam.Town", "Rain", "rain", "Snow", "Dam"]
    assert all(port.required for port in pick.input_ports.values())
    pick.set_parameters({"cases": [], "units": "ML"})
    assert list(pick.input_ports) == ["Rain", "Dam"]
    assert {port.name: port.units for port in pick.output_ports.values()} == {"value": "ML"}


def test_formulas_in_order():
    pick = Selector("Pick", cases=CASES, otherwise="1")
    assert pick.formulas() == ["Storage < 20", "0", "Storage < 50 and Rain > 0", "Rain * 2", "1"]
    pick.set_formulas(["a", "b", "c", "d", "e"])
    assert pick.cases == [["a", "b"], ["c", "d"]] and pick.otherwise == "e"
    assert list(pick.input_ports) == ["a", "b", "c", "d", "e"]
    assert CASES[0] == ["Storage < 20", "0"]
    with pytest.raises(ValueError):
        pick.set_formulas(["a"])
    assert pick.formulas() == ["a", "b", "c", "d", "e"]


def test_formulas_of_other_elements():
    x = Expression("X", "Rain * 2")
    assert x.formulas() == ["Rain * 2"]
    x.set_formulas(["Snow"])
    assert x.formula == "Snow" and list(x.input_ports) == ["Snow"]
    assert Constant("C").formulas() == Splitter("W").formulas() == []
    Constant("C").set_formulas([])
    with pytest.raises(ValueError):
        Constant("C").set_formulas(["1"])


@pytest.mark.parametrize("cases, otherwise, expected", [
    (None, "Rain", ["Rain"]), ("abc", None, []), ([["Rain"], 5, [None, "Snow"], ["a", "b", "c"]], 7, ["Rain", "Snow", "a", "b"]),
    ([["Rain > (", "Snow"]], "0", ["Snow"]),
])
def test_damaged_values(cases, otherwise, expected):
    """What a file can hold is refused, but does not stop the window."""
    pick = Selector("Pick", cases=cases, otherwise=otherwise)
    assert list(pick.input_ports) == expected and pick.validate() and pick.summary()
    pick.set_formulas([f"{text} " for text in pick.formulas()])
    assert list(pick.input_ports) == expected
    assert Selector.from_dict(pick.to_dict()).to_dict() == pick.to_dict()


@pytest.mark.parametrize("values, message", [
    ({"cases": [["1", "2"], ["x >", "2"]]}, "'Pick': Cases, row 2, If: "),
    ({"cases": [["1", ""]]}, "'Pick': Cases, row 1, Then: Formula is empty"),
    ({"cases": [["1", 5]]}, "'Pick': Cases, row 1: Then must be a formula"),
    ({"otherwise": ""}, "'Pick': Otherwise: Formula is empty"),
])
def test_what_cannot_be_used(values, message):
    (error,) = Selector("Pick", **values).validate()[:1]
    assert error.message.startswith(message)


def test_summary():
    assert Selector("Pick", cases=CASES).summary() == "2 cases"
    assert Selector("Pick", cases=CASES[:1]).summary() == "1 case"
    assert Selector("Pick").summary() == "no cases"


def test_the_model_check_names_what_is_missing():
    graph, pick = ModelGraph(), Selector("Pick", cases=CASES)
    rain, storage = Constant("Rain"), Constant("Storage")
    for element in (rain, storage, pick):
        editing.add(graph, element)
    assert ModelValidator(graph).validate_all() == []
    editing.delete(graph, [rain.id])
    messages = [error.message for error in ModelValidator(graph).validate_all()]
    assert "'Pick': formula references unknown element 'Rain'" in messages
    assert not any("Storage" in message for message in messages)


def test_formulas_are_prepared_once_in_a_run(monkeypatch):
    """And not on the element, so that runs cannot disturb each other."""
    pick, made = Selector("Pick", cases=CASES), []
    before, prepare = vars(pick).copy(), ExpressionParser.__init__
    monkeypatch.setattr(ExpressionParser, "__init__",
                        lambda self, *args: (made.append(args[0]), prepare(self, *args))[1])
    run_element(pick, {"Storage": [10] * 50, "Rain": [1] * 50})
    assert sorted(made) == sorted(pick.formulas())
    assert vars(pick).keys() == before.keys()
