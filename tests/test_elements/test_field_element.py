"""
Elements that describe their fields once: how they are set, checked and kept, and
what the engine tells every element about a run.
"""
import copy
import json
from datetime import date

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing, snapshot
from hydrosim.model.base import (
    ElementCategory, ModelFileError, RunInfo, SimState, SimulationError, SimulationSettings,
    ValidationError,
)
from hydrosim.model.elements import (
    ELEMENT_TYPES, Expression, Lag, Reservoir, RunningTotal, TimeHistoryResult, TimeSeries,
)
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, sentences
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import WARN_ISOLATED_ELEMENT, ModelValidator
from tests.helpers import run_graph, run_settings

NAN, INF = float("nan"), float("inf")


class Sample(FieldElement):
    """One field of every kind."""
    CATEGORY = ElementCategory.EXPRESSION
    FIELDS = (
        Field("share", "Share", "number", 0.2, low=0, high=0.5),
        Field("limit", "Limit", "number", optional=True, low=1),
        Field("count", "Count", "integer", 2, low=1, high=50),
        Field("units", "Units", "text", "-"),
        Field("mode", "Mode", "choice", "fixed", options=(("fixed", "Fixed"), ("changing", "By month"))),
        Field("repeats", "Repeats", "yes_no", False),
        Field("rule", "Rule", "formula", "0"),
        Field("users", "Users", "table", (("Town", 1, 40),), columns=(
            Field("name", "Name", "text", ""),
            Field("priority", "Priority", "integer", 1, low=1),
            Field("demand", "Demand", "number", 0, low=0))),
        Field("seasons", "Seasons", "table", ((1.0,), (2.0,)), row_labels=("Summer", "Winter"),
              columns=(Field("factor", "Factor", "number", 1),), when=("mode", ("changing",))),
    )

    def _define_ports(self):
        for n in range(1, self.count + 1 if self.count in range(1, 51) else 1):
            self._add_output_port(f"out_{n}", self.units, "")

    def compute(self, state, connections_in):
        for port in self.output_ports:
            state.set(self.id, port, self.share)

    def check(self):
        return ["Share must be below the limit"] if self.limit and self.share >= self.limit else []


# ── Setting and getting ───────────────────────────────────────────────────────

def test_parameters_are_attributes():
    sample = Sample("S", share=0.3, description="D", element_id="id", position=(1, 2))
    assert (sample.name, sample.description, sample.id, sample.position) == ("S", "D", "id", (1, 2))
    assert sample.share == 0.3 and sample.count == 2 and sample.limit is None
    assert sample.users == [["Town", 1, 40]]
    assert list(sample.parameters()) == [field.key for field in Sample.FIELDS]
    assert sample.category is ElementCategory.EXPRESSION


def test_unknown_parameters_are_an_error():
    with pytest.raises(TypeError, match="colour"):
        Sample("S", colour=1)
    sample = Sample("S")
    with pytest.raises(TypeError, match="colour"):
        sample.set_parameters({"share": 0.4, "colour": 1})
    assert sample.share == 0.2 and not hasattr(sample, "colour")


def test_tables_are_not_shared():
    rows = [["Town", 1, 40]]
    one, other = Sample("A", users=rows), Sample("B")
    rows[0][0] = "Farm"
    one.parameters()["users"][0][1] = 9
    one.to_dict()["parameters"]["users"].clear()
    other.users[0][2] = 0
    assert one.users == [["Town", 1, 40]]
    assert Sample("C").users == [["Town", 1, 40]]


def test_set_parameters_rebuilds_the_ports():
    sample = Sample("S")
    sample.set_parameters({"count": 3, "units": "ML"})
    assert {p.name: p.units for p in sample.output_ports.values()} == {
        "out_1": "ML", "out_2": "ML", "out_3": "ML"}
    assert sample.share == 0.2
    sample.set_parameters({"count": 1})
    assert list(sample.output_ports) == ["out_1"]


