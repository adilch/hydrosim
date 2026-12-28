"""Changes to a model (hydrosim.model.editing)."""
import copy
import json

import pytest

from hydrosim.engine.parser import MOST_CHARACTERS
from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing, snapshot
from hydrosim.model.base import BREAK_A_LOOP, Connection, SimulationSettings
from hydrosim.model.elements import ELEMENT_TYPES, LookupTable, RandomValue, Routing, Schedule, Switch
from hydrosim.model.elements.constant    import Constant
from hydrosim.model.elements.expression  import Expression
from hydrosim.model.elements.lag         import Lag
from hydrosim.model.elements.reservoir   import Reservoir
from hydrosim.model.elements.selector    import Selector
from hydrosim.model.elements.splitter    import Splitter
from hydrosim.model.elements.sum         import Sum
from hydrosim.model.elements.timehistory import TimeHistoryResult
from hydrosim.model.elements.waterstore  import WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_graph, run_settings, words_of_a_programmer
from tests.test_elements.test_field_element import Dam, Sample
from tests.test_model.test_examples import EXAMPLES


def model(**formulas):
    """Constants Rain, Rainfall, Max and store S; one Expression per keyword, inputs linked by hand.
    Returns the graph and the first Expression."""
    g = ModelGraph()
    for name in ("Rain", "Rainfall", "Max"):
        g.add_element(Constant(name=name, value=1.0))
    g.add_element(WaterStore(name="S"))
    expressions = []
    for name, formula in formulas.items():
        x = Expression(name=name, formula=formula)
        g.add_element(x)
        expressions.append(x)
        for port in x.input_ports:
            source_name, _, output = port.partition(".")
            source = g.get_element_by_name(source_name)
            if source is None:
                continue  # an unknown name stays unlinked
            output = output or ("storage" if source.is_stock() else "value")
            g.add_connection(Connection("", source.id, output, x.id, port))
    return g, expressions[0]


def _sources(g, element):
    return {c.id: (c.from_element_id, c.from_port_name)
            for c in g.get_connections_to(element.id)}


def _link_ports(g, element):
    return {c.to_port_name for c in g.get_connections_to(element.id)}


def inputs(g, x):
    """{input: (source name, output)} for the linked inputs of x."""
    return {c.to_port_name: (g.get_element(c.from_element_id).name, c.from_port_name)
            for c in g.get_connections_to(x.id)}


def by_name(g, name):
    return g.get_element_by_name(name)


def state(g):
    """Everything about a model that an edit could change."""
    settings = SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
    data = ModelSerialiser.to_dict(g, settings)
    ports = {el.id: list(el.all_ports) for el in g.elements.values()}
    return data["elements"], data["connections"], ports, set(g._nx_graph.edges)


def reopened(g):
    """state() after the model was saved and opened, which undo and a run do too."""
    settings = SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
    return state(snapshot.restore(snapshot.take(g, settings))[0])


def refused(g, edit, *args):
    """The message of an edit that must be refused and must change nothing."""
    before = state(g)
    with pytest.raises(editing.EditError) as caught:
        edit(g, *args)
    assert state(g) == before
    return str(caught.value)


# ── Renaming ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("old, new, before, after", [
    ("Rain", "Wet", "Rain * 2 + Rainfall", "Wet * 2 + Rainfall"),
    ("Rain", "Wet", "rain * 2", "Wet * 2"),
    ("Max", "Top", "max(Max, 1)", "max(Top, 1)"),
    ("S", "Lake", "S.overflow + S", "Lake.overflow + Lake"),
])
def test_rename_updates_formulas_and_keeps_links(old, new, before, after):
    g, x = model(X=before)
    links = _sources(g, x)
    editing.rename(g, g.get_element_by_name(old).id, new)
    assert x.formula == after
    assert _sources(g, x) == links
    assert _link_ports(g, x) == set(x.input_ports)


def test_rename_updates_every_expression():
    g, x = model(X="Rain * 2", Y="1 + Rain")
    y = g.get_element_by_name("Y")
    editing.rename(g, g.get_element_by_name("Rain").id, "Wet")
    assert (x.formula, y.formula) == ("Wet * 2", "1 + Wet")
    assert _link_ports(g, y) == set(y.input_ports) == {"Wet"}


def test_rename_merges_two_spellings():
    g, x = model(X="rain + Rain")
    first = g.get_connections_to(x.id)[0]
    editing.rename(g, g.get_element_by_name("Rain").id, "Wet")
    assert x.formula == "Wet + Wet"
    assert list(x.input_ports) == ["Wet"]
    assert [c.id for c in g.get_connections_to(x.id)] == [first.id]
    assert g.get_execution_order()[-1] is x


@pytest.mark.parametrize("formula, by_hand, new, left, removed", [
    # In both spellings it is Rain, but one of the two reads something else
    ("Rain + rain", {"rain": "Max"}, "Wet", {}, ["Wet.value → X", "Max.value → X"]),
    ("rain + Rain", {"rain": "Max"}, "Wet", {}, ["Wet.value → X", "Max.value → X"]),
    ("Rain + rain", {"rain": "Max"}, "RAIN", {}, ["RAIN.value → X", "Max.value → X"]),
    ("Rain + rain", {"Rain": None, "rain": "Max"}, "Wet", {}, ["Max.value → X"]),
    ("Rain + rain", {"Rain": "Rainfall", "rain": "Max"}, "Wet", {}, ["Max.value → X", "Rainfall.value → X"]),
    # So does the input that had the new name already
    ("Rain + Wet", {"Wet": "Max"}, "Wet", {}, ["Wet.value → X", "Max.value → X"]),
    ("Rain + Wet", {"Rain": None, "Wet": "Max"}, "Wet", {}, ["Max.value → X"]),
    ("Rain + Wet", {"Rain": "Max"}, "Wet", {}, ["Max.value → X"]),
    # They read the same, and one link is for both
    ("Rain + rain", {"Rain": "Max", "rain": "Max"}, "Wet", {"Wet": ("Max", "value")}, []),
    ("Rain + Wet", {"Wet": "Rain"}, "Wet", {"Wet": ("Wet", "value")}, []),
    ("Rain + rain", {"rain": None}, "Wet", {"Wet": ("Wet", "value")}, []),
    # They stay two
    ("Rain + S.overflow", {"Rain": "Max"}, "Wet", {"Wet": ("Max", "value"), "S.overflow": ("S", "overflow")}, []),
])
def test_rename_of_inputs_that_become_one_but_read_two_outputs(formula, by_hand, new, left, removed):
    """No formula reads another value than before without a word."""
    g, x = model(X=formula)
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id) if c.to_port_name in by_hand])
    for port, source in by_hand.items():
        if source:
            editing.link(g, by_name(g, source).id, "value", x.id, port)
    assert sorted(editing.rename(g, by_name(g, "Rain").id, new)) == sorted(removed)
    assert inputs(g, x) == left and list(x.input_ports)[0] == new
    assert reopened(g) == state(g)


def test_rename_returns_no_links_if_none_is_removed():
    g, x = model(X="Rain * 2")
    rain = by_name(g, "Rain").id
    assert editing.rename(g, rain, "Rain") == editing.rename(g, rain, "RAIN") == editing.rename(g, rain, "Wet") == []


@pytest.mark.parametrize("old, new, before, after", [
    ("Rain", "Wet", "Rain * 2", "Wet * 2"),
    ("Rain", "RAIN", "rain * 2 + Rain.value", "RAIN * 2 + RAIN.value"),
    ("S", "Lake", "S.overflow - s", "Lake.overflow - Lake"),
    ("Rain", "Wet", "Rain + Wet", "Wet + Wet"),     # it was open before it got the name that is new
])
def test_rename_leaves_an_open_input_open(old, new, before, after):
    """The user removed its link, and did not ask for another one."""
    g, x = model(X=before)
    editing.delete(g, [], g.connections)
    editing.rename(g, by_name(g, old).id, new)
    assert x.formula == after and inputs(g, x) == {}


def test_rename_links_only_what_waited_for_the_new_name():
    g, x = model(X="Rain + wet + Wet.nothing", Y="Rain + Wet")
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)])
    editing.rename(g, by_name(g, "Rain").id, "Wet")
    assert x.formula == "Wet + wet + Wet.nothing"
    assert inputs(g, x) == {"wet": ("Wet", "value")}
    assert inputs(g, by_name(g, "Y")) == {"Wet": ("Wet", "value")}


def test_rename_leaves_an_output_after_a_spaced_dot():
    g, x = model(X="S . overflow * 2")
    editing.add(g, Constant(name="overflow"))
    editing.rename(g, by_name(g, "overflow").id, "Wet")
    assert x.formula == "S . overflow * 2"
    assert inputs(g, x) == {"S.overflow": ("S", "overflow")}


def test_rename_to_the_same_name_changes_nothing():
    g, x = model(X="rain + Rain")
    editing.rename(g, g.get_element_by_name("Rain").id, "Rain")
    assert x.formula == "rain + Rain"
    assert _link_ports(g, x) == {"rain", "Rain"}


@pytest.mark.parametrize("old, before, after", [
    # Models made before reserved names were refused may hold such elements
    ("t", "t.overflow + t", "Lake.overflow + t"),
    ("max", "max(max.overflow, 1)", "max(Lake.overflow, 1)"),
    ("if", "1 if Rain else 2", "1 if Rain else 2"),
])
def test_rename_from_a_reserved_name_leaves_formula_words(old, before, after):
    g = ModelGraph()
    store = WaterStore(name=old)
    x = Expression(name="X", formula=before)
    g.add_element(store)
    g.add_element(x)
    editing.rename(g, store.id, "Lake")
    assert x.formula == after


@pytest.mark.parametrize("before, after", [
    ("(S).overflow + (S)", "(Lake).overflow + (Lake)"),
    ("(S\n . overflow  # of S\n)", "(Lake\n . overflow  # of S\n)"),
])
def test_rename_with_brackets_and_line_breaks(before, after):
    g, x = model(X=before)
    links = _sources(g, x)
    assert links
    editing.rename(g, by_name(g, "S").id, "Lake")
    assert x.formula == after and _sources(g, x) == links
    assert reopened(g) == state(g)


def test_rename_with_two_names_that_differ_in_case():
    """Only a file that was changed by hand has them. A formula follows the one that it spells."""
    g = ModelGraph()
    first, second = Constant("Rain", 1.0), Constant("rain", 2.0)
    x = Expression("X", "Rain + rain + RAIN")
    for element in (first, second, x):
        g.add_element(element)
    for source, port in ((first, "Rain"), (second, "rain"), (first, "RAIN")):
        editing.link(g, source.id, "value", x.id, port)
    editing.rename(g, second.id, "Wet")
    assert x.formula == "Rain + Wet + RAIN"
    assert inputs(g, x) == {"Rain": ("Rain", "value"), "Wet": ("Wet", "value"), "RAIN": ("Rain", "value")}
    editing.rename(g, first.id, "Dry")      # the only one now, in any case
    assert x.formula == "Dry + Wet + Dry"


def test_formulas_that_cannot_be_read():
    """rename() leaves them alone, and this tells which ones they are."""
    g, x = model(X="Rain + ", Y="max(rain, 2", Z="Rain * 2", U="Rainfall +", V="S.overflow + 1  # Rain",
                 W="Rain " + "+ 1" * 40_000, T="'Rain' + 1", R="")
    editing.rename(g, by_name(g, "Rain").id, "Wet")
    assert (x.formula, by_name(g, "Z").formula) == ("Rain + ", "Wet * 2")
    assert editing.formulas_left_alone(g, "Rain") == ["X", "Y", "W", "T"]
    assert editing.formulas_left_alone(g, "Snow") == []


@pytest.mark.parametrize("new_name, is_left", [("Rain_at_Penrith", True), ("Rain_gauge", True), ("Snow", False)])
def test_a_formula_that_a_new_name_would_make_too_long(new_name, is_left):
    """It stays as it is, and so do its links. This is told with those that cannot be read."""
    long = "Rain" + " + RAIN" * 1_400
    long += " " * (10_000 - len(long))
    g, x = model(X=long, Y="Rain * 2", Z="Rain +", V="S.overflow + 1  # Rain")
    before = inputs(g, x)
    editing.rename(g, by_name(g, "Rain").id, new_name)
    assert (x.formula == long) == is_left and by_name(g, "Y").formula == f"{new_name} * 2"
    assert editing.formulas_left_alone(g, "Rain") == (["X", "Z"] if is_left else ["Z"])
    if is_left:
        assert before == dict.fromkeys(("Rain", "RAIN"), ("Rain", "value"))
        assert inputs(g, x) == dict.fromkeys(("Rain", "RAIN"), (new_name, "value"))


def test_formulas_that_name_another_element_are_not_left_alone():
    """A file that was changed by hand can have Rain and rain. The formulas of rain are fine."""
    g, x = model(X="rain * 2", Y="RAIN + 1", Z="rain +", V="Rain +", W="Rain" + " " * 9_990 + "* 2")
    g.add_element(Constant("rain", 2.0))
    editing.rename(g, by_name(g, "Rain").id, "Rain_gauge")
    assert x.formula == "rain * 2" and by_name(g, "W").formula.startswith("Rain  ")
    assert editing.formulas_left_alone(g, "Rain") == ["V", "W"]
    editing.rename(g, by_name(g, "rain").id, "Snow")        # the only one now, in any case
    assert (x.formula, by_name(g, "Y").formula) == ("Snow * 2", "Snow + 1")
    assert editing.formulas_left_alone(g, "rain") == ["Z", "V"]


def test_a_link_to_a_formula_that_stays_as_it_is():
    """With the new name it would be too long, so its two spellings do not become one input."""
    g, x = model(X="Rain + rain" + " " * 9_985)
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id) if c.to_port_name == "rain"])
    editing.link(g, by_name(g, "Max").id, "value", x.id, "rain")
    assert editing.rename(g, by_name(g, "Rain").id, "Rain_at_Penrith") == []
    assert inputs(g, x) == {"Rain": ("Rain_at_Penrith", "value"), "rain": ("Max", "value")}


@pytest.mark.parametrize("name", ["", "2nd", "a b", "Rainfall", "rainfall", "max", "t", "if"])
def test_rename_refuses_bad_names(name):
    g, x = model(X="Rain * 2")
    with pytest.raises(editing.EditError):
        editing.rename(g, g.get_element_by_name("Rain").id, name)
    assert x.formula == "Rain * 2" and g.get_element_by_name("Rain")


# ── name_problem ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, problem", [
    (" ", "Name is required"),
    ("2nd", "Name must start with a letter/underscore and contain only "
            "letters, digits, underscores"),
    ("rain", "Name 'rain' is already used by another element"),
    ("max", "Name 'max' has its own meaning in formulas and cannot be used"),
    ("lambda", "Name 'lambda' has its own meaning in formulas and cannot be used"),
    ("__Wet", "Name must not start with two underscores"),
    ("_Wet", ""),
    ("Wet__soil", ""),
    ("Wet", ""),
])
def test_name_problem_for_a_new_element(name, problem):
    g, _ = model(X="1")
    assert editing.name_problem(g, name) == problem


@pytest.mark.parametrize("name", ["max", "__Wet"])
def test_present_name_is_always_fine(name):
    g = ModelGraph()
    old = Constant(name=name, value=1.0)
    g.add_element(old)
    assert editing.name_problem(g, name, old.id) == ""


# ── Formulas and links ────────────────────────────────────────────────────────

