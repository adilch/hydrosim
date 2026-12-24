"""
Random edits of a model. After every one the model must save, reopen unchanged
and hold only links to ports that exist, and every edit must be undoable.
"""
import ast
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
        if rng.random() < 0.5:
            unlink_formulas(rng, graph)
        return graph, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
    graph, settings, _ = ModelSerialiser.load(path)
    for element in graph.elements.values():
        if isinstance(element, TimeSeries):
            del element.data[5:]     # a year of rows would only slow the test down
    return graph, settings


def unlink_formulas(rng, graph):
    """Leave some inputs of formulas open, as a user or an earlier edit can."""
    editing.delete(graph, [], [
        c.id for c in graph.connections.values()
        if isinstance(graph.get_element(c.to_element_id), Expression) and rng.random() < 0.3])


def pick_name(rng, graph):
    """Half of the time a name in use, so that clashes and loops occur."""
    names = [el.name for el in graph.elements.values()]
    if names and rng.random() < 0.5:
        name = rng.choice(names)
        return rng.choice([name, name, name.lower(), name.upper()])
    return rng.choice(NAMES)


def written(rng, reference):
    """"Weir" or "Weir.Town" in one of the ways in which a formula can hold it."""
    if rng.random() < 0.5:
        return reference
    name, dot, output = reference.partition(".")
    if not dot:
        return rng.choice([f"({name})", f"( {name}\n)", f"(  # {name}\n{name})"])
    return rng.choice([
        f"{name} . {output}", f"({name}).{output}", f"(({name}) .\n\t{output})",
        f"({name}  # {name}.{output}\r\n.{output} )", f"{name}.\\\n{output}"])


def pick_formula(rng, graph):
    def term():
        name = pick_name(rng, graph)
        return written(rng, f"{name}.{rng.choice(PORTS)}" if rng.random() < 0.3 else name)

    first, second, name = term(), term(), pick_name(rng, graph)
    return rng.choice([
        first, f"{first} + {second}", f"max({first}, {second})", f"{first} * t", "1", "", f"{first} +",
        f"({name}) - {name}.overflow", f"{name} + ({name}\n).Town", f"({name} := 1) + {name}.Town",
    ])


def pick_element(rng, graph, kind=object):
    elements = [el for el in graph.elements.values() if isinstance(el, kind)]
    return rng.choice(elements) if elements else None


def change_outlets(rng, rows):
    """A table of outlets after one or two changes, each a name and a number."""
    rows = [list(row) for row in rows]
    for _ in range(rng.choice([1, 1, 2])):
        change = rng.choice(["add", "add", "remove", "rename", "rename", "number", "swap", "shuffle",
                             "pass on"])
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
        elif change == "pass on":           # one outlet makes way, and another one gets its name
            one, other = rng.choice(rows), rng.choice(rows)
            other[0] = one[0]
            one[:] = [rng.choice(OUTLETS[:5]), 0.05]
        else:
            rng.shuffle(rows)
    return rows


def places(formula):
    """Each place where a formula names something, from the left: "max", "Weir", "Weir.Town"."""
    try:
        nodes = list(ast.walk(ast.parse(formula, mode="eval")))
    except SyntaxError:
        return []
    dotted = {id(node.value) for node in nodes if isinstance(node, ast.Attribute)}
    names = [node for node in nodes
             if isinstance(node, (ast.Name, ast.Attribute)) and id(node) not in dotted]
    return [ast.unparse(node)
            for node in sorted(names, key=lambda node: (node.end_lineno, node.end_col_offset))]


def what_formulas_read(graph):
    """
    For every Expression and each place where its formula names an element: the input,
    what is linked to it, as (element id, output) or None, and what its name stands for.
    """
    reads = {}
    for x in graph.elements.values():
        if isinstance(x, Expression):
            links = {c.to_port_name: (c.from_element_id, c.from_port_name)
                     for c in graph.get_connections_to(x.id)}
            reads[x.id] = []
            for name in places(x.formula):
                if name in x.input_ports:
                    source, output = editing.named_output(graph, name)
                    reads[x.id].append((name, links.get(name), (source and source.id, output)))
    return reads


