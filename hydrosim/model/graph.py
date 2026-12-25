"""
ModelGraph — owns all elements and connections.
Maintains a NetworkX DiGraph for dependency analysis and topological sort.
All model mutations go through this class.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

import networkx as nx

from hydrosim.model.base import (
    BREAK_A_LOOP,
    CircularDependencyError,
    Connection,
    ElementBase,
)


def _means(name: str, names: Iterable[str]) -> Callable[[str], bool]:
    """
    A function that tells if a formula means `name` by a word, which can be in any case.
    If another of the `names` differs from it only in its case, as in a file that was
    changed by hand, only the same spelling is sure to mean it.
    """
    same = [other for other in names if other.lower() == name.lower()]
    return lambda word: word == name if len(same) > 1 else word.lower() == name.lower()


def _shortest_loop(graph: nx.DiGraph, members: list[str]) -> list[str]:
    """
    The shortest loop among elements that hang together in one. Of several, the one that begins
    first in the order of `members`, so that the order of the links makes no difference.
    """
    place = {member: n for n, member in enumerate(members)}
    after = {member: sorted(graph.successors(member), key=place.__getitem__) for member in members}
    best: list[str] = []
    for n, start in enumerate(members):
        # Step by step away from the start, but not to a member before it: the loops through
        # that one are known. One that is as long as the best is of no use either.
        came_from, reached, length = {start: ""}, [start], 1
        leads_back = set(graph.predecessors(start))
        while reached and not (best and length >= len(best)):
            last = next((member for member in reached if member in leads_back), "")
            if last:
                best = []
                while last:
                    best.insert(0, last)
                    last = came_from[last]
                break
            further = []
            for member in reached:
                for follower in after[member]:
                    if follower not in came_from and place[follower] > n:
                        came_from[follower] = member
                        further.append(follower)
            reached, length = further, length + 1
    return best


class ModelGraph:
    """
    Single source of truth for the model structure.
    The GUI canvas is a visual representation of this object.
    """

    def __init__(self):
        self._elements:    dict[str, ElementBase] = {}
        self._connections: dict[str, Connection]  = {}
        # NetworkX graph for dependency analysis.
        # Edges represent "must be computed after" relationships between elements,
        # leaving out everything that comes from a stock, or from an element that is
        # ready at the start of the step. This graph must stay acyclic;
        # _same_step_graph() adds the stock flows on top of it.
        self._nx_graph: nx.DiGraph = nx.DiGraph()

    # ── Element management ────────────────────────────────────────────────────

    def add_element(self, element: ElementBase) -> None:
        """
        Add an element to the graph.
        Raises ValueError if element.id already exists.
        """
        if element.id in self._elements:
            raise ValueError(
                f"Element with id '{element.id}' already exists in graph"
            )
        self._elements[element.id] = element
        self._nx_graph.add_node(element.id, element=element)

    def remove_element(self, element_id: str) -> None:
        """
        Remove an element and all its connections from the graph.
        Raises KeyError if not found.
        """
        if element_id not in self._elements:
            raise KeyError(f"Element '{element_id}' not found")

        # Remove all connections touching this element first
        conn_ids = [
            c.id for c in self._connections.values()
            if c.from_element_id == element_id or c.to_element_id == element_id
        ]
        for cid in conn_ids:
            self.remove_connection(cid)

        del self._elements[element_id]
        self._nx_graph.remove_node(element_id)

    def get_element(self, element_id: str) -> ElementBase:
        """Raises KeyError if not found."""
        return self._elements[element_id]

    def get_element_by_name(self, name: str) -> ElementBase | None:
        """Case-insensitive search by element name. Returns None if not found."""
        name_lower = name.lower()
        for el in self._elements.values():
            if el.name.lower() == name_lower:
                return el
        return None

    def rename_element(self, element_id: str, new_name: str) -> None:
        """
        Rename an element, and update the formulas that use it and the links
        into them.
        Raises ValueError if new_name is already taken by another element.
        """
        element = self._elements[element_id]
        # Check uniqueness (case-insensitive)
        existing = self.get_element_by_name(new_name)
        if existing is not None and existing.id != element_id:
            raise ValueError(
                f"Element name '{new_name}' is already used by '{existing.id}'"
            )
        if new_name == element.name:
            return
        in_formulas  = self.with_new_name(element_id, new_name)
        element.name = new_name
        self._replace_in_formulas(in_formulas)

    def with_new_name(self, element_id: str, new_name: str) -> Callable[[str], str]:
        """
        A function that gives the name of an input of a formula after an element gets a
        new name: "Rain" becomes "Wet", and "Dam.Town" becomes "Lake.Town".
        """
        is_element = self._is_named(element_id)

        def new_reference(reference: str) -> str:
            name, dot, output = reference.partition(".")
            return new_name + dot + output if is_element(name) else reference

        return new_reference

    def with_new_ports(
        self, element_id: str, new_names: Mapping[str, str]
    ) -> Callable[[str], str]:
        """
        The same for new names of the outputs that an element has now, as {old: new}:
        "Dam.Town" becomes "Dam.City".
        """
        is_element = self._is_named(element_id)
        outputs    = self._elements[element_id].output_ports
        renamed    = [(_means(old, outputs), new) for old, new in new_names.items()]

        def new_reference(reference: str) -> str:
            name, _, output = reference.partition(".")
            if not is_element(name):
                return reference
            new = next((new for is_output, new in renamed if is_output(output)), None)
            return f"{name}.{new}" if new else reference

        return new_reference

    @staticmethod
    def new_formulas(element: ElementBase, new_name: Callable[[str], str]) -> list[str]:
        """
        The formulas of an element with every name put through new_name(). If one of them
        would be too long, all stay as they are, as they can have the same input.
        """
        from hydrosim.engine.parser import ExpressionParser

        def has_no_room(formula: str, changed: str) -> bool:
            return changed == formula and any(
                new_name(name) != name for name in ExpressionParser.extract_references(formula))

        formulas = element.formulas()
        changed  = [ExpressionParser.with_references(formula, new_name) for formula in formulas]
        return formulas if any(map(has_no_room, formulas, changed)) else changed

    @staticmethod
    def new_inputs(element: ElementBase, new_name: Callable[[str], str]) -> dict[str, str]:
        """The names that the inputs of an element with formulas get then, as {old: new}."""
        is_changed = ModelGraph.new_formulas(element, new_name) != element.formulas()
        return {port: new_name(port) if is_changed else port for port in element.input_ports}

    def rename_ports(self, element_id: str, new_names: Mapping[str, str]) -> None:
        """
        Give inputs and outputs of an element new names, as {old: new}, in its links and in
        the formulas that use it: "Dam.Town" becomes "Dam.City". All names change at the
        same time, so two of them can be swapped. To call before the element changes.
        """
        if not new_names:
            return
        in_formulas = self.with_new_ports(element_id, new_names)
        for link in self.get_connections_from(element_id):
            link.from_port_name = new_names.get(link.from_port_name, link.from_port_name)
        for link in self.get_connections_to(element_id):
            link.to_port_name = new_names.get(link.to_port_name, link.to_port_name)

        self._replace_in_formulas(in_formulas)

    def write_main_output(self, element_id: str, output: str) -> None:
        """
        Write "Weir.Town" wherever a formula says only "Weir". To call with the output
        that the name alone stands for, before it stands for another one.
        """
        is_element = self._is_named(element_id)

        def with_output(reference: str) -> str:
            return f"{reference}.{output}" if is_element(reference) else reference

        self._replace_in_formulas(with_output, (element_id, output))

    @property
    def elements(self) -> dict[str, ElementBase]:
        """Return a shallow copy — never expose the internal dict."""
        return dict(self._elements)

    @property
    def element_count(self) -> int:
        return len(self._elements)

    # ── Connection management ─────────────────────────────────────────────────

    def add_connection(self, connection: Connection) -> None:
        """
        Add a connection between elements after full validation.

        Validates:
          1. Both element IDs exist
          2. from_port_name is an output port on the source element
          3. to_port_name is an input port on the destination element
          4. The destination port is not already connected
          5. Not a self-loop (same element on both ends)
          6. Would not create a cycle among non-stock elements

        After adding:
          - Updates the NetworkX graph (unless source is a stock element)
          - Adds the next of the growing inputs once all of them are linked
        """
        from_elem = self._elements.get(connection.from_element_id)
        to_elem   = self._elements.get(connection.to_element_id)

        if from_elem is None:
            raise ValueError(
                f"Source element '{connection.from_element_id}' not found in graph"
            )
        if to_elem is None:
            raise ValueError(
                f"Destination element '{connection.to_element_id}' not found in graph"
            )
        if connection.from_element_id == connection.to_element_id:
            raise ValueError("Cannot connect an element to itself")

        if connection.from_port_name not in from_elem.output_ports:
            raise ValueError(
                f"'{from_elem.name}' has no output port '{connection.from_port_name}'. "
                f"Available: {list(from_elem.output_ports)}"
            )
        if connection.to_port_name not in to_elem.input_ports:
            raise ValueError(
                f"'{to_elem.name}' has no input port '{connection.to_port_name}'. "
                f"Available: {list(to_elem.input_ports)}"
            )

        # Input ports accept exactly one incoming connection
        existing = self.get_connections_to_port(
            connection.to_element_id, connection.to_port_name
        )
        if existing:
            raise ValueError(
                f"Input port '{connection.to_port_name}' on '{to_elem.name}' "
                f"is already connected"
            )

        # Cycle check — see would_loop() for the sources it applies to
        if self.would_loop(from_elem.id, to_elem.id):
            raise ValueError(
                f"Connection from '{from_elem.name}' to '{to_elem.name}' "
                f"would create a circular dependency. {BREAK_A_LOOP}."
            )
        if self._should_add_nx_edge(from_elem):
            self._nx_graph.add_edge(
                connection.from_element_id,
                connection.to_element_id,
                connection_id=connection.id,
            )

        self._connections[connection.id] = connection

        growing = to_elem.growing_inputs()
        linked  = {c.to_port_name for c in self.get_connections_to(to_elem.id)}
        if connection.to_port_name in growing and linked.issuperset(growing):
            self._set_input_count(to_elem, len(growing) + 1)

    def remove_connection(self, connection_id: str) -> None:
        """
        Remove a connection. Raises KeyError if not found.
        The other links to growing inputs are renumbered so that none is skipped.
        """
        conn = self._connections.get(connection_id)
        if conn is None:
            raise KeyError(f"Connection '{connection_id}' not found")
        del self._connections[connection_id]
        # Remove the nx edge if it exists (stock outputs don't have edges), unless
        # another connection between the same two elements still needs it.
        still_linked = any(
            c.to_element_id == conn.to_element_id
            for c in self.get_connections_from(conn.from_element_id)
        )
        if not still_linked and self._nx_graph.has_edge(
            conn.from_element_id, conn.to_element_id
        ):
            self._nx_graph.remove_edge(conn.from_element_id, conn.to_element_id)

        self.close_series_gaps(conn.to_element_id)

    def close_series_gaps(self, element_id: str) -> None:
        """
        Number the links to the growing inputs of an element 1, 2 … in their present
        order, and leave one free input after them (none when all are used). Nothing
        changes for an element without such inputs.
        """
        element = self._elements[element_id]
        growing = element.growing_inputs()
        if not growing:
            return
        links = sorted(
            (c for c in self.get_connections_to(element_id) if c.to_port_name in growing),
            key=lambda c: growing.index(c.to_port_name),
        )
        for name, link in zip(growing, links):
            link.to_port_name = name
        self._set_input_count(element, len(links) + 1)

    def get_connection(self, connection_id: str) -> Connection:
        return self._connections[connection_id]

    def get_connections_from(self, element_id: str) -> list[Connection]:
        """All connections where this element is the source."""
        return [c for c in self._connections.values()
                if c.from_element_id == element_id]

    def get_connections_to(self, element_id: str) -> list[Connection]:
        """All connections where this element is the destination."""
        return [c for c in self._connections.values()
                if c.to_element_id == element_id]

    def get_connections_to_port(
        self, element_id: str, port_name: str
    ) -> list[Connection]:
        """All connections feeding a specific input port."""
        return [
            c for c in self._connections.values()
            if c.to_element_id == element_id and c.to_port_name == port_name
        ]

    @property
    def connections(self) -> dict[str, Connection]:
        return dict(self._connections)

    # ── Graph analysis ────────────────────────────────────────────────────────

    def get_execution_order(self) -> list[ElementBase]:
        """
        Return elements in topologically sorted execution order.
        Raises CircularDependencyError if a cycle exists among non-stock elements.
        """
        if not nx.is_directed_acyclic_graph(self._nx_graph):
            raise CircularDependencyError(list(self.loops().values()))

        sorted_ids = list(nx.topological_sort(self._same_step_graph()))

        # topological_sort only includes nodes reachable in the sort order;
        # isolated nodes (no edges) are included in the nx graph but may
        # appear in any position — collect any elements not yet in the list.
        sorted_set = set(sorted_ids)
        for eid in self._elements:
            if eid not in sorted_set:
                sorted_ids.append(eid)

        return [self._elements[eid] for eid in sorted_ids if eid in self._elements]

    def has_cycle(self) -> bool:
        """True if a circular dependency exists among non-stock elements."""
        return not nx.is_directed_acyclic_graph(self._nx_graph)

    def loops(self, further: Iterable[tuple[str, str]] = ()) -> dict[frozenset[str], list[str]]:
        """
        Every group of elements that hang together in a loop, with one of its loops: the
        shortest, from the first of its elements in the order of the model. Never all of
        them, because 12 formulas that all use each other have millions.
        `further` are links that are not there, as (from_id, to_id), and count as if they were.
        """
        graph = self._nx_graph.copy()
        graph.add_edges_from((a, b) for a, b in further if self._should_add_nx_edge(self._elements[a]))
        place = {element_id: n for n, element_id in enumerate(self._elements)}
        found = {
            frozenset(group): _shortest_loop(graph.subgraph(group), sorted(group, key=place.__getitem__))
            for group in nx.strongly_connected_components(graph)
            if len(group) > 1 or graph.has_edge(*group, *group)
        }
        return dict(sorted(found.items(), key=lambda item: place[item[1][0]]))

    def would_loop(self, from_id: str, to_id: str) -> bool:
        """
        True if a link between these elements would create a circular dependency.
        Never for a link from a stock, whose outputs may feed back into it, or from
        an element that is ready at the start of the step, such as a Lag.
        """
        return (self._should_add_nx_edge(self._elements[from_id])
                and nx.has_path(self._nx_graph, to_id, from_id))

    def get_upstream_elements(self, element_id: str) -> list[ElementBase]:
        """All elements that must be computed before this one."""
        return [
            self._elements[eid]
            for eid in nx.ancestors(self._same_step_graph(), element_id)
            if eid in self._elements
        ]

    def get_feedback_connections(self) -> list[Connection]:
        """
        Stock flows (overflow, deficit) that are part of a loop, e.g. A spills to
        B and B spills back to A. Neither end can be computed first, so every such
        connection carries its value one timestep late.
        """
        flows = self._stock_flow_connections()
        graph = self._nx_graph.copy()
        graph.add_edges_from((c.from_element_id, c.to_element_id) for c in flows)
        loop_of = {
            eid: i
            for i, members in enumerate(nx.strongly_connected_components(graph))
            for eid in members
        }
        return [c for c in flows
                if loop_of[c.from_element_id] == loop_of[c.to_element_id]]

    def get_start_of_step_connection_ids(self) -> set[str]:
        """
        Connections whose value is read as it stood at the start of the step:
        every stock level, plus any stock flow that is part of a loop.
        """
        levels = {
            c.id for c in self._connections.values()
            if c.from_port_name in self._elements[c.from_element_id].LEVEL_PORTS
        }
        return levels | {c.id for c in self.get_feedback_connections()}

    def get_charted_outputs(self) -> list[tuple[str, str]]:
        """The outputs that are linked to a chart, each once, as (element_id, port_name). A run keeps only these."""
        from hydrosim.model.elements.timehistory import TimeHistoryResult
        charts = [el for el in self._elements.values() if isinstance(el, TimeHistoryResult)]
        return list(dict.fromkeys(
            (conn.from_element_id, conn.from_port_name)
            for chart in charts for conn in self.get_connections_to(chart.id)))

    def build_name_to_id_map(self) -> dict[str, str]:
        """
        Return {lowercase_element_name: element_id} for all elements.
        Used by Expression.prepare() to resolve formula references.
        """
        return {el.name.lower(): el.id for el in self._elements.values()}

    # ── Private helpers ───────────────────────────────────────────────────────

    def _is_named(self, element_id: str) -> Callable[[str], bool]:
        """A function that tells if a formula means this element by a word."""
        return _means(self._elements[element_id].name, [el.name for el in self._elements.values()])

    def _set_input_count(self, element: ElementBase, count: int) -> None:
        """Give an element so many growing inputs, or as many as it can have."""
        element.set_input_count(min(count, element.GROWING_INPUT[1]))

    def _replace_in_formulas(
        self, new_name: Callable[[str], str], named: tuple[str, str] | None = None
    ) -> None:
        """
        Put the names of the inputs of every formula through new_name(), in its text and
        in the links into it, such as "Weir" or "Weir.Town". The parser finds them.
        Two spellings of a name become one input, which keeps the first of their links. (The
        functions in editing.py remove them before if they do not read the same.)
        If `named` gives the output that they all stand for, as (element id, output), the
        formulas of an element stay as they are if its inputs do not read the same: links by
        hand can come from another output. An open input counts as reading the one that it names.
        """
        for element in self._elements.values():
            formulas = self.new_formulas(element, new_name)
            if formulas == element.formulas():
                continue
            links = self.get_connections_to(element.id)
            if named:
                sources = {c.to_port_name: (c.from_element_id, c.from_port_name) for c in links}
                reads   = {(new_name(port), sources.get(port, named))
                           for port in element.input_ports}
                if len(reads) > len({port for port, _ in reads}):
                    continue
            element.set_formulas(formulas)

            taken: set[str] = set()
            for link in links:
                link.to_port_name = new_name(link.to_port_name)
                if link.to_port_name in taken:
                    self.remove_connection(link.id)
                taken.add(link.to_port_name)

    def _should_add_nx_edge(self, from_element: ElementBase) -> bool:
        """
        Stock outputs may legitimately feed back into the stock itself, and what is
        ready at the start of the step waits for nothing, so both are kept out of
        the graph that is checked for circular dependencies.
        All other elements (Input, Expression, Result) DO create dependency edges.
        """
        return not (from_element.is_stock() or from_element.READY_AT_START)

    def _stock_flow_connections(self) -> list[Connection]:
        """
        Connections carrying a flow (not a stored level) out of a stock, except from
        one that is ready at the start of the step.
        """
        def carries_a_flow(c: Connection) -> bool:
            source = self._elements[c.from_element_id]
            return (source.is_stock() and not source.READY_AT_START
                    and c.from_port_name not in source.LEVEL_PORTS)

        return [c for c in self._connections.values() if carries_a_flow(c)]

    def _same_step_graph(self) -> nx.DiGraph:
        """
        Every "must be computed first" relationship within one timestep. Always
        acyclic when _nx_graph is, because looped stock flows are left out.
        """
        delayed = {c.id for c in self.get_feedback_connections()}
        graph   = self._nx_graph.copy()
        graph.add_edges_from(
            (c.from_element_id, c.to_element_id)
            for c in self._stock_flow_connections() if c.id not in delayed
        )
        return graph
