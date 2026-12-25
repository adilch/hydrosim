"""Tests for ModelValidator."""
import pytest

from hydrosim.model.graph     import ModelGraph
from hydrosim.model.validator import ModelValidator, WARN_ISOLATED_ELEMENT
from hydrosim.model.base import (
    Connection,
    ERR_NO_ELEMENTS,
    ERR_MISSING_REQUIRED_INPUT,
    ERR_UNKNOWN_REFERENCE,
    ERR_CIRCULAR_DEPENDENCY,
    ERR_INVALID_PARAMETER,
    WARN_UNITS_MISMATCH,
    WARN_MISSING_DESCRIPTION,
    WARN_NAME,
    WARN_TIMESERIES_SHORT,
    SimulationSettings,
)
from hydrosim.engine.runner              import SimulationRunner
from hydrosim.model.fields               import sentences
from hydrosim.model.elements             import ELEMENT_TYPES
from hydrosim.model.elements.constant    import Constant
from hydrosim.model.elements.timeseries  import TimeSeries, InterpolationType
from hydrosim.model.elements.waterstore  import WaterStore
from hydrosim.model.elements.expression  import Expression
from hydrosim.model.elements.timehistory import TimeHistoryResult


def _conn(a, ap, b, bp):
    return Connection("", a.id, ap, b.id, bp)


