"""Tests for ModelSerialiser — save/load round-trips."""
import json
import math
import os
import re
import pytest
from pathlib import Path
from datetime import date

from hydrosim.model.graph      import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.base import (
    Connection,
    RunInfo,
    SimulationSettings,
    ModelFileError,
    VersionMismatchError,
)
from hydrosim.model.elements.constant    import Constant
from hydrosim.model.elements.timeseries  import TimeSeries, TimeSeriesType, InterpolationType
from hydrosim.model.elements.waterstore  import WaterStore
from hydrosim.model.elements.reservoir   import Reservoir
from hydrosim.model.elements.expression  import Expression
from hydrosim.model.elements.timehistory import TimeHistoryResult
from hydrosim.model import snapshot
from hydrosim.model.elements import ELEMENT_TYPES, Sum
from tests.test_model.test_examples import OLD_EXAMPLES


NO_MODEL = "This is not a HydroSim model, or the file is damaged"


def _conn(a, ap, b, bp):
    return Connection("", a.id, ap, b.id, bp)


def _default_settings():
    return SimulationSettings(0.0, 365.0, 1.0, "elapsed", None)


def _full_graph():
    """All 5 element types wired together."""
    g  = ModelGraph()
    c  = Constant(name="RunoffCoeff", value=0.3,   units="-")
    ts = TimeSeries(name="Daily_Rainfall", units="mm/day",
                    data_type=TimeSeriesType.PERIOD_TOTAL,
                    interpolation=InterpolationType.STEP,
                    data=[[0,0],[1,12.3],[2,0],[3,45.2]])
    ex = Expression(name="RunoffRate", formula="Daily_Rainfall * RunoffCoeff",
                    output_units="mm/day")
    ws = WaterStore(name="SoilMoisture", initial_storage=80,
                    lower_bound=0, upper_bound=150, units="mm")
    th = TimeHistoryResult(name="Storage_Plot", title="Soil Moisture",
                           y_axis_units="mm", y_min=0, y_max=150)
    for el in [c, ts, ex, ws, th]: g.add_element(el)
    g.add_connection(_conn(ts, "value",   ex, "Daily_Rainfall"))
    g.add_connection(_conn(c,  "value",   ex, "RunoffCoeff"))
    g.add_connection(_conn(ex, "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))
    return g, c, ts, ex, ws, th


# ── to_dict / from_dict ───────────────────────────────────────────────────────

def test_to_dict_top_level_keys():
    g, *_ = _full_graph()
    d = ModelSerialiser.to_dict(g, _default_settings())
    assert d["hydrosim_version"]    == "1.0"
    assert d["file_format_version"] == "1"
    assert "metadata"            in d
    assert "simulation_settings" in d
    assert "elements"            in d
    assert "connections"         in d
    assert "canvas_state"        in d


def test_to_dict_element_count():
    g, *_ = _full_graph()
    d = ModelSerialiser.to_dict(g, _default_settings())
    assert len(d["elements"])    == 5
    assert len(d["connections"]) == 4


def test_to_dict_simulation_settings():
    s = SimulationSettings(0.0, 365.0, 1.0, "elapsed", None)
    g = ModelGraph()
    g.add_element(Constant(name="C", value=1.0))
    d = ModelSerialiser.to_dict(g, s)
    ss = d["simulation_settings"]
    assert ss["start_time"] == pytest.approx(0.0)
    assert ss["end_time"]   == pytest.approx(365.0)
    assert ss["dt"]         == pytest.approx(1.0)
    assert ss["time_mode"]  == "elapsed"
    assert ss["start_date"] is None


def test_to_dict_calendar_settings():
    s = SimulationSettings(0.0, 366.0, 1.0, "calendar", date(2020, 1, 1))
    g = ModelGraph()
    g.add_element(Constant(name="C", value=1.0))
    d = ModelSerialiser.to_dict(g, s)
    assert d["simulation_settings"]["start_date"] == "2020-01-01"


def test_from_dict_roundtrip_full_graph():
    g, c, ts, ex, ws, th = _full_graph()
    s = _default_settings()
    d = ModelSerialiser.to_dict(g, s)

    g2, s2, meta = ModelSerialiser.from_dict(d)

    assert g2.element_count == 5
    assert len(g2.connections) == 4
    assert s2.end_time == pytest.approx(365.0)

    # Check each element's key values survived
    c2  = g2.get_element_by_name("RunoffCoeff")
    ts2 = g2.get_element_by_name("Daily_Rainfall")
    ex2 = g2.get_element_by_name("RunoffRate")
    ws2 = g2.get_element_by_name("SoilMoisture")
    th2 = g2.get_element_by_name("Storage_Plot")

    assert c2.value                  == pytest.approx(0.3)
    assert ts2.data                  == ts.data
    assert ts2.interpolation         == InterpolationType.STEP
    assert ex2.formula               == "Daily_Rainfall * RunoffCoeff"
    assert ws2.initial_storage       == pytest.approx(80.0)
    assert ws2.upper_bound           == pytest.approx(150.0)
    assert th2.title                 == "Soil Moisture"
    assert th2.y_max                 == pytest.approx(150.0)


def test_from_dict_preserves_element_ids():
    g, c, *_ = _full_graph()
    d = ModelSerialiser.to_dict(g, _default_settings())
    g2, *_ = ModelSerialiser.from_dict(d)
    c2 = g2.get_element(c.id)
    assert c2.id == c.id


def test_from_dict_preserves_positions():
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0, position=(120.5, 300.0))
    g.add_element(c)
    d  = ModelSerialiser.to_dict(g, _default_settings())
    g2, *_ = ModelSerialiser.from_dict(d)
    c2 = g2.get_element(c.id)
    assert c2.position[0] == pytest.approx(120.5)
    assert c2.position[1] == pytest.approx(300.0)


def test_from_dict_unbounded_waterstore():
    g  = ModelGraph()
    ws = WaterStore(name="WS", initial_storage=0, upper_bound=None)
    g.add_element(ws)
    d  = ModelSerialiser.to_dict(g, _default_settings())
    g2, *_ = ModelSerialiser.from_dict(d)
    ws2 = g2.get_element(ws.id)
    assert ws2.upper_bound is None


def test_from_dict_expression_ports_rebuilt():
    """Expression input ports are not persisted; they must be rebuilt from formula."""
    g  = ModelGraph()
    ex = Expression(name="Calc", formula="A * B")
    g.add_element(ex)
    d  = ModelSerialiser.to_dict(g, _default_settings())
    g2, *_ = ModelSerialiser.from_dict(d)
    ex2 = g2.get_element(ex.id)
    assert "A" in ex2.input_ports
    assert "B" in ex2.input_ports


# ── save / load (file I/O) ────────────────────────────────────────────────────

def test_save_creates_file(tmp_path):
    g, *_ = _full_graph()
    path = tmp_path / "test_model.hydrosim"
    ModelSerialiser.save(g, _default_settings(), path)
    assert path.exists()
    assert path.stat().st_size > 0


def test_save_produces_valid_json(tmp_path):
    g, *_ = _full_graph()
    path = tmp_path / "test_model.hydrosim"
    ModelSerialiser.save(g, _default_settings(), path)
    with open(path) as f:
        parsed = json.load(f)
    assert parsed["file_format_version"] == "1"


def test_save_load_roundtrip(tmp_path):
    g, c, ts, ex, ws, th = _full_graph()
    path = tmp_path / "roundtrip.hydrosim"
    ModelSerialiser.save(g, _default_settings(), path,
                         metadata={"name": "Test Model"})

    g2, s2, meta = ModelSerialiser.load(path)
    assert g2.element_count   == 5
    assert len(g2.connections) == 4
    assert meta["name"]        == "Test Model"

    c2 = g2.get_element_by_name("RunoffCoeff")
    assert c2.value == pytest.approx(0.3)


def test_save_load_roundtrip_calendar_settings(tmp_path):
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)
    g.add_element(c)
    s  = SimulationSettings(0.0, 366.0, 1.0, "calendar", date(2020, 1, 1))
    path = tmp_path / "cal.hydrosim"
    ModelSerialiser.save(g, s, path)
    g2, s2, _ = ModelSerialiser.load(path)
    assert s2.time_mode  == "calendar"
    assert s2.start_date == date(2020, 1, 1)