def test_whole_numbers_stay_whole():
    """An undo state holds every number as a decimal."""
    sample = Sample("S", count=3.0, users=[["Town", 2.0, 40.0]])
    assert repr(sample.count) == "3" and repr(sample.users) == "[['Town', 2, 40.0]]"
    assert sample.validate() == []
    sample = Sample("S", count=2.5, users=[["Town", 1.5, 0]])
    assert [e.message for e in sample.validate()] == [
        "'S': Count must be a whole number",
        "'S': Users, row 1: Priority must be a whole number"]


# ── Checking ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key, value, message", [
    ("share", 0.6, "Share must be from 0 to 0.5"),
    ("share", -1, "Share must be from 0 to 0.5"),
    ("share", None, "Share must be a number"),
    ("share", True, "Share must be a number"),
    ("share", NAN, "Share must be a number"),
    ("share", 10 ** 400, "Share must be a number"),
    ("limit", 0.5, "Limit must be 1 or more"),
    ("limit", "1", "Limit must be a number"),
    ("count", 0, "Count must be from 1 to 50"),
    ("count", INF, "Count must be a whole number"),
    ("units", None, "Units must be text"),
    ("mode", "other", "Mode must be one of: Fixed, By month"),
    ("mode", ["fixed"], "Mode must be one of: Fixed, By month"),
    ("repeats", 1, "Repeats must be yes or no"),
    ("rule", 5, "Rule must be a formula"),
    ("rule", "", "Rule: Formula is empty"),
    ("users", "abc", "Users must be a table"),
    ("users", [["Town", 1, 40], "abc"], "Users, row 2 must have 3 values"),
    ("users", [["Town", 1]], "Users, row 1 must have 3 values"),
    ("users", [["Town", 1, 40], ["Farm", 0, -1]], "Users, row 2: Priority must be 1 or more"),
])
def test_one_message_for_a_bad_value(key, value, message):
    (error,) = Sample("S", **{key: value}).validate()
    assert error.message == f"'S': {message}"


@pytest.mark.parametrize("values", [
    dict(share=0), dict(share=0.5), dict(limit=1), dict(count=50), dict(users=[]), dict(units=""),
    dict(rule="max(t, 1) * 2"), dict(repeats=True), dict(mode="changing"),
])
def test_limits_and_empty_tables_are_allowed(values):
    assert Sample("S", **values).validate() == []


def test_a_table_can_be_optional():
    columns = (Field("weight", "Weight", "number", 1, low=0),)
    optional = Field("rows", "Rows", "table", optional=True, columns=columns)
    assert optional.stored(None) is None
    assert optional.wrong_kind(None) == optional.problem(None) == ""
    assert optional.problem("abc") == "Rows must be a table"
    assert optional.problem([[-1]]) == "Rows, row 1: Weight must be 0 or more"
    needed = Field("rows", "Rows", "table", columns=columns)
    assert needed.wrong_kind(None) == needed.problem(None) == "Rows must be a table"


def test_only_fields_that_apply_are_checked():
    sample = Sample("S", seasons=[["x"], [2]])
    assert not sample.applies(Sample.FIELDS[-1]) and sample.applies(Sample.FIELDS[0])
    assert sample.validate() == []
    sample.mode = "changing"
    assert [e.message for e in sample.validate()] == [
        "'S': Seasons, Summer: Factor must be a number"]
    sample.seasons = [[1.0]]
    assert [e.message for e in sample.validate()] == ["'S': Seasons must have 2 rows"]


def test_own_check_comes_after_the_fields():
    """It can rely on every value being of the right kind."""
    class Strict(Sample):
        FIELDS = (Field("limit", "Limit", "number", 5), Field("share", "Share", "number", 1),
                  Field("count", "Count", "integer", 1), Field("units", "Units", "text", "-"))

    assert Strict("S").validate() == []
    assert [e.message for e in Strict("S", share=9).validate()] == [
        "'S': Share must be below the limit"]
    assert [e.message for e in Strict("S", share="9").validate()] == ["'S': Share must be a number"]