def test_formula_links_follow_the_text():
    g, x = model(X="Rain * 2")
    kept = g.get_connections_to(x.id)[0].id
    editing.set_formula(g, x.id, "Rain + S.overflow + S")
    assert inputs(g, x) == {"Rain": ("Rain", "value"), "S.overflow": ("S", "overflow"), "S": ("S", "storage")}
    assert kept in g.connections
    editing.set_formula(g, x.id, "S * 2")
    assert inputs(g, x) == {"S": ("S", "storage")}


def test_existing_link_is_not_repointed():
    g, x = model(X="Rain")
    s = by_name(g, "S")
    editing.set_formula(g, x.id, "S * 2")
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)])
    by_hand = editing.link(g, s.id, "overflow", x.id, "S")
    editing.set_formula(g, x.id, "S * 3")
    assert inputs(g, x) == {"S": ("S", "overflow")}
    assert by_hand.id in g.connections


def test_link_by_hand_is_kept_where_the_name_would_loop():
    g, x = model(X="Y", Y="X")
    editing.link(g, by_name(g, "S").id, "storage", x.id, "Y")
    editing.set_formula(g, x.id, "Y * 2")
    assert inputs(g, x) == {"Y": ("S", "storage")}


def test_links_are_matched_by_exact_name_first():
    g, x = model(X="rain + Rain")
    lower, exact = (g.get_connections_to_port(x.id, port)[0].id for port in ("rain", "Rain"))
    editing.set_formula(g, x.id, "RAIN + Rain")
    assert g.get_connection(exact).to_port_name == "Rain"
    assert g.get_connection(lower).to_port_name == "RAIN"
    editing.set_formula(g, x.id, "rain + RAIN")
    assert g.get_connection(exact).to_port_name == "rain"
    assert g.get_connection(lower).to_port_name == "RAIN"


def test_bare_reservoir_name_links_volume():
    g, x = model(X="Rain")
    editing.add(g, Reservoir(name="R"))
    editing.set_formula(g, x.id, "R")
    assert inputs(g, x) == {"R": ("R", "volume")}


def test_names_and_outputs_are_found_in_any_case():
    g, x = model(X="Rain")
    editing.set_formula(g, x.id, "rainfall + s.Overflow")
    assert inputs(g, x) == {"rainfall": ("Rainfall", "value"), "s.Overflow": ("S", "overflow")}


def test_names_without_a_value_stay_unlinked():
    g, x = model(X="Rain")
    editing.add(g, TimeHistoryResult(name="Plot"))
    formula = "Rain + Unknown + S.unknown + Plot"
    assert editing.formula_problem(g, x.id, formula) == ""
    editing.set_formula(g, x.id, formula)
    assert list(x.input_ports) == ["Rain", "Unknown", "S.unknown", "Plot"]
    assert inputs(g, x) == {"Rain": ("Rain", "value")}


@pytest.mark.parametrize("formula", ["Rain * (", "", "[Rain]"])
def test_formula_with_a_syntax_error_is_refused(formula):
    g, x = model(X="Rain * 2")
    message = refused(g, editing.set_formula, x.id, formula)
    assert message and message == editing.formula_problem(g, x.id, formula)
    assert x.formula == "Rain * 2" and inputs(g, x) == {"Rain": ("Rain", "value")}


def test_formula_that_loops_is_refused():
    g, x = model(X="Rain", Y="X * 2")
    message = refused(g, editing.set_formula, x.id, "Y")
    assert "'X'" in message and "'Y'" in message
    for itself in ("X + 1", "x + 1", "X.value"):
        assert "'X'" in refused(g, editing.set_formula, x.id, itself)
    assert x.formula == "Rain" and inputs(g, x) == {"Rain": ("Rain", "value")}


def test_formula_that_loops_through_another_is_refused():
    g, x = model(X="Rain", Y="X * 2", Z="Y + S")
    message = refused(g, editing.set_formula, x.id, "Rain + Z")
    assert "'X'" in message and "'Z'" in message


def test_formula_reading_a_store_it_feeds_is_allowed():
    g, x = model(X="Rain")
    editing.link(g, x.id, "value", by_name(g, "S").id, "inflow")
    editing.set_formula(g, x.id, "S * 0.1")
    assert inputs(g, x) == {"S": ("S", "storage")}


def test_would_loop():
    g, x = model(X="Rain", Y="X * 2")
    y, s = by_name(g, "Y"), by_name(g, "S")
    editing.link(g, y.id, "value", s.id, "inflow")
    assert g.would_loop(y.id, x.id)
    assert g.would_loop(x.id, x.id)
    assert not g.would_loop(x.id, y.id)
    assert not g.would_loop(s.id, x.id)


# ── Linking by hand ───────────────────────────────────────────────────────────

def test_link():
    g, x = model(X="Rain")
    s = by_name(g, "S")
    made = editing.link(g, x.id, "value", s.id, "inflow")
    assert g.connections[made.id] is made
    assert inputs(g, s) == {"inflow": ("X", "value")}


def test_links_that_are_not_possible_are_refused():
    g, y = model(Y="Rain", X="Rain + Y")
    rain, s, x = (by_name(g, name).id for name in ("Rain", "S", "X"))
    assert "already connected" in refused(g, editing.link, s, "storage", x, "Rain")
    editing.delete(g, [], [c.id for c in g.get_connections_to(y.id)])
    assert "nope" in refused(g, editing.link, s, "nope", y.id, "Rain")
    assert "nope" in refused(g, editing.link, rain, "value", y.id, "nope")
    refused(g, editing.link, s, "overflow", s, "inflow")
    refused(g, editing.link, "gone", "value", s, "inflow")
    message = refused(g, editing.link, x, "value", y.id, "Rain")   # X uses Y
    assert "'X'" in message and "'Y'" in message


# ── Adding, deleting and moving ───────────────────────────────────────────────

def test_main_output():
    assert editing.main_output(Constant(name="C")) == "value"
    assert editing.main_output(Expression(name="X", formula="C")) == "value"
    assert editing.main_output(WaterStore(name="S")) == "storage"
    assert editing.main_output(Reservoir(name="R")) == "volume"
    assert editing.main_output(TimeHistoryResult(name="Plot")) is None


def test_add_links_the_formulas_that_name_the_element():
    g, x = model(X="Rain + Wet")
    editing.add(g, Constant(name="Wet"))
    editing.add(g, Expression(name="Y", formula="x + S.deficit"))
    assert inputs(g, x)["Wet"] == ("Wet", "value")
    assert inputs(g, by_name(g, "Y")) == {"x": ("X", "value"), "S.deficit": ("S", "deficit")}


def test_added_formula_that_would_loop_stays_unlinked():
    g, x = model(X="Y")
    y = Expression(name="Y", formula="X + Y")
    editing.add(g, y)
    assert not g.has_cycle()
    assert inputs(g, y) == {"X": ("X", "value")} and inputs(g, x) == {}


def test_add_refuses_a_bad_name_or_a_known_id():
    g, x = model(X="Rain")
    assert "rain" in refused(g, editing.add, Constant(name="rain"))
    refused(g, editing.add, Constant(name="2nd"))
    refused(g, editing.add, Constant(name="Wet", element_id=x.id))


def test_delete():
    g, x = model(X="Rain * Rainfall", Y="Rain + S")
    rain, y = by_name(g, "Rain"), by_name(g, "Y")
    link = g.get_connections_to_port(x.id, "Rainfall")[0].id
    editing.delete(g, [rain.id], [link])
    assert rain.id not in g.elements and link not in g.connections
    assert inputs(g, x) == {} and inputs(g, y) == {"S": ("S", "storage")}
    assert (x.formula, y.formula) == ("Rain * Rainfall", "Rain + S")
    before = state(g)
    editing.delete(g, [rain.id], [link])
    assert state(g) == before


def test_new_element_with_the_missing_name_is_linked():
    g, x = model(X="Rain * 2")
    editing.delete(g, [by_name(g, "Rain").id])
    c = Constant(name="C")
    editing.add(g, c)
    assert inputs(g, x) == {}
    editing.rename(g, c.id, "Rain")
    assert inputs(g, x) == {"Rain": ("Rain", "value")}


def test_new_name_that_would_loop():
    g, x = model(X="Rain * 2", Y="X")
    editing.delete(g, [by_name(g, "Rain").id])
    editing.rename(g, by_name(g, "Y").id, "Rain")
    assert by_name(g, "Rain").formula == "X"
    assert inputs(g, x) == {} and not g.has_cycle()


def test_free_name_after_delete():
    g = ModelGraph()
    for _ in range(2):
        editing.add(g, Constant(name=editing.free_name(g, "Constant")))
    assert [el.name for el in g.elements.values()] == ["Constant_1", "Constant_2"]
    editing.delete(g, [by_name(g, "Constant_1").id])
    assert editing.free_name(g, "Constant") == "Constant_1"
    editing.add(g, Expression(name="X", formula="constant_1.value * 2"))
    assert editing.free_name(g, "Constant") == "Constant_3"


def test_new_elements_after_a_delete_have_different_names():
    g = ModelGraph()
    for _ in range(3):
        editing.add(g, Constant(name=editing.free_name(g, "Constant")))
    editing.delete(g, [by_name(g, "Constant_1").id])
    for _ in range(2):
        editing.add(g, Constant(name=editing.free_name(g, "Constant")))
    assert len({el.name for el in g.elements.values()}) == 4


def test_move():
    g, x = model(X="Rain")
    rain = by_name(g, "Rain")
    editing.move(g, {x.id: (40.0, -20.0), "gone": (1.0, 1.0)})
    assert x.position == (40.0, -20.0) and rain.position == (0.0, 0.0)


def test_describe():
    g, x = model(X="Rain")
    editing.describe(g, x.id, "Twice the rain")
    assert x.description == "Twice the rain"


# ── Values of the elements with fields ────────────────────────────────────────

def test_set_parameters():
    g, x = model(X="Rain")
    lag = Lag("L")
    g.add_element(lag)
    assert editing.set_parameters(g, lag.id, {"days": 3, "units": "ML"}) == []
    assert lag.parameters() == {"days": 3, "starting_value": 0, "units": "ML"}
    assert lag.output_ports["value"].units == "ML"


@pytest.mark.parametrize("values, message", [
    ({"days": 0}, "'L': Delay (days) must be above 0"),
    ({"units": "ML", "days": "2"}, "'L': Delay (days) must be a number"),
    ({"starting_value": None, "days": 0}, "'L': Starting value must be a number"),
])
def test_set_parameters_refuses(values, message):
    g, x = model(X="Rain")
    lag = Lag("L", days=2)
    g.add_element(lag)
    ports = dict(lag.all_ports)
    assert refused(g, editing.set_parameters, lag.id, values) == message
    assert lag.all_ports == ports


def reasons(of):
    """What the check of an element says, without its name."""
    return [error.message.removeprefix(f"'{of.name}': ") for error in of.validate()]


NO_VALUES, NO_SHARES = "Values must have at least one row", "Shares must have at least one row"
NOT_BETWEEN, TOO_LONG = "Most likely must be from Low to High", "Lasts (days) must not be more than Every (days)"


@pytest.mark.parametrize("of, choice, problem, right", [
    (RandomValue("New"), {"distribution": "table"}, NO_VALUES, {"values": [[3, 1]]}),
    (Routing("New"), {"method": "unit_hydrograph"}, NO_SHARES, {"shares": [[1]]}),
    (RandomValue("New", high=0.3), {"distribution": "triangular"}, NOT_BETWEEN, {"likely": 0.2}),
    (RandomValue("New", chance=5), {"distribution": "yes_no"}, "Chance of yes must be from 0 to 1", {"chance": 0.5}),
    (RandomValue("New", mean=0), {"distribution": "gamma"}, "Mean must be above 0 for a gamma distribution", {"mean": 1}),
    (Routing("New", days=0), {"method": "muskingum"}, "Travel time (days) must be above 0 for Muskingum", {"days": 2}),
    (LookupTable("New", points=[[1, 1]], between="previous", outside="extend"), {"between": "line"},
     "Points must have at least two rows to continue the line", {"points": [[1, 1], [2, 2]]}),
    (Schedule("New", lasts=10), {"repeats": True}, TOO_LONG, {"every": 30}),
    (Switch("New", on_at=80, off_at=40), {"turns_on": "below"},
     "Off at (40) must not be lower than On at (80)", {"off_at": 90}),
    (Splitter("New", outlets=[["Town", 2]], mode="amount"), {"mode": "share"},
     "Outlets: The shares add up to 2, and must not be more than 1", {"outlets": [["Town", 1]]}),
], ids=lambda value: value.__class__.__name__ if hasattr(value, "FIELDS") else "")
def test_a_choice_is_taken_with_what_it_brings(of, choice, problem, right):
    """What does not fit yet is a problem of the element then, and goes when it is put right."""
    of = copy.deepcopy(of)
    g, _ = model(X="Rain")
    g.add_element(of)
    assert reasons(of) == [] and editing.parameters_problem(g, of.id, choice) == ""
    assert editing.set_parameters(g, of.id, choice) == []
    assert of.parameters().items() >= choice.items() and reasons(of) == [problem]
    assert reopened(g)[0] == json.loads(json.dumps(state(g)[0]))       # it can be saved, and undone
    assert editing.set_parameters(g, of.id, right) == [] and reasons(of) == []


@pytest.mark.parametrize("given, values, message", [
    ({"high": 1}, {"high": -1}, "Low must not be above High"),      # no choice
    ({}, {"distribution": "dice"}, "Distribution must be one of: Uniform"),
    ({}, {"distribution": None}, "Distribution must be one of: Uniform"),
    # Beside a choice, a value that is itself changed still has to be right with the others
    ({}, {"distribution": "triangular", "high": -1}, "Low must not be above High"),
    ({}, {"distribution": "yes_no", "chance": 5}, "Chance of yes must be from 0 to 1"),
    ({"values": [[1, 1]]}, {"distribution": "table", "values": []}, NO_VALUES),
    ({"values": [[1, 1]]}, {"distribution": "table", "values": [[1, 0]]}, "Values: At least one weight must be above 0"),
    # With one of these in use the model could not be opened again, and undo opens it
    ({"chance": "often"}, {"distribution": "yes_no"}, "Chance of yes must be a number"),
    ({"values": [[1, "x"]]}, {"distribution": "table"}, "Values, row 1: Weight must be a number"),
    # After the choice, what is typed is checked as ever
    ({"distribution": "table"}, {"values": [[1, 0]]}, "Values: At least one weight must be above 0"),
])
def test_a_choice_lets_nothing_else_through(given, values, message):
    g, _ = model(X="Rain")
    die = RandomValue("Die", **given)
    g.add_element(die)
    assert refused(g, editing.set_parameters, die.id, values).startswith(f"'Die': {message}")


def test_set_parameters_refuses_an_unknown_key():
    g, _ = model(X="Rain")
    lag = Lag("L")
    g.add_element(lag)
    with pytest.raises(TypeError, match="colour"):
        editing.set_parameters(g, lag.id, {"days": 3, "colour": 1})
    assert lag.days == 1


def test_set_parameters_changes_the_links(monkeypatch):
    """The number of outputs of a Sample is one of its values."""
    monkeypatch.setitem(ELEMENT_TYPES, "Sample", Sample)
    g, x = model(X="Smp.out_1 + Smp.out_3")
    sample, chart = Sample("Smp", count=2), TimeHistoryResult("Chart")
    editing.add(g, sample)
    g.add_element(chart)
    editing.link(g, sample.id, "out_2", chart.id, "series_1")
    assert inputs(g, x) == {"Smp.out_1": ("Smp", "out_1")}

    assert editing.set_parameters(g, sample.id, {"count": 3}) == []
    assert inputs(g, x) == {"Smp.out_1": ("Smp", "out_1"), "Smp.out_3": ("Smp", "out_3")}
    assert editing.set_parameters(g, sample.id, {"count": 1}) == ["Smp.out_2 → Chart", "Smp.out_3 → X"]
    assert inputs(g, x) == {"Smp.out_1": ("Smp", "out_1")} and inputs(g, chart) == {}


