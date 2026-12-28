"""
Changes to a model. Everything that edits a ModelGraph on the user's behalf
belongs here, so that the rules are the same wherever the change comes from.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import itertools
import json
import re
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from copy import copy as shallow_copy
from copy import deepcopy
from dataclasses import asdict, dataclass

from hydrosim.engine.parser import MOST_CHARACTERS, ExpressionParser, spelling_problem
from hydrosim.model.base import BREAK_A_LOOP, Connection, ElementBase, ModelFileError, SimulationSettings
from hydrosim.model.elements.expression import Expression
from hydrosim.model.elements.field_element import DEMAND, FieldElement
from hydrosim.model.elements.plain_element import PlainElement
from hydrosim.model.fields import Field, is_same
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser


class EditError(ValueError):
    """A change that was refused. Its text can be shown to the user."""


# ── Names ─────────────────────────────────────────────────────────────────────

def name_problem(graph: ModelGraph, name: str, element_id: str | None = None) -> str:
    """
    Why `name` cannot be given to an element, or "" if it can.
    element_id is the element being renamed, or None for a new one.
    """
    if element_id is not None and name == graph.get_element(element_id).name:
        return ""
    problem = spelling_problem(name)
    if problem:
        return problem
    existing = graph.get_element_by_name(name)
    if existing is not None and existing.id != element_id:
        return f"Name '{name}' is already used by another element"
    return ""


def free_name(graph: ModelGraph, base: str) -> str:
    """
    The first of base_1, base_2 … that no element has. A name that a formula
    still mentions is passed over, or a new element would be linked to it.
    """
    return _first_free(base, 1, _taken_names(graph))


def rename(graph: ModelGraph, element_id: str, new_name: str) -> list[str]:
    """
    Rename an element, also in the formulas that use it, and link it to those that use
    the new name already, which nothing had. An open input that named the element before
    stays open. See formulas_left_alone() for the formulas that it cannot change.

    Two inputs of an element can get the same name, and are one input then: "Rain + rain".
    If they do not read the same, it is not linked to either. An open input counts as
    reading what it names.

    Returns the links that were removed, worded as in refresh_links().
    Raises EditError, and changes nothing, for a bad name.
    """
    problem = name_problem(graph, new_name, element_id)
    if problem:
        raise EditError(problem)
    element = graph.get_element(element_id)
    if new_name == element.name:
        return []

    is_new = graph.get_element_by_name(new_name) is None   # or it is the old name in another case
    new_reference = graph.with_new_name(element_id, new_name)
    lost: list[Connection] = []
    waiting = []
    for reader in _with_formulas(graph):
        links = {c.to_port_name: c for c in graph.get_connections_to(reader.id)}
        old_names: dict[str, list[str]] = {}
        for name, new in graph.new_inputs(reader, new_reference).items():
            old_names.setdefault(new, []).append(name)
        for new, names in old_names.items():
            if len(names) > 1:
                named  = (element_id, output_named(element, new.partition(".")[2]))
                linked = [links[name] for name in names if name in links]
                reads  = {(c.from_element_id, c.from_port_name) for c in linked}
                if len(linked) < len(names):
                    reads.add(named)
                if len(reads) > 1:
                    lost += linked
            elif is_new and names[0].partition(".")[0].lower() == new_name.lower():
                waiting.append((reader, new))

    for conn in lost:
        graph.remove_connection(conn.id)
    graph.rename_element(element_id, new_name)
    for reader, name in waiting:
        _link_input(graph, reader, name)
    return [_describe_link(graph, conn) for conn in lost]


def formulas_left_alone(graph: ModelGraph, name: str) -> list[str]:
    """
    The names of the elements with a formula that still holds this name, which rename() has
    taken from an element. Either the formula cannot be used, and nobody can say what the
    word is there, or it would be too long with the new name. If another element still has
    this name in another case, only the same spelling means the one that was renamed.
    """
    is_gone = graph.get_element_by_name(name) is None
    word = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE if is_gone else 0)

    def was_left(formula: str) -> bool:
        if not word.search(formula):
            return False
        references = ExpressionParser.extract_references(formula)
        return (any(word.fullmatch(ref.partition(".")[0]) for ref in references)
                or bool(ExpressionParser.validate_syntax(formula)))

    return [reader.name for reader in _with_formulas(graph) if any(map(was_left, reader.formulas()))]


# ── Elements ──────────────────────────────────────────────────────────────────

def add(graph: ModelGraph, element: ElementBase) -> None:
    """
    Add an element, and link it by name: its own formulas to the elements used
    there, and the formulas that use it. Links that would make a loop are left
    out. Raises EditError, and changes nothing, for a bad name.
    """
    problem = name_problem(graph, element.name)
    if problem:
        raise EditError(problem)
    try:
        graph.add_element(element)
    except ValueError as exc:
        raise EditError(str(exc)) from exc
    if element.formulas():
        for name in element.input_ports:
            _link_input(graph, element, name)
    refresh_links(graph, element.id)


def delete(
    graph:          ModelGraph,
    element_ids:    Iterable[str],
    connection_ids: Iterable[str] = (),
) -> None:
    """
    Delete elements with all their links, and single links. Formulas keep their
    text. Ids that are already gone are ignored.
    """
    for element_id in element_ids:
        if element_id in graph.elements:
            graph.remove_element(element_id)
    for connection_id in connection_ids:
        if connection_id in graph.connections:
            graph.remove_connection(connection_id)


def move(graph: ModelGraph, positions: Mapping[str, tuple[float, float]]) -> None:
    """Place elements at {id: (x, y)}. Ids that are already gone are ignored."""
    elements = graph.elements
    for element_id, (x, y) in positions.items():
        if element_id in elements:
            elements[element_id].position = (x, y)


# The key that tells a copy from other texts. Its value is the version of the form of the text
_COPY = "hydrosim_copy"
_COPY_VERSION = 1
_BY_HAND = "links_by_hand"


def copy(graph: ModelGraph, element_ids: Iterable[str]) -> str:
    """
    These elements and the links among them as a text for paste(), in the order of the model.
    "" if there are none. Ids that are already gone are ignored.

    A formula can also have an input that was linked by hand to another output than the one it
    names. Such a link from an element that is not copied is noted too, or the copy would read
    what the name says.
    """
    wanted   = set(element_ids)
    elements = [el for el in graph.elements.values() if el.id in wanted]
    if not elements:
        return ""
    links = [conn for conn in graph.connections.values()
             if conn.from_element_id in wanted and conn.to_element_id in wanted]
    by_hand = [{**asdict(conn), "from_name": graph.get_element(conn.from_element_id).name}
               for el in elements if el.formulas()
               for conn in graph.get_connections_to(el.id)
               if conn.from_element_id not in wanted and not _follows_its_name(graph, conn)]
    return json.dumps({
        _COPY:         _COPY_VERSION,
        "elements":    [el.to_dict() for el in elements],
        "connections": [asdict(conn) for conn in links],
        **({_BY_HAND: by_hand} if by_hand else {}),
    })


def paste(
    graph: ModelGraph, copied: str, shift: tuple[float, float] = (20.0, 20.0)
) -> tuple[list[str], list[str]]:
    """
    Add what copy() has written, each element this far from where its original was, and with its
    name if that is free, else with the next one. Returns the new ids, in the order of the copy,
    and the links of formulas that could not be kept, worded as in refresh_links().

    A formula that names an element which was copied too names its copy then. All other names
    in it stay, and so does the spelling where the copy has the name of its original. An input
    that was linked by hand reads the same output, or the copy of it. Any other input is linked
    by name, as in add(). If two spellings of a name become one input and did not read the same,
    their links are not copied, and the name decides. It also does if the element of a link by
    hand is not in this model.

    Raises EditError, and changes nothing, for a text that is not a copy, a name that cannot be
    used, and a formula that has no room for the new names.
    """
    source, by_hand = _read_copy(copied)
    originals = list(source.elements.values())
    new_names = _names_of_copies(graph, source)

    def new_name(reference: str) -> str:
        name, dot, output = reference.partition(".")
        original = _copied_element(source, name)
        if original is None or new_names[original.id].lower() == name.lower():
            return reference
        return new_names[original.id] + dot + output

    formulas = {el.id: source.new_formulas(el, new_name) for el in originals}
    inputs   = {el.id: source.new_inputs(el, new_name) for el in originals if el.formulas()}
    for el in originals:
        if any(new_name(name) != new for name, new in inputs.get(el.id, {}).items()):
            raise EditError(f"The formula of '{el.name}' would have more than {MOST_CHARACTERS} characters "
                            "with the names of the copies, so nothing was pasted")

    read_before = {(c.to_element_id, c.to_port_name): (c.from_element_id, c.from_port_name)
                   for c in [*source.connections.values(), *(conn for conn, _ in by_hand)]}
    links: dict[tuple[str, str], set[tuple[str, str] | None]] = {}      # {new input: what it read}
    for (to_id, port), output in read_before.items():
        links.setdefault((to_id, inputs.get(to_id, {}).get(port, port)), set()).add(output)
    for to_id, names in inputs.items():
        for name, new in names.items():
            if (to_id, name) not in read_before:
                links.setdefault((to_id, new), set()).add(None)

    # From here on nothing can be refused
    new_ids = {el.id: str(uuid.uuid4()) for el in originals}
    for el in originals:
        if el.formulas():
            el.set_formulas(formulas[el.id])
        x, y = el.position
        el.id, el.name, el.position = new_ids[el.id], new_names[el.id], (x + shift[0], y + shift[1])
        graph.add_element(el)
    for (to_id, port), outputs in links.items():
        if len(outputs) == 1 and None not in outputs:
            ((from_id, output),) = outputs
            from_id = new_ids.get(from_id, from_id)
            if from_id in graph.elements and output in graph.get_element(from_id).output_ports:
                graph.add_connection(Connection("", from_id, output, new_ids[to_id], port))
    for el in originals:
        for name in el.input_ports if el.formulas() else ():
            _link_input(graph, el, name)

    # What each input of a formula was linked to, and is not any more
    names    = {conn.from_element_id: name for conn, name in by_hand}
    not_kept = []
    for (to_id, port), (from_id, output) in read_before.items():
        if to_id not in inputs:
            continue
        from_new, to_new = new_ids.get(from_id, from_id), new_ids[to_id]
        now = graph.get_connections_to_port(to_new, inputs[to_id][port])
        if [(conn.from_element_id, conn.from_port_name) for conn in now] != [(from_new, output)]:
            name = graph.get_element(from_new).name if from_new in graph.elements else names[from_id]
            not_kept.append(f"{name}.{output} → {graph.get_element(to_new).name}")
    return list(new_ids.values()), list(dict.fromkeys(not_kept))


def describe(graph: ModelGraph, element_id: str, description: str) -> None:
    graph.get_element(element_id).description = description


def set_parameters(
    graph: ModelGraph, element_id: str, values: Mapping, rows: Sequence[int | None] | None = None
) -> list[str]:
    """
    Change values of an element of any kind, by the keys of its FIELDS, and its links with
    them, if it has other inputs or outputs then.

    `rows` tells which outlet is which: for each row of the new table of outlets the number
    of the present row that it was, or None for one that was added. An outlet whose row is
    still there keeps its links, whatever changed in it, and formulas follow a new name.
    One whose row is gone loses them, also if an added row has its name. Without `rows` the
    names decide, see _rows_by_name().

    A formula goes on reading the same output, or none: if the name of the element alone
    now stands for another output, the one that it stood for is written into the formula,
    and an input that loses its link stays open. An open input is linked only if it named
    nothing before and names an output that is added now, not one with a new name.

    If the element itself has formulas, its links follow them as in set_formula().

    Returns the links that were removed, worded as in refresh_links(), but not those of names
    that are gone from its own formulas.
    Raises EditError if parameters_problem() finds one, and ValueError for `rows` that do not
    fit the tables. Nothing is changed then.
    """
    element, changed = graph.get_element(element_id), _with_parameters(graph, element_id, values)
    problem = _problem_after(graph, element, changed)
    if problem:
        raise EditError(f"'{element.name}': {problem}")
    old_table, new_table = _outlet_table(element), _outlet_table(changed)
    if rows is None:
        rows = _rows_by_name(old_table, new_table)
    else:
        _check_rows(rows, old_table, new_table)
    present = element.parameters()
    if (list(rows) == list(range(len(old_table)))
            and all(is_same(value, present[key]) for key, value in changed.parameters().items())):
        return []

    names   = _names_after(old_table, new_table, rows)
    renamed = {old: new for old, new in names.items() if new not in (None, old)}

    main, new_main = main_output(element), main_output(changed)
    # (Only a damaged table has an outlet with a name that cannot be written in a formula)
    if (new_main is None or names.get(main, main) != new_main) and not spelling_problem(main or ""):
        graph.write_main_output(element_id, main)

    def is_gone(port: str, ports: Mapping) -> bool:
        return names.get(port, port) not in ports

    # Two inputs of a formula can get the same name, and are one input then: "Weir.Town +
    # Weir.Farm", if Town is removed and Farm is called Town. It is linked only if they
    # did not differ in what they named and read.
    new_name = graph.with_new_ports(element_id, renamed)
    inputs   = _inputs_that_name(graph, element, new_name)

    has_formulas = bool(changed.formulas())

    def loses_its_link(conn: Connection) -> bool:
        if (conn.from_element_id == element_id
                and is_gone(conn.from_port_name, changed.output_ports)):
            return True
        if (conn.to_element_id == element_id and not has_formulas
                and is_gone(conn.to_port_name, changed.input_ports)):
            return True
        return len(inputs.get((conn.to_element_id, new_name(conn.to_port_name)), ())) > 1

    links   = [conn for conn in graph.connections.values() if loses_its_link(conn)]
    removed = [_remove_link(graph, conn) for conn in links]

    graph.rename_ports(element_id, renamed)
    own_links = _links_by_input(graph, element)
    element.set_parameters(values)
    if has_formulas:
        _follow_formulas(graph, element, own_links)

    nothing = (element_id, None)
    for (reader_id, name), before in inputs.items():
        if (before == {(nothing, nothing)}
                and named_output(graph, name)[1] not in renamed.values()):
            _link_input(graph, graph.get_element(reader_id), name)
    return removed


def parameters_problem(graph: ModelGraph, element_id: str, values: Mapping) -> str:
    """
    Why an element cannot get the values, without its name, or "" if it can. A formula is
    named with its place: "Cases, row 2, If: …". One that would make a loop is no reason if
    the element has it already, in any place: it came from a file, or before what it names.

    A value that changes must be right in itself. What the check of the element says beyond that
    is no reason if it says the same words of the element as it is: values are set one at a
    time, and a new Time Series gets its units before its table.

    A choice or a check box is no dead end: what it brings into use and does not fit yet, such as a
    table without rows, is no reason either. The element has that problem then. Only a value of the
    wrong kind, which a damaged file can hold, is one: with it in use the model could not be opened.

    A formula that changes must not name what does not exist, see unknown_names(). The formula of
    an Expression has no place in the reason.
    """
    return _problem_after(
        graph, graph.get_element(element_id), _with_parameters(graph, element_id, values))


def table_problem(graph: ModelGraph, element_id: str, key: str, rows: list) -> str:
    """
    Why a table of an element cannot be used with these rows, or "" if it can. Unlike in
    parameters_problem(), a reason counts also if the element has it already, or has these very
    rows. A formula that is left alone is still none, as it can name what was deleted since.
    """
    element, changed = graph.get_element(element_id), _with_parameters(graph, element_id, {key: rows})
    problem = _problem_after(graph, element, changed)
    if problem:
        return problem
    field = next(field for field in changed.present_fields() if field.key == key)
    if isinstance(changed, PlainElement):
        return field.problem(rows) or changed.table_problem(key, rows)
    # What it says about a table begins with the label of the table
    reasons = (error.message.removeprefix(f"'{element.name}': ") for error in changed.validate())
    return _first(reason for reason in reasons if reason.startswith(field.label))


# ── Formulas and links ────────────────────────────────────────────────────────

def main_output(element: ElementBase) -> str | None:
    """The output that an element's bare name stands for; None for a chart."""
    return next(iter(element.output_ports), None)