# ── Growing inputs and outlets ────────────────────────────────────────────────

def test_growing_inputs_keep_their_place():
    dam = Dam("D")
    others = {name: port for name, port in dam.input_ports.items() if name != "inflow_1"}
    dam.set_input_count(3)
    assert list(dam.input_ports) == [
        "rain", "inflow_1", "inflow_2", "inflow_3", "Town_demand", "Farm_demand"]
    assert dam.growing_inputs() == ["inflow_1", "inflow_2", "inflow_3"]
    assert [dam.input_ports[name].required for name in dam.growing_inputs()] == [True, False, False]
    assert {dam.input_ports[name].description for name in dam.growing_inputs()} == {"Flow into the dam"}
    assert all(dam.input_ports[name] is port for name, port in others.items())

    dam.set_parameters({"units": "ML", "users": [["City", 1]]})
    assert list(dam.input_ports) == ["rain", "inflow_1", "inflow_2", "inflow_3", "City_demand"]
    assert {port.units for port in dam.input_ports.values()} == {"ML"}
    dam.set_input_count(1)
    assert list(dam.input_ports) == ["rain", "inflow_1", "City_demand"]
    for count in (0, 5):
        with pytest.raises(ValueError):
            dam.set_input_count(count)
    assert list(dam.input_ports) == ["rain", "inflow_1", "City_demand"]


def test_an_element_without_growing_inputs_or_outlets():
    lag = Lag("L")
    assert lag.GROWING_INPUT is None and lag.growing_inputs() == [] and lag.outlet_names() == []


@pytest.mark.parametrize("name, reason", [
    ("rain", "already used"), ("Unmet", "already used"), ("inflow_1", "already used"),
    ("Inflow_4", "already used"),      # not there yet, but it will be
    ("inflow_5", ""), ("inflow_", ""), ("inflow_01", ""), ("inflow", ""), ("Farm_demand", "_demand"),
])
def test_an_outlet_is_not_called_like_another_port(name, reason):
    messages = [e.message for e in Dam("D", users=[["Farm", 1], [name, 2]]).validate()]
    if reason:
        assert len(messages) == 1 and reason in messages[0]
        assert messages[0].startswith(f"'D': Users, row 2 ({name}): Name ")
    else:
        assert messages == []


# ── Files and undo ────────────────────────────────────────────────────────────

def test_defaults_for_missing_parameters():
    lag = Lag.from_dict({"id": "1", "type": "Lag", "name": "L", "parameters": {"colour": 1}})
    assert lag.days == 1 and not hasattr(lag, "colour")
    assert Lag.from_dict({"name": "L"}).parameters() == Lag("L").parameters()


def test_types_by_name():
    assert {name: cls.__name__ for name, cls in ELEMENT_TYPES.items()} == {n: n for n in ELEMENT_TYPES}
    assert {"Constant", "TimeHistoryResult", "Lag", "RunningTotal"} <= set(ELEMENT_TYPES)
    lag = Lag("L", days=3, units="ML", description="D", element_id="id", position=(5, 6))
    assert lag.to_dict() == {
        "id": "id", "type": "Lag", "name": "L", "description": "D", "position": [5, 6],
        "parameters": {"days": 3, "starting_value": 0, "units": "ML"}}
    assert Lag.from_dict(lag.to_dict()).to_dict() == lag.to_dict()