@pytest.mark.parametrize("problem", ["replacing", "writing"])
def test_failed_save_keeps_the_old_file(tmp_path, monkeypatch, problem):
    def fail(*_):
        raise OSError("no room")

    g, *_ = _full_graph()
    path = tmp_path / "model.hydrosim"
    ModelSerialiser.save(g, _default_settings(), path)
    before = path.read_bytes()
    g.add_element(Constant(name="Another", value=1.0))
    monkeypatch.setattr(os, "replace" if problem == "replacing" else "fsync", fail)
    with pytest.raises(OSError, match="no room"):
        ModelSerialiser.save(g, _default_settings(), path)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_save_replaces_the_file_and_leaves_no_other(tmp_path):
    g, *_ = _full_graph()
    path = tmp_path / "model.hydrosim"
    path.write_text("old and much longer" * 1000, encoding="utf-8")
    ModelSerialiser.save(g, _default_settings(), path)
    assert ModelSerialiser.load(path)[0].element_count == 5
    assert list(tmp_path.iterdir()) == [path]


def test_save_does_not_replace_a_write_protected_file(tmp_path):
    g, *_ = _full_graph()
    path = tmp_path / "model.hydrosim"
    path.write_text("protected", encoding="utf-8")
    path.chmod(0o444)
    try:
        with pytest.raises(PermissionError):
            ModelSerialiser.save(g, _default_settings(), path)
        assert path.read_text(encoding="utf-8") == "protected"
        assert list(tmp_path.iterdir()) == [path]
    finally:
        path.chmod(0o644)