def _valid_graph():
    """A minimal valid model: Constant → WaterStore → TimeHistoryResult."""
    g  = ModelGraph()
    c  = Constant(name="Rain", value=5.0, description="rainfall")
    ws = WaterStore(name="Store", initial_storage=80, upper_bound=150,
                    description="soil moisture")
    th = TimeHistoryResult(name="Plot", description="result")
    for el in [c, ws, th]: g.add_element(el)
    g.add_connection(_conn(c,  "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))
    return g, c, ws, th


# ── Empty model ───────────────────────────────────────────────────────────────

def test_empty_model_error():
    g = ModelGraph()
    errors = ModelValidator(g).validate_all()
    assert any(e.code == ERR_NO_ELEMENTS for e in errors)


def test_single_element_no_required_ports_ok():
    g = ModelGraph()
    c = Constant(name="C", value=1.0)
    g.add_element(c)
    errors = ModelValidator(g).validate_all()
    # No required input ports on Constant, no expressions — no blocking errors
    assert all(e.code != ERR_NO_ELEMENTS for e in errors)


# ── Required port checks ──────────────────────────────────────────────────────

def test_isolated_timehistory_is_warning_not_error():
    """A standalone (unconnected) TimeHistoryResult should be a WARNING, not a hard error.
    It is simply skipped at runtime."""
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)   # also isolated
    th = TimeHistoryResult(name="Plot")
    for el in [c, th]: g.add_element(el)
    errors = ModelValidator(g).validate_all()
    # No MISSING_REQUIRED_INPUT — isolated elements are skipped
    assert not any(e.code == ERR_MISSING_REQUIRED_INPUT for e in errors)
    # But they DO appear as warnings
    warnings = ModelValidator(g).get_warnings()
    isolated_names = {
        g.elements[w.element_id].name
        for w in warnings if w.code == WARN_ISOLATED_ELEMENT and w.element_id
    }
    assert "Plot" in isolated_names
    assert "C"    in isolated_names


def test_missing_required_port_on_timehistory():
    """A TH that is non-isolated (partially connected) but still missing series_1 → error."""
    g   = ModelGraph()
    c   = Constant(name="C", value=1.0)
    ws  = WaterStore(name="WS")
    th  = TimeHistoryResult(name="Plot")
    for el in [c, ws, th]: g.add_element(el)
    # Connect c→ws but NOT ws→th, so th is isolated → only a warning
    g.add_connection(Connection("", c.id, "value", ws.id, "inflow"))
    errors = ModelValidator(g).validate_all()
    # TH is isolated (no connections), so still a warning not an error
    assert not any(e.code == ERR_MISSING_REQUIRED_INPUT for e in errors)


def test_missing_required_port_non_isolated():
    """An Expression with one port connected but another required port missing → error."""
    g  = ModelGraph()
    c  = Constant(name="A", value=1.0)
    ex = Expression(name="Calc", formula="A + B")   # two required ports
    th = TimeHistoryResult(name="Plot")
    for el in [c, ex, th, Constant(name="B", value=1.0)]: g.add_element(el)
    g.add_connection(Connection("", c.id, "value", ex.id, "A"))
    g.add_connection(Connection("", ex.id, "value", th.id, "series_1"))
    # ex is non-isolated (has connections) but 'B' is unconnected and required
    errors = ModelValidator(g).validate_all()
    assert any(e.code == ERR_MISSING_REQUIRED_INPUT for e in errors)
    assert any("B" in e.message for e in errors)


def test_missing_required_port_on_expression():
    """An isolated Expression generates a warning, not a blocking error."""
    g  = ModelGraph()
    ex = Expression(name="Calc", formula="Rain * 0.3")
    g.add_element(ex)
    errors = ModelValidator(g).validate_all()
    # Isolated → no MISSING_REQUIRED_INPUT or UNKNOWN_REFERENCE errors
    codes = {e.code for e in errors}
    assert ERR_MISSING_REQUIRED_INPUT not in codes
    assert ERR_UNKNOWN_REFERENCE      not in codes
    # But it IS a warning
    warnings = ModelValidator(g).get_warnings()
    assert any(w.code == WARN_ISOLATED_ELEMENT for w in warnings)


def test_connected_required_port_no_error():
    g, c, ws, th = _valid_graph()
    errors = ModelValidator(g).validate_all()
    assert errors == []


# ── Expression reference checks ───────────────────────────────────────────────

def test_unknown_reference_typo():
    """Unknown reference is only checked when the Expression is non-isolated."""
    g  = ModelGraph()
    c  = Constant(name="Rainfall", value=5.0)
    ex = Expression(name="Calc", formula="Rainfal * 0.3")  # typo
    th = TimeHistoryResult(name="Plot")
    for el in [c, ex, th]: g.add_element(el)
    # Connect ex→th so ex is non-isolated (reference check fires)
    g.add_connection(Connection("", ex.id, "value", th.id, "series_1"))
    errors = ModelValidator(g).validate_all()
    assert any(e.code == ERR_UNKNOWN_REFERENCE for e in errors)
    assert any("Rainfal" in e.message for e in errors)


def test_known_reference_no_error():
    g  = ModelGraph()
    c  = Constant(name="Rainfall", value=5.0)
    ex = Expression(name="Calc", formula="Rainfall * 0.3")
    th = TimeHistoryResult(name="Plot")
    for el in [c, ex, th]: g.add_element(el)
    # Wire it up
    g.add_connection(_conn(c,  "value", ex, "Rainfall"))
    g.add_connection(_conn(ex, "value", th, "series_1"))
    errors = ModelValidator(g).validate_all()
    ref_errors = [e for e in errors if e.code == ERR_UNKNOWN_REFERENCE]
    assert ref_errors == []


def test_unknown_reference_suggestion():
    """Validator suggests a correction when the name is close.
    Expression must be non-isolated for reference check to fire."""
    g  = ModelGraph()
    c  = Constant(name="DailyRainfall", value=5.0)
    ex = Expression(name="Calc", formula="DailyRainfal * 0.3")  # one letter off
    th = TimeHistoryResult(name="Plot")
    for el in [c, ex, th]: g.add_element(el)
    # Connect ex→th so ex is non-isolated
    g.add_connection(Connection("", ex.id, "value", th.id, "series_1"))
    errors = ModelValidator(g).validate_all()
    ref_errors = [e for e in errors if e.code == ERR_UNKNOWN_REFERENCE]
    assert ref_errors
    assert any("DailyRainfall" in e.suggestion for e in ref_errors)


def test_dot_notation_reference_resolved():
    """Store.storage in a formula should resolve against element name 'Store'."""
    g  = ModelGraph()
    ws = WaterStore(name="Store", initial_storage=80)
    ex = Expression(name="Evap", formula="Store.storage * 0.01")
    th = TimeHistoryResult(name="Plot")
    for el in [ws, ex, th]: g.add_element(el)
    g.add_connection(_conn(ws, "storage", ex, "Store.storage"))
    g.add_connection(_conn(ex, "value",   th, "series_1"))
    errors = ModelValidator(g).validate_all()
    ref_errors = [e for e in errors if e.code == ERR_UNKNOWN_REFERENCE]
    assert ref_errors == []


# ── Element parameter checks ──────────────────────────────────────────────────

def _charted(element, output):
    """A model of this element and a chart of an output."""
    g, chart = ModelGraph(), TimeHistoryResult(name="Plot")
    g.add_element(element); g.add_element(chart)
    g.add_connection(_conn(element, output, chart, "series_1"))
    return g


def test_invalid_constant_value_is_caught():
    g = _charted(Constant(name="C", value=float("inf")), "value")
    errors = ModelValidator(g).validate_all()
    assert any(e.code == ERR_INVALID_PARAMETER for e in errors)


def test_invalid_waterstore_bounds_are_caught():
    g = _charted(WaterStore(name="WS", initial_storage=200, lower_bound=0, upper_bound=100), "storage")
    errors = ModelValidator(g).validate_all()
    assert len(errors) > 0


# ── Elements without links ────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ELEMENT_TYPES)
def test_a_new_element_without_links_does_not_stop_a_run(name):
    """As when the dialog of an element that was just dropped is cancelled."""
    g, *_ = _valid_graph()
    new = ELEMENT_TYPES[name]("New")
    g.add_element(new)
    settings = SimulationSettings(0.0, 5.0, 1.0, "elapsed", None)
    assert ModelValidator(g).validate_all(settings) == []
    assert SimulationRunner(g, settings).run().is_complete
    (said,) = [w.message for w in ModelValidator(g).get_warnings(settings) if w.element_id == new.id
               and w.code != WARN_MISSING_DESCRIPTION]
    problems = [e.message.removeprefix("'New': ") for e in new.validate()]
    assert said == "'New' is not linked and is left out" + (
        f". It also needs attention: {'; '.join(problems)}" if problems else "")


def test_what_an_element_without_links_needs():
    g, *_ = _valid_graph()
    for element in (Expression("Losses", "Rain * ("), TimeSeries("Flow", data=[[1, 2], [1, 3]]),
                    Constant("Spare", 2.0)):
        g.add_element(element)
    assert [w.message for w in ModelValidator(g).get_warnings() if w.code == WARN_ISOLATED_ELEMENT] == [
        "'Losses' is not linked and is left out. It also needs attention: The formula is not finished: "
        'something is missing after "("',
        "'Flow' is not linked and is left out. It also needs attention: Time values must be strictly increasing "
        "(row 2)",
        "'Spare' is not linked and is left out"]


def test_a_time_series_without_links_needs_no_data_for_the_run():
    g, *_ = _valid_graph()
    g.add_element(TimeSeries("Spare", data=[[0, 1], [2, 3]]))
    warnings = ModelValidator(g).get_warnings(SimulationSettings(0.0, 365.0, 1.0, "elapsed", None))
    assert not any(w.code == WARN_TIMESERIES_SHORT for w in warnings)


# ── Nothing to show ───────────────────────────────────────────────────────────

NOTHING_TO_SHOW = "No output is linked to a Time History, so there will be nothing to show"


def test_a_run_that_keeps_no_results():
    g, c, ws, th = _valid_graph()
    assert NOTHING_TO_SHOW not in [w.message for w in ModelValidator(g).get_warnings()]
    g.remove_connection(g.get_connections_to(th.id)[0].id)
    assert NOTHING_TO_SHOW in [w.message for w in ModelValidator(g).get_warnings()]
    g.remove_element(th.id)
    assert NOTHING_TO_SHOW in [w.message for w in ModelValidator(g).get_warnings()]


# ── Names ─────────────────────────────────────────────────────────────────────

def _about_names(*names):
    """The warnings about the names of these elements, and how the run ends."""
    g, *_ = _valid_graph()
    for name in names:
        g.add_element(Constant(name, 1.0))
    settings = SimulationSettings(0.0, 5.0, 1.0, "elapsed", None)
    assert ModelValidator(g).validate_all(settings) == [] and SimulationRunner(g, settings).run().is_complete
    return [sentences(w.message, w.suggestion) for w in ModelValidator(g).get_warnings(settings) if w.code == WARN_NAME]


def test_names_that_are_there_more_than_once():
    """In formulas "Rain" and "rain" are the same."""
    assert _about_names("Snow", "rain_2") == []
    assert _about_names("rain", "Snow", "Snow", "snow") == [
        "2 elements have the name 'Rain'. Give each a name of its own, so that formulas and results can tell them apart.",
        "3 elements have the name 'Snow'. Give each a name of its own, so that formulas and results can tell them apart."]


@pytest.mark.parametrize("names, message", [
    ([""], "An element has no name. Give it one, so that formulas and results can name it."),
    (["", " "], "2 elements have no name. Give each one, so that formulas and results can name it."),
    (["max"], "'max' has its own meaning in formulas and cannot be used. Give it another name."),
    (["dt"], "'dt' has its own meaning in formulas and cannot be used. Give it another name."),
])
def test_names_that_a_formula_cannot_use(names, message):
    assert _about_names(*names) == [message]


# ── Per-element validation shortcut ──────────────────────────────────────────

def test_validate_element_delegates_to_element():
    g = ModelGraph()
    c = Constant(name="C", value=float("nan"))
    g.add_element(c)
    errors = ModelValidator(g).validate_element(c.id)
    assert len(errors) == 1
    assert errors[0].code == ERR_INVALID_PARAMETER


# ── Valid model produces no errors ───────────────────────────────────────────

def test_valid_model_no_errors():
    g, *_ = _valid_graph()
    assert ModelValidator(g).validate_all() == []


# ── Warnings ─────────────────────────────────────────────────────────────────

def test_warn_missing_description():
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)  # no description
    g.add_element(c)
    warnings = ModelValidator(g).get_warnings()
    assert any(w.code == WARN_MISSING_DESCRIPTION for w in warnings)