def test_undo_state_with_new_elements(monkeypatch):
    monkeypatch.setitem(ELEMENT_TYPES, "Sample", Sample)
    graph = ModelGraph()
    lag, total = Lag("L", days=2), RunningTotal("T")
    sample = Sample("S", count=3, limit=7, repeats=True, users=[["Town", 2, 40], ["Farm", 1, 0.5]])
    for element in (lag, total, sample):
        graph.add_element(element)
    editing.link(graph, lag.id, "value", total.id, "rate")
    editing.link(graph, sample.id, "out_3", lag.id, "input")
    state = snapshot.take(graph, run_settings(3))
    restored, settings = snapshot.restore(state)
    assert snapshot.take(restored, settings) == state
    assert repr(restored.get_element(sample.id).users) == "[['Town', 2, 40.0], ['Farm', 1, 0.5]]"
    assert repr(restored.get_element(sample.id).count) == "3"


NEW_TYPES = [cls for cls in ELEMENT_TYPES.values() if issubclass(cls, FieldElement)]
ODD_VALUES = ["x", "", 5, -1, 2.5, None, True, [], {}, [[]], [["x", None, {}]], NAN, INF, 10 ** 400]


@pytest.mark.parametrize("cls, field", [
    pytest.param(cls, field, id=f"{cls.__name__}-{field.key}")
    for cls in [*NEW_TYPES, Sample] for field in cls.FIELDS
])
def test_wrong_values_in_a_file(cls, field, monkeypatch):
    """
    Nothing fails, the message is in plain words, and a file with a wrong kind is
    refused where the field applies. Only units of a wrong kind are taken as none.
    """
    monkeypatch.setitem(ELEMENT_TYPES, cls.__name__, cls)
    for value in ODD_VALUES:
        data = cls("Elm").to_dict()
        data["parameters"][field.key] = copy.deepcopy(value)
        element = cls.from_dict(data)
        messages = [e.message for e in element.validate()]
        element.to_dict()
        for text in (element.summary(), *messages):
            words = text.replace(":", " ").replace(",", " ").split()
            assert not {"None", "nan", "inf", "NaN", cls.__name__} & set(words), text
        if field.problem(value) and element.applies(field):
            assert any(m.startswith("'Elm': ") and field.label in m for m in messages), value

        file = ModelSerialiser.to_dict(ModelGraph(), run_settings(3))
        file["elements"] = [data]
        if field.wrong_kind(value) and element.applies(field) and field.key != "units":
            with pytest.raises(ModelFileError) as error:
                ModelSerialiser.from_dict(file)
            assert "'Elm'" in str(error.value) and field.label in str(error.value)
        else:
            state = snapshot.take(*ModelSerialiser.from_dict(file)[:2])
            assert snapshot.take(*snapshot.restore(state)) == state


class Reach(FieldElement):
    """One field of every kind that applies to one method only."""
    CATEGORY = ElementCategory.EXPRESSION
    TABLE = ("method", ("table",))
    FIELDS = (
        Field("shares", "Shares", "table", ((1,),), when=TABLE,
              columns=(Field("share", "Share", "number", 1, low=0),)),
        Field("method", "Method", "choice", "delay", options=(("delay", "Delay"), ("table", "Table"))),
        Field("count", "Count", "integer", 2, when=TABLE),
        Field("weight", "Weight", "number", 0.2, when=TABLE),
        Field("note", "Note", "text", "", when=TABLE),
        Field("steady", "Steady", "yes_no", True, when=TABLE),
        Field("rule", "Rule", "formula", "0", when=TABLE),
        Field("side", "Side", "choice", "left", options=(("left", "Left"),), when=TABLE),
    )
    CONDITIONAL = tuple(field.key for field in FIELDS if field.when)

    def _define_ports(self):
        self._add_output_port("value", "-", "")

    def compute(self, state, connections_in):
        state.set(self.id, "value", 0.0)