def rows_after(old_rows, new_rows):
    """
    What a change of the outlets does to their names, as {old name: new name, or None if
    the outlet is gone}, and the names of the outlets that it adds.
    """
    renamed = [len(old_rows) == len(new_rows) and old[1] == new[1] and old[0] != new[0]
               for old, new in zip(old_rows, new_rows)]
    kept = [name for n, (name, _) in enumerate(new_rows) if n >= len(renamed) or not renamed[n]]
    names = {name: name if name in kept else None for name, _ in old_rows}
    names.update((old[0], new[0]) for old, new, is_new in zip(old_rows, new_rows, renamed) if is_new)
    old_names = {name.lower() for name, _ in old_rows}
    return names, [name for name in kept if name.lower() not in old_names]


def check_formulas(graph, element, old_rows, new_rows, before, removed):
    """
    An input that is linked now read the same outlet before, at every place of the formula
    where it is, or it was open and names an outlet that this edit added. All others are
    open, and what was removed is reported.
    """
    names, added = rows_after(old_rows, new_rows)
    after, lost = what_formulas_read(graph), set()
    for x_id, old in before.items():
        new = after[x_id]
        assert len(new) == len(old)
        for name, now, stands_for in set(new):
            # "Weir + Weir.Town" can become one input. An open one would read what it names.
            places = {(link, meaning) for (_, link, meaning), (new_name, *_) in zip(old, new)
                      if new_name == name}
            reads = {(link or meaning, meaning) for link, meaning in places}
            links = {link for link, _ in places if link}
            expected = None
            if links and len(reads) == 1:
                source, output = links.pop()
                output = names.get(output, output) if source == element.id else output
                expected = output and (source, output)
            elif not links and all(output is None for _, (_, output) in places):
                if stands_for in [(element.id, outlet) for outlet in added]:
                    expected = None if graph.would_loop(element.id, x_id) else stands_for
            assert now == expected
            if now is None:
                lost |= {(x_id, *link) for link, _ in places if link}
        # Links by hand can go to something else than the name says
        if all(link in (None, meaning) for _, link, meaning in old):
            assert all(link in (None, meaning) for _, link, meaning in new)

    def name_of(element_id):
        return graph.get_element(element_id).name

    texts = {f"{name_of(source)}.{output} → {name_of(x_id)}" for x_id, source, output in lost}
    assert texts == {text for text in removed
                     if isinstance(graph.get_element_by_name(text.rpartition(" → ")[2]), Expression)}


def random_outlets(rng, graph, element):
    old_rows, formulas = element.parameters()[element.OUTLETS], what_formulas_read(graph)
    rows = change_outlets(rng, old_rows)
    removed = editing.set_parameters(graph, element.id, {element.OUTLETS: rows})
    check_formulas(graph, element, old_rows, rows, formulas, removed)


def random_edit(rng, graph):
    action = rng.choice(["add", "add", "delete", "rename", "set_formula",
                         "link", "link", "unlink", "move", "curve", "outlets", "outlets", "units"])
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
    elif action == "unlink":
        unlink_formulas(rng, graph)
    elif action == "outlets":
        elements = [el for el in graph.elements.values() if getattr(el, "OUTLETS", None)]
        if elements:
            random_outlets(rng, graph, rng.choice(elements))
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


@pytest.mark.parametrize("seed", range(100))
def test_random_changes_of_outlets(seed):
    """Formulas that name outlets in many ways, with inputs that are open or linked by hand."""
    rng = random.Random(seed)
    graph = model_with_outlets()
    formulas = [el for el in graph.elements.values() if isinstance(el, Expression)]
    for _ in range(25):
        element = graph.get_element_by_name(rng.choice(["Dam", "Weir"]))
        x, outputs = rng.choice(formulas), list(element.output_ports)
        terms = [f"{element.name}.{name}" for name in (*outputs, rng.choice(OUTLETS[:4]))]
        terms += [element.name, terms[0].lower()]
        editing.set_formula(graph, x.id, " + ".join(written(rng, t) for t in rng.sample(terms, 3)))
        unlink_formulas(rng, graph)
        linked = {c.to_port_name for c in graph.get_connections_to(x.id)}
        for port in x.input_ports:
            if port not in linked and rng.random() < 0.2:
                editing.link(graph, element.id, rng.choice(outputs), x.id, port)
        try:
            random_outlets(rng, graph, element)
        except editing.EditError:
            pass
        check(graph, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None))