def named_output(
    graph: ModelGraph, reference: str
) -> tuple[ElementBase | None, str | None]:
    """
    The element and the output that a formula means by "Rain" or "S.overflow",
    in any spelling of their case. None for what does not exist.
    """
    name, _, port = reference.partition(".")
    element = graph.get_element_by_name(name)
    return (None, None) if element is None else (element, output_named(element, port))


def formula_problem(graph: ModelGraph, element_id: str, formula: str) -> str:
    """
    Why `formula` cannot be one of the formulas of an element, or "" if it can.
    An element or output that does not exist is no reason: its input stays unlinked,
    and the model check reports it.
    """
    before = _links_by_input(graph, graph.get_element(element_id))
    kept   = _links_to_keep(before, ExpressionParser.extract_references(formula))
    return _formula_problem(graph, element_id, formula, kept)


def unknown_names(graph: ModelGraph, formula: str) -> str:
    """What a formula names that does not exist, in words for the user, or ""."""
    references = ExpressionParser.extract_references(formula)
    names   = dict.fromkeys(ref.partition(".")[0] for ref in references)
    unknown = [name for name in names if graph.get_element_by_name(name) is None]
    if unknown:
        return f"Unknown element(s): {', '.join(unknown)}"
    for reference in references:
        element, output = named_output(graph, reference)
        if output is None:
            port = reference.partition(".")[2]
            return f"'{element.name}' has no output" + (f" '{port}'" if port else "")
    return ""