class Dam(FieldElement):
    """Growing inputs between others, and outlets that have an input each."""
    CATEGORY = ElementCategory.EXPRESSION
    GROWING_INPUT = ("inflow_", 4)
    OUTLETS = "users"
    FIELDS = (
        Field("users", "Users", "table", (("Town", 1), ("Farm", 2)), columns=(
            Field("name", "Name", "text", ""), Field("demand", "Demand", "number", 0, low=0))),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self):
        self._add_input_port("rain", self.units, "")
        self._add_input_port("inflow_1", self.units, "Flow into the dam", required=True)
        for name in self.outlet_names():
            self._add_input_port(f"{name}_demand", self.units, "")
            self._add_output_port(name, self.units, "")
        self._add_output_port("unmet", self.units, "")

    def compute(self, state, connections_in):
        for n, port in enumerate(self.output_ports):
            state.set(self.id, port, float(n))


EMPTY_CELLS = [[[None]], [["abc"]], [[]]]     # what a table that is being typed can hold


@pytest.mark.parametrize("value", [*EMPTY_CELLS, *ODD_VALUES], ids=lambda value: repr(value)[:20])
def test_what_passes_the_check_can_be_restored(value, monkeypatch, tmp_path):
    """Run, save and undo all restore the model, so an unused value must not stop them."""
    monkeypatch.setitem(ELEMENT_TYPES, "Reach", Reach)
    reach = Reach("R", **{key: value for key in Reach.CONDITIONAL})
    assert reach.validate() == [] and reach.summary() == ""
    graph, settings = ModelGraph(), run_settings(3)
    graph.add_element(reach)

    state = snapshot.take(graph, settings)
    restored = snapshot.restore(state)
    assert snapshot.take(*restored) == state
    path = tmp_path / "model.hydrosim"
    ModelSerialiser.save(graph, settings, path)
    opened = ModelSerialiser.load(path)[0]
    assert repr(opened.get_element(reach.id).parameters()) == repr(reach.parameters())

    # As soon as the fields apply, each wrong value is named
    for element in (restored[0].get_element(reach.id), opened.get_element(reach.id)):
        element.set_parameters({"method": "table"})
        wrong = [field for field in Reach.FIELDS if field.when and field.problem(value)]
        messages = [e.message for e in element.validate()]
        assert len(messages) == len(wrong)
        assert all(field.label in message for field, message in zip(wrong, messages))


@pytest.mark.parametrize("shares", EMPTY_CELLS)
@pytest.mark.parametrize("method", ["table", "delay", "gone", None, 5, ["table"], {}, "missing"])
def test_file_where_it_is_unclear_what_applies(method, shares, monkeypatch):
    """Refused with the name of the element, or opened and then named by the check."""
    monkeypatch.setitem(ELEMENT_TYPES, "Reach", Reach)
    data = Reach("R", method=method, shares=shares).to_dict()
    if method == "missing":     # and so it is "delay"
        del data["parameters"]["method"]
    file = ModelSerialiser.to_dict(ModelGraph(), run_settings(3))
    file["elements"] = [data]
    if method == "table" or not isinstance(method, str):
        reason = "Shares, row 1" if method == "table" else "Method must be one of"
        with pytest.raises(ModelFileError) as error:
            ModelSerialiser.from_dict(file)
        assert str(error.value).startswith(f"Could not load element 'R': {reason}")
    else:
        validator = ModelValidator(ModelSerialiser.from_dict(file)[0])
        assert validator.validate_all() == []       # it has no links
        (message,) = [w.message for w in validator.get_warnings() if w.code == WARN_ISOLATED_ELEMENT]
        assert message == "'R' is not linked and is left out" + (
            ". It also needs attention: Method must be one of: Delay, Table" if method == "gone" else "")


@pytest.mark.parametrize("key, value, reason", [
    ("parameters", None, "its parameters cannot be read"),
    ("parameters", [1], "its parameters cannot be read"),
    ("description", 5, "its description must be text, not 5"),
    ("name", 5, "its name must be text, not 5"),
])
def test_file_with_a_damaged_new_element(key, value, reason):
    file = ModelSerialiser.to_dict(ModelGraph(), run_settings(3))
    file["elements"] = [Lag("L").to_dict() | {key: value}]
    with pytest.raises(ModelFileError) as error:
        ModelSerialiser.from_dict(json.loads(json.dumps(file)))
    assert str(error.value).endswith(reason)