def test_set_parameters_to_the_same_values_changes_nothing():
    """As with a rename: a link that was removed by hand stays away."""
    g, x = model(X="L * 2")
    lag = Lag("L", days=2)
    editing.add(g, lag)
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)])
    before = state(g)
    assert editing.set_parameters(g, lag.id, lag.parameters()) == []
    assert state(g) == before
    assert editing.set_parameters(g, lag.id, {"days": 3}) == []
    assert lag.days == 3 and inputs(g, x) == {}


# ── Outlets ───────────────────────────────────────────────────────────────────

def test_renaming_an_outlet_keeps_links_and_formulas():
    g, chart, x = ModelGraph(), TimeHistoryResult("Chart_1"), Expression("X", "Weir.Town * 2")
    weir = Splitter("Weir", outlets=[["Town", 0.2], ["Farm", 0.3]])
    for element in (weir, chart, x):
        editing.add(g, element)
    editing.link(g, weir.id, "Town", chart.id, "series_1")
    ids = set(g.connections)

    assert editing.set_parameters(g, weir.id, {"outlets": [["City", 0.2], ["Farm", 0.3]]}) == []
    assert x.formula == "Weir.City * 2" and set(g.connections) == ids
    assert inputs(g, chart) == {"series_1": ("Weir", "City")}
    assert inputs(g, x) == {"Weir.City": ("Weir", "City")}


def test_removing_an_outlet_removes_its_links():
    g, chart, x = ModelGraph(), TimeHistoryResult("Chart_1"), Expression("X", "Weir.Town * 2")
    weir = Splitter("Weir", outlets=[["Town", 0.2], ["Farm", 0.3]])
    for element in (weir, chart, x):
        editing.add(g, element)
    editing.link(g, weir.id, "Town", chart.id, "series_1")
    removed = editing.set_parameters(g, weir.id, {"outlets": [["Farm", 0.3]]})
    assert sorted(removed) == ["Weir.Town → Chart_1", "Weir.Town → X"]
    assert g.connections == {} and x.formula == "Weir.Town * 2"
    # It is linked again by its name when it comes back
    editing.set_parameters(g, weir.id, {"outlets": [["Town", 0.1], ["Farm", 0.3]]})
    assert inputs(g, x) == {"Weir.Town": ("Weir", "Town")}


def dam_model(formula="Dam.Town - Dam.Farm"):
    """
    Constant A feeds inflow_1 of a Dam, B and C the demands of its outlets Town (1) and
    Farm (2), which are linked to series 1 and 2 of a chart and are used by X. Other
    things are called Town as well: a Constant, and an outlet of another element.
    """
    g, dam, chart, x = ModelGraph(), Dam("Dam"), TimeHistoryResult("Chart"), Expression("X", formula)
    others = [Constant(name=n, value=1.0) for n in ("A", "B", "C", "Town")]
    weir, big = Splitter("Weir", outlets=[["Town", 0.5]]), Dam("BigDam")
    for element in (dam, chart, *others, weir, big, x):
        editing.add(g, element)
    for source, port in zip(others, ("inflow_1", "Town_demand", "Farm_demand")):
        editing.link(g, source.id, "value", dam.id, port)
    for port, series in (("Town", "series_1"), ("Farm", "series_2")):
        editing.link(g, dam.id, port, chart.id, series)
    return g, dam, chart, x


@pytest.mark.parametrize("before, after", [
    ("Dam.Town * 2", "Dam.City * 2"),
    ("Dam . Town + Dam.Farm", "Dam . City + Dam.Farm"),
    ("(Dam\n  .\tTown)", "(Dam\n  .\tCity)"),
    ("dam.TOWN + Town", "dam.City + Town"),
    ("Weir.Town - Dam.Town", "Weir.Town - Dam.City"),
    ("BigDam.Town + Dam.Town/BigDam.Farm", "BigDam.Town + Dam.City/BigDam.Farm"),
    ("max(Dam.Town, Dam) + 1", "max(Dam.City, Dam) + 1"),
    ("Dam.Town + Dam.town + DAM.Town", "Dam.City + Dam.City + DAM.City"),
    ("Town + BigDam.Town + Weir . Town", "Town + BigDam.Town + Weir . Town"),
])
def test_renaming_an_outlet_changes_only_that_word(before, after):
    g, dam, chart, x = dam_model(before)
    assert editing.set_parameters(g, dam.id, {"users": [["City", 1], ["Farm", 2]]}) == []
    assert x.formula == after
    # Every input still has the link of what it names
    assert set(inputs(g, x)) == set(x.input_ports)
    for reference, (name, output) in inputs(g, x).items():
        source, port = editing.named_output(g, reference)
        assert (source.name, port) == (name, output)


@pytest.mark.parametrize("formula, expected", [
    ("Dam.Townsend + Dam.Town", "Dam.Townsend + Dam.City"),
    ("Dam.Town+Dam.Old_Town+Dam.Townsend", "Dam.City+Dam.Old_Town+Dam.Townsend"),
])
def test_renaming_an_outlet_that_is_part_of_another_name(formula, expected):
    g, dam, chart, x = dam_model("1")
    users = [["Town", 1], ["Townsend", 2], ["Old_Town", 3]]
    editing.set_parameters(g, dam.id, {"users": users})
    editing.set_formula(g, x.id, formula)
    assert editing.set_parameters(g, dam.id, {"users": [["City", 1], *users[1:]]}) == []
    assert x.formula == expected
    assert set(inputs(g, x)) == set(x.input_ports)


@pytest.mark.parametrize("new", ["City", "TOWN", "Farmer"])
def test_every_link_of_a_renamed_outlet_stays(new, monkeypatch):
    monkeypatch.setitem(ELEMENT_TYPES, "Dam", Dam)
    g, dam, chart, x = dam_model()
    ids = set(g.connections)
    # The number of another outlet may change at the same time
    assert editing.set_parameters(g, dam.id, {"users": [[new, 1], ["Farm", 7]], "units": "ML"}) == []
    assert set(g.connections) == ids
    assert inputs(g, dam) == {
        "inflow_1": ("A", "value"), f"{new}_demand": ("B", "value"), "Farm_demand": ("C", "value")}
    assert inputs(g, chart) == {"series_1": ("Dam", new), "series_2": ("Dam", "Farm")}
    assert x.formula == f"Dam.{new} - Dam.Farm"
    assert list(dam.input_ports) == ["rain", "inflow_1", "inflow_2", f"{new}_demand", "Farm_demand"]
    settings = SimulationSettings(0.0, 1.0, 1.0, "elapsed", None)
    restored, _, _ = ModelSerialiser.from_dict(ModelSerialiser.to_dict(g, settings))
    assert state(restored) == state(g)


def test_two_outlets_swap_their_names():
    g, dam, chart, x = dam_model()
    ids = set(g.connections)
    assert editing.set_parameters(g, dam.id, {"users": [["Farm", 1], ["Town", 2]]}, [0, 1]) == []
    assert set(g.connections) == ids
    assert inputs(g, dam) == {
        "inflow_1": ("A", "value"), "Farm_demand": ("B", "value"), "Town_demand": ("C", "value")}
    assert inputs(g, chart) == {"series_1": ("Dam", "Farm"), "series_2": ("Dam", "Town")}
    assert x.formula == "Dam.Farm - Dam.Town"
    assert inputs(g, x) == {"Dam.Farm": ("Dam", "Farm"), "Dam.Town": ("Dam", "Town")}


@pytest.mark.parametrize("users", [
    [["Farm", 2], ["Town", 1]], [["Farm", 1], ["Town", 2]], [["Farm", 8], ["Mill", 1], ["Town", 9]],
], ids=["order", "numbers", "one more"])
def test_an_outlet_that_keeps_its_name_is_the_same_one(users):
    """In a call from code, that does not say which row is which."""
    g, dam, chart, x = dam_model()
    before = [inputs(g, element) for element in (dam, chart, x)]
    assert editing.set_parameters(g, dam.id, {"users": users}) == []
    assert [inputs(g, element) for element in (dam, chart, x)] == before
    assert x.formula == "Dam.Town - Dam.Farm"


@pytest.mark.parametrize("users, rows", [
    ([["City", 9], ["Farm", 2]], None),                     # another number: another outlet
    ([["City", 1], ["Farm", 2], ["Mill", 3]], None),        # another number of rows
    ([["Farm", 2], ["City", 1]], None),                     # another place
    ([["Farm", 2]], None),
    ([["City", 1], ["Farm", 2]], [None, 1]),                # another row, as the form says
    ([["Farm", 1]], [1]),
])
def test_an_outlet_that_is_gone_loses_its_links(users, rows):
    g, dam, chart, x = dam_model()
    removed = editing.set_parameters(g, dam.id, {"users": users}, rows)
    assert sorted(removed) == ["B.value → Dam", "Dam.Town → Chart", "Dam.Town → X"]
    assert inputs(g, dam) == {"inflow_1": ("A", "value"), "Farm_demand": ("C", "value")}
    assert inputs(g, chart) == {"series_1": ("Dam", "Farm")}
    assert x.formula == "Dam.Town - Dam.Farm" and inputs(g, x) == {"Dam.Farm": ("Dam", "Farm")}


def test_a_name_that_passes_to_another_outlet():
    """The old Town is gone, and what was Farm is called Town: only its links remain."""
    g, dam, chart, x = dam_model("Dam.Farm")
    removed = editing.set_parameters(g, dam.id, {"users": [["Mill", 9], ["Town", 2]]}, [None, 1])
    assert sorted(removed) == ["B.value → Dam", "Dam.Town → Chart"]
    assert inputs(g, dam) == {"inflow_1": ("A", "value"), "Town_demand": ("C", "value")}
    assert inputs(g, chart) == {"series_1": ("Dam", "Town")}
    assert x.formula == "Dam.Town" and inputs(g, x) == {"Dam.Town": ("Dam", "Town")}


@pytest.mark.parametrize("users, rows, town, farm", [
    ([["Mill", 9], ["Town", 2]], [0, 1], "Mill", "Town"),       # typed over
    ([["Mill", 9], ["City", 8]], [1, 0], "City", "Mill"),
    ([["Farm", 1], ["Mill", 9], ["Town", 1]], [0, None, 1], "Farm", "Town"),
    ([["TOWN", 1], ["Town_2", 5]], [0, 1], "TOWN", "Town_2"),
])
def test_a_row_that_was_there_is_the_same_outlet(users, rows, town, farm):
    """Whatever changed in it, as long as the caller says which one it was."""
    g, dam, chart, x = dam_model()
    ids = set(g.connections)
    assert editing.set_parameters(g, dam.id, {"users": users}, rows) == []
    assert set(g.connections) == ids and dam.parameters()["users"] == users
    assert inputs(g, dam) == {"inflow_1": ("A", "value"), f"{town}_demand": ("B", "value"),
                              f"{farm}_demand": ("C", "value")}
    assert inputs(g, chart) == {"series_1": ("Dam", town), "series_2": ("Dam", farm)}
    assert x.formula == f"Dam.{town} - Dam.{farm}" and len(inputs(g, x)) == 2


@pytest.mark.parametrize("rows, gone", [([None, 1], ["Town"]), ([None, None], ["Town", "Farm"])])
def test_an_added_row_is_new_even_if_it_is_like_the_one_that_is_gone(rows, gone):
    g, dam, chart, x = dam_model()
    removed = editing.set_parameters(g, dam.id, dam.parameters(), rows)
    demands = {"Town": "B.value → Dam", "Farm": "C.value → Dam"}
    assert sorted(removed) == sorted(text for name in gone for text in (
        demands[name], f"Dam.{name} → Chart", f"Dam.{name} → X"))
    assert x.formula == "Dam.Town - Dam.Farm"
    assert set(inputs(g, x)) == {f"Dam.{name}" for name in ("Town", "Farm") if name not in gone}


def test_rows_of_the_same_table_change_nothing():
    g, dam, chart, x = dam_model("Dam.Town + 1")
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)])
    before = state(g)
    assert editing.set_parameters(g, dam.id, dam.parameters(), [0, 1]) == []
    assert state(g) == before


@pytest.mark.parametrize("rows", [
    [], [0], [0, 1, None], [0, 0], [0, 2], [-1, 0], [None, 5], ["0", None],
], ids=str)
@pytest.mark.parametrize("values", [{"users": [["City", 1], ["Farm", 9]]}, {"units": "ML"}, {}],
                         ids=["table", "units", "nothing"])
def test_rows_that_do_not_fit_are_a_fault_of_the_caller(rows, values):
    g, dam, chart, x = dam_model()
    before = state(g)
    with pytest.raises(ValueError) as caught:
        editing.set_parameters(g, dam.id, values, rows)
    assert not isinstance(caught.value, editing.EditError) and state(g) == before


@pytest.mark.parametrize("damaged", [5, None, [], [None, 1], ["", 1]], ids=str)
@pytest.mark.parametrize("rows", [None, [0]], ids=["names", "rows"])
def test_a_damaged_row_that_gets_a_name_is_a_new_outlet(damaged, rows):
    g, dam, x = ModelGraph(), Dam("Dam", users=[damaged]), Expression("X", "Dam.Town")
    for element in (dam, x):
        g.add_element(element)
    assert editing.set_parameters(g, dam.id, {"users": [["Town", 1]]}, rows) == []
    assert inputs(g, x) == {"Dam.Town": ("Dam", "Town")}


@pytest.mark.parametrize("rows", [None, [1]], ids=["names", "rows"])
def test_names_that_differ_only_in_their_letters_in_a_damaged_table(rows):
    g, dam, chart = ModelGraph(), Dam("Dam", users=[["town", 1], ["Town", 2]]), TimeHistoryResult("Chart")
    for element in (dam, chart):
        g.add_element(element)
    for n, output in enumerate(("town", "Town"), 1):
        editing.link(g, dam.id, output, chart.id, f"series_{n}")
    assert editing.set_parameters(g, dam.id, {"users": [["Town", 5]]}, rows) == ["Dam.town → Chart"]
    assert inputs(g, chart) == {"series_1": ("Dam", "Town")}


class Taps(Dam):
    """Without its outlets it has no output at all."""

    def _define_ports(self):
        for name in self.outlet_names():
            self._add_output_port(name, self.units, "")


def test_the_last_output_is_gone():
    """The name alone does not stand for the next output that is added."""
    g, taps, x = ModelGraph(), Taps("Taps", users=[["Town", 1]]), Expression("X", "Taps")
    for element in (taps, x):
        editing.add(g, element)
    assert inputs(g, x) == {"Taps": ("Taps", "Town")}
    assert editing.set_parameters(g, taps.id, {"users": []}, []) == ["Taps.Town → X"]
    assert x.formula == "Taps.Town"
    assert editing.set_parameters(g, taps.id, {"users": [["Farm", 1]]}, [None]) == []
    assert x.formula == "Taps.Town" and inputs(g, x) == {}


def test_rows_of_an_element_without_outlets():
    g, _ = model(X="1")
    lag = Lag("L", days=2)
    editing.add(g, lag)
    with pytest.raises(ValueError):
        editing.set_parameters(g, lag.id, {"days": 3}, [0])
    assert lag.days == 2