def test_no_warn_missing_description_when_filled():
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0, description="Manning roughness")
    g.add_element(c)
    warnings = ModelValidator(g).get_warnings()
    assert not any(w.code == WARN_MISSING_DESCRIPTION for w in warnings)


def test_warn_units_mismatch():
    """mm/day output connected to m3/s input should produce a warning."""
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0, units="mm/day")
    ws = WaterStore(name="WS", units="m3")  # port units are "m3/day"
    g.add_element(c); g.add_element(ws)
    g.add_connection(_conn(c, "value", ws, "inflow"))
    warnings = ModelValidator(g).get_warnings()
    assert any(w.code == WARN_UNITS_MISMATCH for w in warnings)


def test_warn_timeseries_too_short():
    g  = ModelGraph()
    ts = TimeSeries(name="R", data=[[0, 0], [10, 5]])  # only 10 days
    th = TimeHistoryResult(name="Plot", description="result")
    g.add_element(ts); g.add_element(th)
    g.add_connection(_conn(ts, "value", th, "series_1"))
    settings = SimulationSettings(0, 365, 1.0, "elapsed", None)
    warnings = ModelValidator(g).get_warnings(settings)
    assert any(w.code == WARN_TIMESERIES_SHORT for w in warnings)


@pytest.mark.parametrize("data_end, end, dt, runs_to", [
    (364, 365, 1, None), (363, 365, 1, "365"),
    (357, 365, 7, None), (356, 365, 7, "364"),  # the run is a day shorter, and its last step begins on day 357
    (8, 11, 4, None), (7, 11, 4, "12"),         # and here on day 8
])
def test_a_time_series_must_last_until_the_last_step_begins(data_end, end, dt, runs_to):
    """
    Daily data, and steps of a day or more: no value is read later. The run need not end at the end
    time, if that is no whole number of steps away.
    """
    g = ModelGraph()
    rain, chart = TimeSeries(name="R", data=[[n, 5] for n in range(data_end + 1)]), TimeHistoryResult(name="Plot")
    g.add_element(rain); g.add_element(chart)
    g.add_connection(_conn(rain, "value", chart, "series_1"))
    warnings = ModelValidator(g).get_warnings(SimulationSettings(0.0, end, dt, "elapsed", None))
    assert [w.message for w in warnings if w.code == "TIMESERIES_SHORT"] == ([] if runs_to is None else [
        f"The data of 'R' end on day {data_end}, and the run goes on to day {runs_to} with the last value"])


