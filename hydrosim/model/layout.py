"""
Where the elements of a model stand on the canvas if they are put into columns by the direction
of their links. Zero PyQt6 dependencies: the window says how large the cards are.
"""
from __future__ import annotations

from collections.abc import Mapping
from math import ceil

from hydrosim.model.base import ElementCategory
from hydrosim.model.graph import ModelGraph

# Distances on the canvas, in pixels at 100 %. They stand here as the places are worked out here,
# without the window. The look takes the grid from here, see GRID_SPACING in theme.py
GRID            = 20
BETWEEN_COLUMNS = 80    # both are whole steps of the grid
BETWEEN_CARDS   = 20


def tidy(graph: ModelGraph, sizes: Mapping[str, tuple[float, float]]) -> dict[str, tuple[float, float]]:
    """
    A place for every element, given the width and height of its card. Each stands one column right
    of the last of its sources, and the charts in a column of their own at the right end. The upper
    left corner of the whole stays where it is. All places are on the grid, and no two cards touch.
    The graph is not changed.
    """
    elements = graph.elements
    if not elements:
        return {}
    added = {element_id: n for n, element_id in enumerate(elements)}
    # Each pair of elements once, in an order that does not depend on ids or on when a link was made
    linked = sorted({(link.from_element_id, link.to_element_id) for link in graph.connections.values()
                     if link.from_element_id != link.to_element_id},
                    key=lambda ends: (added[ends[0]], added[ends[1]]))
    sources: dict[str, list[str]] = {element_id: [] for element_id in elements}
    for source, target in linked:
        sources[target].append(source)
    with_links = {element_id for ends in linked for element_id in ends}

    middles: dict[str, float] = {}      # of the cards that have their place, from the top of the whole

    def rank(element_id: str) -> tuple:
        """What decides the order in a column, the first of these before the next."""
        placed = [middles[source] for source in sources[element_id] if source in middles]
        return (not placed, sum(placed) / len(placed) if placed else 0.0, element_id not in with_links,
                elements[element_id].position[1], added[element_id])

    columns = _columns(graph, linked)
    room    = {element_id: _up_to_grid(sizes[element_id][1]) + BETWEEN_CARDS for element_id in elements}
    heights = [sum(room[element_id] for element_id in column) - BETWEEN_CARDS for column in columns]
    highest = max(heights)
    left    = _on_grid(min(element.position[0] for element in elements.values()))
    top     = _on_grid(min(element.position[1] for element in elements.values()))
    places  = {}
    for column, height in zip(columns, heights):
        down = _on_grid((highest - height) / 2)
        for element_id in sorted(column, key=rank):
            places[element_id]  = (float(left), float(top + down))
            middles[element_id] = down + sizes[element_id][1] / 2
            down += room[element_id]
        left += _up_to_grid(max(sizes[element_id][0] for element_id in column)) + BETWEEN_COLUMNS
    return places


def all_in_one_place(graph: ModelGraph) -> bool:
    """Whether there are at least two elements, and all of them less than a pixel apart."""
    if graph.element_count < 2:
        return False
    along = zip(*(element.position for element in graph.elements.values()))
    return all(max(values) - min(values) < 1 for values in along)


def _columns(graph: ModelGraph, linked: list[tuple[str, str]]) -> list[list[str]]:
    """The elements of each column from left to right, given which ones are linked."""
    charts:  list[str] = []
    targets: dict[str, list[str]] = {}
    for element in graph.elements.values():
        if element.category is ElementCategory.RESULT:
            charts.append(element.id)
        else:
            targets[element.id] = []
    for source, target in linked:
        if source in targets and target in targets:
            targets[source].append(target)
    order, targets = _without_loops(targets)
    number = dict.fromkeys(order, 0)
    for source in order:
        for target in targets[source]:
            number[target] = max(number[target], number[source] + 1)
    columns: list[list[str]] = [[] for _ in range(max(number.values(), default=-1) + 1)]
    for element_id, n in number.items():
        columns[n].append(element_id)
    return [*columns, charts] if charts else columns


def _without_loops(targets: Mapping[str, list[str]]) -> tuple[list[str], dict[str, list[str]]]:
    """
    The same links without those that close a loop, and the elements in an order in which each comes
    before its targets. The links are walked from one element after the other: one that leads back to
    an element on the present way closes a loop.
    """
    kept: dict[str, list[str]] = {}         # with an entry for each element that was reached
    done: list[str] = []
    for start in targets:
        if start in kept:
            continue
        kept[start] = []
        way = {start: iter(targets[start])}         # to the present element, each with the links that are left
        while way:
            element_id, further = next(reversed(way.items()))
            target = next(further, None)
            if target is None:
                done.append(element_id)
                del way[element_id]
            elif target not in way:
                kept[element_id].append(target)
                if target not in kept:
                    kept[target] = []
                    way[target]  = iter(targets[target])
    return done[::-1], kept


def _on_grid(value: float) -> int:
    return round(value / GRID) * GRID


def _up_to_grid(size: float) -> int:
    return ceil(size / GRID) * GRID