def test_a_link_by_hand_follows_the_outlet():
    """The formula says Town and is linked to Farm, which stays so."""
    g, dam, chart, x = dam_model("Dam.Town")
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)])
    editing.link(g, dam.id, "Farm", x.id, "Dam.Town")
    assert editing.set_parameters(g, dam.id, {"users": [["City", 1], ["Farm", 2]]}) == []
    assert x.formula == "Dam.City" and inputs(g, x) == {"Dam.City": ("Dam", "Farm")}


def test_a_formula_that_waits_for_an_outlet_is_not_linked_to_a_renamed_one():
    g, dam, chart, x = dam_model("Dam.City + 1")
    assert inputs(g, x) == {}
    assert editing.set_parameters(g, dam.id, {"users": [["City", 1], ["Farm", 2]]}) == []
    assert x.formula == "Dam.City + 1" and inputs(g, x) == {}


@pytest.mark.parametrize("formula, after, expected", [
    ("Dam.town + Dam.Town", "Dam.town + Dam.City", {"Dam.town": "town", "Dam.City": "City"}),
    ("Dam.TOWN * 2", "Dam.TOWN * 2", {"Dam.TOWN": "town"}),     # nobody can say which one it means
])
def test_outlets_that_differ_in_case(formula, after, expected):
    """Only a file that was changed by hand has them. Town gets a new name, and town does not."""
    g, x = ModelGraph(), Expression("X", formula)
    dam = Dam("Dam", users=[["town", 1], ["Town", 2]])
    for element in (dam, x):
        g.add_element(element)
    for port in x.input_ports:
        editing.link(g, dam.id, "Town" if port == "Dam.Town" else "town", x.id, port)
    assert editing.set_parameters(g, dam.id, {"users": [["town", 1], ["City", 2]]}, [0, 1]) == []
    assert x.formula == after
    assert inputs(g, x) == {port: ("Dam", output) for port, output in expected.items()}


def test_an_outlet_that_differs_in_case_from_another_output():
    """A formula that says "remainder" does not follow the outlet that was called Remainder."""
    g, x = ModelGraph(), Expression("X", "Weir.remainder + Weir.Remainder")
    weir = Splitter("Weir", outlets=[["Remainder", 0.3]])
    for element in (weir, x):
        g.add_element(element)
    for port in ("remainder", "Remainder"):
        editing.link(g, weir.id, port, x.id, f"Weir.{port}")
    assert editing.set_parameters(g, weir.id, {"outlets": [["City", 0.3]]}) == []
    assert x.formula == "Weir.remainder + Weir.City"
    assert inputs(g, x) == {"Weir.remainder": ("Weir", "remainder"), "Weir.City": ("Weir", "City")}


@pytest.mark.parametrize("name", ["farm", "max", "rain", "unmet", "inflow_2", "Town_demand", ""])
def test_a_bad_outlet_name_changes_nothing(name):
    g, dam, chart, x = dam_model()
    message = refused(g, editing.set_parameters, dam.id, {"users": [["Farm", 1], [name, 2]]})
    assert message.startswith("'Dam': Users, row 2") and name in message


@pytest.mark.parametrize("damaged", [None, "abc", [["Town"], []], [["Town", None], [None, 2]]])
def test_a_damaged_table_can_be_repaired(damaged):
    g, dam = ModelGraph(), Dam("Dam", users=damaged)
    g.add_element(dam)
    assert editing.set_parameters(g, dam.id, {"users": [["City", 1], ["Farm", 2]]}) == []
    assert dam.outlet_names() == ["City", "Farm"]


@pytest.mark.parametrize("damaged, rows", [
    ([["Town", None], [None, 2]], [0, 1]), (["abc", ["Town"]], [1, None]), ([[], 5, ["Town", "x"]], [2, 0]),
])
def test_an_outlet_of_a_damaged_table_keeps_its_links(damaged, rows):
    g, dam, x = ModelGraph(), Dam("Dam", users=damaged), Expression("X", "Dam.Town")
    for element in (dam, x):
        g.add_element(element)
    editing.link(g, dam.id, "Town", x.id, "Dam.Town")
    assert editing.set_parameters(g, dam.id, {"users": [["City", 1], ["Farm", 2]]}, rows) == []
    assert x.formula == "Dam.City" and inputs(g, x) == {"Dam.City": ("Dam", "City")}


# ── What a formula reads after a change of outlets ────────────────────────────

TOWN_AND_FARM = [["Town", 0.1], ["Farm", 0.2]]
FARM_AND_TOWN = [["Farm", 0.2], ["Town", 0.1]]
OTHER_TOWN    = [["Mill", 0.3], ["Town", 0.2]]      # Town is gone, and Farm is called Town
CITY_AND_FARM = [["City", 0.1], ["Farm", 0.2]]      # Town is called City

OPEN_TOWN = ["'X': The formula uses 'Weir.Town', but the link is missing"]
OPEN_CITY = ["'X': The formula uses 'Weir.City', but the link is missing"]
NO_TOWN   = ["'X': The formula uses 'Weir.Town', but 'Weir' has no output 'Town'"]


def rows_of(outlets):
    """What a form says of OTHER_TOWN: the first row was added, and the second one was Farm."""
    return [None, 1] if outlets == OTHER_TOWN else None


def weir_model(formula, outlets=TOWN_AND_FARM):
    """Weir divides a flow of 100. X has the formula, and a chart shows it."""
    g, weir, x = ModelGraph(), Splitter("Weir", outlets=outlets), Expression("X", formula)
    feed, chart = Constant("Feed", 100.0), TimeHistoryResult("Chart")
    for element in (feed, weir, x, chart):
        editing.add(g, element)
    editing.link(g, feed.id, "value", weir.id, "inflow")
    editing.link(g, x.id, "value", chart.id, "series_1")
    return g, weir, x


def unlink(g, x, *ports):
    """Delete the links of these inputs of x, or of all."""
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)
                           if not ports or c.to_port_name in ports])


def result(g, x):
    """What a run gives for x, or what the model check has against a run."""
    problems = [error.message for error in ModelValidator(g).validate_all()]
    return problems or SimulationRunner(g, run_settings(1)).run().get_series(x.id, "value")[0]


@pytest.mark.parametrize("formula, before, after, new_formula, removed, expected", [
    # The first outlet is gone, and another one is the first
    ("Weir", TOWN_AND_FARM, [["Farm", 0.2]], "Weir.Town", ["Weir.Town → X"], NO_TOWN),
    ("Weir", TOWN_AND_FARM, OTHER_TOWN, "Weir.Town", ["Weir.Town → X"], OPEN_TOWN),
    ("Weir.Town", TOWN_AND_FARM, OTHER_TOWN, "Weir.Town", ["Weir.Town → X"], OPEN_TOWN),
    # It is only in another place
    ("Weir", TOWN_AND_FARM, FARM_AND_TOWN, "Weir.Town", [], 10),
    ("Weir.Town", TOWN_AND_FARM, FARM_AND_TOWN, "Weir.Town", [], 10),
    ("weir * 2", TOWN_AND_FARM, [["Mill", 0.3], *TOWN_AND_FARM], "weir.Town * 2", [], 20),
    # There was none
    ("Weir", [], TOWN_AND_FARM, "Weir.remainder", [], pytest.approx(70)),
    # It is still the first
    ("Weir", TOWN_AND_FARM, [["City", 0.1], ["Farm", 0.2]], "Weir", [], 10),
    ("Weir", TOWN_AND_FARM, [["Town", 0.4]], "Weir", [], 40),
    ("Weir + Weir.Farm", TOWN_AND_FARM, [["City", 0.1], ["Mill", 0.2]], "Weir + Weir.Mill", [], 30),
    # Both names, which become one input
    ("Weir + Weir.Town", TOWN_AND_FARM, FARM_AND_TOWN, "Weir.Town + Weir.Town", [], 20),
    ("Weir.Town + Weir", TOWN_AND_FARM, FARM_AND_TOWN, "Weir.Town + Weir.Town", [], 20),
    ("Weir + Weir.Town", TOWN_AND_FARM, [["Farm", 0.2]], "Weir.Town + Weir.Town",
     ["Weir.Town → X"], NO_TOWN),
    # The outlet that is gone and the one that has its name now would become one input
    ("Weir.Town + Weir.Farm", TOWN_AND_FARM, OTHER_TOWN, "Weir.Town + Weir.Town",
     ["Weir.Farm → X", "Weir.Town → X"], OPEN_TOWN),
    ("Weir.Farm + Weir", TOWN_AND_FARM, OTHER_TOWN, "Weir.Town + Weir.Town",
     ["Weir.Farm → X", "Weir.Town → X"], OPEN_TOWN),
])
def test_a_formula_keeps_reading_the_same_outlet_or_none(
        formula, before, after, new_formula, removed, expected):
    g, weir, x = weir_model(formula, before)
    assert set(inputs(g, x)) == set(x.input_ports)
    assert sorted(editing.set_parameters(g, weir.id, {"outlets": after}, rows_of(after))) == removed
    assert x.formula == new_formula
    assert result(g, x) == expected
    assert len(g.get_connections_to(x.id)) == (0 if removed else len(x.input_ports))


@pytest.mark.parametrize("town", [
    "(Weir).{}", "((Weir)) . {}", "(Weir\n  .\n  {})", "(Weir  # Weir.Town\n.{})", "Weir . \\\n {}",
])
def test_names_are_found_however_a_formula_is_written(town):
    g, weir, x = weir_model(town.format("Town") + " * 10 + Weir.Farm")
    assert set(inputs(g, x)) == {"Weir.Town", "Weir.Farm"} and result(g, x) == 120
    outlets = [["City", 0.1], ["Mill", 0.2]]
    assert editing.set_parameters(g, weir.id, {"outlets": outlets}) == []
    assert x.formula == town.format("City") + " * 10 + Weir.Mill"
    assert inputs(g, x) == {"Weir.City": ("Weir", "City"), "Weir.Mill": ("Weir", "Mill")}
    assert result(g, x) == 120 and reopened(g) == state(g)

    outlets = [["Mill", 0.1], ["City", 0.2]]                        # their names are swapped
    assert editing.set_parameters(g, weir.id, {"outlets": outlets}, [0, 1]) == []
    assert x.formula == town.format("Mill") + " * 10 + Weir.City"
    assert result(g, x) == 120 and reopened(g) == state(g)


@pytest.mark.parametrize("formula", [
    "(Weir := 2) + Weir.Farm", "[Weir for Weir in Weir.Town]", "lambda Weir: Weir + Weir.Town",
    "f'{Weir} {Weir.Town!r:>{Weir.Farm}}'", "Weir.Town.Town + Weir", "Weir(Weir, Town=Weir.Town)",
    "Weir +",
])
@pytest.mark.parametrize("outlets", [FARM_AND_TOWN, OTHER_TOWN, CITY_AND_FARM, [["Farm", 0.1]]])
def test_a_formula_that_cannot_be_used_does_not_spoil_the_model(formula, outlets):
    """The dialog refuses it, but a file can hold it."""
    g, weir, x = weir_model(formula)
    editing.set_parameters(g, weir.id, {"outlets": outlets}, rows_of(outlets))
    assert reopened(g) == state(g)
    editing.rename(g, weir.id, "Lake")
    assert reopened(g) == state(g)


@pytest.mark.parametrize("formula, after, rows, new_formula, removed, expected", [
    # Town and Farm are typed over: two renames
    ("Weir.Town + Weir.Farm", OTHER_TOWN, [0, 1], "Weir.Mill + Weir.Town", [], 50),
    ("Weir", OTHER_TOWN, [0, 1], "Weir", [], 30),
    ("Weir + Weir.Farm", [["Town", 0.5], ["Mill", 0.3]], [1, 0], "Weir.Mill + Weir.Town", [], 80),
    # Town is removed, and Farm is called Town. Only the rows can tell
    ("Weir.Town", [["Town", 0.2]], [1], "Weir.Town", ["Weir.Town → X"], OPEN_TOWN),
    ("Weir", [["Town", 0.2]], [1], "Weir.Town", ["Weir.Town → X"], OPEN_TOWN),
    ("Weir.Farm", [["Town", 0.2]], [1], "Weir.Town", [], 20),
    ("Weir.Town", [["Town", 0.2]], None, "Weir.Town", [], 20),
    ("Weir.Farm", [["Town", 0.2]], None, "Weir.Farm", ["Weir.Farm → X"],
     ["'X': The formula uses 'Weir.Farm', but 'Weir' has no output 'Farm'"]),
    # Town is removed, and another Town is added
    ("Weir", [["Town", 0.5], ["Farm", 0.2]], [None, 1], "Weir.Town", ["Weir.Town → X"], OPEN_TOWN),
    ("Weir.Farm", [["Town", 0.5], ["Farm", 0.2]], [None, 1], "Weir.Farm", [], 20),
    # In other letters it is the same name
    ("Weir.Town + Weir.town", [["Farm", 0.2], ["TOWN", 0.4]], None, "Weir.TOWN + Weir.TOWN", [], 80),
])
def test_what_a_formula_reads_goes_by_the_rows(formula, after, rows, new_formula, removed, expected):
    g, weir, x = weir_model(formula)
    assert editing.set_parameters(g, weir.id, {"outlets": after}, rows) == removed
    assert x.formula == new_formula and result(g, x) == expected


@pytest.mark.parametrize("rows", [[1, 2, None], None], ids=["rows", "names"])
@pytest.mark.parametrize("formula, removed, expected", [
    ("Weir.Mill", [], 40),
    ("Weir.Farm + Weir.Mill * 10", [], 440),
    ("Weir.Town", ["Weir.Town → X"], NO_TOWN),
    ("Weir", ["Weir.Town → X"], NO_TOWN),
    ("Weir.remainder", [], 0),
])
def test_equal_amounts_do_not_shift_the_links(formula, removed, expected, rows):
    """Town is removed and Lake is added. Each outlet takes 40, so the rows look alike."""
    g, weir, x = weir_model(formula, [["Town", 0.1], ["Farm", 0.1], ["Mill", 0.1]])
    editing.set_parameters(g, weir.id, {
        "mode": "amount", "outlets": [["Town", 40], ["Farm", 40], ["Mill", 40]]})
    chart = TimeHistoryResult("Levels")
    editing.add(g, chart)
    editing.link(g, weir.id, "Mill", chart.id, "series_1")

    outlets = [["Farm", 40], ["Mill", 40], ["Lake", 40]]
    assert editing.set_parameters(g, weir.id, {"outlets": outlets}, rows) == removed
    assert inputs(g, chart) == {"series_1": ("Weir", "Mill")}
    assert result(g, x) == expected


def test_an_open_input_takes_part_in_the_next_edit():
    g, weir, x = weir_model("Weir")
    editing.set_parameters(g, weir.id, {"outlets": [["Farm", 0.2]]})
    assert editing.set_parameters(g, weir.id, {"outlets": FARM_AND_TOWN}) == []
    assert x.formula == "Weir.Town" and result(g, x) == 10


@pytest.mark.parametrize("values", [
    {"units": "ML"},
    {"outlets": [["Mill", 0.3], ["Town", 0.25]]},
    {"outlets": [["Town", 0.2], ["Mill", 0.3]]},
    {"outlets": [["Mill", 0.3], ["Town", 0.2], ["Farm", 0.1]]},     # new, but not what X names
], ids=["units", "share", "order", "another outlet"])
def test_an_input_that_an_edit_left_open_stays_so_after_the_next(values):
    """What is called Town now is not the outlet that X was linked to."""
    g, weir, x = weir_model("Weir.Town")
    editing.set_parameters(g, weir.id, {"outlets": OTHER_TOWN}, rows_of(OTHER_TOWN))
    assert editing.set_parameters(g, weir.id, values) == []
    assert x.formula == "Weir.Town" and inputs(g, x) == {} and result(g, x) == OPEN_TOWN