def set_formula(graph: ModelGraph, element_id: str, formula: str) -> None:
    """
    Change the formula of an Expression, and its links with it: links of inputs
    that are gone are removed, links still in use stay as they are, and new
    inputs are linked to the elements they name. An input that was open stays open.
    Raises EditError, and changes nothing, if formula_problem() finds one.
    """
    problem = formula_problem(graph, element_id, formula)
    if problem:
        raise EditError(problem)
    expression = graph.get_element(element_id)
    before     = _links_by_input(graph, expression)
    expression.set_formula(formula)
    _follow_formulas(graph, expression, before)


def link(
    graph: ModelGraph, from_id: str, from_port: str, to_id: str, to_port: str
) -> Connection:
    """Link an output to an input. Raises EditError if that is not possible."""
    conn = Connection("", from_id, from_port, to_id, to_port)
    try:
        graph.add_connection(conn)
    except ValueError as exc:
        raise EditError(str(exc)) from exc
    return conn


def refresh_links(
    graph: ModelGraph, element_id: str, outputs_before: Iterable[str] = ()
) -> list[str]:
    """
    Bring the links of an element in line after it was added or its outputs changed.
    Links to inputs or outputs it no longer has are removed, and returned as
    "BlueReservoir.area → EvapLoss". Then formulas with another unlinked input that
    names an output that it did not have before are linked to it, except where that
    would make a loop.
    """
    element = graph.get_element(element_id)
    removed, left_open = [], set()
    for conn in (*graph.get_connections_from(element_id),
                 *graph.get_connections_to(element_id)):
        source = graph.get_element(conn.from_element_id)
        target = graph.get_element(conn.to_element_id)
        if (conn.from_port_name not in source.output_ports
                or conn.to_port_name not in target.input_ports):
            left_open.add((target.id, conn.to_port_name))
            removed.append(_remove_link(graph, conn))

    for reader in _with_formulas(graph):
        for name in reader.input_ports:
            source, output = named_output(graph, name)
            if (source is element and output not in outputs_before
                    and (reader.id, name) not in left_open):
                _link_input(graph, reader, name)
    return removed


