"""
ModelSerialiser — converts between ModelGraph objects and .hydrosim JSON files.
Uses Pydantic v2 for schema validation on load.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import uuid
from collections.abc import Collection
from datetime import datetime, date, timezone
from numbers import Real
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from hydrosim.model.base import (
    HIGHEST_SEED,
    MOST_RUNS,
    Connection,
    ModelFileError,
    SimulationSettings,
    VersionMismatchError,
)
from hydrosim.model.elements import ELEMENT_TYPES
from hydrosim.model.elements.field_element import FieldElement

CURRENT_FORMAT_VERSION = "2"
# What can be in a file of version 1. Without anything else a file is still saved as one, so
# that earlier versions of HydroSim can open it
_IN_VERSION_1 = {"Constant", "TimeSeries", "WaterStore", "Reservoir", "Expression", "TimeHistoryResult"}
HYDROSIM_VERSION       = "1.0"


# ── Pydantic schemas (validate on load) ───────────────────────────────────────

class ConnectionSchema(BaseModel):
    id:              str
    from_element_id: str
    from_port_name:  str
    to_element_id:   str
    to_port_name:    str


class SimSettingsSchema(BaseModel):
    start_time: float
    end_time:   float
    dt:         float
    time_mode:  Literal["elapsed", "calendar"]
    start_date: Any = None         # ISO date string or null. See _start_date()
    runs:       int = Field(1, ge=1, le=MOST_RUNS)      # from version 2 on, as the seed
    seed:       int = Field(1, ge=0, le=HIGHEST_SEED)

    @field_validator("dt")
    @classmethod
    def dt_must_be_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("must be above 0")
        return v

    @field_validator("end_time")
    @classmethod
    def end_must_be_after_start(cls, v: float) -> float:
        # Can't cross-validate with start_time in a field_validator in Pydantic v2
        # — just ensure it's finite
        if not math.isfinite(v):
            raise ValueError("must be a number")
        return v


class CanvasStateSchema(BaseModel):
    zoom:  float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0


class HydroSimFileSchema(BaseModel):
    hydrosim_version:    str
    file_format_version: str
    metadata:            dict
    simulation_settings: SimSettingsSchema
    elements:            list[dict]       # validated individually by element class
    connections:         list[ConnectionSchema]
    canvas_state:        CanvasStateSchema | None = None


# ── What is wrong with a file, in plain words ─────────────────────────────────

_NO_MODEL = "This is not a HydroSim model, or the file is damaged"

# By the error of Pydantic. Any other one has the wrong form
_REASONS = {
    "string_type": "must be text",
    "float_type": "must be a number",
    "float_parsing": "must be a number",
    "int_type": "must be a whole number",
    "int_parsing": "must be a whole number",
    "int_from_float": "must be a whole number",
    "finite_number": "must be a whole number",
    "greater_than_equal": "must be {ge} or more",
    "less_than_equal": "must be {le} or less",
    "literal_error": "must be {expected}",
    "value_error": "{error}",
    "list_type": "must be a list",
}


def _in_the_file(value) -> str:
    """A value as it stands in the file."""
    return json.dumps(value, default=str, ensure_ascii=False)


def _what_is_wrong(error: ValidationError) -> str:
    """The first problem: '"dt" in "simulation_settings" must be a number, not "abc"'."""
    first = error.errors()[0]
    place = ""
    for step in first["loc"]:
        if isinstance(step, int):
            place = f"number {step + 1} of {place}"
        else:
            place = f'"{step}" in {place}' if place else f'"{step}"'
    if first["type"] == "missing":
        return f"{place} is missing"
    reason = _REASONS.get(first["type"])
    if reason is None:
        return f"{place} has the wrong form"
    reason = reason.format(**first.get("ctx", {})).replace("'", '"')     # quotes as in the file
    is_short = not isinstance(first["input"], (dict, list))
    return f"{place} {reason}" + (f", not {_in_the_file(first['input'])}" if is_short else "")


# ── The start date in a file ──────────────────────────────────────────────────

def _start_date(stored, time_mode: str, repairs: list[str] | None) -> date | None:
    """The start date, also if it has a time. If there is none to read, repairs says so."""
    problem = ""
    if stored is None or stored == "":
        if time_mode == "calendar":
            problem = "The model runs with calendar dates, but its start date is missing."
    else:
        try:
            return datetime.fromisoformat(stored).date()
        except (TypeError, ValueError):
            problem = f"The start date {_in_the_file(stored)} cannot be read."
    if problem and repairs is not None:
        repairs.append(f"{problem} The run takes 1 January of a year with 365 days instead. "
                       "Set the date in Simulation > Simulation Settings.")
    return None


# ── Checks of the elements in a file ──────────────────────────────────────────

# The title and the label of a chart, which are read as they are
_TEXTS_OF_A_CHART = ("title", "y_axis_label")


def _without_wrong_texts(element: dict) -> dict:
    """
    An element of a file whose units, title and label are text. Units that are something else,
    such as "units": null, become "-" for no units. The usual ones would be a guess: a store that
    was in ML would be shown in m3. A title or label of a chart is left out, as if it was missing.
    """
    parameters = element.get("parameters")
    if not isinstance(parameters, dict):
        return element
    right = dict(parameters)
    for key, value in parameters.items():
        if isinstance(value, str):
            continue
        if key.endswith("units"):
            right[key] = "-"
        elif key in _TEXTS_OF_A_CHART and element.get("type") == "TimeHistoryResult":
            del right[key]
    return {**element, "parameters": right}


# The attributes that hold a number, of the elements that are not a FieldElement
_NUMBERS = {
    "Constant":          ("value",),
    "WaterStore":        ("initial_storage", "lower_bound", "upper_bound"),
    "Reservoir":         ("initial_volume", "min_volume", "max_volume"),
    "TimeHistoryResult": ("y_min", "y_max"),
}
_NONE_ALLOWED = {"upper_bound", "max_volume", "y_min", "y_max"}   # no limit


class _WrongValue(ValueError):
    """The reason in plain words, to follow the name of the element."""


def _must_be(what: str, value, kind: str) -> _WrongValue:
    return _WrongValue(f"{what} must be {kind}, not {_in_the_file(value)}")


def _read_element(data: dict, number: int, ids: Collection[str]):
    """
    An element of a file, given its place in the list and the ids of those before it.
    Raises ModelFileError with a reason in plain words.
    """
    name, type_name = data.get("name"), data.get("type")
    shown = f"'{name}'" if isinstance(name, str) else f"number {number}"
    if isinstance(type_name, str) and type_name not in ELEMENT_TYPES:
        raise ModelFileError(
            f"The element {shown} has the type '{type_name}', which this version of HydroSim "
            "does not know. The file may come from a newer version.")
    try:
        if not isinstance(type_name, str):
            raise _must_be("its type", type_name, "text")
        if not isinstance(data.get("position", []), (list, tuple)):
            raise _must_be("its position", data["position"], "two numbers")
        element = ELEMENT_TYPES[type_name].from_dict(_without_wrong_texts(data))
        _check_values(element)
        if element.id in ids:
            raise _WrongValue("another element has the same id")
        return element
    except _WrongValue as exc:
        reason, cause = str(exc), exc
    except KeyError as exc:
        reason, cause = f'"{exc.args[0]}" is missing', exc
    except Exception as exc:    # what the elements say is for a programmer
        reason, cause = "its parameters cannot be read", exc
    raise ModelFileError(f"Could not load element {shown}: {reason}") from cause


def _check_values(element) -> None:
    """
    Raise _WrongValue if an element from a file holds something of the wrong kind.
    The elements themselves take any value, and would fail only when they are drawn
    or run. A value of the right kind that cannot be run, such as a NaN, is left to
    the model check.
    """
    for attribute in ("name", "id"):
        value = getattr(element, attribute)
        if not isinstance(value, str):
            raise _must_be(f"its {attribute}", value, "text")

    # More than two have always been accepted, though only two are used
    x_y = element.position[:2]
    if len(x_y) < 2 or not all(isinstance(v, Real) and math.isfinite(v) for v in x_y):
        raise _must_be("its position", element.position, "two numbers")
    element.position = x_y

    type_name = type(element).__name__
    for attribute in _NUMBERS.get(type_name, ()):
        value = getattr(element, attribute)
        if not isinstance(value, Real) and not (value is None and attribute in _NONE_ALLOWED):
            raise _must_be(f"its {attribute.replace('_', ' ')}", value, "a number")

    if type_name == "TimeSeries":
        for n, row in enumerate(element.data, 1):
            if len(row) < 2 or not all(isinstance(v, Real) for v in row[:2]):
                raise _must_be(f"row {n} of its data", row, "a time and a value")

    if isinstance(element, FieldElement):
        if not isinstance(element.description, str):
            raise _must_be("its description", element.description, "text")
        # Only the fields that validate() checks as well: what passes there must open
        # again, because run, save and undo all restore the model
        for field in filter(element.applies, element.present_fields()):
            problem = field.wrong_kind(getattr(element, field.key))
            if problem:
                raise _WrongValue(problem)


def _has_both_ends(graph, conn: Connection) -> bool:
    source = graph.elements.get(conn.from_element_id)
    target = graph.elements.get(conn.to_element_id)
    return (source is not None and conn.from_port_name in source.output_ports
            and target is not None and conn.to_port_name in target.input_ports)


def _describe(graph, conn: Connection) -> str:
    """The link written as "element.output → element.input"."""
    source = graph.elements.get(conn.from_element_id)
    target = graph.elements.get(conn.to_element_id)
    source_name = source.name if source else "(missing element)"
    target_name = target.name if target else "(missing element)"
    return (f"{source_name}.{conn.from_port_name} → "
            f"{target_name}.{conn.to_port_name}")


# ── ModelSerialiser ────────────────────────────────────────────────────────────

class ModelSerialiser:
    """Save and load .hydrosim JSON model files."""

    # ── Save ──────────────────────────────────────────────────────────────────

    @staticmethod
    def save(
        graph:    "ModelGraph",  # type: ignore[name-defined]
        settings: SimulationSettings,
        filepath: Path,
        metadata: dict | None = None,
        canvas_state: dict | None = None,
    ) -> None:
        """
        Serialise graph + settings to a .hydrosim JSON file.
        If that fails it raises, and a file that was there before is unchanged.
        """
        data = ModelSerialiser.to_dict(graph, settings, metadata, canvas_state)
        text = json.dumps(data, indent=2, ensure_ascii=False)
        filepath = Path(filepath)
        filepath.parent.mkdir(parents=True, exist_ok=True)
        replaces = filepath.exists()
        if replaces:
            open(filepath, "r+b").close()   # raises if it is write-protected
            if filepath.is_symlink():
                filepath = filepath.resolve()
        # Written beside the file, so that it can take its place in one step
        temporary = filepath.with_name(f"{filepath.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            with open(temporary, "x", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            if replaces:
                shutil.copymode(filepath, temporary)
            os.replace(temporary, filepath)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def to_dict(
        graph:    "ModelGraph",  # type: ignore[name-defined]
        settings: SimulationSettings,
        metadata: dict | None = None,
        canvas_state: dict | None = None,
    ) -> dict:
        """
        Serialise to a plain dict (without writing to disk).
        All of metadata is kept, except that "modified" becomes the present time.
        """
        now = datetime.now(timezone.utc).isoformat()
        meta = {
            "name":        "Untitled",
            "description": "",
            "author":      "",
            "created":     now,
            **(metadata or {}),
            "modified":    now,
        }

        sim = {
            "start_time": settings.start_time,
            "end_time":   settings.end_time,
            "dt":         settings.dt,
            "time_mode":  settings.time_mode,
            "start_date": settings.start_date.isoformat()
                          if settings.start_date else None,
        }
        several = {name: value for name, value in (("runs", settings.runs), ("seed", settings.seed))
                   if value != 1}
        is_new = several or any(type(el).__name__ not in _IN_VERSION_1 for el in graph.elements.values())

        return {
            "hydrosim_version":    HYDROSIM_VERSION,
            "file_format_version": CURRENT_FORMAT_VERSION if is_new else "1",
            "metadata":            meta,
            "simulation_settings": {**sim, **several},
            "elements":            [el.to_dict() for el in graph.elements.values()],
            "connections":         [
                {
                    "id":              c.id,
                    "from_element_id": c.from_element_id,
                    "from_port_name":  c.from_port_name,
                    "to_element_id":   c.to_element_id,
                    "to_port_name":    c.to_port_name,
                }
                for c in graph.connections.values()
            ],
            "canvas_state": canvas_state or {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0},
        }

    # ── Load ──────────────────────────────────────────────────────────────────

    @staticmethod
    def load(
        filepath: Path,
        repairs:  list[str] | None = None,
    ) -> tuple["ModelGraph", SimulationSettings, dict]:  # type: ignore[name-defined]
        """
        Load a .hydrosim file.
        Returns: (graph, settings, metadata)
        repairs: see from_dict().
        Raises: FileNotFoundError, ModelFileError, VersionMismatchError
        """
        filepath = Path(filepath)
        if not filepath.exists():
            raise FileNotFoundError(f"File not found: {filepath}")

        try:
            with open(filepath, "r", encoding="utf-8-sig") as f:    # also with a byte order mark
                raw = json.load(f)
        except json.JSONDecodeError as exc:
            raise ModelFileError(
                f"{_NO_MODEL}: line {exc.lineno}, column {exc.colno} cannot be read."
            ) from exc
        except (ValueError, RecursionError) as exc:     # it is no text, for example
            raise ModelFileError(f"{_NO_MODEL}.") from exc

        return ModelSerialiser.from_dict(raw, repairs)

    @staticmethod
    def from_dict(
        data: dict,
        repairs: list[str] | None = None,
    ) -> tuple["ModelGraph", SimulationSettings, dict]:  # type: ignore[name-defined]
        """
        Deserialise from a dict (inverse of to_dict()).
        Validates with Pydantic schema before deserialising.

        With a repairs list, links to inputs, outputs or elements that do not
        exist are left out. It gets a sentence about each, and about a start date that
        cannot be read. Without one such links raise ModelFileError, and nothing is
        said about the date.
        """
        if not isinstance(data, dict):
            raise ModelFileError(f"{_NO_MODEL}.")

        # Version check
        file_version = str(data.get("file_format_version", "0"))
        try:
            is_newer = int(file_version) > int(CURRENT_FORMAT_VERSION)
        except ValueError as exc:
            raise ModelFileError(
                f'{_NO_MODEL}: "file_format_version" must be a whole number, '
                f"not {_in_the_file(data['file_format_version'])}."
            ) from exc
        if is_newer:
            raise VersionMismatchError(file_version, CURRENT_FORMAT_VERSION)

        # Pydantic validation
        try:
            schema = HydroSimFileSchema.model_validate(data)
        except ValidationError as exc:
            raise ModelFileError(f"{_NO_MODEL}: {_what_is_wrong(exc)}.") from exc

        # Rebuild SimulationSettings
        ss = schema.simulation_settings
        settings = SimulationSettings(
            start_time=ss.start_time,
            end_time=ss.end_time,
            dt=ss.dt,
            time_mode=ss.time_mode,
            start_date=_start_date(ss.start_date, ss.time_mode, repairs),
            runs=ss.runs,
            seed=ss.seed,
        )
        try:
            settings.n_steps
        except (ValueError, OverflowError) as exc:
            raise ModelFileError(
                f"{_NO_MODEL}: its run settings give no number of timesteps."
            ) from exc

        # Rebuild ModelGraph
        from hydrosim.model.graph import ModelGraph
        graph = ModelGraph()

        for number, elem_data in enumerate(schema.elements, 1):
            graph.add_element(_read_element(elem_data, number, graph.elements))

        # Of the growing inputs there is only the first until links are added, and the
        # file may list these in any order or with gaps, so make room for all of them.
        growing = [el for el in graph.elements.values() if el.GROWING_INPUT]
        for element in growing:
            element.set_input_count(element.GROWING_INPUT[1])

        for conn_schema in schema.connections:
            conn = Connection(
                id=conn_schema.id,
                from_element_id=conn_schema.from_element_id,
                from_port_name=conn_schema.from_port_name,
                to_element_id=conn_schema.to_element_id,
                to_port_name=conn_schema.to_port_name,
            )
            if repairs is not None and not _has_both_ends(graph, conn):
                repairs.append(f"The link {_describe(graph, conn)} is left out, "
                               "since one of its ends does not exist.")
                continue
            try:
                graph.add_connection(conn)
            except Exception as exc:
                raise ModelFileError(
                    f"The link {_describe(graph, conn)} could not be made: {exc}"
                ) from exc

        for element in growing:
            graph.close_series_gaps(element.id)

        metadata = dict(schema.metadata)
        return graph, settings, metadata