@pytest.mark.parametrize("outlets, linked", [
    ([*TOWN_AND_FARM, ["City", 0.4]], True),
    ([["City", 0.4]], True),
    ([["City", 0.1]], True),                                        # another number of rows
    ([["City", 0.4], ["Farm", 0.2]], True),                         # another name and number
    (CITY_AND_FARM, False),                                         # Town has this name now
])
def test_an_open_input_is_linked_only_to_an_outlet_that_is_added(outlets, linked):
    g, weir, x = weir_model("weir.CITY + Weir.remainder")
    unlink(g, x)
    assert editing.set_parameters(g, weir.id, {"outlets": outlets}) == []
    # (The remainder was there before)
    assert inputs(g, x) == ({"weir.CITY": ("Weir", "City")} if linked else {})


@pytest.mark.parametrize("formula, unlinked, after, new_formula, removed, expected", [
    # They named two outlets, or one of them named none: the common input is open
    ("Weir.Town + Weir.Farm", "Weir.Town", OTHER_TOWN, "Weir.Town + Weir.Town",
     ["Weir.Farm → X"], OPEN_TOWN),
    ("Weir.Town - Weir.Farm", "Weir.Town", OTHER_TOWN, "Weir.Town - Weir.Town",
     ["Weir.Farm → X"], OPEN_TOWN),
    ("Weir + Weir.Farm", "Weir", OTHER_TOWN, "Weir.Town + Weir.Town",
     ["Weir.Farm → X"], OPEN_TOWN),
    ("Weir.Town + Weir.Farm", "Weir.Farm", OTHER_TOWN, "Weir.Town + Weir.Town",
     ["Weir.Town → X"], OPEN_TOWN),
    ("Weir.Town + Weir.City", "Weir.City", CITY_AND_FARM, "Weir.City + Weir.City",
     ["Weir.Town → X"], OPEN_CITY),
    # They named the same outlet: the one link is for both
    ("Weir + Weir.Town", "Weir", FARM_AND_TOWN, "Weir.Town + Weir.Town", [], 20),
    ("Weir + Weir.Town", "Weir.Town", FARM_AND_TOWN, "Weir.Town + Weir.Town", [], 20),
    ("Weir.town + Weir.Town", "Weir.town", CITY_AND_FARM, "Weir.City + Weir.City", [], 20),
])
def test_an_open_input_that_becomes_one_with_a_linked_one(
        formula, unlinked, after, new_formula, removed, expected):
    g, weir, x = weir_model(formula)
    unlink(g, x, unlinked)
    assert len(inputs(g, x)) == 1
    assert editing.set_parameters(g, weir.id, {"outlets": after}, rows_of(after)) == removed
    assert x.formula == new_formula and result(g, x) == expected


@pytest.mark.parametrize("formula, new_formula, removed", [
    ("Weir", "Weir.Town", []),
    ("Weir.Town", "Weir.Town", []),
    ("Weir.Town + Weir.Farm", "Weir.Town + Weir.Town", ["Weir.Farm → X"]),
    ("Weir + Weir.Farm", "Weir.Town + Weir.Town", ["Weir.Farm → X"]),
])
def test_a_later_edit_gives_the_name_of_a_removed_outlet_to_another(formula, new_formula, removed):
    g, weir, x = weir_model(formula)
    assert editing.set_parameters(g, weir.id, {"outlets": [["Farm", 0.2]]}) == ["Weir.Town → X"]
    assert editing.set_parameters(g, weir.id, {"outlets": [["Town", 0.2]]}) == removed
    assert x.formula == new_formula and result(g, x) == OPEN_TOWN


@pytest.mark.parametrize("formula, new_formula", [("Weir", "Weir"), ("Weir.Town", "Weir.City")])
def test_a_link_that_was_deleted_does_not_come_back_with_a_new_name(formula, new_formula):
    g, weir, x = weir_model(formula)
    unlink(g, x)
    assert editing.set_parameters(g, weir.id, {"outlets": CITY_AND_FARM}) == []
    assert x.formula == new_formula and inputs(g, x) == {}


@pytest.mark.parametrize("values", [
    {"units": "ML"}, {"outlets": [["Town", 0.3], ["Farm", 0.2]]}, {"outlets": FARM_AND_TOWN},
    {"outlets": OTHER_TOWN}, {"outlets": [["TOWN", 0.4], ["Farm", 0.2]]},
], ids=["units", "share", "order", "name passed on", "capitals"])
@pytest.mark.parametrize("formula", ["Weir", "Weir.Town", "Weir.remainder"])
def test_a_link_that_was_deleted_stays_deleted(formula, values):
    g, weir, x = weir_model(formula)
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)])
    assert editing.set_parameters(g, weir.id, values, rows_of(values.get("outlets"))) == []
    assert inputs(g, x) == {}


@pytest.mark.parametrize("formula, port, source, new_formula, expected", [
    ("Weir", "Weir", ("Weir", "Farm"), "Weir.Town", 20),
    ("Weir", "Weir", ("Feed", "value"), "Weir.Town", 100),
    # As one input they could not both keep their link, so they stay two
    ("Weir + Weir.Town", "Weir.Town", ("Weir", "Farm"), "Weir + Weir.Town", 30),
    ("Weir + Weir.Town", "Weir", ("Feed", "value"), "Weir + Weir.Town", 110),
])
def test_links_by_hand_give_the_same_after_another_order(formula, port, source, new_formula, expected):
    g, weir, x = weir_model(formula)
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id) if c.to_port_name == port])
    name, output = source
    editing.link(g, by_name(g, name).id, output, x.id, port)
    assert result(g, x) == expected
    assert editing.set_parameters(g, weir.id, {"outlets": FARM_AND_TOWN}) == []
    assert x.formula == new_formula and result(g, x) == expected


@pytest.mark.parametrize("by_hand, unlinked", [("Weir", "Weir.Town"), ("Weir.Town", "Weir")])
def test_an_open_input_does_not_get_a_link_by_hand(by_hand, unlinked):
    """Both say Town, but the one that is linked reads Farm. So they stay two inputs."""
    g, weir, x = weir_model("Weir + Weir.Town")
    unlink(g, x)
    editing.link(g, weir.id, "Farm", x.id, by_hand)
    assert editing.set_parameters(g, weir.id, {"outlets": FARM_AND_TOWN}) == []
    assert x.formula == "Weir + Weir.Town" and inputs(g, x) == {by_hand: ("Weir", "Farm")}
    assert result(g, x) == [f"'X': The formula uses '{unlinked}', but the link is missing"]


@pytest.mark.parametrize("other_link, removed", [
    (True, ["Weir.Farm → X", "Weir.Town → X"]), (False, ["Weir.Farm → X"])])
def test_inputs_that_get_one_name_but_read_two_outlets(other_link, removed):
    """Both say Town, in two spellings, and one is linked by hand to Farm."""
    g, weir, x = weir_model("Weir.Town + Weir.town")
    unlink(g, x, *(["Weir.town"] if other_link else []))
    editing.link(g, weir.id, "Farm", x.id, "Weir.town")
    assert sorted(editing.set_parameters(g, weir.id, {"outlets": CITY_AND_FARM})) == removed
    assert x.formula == "Weir.City + Weir.City" and result(g, x) == OPEN_CITY


@pytest.mark.parametrize("formula, port, source, after, expected", [
    ("Weir.Town + Weir.Farm", "Weir.Town", "Farm", OTHER_TOWN, OPEN_TOWN),
    ("Weir.Town + Weir.City", "Weir.City", "Town", CITY_AND_FARM, OPEN_CITY),
])
def test_inputs_that_get_one_name_but_named_two_outlets(formula, port, source, after, expected):
    """By hand both were linked to the same outlet, but the formula said something else."""
    g, weir, x = weir_model(formula)
    unlink(g, x, port)
    editing.link(g, weir.id, source, x.id, port)
    removed = editing.set_parameters(g, weir.id, {"outlets": after}, rows_of(after))
    assert removed == [f"Weir.{source} → X"] * 2
    assert result(g, x) == expected


def test_a_renamed_element_is_linked_only_where_it_is_named():
    g, weir, x = weir_model("Lake + Weir")
    unlink(g, x)
    editing.rename(g, by_name(g, "Feed").id, "Lake")
    assert inputs(g, x) == {"Lake": ("Lake", "value")}


def test_an_input_that_lost_its_link_is_not_given_to_an_added_outlet():
    """X says City, which there is not, and is linked by hand to Town. Town goes, City comes."""
    g, weir, x = weir_model("Weir.City")
    editing.link(g, weir.id, "Town", x.id, "Weir.City")
    outlets = [["City", 0.4], ["Farm", 0.2]]
    assert editing.set_parameters(g, weir.id, {"outlets": outlets}) == ["Weir.Town → X"]
    assert x.formula == "Weir.City" and result(g, x) == OPEN_CITY


def test_an_input_that_lost_its_link_is_not_given_to_a_new_name():
    """X says Farm and is linked by hand to Town, which goes. Farm gets a name that is new."""
    g, weir, x = weir_model("Weir.Farm")
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id)])
    editing.link(g, weir.id, "Town", x.id, "Weir.Farm")
    outlets = [["Mill", 0.3], ["City", 0.2]]
    assert editing.set_parameters(g, weir.id, {"outlets": outlets}) == ["Weir.Town → X"]
    assert x.formula == "Weir.City" and inputs(g, x) == {}


def test_an_outlet_that_no_formula_can_name():
    """Only a damaged file has one. The bare name stays, and is not linked to another outlet."""
    g, weir, x = weir_model("Weir", [["a b", 0.1], ["Farm", 0.2]])
    assert editing.set_parameters(g, weir.id, {"outlets": [["Farm", 0.2]]}) == ["Weir.a b → X"]
    assert x.formula == "Weir"
    assert result(g, x) == ["'X': The formula uses 'Weir', but the link is missing"]


# ── Several formulas in one element ───────────────────────────────────────────

CASES = [["Storage < 20", "0"], ["Storage < 50 and Rain > 0", "Rain * 2"]]


def picking(cases=CASES, otherwise="10.5", **formulas):
    """
    A Selector "Pick" with the Constants Storage, Rain and Snow and the Splitter Weir, all
    linked by name. One Expression per keyword is added after it. Returns the graph and Pick.
    """
    g, pick = ModelGraph(), Selector("Pick", cases=cases, otherwise=otherwise)
    weir = Splitter("Weir", outlets=[["Town", 0.1], ["Farm", 0.2]])
    others = [Expression(name, formula) for name, formula in formulas.items()]
    for element in (Constant("Storage", 30.0), Constant("Rain", 5.0), Constant("Snow", 7.0), weir, pick, *others):
        editing.add(g, element)
    return g, pick


def link_by_hand(g, element, port, source):
    """Whatever it is linked to now."""
    editing.delete(g, [], [c.id for c in g.get_connections_to_port(element.id, port)])
    editing.link(g, by_name(g, source).id, "value", element.id, port)


STORAGE, RAIN, SNOW = (("Storage", "value"), ("Rain", "value"), ("Snow", "value"))


def test_an_added_selector_is_linked_by_name():
    g, pick = picking()
    assert inputs(g, pick) == {"Storage": STORAGE, "Rain": RAIN}
    assert reopened(g) == state(g)


def test_rename_updates_every_formula_of_an_element():
    g, pick = picking([*CASES, ["storage > 90", "Weir.Farm"]], "Storage")
    editing.delete(g, [], [c.id for c in g.get_connections_to_port(pick.id, "storage")])
    links = _sources(g, pick)
    assert editing.rename(g, by_name(g, "Rain").id, "Wet") == []
    editing.rename(g, by_name(g, "Weir").id, "Gate")
    assert pick.formulas() == ["Storage < 20", "0", "Storage < 50 and Wet > 0", "Wet * 2",
                               "storage > 90", "Gate.Farm", "Storage"]
    assert _sources(g, pick) == links and _link_ports(g, pick) == {"Storage", "Wet", "Gate.Farm"}
    editing.rename(g, by_name(g, "Storage").id, "Tank")
    assert pick.formulas()[::2] == ["Tank < 20", "Tank < 50 and Wet > 0", "Tank > 90", "Tank"]
    assert inputs(g, pick)["Tank"] == ("Tank", "value") and list(pick.input_ports) == ["Tank", "Wet", "Gate.Farm"]
    assert reopened(g) == state(g)


def test_rename_of_two_spellings_in_two_formulas():
    """They become one input, as if they were in one formula."""
    g, pick = picking([["Rain > 0", "rain"]], "Storage")
    link_by_hand(g, pick, "rain", "Snow")
    assert sorted(editing.rename(g, by_name(g, "Rain").id, "Wet")) == ["Snow.value → Pick", "Wet.value → Pick"]
    assert pick.cases == [["Wet > 0", "Wet"]] and inputs(g, pick) == {"Storage": STORAGE}


def test_rename_that_one_formula_has_no_room_for():
    """All of them stay, or two rows with the same name would be two inputs."""
    long = "Rain" + " " * 9_990 + "* 2"
    g, pick = picking([["Rain > 0", long], ["Rain >", "1"]], X="Rain")
    before = pick.formulas()
    assert editing.rename(g, by_name(g, "Rain").id, "Rain_gauge") == []
    assert pick.formulas() == before and inputs(g, pick) == {"Rain": ("Rain_gauge", "value")}
    assert editing.formulas_left_alone(g, "Rain") == ["Pick"]


def test_rename_beside_a_formula_that_cannot_be_read():
    g, pick = picking([["Rain > 0", "Rain + "]], "Rain")
    editing.rename(g, by_name(g, "Rain").id, "Wet")
    assert pick.formulas() == ["Wet > 0", "Rain + ", "Wet"] and inputs(g, pick) == {"Wet": ("Wet", "value")}
    assert editing.formulas_left_alone(g, "Rain") == ["Pick"]


def test_rename_links_every_formula_that_waited():
    g, pick = picking([["Wet > 0", "1"]], "Rain")
    editing.rename(g, by_name(g, "Snow").id, "Wet")
    assert inputs(g, pick) == {"Wet": ("Wet", "value"), "Rain": RAIN}


def test_free_name_knows_every_formula():
    g, _ = picking([["1", "Lake_1 + 2"]], "Lake_2.value")
    assert editing.free_name(g, "Lake") == "Lake_3"


def test_a_name_that_is_new_in_a_formula_is_linked():
    """The others stay as they are: linked by hand, or not at all."""
    g, pick = picking([["Storage < 20", "Rain"]], "0")
    link_by_hand(g, pick, "Rain", "Snow")
    editing.delete(g, [], [c.id for c in g.get_connections_to_port(pick.id, "Storage")])
    rows = [["Storage < 30", "Rain * 2"], ["Snow > 0", "Weir.farm"]]
    assert editing.set_parameters(g, pick.id, {"cases": rows}) == []
    assert pick.cases == rows and list(pick.input_ports) == ["Storage", "Rain", "Snow", "Weir.farm"]
    assert inputs(g, pick) == {"Rain": SNOW, "Snow": SNOW, "Weir.farm": ("Weir", "Farm")}
    assert reopened(g) == state(g)