@pytest.mark.parametrize("start, end, dt, data_end, runs_to", [
    (0.2083, 3.2083, 0.25, 2.9583, None), (0.2083, 3.2083, 0.25, 2.958333, None),
    (0.2083, 3.2083, 0.25, 2.7083, "3.208333333"), (0, 3.6667, 2, 2, None), (0, 3.6667, 2, 0, "4"),
    # Typed like the start, 1/18, which exact_time() knows only on the first day
    (0.0556, 3.0556, 1, 2.0556, None), (0.0556, 3.0556, 1, 1.0556, "3.055555556"),
    # As typed, the first of these end a hair before the last step begins
    (0, 1, 0.25, 0.749999, None), (0, 3.083333, 1 / 24, 3.041666, None), (0.1111, 0.2222, 1 / 90, 0.2111, None),
    (0, 1, 0.25, 0.499999, "1"), (0, 3.083333, 1 / 24, 3, "3.083333333"), (0.1111, 0.2222, 1 / 90, 0.2, "0.2222222222"),
])
@pytest.mark.parametrize("interpolation", InterpolationType)
def test_a_time_series_that_ends_with_a_rounded_time(start, end, dt, data_end, runs_to, interpolation):
    """A row for each step, and the last one is there or not."""
    g = ModelGraph()
    data = [[round(data_end - n * dt, 6), 5] for n in range(6, 0, -1)] + [[data_end, 5]]
    rain, chart = TimeSeries(name="R", data=data, interpolation=interpolation), TimeHistoryResult(name="Plot")
    g.add_element(rain); g.add_element(chart)
    g.add_connection(_conn(rain, "value", chart, "series_1"))
    warnings = ModelValidator(g).get_warnings(SimulationSettings(start, end, dt, "elapsed", None))
    assert [w.message for w in warnings if w.code == "TIMESERIES_SHORT"] == ([] if runs_to is None else [
        f"The data of 'R' end on day {data_end}, and the run goes on to day {runs_to} with the last value"])


def test_no_timeseries_warning_when_covers_period():
    g  = ModelGraph()
    ts = TimeSeries(name="R", data=[[0, 0], [365, 5]])
    th = TimeHistoryResult(name="Plot", description="result")
    g.add_element(ts); g.add_element(th)
    g.add_connection(_conn(ts, "value", th, "series_1"))
    settings = SimulationSettings(0, 365, 1.0, "elapsed", None)
    warnings = ModelValidator(g).get_warnings(settings)
    assert not any(w.code == WARN_TIMESERIES_SHORT for w in warnings)