def test_save_keeps_links_and_permissions(tmp_path):
    g, *_ = _full_graph()
    path, link = tmp_path / "model.hydrosim", tmp_path / "link.hydrosim"
    path.write_text("old", encoding="utf-8")
    path.chmod(0o600)
    mode = path.stat().st_mode
    try:
        link.symlink_to(path)
    except OSError:
        link = path   # Windows makes links only in developer mode
    ModelSerialiser.save(g, _default_settings(), link)
    assert link.is_symlink() == (link != path)
    assert path.stat().st_mode == mode
    assert ModelSerialiser.load(path)[0].element_count == 5


def test_metadata_survives_load_and_save(tmp_path):
    g, *_ = _full_graph()
    path = tmp_path / "model.hydrosim"
    given = {"name": "N", "description": "D", "author": "A", "created": "2020-01-01",
             "modified": "2020-01-01", "client": "a field of another program"}
    ModelSerialiser.save(g, _default_settings(), path, given)
    _, _, meta = ModelSerialiser.load(path)
    assert meta.pop("modified") > given.pop("modified")
    assert meta == given


# ── Error handling ────────────────────────────────────────────────────────────

def test_load_file_not_found():
    with pytest.raises(FileNotFoundError):
        ModelSerialiser.load(Path("/nonexistent/path/model.hydrosim"))


def test_load_bad_json(tmp_path):
    path = tmp_path / "bad.hydrosim"
    path.write_text("not valid json {{{", encoding="utf-8")
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.load(path)
    assert str(error.value) == f"{NO_MODEL}: line 1, column 1 cannot be read."


@pytest.mark.parametrize("content", [
    b"PK\x03\x04\xff\xfe", b"[" * 100_000, b"1" * 5_000, "[1]".encode("utf-16"),
    b"[]", b"5", b"null", b'"text"'], ids=["zip", "deep", "long number", "utf-16", "list", "number", "null", "text"])
def test_load_something_else(tmp_path, content):
    path = tmp_path / "other.hydrosim"
    path.write_bytes(content)
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.load(path)
    assert str(error.value) == f"{NO_MODEL}."


def test_load_with_a_byte_order_mark(tmp_path):
    """As the Editor of Windows can save it."""
    path = tmp_path / "model.hydrosim"
    data = ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    path.write_text(json.dumps(data), encoding="utf-8-sig")
    graph, settings, _ = ModelSerialiser.load(path)
    assert ModelSerialiser.to_dict(graph, settings)["elements"] == data["elements"]


@pytest.mark.parametrize("change, reason", [
    (lambda d: d.update(file_format_version="abc"), '"file_format_version" must be a whole number, not "abc"'),
    (lambda d: d.update(file_format_version=None), '"file_format_version" must be a whole number, not null'),
    (lambda d: d.update(file_format_version=1), '"file_format_version" must be text, not 1'),
    (lambda d: d.pop("file_format_version"), '"file_format_version" is missing'),
    (lambda d: d.pop("simulation_settings"), '"simulation_settings" is missing'),
    (lambda d: d.update(simulation_settings=[1]), '"simulation_settings" has the wrong form'),
    (lambda d: d.update(metadata=[1]), '"metadata" has the wrong form'),
    (lambda d: d.update(elements={}), '"elements" must be a list'),
    (lambda d: d["elements"].insert(1, 5), 'number 2 of "elements" has the wrong form'),
    (lambda d: d["connections"][2].pop("to_port_name"), '"to_port_name" in number 3 of "connections" is missing'),
    (lambda d: d["connections"][0].update(id=5), '"id" in number 1 of "connections" must be text, not 5'),
    *((lambda d, key=key, value=value: d["simulation_settings"].update({key: value}),
       f'"{key}" in "simulation_settings" {reason}') for key, value, reason in (
        ("dt", "abc", 'must be a number, not "abc"'), ("dt", None, "must be a number, not null"),
        ("dt", 0, "must be above 0, not 0"), ("end_time", math.inf, "must be a number, not Infinity"),
        ("time_mode", "years", 'must be "elapsed" or "calendar", not "years"'), ("runs", 0, "must be 1 or more, not 0"),
        ("runs", 1001, "must be 1000 or less, not 1001"), ("runs", 2.5, "must be a whole number, not 2.5"),
        ("runs", "many", 'must be a whole number, not "many"'), ("seed", math.nan, "must be a whole number, not NaN"))),
])
def test_load_a_damaged_file(change, reason):
    """The place as it stands in the file, and what is wrong there."""
    data = ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    change(data)
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.from_dict(data)
    assert str(error.value) == f"{NO_MODEL}: {reason}."


