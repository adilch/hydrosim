"""Shared by the tests of the elements: runs of small models with the real runner."""
from datetime import date

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model.base import Connection, ElementBase, SimulationSettings
from hydrosim.model.elements import TimeHistoryResult, TimeSeries
from hydrosim.model.graph import ModelGraph


def run_settings(steps: int, dt: float = 1.0, start_date: date | None = None) -> SimulationSettings:
    mode = "calendar" if start_date else "elapsed"
    return SimulationSettings(0.0, steps * dt, dt, mode, start_date)


def run_graph(
    graph: ModelGraph, settings: SimulationSettings, outputs: list[tuple[ElementBase, str]]
) -> list[list[float]]:
    """Run a model with a chart for each of these outputs, and return what they show."""
    for element, port in outputs:
        chart = TimeHistoryResult(f"{element.name}_{port}_chart")
        graph.add_element(chart)
        graph.add_connection(Connection("", element.id, port, chart.id, "series_1"))
    results = SimulationRunner(graph, settings).run()
    return [[float(v) for v in results.get_series(element.id, port)]
            for element, port in outputs]


def run_element(
    element:    ElementBase,
    inputs:     dict[str, list[float]],
    dt:         float = 1.0,
    start_date: date | None = None,
    steps:      int | None = None,
) -> dict[str, list[float]]:
    """
    Run one element, each input fed by a Time Series with one value per step, and
    return all its outputs by name. All inputs have the same number of values. `steps`
    is for an element without inputs.
    """
    (steps,) = {len(values) for values in inputs.values()} or {steps}
    settings = run_settings(steps, dt, start_date)
    graph = ModelGraph()
    graph.add_element(element)
    for port, values in inputs.items():
        series = TimeSeries(port, data=[[float(t), v] for t, v in zip(settings.timesteps, values)])
        graph.add_element(series)
        graph.add_connection(Connection("", series.id, "value", element.id, port))
    ports = list(element.output_ports)
    return dict(zip(ports, run_graph(graph, settings, [(element, port) for port in ports])))
