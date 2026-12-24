"""FieldElement — the base of elements that describe their values as a list of fields."""
from __future__ import annotations

import copy
from collections.abc import Iterator, Mapping

from hydrosim.engine.parser import spelling_problem
from hydrosim.model.base import (
    ERR_INVALID_PARAMETER,
    ElementBase,
    ElementCategory,
    RunInfo,
    SimulationSettings,
    ValidationError,
)
from hydrosim.model.fields import Field

DEMAND = "_demand"      # the end of the name of an input that belongs to an outlet


class FieldElement(ElementBase):
    """
    An element whose values are listed in FIELDS. Each is an attribute of the
    element. Setting, checking, saving and loading them is done here; an element
    adds its ports, compute(), and where needed check() and summary().

    An element can hold a wrong value: from a damaged file, while it is being typed,
    and for as long as its field does not apply. So _define_ports() and summary()
    must not fail for any value. check(), check_run() and the run itself can rely on
    the values of the fields that apply, and must not use the others.
    """

    FIELDS:   tuple[Field, ...] = ()
    CATEGORY: ElementCategory
    # Key of a table whose first column names outputs. It has to apply always. An outlet
    # "Town" is the output of that name, and "Town_demand" the input for what it needs,
    # if the element has such inputs.
    OUTLETS:  str | None = None

    def __init__(
        self,
        name:        str,
        description: str = "",
        element_id:  str | None = None,
        position:    tuple[float, float] = (0.0, 0.0),
        **parameters,
    ):
        self._set_fields({f.key: f.default for f in self.FIELDS} | parameters)
        super().__init__(name=name, description=description,
                         element_id=element_id, position=position)

    # ── Values ────────────────────────────────────────────────────────────────

    def parameters(self) -> dict:
        """All values by key. A copy: changing it does not change the element."""
        return {f.key: f.stored(getattr(self, f.key)) for f in self.FIELDS}

    def set_parameters(self, values: Mapping) -> None:
        """
        Replace the values given, and make the ports anew, since they may depend on
        them. Raises TypeError, and changes nothing, for a key that is not a field.
        """
        self._set_fields(values)
        self._rebuild_ports()

    def applies(self, field: Field) -> bool:
        """False for a field that has no meaning with the present values of the others."""
        if field.when is None:
            return True
        key, values = field.when
        return getattr(self, key) in values

    def outlet_names(self) -> list[str]:
        """
        The names in the table of outlets, from the top. A damaged table can hold
        anything, so whatever is no name is left out.
        """
        table = getattr(self, self.OUTLETS) if self.OUTLETS else []
        rows  = table if isinstance(table, list) else []
        return [row[0] for row in rows
                if isinstance(row, list) and row and isinstance(row[0], str) and row[0]]

    # ── Formulas ──────────────────────────────────────────────────────────────

    def formulas(self) -> list[str]:
        """From the top, and in a table by rows. What is no text in a damaged file is left out."""
        return [text for _, text in self.formulas_by_place()]

    def formulas_by_place(self) -> list[tuple[str, str]]:
        """The same, each with its place in words: ("Cases, row 1, If", "Dam < 20")."""
        return [(place, holder[key]) for place, holder, key in self._formula_places()]

    def set_formulas(self, texts: list[str]) -> None:
        for (_, holder, key), text in list(zip(self._formula_places(), texts, strict=True)):
            holder[key] = text
        self._rebuild_ports()

    # ── To be overridden ──────────────────────────────────────────────────────

    def present_fields(self) -> tuple[Field, ...]:
        """
        FIELDS as people read them with the present values. The columns of a table can
        have another label or help than in FIELDS, such as "Amount" for "Share".
        """
        return self.FIELDS

    def check(self) -> list[str]:
        """
        What is wrong with the values taken together, as sentences without the name
        of the element. Called only when the value of each field that applies is allowed.
        The values of the others were not checked, and can be anything.
        """
        return []

    def summary(self) -> str:
        """One short line for the canvas, such as "2 days"."""
        return ""

    # ── For the elements ──────────────────────────────────────────────────────

    def calendar_problems(self, settings: SimulationSettings, last_day: float) -> list[ValidationError]:
        """
        For check_run() of an element that needs the date of each day up to this one: a run
        must not need a date that the calendar does not have.
        """
        try:
            RunInfo(settings, {}).date_at(last_day)
        except OverflowError:
            return [ValidationError(
                code=ERR_INVALID_PARAMETER,
                element_id=self.id,
                message=f"'{self.name}': The run goes on after the year 9999, where the calendar ends",
                suggestion="Use an earlier start date or end time",
            )]
        return []

    # ── ElementBase interface ─────────────────────────────────────────────────

    @property
    def category(self) -> ElementCategory:
        return self.CATEGORY

    def is_stock(self) -> bool:
        """An element with a level is a stock. Else its level would not end a loop."""
        return bool(self.LEVEL_PORTS)

    def validate(self) -> list[ValidationError]:
        problems = [f.problem(getattr(self, f.key))
                    for f in self.present_fields() if self.applies(f)]
        problems = [p for p in problems if p] or self._outlet_problems() or self.check()
        return [
            ValidationError(
                code=ERR_INVALID_PARAMETER,
                element_id=self.id,
                message=f"'{self.name}': {problem}",
            )
            for problem in problems
        ]

    def to_dict(self) -> dict:
        return {
            "id":          self.id,
            "type":        type(self).__name__,
            "name":        self.name,
            "description": self.description,
            "position":    list(self.position),
            "parameters":  self.parameters(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FieldElement":
        """Missing parameters get their default, and unknown ones are ignored."""
        given = data.get("parameters", {})
        if not isinstance(given, Mapping):
            raise ValueError("its parameters cannot be read")
        return cls(
            name=data["name"],
            description=data.get("description", ""),
            element_id=data.get("id"),
            position=tuple(data.get("position", [0.0, 0.0])),
            **{f.key: given[f.key] for f in cls.FIELDS if f.key in given},
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _set_fields(self, values: Mapping) -> None:
        fields = {f.key: f for f in self.FIELDS}
        for key in values:
            if key not in fields:
                raise TypeError(f"{type(self).__name__} has no parameter {key!r}")
        for key, value in values.items():
            setattr(self, key, fields[key].stored(value))

    def _formula_places(self) -> Iterator[tuple[str, dict | list, str | int]]:
        """For each formula its place in words, and what holds its text under which key."""
        for field in self.FIELDS:
            value = getattr(self, field.key)
            if field.kind == "formula" and isinstance(value, str):
                yield field.label, vars(self), field.key
            elif field.kind == "table" and isinstance(value, list):
                for n, row in enumerate(value):
                    cells = row if isinstance(row, list) else []
                    for c, (column, cell) in enumerate(zip(field.columns, cells)):
                        if column.kind == "formula" and isinstance(cell, str):
                            yield f"{field.row_name(n)}, {column.label}", row, c

    def _rebuild_ports(self) -> None:
        count = len(self.growing_inputs())
        self._input_ports.clear()
        self._output_ports.clear()
        self._define_ports()
        if count:
            self.set_input_count(count)

    def _outlet_problems(self) -> list[str]:
        """The first thing wrong with the names of the outlets, if there is one."""
        if self.OUTLETS is None:
            return []
        label = next(f.label for f in self.FIELDS if f.key == self.OUTLETS)
        ports = self._ports_beside_the_outlets()
        rows: dict[str, int] = {}
        for n, (name, *_) in enumerate(getattr(self, self.OUTLETS), 1):
            # Formulas find an output in any spelling of its case
            key = name.lower()
            if key in ports:
                clash = "Name is already used for another input or output"
            elif key.endswith(DEMAND):
                clash = f"Name must not end in {DEMAND}"
            elif key in rows:
                clash = f"Name is already used in row {rows[key]}, even if capital letters differ"
            else:
                clash = ""
            problem = spelling_problem(name) or clash
            if problem:
                shown = f" ({name})" if name.strip() else ""
                return [f"{label}, row {n}{shown}: {problem}"]
            rows[key] = n
        return []

    def _ports_beside_the_outlets(self) -> set[str]:
        """The names, in small letters, of the inputs and outputs that are there without outlets."""
        bare = copy.copy(self)
        setattr(bare, self.OUTLETS, [])
        bare._input_ports, bare._output_ports = {}, {}
        bare._define_ports()
        names = (*bare._input_ports, *bare._output_ports, *self._possible_growing_inputs())
        return {name.lower() for name in names}
