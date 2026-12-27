"""
Changes to a model. Everything that edits a ModelGraph on the user's behalf
belongs here, so that the rules are the same wherever the change comes from.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import copy
import itertools
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from hydrosim.engine.parser import ExpressionParser, spelling_problem
from hydrosim.model.base import BREAK_A_LOOP, Connection, ElementBase
from hydrosim.model.elements.expression import Expression
from hydrosim.model.elements.field_element import DEMAND, FieldElement
from hydrosim.model.graph import ModelGraph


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
    taken = {el.name.lower() for el in graph.elements.values()}
    for reader in _with_formulas(graph):
        taken.update(name.partition(".")[0].lower() for name in reader.input_ports)
    names = (f"{base}_{n}" for n in itertools.count(1))
    return next(name for name in names if name.lower() not in taken)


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


def describe(graph: ModelGraph, element_id: str, description: str) -> None:
    graph.get_element(element_id).description = description


def set_parameters(
    graph: ModelGraph, element_id: str, values: Mapping, rows: Sequence[int | None] | None = None
) -> list[str]:
    """
    Change values of a FieldElement, and its links with them, if it has other inputs or
    outputs then.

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
    # Compared as text, or True would pass for 1
    if (repr(changed.parameters()) == repr(element.parameters())
            and list(rows) == list(range(len(old_table)))):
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
    Why a FieldElement cannot get the values, without its name, or "" if it can. A formula is
    named with its place: "Cases, row 2, If: …". One that would make a loop is no reason if
    the element has it already, in any place: it came from a file, or before what it names.
    """
    return _problem_after(
        graph, graph.get_element(element_id), _with_parameters(graph, element_id, values))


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
                f"so open '{target.name}' and write the name there")
    if not target.output_ports:
        return (f"'{target.name}' shows {len(target.growing_inputs())} series already, "
                "and a chart can show no more")
    return f"Every input of '{target.name}' has a link already"


# ── Private helpers ───────────────────────────────────────────────────────────

def _with_formulas(graph: ModelGraph) -> list[ElementBase]:
    """The elements whose inputs are the names in their formulas."""
    return [el for el in graph.elements.values() if el.formulas()]


def _inputs_naming(graph: ModelGraph, source: ElementBase, target: ElementBase) -> dict[str, str]:
    """The inputs of an element with formulas that name an output of the source, as {input: output}."""
    named = {name: named_output(graph, name) for name in target.input_ports}
    return {name: output for name, (element, output) in named.items() if element is source and output}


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


def _with_parameters(graph: ModelGraph, element_id: str, values: Mapping) -> FieldElement:
    """A copy of an element, which is not in the model, with these values."""
    changed = copy.deepcopy(graph.get_element(element_id))
    changed.set_parameters(values)
    return changed


def _problem_after(graph: ModelGraph, element: FieldElement, changed: FieldElement) -> str:
    """Why an element cannot become like its changed copy, see parameters_problem()."""
    errors = changed.validate()
    if errors:
        return errors[0].message.removeprefix(f"'{element.name}': ")
    present = element.formulas()
    kept = _links_to_keep(_links_by_input(graph, element), changed.input_ports)
    for place, formula in changed.formulas_by_place():
        problem = "" if formula in present else _formula_problem(graph, element.id, formula, kept)
        if problem:
            return f"{place}: {problem}"
    return ""


def _outlet_table(element: FieldElement) -> list:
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