# ── What a drop of one element on another can mean ────────────────────────────

@dataclass(frozen=True)
class LinkChoice:
    """One of the links that the user can mean by dropping an element on another."""
    from_port: str      # an output of the source
    to_port:   str      # an input of the target, or "" if its formula has to name the source first
    names:     str = "" # only with to_port "": what to write into that formula, "Rain" or "S.overflow"

    @property
    def label(self) -> str:
        return f"{self.from_port} → {self.to_port or 'formula'}"


def link_choices(graph: ModelGraph, from_id: str, to_id: str) -> list[LinkChoice]:
    """
    The links that a drop of one element on another can mean, in the order to offer them.
    If there are none, no_link_reason() tells why.
    """
    source, target = graph.get_element(from_id), graph.get_element(to_id)
    if source is target or graph.would_loop(from_id, to_id):
        return []
    open_inputs = [name for name, conn in _links_by_input(graph, target).items() if conn is None]

    if target.formulas():
        named = _inputs_naming(graph, source, target)
        if not named and isinstance(target, Expression):
            main = main_output(source)
            return [LinkChoice(output, "", source.name if output == main else f"{source.name}.{output}")
                    for output in source.output_ports]
        return [LinkChoice(output, name) for name, output in named.items() if name in open_inputs]

    further = [name for name in target.growing_inputs() if name in open_inputs][1:]
    return [LinkChoice(output, name)
            for output in source.output_ports for name in open_inputs if name not in further]


