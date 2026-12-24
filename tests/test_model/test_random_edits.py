"""
Random edits of a model. After every one the model must save, reopen unchanged
and hold only links to ports that exist, and every edit must be undoable.
"""
import random
import re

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
    z = Expression("Z", "Weir.Town + weir - Dam + Dam.Town")
    for element in (rain, chart, total, dam, weir, x, y, z):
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
        f"{first} - {first}.overflow", f"{first} + {first}.Town", f"{first} * t", "1", "", f"{first} +",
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


def what_formulas_read(graph):
    """
    For every Expression and each place where its formula names an element: what is
    linked there, as (element id, output) or None, and what the name stands for.
    """
    reads = {}
    for x in graph.elements.values():
        if isinstance(x, Expression):
            links = {c.to_port_name: (c.from_element_id, c.from_port_name)
                     for c in graph.get_connections_to(x.id)}
            names = [re.sub(r"\s", "", name)
                     for name in re.findall(r"[A-Za-z_]\w*(?:\s*\.\s*\w+)?", x.formula)]
            reads[x.id] = []
            for name in names:
                if name in x.input_ports:
                    source, output = editing.named_output(graph, name)
                    reads[x.id].append((links.get(name), (source and source.id, output)))
    return reads


def output_after(output, old_rows, new_rows):
    """The name that an output has after a change of the outlets; None if it is gone."""
    row = next((n for n, (name, _) in enumerate(old_rows) if name == output), None)
    if row is None:
        return output                       # it belongs to no outlet
    renamed = [len(old_rows) == len(new_rows) and old[1] == new[1] and old[0] != new[0]
               for old, new in zip(old_rows, new_rows)]
    if row < len(renamed) and renamed[row]:
        return new_rows[row][0]
    for n, (name, _) in enumerate(new_rows):
        if name == output:                  # or another outlet is called so now
            return None if n < len(renamed) and renamed[n] else output
    return None


def check_formulas(graph, element, old_rows, new_rows, before, removed):
    """
    Every input that is still linked reads the same outlet, and says so. One that was
    open is linked only to an outlet with a new name.
    """
    after = what_formulas_read(graph)
    old_names = {name.lower() for name, _ in old_rows}
    new_outlets = {(element.id, name) for name, _ in new_rows if name.lower() not in old_names}
    for x_id, old in before.items():
        new = after[x_id]
        assert len(new) == len(old)
        for (was, _), (now, _) in zip(old, new):
            if was is not None and was[0] == element.id:
                was = was[0], output_after(was[1], old_rows, new_rows)
            assert was is None or now is None or now == was
            # "Weir + Weir.Town" can become one input, and one of them was linked
            linked = {now for (was, _), (now, _) in zip(old, new) if was is not None}
            assert was is not None or now is None or now in new_outlets | linked
        # Links by hand can go to something else than the name says
        if all(link in (None, meaning) for link, meaning in old):
            assert all(link in (None, meaning) for link, meaning in new)
        x = graph.get_element(x_id)
        gone = any(text.endswith(f" → {x.name}") for text in removed)
        lost = any(was is not None and now is None for (was, _), (now, _) in zip(old, new))
        assert gone == lost                 # what is reported is open, and the other way round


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
            old_rows, formulas = element.parameters()[element.OUTLETS], what_formulas_read(graph)
            rows = change_outlets(rng, old_rows)
            removed = editing.set_parameters(graph, element.id, {element.OUTLETS: rows})
            check_formulas(graph, element, old_rows, rows, formulas, removed)
    elif action == "units":
        element = pick_element(rng, graph, FieldElement)
        if element is not None:     # refused for a Splitter without outlets
            formulas = what_formulas_read(graph)
            editing.set_parameters(graph, element.id, {"units": rng.choice(["-", "ML", "mm"])})
            assert what_formulas_read(graph) == formulas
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
