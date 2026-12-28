"""
Random edits of a model. After every one the model must save, reopen unchanged
and hold only links to ports that exist, and every edit must be undoable.
"""
import ast
import copy
import json
import random
import re
from collections import Counter
from dataclasses import replace

import pytest

from hydrosim.engine.parser import ExpressionParser
from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import (
    ELEMENT_TYPES, Allocator, Constant, Expression, LookupTable, Peak, Pool, RainGenerator, RandomValue,
    Reservoir, Routing, Schedule, Selector, Splitter, Sum, Switch, TimeHistoryResult, TimeSeries,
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
         "Town", "town", "Farm", "real", "remainder", "unused", "unmet", "outflow", "in_transit"]
OUTLETS = ["Town", "town", "Farm", "Mill", "real", "remainder", "inflow", "Town_demand", "max", "2x", "",
           "storage", "supply", "unmet", "inflow_2"]
# Tables of a Routing. The bad ones are allowed only while they do not apply
GOOD_SHARES = [[[1], [2]], [[1]], [[0.5], [2], [0]]]
BAD_SHARES  = [[], [[0]], [[-1]], [[None]], [["x"]], "x", None]
# Points of a Lookup Table: the first two can be read by the month, and the last by nothing
POINTS = [[[1, 0.1], [12, 0.5]], [[3, 0.2]], [[0, 0.1], [20, 0.4]], []]
# Distributions of a Random Value, and values of which some make no distribution
DISTRIBUTIONS = [label for label, _ in RandomValue.FIELDS[0].options]
WEIGHTS = [[], [[1, 1], [5, 3]], [[2, 0]]]
CURVE = [[0.0, 0.0, 0.0], [1.0, 10.0, 5.0], [2.0, 30.0, 9.0]]
TYPES = [*ELEMENT_TYPES.values(), Dam]


def model_with_outlets():
    """Every outlet and its demand is linked, and formulas use the outlets."""
    graph = ModelGraph()
    rain, chart, total = Constant("Rain", 1.0), TimeHistoryResult("Chart"), Sum("Total")
    dam = Dam("Dam", users=[["Town", 0.1], ["Farm", 0.2]])
    weir = Splitter("Weir", outlets=[["Town", 0.1], ["Mill", 0.1]])
    pool = Pool("Lake", outlets=[["Town", 1, 0.1], ["Farm", 2, 0.2]])
    share = Allocator("Share", demands=[["Town", 1, 0.1], ["Mill", 1, 0.1]])
    river = Routing("River", method="unit_hydrograph", shares=GOOD_SHARES[0])
    gate, curve = Schedule("Gate", repeats=True), LookupTable("Curve", points=POINTS[0])
    x = Expression("X", "Dam.Town + Dam . farm - Weir.Town")
    y = Expression("Y", "max(Weir, Weir.mill) + Dam.Farm")
    z = Expression("Z", "Weir.Town + weir - Dam + Dam.Town")
    v = Expression("V", "Lake.Town + Lake - Share.Mill")
    w = Expression("W", "max(Share, Share.town) + Lake.Farm + Lake.unmet + River + River.in_transit")
    u = Expression("U", "Curve * Gate.on + Curve.value - Gate.count")
    pick = Selector("Pick", cases=[["Weir.Town > Dam", "Lake.farm + Pump"], ["Gate.on and dam.Town > 0", "Weir"]],
                    otherwise="Share.Town - Weir.mill + High.time")
    pump, high = Switch("Pump", on_at=5, off_at=2), Peak("High")
    chance, wet = RandomValue("Chance"), RainGenerator("Wet_days")
    for element in (rain, chart, total, dam, weir, pool, share, river, gate, curve, x, y, z, v, w, u,
                    pick, pump, high, chance, wet):
        editing.add(graph, element)
    for source in (chance, wet):
        editing.link(graph, source.id, "value", total.id, total.growing_inputs()[-1])
    editing.link(graph, pool.id, "storage", pump.id, "level")
    editing.link(graph, weir.id, "Town", high.id, "input")
    editing.link(graph, pump.id, "on", high.id, "reset")
    for element in (dam, pool):
        for port in ("inflow_1", "Town_demand", "Farm_demand", "inflow_2"):
            editing.link(graph, rain.id, "value", element.id, port)
    editing.link(graph, rain.id, "value", weir.id, "inflow")
    for port in ("supply", "Town_demand", "Mill_demand"):
        editing.link(graph, rain.id, "value", share.id, port)
    editing.link(graph, weir.id, "Town", pool.id, "inflow_3")
    editing.link(graph, share.id, "Town", river.id, "inflow")
    editing.link(graph, river.id, "outflow", pool.id, "inflow_4")
    editing.link(graph, gate.id, "value", curve.id, "input")
    editing.link(graph, curve.id, "value", pool.id, "inflow_5")
    for sources, target in (((dam, pool), chart), ((weir, share), total)):
        ports = [(source.id, port) for source in sources for port in source.output_ports]
        for source_id, port in ports:
            editing.link(graph, source_id, port, target.id, target.growing_inputs()[-1])
    return graph