def no_link_reason(graph: ModelGraph, from_id: str, to_id: str) -> str:
    """Why a drop of one element on another can mean no link, or "" if it can mean one."""
    if link_choices(graph, from_id, to_id):
        return ""
    source, target = graph.get_element(from_id), graph.get_element(to_id)
    if source is target:
        return f"'{source.name}' cannot be linked to itself"
    if not source.output_ports:
        return f"'{source.name}' is a chart, which only shows values and gives none to other elements"
    # Before the loop, as a Lag does not help here
    if not target.input_ports and not target.formulas():
        return f"'{target.name}' takes no input"
    if graph.would_loop(from_id, to_id):
        return (f"'{source.name}' cannot be linked to '{target.name}', because "
                f"'{source.name}' is itself calculated from '{target.name}'. {BREAK_A_LOOP}")
    if target.formulas():
        if any(conn.from_element_id == from_id for conn in graph.get_connections_to(to_id)):
            return f"'{target.name}' is linked to '{source.name}' already"
        if _inputs_naming(graph, source, target):
            return (f"The formulas of '{target.name}' use '{source.name}', "
                    "but another element is linked there already")
        return (f"The formulas of '{target.name}' do not use '{source.name}', "
                f"so select '{target.name}' and write the name there")
    if not target.output_ports:
        return (f"'{target.name}' shows {len(target.growing_inputs())} series already, "
                "and a chart can show no more")
    return f"Every input of '{target.name}' has a link already"


# ── Private helpers ───────────────────────────────────────────────────────────

def _with_formulas(graph: ModelGraph) -> list[ElementBase]:
    """The elements whose inputs are the names in their formulas."""
    return [el for el in graph.elements.values() if el.formulas()]


def _taken_names(graph: ModelGraph) -> set[str]:
    """In small letters the names that elements have, and those that formulas mention."""
    taken = {el.name.lower() for el in graph.elements.values()}
    for reader in _with_formulas(graph):
        taken.update(name.partition(".")[0].lower() for name in reader.input_ports)
    return taken


def _first_free(base: str, start: int, taken: Collection[str]) -> str:
    """The first of base_1, base_2 … from the number `start` on that is not taken."""
    names = (f"{base}_{n}" for n in itertools.count(start))
    return next(name for name in names if name.lower() not in taken)


