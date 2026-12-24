"""
Changes to a model. Everything that edits a ModelGraph on the user's behalf
belongs here, so that the rules are the same wherever the change comes from.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import copy
import itertools
from collections.abc import Callable, Iterable, Mapping

from hydrosim.engine.parser import ExpressionParser, spelling_problem
from hydrosim.model.base import BREAK_A_LOOP, Connection, ElementBase
from hydrosim.model.elements.expression import Expression
from hydrosim.model.elements.field_element import DEMAND, FieldElement
from hydrosim.model.graph import _NAME_IN_FORMULA, ModelGraph, with_new_ports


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
    for expression in _expressions(graph):
        taken.update(w.lower() for w in _NAME_IN_FORMULA.findall(expression.formula))
    names = (f"{base}_{n}" for n in itertools.count(1))
    return next(name for name in names if name.lower() not in taken)


def rename(graph: ModelGraph, element_id: str, new_name: str) -> None:
    """
    Rename an element, and link it to the formulas that already use the new name.
    Raises EditError, and changes nothing, for a bad name.
    """
    problem = name_problem(graph, new_name, element_id)
    if problem:
        raise EditError(problem)
    if new_name == graph.get_element(element_id).name:
        return
    graph.rename_element(element_id, new_name)
    refresh_links(graph, element_id)


# ── Elements ──────────────────────────────────────────────────────────────────

def add(graph: ModelGraph, element: ElementBase) -> None:
    """
    Add an element, and link it by name: its own formula to the elements used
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
    if isinstance(element, Expression):
        _link_by_name(graph, element)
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


def set_parameters(graph: ModelGraph, element_id: str, values: Mapping) -> list[str]:
    """
    Change values of a FieldElement, and its links with them, if it has other inputs or
    outputs then. An outlet with a new name keeps its links, and formulas follow.
    A formula goes on reading the same output, or none: if the name of the element alone
    now stands for another output, the one that it stood for is written into the formula,
    and an input that loses its link stays open. An open input is linked only if it named
    nothing before and names an output that is added now, not one with a new name.
    Returns the links that were removed, worded as in refresh_links().
    Raises EditError, and changes nothing, if the element could not be used with them.
    """
    element = graph.get_element(element_id)
    changed = copy.deepcopy(element)
    changed.set_parameters(values)
    errors = changed.validate()
    if errors:
        raise EditError(errors[0].message)
    # Compared as text, or True would pass for 1
    if repr(changed.parameters()) == repr(element.parameters()):
        return []

    renamed = _renamed_ports(element, changed)
    main = main_output(element)
    # (Only a damaged table has an outlet with a name that cannot be written in a formula)
    if renamed.get(main, main) != main_output(changed) and not spelling_problem(main or ""):
        graph.write_main_output(element_id, main)

    # An outlet that is gone can leave its name to another one, but not its links
    passed_on = set(renamed.values()) - set(renamed)

    def is_gone(port: str, ports: Mapping) -> bool:
        return port in passed_on or renamed.get(port, port) not in ports

    # Two inputs of a formula can get the same name, and are one input then: "Weir.Town +
    # Weir.Farm", if Town is removed and Farm is called Town. It is linked only if they
    # did not differ in what they named and read.
    new_name = with_new_ports(element.name, renamed)
    inputs   = _inputs_that_name(graph, element, new_name)

    def loses_its_link(conn: Connection) -> bool:
        if (conn.from_element_id == element_id
                and is_gone(conn.from_port_name, changed.output_ports)):
            return True
        if (conn.to_element_id == element_id
                and is_gone(conn.to_port_name, changed.input_ports)):
            return True
        return len(inputs.get((conn.to_element_id, new_name(conn.to_port_name)), ())) > 1

    links   = [conn for conn in graph.connections.values() if loses_its_link(conn)]
    removed = [_remove_link(graph, conn) for conn in links]

    element.set_parameters(values)
    graph.rename_ports(element_id, renamed)

    nothing = (element_id, None)
    for (expression_id, name), before in inputs.items():
        if (before == {(nothing, nothing)}
                and named_output(graph, name)[1] not in renamed.values()):
            _link_input(graph, graph.get_element(expression_id), name)
    return removed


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
    if element is None:
        return None, None
    if not port:
        return element, main_output(element)
    outputs = {output.lower(): output for output in element.output_ports}
    return element, outputs.get(port.lower())


def formula_problem(graph: ModelGraph, element_id: str, formula: str) -> str:
    """
    Why `formula` cannot be given to an Expression, or "" if it can.
    An element or output that does not exist is no reason: its input stays unlinked,
    and the model check reports it.
    """
    syntax_errors = ExpressionParser.validate_syntax(formula)
    if syntax_errors:
        return syntax_errors[0]

    name = graph.get_element(element_id).name
    references = ExpressionParser.extract_references(formula)
    if any(ref.partition(".")[0].lower() == name.lower() for ref in references):
        return f"'{name}' cannot use its own value"

    kept = _links_to_keep(graph, element_id, references)
    for reference in references:
        source, output = named_output(graph, reference)
        if reference in kept or output is None:
            continue
        if graph.would_loop(source.id, element_id):
            return (f"'{name}' cannot use '{source.name}', because "
                    f"'{source.name}' is itself calculated from '{name}'. {BREAK_A_LOOP}")
    return ""