def _damaged(data):
    """The data with one part after the other left out, or replaced with something else."""
    def places(node, path=()):
        for key, value in list(node.items() if isinstance(node, dict) else enumerate(node)):
            yield *path, key
            if isinstance(value, (dict, list)):
                yield from places(value, (*path, key))

    for *path, key in places(data):
        for wrong in ("left out", None, 5, "abc", [], {}, [5], {"a": 1}, True):
            damaged = json.loads(json.dumps(data))
            node = damaged
            for step in path:
                node = node[step]
            if wrong == "left out":
                del node[key]
            else:
                node[key] = wrong
            yield damaged


@pytest.mark.parametrize("type_name", ELEMENT_TYPES)
def test_nothing_that_a_programmer_would_say_about_a_damaged_file(type_name):
    graph = ModelGraph()
    graph.add_element(ELEMENT_TYPES[type_name](name="X"))
    refused = 0
    for data in _damaged(ModelSerialiser.to_dict(graph, _default_settings())):
        try:
            ModelSerialiser.from_dict(data, [])
        except (ModelFileError, VersionMismatchError) as error:
            refused += 1
            assert not re.search(
                r"object|Schema|pydantic|None\b|Error|subscript|iterable|indices|Known|\[type|Type\b|'parameters'|literal",
                str(error)), str(error)
    assert refused > 50


@pytest.mark.parametrize("stored, start", [
    ("2020-07-01T00:00:00", date(2020, 7, 1)), ("2020-07-01T23:30:00+02:00", date(2020, 7, 1)),
    ("2020-07-01 06:00", date(2020, 7, 1)), ("2020-07-01", date(2020, 7, 1))])
def test_a_start_date_with_a_time(stored, start):
    repairs, data = [], ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    data["simulation_settings"].update(time_mode="calendar", start_date=stored)
    assert ModelSerialiser.from_dict(data, repairs)[1].start_date == start and repairs == []


@pytest.mark.parametrize("stored, mode, begins", [
    ("01/07/2020", "calendar", 'The start date "01/07/2020" cannot be read.'),
    ("2020-13-01", "elapsed", 'The start date "2020-13-01" cannot be read.'),
    (20200701, "calendar", "The start date 20200701 cannot be read."),
    (None, "calendar", "The model runs with calendar dates, but its start date is missing."),
    ("", "calendar", "The model runs with calendar dates, but its start date is missing."),
    (None, "elapsed", ""), ("", "elapsed", "")])
def test_a_start_date_that_cannot_be_read(stored, mode, begins):
    """The run takes January, and a table that is read with the month gives another value."""
    repairs, data = [], ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    data["simulation_settings"].update(time_mode=mode, start_date=stored)
    graph, settings, _ = ModelSerialiser.from_dict(data, repairs)
    assert repairs == ([begins + (
        " The run takes 1 January of a year with 365 days instead. "
        "Set the date in Simulation > Simulation Settings.")] if begins else [])
    assert settings.start_date is None and RunInfo(settings, {}, 1).date_at(0) == date(2001, 1, 1)
    snapshot.restore(snapshot.take(graph, settings))        # without a word


def test_load_unknown_element_type(tmp_path):
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)
    g.add_element(c)
    d  = ModelSerialiser.to_dict(g, _default_settings())
    # Corrupt the element type
    d["elements"][0]["type"] = "StochasticBlackBox"
    path = tmp_path / "bad_type.hydrosim"
    with open(path, "w") as f:
        json.dump(d, f)
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.load(path)
    assert str(error.value) == (
        "The element 'C' has the type 'StochasticBlackBox', which this version of HydroSim does not know. "
        "The file may come from a newer version.")


def test_load_future_version_raises(tmp_path):
    g  = ModelGraph()
    g.add_element(Constant(name="C", value=1.0))
    d  = ModelSerialiser.to_dict(g, _default_settings())
    d["file_format_version"] = "999"
    path = tmp_path / "future.hydrosim"
    with open(path, "w") as f:
        json.dump(d, f)
    with pytest.raises(VersionMismatchError):
        ModelSerialiser.load(path)


# ── File version, number of runs and seed ─────────────────────────────────────

SETTINGS_AS_ALWAYS = ["start_time", "end_time", "dt", "time_mode", "start_date"]


def _several(runs=1, seed=1):
    return SimulationSettings(0.0, 365.0, 1.0, "elapsed", None, runs=runs, seed=seed)