def _read_copy(copied: str) -> tuple[ModelGraph, list[tuple[Connection, str]]]:
    """
    What copy() has written, as a model of its own, and the links by hand from other elements,
    each with the name that its source had. It is read as strictly as a file.
    """
    try:
        data = json.loads(copied)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or data.get(_COPY) != _COPY_VERSION:
        raise EditError("This is not a copy of elements")
    settings = SimulationSettings(0.0, 1.0, 1.0, "elapsed", None)
    file     = ModelSerialiser.to_dict(ModelGraph(), settings)      # a file holds more than a copy
    for key in ("elements", "connections"):
        file[key] = data.get(key)
    damaged = "The copy is damaged and cannot be pasted"
    try:
        source, _, _ = ModelSerialiser.from_dict(file)
    except ModelFileError as exc:
        raise EditError(damaged) from exc

    by_hand, inputs = [], {(conn.to_element_id, conn.to_port_name) for conn in source.connections.values()}
    try:
        for link in data.get(_BY_HAND, []):
            name, conn = link["from_name"], Connection(**{key: link[key] for key in Connection.__annotations__})
            target     = source.elements[conn.to_element_id]
            texts      = (name, conn.from_element_id, conn.from_port_name)
            if (not all(isinstance(text, str) for text in texts) or not target.formulas()
                    or conn.to_port_name not in target.input_ports
                    or (target.id, conn.to_port_name) in inputs):
                raise ValueError(link)
            inputs.add((target.id, conn.to_port_name))
            by_hand.append((conn, name))
    except (KeyError, TypeError, ValueError) as exc:
        raise EditError(damaged) from exc
    return source, by_hand


def _copied_element(source: ModelGraph, name: str) -> ElementBase | None:
    """
    The element of a copy that a formula means by a name, in any case. If two names differ only
    in their case, as in a file that was changed by hand, only the same spelling is sure to mean one.
    """
    same = [el for el in source.elements.values() if el.name.lower() == name.lower()]
    return same[0] if len(same) == 1 else next((el for el in same if el.name == name), None)


def _names_of_copies(graph: ModelGraph, source: ModelGraph) -> dict[str, str]:
    """
    The name of the copy of each element, by the id of the original: the same name if it is free,
    else Tank_2 for Tank, and Tank_3 for Tank_2. Free as in free_name(), also of what the copied
    formulas mention and is not copied. Raises EditError for a name that cannot be used.
    """
    taken = _taken_names(graph)
    for reader in _with_formulas(source):
        mentioned = {name.partition(".")[0] for name in reader.input_ports}
        taken.update(name.lower() for name in mentioned if _copied_element(source, name) is None)
    names = {}
    for el in source.elements.values():
        problem = spelling_problem(el.name)
        if problem:
            raise EditError(f"'{el.name}' cannot be copied: {problem}")
        name = el.name
        if name.lower() in taken:
            # More digits are no number that anybody counts with, and Python cannot read thousands
            numbered = re.fullmatch(r"(.+?)_([0-9]{1,9})", name)
            base, number = (numbered[1], int(numbered[2])) if numbered else (name, 1)
            name = _first_free(base, number + 1, taken)
        names[el.id] = name
        taken.add(name.lower())
    return names


def _inputs_naming(graph: ModelGraph, source: ElementBase, target: ElementBase) -> dict[str, str]:
    """The inputs of an element with formulas that name an output of the source, as {input: output}."""
    named = {name: named_output(graph, name) for name in target.input_ports}
    return {name: output for name, (element, output) in named.items() if element is source and output}


def _follows_its_name(graph: ModelGraph, conn: Connection) -> bool:
    """Whether a link into a formula comes from the output that its input names."""
    source, output = named_output(graph, conn.to_port_name)
    return source is not None and (source.id, output) == (conn.from_element_id, conn.from_port_name)


def output_named(element: ElementBase, port: str) -> str | None:
    """The output that `port` means in any spelling of its case, or the main one for ""."""
    if not port:
        return main_output(element)
    outputs = {output.lower(): output for output in element.output_ports}
    return outputs.get(port.lower())


def _describe_link(graph: ModelGraph, conn: Connection) -> str:
    """A link in words for the user. It need not be in the model any more."""
    source = graph.get_element(conn.from_element_id)
    target = graph.get_element(conn.to_element_id)
    return f"{source.name}.{conn.from_port_name} → {target.name}"


def _remove_link(graph: ModelGraph, conn: Connection) -> str:
    """Remove a link, and describe it for the user."""
    graph.remove_connection(conn.id)
    return _describe_link(graph, conn)


def _with_parameters(
    graph: ModelGraph, element_id: str, values: Mapping
) -> FieldElement | PlainElement:
    """A copy of an element, which is not in the model, with these values."""
    element = graph.get_element(element_id)
    # The present ones go, and a long table takes a while to copy
    not_copied = [getattr(element, key, None) for key in values]
    changed = deepcopy(element, {id(value): value for value in not_copied})
    changed.set_parameters(values)
    return changed


