"""
What is wrong with a model, in plain words, for a list that people read. ModelValidator finds
it; here it is only sorted. Zero PyQt6 dependencies.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum

from hydrosim.model.base import WARN_MISSING_DESCRIPTION, WARN_NOTHING_TO_SHOW, WARN_RUN_ONCE, SimulationSettings
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import WARN_ISOLATED_ELEMENT, LeftOutWarning, ModelValidator, without_name


class Level(IntEnum):
    NOTE    = 0     # nothing is wrong, but the user may want to know it
    WARNING = 1     # the model runs, perhaps not as it was meant
    ERROR   = 2     # the model cannot run


@dataclass(frozen=True)
class Problem:
    level:      Level
    text:       str                 # what is wrong. Without a full stop at the end, as the advice
    advice:     str = ""            # what to do
    element_id: str | None = None   # where
    also:       tuple[Problem, ...] = ()    # each fault of an element that is left out, which `text` names together


_NOTES = {WARN_ISOLATED_ELEMENT, WARN_MISSING_DESCRIPTION, WARN_NOTHING_TO_SHOW, WARN_RUN_ONCE}


def problems_of(graph: ModelGraph, settings: SimulationSettings) -> list[Problem]:
    """
    All that is wrong with a model and its run settings: errors first, then in the order of the
    elements, and what belongs to no element last. A model without elements has no problems.
    """
    if not graph.element_count:
        return []
    validator = ModelValidator(graph)
    found = [(Level.ERROR, error) for error in validator.check_steps(settings) + validator.validate_all(settings)]
    found += [(Level.NOTE if warning.code in _NOTES else Level.WARNING, warning)
              for warning in validator.get_warnings(settings)]
    problems = [Problem(level, it.message, it.suggestion, it.element_id,
                        _faults_of(it, graph) if isinstance(it, LeftOutWarning) else ()) for level, it in found]
    place = {element_id: n for n, element_id in enumerate(graph.elements)}
    return sorted(problems, key=lambda p: (-p.level, place.get(p.element_id, len(place))))


def _faults_of(warning: LeftOutWarning, graph: ModelGraph) -> tuple[Problem, ...]:
    """They are warnings, as they stop no run while the element is left out."""
    name = graph.get_element(warning.element_id).name
    return tuple(Problem(Level.WARNING, without_name(fault.message, name), fault.suggestion, warning.element_id)
                 for fault in warning.faults)


def counted(problems: Iterable[Problem]) -> int:
    """How many there are, without the notes."""
    return sum(problem.level > Level.NOTE for problem in problems)


def element_named_in(graph: ModelGraph, line: str) -> str | None:
    """
    The id of the element that a line of a run is about: the one whose name is the first thing in
    single quotes there. A name can have such a quote in it, so of several that fit the longest is
    meant. None if there is none, or if two elements have the name.
    """
    quote = line.find("'")
    if quote < 0:
        return None
    fitting = [element for element in graph.elements.values() if line.startswith(f"{element.name}'", quote + 1)]
    longest = max((len(element.name) for element in fitting), default=0)
    named   = [element.id for element in fitting if len(element.name) == longest]
    return named[0] if len(named) == 1 else None
