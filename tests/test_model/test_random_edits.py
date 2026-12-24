"""
Random edits of a model. After every one the model must save, reopen unchanged
and hold only links to ports that exist, and every edit must be undoable.
"""
import random

import pytest

from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Reservoir, Splitter, Sum, TimeHistoryResult, TimeSeries,
)
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.graph import ModelGraph
from hydrosim.model.history import History
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_elements.test_field_element import Dam
from tests.test_model.test_examples import EXAMPLES

# New names: ordinary ones, other spellings of them, and ones that are refused
NAMES = ["A", "a", "B", "Rain", "S", "Lake", "value", "overflow", "max", "t", "if", "2x", ""]
PORTS = ["value", "storage", "volume", "overflow", "deficit", "level", "area", "total", "Overflow", "nothing",
         "Town", "town", "Farm", "real", "remainder"]
OUTLETS = ["Town", "town", "Farm", "Mill", "real", "remainder", "inflow", "Town_demand", "max", "2x", ""]
CURVE = [[0.0, 0.0, 0.0], [1.0, 10.0, 5.0], [2.0, 30.0, 9.0]]
TYPES = [*ELEMENT_TYPES.values(), Dam]


def model_with_outlets():
    """Every outlet and its demand is linked, and formulas use the outlets."""
    graph = ModelGraph()
    rain, chart, total = Constant("Rain", 1.0), TimeHistoryResult("Chart"), Sum("Total")
    dam = Dam("Dam", users=[["Town", 0.1], ["Farm", 0.2]])
    weir = Splitter("Weir", outlets=[["Town", 0.1], ["Mill", 0.1]])
    x = Expression("X", "Dam.Town + Dam . farm - Weir.Town")
    y = Expression("Y", "max(Weir, Weir.mill) + Dam.Farm")
    for element in (rain, chart, total, dam, weir, x, y):
        editing.add(graph, element)
    for port in ("inflow_1", "Town_demand", "Farm_demand", "inflow_2"):
        editing.link(graph, rain.id, "value", dam.id, port)
    editing.link(graph, rain.id, "value", weir.id, "inflow")
    for source, target, prefix in ((dam, chart, "series_"), (weir, total, "in_")):
        for n, port in enumerate(source.output_ports, 1):
            editing.link(graph, source.id, port, target.id, f"{prefix}{n}")
    return graph


def start_model(rng):
    """One of the example models, one with outlets, or an empty one."""
    path = rng.choice([None, "outlets", "outlets", *EXAMPLES])
    if path in (None, "outlets"):
        graph = model_with_outlets() if path else ModelGraph()
        return graph, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
    graph, settings, _ = ModelSerialiser.load(path)
    for element in graph.elements.values():
        if isinstance(element, TimeSeries):
            del element.data[5:]     # a year of rows would only slow the test down
    return graph, settings


def pick_name(rng, graph):
    """Half of the time a name in use, so that clashes and loops occur."""
    names = [el.name for el in graph.elements.values()]
    if names and rng.random() < 0.5:
        name = rng.choice(names)
        return rng.choice([name, name, name.lower(), name.upper()])
    return rng.choice(NAMES)


def pick_formula(rng, graph):
    def term():
        name = pick_name(rng, graph)
        return f"{name}.{rng.choice(PORTS)}" if rng.random() < 0.3 else name

    first, second = term(), term()
    return rng.choice([
        first, f"{first} + {second}", f"max({first}, {second})",
        f"{first} - {first}.overflow", f"{first} * t", "1", "", f"{first} +",
    ])


def pick_element(rng, graph, kind=object):
    elements = [el for el in graph.elements.values() if isinstance(el, kind)]
    return rng.choice(elements) if elements else None


def change_outlets(rng, rows):
    """A table of outlets after one or two changes, each a name and a number."""
    rows = [list(row) for row in rows]
    for _ in range(rng.choice([1, 1, 2])):
        change = rng.choice(["add", "add", "remove", "rename", "rename", "number", "swap", "shuffle"])
        if change == "add" or not rows:
            rows.insert(rng.randint(0, len(rows)), [rng.choice(OUTLETS[:5]), rng.choice([0.1, 0.2])])
        elif change == "remove":
            del rows[rng.randrange(len(rows))]
        elif change == "rename":
            rng.choice(rows)[0] = rng.choice(OUTLETS)
        elif change == "number":
            rng.choice(rows)[1] = rng.choice([0, 0.3, 0.9])
        elif change == "swap":
            one, other = rng.choice(rows), rng.choice(rows)
            one[0], other[0] = other[0], one[0]
        else:
            rng.shuffle(rows)
    return rows


