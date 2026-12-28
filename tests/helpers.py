"""Shared by the tests of the elements: runs of small models with the real runner."""
import re
from datetime import date

import numpy as np

from hydrosim.engine.results import ResultsStore
from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import Connection, ElementBase, RunInfo, SimState, SimulationSettings
from hydrosim.model.elements import TimeHistoryResult, TimeSeries
from hydrosim.model.graph import ModelGraph


def run_settings(steps: int, dt: float = 1.0, start_date: date | None = None) -> SimulationSettings:
    mode = "calendar" if start_date else "elapsed"
    return SimulationSettings(0.0, steps * dt, dt, mode, start_date)


def set_formula(graph: ModelGraph, element_id: str, formula: str) -> None:
    """Change the formula of an Expression, as the details panel does."""
    editing.set_parameters(graph, element_id, {"formula": formula})


def series_of(results: ResultsStore, name: str, port: str) -> np.ndarray:
    """What was recorded of the element with this name."""
    (element_id,) = [id_ for id_, its_name in results.element_names.items() if its_name == name]
    return results.get_series(element_id, port)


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


def compute_steps(element: ElementBase, inputs: dict[str, list[float]]) -> dict[str, list[float]]:
    """
    The same without the runner, in steps of a day, for values that no Time Series takes:
    inf and nan, which a calculation with huge numbers can give. The outputs as they are.
    """
    (steps,) = {len(values) for values in inputs.values()}
    state = SimState(0.0, 1.0, 0, {}, {}, run=RunInfo(run_settings(steps), {}))
    element.initialise(state)
    out = {port: [] for port in element.output_ports}
    for state.t in map(float, range(steps)):
        element.compute(state, {port: values[int(state.t)] for port, values in inputs.items()})
        for port, values in out.items():
            values.append(state.get(element.id, port))
    return out


_OF_A_PROGRAMMER = re.compile(
    r"\bports?\b|\bNone\b|\bERR|(?i:\bnan\b|\binf\b|\bcircular|\breference|\bunconnected)"
    r"|\w+_\w+"                                 # initial_storage
    r"|\b[A-Z][a-z]+(?:[A-Z][a-z]+)+\b")        # TimeSeries


def words_of_a_programmer(text: str) -> list[str]:
    """
    Those in a text for people. What stands in quotes, or as the only word in brackets, is a name
    that the user gave, or wrote in a formula.
    """
    return _OF_A_PROGRAMMER.findall(re.sub(r"'[^']*'|\"[^\"]*\"|\([^\W\d]\w*\)", "", text))