def test_a_name_that_is_gone_from_a_formula():
    """Its link stays as long as another formula has the name. This is what the user typed, so nobody is told."""
    g, pick = picking()
    links = _sources(g, pick)
    assert editing.set_parameters(g, pick.id, {"cases": [["storage < 20", "Rain"]]}) == []
    assert _sources(g, pick) == links and _link_ports(g, pick) == {"storage", "Rain"}
    assert editing.set_parameters(g, pick.id, {"cases": [], "otherwise": "RAIN"}) == []
    assert inputs(g, pick) == {"RAIN": RAIN}


def test_other_values_of_an_element_with_formulas_leave_its_links():
    g, pick = picking([["Storage < 20", "Nothing"]], "Rain")
    editing.delete(g, [], [c.id for c in g.get_connections_to_port(pick.id, "Rain")])
    links = _sources(g, pick)
    assert editing.set_parameters(g, pick.id, {"units": "ML"}) == [] and pick.units == "ML"
    assert _sources(g, pick) == links and len(links) == 1


@pytest.mark.parametrize("kind", [Expression, Selector])
def test_an_open_input_stays_open_when_the_formula_changes(kind):
    """The user removed its link. Only a name that is new in the formula is linked."""
    g = ModelGraph()
    x = Expression("X", "Rain") if kind is Expression else Selector("X", otherwise="Rain")
    for element in (Constant("Rain"), Constant("Snow"), x):
        editing.add(g, element)
    editing.delete(g, [], g.connections)
    if kind is Expression:
        editing.set_formula(g, x.id, "rain * 2 + Snow")
    else:
        editing.set_parameters(g, x.id, {"otherwise": "rain * 2 + Snow"})
    assert list(x.input_ports) == ["rain", "Snow"] and inputs(g, x) == {"Snow": SNOW}


def test_an_open_input_does_not_get_the_link_of_a_spelling_that_is_gone():
    """The user changes only the otherwise. The condition would test Snow instead of Rain, without a word."""
    g, pick = picking([["rain > 6", "1"]], "Rain", X="Pick")
    link_by_hand(g, pick, "Rain", "Snow")
    unlink(g, pick, "rain")
    is_open = ["'Pick': A formula uses 'rain', but the link is missing"]
    assert result(g, pick) == is_open
    assert editing.set_parameters(g, pick.id, {"otherwise": "0"}) == []
    assert inputs(g, pick) == {} and result(g, pick) == is_open


@pytest.mark.parametrize("kind", [Expression, Selector])
@pytest.mark.parametrize("still_open, linked, after, links", [
    ("rain", "Rain", ["rain", "0"], {}),
    ("Rain", "rain", ["Rain", "0"], {}),
    ("rain", "Rain", ["rain", "RAIN"], {"RAIN": SNOW}),         # only the new one takes the link over
    ("rain", "Rain", ["RAIN", "rain"], {"RAIN": SNOW}),
    ("rain", "Rain", ["rain", "Rain + RAIN"], {"Rain": SNOW}),  # it is still in use
    ("rain", "Rain", ["RAIN", "0"], {"RAIN": SNOW}),
    ("weir.Town", "Weir.Town", ["weir.Town", "0"], {}),
    ("Weir.town", "Weir.Town", ["Weir.town", "WEIR.Town"], {"WEIR.Town": SNOW}),
])
def test_two_spellings_when_the_formula_changes(kind, still_open, linked, after, links):
    """An input that was there has the same link afterwards, or none. Only a new one can get one."""
    g, pick = picking([[f"{still_open} > 6", "1"]], linked, X=f"{still_open} + {linked}")
    x = pick if kind is Selector else by_name(g, "X")
    link_by_hand(g, x, linked, "Snow")
    unlink(g, x, still_open)
    first, second = after
    if kind is Selector:
        assert editing.set_parameters(g, x.id, {"cases": [[f"{first} > 6", "1"]], "otherwise": second}) == []
    else:
        editing.set_formula(g, x.id, f"{first} + {second}")
    assert inputs(g, x) == links
    assert reopened(g) == state(g)


@pytest.mark.parametrize("new_name", ["Wet", "rain", "RAIN"])
def test_an_open_spelling_when_the_element_is_renamed(new_name):
    """Both become one input. It is open, because they did not read the same, and that is told."""
    g, pick = picking([["rain > 6", "1"]], "Rain")
    link_by_hand(g, pick, "Rain", "Snow")
    unlink(g, pick, "rain")
    assert editing.rename(g, by_name(g, "Rain").id, new_name) == ["Snow.value → Pick"]
    assert pick.formulas() == [f"{new_name} > 6", "1", new_name] and inputs(g, pick) == {}


@pytest.mark.parametrize("before, after, removed, links", [
    # Two spellings of the element stay two inputs, and each has what it had
    (("weir.Town", "Weir.Town"), ("weir.City", "Weir.City"), [], {"Weir.City": SNOW}),
    # Two spellings of the outlet become one, and they did not read the same
    (("Weir.town", "Weir.Town"), ("Weir.City", "Weir.City"), ["Snow.value → Pick"], {}),
])
def test_an_open_spelling_when_the_outlet_is_renamed(before, after, removed, links):
    g, pick = picking([[f"{before[0]} > 6", "1"]], before[1])
    link_by_hand(g, pick, before[1], "Snow")
    unlink(g, pick, before[0])
    assert editing.set_parameters(
        g, by_name(g, "Weir").id, {"outlets": [["City", 0.1], ["Farm", 0.2]]}) == removed
    assert pick.formulas() == [f"{after[0]} > 6", "1", after[1]] and inputs(g, pick) == links


@pytest.mark.parametrize("values, message", [
    ({"cases": [["1", "2"], ["Rain > (", "2"]]}, "'Pick': Cases, row 2, If: "),
    ({"cases": [["1", "2"], ["Rain", ""]]}, "'Pick': Cases, row 2, Then: Formula is empty"),
    ({"otherwise": "pick + 1"}, "'Pick': Otherwise: 'Pick' cannot use its own value"),
    ({"cases": [["Rain", "2"], ["1", "Later"]]},
     "'Pick': Cases, row 2, Then: 'Pick' cannot use 'Later', because 'Later' is itself calculated from 'Pick'. "
     "Put a Lag between them to break the loop. If the element after the Lag has a formula, "
     "use the Lag in the formula."),
    # In another case it is linked by hand, but not in this one
    ({"cases": [["late", "Late"]]}, "'Pick': Cases, row 1, Then: 'Pick' cannot use 'Late'"),
])
def test_a_refused_formula_is_named_with_its_place(values, message):
    g, pick = picking([["late", "0"]], Late="Pick * 2", Later="Late + 1")
    assert inputs(g, pick) == {}
    editing.link(g, by_name(g, "Snow").id, "value", pick.id, "late")
    assert refused(g, editing.set_parameters, pick.id, values).startswith(message)
    assert editing.parameters_problem(g, pick.id, values).startswith(message.removeprefix("'Pick': "))


def test_a_loop_through_a_store_is_none():
    g, pick = picking()
    editing.add(g, WaterStore("Tank"))
    editing.link(g, pick.id, "value", by_name(g, "Tank").id, "inflow")
    editing.set_parameters(g, pick.id, {"cases": [["Tank < 5", "1"]]})
    assert inputs(g, pick) == {"Tank": ("Tank", "storage")}


def test_a_formula_that_is_left_alone_does_not_stop_other_changes():
    """Late came after Pick, and uses it. So the input stays open, and the model check names it."""
    g, pick = picking([["Late > 0", "1"]], Late="Pick * 2")
    assert inputs(g, pick) == {}
    editing.set_parameters(g, pick.id, {"cases": [["Rain", "2"], ["Late > 0", "1"]], "units": "ML"})
    assert inputs(g, pick) == {"Rain": RAIN}
    assert "cannot use 'Late'" in refused(g, editing.set_parameters, pick.id, {"cases": [["Late > 1", "1"]]})


def test_deleting_what_a_selector_names():
    g, pick = picking()
    editing.delete(g, [by_name(g, "Rain").id])
    assert pick.cases == CASES and inputs(g, pick) == {"Storage": STORAGE}
    assert "'Pick': A formula uses 'Rain', but no element has that name" in {
        error.message for error in ModelValidator(g).validate_all()}
    editing.add(g, Constant("rain"))
    assert inputs(g, pick) == {"Storage": STORAGE, "Rain": ("rain", "value")}


def test_outlets_that_a_selector_names():
    g, pick = picking([["Weir > 1", "Weir.Town"], ["weir.farm < 1", "Weir.Farm"]], "Weir.remainder")
    weir = by_name(g, "Weir")
    town, farm, rest = (("Weir", name) for name in ("Town", "Farm", "remainder"))
    assert inputs(g, pick) == {
        "Weir": town, "Weir.Town": town, "weir.farm": farm, "Weir.Farm": farm, "Weir.remainder": rest}
    assert editing.set_parameters(g, weir.id, {"outlets": [["Town", 0.1], ["Mill", 0.2]]}) == []
    assert pick.formulas() == ["Weir > 1", "Weir.Town", "weir.Mill < 1", "Weir.Mill", "Weir.remainder"]
    assert editing.set_parameters(g, weir.id, {"outlets": [["Mill", 0.2]]}) == ["Weir.Town → Pick"]
    assert pick.formulas()[:2] == ["Weir.Town > 1", "Weir.Town"]        # one input now
    assert inputs(g, pick) == {
        "weir.Mill": ("Weir", "Mill"), "Weir.Mill": ("Weir", "Mill"), "Weir.remainder": rest}
    assert reopened(g) == state(g)


# ── Outputs that come and go ──────────────────────────────────────────────────

BLUE_MOUNTAINS = next(p for p in EXAMPLES if p.stem.startswith("BlueMountains"))


def test_an_input_that_lost_its_link_stays_open():
    """It was linked by hand to an output that is gone, not to the one that it names."""
    g, x = ModelGraph(), Expression("X", "R + R.volume")
    reservoir = Reservoir("R", bathymetry=[[0.0, 0.0, 0.0], [1.0, 10.0, 5.0]])
    for element in (reservoir, x):
        editing.add(g, element)
    editing.delete(g, [], [c.id for c in g.get_connections_to(x.id) if c.to_port_name == "R"])
    editing.link(g, reservoir.id, "area", x.id, "R")
    reservoir.bathymetry = []
    reservoir.rebuild_output_ports()
    assert editing.refresh_links(g, reservoir.id) == ["R.area → X"]
    assert inputs(g, x) == {"R.volume": ("R", "volume")}


def test_clearing_the_curve(tmp_path):
    g, settings, _ = ModelSerialiser.load(BLUE_MOUNTAINS)
    reservoir, evaporation = by_name(g, "BlueReservoir"), by_name(g, "EvapLoss")
    curve = reservoir.bathymetry
    reservoir.bathymetry = []
    reservoir.rebuild_output_ports()
    assert sorted(editing.refresh_links(g, reservoir.id)) == [
        "BlueReservoir.area → EvapLoss", "BlueReservoir.level → Level_Plot"]
    assert "BlueReservoir.area" not in inputs(g, evaporation)

    ModelSerialiser.save(g, settings, tmp_path / "copy.hydrosim")
    repairs = []
    reopened, _, _ = ModelSerialiser.load(tmp_path / "copy.hydrosim", repairs)
    assert repairs == [] and state(reopened) == state(g)

    reservoir.bathymetry = curve
    before = list(reservoir.output_ports)
    reservoir.rebuild_output_ports()
    assert editing.refresh_links(g, reservoir.id, before) == []
    assert inputs(g, evaporation)["BlueReservoir.area"] == ("BlueReservoir", "area")


def test_refresh_links_fills_only_what_names_an_added_output():
    """The user removed the link to the volume. The curve brings back the level, and no more."""
    g, x = ModelGraph(), Expression("X", "R + r.volume + R.level")
    reservoir = Reservoir("R")
    for element in (reservoir, x):
        editing.add(g, element)
    editing.delete(g, [], g.connections)
    before = list(reservoir.output_ports)
    assert editing.refresh_links(g, reservoir.id, before) == [] and inputs(g, x) == {}
    reservoir.bathymetry = [[0.0, 0.0, 0.0], [1.0, 10.0, 5.0]]
    reservoir.rebuild_output_ports()
    assert editing.refresh_links(g, reservoir.id, before) == []
    assert inputs(g, x) == {"R.level": ("R", "level")}


# ── What a drop of one element on another can mean ────────────────────────────

def dropped(g, source, target):
    """The links that a drop can mean, as (output, input, name for the formula)."""
    choices = editing.link_choices(g, by_name(g, source).id, by_name(g, target).id)
    assert bool(choices) != bool(editing.no_link_reason(g, by_name(g, source).id, by_name(g, target).id))
    return [(choice.from_port, choice.to_port, choice.names) for choice in choices]


def why_not(g, source, target):
    """The reason why a drop can mean no link, which must be one for people."""
    assert dropped(g, source, target) == []
    reason = editing.no_link_reason(g, by_name(g, source).id, by_name(g, target).id)
    assert words_of_a_programmer(reason) == []
    return reason


def with_elements(*elements):
    g = ModelGraph()
    for element in elements:
        editing.add(g, element)
    return g


def link_named(g, source, output, target, port):
    editing.link(g, by_name(g, source).id, output, by_name(g, target).id, port)


def test_a_drop_on_a_store_offers_its_open_inputs():
    g = with_elements(Constant("Rain"), WaterStore("S"))
    assert dropped(g, "Rain", "S") == [("value", "inflow", ""), ("value", "outflow", "")]
    link_named(g, "Rain", "value", "S", "inflow")
    assert dropped(g, "Rain", "S") == [("value", "outflow", "")]
    link_named(g, "Rain", "value", "S", "outflow")
    assert why_not(g, "Rain", "S") == "Every input of 'S' has a link already"


def test_a_drop_offers_the_outputs_first():
    g = with_elements(WaterStore("Upper"), WaterStore("Lower"))
    assert dropped(g, "Upper", "Lower") == [
        (output, port, "") for output in ("storage", "overflow", "deficit") for port in ("inflow", "outflow")]


def test_a_drop_on_a_chart_offers_its_next_series():
    g = with_elements(WaterStore("S"), TimeHistoryResult("Plot"))
    for series in ("series_1", "series_2"):
        assert dropped(g, "S", "Plot") == [
            ("storage", series, ""), ("overflow", series, ""), ("deficit", series, "")]
        link_named(g, "S", "storage", "Plot", series)


def test_a_drop_on_a_chart_that_is_full():
    g = with_elements(Constant("Rain"), TimeHistoryResult("Plot"))
    for n in range(1, 9):
        link_named(g, "Rain", "value", "Plot", f"series_{n}")
    assert why_not(g, "Rain", "Plot") == "'Plot' shows 8 series already, and a chart can show no more"


def test_of_the_inputs_that_grow_only_the_first_open_one_is_offered():
    """A file can have several that are open, and each of them can be linked."""
    g = with_elements(Constant("Rain"), Sum("Total"))
    by_name(g, "Total").set_input_count(4)
    link_named(g, "Rain", "value", "Total", "in_1")
    assert dropped(g, "Rain", "Total") == [("value", "in_2", "")]


def test_a_drop_on_a_formula_that_names_the_source():
    x = Expression("X", "rain + S.Overflow + S")
    g = with_elements(Constant("Rain"), WaterStore("S"), x)
    unlink(g, x)
    assert dropped(g, "Rain", "X") == [("value", "rain", "")]
    assert dropped(g, "S", "X") == [("overflow", "S.Overflow", ""), ("storage", "S", "")]
    link_named(g, "S", "storage", "X", "S")
    assert dropped(g, "S", "X") == [("overflow", "S.Overflow", "")]


