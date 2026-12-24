"""
Random edits of a model. After every one the model must save, reopen unchanged
and hold only links to ports that exist, and every edit must be undoable.
"""
import random

import pytest

from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import (
    Constant, Expression, Reservoir, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from hydrosim.model.history import History
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_model.test_examples import EXAMPLES

# New names: ordinary ones, other spellings of them, and ones that are refused
NAMES = ["A", "a", "B", "Rain", "S", "Lake", "value", "overflow", "max", "t", "if", "2x", ""]
PORTS = ["value", "storage", "volume", "overflow", "deficit", "level", "area", "Overflow", "nothing"]
CURVE = [[0.0, 0.0, 0.0], [1.0, 10.0, 5.0], [2.0, 30.0, 9.0]]
TYPES = [Constant, TimeSeries, WaterStore, Reservoir, Expression, TimeHistoryResult]


def start_model(rng):
    """One of the example models, or an empty one."""
    path = rng.choice([None, *EXAMPLES])
    if path is None:
        return ModelGraph(), SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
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


def random_edit(rng, graph):
    action = rng.choice(["add", "add", "delete", "rename", "set_formula",
                         "link", "link", "move", "curve"])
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
    assert snapshot.take(*snapshot.restore(state)) == state
    for c in graph.connections.values():
        assert c.from_port_name in graph.get_element(c.from_element_id).output_ports
        assert c.to_port_name in graph.get_element(c.to_element_id).input_ports
    return state


@pytest.mark.parametrize("seed", range(200))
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
