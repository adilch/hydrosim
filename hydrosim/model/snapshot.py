"""
A model and its settings as one piece of text, to keep, compare and restore.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import json

from hydrosim.model.base import SimulationSettings
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser


def take(graph: ModelGraph, settings: SimulationSettings, description: str = "") -> str:
    """The present state, with the description of the model. Equal models give equal text."""
    data = ModelSerialiser.to_dict(graph, settings)
    data["metadata"] = {}   # it holds the time of saving
    data["description"] = description
    # 80 and 80.0 are equal but written differently, so write every number as a
    # decimal. True and False are not numbers to JSON and stay as they are.
    return json.dumps(json.loads(json.dumps(data), parse_int=float))


def restore(state: str) -> tuple[ModelGraph, SimulationSettings]:
    """New objects for a state, independent of those it was taken from."""
    graph, settings, _ = ModelSerialiser.from_dict(json.loads(state))
    return graph, settings


def description(state: str) -> str:
    """The description of the model in a state, which restore() leaves out."""
    return json.loads(state)["description"]


def numbers(state: str) -> str:
    """
    The part of a state that a run's results depend on: all but positions,
    descriptions and charts. Links to charts stay, because a run records only
    what is linked to one.
    """
    data = json.loads(state)
    del data["description"]
    data["elements"] = [
        {key: value for key, value in element.items()
         if key not in ("position", "description")}
        for element in data["elements"] if element["type"] != "TimeHistoryResult"
    ]
    return json.dumps(data)