# ── The run ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("start, days", [
    (date(2020, 2, 28), {0: (2020, 2, 28), 1: (2020, 2, 29), 1.75: (2020, 2, 29), 2: (2020, 3, 1)}),
    (None, {0: (1, 1), 31: (2, 1), 58: (2, 28), 59: (3, 1), 364: (12, 31), 365: (1, 1), 1460: (1, 1)}),
])
def test_dates(start, days):
    run = RunInfo(run_settings(3, start_date=start), {})
    for t, expected in days.items():
        found = run.date_at(t)
        assert (found.year, found.month, found.day)[-len(expected):] == expected


def test_start_date_counts_only_in_a_calendar_run():
    run = RunInfo(SimulationSettings(0.0, 3.0, 1.0, "elapsed", date(2020, 5, 5)), {})
    assert (run.date_at(0).month, run.date_at(0).day) == (1, 1)


def test_date_of_a_step_just_below_a_whole_day():
    """Step 100 of 0.29 days is at 28.999999999999996."""
    settings = run_settings(200, 0.29)
    assert settings.timesteps[100] < 29
    assert RunInfo(settings, {}).date_at(settings.timesteps[100]).day == 30


def test_random_numbers_of_a_run():
    def draw(element_id="a", **kw):
        return list(RunInfo(run_settings(3), {}, **kw).random(element_id).random(3))

    assert draw() == draw() == draw(seed=1, run=0)
    assert len({tuple(d) for d in (draw(), draw("b"), draw(seed=2), draw(run=1), draw(seed=0, run=1))}) == 5


def test_run_info():
    run = RunInfo(run_settings(8, 0.25), {"a": "1"})
    assert (run.dt, run.n_steps, run.seed, run.run) == (0.25, 8, 1, 0)
    with pytest.raises(AttributeError):
        run.run = 2


def test_levels_outside_storage_are_remembered():
    state = SimState(0.0, 1.0, 0, {}, {})
    state.set("T", "total", 5.0)
    state.begin_step()
    state.set("T", "total", 9.0)
    assert state.get_step_start("T", "total") == 5.0 and state.get("T", "total") == 9.0


@pytest.mark.parametrize("cls", [Reach, *NEW_TYPES])
def test_an_element_with_a_level_is_a_stock(cls):
    """Or the level would count as a flow, and a formula that reads it could make a loop."""
    assert cls("E").is_stock() == (len(cls.LEVEL_PORTS) > 0)


class Recorder(FieldElement):
    """Notes in LOG what the runner calls."""
    CATEGORY = ElementCategory.INPUT
    FIELDS = (Field("days", "Days", "number", 1),)
    LOG: list = []

    def _define_ports(self):
        self._add_output_port("value", "-", "")

    def check_run(self, settings):
        if settings.dt <= self.days:
            return []
        return [ValidationError("X", self.id, f"'{self.name}': too long a step")]

    def prepare_run(self, run):
        self.LOG.append((self.name, "prepare", run.n_steps, dict(run.name_to_id)[self.name.lower()] == self.id))

    def initialise(self, state):
        self.LOG.append((self.name, "initialise", state.run.run, state.memory == {}))

    def start_step(self, state):
        self.LOG.append((self.name, "start", state.step))
        state.set(self.id, "value", state.t)

    def compute(self, state, connections_in):
        self.LOG.append((self.name, "compute", state.step))
        if not self.READY_AT_START:
            state.set(self.id, "value", state.t)


class ReadyRecorder(Recorder):
    READY_AT_START = True