@pytest.mark.parametrize("target", [Expression("X", "Rain * 2"), Selector("X", otherwise="Rain * 2")])
def test_a_drop_on_a_formula_that_is_linked_already(target):
    g = with_elements(Constant("Rain"), Constant("Snow"), target)
    assert why_not(g, "Rain", "X") == "'X' is linked to 'Rain' already"
    link_by_hand(g, target, "Rain", "Snow")
    assert why_not(g, "Rain", "X") == "The formulas of 'X' use 'Rain', but another element is linked there already"


def test_a_drop_on_an_expression_that_does_not_name_the_source():
    g, x = model(X="Max * 2")
    assert editing.link_choices(g, by_name(g, "Rain").id, x.id) == [editing.LinkChoice("value", "", "Rain")]
    choices = dropped(g, "S", "X")
    assert choices == [("storage", "", "S"), ("overflow", "", "S.overflow"), ("deficit", "", "S.deficit")]
    for output, _, names in choices:    # and the formula reads that output then
        editing.set_formula(g, x.id, names)
        assert inputs(g, x) == {names: ("S", output)}


def test_a_drop_on_an_expression_that_names_no_output_of_the_source():
    g = with_elements(Constant("Rain"), Expression("X", "Rain.depth"))
    assert dropped(g, "Rain", "X") == [("value", "", "Rain")]


def test_a_drop_on_a_selector():
    g, pick = picking()
    unlink(g, pick, "Rain")
    assert dropped(g, "Rain", "Pick") == [("value", "Rain", "")]
    assert why_not(g, "Snow", "Pick") == (
        "The formulas of 'Pick' do not use 'Snow', so select 'Pick' and write the name there")


def test_a_drop_that_would_make_a_loop():
    g, _ = model(X="Rain * 2", Y="X + 1")
    assert why_not(g, "Y", "X") == (
        f"'Y' cannot be linked to 'X', because 'Y' is itself calculated from 'X'. {BREAK_A_LOOP}")


def test_a_drop_of_a_store_on_what_feeds_it():
    g, _ = model(X="Rain * 2")
    link_named(g, "X", "value", "S", "inflow")
    assert dropped(g, "S", "X") == [
        ("storage", "", "S"), ("overflow", "", "S.overflow"), ("deficit", "", "S.deficit")]


def test_a_drop_that_can_never_be_a_link():
    g = with_elements(Constant("Rain"), WaterStore("S"), TimeHistoryResult("Plot"), Expression("X", "Rain"))
    for name in ("Rain", "S", "Plot", "X"):
        assert why_not(g, name, name) == f"'{name}' cannot be linked to itself"
    assert why_not(g, "Plot", "S") == "'Plot' is a chart, which only shows values and gives none to other elements"
    # Not that it would make a loop, as a Lag would not help
    assert why_not(g, "X", "Rain") == why_not(g, "S", "Rain") == "'Rain' takes no input"


def test_the_labels_of_the_choices():
    assert editing.LinkChoice("overflow", "inflow").label == "overflow → inflow"
    assert editing.LinkChoice("overflow", "", "S.overflow").label == "overflow → formula"


@pytest.mark.parametrize("target", ELEMENT_TYPES)
@pytest.mark.parametrize("source", ELEMENT_TYPES)
def test_a_drop_of_any_kind_of_element_on_any_other(source, target):
    a, b = ELEMENT_TYPES[source]("A"), ELEMENT_TYPES[target]("B")
    g = with_elements(a, b)
    choices, reason = editing.link_choices(g, a.id, b.id), editing.no_link_reason(g, a.id, b.id)
    assert bool(choices) != bool(reason)
    assert words_of_a_programmer(reason) == []
    for choice in choices:
        if choice.to_port:
            conn = editing.link(g, a.id, choice.from_port, b.id, choice.to_port)
            editing.delete(g, [], [conn.id])


# ── Copy and paste ────────────────────────────────────────────────────────────

# What SoilMoisture is calculated from, and itself, in the order of the model
SOIL = ["Daily_Rainfall", "PET", "RunoffCoeff", "RunoffRate", "ActualET", "NetSoilInflow", "SoilMoisture"]


def hawkesbury():
    path = next(path for path in EXAMPLES if path.stem == "Hawkesbury_Water_Balance_2020")
    return ModelSerialiser.load(path)[0]


def copy_of(g, *names):
    """The text of a copy. copy() must not change the model."""
    before = state(g)
    text = editing.copy(g, [by_name(g, name).id for name in names])
    assert state(g) == before
    return text


def pasted(g, text, *shift, not_kept=()):
    """
    The new elements, by their names. What was there must be as before, and all links into or out
    of a new element must fit it, also after the model was saved and opened. `not_kept` are the
    links of the originals that paste() has to tell of.
    """
    elements, links, ports, _ = state(g)
    ids, told = editing.paste(g, text, *shift)
    assert told == [*not_kept]
    elements_now, links_now, ports_now, _ = state(g)
    assert elements_now[:len(elements)] == elements and links_now[:len(links)] == links
    assert ports_now.items() >= ports.items()
    assert ids == [element["id"] for element in elements_now[len(elements):]]
    assert reopened(g) == state(g)
    return {g.get_element(element_id).name: g.get_element(element_id) for element_id in ids}


def named_links(g):
    """Every link as (source, output, target, input), with the names of the elements."""
    return {(g.get_element(c.from_element_id).name, c.from_port_name,
             g.get_element(c.to_element_id).name, c.to_port_name) for c in g.connections.values()}


def test_a_copy_of_several_elements_in_the_same_model():
    g = hawkesbury()
    before, places = named_links(g), {name: by_name(g, name).position for name in SOIL}
    new = pasted(g, copy_of(g, *reversed(SOIL)))
    assert list(new) == [f"{name}_2" for name in SOIL]      # in the order of the model
    assert new["RunoffRate_2"].formula == "Daily_Rainfall_2 * RunoffCoeff_2"
    assert new["ActualET_2"].formula == "min(PET_2, Daily_Rainfall_2 * 0.7)"
    assert new["NetSoilInflow_2"].formula == "Daily_Rainfall_2 - RunoffRate_2 - ActualET_2"
    # The links among them, and none from or to an original
    formulas = {"RunoffRate", "ActualET", "NetSoilInflow"}
    assert named_links(g) - before == {
        (f"{source}_2", output, f"{target}_2", f"{port}_2" if target in formulas else port)
        for source, output, target, port in before if {source, target} <= set(SOIL)}
    for name, (x, y) in places.items():
        assert new[f"{name}_2"].position == (x + 20, y + 20)
    assert not {element.id for element in new.values()} & {by_name(g, name).id for name in SOIL}


def test_a_copy_has_the_values_of_the_original_and_shares_nothing_with_it():
    g = hawkesbury()
    by_name(g, "PET").description = "From the station"
    text = copy_of(g, *SOIL)
    new, again = pasted(g, text), pasted(g, text)
    for name in SOIL:
        old, one = by_name(g, name).to_dict(), new[f"{name}_2"].to_dict()
        assert type(new[f"{name}_2"]) is type(by_name(g, name))
        for key in {"description", *(["parameters"] if "formula" not in old["parameters"] else [])}:
            assert one[key] == old[key]
    new["PET_2"].data[0][1] = 77.0
    assert by_name(g, "PET").data[0][1] != 77.0 != again["PET_3"].data[0][1]


def test_a_copy_gives_the_results_of_the_original():
    g = hawkesbury()
    pasted(g, copy_of(g, *SOIL, "SoilMoisture_Plot"))
    results = SimulationRunner(g, run_settings(60)).run()
    old, new = (results.get_series(by_name(g, name).id, "storage") for name in ("SoilMoisture", "SoilMoisture_2"))
    assert len(old) == 60 and list(old) == list(new) and max(old) > 0


def test_a_formula_alone_uses_the_originals():
    g = hawkesbury()
    new = pasted(g, copy_of(g, "RunoffRate"))
    assert list(new) == ["RunoffRate_2"] and new["RunoffRate_2"].formula == "Daily_Rainfall * RunoffCoeff"
    assert inputs(g, new["RunoffRate_2"]) == {
        "Daily_Rainfall": ("Daily_Rainfall", "value"), "RunoffCoeff": ("RunoffCoeff", "value")}


def test_a_formula_uses_copies_and_originals_together():
    g, x = model(X="Rain * 2 + Rainfall + S.overflow + s")
    new = pasted(g, copy_of(g, "X", "Rain", "S"))
    assert new["X_2"].formula == "Rain_2 * 2 + Rainfall + S_2.overflow + S_2"
    assert inputs(g, new["X_2"]) == {
        "Rain_2": ("Rain_2", "value"), "Rainfall": ("Rainfall", "value"),
        "S_2.overflow": ("S_2", "overflow"), "S_2": ("S_2", "storage")}


def test_a_selector_is_copied_with_all_its_formulas():
    g, pick = picking([["Rain > 6", "Snow"]], "Rain")
    new = pasted(g, copy_of(g, "Pick", "Rain"))
    assert new["Pick_2"].formulas() == ["Rain_2 > 6", "Snow", "Rain_2"]
    assert inputs(g, new["Pick_2"]) == {"Rain_2": ("Rain_2", "value"), "Snow": SNOW}


def test_a_copied_store_has_no_inflow():
    g = hawkesbury()
    new = pasted(g, copy_of(g, "SoilMoisture"))
    assert g.get_connections_to(new["SoilMoisture_2"].id) == g.get_connections_from(new["SoilMoisture_2"].id) == []


def test_a_copied_chart_keeps_the_series_that_come_from_copies():
    g = hawkesbury()
    new = pasted(g, copy_of(g, "SoilMoisture", "SoilMoisture_Plot", "Groundwater_Plot", "ShallowGroundwater"))
    assert inputs(g, new["SoilMoisture_Plot_2"]) == {
        "series_1": ("SoilMoisture_2", "storage"), "series_2": ("SoilMoisture_2", "overflow")}
    assert inputs(g, new["Groundwater_Plot_2"]) == {"series_1": ("ShallowGroundwater_2", "storage")}
    assert list(new["Groundwater_Plot_2"].input_ports) == ["series_1", "series_2"]      # one is free


def test_the_series_of_a_copied_chart_move_up():
    """As when an element is deleted: a chart has no gaps, also after the model is saved and opened."""
    g = hawkesbury()
    new = pasted(g, copy_of(g, "Daily_Rainfall", "Groundwater_Plot"))
    assert inputs(g, new["Groundwater_Plot_2"]) == {"series_1": ("Daily_Rainfall_2", "value")}


def test_a_chart_with_all_its_series():
    g = with_elements(Constant("Rain"), TimeHistoryResult("Plot"))
    for n in range(1, 9):
        link_named(g, "Rain", "value", "Plot", f"series_{n}")
    new = pasted(g, copy_of(g, "Rain", "Plot"))
    assert inputs(g, new["Plot_2"]) == {f"series_{n}": ("Rain_2", "value") for n in range(1, 9)}


def test_the_place_of_a_copy():
    """It is the shift away, also from a place that is not on the grid."""
    g = with_elements(Constant("Rain", position=(13.5, -7.0)))
    text = copy_of(g, "Rain")
    assert pasted(g, text)["Rain_2"].position == (33.5, 13.0)
    assert pasted(g, text, (40.0, 40.0))["Rain_3"].position == (53.5, 33.0)
    assert pasted(g, text, (0.0, -5.0))["Rain_4"].position == (13.5, -12.0)


def test_what_copy_takes():
    g = hawkesbury()
    ids = [by_name(g, name).id for name in SOIL]
    assert editing.copy(g, []) == editing.copy(g, ["gone"]) == ""
    text = editing.copy(g, ids)
    assert editing.copy(g, reversed(ids)) == editing.copy(g, iter([*ids, ids[0], "gone"])) == text


def model_file(g):
    return snapshot.take(g, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None))


def changed_copy(change):
    """The copy of a store and its inflow, after change(data)."""
    g = with_elements(Constant("Rain"), WaterStore("S"))
    link_named(g, "Rain", "value", "S", "inflow")
    data = json.loads(editing.copy(g, g.elements))
    change(data)
    return json.dumps(data)


@pytest.mark.parametrize("text", [
    "", " ", "Rain", "{", "[]", "null", "3", '"copy"', "{}", '{"elements": [], "connections": []}', "[" * 100_000,
    "9" * 5000, model_file(hawkesbury()),
], ids=lambda text: text[:12] or "nothing")
def test_what_is_not_a_copy_is_refused(text):
    g = hawkesbury()
    message = refused(g, editing.paste, text)
    assert message == "This is not a copy of elements"


@pytest.mark.parametrize("change", [
    lambda data: data.pop("elements"),
    lambda data: data.pop("connections"),
    lambda data: data.update(elements=3),
    lambda data: data["elements"].append("Rain"),
    lambda data: data["elements"][1].update(type="Glacier"),
    lambda data: data["elements"][1].update(type=["WaterStore"]),
    lambda data: data["elements"][1].pop("name"),
    lambda data: data["elements"][1].update(name=None),
    lambda data: data["elements"][1].update(position=["x", 0]),
    lambda data: data["elements"][1].update(position=[1e999, 0]),
    lambda data: data["elements"][1].update(parameters=None),
    lambda data: data["elements"][1]["parameters"].update(initial_storage="much"),
    lambda data: data["elements"].append(data["elements"][1]),
    lambda data: data["connections"][0].update(to_port_name="nothing"),
    lambda data: data["connections"][0].update(from_element_id="gone"),
    lambda data: data["connections"].append(data["connections"][0]),
])
def test_a_damaged_copy_is_refused(change):
    message = refused(hawkesbury(), editing.paste, changed_copy(change))
    assert message == "The copy is damaged and cannot be pasted"


def test_a_copy_of_a_later_form_is_refused():
    def change(data):
        (marker,) = data.keys() - {"elements", "connections"}
        data[marker] += 1

    assert refused(hawkesbury(), editing.paste, changed_copy(change)) == "This is not a copy of elements"


# The names of copies

@pytest.mark.parametrize("names, copied, new", [
    (["Tank"], "Tank", ["Tank_2", "Tank_3", "Tank_4"]),
    (["Tank", "Tank_2"], "Tank_2", ["Tank_3", "Tank_4", "Tank_5"]),
    (["Tank_2", "Tank_3"], "Tank_2", ["Tank_4", "Tank_5", "Tank_6"]),
    (["Tank_2", "tank_3"], "Tank_2", ["Tank_4", "Tank_5", "Tank_6"]),
    (["Tank_9"], "Tank_9", ["Tank_10", "Tank_11", "Tank_12"]),
    (["Tank_a", "T2"], "Tank_a", ["Tank_a_2", "Tank_a_3", "Tank_a_4"]),
    (["T2"], "T2", ["T2_2", "T2_3", "T2_4"]),
    (["_2"], "_2", ["_2_2", "_2_3", "_2_4"]),
    (["T_" + "9" * 5000], "T_" + "9" * 5000, [f"T_{'9' * 5000}_{n}" for n in (2, 3, 4)]),
])
def test_the_names_of_copies(names, copied, new):
    g = with_elements(*(Constant(name) for name in names))
    text = copy_of(g, copied)
    assert [name for _ in new for name in pasted(g, text)] == new


def test_copies_of_one_paste_never_share_a_name():
    g, x = model(X="Rain + Rain_2")
    editing.add(g, Constant("Rain_2"))
    new = pasted(g, copy_of(g, "Rain", "Rain_2", "X"))
    assert list(new) == ["Rain_3", "X_2", "Rain_4"]
    assert new["X_2"].formula == "Rain_3 + Rain_4"
    assert inputs(g, new["X_2"]) == {"Rain_3": ("Rain_3", "value"), "Rain_4": ("Rain_4", "value")}


