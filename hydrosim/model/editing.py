"""
Changes to a model. Everything that edits a ModelGraph on the user's behalf
belongs here, so that the rules are the same wherever the change comes from.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import keyword
import re

from hydrosim.engine.parser import _RESERVED
from hydrosim.model.graph import ModelGraph

_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class EditError(ValueError):
    """A change that was refused. Its text can be shown to the user."""


def name_problem(graph: ModelGraph, name: str, element_id: str | None = None) -> str:
    """
    Why `name` cannot be given to an element, or "" if it can.
    element_id is the element being renamed, or None for a new one.
    """
    if element_id is not None and name == graph.get_element(element_id).name:
        return ""
    if not name.strip():
        return "Name is required"
    if not _NAME_RE.fullmatch(name):
        return ("Name must start with a letter/underscore and contain only "
                "letters, digits, underscores")
    if keyword.iskeyword(name) or name in _RESERVED:
        return f"Name '{name}' has its own meaning in formulas and cannot be used"
    existing = graph.get_element_by_name(name)
    if existing is not None and existing.id != element_id:
        return f"Name '{name}' is already used by another element"
    return ""


def rename(graph: ModelGraph, element_id: str, new_name: str) -> None:
    """Rename an element. Raises EditError, and changes nothing, for a bad name."""
    problem = name_problem(graph, new_name, element_id)
    if problem:
        raise EditError(problem)
    graph.rename_element(element_id, new_name)