def start_model(rng):
    """One of the example models, one with outlets, or an empty one."""
    path = rng.choice([None, *["outlets"] * 3, *EXAMPLES])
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


def with_formulas(graph):
    """Expressions and Selectors."""
    return [el for el in graph.elements.values() if el.formulas()]


def unlink_formulas(rng, graph):
    """Leave some inputs of formulas open, as a user or an earlier edit can."""
    editing.delete(graph, [], [
        c.id for c in graph.connections.values()
        if graph.get_element(c.to_element_id).formulas() and rng.random() < 0.3])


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


def pick_formulas(rng, graph, count):
    """So many, most of which can be used, or one that cannot would spoil nearly every Selector."""
    formulas = [pick_formula(rng, graph) for _ in range(count)]
    return ["1" if ExpressionParser.validate_syntax(text) and rng.random() < 0.8 else text for text in formulas]


def cases_of(texts):
    """The values of a Selector with these formulas. An odd number, as the last one is the otherwise."""
    return {"cases": [list(row) for row in zip(texts[:-1:2], texts[1::2])], "otherwise": texts[-1]}


def set_cases(graph, reader, values):
    """
    Set the formulas of a Selector. New ones that name nothing are refused, but a file can have
    them, and what they name can be deleted. So they are set then as if nobody had looked at that.
    """
    present = reader.formulas()
    try:
        return editing.set_parameters(graph, reader.id, values)
    except editing.EditError as refused:
        assert reader.formulas() == present
        if not re.search(r"Unknown element\(s\): |' has no output", str(refused)):
            raise
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(editing, "unknown_names", lambda graph, formula: "")
        return editing.set_parameters(graph, reader.id, values)


def set_formulas(graph, reader, texts):
    """
    Give an Expression the sum of these terms, or a Selector one term in each formula. An
    input that was there before has the same link, or is still open. Only a new one can get a
    link: that of another spelling which is gone, or to what it names if none was open.
    """
    links  = {c.to_port_name: (c.from_element_id, c.from_port_name) for c in graph.get_connections_to(reader.id)}
    others = {link: ends for link, ends in all_links(graph).items() if ends[2] != reader.id}
    before = {}
    for name in reader.input_ports:
        before.setdefault(name.lower(), {})[name] = links.get(name)
    if isinstance(reader, Expression):
        editing.set_formula(graph, reader.id, " + ".join(texts))
    else:
        assert set_cases(graph, reader, cases_of(texts)) == []

    reads = {c.to_port_name: (c.from_element_id, c.from_port_name) for c in graph.get_connections_to(reader.id)}
    for name in reader.input_ports:
        source, output = editing.named_output(graph, name)
        by_name = (source.id, output) if output and not graph.would_loop(source.id, reader.id) else None
        had  = before.get(name.lower(), {})
        gone = {link for spelling, link in had.items() if spelling not in reader.input_ports}
        if name in had:
            assert reads.get(name) == had[name]
        elif None in had.values():
            assert reads.get(name) in {None, *gone}
        elif had:
            assert reads.get(name) in {by_name, *gone}
        else:
            assert reads.get(name) == by_name
    assert {link: ends for link, ends in all_links(graph).items() if ends[2] != reader.id} == others


def pick_element(rng, graph, kind=object):
    elements = [el for el in graph.elements.values() if isinstance(el, kind)]
    return rng.choice(elements) if elements else None