@pytest.mark.parametrize("path", OLD_EXAMPLES, ids=lambda p: p.stem)
def test_file_version_of_the_examples(path):
    """Without anything new, the file is the one that an earlier version of HydroSim can open."""
    graph, settings, metadata = ModelSerialiser.load(path)
    assert (settings.runs, settings.seed) == (1, 1)
    before = json.loads(path.read_text(encoding="utf-8"))
    data = ModelSerialiser.to_dict(graph, settings, metadata, before.get("canvas_state"))
    assert data["file_format_version"] == "1"
    assert list(data) == list(before)
    assert list(data["simulation_settings"]) == list(before["simulation_settings"]) == SETTINGS_AS_ALWAYS

    settings.runs = 2
    assert ModelSerialiser.to_dict(graph, settings)["file_format_version"] == "2"
    settings.runs = 1
    graph.add_element(Sum("Total_of_all"))
    assert ModelSerialiser.to_dict(graph, settings)["file_format_version"] == "2"


@pytest.mark.parametrize("type_name", ELEMENT_TYPES)
def test_file_version_of_a_model_with_one_element(type_name):
    """The first version of HydroSim knows six of them."""
    graph = ModelGraph()
    graph.add_element(ELEMENT_TYPES[type_name](name="X"))
    old = {"Constant", "TimeSeries", "WaterStore", "Reservoir", "Expression", "TimeHistoryResult"}
    version = ModelSerialiser.to_dict(graph, _default_settings())["file_format_version"]
    assert version == ("1" if type_name in old else "2")


@pytest.mark.parametrize("runs, seed, written", [
    (1, 1, {}), (2, 1, {"runs": 2}), (1, 0, {"seed": 0}), (1000, 999_999_999, {"runs": 1000, "seed": 999_999_999})])
