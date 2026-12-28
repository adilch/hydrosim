"""PlainElement — the base of the older elements, which keep their values as plain attributes."""
from __future__ import annotations

import math
from collections.abc import Mapping
from enum import Enum

from hydrosim.model.base import ElementBase
from hydrosim.model.fields import Field, is_finite, is_same

_FLOATS = frozenset({float})


class PlainElement(ElementBase):
    """
    An element that has its own constructor, checks and form in a file, and lists its values
    in FIELDS as well. They can be read and set in the same way as those of a FieldElement,
    and a form can show them. What they are checked for is in editing.parameters_problem().

    An element can hold a wrong value while it is being typed, so _define_ports() must not
    fail for any value.
    """

    FIELDS:  tuple[Field, ...] = ()
    OUTLETS: str | None = None
    ENUMS:   dict[str, type[Enum]] = {}     # the values that are kept as an Enum, by key

    # ── Values ────────────────────────────────────────────────────────────────

    def parameters(self) -> dict:
        """All values by key, an Enum as its value. A copy: changing it does not change the element."""
        return {f.key: self.parameter(f) for f in self.FIELDS}

    def parameter(self, field: Field) -> object:
        """The value of one field, as in parameters()."""
        return _whole_rows(field, self._given(field, getattr(self, field.key)))

    def set_parameters(self, values: Mapping) -> None:
        """
        Replace the values given, make the ports anew, since they repeat the units, and forget
        what was prepared for a run. A value that is the present one is left as it was written
        in the file. Raises TypeError, and changes nothing, for a key that is not a field.
        """
        fields = {f.key: f for f in self.FIELDS}
        for key in values:
            if key not in fields:
                raise TypeError(f"{type(self).__name__} has no parameter {key!r}")
        present = {key: self.parameter(fields[key]) for key in values}      # and no copy of a long table that stays
        for key, value in values.items():
            if not is_same(self._given(fields[key], value), present[key]):
                setattr(self, key, self._kept(fields[key], value))
        self._forget_run()
        self._rebuild_ports()

    def new_values(self, before: PlainElement) -> list[tuple[Field, object]]:
        """The fields whose value is not the one of the same element before, each with its value."""
        return [(f, self._given(f, getattr(self, f.key))) for f in self.FIELDS
                if not is_same(getattr(self, f.key), getattr(before, f.key))]

    def applies(self, field: Field) -> bool:
        """Every value has a meaning with any values of the others."""
        return True

    def present_fields(self) -> tuple[Field, ...]:
        return self.FIELDS

    def formulas_by_place(self) -> list[tuple[str, str]]:
        """The formulas, each with its place in words: ("Formula", "Rain * 2")."""
        return [(f.label, getattr(self, f.key)) for f in self.FIELDS if f.kind == "formula"]

    # ── To be overridden ──────────────────────────────────────────────────────

    def _forget_run(self) -> None:
        """Forget what was prepared for a run with the values before."""

    def table_problem(self, key: str, rows: list) -> str:
        """
        What is wrong with these rows as the table of the field `key`, whatever the other values
        are, or "". It is asked only for rows in which every cell is of the kind of its column.
        """
        return ""

    # ── Private helpers ───────────────────────────────────────────────────────

    def _given(self, field: Field, value: object) -> object:
        """A value as a form has it: an Enum as its value, and a cell that was left out as None."""
        value = value.value if isinstance(value, Enum) else field.stored(value)
        if field.kind != "table" or not isinstance(value, list):
            return value
        # A long table is gone through many times for one change, so rows that are right stay as they are
        count = len(field.columns)
        return [row if isinstance(row, list) and len(row) >= count else _with_optional_cells(field, row)
                for row in value]

    def _kept(self, field: Field, value: object) -> object:
        """
        A value as the attribute has it: an Enum, if it is one of its values, and rows without
        the optional cells at their end that are empty.
        """
        if field.key in self.ENUMS:
            try:
                return self.ENUMS[field.key](value)
            except ValueError:
                return value
        value = field.stored(value)
        if field.kind == "table" and isinstance(value, list):
            is_whole = not field.columns[-1].optional
            return [row if is_whole and isinstance(row, list) and _FLOATS.issuperset(map(type, row))
                    else _kept_row(field, row) for row in value]
        return value


def _with_optional_cells(field: Field, row: object) -> object:
    """A row with None for the optional cells that it does not have."""
    if not isinstance(row, (list, tuple)):
        return row
    missing = field.columns[len(row):]
    return [*row, *(None for _ in missing)] if all(c.optional for c in missing) else list(row)


def _kept_row(field: Field, row: object) -> object:
    """
    A row without the optional cells at its end that are empty. A whole number with hundreds of
    digits, with which nothing can be calculated, becomes inf, and is refused as no number.
    """
    if not isinstance(row, (list, tuple)):
        return row
    cells = [math.inf if isinstance(cell, int) and not is_finite(cell) else cell for cell in row]
    if len(cells) == len(field.columns):
        for column in reversed(field.columns):
            if not column.optional or cells[-1] is not None:
                break
            cells.pop()
    return cells


def _whole_rows(field: Field, value: object) -> object:
    """
    A table that _given() has made, with a cell for every column. A file can have rows with more or
    fewer, and nan for an optional number that was missing.
    """
    if field.kind != "table" or not isinstance(value, list):
        return value
    count = len(field.columns)
    rows  = [[*row, *[None] * count][:count] if isinstance(row, list) and len(row) != count else row for row in value]
    for c in (c for c, column in enumerate(field.columns) if column.optional):
        for row in rows:
            if isinstance(row, list) and isinstance(row[c], float) and math.isnan(row[c]):
                row[c] = None
    return rows