def random_edit(rng, graph):
    action = rng.choice(["add", "add", "delete", "rename", "set_formula",
                         "link", "link", "move", "curve", "outlets", "outlets", "units"])
    element = pick_element(rng, graph)
    if action == "add" or element is None:
        kind, name = rng.choice(TYPES), pick_name(rng, graph)
        if rng.random() < 0.3:
            name = editing.free_name(graph, rng.choice(["A", "Rain", "S"]))
        if kind is Expression:
            editing.add(graph, Expression(name, pick_formula(rng, graph)))
        elif kind is Reservoir:
            editing.add(graph, Reservoir(name, bathymetry=rng.choice([[], CURVE])))
        else:
            editing.add(graph, kind(name))
    elif action == "delete":
        links = list(graph.connections)
        if links and rng.random() < 0.5:
            editing.delete(graph, [], [rng.choice(links)])
        else:
            editing.delete(graph, [element.id])
    elif action == "rename":
        editing.rename(graph, element.id, pick_name(rng, graph))
    elif action == "set_formula":
        expression = pick_element(rng, graph, Expression)
        if expression is not None:
            editing.set_formula(graph, expression.id, pick_formula(rng, graph))
    elif action == "link":
        target = pick_element(rng, graph)
        inputs = list(target.input_ports)
        linked = {c.to_port_name for c in graph.get_connections_to(target.id)}
        free = [p for p in inputs if p not in linked]
        editing.link(
            graph,
            element.id, rng.choice([*element.output_ports, "nothing"]),
            target.id, rng.choice(free or inputs or ["nothing"]),
        )
    elif action == "outlets":
        elements = [el for el in graph.elements.values() if getattr(el, "OUTLETS", None)]
        if elements:
            element = rng.choice(elements)
            rows = change_outlets(rng, element.parameters()[element.OUTLETS])
            editing.set_parameters(graph, element.id, {element.OUTLETS: rows})
    elif action == "units":
        element = pick_element(rng, graph, FieldElement)
        if element is not None:     # refused for a Splitter without outlets
            editing.set_parameters(graph, element.id, {"units": rng.choice(["-", "ML", "mm"])})
    elif action == "move":
        editing.move(graph, {element.id: (rng.uniform(0, 500), rng.uniform(0, 500))})
    else:   # clear a reservoir's curve, or give it one
        reservoir = pick_element(rng, graph, Reservoir)
        if reservoir is not None:
            reservoir.bathymetry = [] if reservoir.bathymetry else [list(r) for r in CURVE]
            reservoir.rebuild_output_ports()
            editing.refresh_links(graph, reservoir.id)


def check(graph, settings):
    state = snapshot.take(graph, settings)
    restored = snapshot.restore(state)
    assert snapshot.take(*restored) == state
    for c in graph.connections.values():
        assert c.from_port_name in graph.get_element(c.from_element_id).output_ports
        assert c.to_port_name in graph.get_element(c.to_element_id).input_ports
    for element in graph.elements.values():
        assert list(restored[0].get_element(element.id).all_ports) == list(element.all_ports)
        if element.GROWING_INPUT:       # linked without gaps, and one more that is free
            prefix, most = element.GROWING_INPUT
            linked = {c.to_port_name for c in graph.get_connections_to(element.id)
                      if c.to_port_name.removeprefix(prefix).isdigit()}
            assert linked == {f"{prefix}{n}" for n in range(1, len(linked) + 1)}
            assert element.growing_inputs() == [
                f"{prefix}{n}" for n in range(1, min(len(linked) + 1, most) + 1)]
    return state


@pytest.fixture(autouse=True)
def with_the_test_element(monkeypatch):
    monkeypatch.setitem(ELEMENT_TYPES, "Dam", Dam)


@pytest.mark.parametrize("seed", range(300))
def test_random_edits(seed):
    rng = random.Random(seed)
    graph, settings = start_model(rng)
    history = History(check(graph, settings))
    first, steps = history.current, 0
    for _ in range(25):
        try:
            random_edit(rng, graph)
        except editing.EditError:
            assert snapshot.take(graph, settings) == history.current
        steps += history.record(check(graph, settings))
        if rng.random() < 0.2 and history.can_undo:
            graph, settings = snapshot.restore(history.undo())
            steps -= 1
    for _ in range(steps):
        history.undo()
    assert history.current == first