def change_outlets(rng, table, columns):
    """
    A table of outlets after one or two changes. Each row is a name and a number, or with
    three columns a name, a priority and a number. And for every row the number of the
    row that it was, or None for one that was added.
    """
    def numbers(choices):
        return [rng.choice([1, 1, 2]), rng.choice(choices)][3 - columns:]

    rows = [(n, list(row)) for n, row in enumerate(table)]
    for _ in range(rng.choice([1, 1, 2])):
        change = rng.choice(["add", "add", "remove", "rename", "rename", "number", "swap", "shuffle",
                             "pass on", "replace"])
        if change == "add" or not rows:
            new = [rng.choice(OUTLETS[:5]), *numbers([0.1, 0.2])]
            rows.insert(rng.randint(0, len(rows)), (None, new))
            continue
        (_, one), (_, other) = rng.choice(rows), rng.choice(rows)
        if change == "remove":
            del rows[rng.randrange(len(rows))]
        elif change == "rename":
            one[0] = rng.choice(OUTLETS)
        elif change == "number":
            one[1:] = numbers([0, 0.3, 0.9])
        elif change == "swap":
            one[0], other[0] = other[0], one[0]
        elif change == "pass on":           # one outlet gets another name, and another one its name
            other[0] = one[0]
            one[:] = [rng.choice(OUTLETS[:5]), *numbers([0.05])]
        elif change == "replace":           # one is removed, and one like it is added
            n = rng.randrange(len(rows))
            name, *same = rows[n][1]
            rows[n] = None, [rng.choice([name, *OUTLETS[:5]]), *same]
        else:
            rng.shuffle(rows)
    return [row for _, row in rows], [n for n, _ in rows]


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
    For every element with formulas and each place where they name an element: the input,
    what is linked to it, as (element id, output) or None, and what its name stands for.
    """
    reads = {}
    for x in with_formulas(graph):
        links = {c.to_port_name: (c.from_element_id, c.from_port_name)
                 for c in graph.get_connections_to(x.id)}
        reads[x.id] = []
        for name in (name for formula in x.formulas() for name in places(formula)):
            if name in x.input_ports:
                source, output = editing.named_output(graph, name)
                reads[x.id].append((name, links.get(name), (source and source.id, output)))
    return reads


def told_by_names(old_table, new_table):
    """The row that each outlet was, as change_outlets() gives it, if nobody says so."""
    old_names = [name.lower() for name, *_ in old_table]
    new_names = [name.lower() for name, *_ in new_table]
    rows = []
    for n, (name, (_, *numbers)) in enumerate(zip(new_names, new_table)):
        is_renamed = (len(old_table) == len(new_table) and old_table[n][1:] == numbers
                      and old_names[n] not in new_names)
        rows.append(old_names.index(name) if name in old_names else n if is_renamed else None)
    return rows


def all_links(graph):
    return {c.id: (c.from_element_id, c.from_port_name, c.to_element_id, c.to_port_name)
            for c in graph.connections.values()}


def check_outlets(graph, element, old_table, new_table, rows, links, formulas, removed):
    """
    Every outlet that is still there has its links, and all others are gone and reported.
    An input of a formula that is linked now read the same outlet before, at every place
    of the formula where it is, or it was open and names an outlet that this edit added.
    """
    names = {name: new_table[rows.index(n)][0] if n in rows else None
             for n, (name, *_) in enumerate(old_table)}
    names |= {f"{old}_demand": new and f"{new}_demand" for old, new in names.items()}
    old_names = [name.lower() for name, *_ in old_table]
    added = [(element.id, name) for (name, *_), n in zip(new_table, rows)
             if n is None and name.lower() not in old_names]
    lost = set()        # (element id, output, element id)

    after = all_links(graph)
    for link, (source, output, target, port) in links.items():
        if graph.get_element(target).formulas():
            continue
        output_now = names.get(output, output) if source == element.id else output
        port_now   = names.get(port, port) if target == element.id else port
        if output_now is None or port_now is None:
            assert link not in after
            lost.add((source, output, target))
        else:
            # The inputs of a chart, a Sum or a Pool move up if one of them loses its link
            growing = graph.get_element(target).growing_inputs()
            if port.rpartition("_")[2].isdigit() and after[link][3] in growing:
                port_now = after[link][3]
            assert after[link] == (source, output_now, target, port_now)

    reads_now = what_formulas_read(graph)
    for x_id, old in formulas.items():
        new = reads_now[x_id]
        assert len(new) == len(old)
        for name, now, stands_for in set(new):
            # "Weir + Weir.Town" can become one input. An open one would read what it names.
            of_input = {(link, meaning) for (_, link, meaning), (new_name, *_) in zip(old, new)
                        if new_name == name}
            reads = {(link or meaning, meaning) for link, meaning in of_input}
            linked = {link for link, _ in of_input if link}
            expected = None
            if linked and len(reads) == 1:
                (source, output), = linked
                output = names.get(output, output) if source == element.id else output
                expected = output and (source, output)
            elif not linked and all(output is None for _, (_, output) in of_input):
                if stands_for in added and not graph.would_loop(element.id, x_id):
                    expected = stands_for
            assert now == expected
            if now is None:
                lost |= {(*link, x_id) for link in linked}
        # Links by hand can go to something else than the name says
        if all(link in (None, meaning) for _, link, meaning in old):
            assert all(link in (None, meaning) for _, link, meaning in new)

    def name_of(element_id):
        return graph.get_element(element_id).name

    assert set(removed) == {f"{name_of(source)}.{output} → {name_of(target)}"
                            for source, output, target in lost}


def check_rename(graph, element, formulas, removed):
    """
    An input of a formula keeps its link, and one that was open stays open, unless it named
    nothing before and waited for the new name. Links are removed only from inputs that are
    one now, "Rain + rain", and did not read the same. All of them are reported.
    """
    reads_now, lost = what_formulas_read(graph), set()
    for x_id, old in formulas.items():
        new = reads_now[x_id]
        assert len(new) == len(old)
        for name, now, stands_for in set(new):
            of_input = {(link, source) for (_, link, (source, _)), (new_name, *_) in zip(old, new)
                        if new_name == name}
            linked = {link for link, _ in of_input if link}
            if linked and len({link or stands_for for link, _ in of_input}) == 1:
                assert {now} == linked
            elif linked:
                assert now is None
                lost |= {f"{graph.get_element(source).name}.{output} → {graph.get_element(x_id).name}"
                         for source, output in linked}
            elif {source for _, source in of_input} == {None} and stands_for[1] is not None:
                assert now == (None if graph.would_loop(element.id, x_id) else stands_for)
            else:
                assert now is None
    assert set(removed) == lost


def random_outlets(rng, graph, element):
    """Half of the time it is said which row was which, as a form does. Else the names tell."""
    old_table, links, formulas = (
        element.parameters()[element.OUTLETS], all_links(graph), what_formulas_read(graph))
    columns = next(field.columns for field in element.FIELDS if field.key == element.OUTLETS)
    new_table, rows = change_outlets(rng, old_table, len(columns))
    given = rows if rng.random() < 0.5 else None
    removed = editing.set_parameters(graph, element.id, {element.OUTLETS: new_table}, given)
    check_outlets(graph, element, old_table, new_table, given or told_by_names(old_table, new_table),
                  links, formulas, removed)


def is_refused(element, values, is_good):
    """
    Whether these values are to be refused. `is_good` says if the element can work with them. If not,
    a choice is taken all the same with what it brings. A value beside it is refused if it is wrong
    in itself, or if the element says something of it that it does not say with the choice alone.
    And no choice brings a value of the wrong kind into use: the model could not be opened then.
    """
    def says(changes):
        changed = copy.deepcopy(element)
        changed.set_parameters(changes)
        return {error.message for error in changed.validate()}, changed

    choices = {field.key: values[field.key] for field in element.FIELDS
               if field.kind == "choice" and field.key in values}
    wrong, changed = says(values)
    assert is_good == (not wrong), (values, wrong)
    if any(field.wrong_kind(changed.parameter(field)) for field in changed.present_fields() if changed.applies(field)):
        return True
    if choices.keys() == values.keys():
        return False
    given = element.parameters()
    return bool(wrong - says({})[0] - says(choices)[0]) or any(
        field.problem(changed.parameter(field)) for field in changed.present_fields()
        if changed.applies(field) and repr(changed.parameter(field)) != repr(given[field.key]))


def set_values(graph, element, values, is_good):
    """Set them, or raise EditError if that is right. Returns the links that were removed."""
    refused = is_refused(element, values, is_good)
    try:
        removed = editing.set_parameters(graph, element.id, values)
    except editing.EditError:
        assert refused, values
        raise
    assert not refused, values
    return removed


def change_method(rng, graph, river):
    """No method changes a link."""
    links, formulas = all_links(graph), what_formulas_read(graph)
    values = {"method": rng.choice(["delay", "reservoirs", "muskingum", "unit_hydrograph"])}
    if rng.random() < 0.7:
        values["shares"] = rng.choice(GOOD_SHARES + BAD_SHARES)
    applies = values["method"] == "unit_hydrograph"
    is_good = values.get("shares", river.shares) in GOOD_SHARES
    assert set_values(graph, river, values, is_good or not applies) == []
    assert all_links(graph) == links and what_formulas_read(graph) == formulas


def change_reading(rng, graph, table):
    """
    Only a linked value needs the input: its link goes with it and is named, and no other
    one does.
    """
    links = all_links(graph)
    values = {"read_with": rng.choice(["input", "input", "month", "day_of_year", "elapsed"])}
    if rng.random() < 0.5:
        values["points"] = rng.choice(POINTS)
    points  = values.get("points", table.points)
    last    = {"month": 12, "day_of_year": 366}.get(values["read_with"])
    is_good = bool(points) and (last is None or all(1 <= at <= last for at, _ in points))
    lost    = {} if values["read_with"] == "input" else {
        link: ends for link, ends in links.items() if ends[2] == table.id}
    removed = set_values(graph, table, values, is_good)
    assert removed == [f"{graph.get_element(source).name}.{output} → {table.name}"
                       for source, output, *_ in lost.values()]
    assert all_links(graph) == {link: ends for link, ends in links.items() if link not in lost}
    assert list(table.input_ports) == (["input"] if values["read_with"] == "input" else [])


def change_levels(rng, graph, switch):
    """No level changes a link."""
    links, formulas = all_links(graph), what_formulas_read(graph)
    values = {"turns_on": rng.choice(["above", "below"]), "on_at": rng.randint(0, 5), "off_at": rng.randint(0, 5)}
    difference = values["on_at"] - values["off_at"]
    is_good = difference >= 0 if values["turns_on"] == "above" else difference <= 0
    assert set_values(graph, switch, values, is_good) == []
    assert all_links(graph) == links and what_formulas_read(graph) == formulas


def change_distribution(rng, graph, chance):
    """No distribution changes a link."""
    links, formulas = all_links(graph), what_formulas_read(graph)
    values = {"distribution": rng.choice(DISTRIBUTIONS), "drawn": rng.choice(["once", "step"])}
    if rng.random() < 0.7:
        values |= {"low": rng.randint(0, 3), "likely": rng.randint(0, 3), "high": rng.randint(0, 3),
                   "mean": rng.randint(-1, 4), "skew": rng.choice([-1, 0, 1]), "lowest": rng.choice([None, None, 1, 2]),
                   "highest": rng.choice([None, None, 1, 2]), "values": rng.choice(WEIGHTS)}
    now  = chance.parameters() | values
    kind = now["distribution"]
    if kind in ("yes_no", "table"):
        is_good = kind == "yes_no" or now["values"] == WEIGHTS[1]
    else:
        low, high = now["lowest"], now["highest"]
        is_good = low is None or high is None or low < high
        if kind in ("uniform", "triangular"):
            first, last = now["low"], now["high"]
            is_good &= first <= last and (kind == "uniform" or first <= now["likely"] <= last)
            # A part of the distribution, or its only value, has to be within the limits
            is_good &= (low is None or low < last or low == first == last)
            is_good &= (high is None or high > first or high == first == last)
        elif kind in ("lognormal", "exponential", "gamma"):
            is_good &= now["mean"] > 0
        elif kind == "pearson3" and now["skew"]:
            # It begins or ends 2 standard deviations / skew from the mean, which is 1 here
            end = now["mean"] - now["skew"]
            is_good &= (high is None or high > end) if now["skew"] > 0 else (low is None or low < end)
        elif kind == "gumbel" and high is not None:     # it hardly ever goes further down than this
            is_good &= high > now["mean"] - 3
    assert set_values(graph, chance, values, is_good) == []
    assert all_links(graph) == links and what_formulas_read(graph) == formulas


def random_copy(rng, graph):
    """Of some elements, in any order. It changes nothing."""
    settings = SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
    before = snapshot.take(graph, settings)
    ids  = rng.sample(list(graph.elements), min(graph.element_count, rng.choice([0, 1, 2, 5, 8, 30])))
    text = editing.copy(graph, ids)
    assert snapshot.take(graph, settings) == before and bool(text) == bool(ids)
    return text


def random_paste(rng, graph, text):
    """
    Refused without a copy, or if a new name has no room. Everything that was there stays as it
    was, and of the copies each name, place, formula and link is looked at. Returns the links
    that paste() could not keep.
    """
    elements, links = {el.id: el.to_dict() for el in graph.elements.values()}, all_links(graph)
    taken = {el.name.lower() for el in graph.elements.values()}
    taken |= {name.partition(".")[0].lower() for el in with_formulas(graph) for name in el.input_ports}
    shift = rng.choice([(20.0, 20.0), (40.0, 40.0)])
    ids, not_kept = editing.paste(graph, text, shift)

    data = json.loads(text)
    assert {el.id: el.to_dict() for el in graph.elements.values() if el.id not in ids} == elements
    assert not elements.keys() & set(ids) and len(ids) == len(data["elements"]) == len(set(ids))
    originals = {old["id"]: old for old in data["elements"]}
    new_ids   = dict(zip(originals, ids))
    new_names = {old["name"].lower(): graph.get_element(new_ids[old["id"]]).name for old in data["elements"]}
    assert not taken & {name.lower() for name in new_names.values()}
    assert len({name.lower() for name in new_names.values()}) == len(ids)
    # A name is kept if nothing has it or waits for it, and no copy before it got it
    waits_for = {name.partition(".")[0].lower() for old in data["elements"]
                 if ELEMENT_TYPES[old["type"]].from_dict(old).formulas()
                 for name in ELEMENT_TYPES[old["type"]].from_dict(old).input_ports} - new_names.keys()
    taken |= waits_for
    for old in data["elements"]:
        new = new_names[old["name"].lower()]
        assert (new == old["name"]) == (old["name"].lower() not in taken) and new.lower() not in taken
        taken.add(new.lower())

    def renamed(reference):
        name, dot, output = reference.partition(".")
        new = new_names.get(name.lower(), name)
        return (name if new.lower() == name.lower() else new) + dot + output     # as it was spelled

    after  = all_links(graph)
    added  = [ends for link, ends in after.items() if link not in links]
    copied = [(new_ids[link["from_element_id"]], link["from_port_name"], new_ids[link["to_element_id"]],
               link["to_port_name"]) for link in data["connections"]]
    by_hand = data.get("links_by_hand", [])     # from elements that were not copied, which can be gone
    copied += [(link["from_element_id"], link["from_port_name"], new_ids[link["to_element_id"]], link["to_port_name"])
               for link in by_hand if link["from_element_id"] in elements
               and link["from_port_name"] in graph.get_element(link["from_element_id"]).output_ports]
    assert {link: ends for link, ends in after.items() if link in links} == links
    assert all(target in ids for _, _, target, _ in added)

    def in_order(element, links_into):
        """What each input reads: of the growing ones only the order counts, as a gap is closed."""
        prefix, _ = element.GROWING_INPUT or ("", 0)
        growing = {int(port.removeprefix(prefix)): output for *output, _, port in links_into
                   if prefix and port.removeprefix(prefix).isdigit()}
        others  = {port: output for *output, _, port in links_into
                   if not (prefix and port.removeprefix(prefix).isdigit())}
        return [growing[number] for number in sorted(growing)], others

    # Of the links into formulas, those are told that no copy has
    told = set()
    for link in [*data["connections"], *by_hand]:
        new = graph.get_element(new_ids[link["to_element_id"]])
        if new.formulas():
            source = new_ids.get(link["from_element_id"], link["from_element_id"])
            name   = graph.get_element(source).name if source in graph.elements else link["from_name"]
            if (source, link["from_port_name"], new.id, renamed(link["to_port_name"])) not in added:
                told.add(f"{name}.{link['from_port_name']} → {new.name}")
    assert sorted(told) == sorted(not_kept)

    reads = what_formulas_read(graph)
    for old in data["elements"]:
        new = graph.get_element(new_ids[old["id"]])
        assert type(new).__name__ == old["type"]
        assert new.position == tuple(a + b for a, b in zip(old["position"], shift))
        into = [ends for ends in added if ends[2] == new.id]
        had  = [ends for ends in copied if ends[2] == new.id]
        if not new.formulas():
            assert new.to_dict()["parameters"] == old["parameters"]
            assert in_order(new, into) == in_order(new, had)
            continue
        before = ELEMENT_TYPES[old["type"]].from_dict(old)
        assert [renamed(name) for formula in before.formulas() for name in places(formula)] == [
            name for formula in new.formulas() for name in places(formula)]
        for name, link, stands_for in reads[new.id]:
            of_input = {ends[:2] for ends in had if renamed(ends[3]) == name}
            if link is None:
                assert not of_input or len(of_input) > 1
                assert stands_for[1] is None or graph.would_loop(stands_for[0], new.id)
            else:
                assert link in of_input or link == stands_for
                if len(of_input) == 1 and link not in of_input:     # one of two spellings was open
                    assert [renamed(port) for port in before.input_ports].count(name) > 1
    return not_kept


def random_edit(rng, graph, kept):
    """`kept` is a list with the text of the last copy, which the caller keeps."""
    action = rng.choice(["add", "add", "delete", "rename", "set_formula", "set_formula",
                         "link", "link", "unlink", "move", "curve", "outlets", "outlets", "units",
                         "method", "reading", "levels", "distribution", "copy", "paste"])
    element = pick_element(rng, graph)
    if action == "add" or element is None:
        kind, name = rng.choice(TYPES), pick_name(rng, graph)
        if rng.random() < 0.3:
            name = editing.free_name(graph, rng.choice(["A", "Rain", "S"]))
        if kind is Expression:
            editing.add(graph, Expression(name, pick_formula(rng, graph)))
        elif kind is Selector:
            editing.add(graph, Selector(name, **cases_of(pick_formulas(rng, graph, rng.choice([1, 3, 5])))))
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
        formulas = what_formulas_read(graph)
        removed = editing.rename(graph, element.id, pick_name(rng, graph))
        check_rename(graph, element, formulas, removed)
    elif action == "set_formula":
        readers = with_formulas(graph)
        reader  = rng.choice(readers) if readers else None
        if isinstance(reader, Expression):
            set_formulas(graph, reader, [pick_formula(rng, graph)])
        elif reader is not None:        # some of its formulas stay, and rows can come and go
            texts = [*reader.formulas(), *["1"] * rng.choice([0, 0, 2])][-rng.choice([3, 5, 7]):]
            for n in rng.sample(range(len(texts)), min(len(texts), rng.choice([1, 1, 2, 3]))):
                (texts[n],) = pick_formulas(rng, graph, 1)
            set_formulas(graph, reader, texts)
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
    elif action == "copy":
        kept[:] = [random_copy(rng, graph)]
    elif action == "paste":
        if rng.random() < 0.4:      # another model was opened, where most names are free
            other = ModelGraph()
            random_paste(rng, other, *kept)
            check(other, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None))
        else:
            random_paste(rng, graph, *kept)
    elif action == "outlets":
        elements = [el for el in graph.elements.values() if getattr(el, "OUTLETS", None)]
        if elements:
            random_outlets(rng, graph, rng.choice(elements))
    elif action == "units":
        element = pick_element(rng, graph, FieldElement)
        if hasattr(element, "units"):       # refused for one that still needs outlets or points
            formulas = what_formulas_read(graph)
            editing.set_parameters(graph, element.id, {"units": rng.choice(["-", "ML", "mm"])})
            assert what_formulas_read(graph) == formulas
    elif action == "method":
        river = pick_element(rng, graph, Routing)
        if river is not None:
            change_method(rng, graph, river)
    elif action == "reading":
        table = pick_element(rng, graph, LookupTable)
        if table is not None:
            change_reading(rng, graph, table)
    elif action == "levels":
        switch = pick_element(rng, graph, Switch)
        if switch is not None:
            change_levels(rng, graph, switch)
    elif action == "distribution":
        chance = pick_element(rng, graph, RandomValue)
        if chance is not None:
            change_distribution(rng, graph, chance)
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
    assert restored[1] == settings and type(restored[1].runs) is type(restored[1].seed) is int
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
    rng, rng_of_runs = random.Random(seed), random.Random(-seed - 1)
    graph, settings = start_model(rng)
    history = History(check(graph, settings))
    first, steps = history.current, 0
    kept = [random_copy(rng, graph)]        # an undo and a paste leave it as it is
    for _ in range(25):
        try:
            random_edit(rng, graph, kept)
        except editing.EditError:
            assert snapshot.take(graph, settings) == history.current
        if rng_of_runs.random() < 0.1:
            settings = replace(settings, runs=rng_of_runs.choice([1, 2, 1000]),
                               seed=rng_of_runs.choice([0, 1, 999_999_999]))
        steps += history.record(check(graph, settings))
        if rng.random() < 0.2 and history.can_undo:
            graph, settings = snapshot.restore(history.undo())
            steps -= 1
    for _ in range(steps):
        history.undo()
    assert history.current == first


def test_random_edits_reach_the_linked_input_of_a_lookup_table(monkeypatch):
    """Or the check of what becomes of its link would prove nothing."""
    removed, change = [], editing.set_parameters

    def set_parameters(graph, element_id, values, *rows):
        result = change(graph, element_id, values, *rows)
        if "read_with" in values:
            removed.append(len(result))
        return result

    monkeypatch.setattr(editing, "set_parameters", set_parameters)
    for seed in range(60):
        test_random_edits(seed)
    assert removed.count(1) > 5 and removed.count(0) > 5


def test_random_edits_reach_copies_of_formulas(monkeypatch):
    """With new names and with old ones, of copies that are linked and of some that stay open."""
    reached, paste = Counter(), editing.paste

    def counted(graph, text, shift):
        ids, not_kept = paste(graph, text, shift)
        for link in graph.connections.values():
            if link.to_element_id in ids and graph.get_element(link.to_element_id).formulas():
                reached["copy" if link.from_element_id in ids else "original"] += 1
        reached["open"] += sum(len(el.input_ports) - len(graph.get_connections_to(el.id))
                               for el in map(graph.get_element, ids) if el.formulas())
        reached["several"] += len(ids) > 1
        for old, new in zip(json.loads(text)["elements"], ids):
            reached["kept" if graph.get_element(new).name == old["name"] else "counted"] += 1
        return ids, not_kept

    monkeypatch.setattr(editing, "paste", counted)
    for seed in range(60):
        test_random_edits(seed)
    assert min(reached[name] for name in ("copy", "original", "several", "open", "kept", "counted")) >= 20, reached


def test_random_copies_of_formulas_that_were_linked_by_hand():
    """random_paste() looks at what each copy reads, and at the links that it tells of."""
    reached = Counter()
    for seed in range(200):
        rng = random.Random(seed)
        graph, _ = start_model(rng)
        for reader in with_formulas(graph):
            for link in graph.get_connections_to(reader.id):
                source = pick_element(rng, graph)
                if rng.random() < 0.5 and source.output_ports and not graph.would_loop(source.id, reader.id):
                    editing.delete(graph, [], [link.id])
                    editing.link(graph, source.id, rng.choice(list(source.output_ports)), reader.id, link.to_port_name)
        text = random_copy(rng, graph)
        if not text:
            continue
        reached["by hand"] += len(json.loads(text).get("links_by_hand", []))
        for target in (graph, ModelGraph()):
            reached["not kept"] += len(random_paste(rng, target, text))
    assert min(reached["by hand"], reached["not kept"]) >= 20, reached


def test_random_edits_reach_the_newest_elements(monkeypatch):
    """
    Edits of the formulas of a Selector, and of elements and outlets that it names, some of
    which take a link from it. Or the tests in this file would prove nothing about them.
    """
    reached = Counter()

    def counted(edit):
        def run(graph, element_id, *args):
            picks = {el: el.formulas() for el in graph.elements.values() if isinstance(el, Selector)}
            removed = edit(graph, element_id, *args) or []
            what = "formulas" if args and "cases" in args[0] else edit.__name__
            for pick, formulas in picks.items():
                reached[what] += pick.formulas() != formulas
                reached[f"{what} removed a link"] += any(text.endswith(f" → {pick.name}") for text in removed)
            reached[type(graph.get_element(element_id)).__name__] += 1
            return removed
        return run

    for edit in (editing.rename, editing.set_parameters):
        monkeypatch.setattr(editing, edit.__name__, counted(edit))
    for seed in range(100):
        test_random_edits(seed)
    assert min(reached[name] for name in (
        "formulas", "Selector", "Switch", "Peak", "RandomValue", "RainGenerator")) > 5
    for seed in range(20):
        test_random_changes_of_outlets(seed)
    test_random_renames()
    assert min(reached[name] for name in (
        "rename", "rename removed a link", "set_parameters", "set_parameters removed a link")) > 20


def test_random_changes_of_a_distribution():
    """Each of them is reached, with values that fit, some that do not fit yet, and others that are refused."""
    rng, graph, seen = random.Random(1), model_with_outlets(), Counter()
    chance = graph.get_element_by_name("Chance")
    for _ in range(600):
        try:
            change_distribution(rng, graph, chance)
        except editing.EditError:
            seen["refused"] += 1
            continue
        seen[chance.distribution] += 1
        seen["not yet"] += bool(chance.validate())
        if chance.distribution == "pearson3":
            seen["skew", chance.skew] += 1
        check(graph, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None))
    assert min(seen[name] for name in ("refused", "not yet", *DISTRIBUTIONS)) > 5
    assert min(seen["skew", skew] for skew in (-1, 0, 1)) > 5


@pytest.mark.parametrize("seed", range(100))
def test_random_changes_of_outlets(seed):
    """Formulas that name outlets in many ways, with inputs that are open or linked by hand."""
    rng = random.Random(seed)
    graph = model_with_outlets()
    formulas = with_formulas(graph) + [graph.get_element_by_name("Pick")] * 2
    for _ in range(25):
        element = graph.get_element_by_name(rng.choice(["Dam", "Weir", "Lake", "Share"]))
        x, outputs = rng.choice(formulas), list(element.output_ports)
        terms = [f"{element.name}.{name}" for name in (*outputs, rng.choice(OUTLETS[:4]))]
        terms += [element.name, terms[0].lower()]
        set_formulas(graph, x, [written(rng, t) for t in rng.sample(terms, 3)])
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


def test_random_renames():
    """
    Formulas with inputs that are open, some of which wait for a name that nothing has yet,
    or linked by hand to something else than they name.
    """
    stays_open = is_linked = is_removed = 0
    for seed in range(200):
        rng = random.Random(seed)
        graph = model_with_outlets()
        formulas = with_formulas(graph) + [graph.get_element_by_name("Pick")] * 2
        for _ in range(10):
            element, new_name = pick_element(rng, graph), rng.choice(["Rain", "rain", "Wet", "Weir", "Dam", "A"])
            names = [el.name for el in graph.elements.values()] + [element.name.lower(), "wet", "Weir", "Dam"]
            names += [new_name, f"{element.name}.Town", f"{new_name}.Town"]
            by_hand = rng.random() < 0.5
            if by_hand:
                names = [rng.choice(names), element.name, element.name.lower(), new_name]
            terms = [written(rng, name) for name in rng.sample(names, 4)]
            x = rng.choice(formulas)
            try:
                set_formulas(graph, x, terms if isinstance(x, Expression) else [f"{terms[0]} > 0", *terms[2:]])
                unlink_formulas(rng, graph)
                linked = {c.to_port_name for c in graph.get_connections_to(x.id)}
                for port in x.input_ports:
                    if by_hand and port not in linked and rng.random() < 0.6:
                        editing.link(graph, pick_element(rng, graph, Schedule).id, "on", x.id, port)
                before, count = what_formulas_read(graph), len(graph.connections)
                removed = editing.rename(graph, element.id, new_name)
            except editing.EditError:
                continue
            check_rename(graph, element, before, removed)
            check(graph, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None))
            is_linked  += len(graph.connections) > count
            is_removed += bool(removed)
            stays_open += any(link is None and source == element.id
                              for reads in before.values() for _, link, (source, _) in reads)
    assert stays_open > 20 and is_linked > 20 and is_removed > 20
