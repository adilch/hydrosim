"""Changes to a model (hydrosim.model.editing)."""
import pytest

from hydrosim.model import editing
from hydrosim.model.base import Connection
from hydrosim.model.elements.constant   import Constant
from hydrosim.model.elements.expression import Expression
from hydrosim.model.elements.waterstore import WaterStore
from hydrosim.model.graph import ModelGraph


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
    ("Wet", ""),
])
def test_name_problem_for_a_new_element(name, problem):
    g, _ = model(X="1")
    assert editing.name_problem(g, name) == problem


def test_present_name_is_always_fine():
    g = ModelGraph()
    old = Constant(name="max", value=1.0)
    g.add_element(old)
    assert editing.name_problem(g, "max", old.id) == ""