def set_formula(graph: ModelGraph, element_id: str, formula: str) -> None:
    """
    Change the formula of an Expression, and its links with it: links of inputs
    that are gone are removed, links still in use stay as they are, and new
    inputs are linked to the elements they name.
    Raises EditError, and changes nothing, if formula_problem() finds one.
    """
    problem = formula_problem(graph, element_id, formula)
    if problem:
        raise EditError(problem)

    kept = _links_to_keep(
        graph, element_id, ExpressionParser.extract_references(formula)
    )
    kept_ids = {conn.id for conn in kept.values()}
    for conn in graph.get_connections_to(element_id):
        if conn.id not in kept_ids:
            graph.remove_connection(conn.id)
    for reference, conn in kept.items():
        conn.to_port_name = reference

    expression = graph.get_element(element_id)
    expression.set_formula(formula)
    _link_by_name(graph, expression)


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


def refresh_links(graph: ModelGraph, element_id: str) -> list[str]:
    """
    Bring the links of an element in line after its name or its outputs changed.
    Links to inputs or outputs it no longer has are removed, and returned as
    "BlueReservoir.area → EvapLoss". Then formulas with another unlinked input that
    names this element are linked to it, except where that would make a loop.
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

    for expression in _expressions(graph):
        for name in expression.input_ports:
            source, _ = named_output(graph, name)
            if source is element and (expression.id, name) not in left_open:
                _link_input(graph, expression, name)
    return removed


# ── Private helpers ───────────────────────────────────────────────────────────

def _expressions(graph: ModelGraph) -> list[Expression]:
    return [el for el in graph.elements.values() if isinstance(el, Expression)]


def _remove_link(graph: ModelGraph, conn: Connection) -> str:
    """Remove a link, and describe it for the user."""
    source = graph.get_element(conn.from_element_id)
    target = graph.get_element(conn.to_element_id)
    text = f"{source.name}.{conn.from_port_name} → {target.name}"
    graph.remove_connection(conn.id)
    return text


def _renamed_ports(old: FieldElement, new: FieldElement) -> dict[str, str]:
    """
    The inputs and outputs of the outlets that have another name in `new`, as
    {old name: new name}. An outlet is renamed if the table has as many rows as before
    and only the name in its row changed. `old` can have a damaged table.
    """
    table = next((f for f in old.FIELDS if f.key == old.OUTLETS), None)
    if table is None or table.wrong_kind(getattr(old, table.key)):
        return {}
    old_rows, new_rows = getattr(old, table.key), getattr(new, table.key)
    if len(old_rows) != len(new_rows):
        return {}
    ports = {}
    for (old_name, *old_rest), (new_name, *new_rest) in zip(old_rows, new_rows):
        if old_name != new_name and old_rest == new_rest:
            ports[old_name] = new_name
            ports[old_name + DEMAND] = new_name + DEMAND
    return ports


def _links_to_keep(
    graph: ModelGraph, element_id: str, references: list[str]
) -> dict[str, Connection]:
    """
    The present links that a formula with these references still uses, as
    {reference: link}. The same spelling counts first, then any case.
    """
    links = {c.to_port_name: c for c in graph.get_connections_to(element_id)}
    kept = {ref: links.pop(ref) for ref in references if ref in links}
    for reference in references:
        port = next((p for p in links if p.lower() == reference.lower()), None)
        if reference not in kept and port is not None:
            kept[reference] = links.pop(port)
    return kept


def _inputs_that_name(
    graph: ModelGraph, element: ElementBase, new_name: Callable[[str], str]
) -> dict[tuple[str, str], set[tuple]]:
    """
    The inputs of formulas that name an element, by the id of the Expression and the name
    that new_name() gives them. For each the output that it names, as (element id, output
    or None), and the output that it reads. An open input counts as reading what it names.
    """
    links = {(c.to_element_id, c.to_port_name): (c.from_element_id, c.from_port_name)
             for c in graph.connections.values()}
    inputs: dict[tuple[str, str], set[tuple]] = {}
    for expression in _expressions(graph):
        for name in expression.input_ports:
            source, output = named_output(graph, name)
            if source is element:
                named = (element.id, output)
                read  = links.get((expression.id, name), named)
                inputs.setdefault((expression.id, new_name(name)), set()).add((named, read))
    return inputs


def _link_by_name(graph: ModelGraph, expression: Expression) -> None:
    """Link each unlinked input of a formula to the output it names."""
    for name in expression.input_ports:
        _link_input(graph, expression, name)


def _link_input(graph: ModelGraph, expression: Expression, name: str) -> None:
    """
    Link an input of a formula to the output it names, if there is one, unless it is
    linked already or that would make a loop.
    """
    source, output = named_output(graph, name)
    if output is None or graph.get_connections_to_port(expression.id, name):
        return
    if not graph.would_loop(source.id, expression.id):
        graph.add_connection(Connection("", source.id, output, expression.id, name))
