"""What the search finds: elements of the model, commands, kinds of elements, examples and recent files."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from hydrosim.gui import catalogue, examples
from hydrosim.gui.add_box import matching
from hydrosim.gui.commands import Command
from hydrosim.gui.ribbon import Group
from hydrosim.model.base import ElementBase
from hydrosim.model.graph import ModelGraph


@dataclass(frozen=True)
class Found:
    """One thing that was found."""
    kind:   str         # "element", "command", "add", "example" or "recent"
    text:   str
    note:   str         # what it is or where it stands, in a word or two
    target: object      # the id of the element, the Command, the type name, the name of the example or the Path
    off:    str = ""    # what to say instead of the note while it cannot be chosen, else empty
    type_name: str = "" # of an element, for its icon


def commands_of(tabs: Mapping[str, Sequence[Group]], find: Command) -> list[tuple[Command, str]]:
    """
    The commands that can be found, each with the first tab that has it. The search itself is none
    of them, nor is a command that only opens a list. The buttons of the elements are no commands.
    """
    first: dict[Command, str] = {}
    for tab, groups in tabs.items():
        for item in (item for group in groups for item in group.items):
            if isinstance(item, Command) and item is not find and (item.menu() is None or item.isCheckable()):
                first.setdefault(item, tab)
    return list(first.items())


def found(text: str, graph: ModelGraph, commands: Sequence[tuple[Command, str]], recent: Sequence[Path]) -> list[Found]:
    """
    All that has this text in its name or word, in any case and without the spaces around it. A
    command is also found by what its tooltip says, and a kind of element as in the add box. Each
    command comes with the name of its tab.
    """
    wanted = text.strip().casefold()

    def has(words: str) -> bool:
        return wanted in words.casefold()

    kinds = matching(text)
    kinds += [entry for entry in catalogue.ENTRIES if entry not in kinds and has(_adding(entry))]
    parts = (
        [_element(element_id, element) for element_id, element in graph.elements.items() if has(element.name)],
        [Found("command", command.text(), tab, command, _why_off(command, tab))
         for command, tab in commands if has(command.text()) or has(command.tip)],
        [Found("add", _adding(entry), "Build", entry.type_name) for entry in kinds],
        [Found("example", name, "Example", name) for name in examples.EXAMPLES if has(name)],
        [Found("recent", path.name, "Recent", path) for path in recent if has(path.name)],
    )
    return [row for part in parts
            for row in sorted(part, key=lambda row: not row.text.casefold().startswith(wanted))]


def _element(element_id: str, element: ElementBase) -> Found:
    kind = catalogue.entry(type(element).__name__)
    return Found("element", element.name, kind.label, element_id, type_name=kind.type_name)


def _adding(entry: catalogue.Entry) -> str:
    return f"Add {entry.label}"


def _why_off(command: Command, tab: str) -> str:
    """Without a reason the name of the tab stays, but the command cannot be chosen all the same."""
    return "" if command.isEnabled() else command.why_off or tab
