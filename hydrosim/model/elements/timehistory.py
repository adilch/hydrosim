"""TimeHistoryResult element — collects time histories for display as hydrographs."""
from __future__ import annotations

from hydrosim.model.base import (
    ElementCategory,
    ERR_INVALID_PARAMETER,
    SimState,
    ValidationError,
)
from hydrosim.model.elements.plain_element import PlainElement
from hydrosim.model.fields import Field, number_text


class TimeHistoryResult(PlainElement):
    """
    Terminal/sink element. Collects connected outputs during simulation.
    compute() is a no-op — the ResultsStore handles data recording.
    """

    GROWING_INPUT = ("series_", 8)

    FIELDS = (
        Field("title", "Chart title", "text", ""),
        Field("y_axis_label", "Y-axis label", "text", ""),
        Field("y_axis_units", "Y-axis units", "text", "-"),
        Field("show_grid", "Show grid lines", "yes_no", True),
        Field("y_min", "Y-axis minimum", "number", None, optional=True, empty="Automatic"),
        Field("y_max", "Y-axis maximum", "number", None, optional=True, empty="Automatic"),
    )

    def __init__(
        self,
        name:         str,
        title:        str        = "",
        y_axis_label: str        = "",
        y_axis_units: str        = "-",
        show_grid:    bool       = True,
        y_min:        float | None = None,
        y_max:        float | None = None,
        description:  str        = "",
        element_id:   str | None = None,
        position:     tuple[float, float] = (0.0, 0.0),
    ):
        self.title        = title
        self.y_axis_label = y_axis_label
        self.y_axis_units = y_axis_units
        self.show_grid    = show_grid
        self.y_min        = y_min
        self.y_max        = y_max
        super().__init__(name=name, description=description,
                         element_id=element_id, position=position)

    # ── ElementBase interface ─────────────────────────────────────────────────

    @property
    def category(self) -> ElementCategory:
        return ElementCategory.RESULT

    def _define_ports(self) -> None:
        self._add_input_port("series_1", "-", "Time series to display", required=True)

    def validate(self) -> list[ValidationError]:
        errors = []
        if self.y_min is not None and self.y_max is not None:
            if self.y_min >= self.y_max:
                errors.append(ValidationError(
                    code=ERR_INVALID_PARAMETER,
                    element_id=self.id,
                    message=(
                        f"'{self.name}': Y-axis minimum ({number_text(self.y_min)}) must be "
                        f"less than maximum ({number_text(self.y_max)})"
                    ),
                ))
        return errors

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        """No-op — data recording is handled by ResultsStore."""

    def to_dict(self) -> dict:
        return {
            "id":          self.id,
            "type":        "TimeHistoryResult",
            "name":        self.name,
            "description": self.description,
            "position":    list(self.position),
            "parameters": {
                "title":        self.title,
                "y_axis_label": self.y_axis_label,
                "y_axis_units": self.y_axis_units,
                "show_grid":    self.show_grid,
                "y_min":        self.y_min,
                "y_max":        self.y_max,
            },
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TimeHistoryResult":
        p = data["parameters"]
        return cls(
            name=data["name"],
            title=p.get("title", ""),
            y_axis_label=p.get("y_axis_label", ""),
            y_axis_units=p.get("y_axis_units", "-"),
            show_grid=p.get("show_grid", True),
            y_min=p.get("y_min"),
            y_max=p.get("y_max"),
            description=data.get("description", ""),
            element_id=data.get("id"),
            position=tuple(data.get("position", [0.0, 0.0])),
        )
