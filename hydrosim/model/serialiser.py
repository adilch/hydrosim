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
from datetime import datetime, date, timezone
from numbers import Real
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, field_validator, model_validator

from hydrosim.model.base import (
    Connection,
    ModelFileError,
    SimulationSettings,
    VersionMismatchError,
)

CURRENT_FORMAT_VERSION = "1"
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
    start_date: str | None = None  # ISO date string or null

    @field_validator("dt")
    @classmethod
    def dt_must_be_positive(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("dt must be positive")
        return v

    @field_validator("end_time")
    @classmethod
    def end_must_be_after_start(cls, v: float) -> float:
        # Can't cross-validate with start_time in a field_validator in Pydantic v2
        # — just ensure it's finite
        if not math.isfinite(v):
            raise ValueError("end_time must be finite")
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


# ── Element type registry ─────────────────────────────────────────────────────

def _build_registry() -> dict:
    from hydrosim.model.elements.constant    import Constant
    from hydrosim.model.elements.timeseries  import TimeSeries
    from hydrosim.model.elements.waterstore  import WaterStore
    from hydrosim.model.elements.reservoir   import Reservoir
    from hydrosim.model.elements.expression  import Expression
    from hydrosim.model.elements.timehistory import TimeHistoryResult
    return {
        "Constant":          Constant,
        "TimeSeries":        TimeSeries,
        "WaterStore":        WaterStore,
        "Reservoir":         Reservoir,
        "Expression":        Expression,
        "TimeHistoryResult": TimeHistoryResult,
    }


# The attributes of the elements that hold a number
_NUMBERS = {
    "Constant":          ("value",),
    "WaterStore":        ("initial_storage", "lower_bound", "upper_bound"),
    "Reservoir":         ("initial_volume", "min_volume", "max_volume"),
    "TimeHistoryResult": ("y_min", "y_max"),
}
_NONE_ALLOWED = {"upper_bound", "max_volume", "y_min", "y_max"}   # no limit


def _check_values(element) -> None:
    """
    Raise ValueError if an element from a file holds something of the wrong kind.
    The elements themselves take any value, and would fail only when they are drawn
    or run. A value of the right kind that cannot be run, such as a NaN, is left to
    the model check.
    """
    def must_be(what: str, value, kind: str) -> ValueError:
        return ValueError(f"{what} must be {kind}, not {json.dumps(value, default=str)}")

    for attribute in ("name", "id"):
        value = getattr(element, attribute)
        if not isinstance(value, str):
            raise must_be(f"its {attribute}", value, "text")

    # More than two have always been accepted, though only two are used
    x_y = element.position[:2]
    if len(x_y) < 2 or not all(isinstance(v, Real) and math.isfinite(v) for v in x_y):
        raise must_be("its position", element.position, "two numbers")
    element.position = x_y

    type_name = type(element).__name__
    for attribute in _NUMBERS.get(type_name, ()):
        value = getattr(element, attribute)
        if not isinstance(value, Real) and not (value is None and attribute in _NONE_ALLOWED):
            raise must_be(f"its {attribute.replace('_', ' ')}", value, "a number")

    if type_name == "TimeSeries":
        for n, row in enumerate(element.data, 1):
            if len(row) < 2 or not all(isinstance(v, Real) for v in row[:2]):
                raise must_be(f"row {n} of its data", row, "a time and a value")


def _describe_if_dangling(graph, conn: Connection) -> str:
    """
    "" if both ends of the link exist, otherwise the link written as
    "element.output → element.input".
    """
    elements = graph.elements
    source = elements.get(conn.from_element_id)
    target = elements.get(conn.to_element_id)
    if (source is not None and conn.from_port_name in source.output_ports
            and target is not None and conn.to_port_name in target.input_ports):
        return ""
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

        return {
            "hydrosim_version":    HYDROSIM_VERSION,
            "file_format_version": CURRENT_FORMAT_VERSION,
            "metadata":            meta,
            "simulation_settings": sim,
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
            with open(filepath, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except json.JSONDecodeError as exc:
            raise ModelFileError(
                f"Could not open file — file may be corrupted: {exc}"
            ) from exc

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
        exist are left out and described in it. Without one they raise
        ModelFileError.
        """
        # Version check
        file_version = str(data.get("file_format_version", "0"))
        if int(file_version) > int(CURRENT_FORMAT_VERSION):
            raise VersionMismatchError(file_version, CURRENT_FORMAT_VERSION)

        # Pydantic validation
        try:
            from pydantic import ValidationError as PydanticValidationError
            schema = HydroSimFileSchema.model_validate(data)
        except Exception as exc:
            raise ModelFileError(f"Invalid model file: {exc}") from exc

        # Rebuild SimulationSettings
        ss = schema.simulation_settings
        start_date = None
        if ss.start_date:
            try:
                start_date = date.fromisoformat(ss.start_date)
            except ValueError:
                pass

        settings = SimulationSettings(
            start_time=ss.start_time,
            end_time=ss.end_time,
            dt=ss.dt,
            time_mode=ss.time_mode,
            start_date=start_date,
        )
        try:
            settings.n_steps
        except (ValueError, OverflowError) as exc:
            raise ModelFileError(
                "Invalid model file: its run settings give no number of timesteps"
            ) from exc

        # Rebuild ModelGraph
        from hydrosim.model.graph import ModelGraph
        graph   = ModelGraph()
        registry = _build_registry()

        for elem_data in schema.elements:
            elem_type = elem_data.get("type")
            klass = registry.get(elem_type)
            if klass is None:
                raise ModelFileError(
                    f"Unknown element type '{elem_type}'. "
                    f"Known types: {list(registry)}"
                )
            try:
                element = klass.from_dict(elem_data)
                _check_values(element)
            except Exception as exc:
                raise ModelFileError(
                    f"Could not load element '{elem_data.get('name', '?')}': {exc}"
                ) from exc
            graph.add_element(element)

        # A chart has only series_1 until links are added, and the file may list
        # its links in any order or with gaps, so make room for all of them first.
        charts = [el for el in graph.elements.values()
                  if isinstance(el, registry["TimeHistoryResult"])]
        for chart in charts:
            used = {c.to_port_name for c in schema.connections
                    if c.to_element_id == chart.id}
            chart.set_series_count(max(
                (n for n in range(1, chart.MAX_SERIES + 1) if f"series_{n}" in used),
                default=1,
            ))

        for conn_schema in schema.connections:
            conn = Connection(
                id=conn_schema.id,
                from_element_id=conn_schema.from_element_id,
                from_port_name=conn_schema.from_port_name,
                to_element_id=conn_schema.to_element_id,
                to_port_name=conn_schema.to_port_name,
            )
            if repairs is not None:
                missing = _describe_if_dangling(graph, conn)
                if missing:
                    repairs.append(missing)
                    continue
            try:
                graph.add_connection(conn)
            except Exception as exc:
                raise ModelFileError(
                    f"Could not restore connection '{conn_schema.id}': {exc}"
                ) from exc

        for chart in charts:
            graph.close_series_gaps(chart.id)

        metadata = dict(schema.metadata)
        return graph, settings, metadata