def test_runs_and_seed_in_the_file(tmp_path, runs, seed, written):
    """Only when they are not 1."""
    path = tmp_path / "many.hydrosim"
    ModelSerialiser.save(_full_graph()[0], _several(runs, seed), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    settings = data["simulation_settings"]
    assert {key: settings[key] for key in list(settings)[5:]} == written
    assert data["file_format_version"] == ("2" if written else "1")
    _, opened, _ = ModelSerialiser.load(path)
    assert opened == _several(runs, seed)
    assert type(opened.runs) is type(opened.seed) is int


def test_runs_and_seed_stay_whole_after_an_undo():
    _, settings = snapshot.restore(snapshot.take(_full_graph()[0], _several(50, 7)))
    assert (repr(settings.runs), repr(settings.seed)) == ("50", "7")


@pytest.mark.parametrize("numbers", [
    {"runs": 0}, {"runs": 1001}, {"runs": 2.5}, {"runs": -1}, {"runs": None}, {"runs": "many"},
    {"seed": -1}, {"seed": 1_000_000_000}, {"seed": 0.5}, {"seed": math.nan}, {"seed": math.inf}])
def test_runs_and_seed_that_are_wrong(numbers):
    """Like every other setting of a run that cannot be used."""
    data = ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    data["simulation_settings"].update(numbers)
    with pytest.raises(ModelFileError, match=NO_MODEL):
        ModelSerialiser.from_dict(data)


@pytest.mark.parametrize("version, opens", [("1", True), ("2", True), ("3", False)])
def test_which_versions_open(version, opens):
    data = ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    data["file_format_version"] = version
    if opens:
        assert ModelSerialiser.from_dict(data)[1] == _several()
        return
    with pytest.raises(VersionMismatchError) as caught:
        ModelSerialiser.from_dict(data)
    assert (caught.value.file_version, caught.value.current_version) == ("3", "2")


def test_load_missing_required_field(tmp_path):
    """A file missing 'simulation_settings' fails Pydantic validation."""
    d = {
        "hydrosim_version":    "1.0",
        "file_format_version": "1",
        "metadata":            {"name": "Test"},
        "elements":            [],
        "connections":         [],
        # simulation_settings deliberately omitted
    }
    path = tmp_path / "missing_field.hydrosim"
    with open(path, "w") as f:
        json.dump(d, f)
    with pytest.raises(ModelFileError):
        ModelSerialiser.load(path)


def _with(name, change):
    """The full model as a file has it, after change(the element with this name)."""
    data = ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    r = Reservoir(name="Lake", initial_volume=5, max_volume=9, bathymetry=[[0, 0], [1, 9]])
    data["elements"].append(r.to_dict())
    change(next(e for e in data["elements"] if e["name"] == name))
    return json.loads(json.dumps(data))


def _put(element, field, value):
    (element if field in element else element["parameters"])[field] = value


@pytest.mark.parametrize("name, field, value, reason", [
    ("RunoffCoeff", "value", "abc", 'its value must be a number, not "abc"'),
    ("RunoffCoeff", "value", None, "its value must be a number, not null"),
    ("RunoffCoeff", "name", 5, "its name must be text, not 5"),
    ("RunoffCoeff", "name", None, "its name must be text, not null"),
    ("RunoffCoeff", "id", 5, "its id must be text, not 5"),
    ("RunoffCoeff", "position", [], "its position must be two numbers, not []"),
    ("RunoffCoeff", "position", [1], "its position must be two numbers, not [1]"),
    ("RunoffCoeff", "position", [1, "2"], 'its position must be two numbers, not [1, "2"]'),
    ("RunoffCoeff", "position", [float("nan"), 0],
     "its position must be two numbers, not [NaN, 0]"),
    ("SoilMoisture", "initial_storage", None, "its initial storage must be a number, not null"),
    ("SoilMoisture", "lower_bound", "0", 'its lower bound must be a number, not "0"'),
    ("SoilMoisture", "upper_bound", "150", 'its upper bound must be a number, not "150"'),
    ("Lake", "initial_volume", None, "its initial volume must be a number, not null"),
    ("Lake", "min_volume", None, "its min volume must be a number, not null"),
    ("Lake", "max_volume", "9", 'its max volume must be a number, not "9"'),
    ("Storage_Plot", "y_min", "0", 'its y min must be a number, not "0"'),
    ("Storage_Plot", "y_max", "9", 'its y max must be a number, not "9"'),
    ("Daily_Rainfall", "data", [[0, 1], [1, None]],
     "row 2 of its data must be a time and a value, not [1, null]"),
    ("Daily_Rainfall", "data", [["0", 1]],
     'row 1 of its data must be a time and a value, not ["0", 1]'),
    ("Daily_Rainfall", "data", [[0, 1], [1]],
     "row 2 of its data must be a time and a value, not [1]"),
])
def test_load_wrong_value(name, field, value, reason):
    """The elements take any value, and would fail only when they are drawn or run."""
    data = _with(name, lambda element: _put(element, field, value))
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.from_dict(data)
    shown = "number 1" if field == "name" else f"'{name}'"
    assert str(error.value) == f"Could not load element {shown}: {reason}"


@pytest.mark.parametrize("name, field, value, reason", [
    ("RunoffCoeff", "type", None, "its type must be text, not null"),
    ("RunoffCoeff", "type", [1], "its type must be text, not [1]"),
    ("RunoffCoeff", "position", None, "its position must be two numbers, not null"),
    ("RunoffCoeff", "parameters", None, "its parameters cannot be read"),
    ("Daily_Rainfall", "interpolation", "cubic", "its parameters cannot be read"),
])
def test_load_something_else_than_an_element(name, field, value, reason):
    data = _with(name, lambda element: _put(element, field, value))
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.from_dict(data)
    assert str(error.value) == f"Could not load element '{name}': {reason}"


def test_load_an_element_with_something_missing():
    def message(change):
        with pytest.raises(ModelFileError) as error:
            ModelSerialiser.from_dict(_with("RunoffCoeff", change))
        return str(error.value)

    assert message(lambda e: e.pop("name")) == 'Could not load element number 1: "name" is missing'
    assert message(lambda e: e["parameters"].pop("value")) == "Could not load element 'RunoffCoeff': \"value\" is missing"


def test_load_two_elements_or_links_that_are_the_same():
    data = ModelSerialiser.to_dict(_full_graph()[0], _default_settings())
    first, second = data["elements"][:2]
    second["id"], before = first["id"], second["id"]
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.from_dict(data)
    assert str(error.value) == f"Could not load element '{second['name']}': another element has the same id"
    second["id"] = before
    data["connections"].append({**data["connections"][0], "id": "twice"})
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.from_dict(data, [])
    assert str(error.value) == ("The link Daily_Rainfall.value → RunoffRate.Daily_Rainfall could not be made: "
                                "Input port 'Daily_Rainfall' on 'RunoffRate' is already connected")


def test_a_rounded_time_step_of_a_file_is_saved_exactly():
    data = ModelSerialiser.to_dict(ModelGraph(), _default_settings())
    for stored, dt in ((0.041666, 1 / 24), (0.333333, 1 / 3), (0.142857, 1 / 7), (0.1, 0.1), (0.285714, 0.285714)):
        data["simulation_settings"]["dt"] = stored
        graph, settings, _ = ModelSerialiser.from_dict(data)
        assert settings.dt == dt
        assert ModelSerialiser.to_dict(graph, settings)["simulation_settings"] == {
            **data["simulation_settings"], "dt": dt}


@pytest.mark.parametrize("start, dt", [
    (float("nan"), 1.0), (float("inf"), 1.0), (0.0, float("nan")), (0.0, 1e-320),
])
def test_load_settings_without_a_number_of_steps(start, dt):
    data = ModelSerialiser.to_dict(ModelGraph(), _default_settings())
    data["simulation_settings"].update(start_time=start, dt=dt)
    with pytest.raises(ModelFileError, match="number of timesteps"):
        ModelSerialiser.from_dict(data)


@pytest.mark.parametrize("name, field, value", [
    ("RunoffCoeff", "value", float("nan")),   # the model check reports it
    ("RunoffCoeff", "value", float("inf")),
    ("RunoffCoeff", "value", True),
    ("RunoffCoeff", "name", "a b"),
    ("RunoffCoeff", "name", "__a"),
    ("SoilMoisture", "upper_bound", None),
    ("SoilMoisture", "initial_storage", 999),
    ("Lake", "max_volume", None),
    ("Lake", "bathymetry", [[0, 0, None], [None, 3], ["1", "5"], [2, 9], []]),
    ("Storage_Plot", "y_min", None),
    ("Storage_Plot", "y_max", None),
    ("Daily_Rainfall", "data", [[0, 1, "dry"], [1, 2, "wet"]]),
    ("Daily_Rainfall", "data", []),
])
def test_load_keeps_what_was_always_accepted(name, field, value):
    data = _with(name, lambda element: _put(element, field, value))
    graph, _, _ = ModelSerialiser.from_dict(data)
    index = [e["id"] for e in data["elements"]].index(
        next(e["id"] for e in data["elements"] if field == "name" or e["name"] == name))
    again = ModelSerialiser.to_dict(graph, _default_settings())["elements"][index]
    assert json.dumps(again) == json.dumps(data["elements"][index])


WRONG_TEXTS = pytest.mark.parametrize("value", [None, 5, 2.5, False, True, ["ML"], {"ML": 1}], ids=str)


@pytest.mark.parametrize("name, field, instead", [
    ("RunoffCoeff", "units", "-"), ("Daily_Rainfall", "units", "-"), ("RunoffRate", "output_units", "-"),
    ("SoilMoisture", "units", "-"), ("Lake", "volume_units", "-"), ("Lake", "flow_units", "-"),
    ("Storage_Plot", "title", ""), ("Storage_Plot", "y_axis_label", ""), ("Storage_Plot", "y_axis_units", "-"),
])
@WRONG_TEXTS
def test_load_a_text_that_is_none(name, field, instead, value):
    """Units are none then, and a title or label is missing. The rest of the file is as it was."""
    data = _with(name, lambda element: _put(element, field, value))
    before = json.dumps(data)
    graph, settings, _ = ModelSerialiser.from_dict(data)
    assert json.dumps(data) == before
    shown = graph.get_element_by_name(name)
    assert getattr(shown, field) == instead
    assert all(isinstance(port.units, str) for port in shown.all_ports.values())
    wanted = _with(name, lambda element: _put(element, field, instead))
    assert ([e["parameters"] for e in ModelSerialiser.to_dict(graph, settings)["elements"]]
            == [e["parameters"] for e in wanted["elements"]])


def _load_one(element):
    """The element of a file that holds only this, given as in the file."""
    file = ModelSerialiser.to_dict(ModelGraph(), _default_settings()) | {"elements": [element]}
    (loaded,) = ModelSerialiser.from_dict(json.loads(json.dumps(file)))[0].elements.values()
    return loaded


def _port_units(element):
    return {name: port.units for name, port in element.all_ports.items()}


def _units_in(parameters):
    return [key for key in parameters if key.endswith("units")]


WITH_UNITS = pytest.mark.parametrize("type_name", [
    name for name, klass in ELEMENT_TYPES.items() if _units_in(klass("E").to_dict()["parameters"])])


@WITH_UNITS
@WRONG_TEXTS
def test_damaged_units_are_no_units(type_name, value):
    """Not the usual ones: a store that was in ML would be shown in m3, wrong by a factor of 1,000."""
    data = ELEMENT_TYPES[type_name]("E").to_dict()
    keys = _units_in(data["parameters"])
    data["parameters"].update(dict.fromkeys(keys, value))
    loaded = _load_one(data)
    saved  = loaded.to_dict()["parameters"]
    assert {key: saved[key] for key in keys} == dict.fromkeys(keys, "-")
    assert set(_port_units(loaded).values()) <= {"-", "days"}      # days: the time of a Peak
    assert _port_units(_load_one(loaded.to_dict())) == _port_units(loaded)


@WITH_UNITS
def test_missing_units_are_the_usual_ones(type_name):
    """An older file may lack them."""
    usual = ELEMENT_TYPES[type_name]("E")
    data  = usual.to_dict()
    for key in _units_in(data["parameters"]):
        del data["parameters"][key]
    loaded = _load_one(data)
    assert loaded.to_dict()["parameters"] == usual.to_dict()["parameters"]
    assert _port_units(loaded) == _port_units(usual)


@pytest.mark.parametrize("damaged, volume, flow", [
    ("volume_units", "-", "ML/day"), ("flow_units", "ML", "-")])
def test_the_other_units_of_a_reservoir_stay(damaged, volume, flow):
    data = Reservoir("Lake", volume_units="ML", flow_units="ML/day").to_dict()
    data["parameters"][damaged] = None
    assert _port_units(_load_one(data)) == {
        "inflow": flow, "outflow": flow, "volume": volume, "overflow": flow, "deficit": flow}


@pytest.mark.parametrize("units, flow", [("ML", "ML/day"), ("-", "-"), ("", "")])
@pytest.mark.parametrize("type_name", ["WaterStore", "Pool", "Routing", "RunningTotal"])
def test_units_of_flows_come_from_those_of_the_storage(type_name, units, flow):
    ports = _port_units(ELEMENT_TYPES[type_name]("E", units=units))
    level = {"WaterStore": "storage", "Pool": "storage", "Routing": "in_transit", "RunningTotal": "total"}[type_name]
    ports.pop("reset", None)
    assert ports.pop(level) == units
    assert set(ports.values()) == {flow}


def test_load_position_with_a_third_number():
    """It opened, but the first undo or edit after it failed."""
    data = _with("RunoffCoeff", lambda element: _put(element, "position", [10, 20, 30]))
    graph, _, _ = ModelSerialiser.from_dict(data)
    assert graph.get_element_by_name("RunoffCoeff").position == (10, 20)


# ── Chart inputs and damaged files ────────────────────────────────────────────

def test_chart_links_load_in_any_order_and_without_gaps():
    g = ModelGraph()
    a, b = Constant(name="A", value=1.0), Constant(name="B", value=2.0)
    h = TimeHistoryResult(name="Plot")
    for el in [a, b, h]:
        g.add_element(el)
    g.add_connection(_conn(a, "value", h, "series_1"))
    g.add_connection(_conn(b, "value", h, "series_2"))
    data = ModelSerialiser.to_dict(g, _default_settings())
    data["connections"].reverse()
    graph, _, _ = ModelSerialiser.from_dict(data)
    assert len(graph.connections) == 2
    assert list(graph.get_element(h.id).input_ports) == ["series_1", "series_2", "series_3"]
    data["connections"] = [c for c in data["connections"] if c["to_port_name"] == "series_2"]
    graph, _, _ = ModelSerialiser.from_dict(data)
    assert [c.to_port_name for c in graph.connections.values()] == ["series_1"]
    assert list(graph.get_element(h.id).input_ports) == ["series_1", "series_2"]


@pytest.mark.parametrize("change", [{"to_port_name": "gone"}, {"from_port_name": "gone"}, {"from_element_id": "gone"}])
def test_link_to_something_missing(change):
    g, *_ = _full_graph()
    data = ModelSerialiser.to_dict(g, _default_settings())
    del data["connections"][-1]
    data["connections"][0].update(change)
    with pytest.raises(ModelFileError):
        ModelSerialiser.from_dict(data)
    repairs = []
    graph, _, _ = ModelSerialiser.from_dict(data, repairs)
    assert len(graph.connections) == 2 and len(repairs) == 1
    assert ("(missing element)" if "from_element_id" in change else "gone") in repairs[0]


def test_load_reports_repairs_and_the_result_reopens(tmp_path):
    g, c, ts, ex, ws, th = _full_graph()
    data = ModelSerialiser.to_dict(g, _default_settings())
    data["connections"][1]["to_element_id"] = "gone"
    data["connections"][3]["to_port_name"] = "series_9"
    path = tmp_path / "damaged.hydrosim"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ModelFileError):
        ModelSerialiser.load(path)
    repairs = []
    graph, settings, _ = ModelSerialiser.load(path, repairs)
    assert repairs == [
        "The link RunoffCoeff.value → (missing element).RunoffCoeff is left out, since one of its ends does not exist.",
        "The link SoilMoisture.storage → Storage_Plot.series_9 is left out, since one of its ends does not exist.",
    ]
    assert list(graph.get_element(th.id).input_ports) == ["series_1"]
    again, _, _ = ModelSerialiser.from_dict(ModelSerialiser.to_dict(graph, settings))
    assert len(again.connections) == 2


def test_loop_raises_even_when_repairing():
    g = ModelGraph()
    a = Expression(name="A", formula="B * 2")
    b = Expression(name="B", formula="A * 2")
    g.add_element(a); g.add_element(b)
    g.add_connection(_conn(a, "value", b, "A"))
    data = ModelSerialiser.to_dict(g, _default_settings())
    data["connections"].append({"id": "loop", "from_element_id": b.id, "from_port_name": "value",
                                "to_element_id": a.id, "to_port_name": "B"})
    with pytest.raises(ModelFileError, match="circular"):
        ModelSerialiser.from_dict(data, [])