def test_order_of_calls(monkeypatch):
    monkeypatch.setattr(Recorder, "LOG", [])
    graph = ModelGraph()
    plain, ready, unused = Recorder("A"), ReadyRecorder("B"), Recorder("Unused")
    for element in (plain, ready, unused):
        graph.add_element(element)
    assert run_graph(graph, run_settings(2), [(plain, "value"), (ready, "value")]) == [[0, 1]] * 2
    log = Recorder.LOG
    assert sorted(log[:2]) == [("A", "prepare", 2, True), ("B", "prepare", 2, True)]
    assert sorted(log[2:4]) == [("A", "initialise", 0, True), ("B", "initialise", 0, True)]
    for step in (0, 1):     # only what is ready at the start is asked at the start
        start, *computed = log[4 + 3 * step:7 + 3 * step]
        assert start == ("B", "start", step)
        assert sorted(computed) == [("A", "compute", step), ("B", "compute", step)]


def test_an_element_can_refuse_the_settings():
    graph = ModelGraph()
    recorder, unused, broken = Recorder("A"), Recorder("Unused"), Recorder("Broken", days="x")
    for element in (recorder, unused):
        graph.add_element(element)
    with pytest.raises(SimulationError) as error:
        run_graph(graph, run_settings(2, 1.5), [(recorder, "value")])
    assert [e.message for e in error.value.errors] == ["'A': too long a step"]
    assert ModelValidator(graph).validate_all() == []      # without settings there is nothing to refuse

    # One with a bad value is named for that, and not asked about the run
    graph.add_element(broken)
    with pytest.raises(SimulationError) as error:
        run_graph(graph, run_settings(2, 1.5), [(broken, "value")])
    assert [e.message for e in error.value.errors] == [
        "'A': too long a step", "'Broken': Days must be a number"]


def test_two_runs_do_not_disturb_each_other():
    graph, plot = ModelGraph(), TimeHistoryResult("Plot")
    rain = TimeSeries("Rain", data=[[0, 1], [1, 2], [2, 4], [3, 8]])
    lag, total = Lag("L", days=2, starting_value=5), RunningTotal("T")
    lake = Reservoir("Lake", bathymetry=[[0, 0], [10, 100]])
    x = Expression("X", "L + T + Lake.level")
    for element in (rain, lag, total, lake, x, plot):
        editing.add(graph, element)
    editing.link(graph, rain.id, "value", lag.id, "input")
    editing.link(graph, lag.id, "value", total.id, "rate")
    editing.link(graph, rain.id, "value", lake.id, "inflow")
    for n, element in enumerate((x, lag, total), 1):
        editing.link(graph, element.id, editing.main_output(element), plot.id, f"series_{n}")

    before = copy.deepcopy([vars(lag), vars(total)])
    first, second = (
        [list(results.get_series(element.id, editing.main_output(element))) for element in (x, lag, total)]
        for results in (SimulationRunner(graph, run_settings(4)).run() for _ in "12")
    )
    assert first == second
    assert first[1:] == [[5, 5, 1, 2], [5, 10, 11, 13]]
    assert [vars(lag), vars(total)] == before     # nothing of a run stays on the element


# ── Loops ─────────────────────────────────────────────────────────────────────

def test_loop_message_names_lag():
    graph = ModelGraph()
    x, y = Expression("X", "1"), Expression("Y", "X")
    for element in (x, y):
        editing.add(graph, element)
    x.set_formula("A")
    ending = ("Put a Lag between them to break the loop. If the element after the Lag has a formula, "
              "use the Lag in the formula.")
    with pytest.raises(editing.EditError) as error:
        editing.link(graph, y.id, "value", x.id, "A")
    assert str(error.value).endswith(ending)
    assert editing.formula_problem(graph, x.id, "Y").endswith(ending)

    graph._nx_graph.add_edge(y.id, x.id)    # links cannot make this any more
    (loop,) = [e for e in ModelValidator(graph).validate_all() if "loop" in e.message]
    assert sentences(loop.message, loop.suggestion).endswith(ending)
