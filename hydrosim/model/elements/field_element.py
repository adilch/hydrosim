"""FieldElement — the base of elements that describe their values as a list of fields."""
from __future__ import annotations

from collections.abc import Mapping

from hydrosim.model.base import (
    ERR_INVALID_PARAMETER,
    ElementBase,
    ElementCategory,
    ValidationError,
)
from hydrosim.model.fields import Field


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
    OUTLETS:  str | None = None     # key of a table whose first column names outputs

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

    # ── To be overridden ──────────────────────────────────────────────────────

    def check(self) -> list[str]:
        """
        What is wrong with the values taken together, as sentences without the name
        of the element. Called only when each value is allowed by its field.
        """
        return []

    def summary(self) -> str:
        """One short line for the canvas, such as "2 days"."""
        return ""

    # ── ElementBase interface ─────────────────────────────────────────────────

    @property
    def category(self) -> ElementCategory:
        return self.CATEGORY

    def validate(self) -> list[ValidationError]:
        problems = [f.problem(getattr(self, f.key)) for f in self.FIELDS if self.applies(f)]
        problems = [p for p in problems if p] or self.check()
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

    def _rebuild_ports(self) -> None:
        self._input_ports.clear()
        self._output_ports.clear()
        self._define_ports()