def test_names_that_change_places():
    """Rain becomes Rain_2 while Rain_2 becomes Rain_3, all at the same time."""
    g, x = model(X="Rain - Rain_2")
    editing.add(g, Constant("Rain_2"))
    text, other = copy_of(g, "Rain", "Rain_2", "X"), with_elements(Constant("Rain"))
    new = pasted(other, text)
    assert list(new) == ["Rain_2", "X", "Rain_3"] and new["X"].formula == "Rain_2 - Rain_3"
    assert inputs(other, new["X"]) == {"Rain_2": ("Rain_2", "value"), "Rain_3": ("Rain_3", "value")}


def test_a_name_that_a_formula_waits_for_is_passed_over():
    g, x = model(X="Rain_2.value * Rain")
    new = pasted(g, copy_of(g, "Rain"))
    assert list(new) == ["Rain_3"] and set(inputs(g, x)) == {"Rain"}


def test_a_name_that_a_copied_formula_waits_for_is_passed_over():
    """Or the copy of Rain would answer a name that meant something else."""
    g, x = model(X="Rain + Rain_2")
    new = pasted(with_elements(Constant("Rain")), copy_of(g, "Rain", "X"))
    assert list(new) == ["Rain_3", "X"] and new["X"].formula == "Rain_3 + Rain_2"


def test_a_name_that_a_copied_formula_means_for_another_element_is_not_kept():
    """In an old file two names can differ only in their case, and then X is not sure to mean one of them."""
    g = ModelGraph()
    for element in (Constant("Rain"), Constant("RAIN"), Expression("X", "rain * 2")):
        g.add_element(element)
    other = ModelGraph()
    new = pasted(other, copy_of(g, "Rain", "X"))
    assert list(new) == ["Rain", "X"] and new["X"].formula == "rain * 2"
    new = pasted(ModelGraph(), editing.copy(g, g.elements))
    assert list(new) == ["Rain_2", "RAIN_3", "X"] and new["X"].formula == "rain * 2"
    assert list(new["X"].input_ports) == ["rain"]


# A copy keeps its name where that is free

def test_a_copy_keeps_its_name_in_an_empty_model():
    source, g = hawkesbury(), ModelGraph()
    text  = copy_of(source, *(name for name in SOIL if name != "PET"))
    new   = pasted(g, text)
    names = [name for name in SOIL if name != "PET"]
    assert list(new) == names
    for name in ("RunoffRate", "ActualET", "NetSoilInflow"):
        assert new[name].formula == by_name(source, name).formula
    assert named_links(g) == {link for link in named_links(source) if {link[0], link[2]} <= set(names)}
    assert "PET" in new["ActualET"].input_ports and "PET" not in inputs(g, new["ActualET"])     # it is open


def test_the_second_paste_into_an_empty_model_counts_on():
    g, text = ModelGraph(), copy_of(hawkesbury(), *SOIL)
    assert list(pasted(g, text)) == SOIL
    new = pasted(g, text)
    assert list(new) == [f"{name}_2" for name in SOIL]
    assert new["RunoffRate_2"].formula == "Daily_Rainfall_2 * RunoffCoeff_2"
    assert list(pasted(g, text)) == [f"{name}_3" for name in SOIL]


def test_only_a_name_that_is_taken_changes():
    g, x = model(Runoff="Rain * 2")
    other = with_elements(Constant("Rain"))
    new = pasted(other, copy_of(g, "Rain", "Runoff"))
    assert list(new) == ["Rain_2", "Runoff"] and new["Runoff"].formula == "Rain_2 * 2"
    assert named_links(other) == {("Rain_2", "value", "Runoff", "Rain_2")}


def test_a_name_in_another_case_is_taken():
    assert list(pasted(with_elements(Constant("RAIN")), copy_of(with_elements(Constant("Rain")), "Rain"))) == ["Rain_2"]


def test_a_counted_name_is_kept_too():
    text = copy_of(with_elements(Constant("Tank_2")), "Tank_2")
    g = with_elements(Constant("Tank"))
    assert [name for _ in range(3) for name in pasted(g, text)] == ["Tank_2", "Tank_3", "Tank_4"]


def test_a_name_that_a_formula_of_the_model_waits_for_is_not_kept():
    """Its input stays open: a paste changes nothing that was there."""
    g, x = model(X="Rain * 2")
    text = copy_of(g, "Rain")
    editing.delete(g, [by_name(g, "Rain").id])
    assert list(pasted(g, text)) == ["Rain_2"] and inputs(g, x) == {}


def test_a_name_that_cannot_be_used_is_refused():
    """An old file can have one."""
    g = ModelGraph()
    g.add_element(Constant("Rain fall"))
    message = refused(g, editing.paste, copy_of(g, "Rain fall"))
    assert message.startswith("'Rain fall' cannot be copied: Name must start with")


# After the model has changed, and in another one

def test_paste_after_the_original_was_renamed():
    g = hawkesbury()
    text = copy_of(g, "RunoffRate", "Daily_Rainfall")
    editing.rename(g, by_name(g, "Daily_Rainfall").id, "Rain")
    editing.rename(g, by_name(g, "RunoffCoeff").id, "Share")
    new = pasted(g, text)
    assert list(new) == ["Daily_Rainfall", "RunoffRate_2"]
    assert new["RunoffRate_2"].formula == "Daily_Rainfall * RunoffCoeff"
    assert inputs(g, new["RunoffRate_2"]) == {"Daily_Rainfall": ("Daily_Rainfall", "value")}


def test_paste_after_the_original_was_deleted():
    g = hawkesbury()
    text = copy_of(g, "RunoffRate", "Daily_Rainfall")
    editing.delete(g, [by_name(g, name).id for name in ("RunoffRate", "Daily_Rainfall", "RunoffCoeff")])
    new = pasted(g, text)
    assert new["RunoffRate_2"].formula == "Daily_Rainfall_2 * RunoffCoeff"
    assert inputs(g, new["RunoffRate_2"]) == {"Daily_Rainfall_2": ("Daily_Rainfall_2", "value")}
    # Nothing that waits for the originals gets a copy instead
    assert set(inputs(g, by_name(g, "NetSoilInflow"))) == {"ActualET"}


def test_paste_after_an_original_that_no_formula_names_was_deleted():
    g = with_elements(Constant("Rain"), WaterStore("Tank"))
    text = copy_of(g, "Rain", "Tank")
    editing.delete(g, list(g.elements))
    assert list(pasted(g, text)) == ["Rain", "Tank"]


def test_a_formula_alone_in_an_empty_model():
    g = ModelGraph()
    x = pasted(g, copy_of(hawkesbury(), "RunoffRate"))["RunoffRate"]
    assert x.formula == "Daily_Rainfall * RunoffCoeff" and list(x.input_ports) == ["Daily_Rainfall", "RunoffCoeff"]
    assert g.connections == {}


def test_paste_into_a_model_that_has_what_the_formula_names():
    g = with_elements(Constant("daily_rainfall"), WaterStore("RunoffCoeff"))
    x = pasted(g, copy_of(hawkesbury(), "RunoffRate"))["RunoffRate"]
    assert inputs(g, x) == {"Daily_Rainfall": ("daily_rainfall", "value"), "RunoffCoeff": ("RunoffCoeff", "storage")}


# Formulas and links that are out of the ordinary

def test_a_formula_with_no_room_for_the_new_names():
    formula = " + ".join(["Rain"] * 1427) + " +  1"
    assert MOST_CHARACTERS - 10 <= len(formula) <= MOST_CHARACTERS
    g, x = model(X=formula)
    message = refused(g, editing.paste, copy_of(g, "X", "Rain"))
    assert message == ("The formula of 'X' would have more than 10000 characters with the names of the copies, "
                       "so nothing was pasted")
    new = pasted(g, copy_of(g, "X"))        # it needs no new names
    assert new["X_2"].formula == formula and inputs(g, new["X_2"]) == {"Rain": ("Rain", "value")}


@pytest.mark.parametrize("formula", ["", "Rain +", "Rain +* 2", "Rain + " * 2000 + "1"])
def test_a_formula_that_cannot_be_read_is_copied_as_it_is(formula):
    g, x = model(X=formula)
    new = pasted(g, copy_of(g, "X", "Rain"))
    assert new["X_2"].formula == formula and new["X_2"].input_ports == {}


def test_a_link_by_hand_to_something_else_is_copied():
    g, x = model(X="Rain * 2")
    editing.delete(g, [], g.connections)
    link_named(g, "Max", "value", "X", "Rain")
    new = pasted(g, copy_of(g, "X", "Max", "Rain"))
    assert inputs(g, new["X_2"]) == {"Rain_2": ("Max_2", "value")}
    assert inputs(g, pasted(g, copy_of(g, "X", "Max"))["X_3"]) == {"Rain": ("Max_3", "value")}


def test_two_spellings_become_one_input():
    """If they did not read the same, the copy reads what its formula says."""
    g, x = model(X="Rain + rain")
    text = copy_of(g, "X", "Rain", "Max")
    new = pasted(g, text)
    assert new["X_2"].formula == "Rain_2 + Rain_2" and inputs(g, new["X_2"]) == {"Rain_2": ("Rain_2", "value")}
    unlink(g, x, "rain")
    link_named(g, "Max", "value", "X", "rain")
    new = pasted(g, copy_of(g, "X", "Rain", "Max"), not_kept=["Max_3.value → X_3"])
    assert inputs(g, new["X_3"]) == {"Rain_3": ("Rain_3", "value")}


def two_spellings():
    """E is Rain + Other, as its input `rain` was linked by hand to Other. Without that it would be 2."""
    g = with_elements(Constant("Rain", 1.0), Constant("Other", 100.0), Expression("E", "Rain + rain"))
    unlink(g, by_name(g, "E"), "rain")
    link_named(g, "Other", "value", "E", "rain")
    assert value(g, "E") == 101
    return g


def value(g, name):
    """What a formula of a model gives in the first step. The model stays as it is."""
    other, settings = snapshot.restore(snapshot.take(g, run_settings(1)))
    ((first,),) = run_graph(other, settings, [(by_name(other, name), "value")])
    return first


def test_a_copy_reads_the_original_that_was_linked_by_hand():
    g = two_spellings()
    new = pasted(g, copy_of(g, "E"))
    assert new["E_2"].formula == "Rain + rain" and value(g, "E_2") == 101
    assert inputs(g, new["E_2"]) == {"Rain": ("Rain", "value"), "rain": ("Other", "value")}


def test_a_copy_reads_the_original_also_under_a_new_name():
    g = two_spellings()
    text = copy_of(g, "E")
    editing.rename(g, by_name(g, "Other").id, "Tap")
    pasted(g, text)
    assert value(g, "E_2") == 101


def test_a_copy_that_cannot_keep_its_link_tells_it():
    """Both spellings become the name of the copy, so there is one input for two links."""
    g = two_spellings()
    new = pasted(g, copy_of(g, "Rain", "Other", "E"), not_kept=["Other_2.value → E_2"])
    assert new["E_2"].formula == "Rain_2 + Rain_2" and value(g, "E_2") == 2
    new = pasted(g, copy_of(g, "Rain", "E"), not_kept=["Other.value → E_3"])
    assert new["E_3"].formula == "Rain_3 + Rain_3" and inputs(g, new["E_3"]) == {"Rain_3": ("Rain_3", "value")}


def test_a_copy_where_the_names_are_free_keeps_every_link():
    g, other = two_spellings(), ModelGraph()
    new = pasted(other, copy_of(g, "Rain", "Other", "E"))
    assert new["E"].formula == "Rain + rain" and value(other, "E") == 101


def test_a_copy_in_a_model_without_the_element_that_was_linked_by_hand():
    text = copy_of(two_spellings(), "E")
    g = with_elements(Constant("Rain", 1.0))
    pasted(g, text, not_kept=["Other.value → E"])
    assert value(g, "E") == 2
    g = with_elements(Constant("Rain", 1.0), Constant("Other", 100.0))      # not the one that was linked
    pasted(g, text, not_kept=["Other.value → E"])
    g = two_spellings()
    text = copy_of(g, "E")
    editing.delete(g, [by_name(g, "Other").id])
    pasted(g, text, not_kept=["Other.value → E_2"])


def test_a_copy_reads_the_output_that_was_linked_by_hand():
    g, x = model(X="S * 2")
    unlink(g, x, "S")
    link_named(g, "S", "overflow", "X", "S")
    assert inputs(g, pasted(g, copy_of(g, "X"))["X_2"]) == {"S": ("S", "overflow")}
    assert inputs(g, pasted(g, copy_of(g, "X", "S"))["X_3"]) == {"S_2": ("S_2", "overflow")}


@pytest.mark.parametrize("formula", ["rain * 2", "RAIN.value + rain"])
def test_a_formula_keeps_its_spelling_where_the_copy_keeps_its_name(formula):
    g, x = model(X=formula)
    other = ModelGraph()
    new = pasted(other, copy_of(g, "Rain", "X"))
    assert list(new) == ["Rain", "X"] and new["X"].formula == formula
    assert set(inputs(other, new["X"])) == set(x.input_ports)
    assert value(other, "X") == value(g, "X") == 2


@pytest.mark.parametrize("change", [
    lambda link: link.pop("from_name"), lambda link: link.update(from_name=3),
    lambda link: link.update(to_port_name="nothing"), lambda link: link.update(to_element_id="gone"),
    lambda link: link.pop("from_port_name"), lambda link: link.update(from_element_id=None),
])
def test_a_copy_with_a_damaged_link_by_hand_is_refused(change):
    g = two_spellings()
    data = json.loads(copy_of(g, "E"))
    change(data["links_by_hand"][0])
    assert refused(g, editing.paste, json.dumps(data)) == "The copy is damaged and cannot be pasted"
    data["links_by_hand"] = 3
    assert refused(g, editing.paste, json.dumps(data)) == "The copy is damaged and cannot be pasted"


def test_an_open_input_is_linked_in_the_copy():
    """A copy works at once. Only a link that would make a loop stays out."""
    g, x = model(X="Rain * 2")
    unlink(g, x, "Rain")
    assert inputs(g, pasted(g, copy_of(g, "X"))["X_2"]) == {"Rain": ("Rain", "value")}
    g, x = model(X="Y + 1", Y="X + 1")      # Y was not there when X was linked, and now it would be a loop
    new = pasted(g, copy_of(g, "X", "Y"))
    assert named_links(g) == {("X", "value", "Y", "X"), ("X_2", "value", "Y_2", "X_2")}
    assert new["X_2"].formula == "Y_2 + 1"


def test_a_store_that_feeds_itself():
    g, x = model(X="S * 0.1")
    link_named(g, "X", "value", "S", "outflow")
    pasted(g, copy_of(g, "S", "X"))
    assert {("S_2", "storage", "X_2", "S_2"), ("X_2", "value", "S_2", "outflow")} <= named_links(g)


@pytest.mark.parametrize("kind", ELEMENT_TYPES)
def test_every_kind_of_element_can_be_copied(kind):
    g = with_elements(ELEMENT_TYPES[kind]("A"))
    (new,) = pasted(g, copy_of(g, "A")).values()
    old = by_name(g, "A")
    assert type(new) is type(old) and new.to_dict()["parameters"] == old.to_dict()["parameters"]
    assert list(new.all_ports) == list(old.all_ports)
