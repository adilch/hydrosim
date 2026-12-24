"""
TimeStepSolver — resolves input values for each element at the current timestep.
Reads from SimState; never writes to it.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

from hydrosim.model.base import ElementBase, SimState

# Where an input gets a value from: the element, its output, and whether to read this as it stood
# at the start of the step, as is done with stock levels and with looped stock flows
_Source = tuple[str, str, bool]


class TimeStepSolver:
    """
    For each element, builds the connections_in dict that element.compute()
    receives: {port_name: summed_value_from_all_incoming_connections}.
    """

    def __init__(self, graph: "ModelGraph"):  # type: ignore[name-defined]
        """The links are looked up only here, as a run asks for them in every step."""
        at_start = graph.get_start_of_step_connection_ids()
        self._sources: dict[str, dict[str, list[_Source]]] = {}
        for conn in graph.connections.values():
            ports = self._sources.setdefault(conn.to_element_id, {})
            ports.setdefault(conn.to_port_name, []).append(
                (conn.from_element_id, conn.from_port_name, conn.id in at_start))

    def resolve_inputs(
        self,
        element: ElementBase,
        state:   SimState,
    ) -> dict[str, float]:
        """
        Build the connections_in dict for element.compute().

        For each input port:
          - Find all connections feeding that port.
          - Sum their source values from state (fan-in support). Stock levels
            and looped stock flows are read at their start-of-step value.
          - If no connections and port is optional: omit from dict (element
            uses its default of 0.0 via .get()).
          - Required unconnected ports are caught by the validator before we
            ever reach this point, so no error is raised here.

        Returns {port_name: float_value} for every connected input port.
        """
        result: dict[str, float] = {}
        linked = self._sources.get(element.id)
        if linked is None:
            return result

        for port_name in element.input_ports:
            sources = linked.get(port_name)
            if sources is None:
                continue  # optional unconnected port — omit, let element use 0.0

            total = 0.0
            for from_id, from_port, is_at_start in sources:
                read   = state.get_step_start if is_at_start else state.get
                total += read(from_id, from_port)

            result[port_name] = total

        return result