def _problem_after(
    graph: ModelGraph, element: FieldElement | PlainElement, changed: FieldElement | PlainElement
) -> str:
    """Why an element cannot become like its changed copy, see parameters_problem()."""
    if isinstance(element, PlainElement):
        return _problem_of_plain(graph, element, changed)
    problem = _new_error(element, changed) or _hidden_problem(element, changed)
    if problem:
        return problem
    present = element.formulas()
    kept = _links_to_keep(_links_by_input(graph, element), changed.input_ports)
    for place, formula in changed.formulas_by_place():
        problem = "" if formula in present else (
            _formula_problem(graph, element.id, formula, kept) or unknown_names(graph, formula))
        if problem:
            return f"{place}: {problem}"
    return ""


def _problem_of_plain(graph: ModelGraph, element: PlainElement, changed: PlainElement) -> str:
    """
    The same for an older element. Its validate() can only check values of the right kind, and
    lets some pass that no file may be refused for now, such as an elevation without a volume.
    So the new values are looked at before and after it. A new table must also be right as a whole,
    or one that is wrong in the same words as the old one would be taken.
    """
    def problem(field: Field, value: object) -> str:
        if field.kind == "formula":
            return formula_problem(graph, element.id, value) or unknown_names(graph, value)
        return field.problem(value)

    new = changed.new_values(element)
    return (_first(field.wrong_kind(value) for field, value in new)
            or _new_error(element, changed)
            or _first(changed.table_problem(field.key, value) for field, value in new if field.kind == "table")
            or _first(problem(field, value) for field, value in new))


def _new_error(element: ElementBase, changed: ElementBase) -> str:
    """
    The first reason that validate() gives for the changed copy and not for the element as it
    is, without the name, or "". What is wrong already is no reason to refuse other values. Nor
    is what is wrong because of a new choice alone, with all other values as they are.
    """
    present = {error.message for error in element.validate()}
    choices = {field.key: getattr(changed, field.key) for field in element.FIELDS
               if field.kind in ("choice", "yes_no")
               and not is_same(getattr(changed, field.key), getattr(element, field.key))}
    if choices:
        chosen = shallow_copy(element)
        vars(chosen).update(choices)
        present |= {error.message for error in chosen.validate()}
    return _first(error.message.removeprefix(f"'{element.name}': ")
                  for error in changed.validate() if error.message not in present)


def _hidden_problem(element: FieldElement, changed: FieldElement) -> str:
    """
    What is wrong with a new value in itself, also where the element had a reason in the same
    words before, or one that hides this one: validate() stops at the first thing in a table,
    and looks at the names of outlets last. A table is one value, so all its cells must be right.
    With a value of the wrong kind, or two outlets of one name, the model could not be opened
    again. So one of the wrong kind is no less a reason if a new choice brings it into use. A limit
    that only check() knows, such as that of a Lag, is not looked at here.
    """
    before, after = element.parameters(), changed.parameters()
    problem = _first(field.problem(after[field.key])
                     for field in filter(changed.applies, changed.present_fields())
                     if repr(after[field.key]) != repr(before[field.key])) or _first(
        field.wrong_kind(after[field.key])
        for field in changed.present_fields() if changed.applies(field) and not element.applies(field))
    if problem or changed.outlet_names() == element.outlet_names():
        return problem
    return _first(changed.outlet_problems())


def _first(problems: Iterable[str]) -> str:
    return next(filter(None, problems), "")


def _outlet_table(element: FieldElement | PlainElement) -> list:
    """Its rows, which can be anything in a damaged table. [] for an element without outlets."""
    table = getattr(element, element.OUTLETS) if element.OUTLETS else []
    return table if isinstance(table, list) else []


def _outlet_name(row: object) -> str:
    """The name in a row of the table of outlets, or "" if a damaged row has none."""
    return row[0] if isinstance(row, list) and row and isinstance(row[0], str) else ""


def _check_rows(rows: Sequence[int | None], old_table: list, new_table: list) -> None:
    """Raise ValueError if `rows` cannot tell which row of the old table each new one was."""
    old = [n for n in rows if n is not None]
    if (len(rows) != len(new_table) or any(n not in range(len(old_table)) for n in old)
            or len(set(old)) != len(old)):
        raise ValueError(
            f"{rows} does not fit {len(old_table)} old and {len(new_table)} new rows")


def _rows_by_name(old_table: list, new_table: list) -> list[int | None]:
    """
    For each new row the number of the old row that it was, or None for an added one, as
    far as the names tell. An outlet that keeps its name, in any spelling of case, is the
    same one, wherever its row is now. One with a new name is a renamed one only if the
    table has as many rows as before, the row at its place had the same other values, and
    the name there is gone from the table.
    """
    old_names = [_outlet_name(row) for row in old_table]
    new_names = [_outlet_name(row) for row in new_table]
    lower_old = [name.lower() for name in old_names]
    lower_new = [name.lower() for name in new_names]

    def old_row(n: int) -> int | None:
        if new_names[n] in old_names:       # a damaged table can have "Town" and "town"
            return old_names.index(new_names[n])
        if lower_new[n] in lower_old:
            return lower_old.index(lower_new[n])
        is_renamed = (len(old_table) == len(new_table)
                      and old_names[n] and lower_old[n] not in lower_new
                      and old_table[n][1:] == new_table[n][1:])
        return n if is_renamed else None

    return [old_row(n) for n in range(len(new_table))]


def _names_after(
    old_table: list, new_table: list, rows: Sequence[int | None]
) -> dict[str, str | None]:
    """
    The name that each input and output of an outlet has after a change of the table, as
    {old name: new name, or None if the outlet is gone}. `rows` as in set_parameters().
    """
    names: dict[str, str | None] = {}
    for n, row in enumerate(old_table):
        old = _outlet_name(row)
        if old:
            new = _outlet_name(new_table[rows.index(n)]) if n in rows else None
            names.setdefault(old, new)
            names.setdefault(old + DEMAND, new and new + DEMAND)
    return names


def _formula_problem(
    graph: ModelGraph, element_id: str, formula: str, kept: Mapping[str, Connection]
) -> str:
    """formula_problem() for one of the formulas of an element that keeps these links."""
    syntax_errors = ExpressionParser.validate_syntax(formula)
    if syntax_errors:
        return syntax_errors[0]

    name = graph.get_element(element_id).name
    references = ExpressionParser.extract_references(formula)
    if any(ref.partition(".")[0].lower() == name.lower() for ref in references):
        return f"'{name}' cannot use its own value"

    for reference in references:
        source, output = named_output(graph, reference)
        if reference in kept or output is None:
            continue
        if graph.would_loop(source.id, element_id):
            return (f"'{name}' cannot use '{source.name}', because "
                    f"'{source.name}' is itself calculated from '{name}'. {BREAK_A_LOOP}.")
    return ""


def _links_by_input(graph: ModelGraph, element: ElementBase) -> dict[str, Connection | None]:
    """The link of each input of an element, None for an open one."""
    links = {conn.to_port_name: conn for conn in graph.get_connections_to(element.id)}
    return {name: links.get(name) for name in element.input_ports}


def _follow_formulas(
    graph: ModelGraph, element: ElementBase, before: Mapping[str, Connection | None]
) -> None:
    """
    Bring the links to an element in line after its formulas changed, see set_formula().
    `before` is what _links_by_input() gave before.
    """
    kept      = _links_to_keep(before, element.input_ports)
    kept_ids  = {conn.id for conn in kept.values()}
    left_open = {name.lower() for name, conn in before.items() if conn is None}
    for conn in graph.get_connections_to(element.id):
        if conn.id not in kept_ids:
            graph.remove_connection(conn.id)
    for name, conn in kept.items():
        conn.to_port_name = name
    for name in element.input_ports:
        if name.lower() not in left_open:
            _link_input(graph, element, name)


def _links_to_keep(
    before: Mapping[str, Connection | None], references: Collection[str]
) -> dict[str, Connection]:
    """
    The links that formulas with these references still use, as {reference: link}, of those
    that _links_by_input() gave before. An input that was there keeps its own link, or stays
    open. Only one that is new takes over the link of another spelling, if that is gone.
    """
    kept  = {name: conn for name, conn in before.items() if conn and name in references}
    links = {name: conn for name, conn in before.items() if conn and name not in references}
    for reference in references:
        old = next((name for name in links if name.lower() == reference.lower()), None)
        if reference not in before and old is not None:
            kept[reference] = links.pop(old)
    return kept


def _inputs_that_name(
    graph: ModelGraph, element: ElementBase, new_name: Callable[[str], str]
) -> dict[tuple[str, str], set[tuple]]:
    """
    The inputs of formulas that name an element, by the id of the element with the formula
    and the name that new_name() gives them. For each the output that it names, as (element
    id, output or None), and the output that it reads. An open input counts as reading what
    it names.
    """
    links = {(c.to_element_id, c.to_port_name): (c.from_element_id, c.from_port_name)
             for c in graph.connections.values()}
    inputs: dict[tuple[str, str], set[tuple]] = {}
    for reader in _with_formulas(graph):
        for name in reader.input_ports:
            source, output = named_output(graph, name)
            if source is element:
                named = (element.id, output)
                read  = links.get((reader.id, name), named)
                inputs.setdefault((reader.id, new_name(name)), set()).add((named, read))
    return inputs


def _link_input(graph: ModelGraph, reader: ElementBase, name: str) -> None:
    """
    Link an input of an element with formulas to the output it names, if there is one,
    unless it is linked already or that would make a loop.
    """
    source, output = named_output(graph, name)
    if output is None or graph.get_connections_to_port(reader.id, name):
        return
    if not graph.would_loop(source.id, reader.id):
        graph.add_connection(Connection("", source.id, output, reader.id, name))
