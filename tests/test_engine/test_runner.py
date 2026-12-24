"""Tests for SimulationRunner — includes the critical integration tests."""
import math
import threading
from datetime import date, timedelta
from fractions import Fraction

import pytest
import numpy as np

from hydrosim.model.graph    import ModelGraph
from hydrosim.model.base     import Connection, SimulationSettings, SimulationError, SimulationAborted
from hydrosim.engine.runner  import SimulationRunner
from hydrosim.model.elements import (
    Constant, TimeSeries, WaterStore, Expression, Lag, LookupTable, Routing, RunningTotal, Schedule,
    TimeHistoryResult)
from hydrosim.model.base import InterpolationType, TimeSeriesType


def _conn(a, ap, b, bp):
    return Connection("", a.id, ap, b.id, bp)


def _settings(end=10, dt=1.0):
    return SimulationSettings(0.0, float(end), dt, "elapsed", None)


def _simple_graph(inflow=5.0, initial=100.0, upper=200.0):
    """Constant(inflow) → WaterStore → TimeHistoryResult"""
    g  = ModelGraph()
    c  = Constant(name="Rain", value=inflow, description="inflow")
    ws = WaterStore(name="Store", initial_storage=initial,
                    lower_bound=0, upper_bound=upper,
                    units="mm", description="storage")
    th = TimeHistoryResult(name="Plot", description="result")
    for el in [c, ws, th]: g.add_element(el)
    g.add_connection(_conn(c,  "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))
    return g, c, ws, th


# ── Basic simulation ──────────────────────────────────────────────────────────

def test_simple_run_final_storage():
    """inflow=5/day, initial=100, 10 steps → final=150"""
    g, c, ws, th = _simple_graph(inflow=5.0, initial=100.0)
    results = SimulationRunner(g, _settings(end=10)).run()

    series = results.get_series_by_name("Store", "storage")
    assert results.is_complete
    assert series[-1] == pytest.approx(150.0, abs=1e-9)
    assert len(series) == 10


def test_storage_grows_monotonically():
    g, *_ = _simple_graph(inflow=3.0, initial=50.0)
    results = SimulationRunner(g, _settings(end=5)).run()
    series  = results.get_series_by_name("Store", "storage")
    for i in range(1, len(series)):
        assert series[i] >= series[i - 1]


def test_zero_inflow_storage_unchanged():
    g, c, ws, th = _simple_graph(inflow=0.0, initial=80.0)
    results = SimulationRunner(g, _settings(end=10)).run()
    series  = results.get_series_by_name("Store", "storage")
    assert np.allclose(series, 80.0)


def test_results_shape():
    g, *_ = _simple_graph()
    results = SimulationRunner(g, _settings(end=365)).run()
    series  = results.get_series_by_name("Store", "storage")
    assert len(series) == 365
    assert len(results.timesteps) == 365


# ── Expression element in chain ───────────────────────────────────────────────

def test_simulation_with_expression():
    """Constant(10) → Expression(Rain * 0.3) → WaterStore(0) → 5 days → 15"""
    g  = ModelGraph()
    c  = Constant(name="Rain",   value=10.0, description="rain")
    ex = Expression(name="Runoff", formula="Rain * 0.3",
                    output_units="mm/day", description="runoff")
    ws = WaterStore(name="Store", initial_storage=0,
                    lower_bound=0, description="store")
    th = TimeHistoryResult(name="Plot", description="plot")
    for el in [c, ex, ws, th]: g.add_element(el)
    g.add_connection(_conn(c,  "value", ex, "Rain"))
    g.add_connection(_conn(ex, "value", ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))

    results = SimulationRunner(g, _settings(end=5)).run()
    series  = results.get_series_by_name("Store", "storage")
    assert series[-1] == pytest.approx(15.0, abs=1e-6)


def test_expression_with_t_variable():
    """Expression uses t; output should change each step."""
    g  = ModelGraph()
    ex = Expression(name="TimeVal", formula="t * 2.0",
                    output_units="-", description="time×2")
    th = TimeHistoryResult(name="Plot", description="plot")
    g.add_element(ex); g.add_element(th)
    g.add_connection(_conn(ex, "value", th, "series_1"))

    results = SimulationRunner(g, _settings(end=5)).run()
    series  = results.get_series_by_name("TimeVal", "value")
    # t=0,1,2,3,4 → values 0,2,4,6,8
    expected = [0.0, 2.0, 4.0, 6.0, 8.0]
    assert np.allclose(series, expected)


# ── TimeSeries element ────────────────────────────────────────────────────────

def test_simulation_with_timeseries():
    """TimeSeries → WaterStore: storage should match cumulative rainfall."""
    data = [[float(i), float(i)] for i in range(10)]  # value = day number
    g  = ModelGraph()
    ts = TimeSeries(name="Rain", data=data,
                    interpolation=InterpolationType.STEP,
                    description="rain")
    ws = WaterStore(name="Store", initial_storage=0,
                    lower_bound=0, description="store")
    th = TimeHistoryResult(name="Plot", description="plot")
    for el in [ts, ws, th]: g.add_element(el)
    g.add_connection(_conn(ts, "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))

    results = SimulationRunner(g, _settings(end=5)).run()
    series  = results.get_series_by_name("Store", "storage")
    # Steps 0..4: inflow = 0,1,2,3,4 → storage = 0,1,3,6,10
    assert series[-1] == pytest.approx(10.0, abs=1e-6)


# ── WaterStore overflow / water balance ───────────────────────────────────────

def test_overflow_tracked_in_results():
    g  = ModelGraph()
    c  = Constant(name="Rain", value=10.0, description="rain")
    ws = WaterStore(name="Store", initial_storage=195,
                    lower_bound=0, upper_bound=200, description="store")
    th = TimeHistoryResult(name="Plot", description="plot")
    for el in [c, ws, th]: g.add_element(el)
    g.add_connection(_conn(c,  "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))
    # Also track overflow
    g.add_connection(_conn(ws, "overflow", th, "series_2"))

    results = SimulationRunner(g, _settings(end=5)).run()
    overflow = results.get_series_by_name("Store", "overflow")
    assert overflow.sum() > 0


def test_water_balance_closes_over_365_days():
    """
    Strict water balance test: ΔS == (inflow - outflow - overflow + deficit) * dt
    over 365 daily steps. Error must be < 1e-6 of total inflow.
    """
    rng  = np.random.default_rng(42)
    data = [[float(i), max(0.0, rng.normal(3.0, 2.0))] for i in range(366)]

    g  = ModelGraph()
    ts = TimeSeries(name="Rain", data=data,
                    interpolation=InterpolationType.STEP, description="rain")
    ws = WaterStore(name="Store", initial_storage=80,
                    lower_bound=0, upper_bound=150, units="mm", description="store")
    th = TimeHistoryResult(name="Plot", description="plot")
    for el in [ts, ws, th]: g.add_element(el)
    g.add_connection(_conn(ts, "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))
    # Track overflow and deficit too
    g.add_connection(_conn(ws, "overflow", th, "series_2"))
    g.add_connection(_conn(ws, "deficit",  th, "series_3"))

    results = SimulationRunner(g, _settings(end=365)).run()
    storage  = results.get_series_by_name("Store",   "storage")
    overflow = results.get_series_by_name("Store",   "overflow")
    deficit  = results.get_series_by_name("Store",   "deficit")
    rain     = [row[1] for row in data[:365]]

    delta_s   = storage[-1] - 80.0
    total_in  = sum(rain)
    net_flux  = sum(rain) - overflow.sum() + deficit.sum()
    balance_err = abs(delta_s - net_flux)
    assert balance_err < 1e-6 * max(total_in, 1.0), \
        f"Water balance error {balance_err:.2e} exceeds threshold"


# ── Multiple series in TimeHistoryResult ─────────────────────────────────────

def test_multiple_series_tracked():
    g, c, ws, th = _simple_graph()
    g.add_connection(_conn(ws, "overflow", th, "series_2"))

    results = SimulationRunner(g, _settings(end=5)).run()
    storage  = results.get_series_by_name("Store", "storage")
    overflow = results.get_series_by_name("Store", "overflow")
    assert len(storage)  == 5
    assert len(overflow) == 5


# ── Progress callback ─────────────────────────────────────────────────────────

def test_progress_callback_called():
    g, *_ = _simple_graph()
    progress_values = []
    SimulationRunner(g, _settings(end=10)).run(
        progress_callback=lambda p: progress_values.append(p)
    )
    assert len(progress_values) == 10
    assert progress_values[-1] == pytest.approx(1.0)
    assert progress_values[0]  == pytest.approx(0.1)


# ── Stop signal ───────────────────────────────────────────────────────────────

def test_stop_aborts_run():
    """
    stop() via progress_callback aborts simulation deterministically.
    We call stop() inside the callback once progress > 10%.
    """
    g  = ModelGraph()
    c  = Constant(name="Rain", value=1.0, description="rain")
    ws = WaterStore(name="Store", initial_storage=0,
                    upper_bound=None, description="store")
    th = TimeHistoryResult(name="Plot", description="plot")
    for el in [c, ws, th]: g.add_element(el)
    g.add_connection(_conn(c,  "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))

    runner = SimulationRunner(g, _settings(end=1000))

    def _stop_at_10pct(progress: float) -> None:
        if progress >= 0.10:
            runner.stop()

    with pytest.raises(SimulationAborted) as exc_info:
        runner.run(progress_callback=_stop_at_10pct)

    # Should have stopped well before 100%
    assert exc_info.value.step < 1000


# ── Validation failures ───────────────────────────────────────────────────────

def test_invalid_model_raises_simulation_error():
    """Empty model → SimulationError before any timestep runs."""
    g = ModelGraph()
    with pytest.raises(SimulationError):
        SimulationRunner(g, _settings()).run()


def test_missing_required_port_raises():
    """A non-isolated Expression with an unconnected required port → SimulationError."""
    g  = ModelGraph()
    c  = Constant(name="A", value=1.0, description="d")
    ex = Expression(name="Calc", formula="A + B", description="d")  # B never connected
    th = TimeHistoryResult(name="Plot", description="plot")
    for el in [c, ex, th]: g.add_element(el)
    # Connect A and ex→th (non-isolated) but leave B disconnected
    g.add_connection(Connection("", c.id, "value", ex.id, "A"))
    g.add_connection(Connection("", ex.id, "value", th.id, "series_1"))
    with pytest.raises(SimulationError):
        SimulationRunner(g, _settings()).run()


# ── ResultsStore interface ────────────────────────────────────────────────────

def test_results_export_dataframe():
    g, *_ = _simple_graph()
    results = SimulationRunner(g, _settings(end=5)).run()
    df = results.export_dataframe()
    assert "time_days" in df.columns
    assert len(df) == 5
    # Should have a column for Store.storage
    storage_col = [c for c in df.columns if "storage" in c]
    assert len(storage_col) == 1


def test_results_get_all_series():
    g, *_ = _simple_graph()
    results = SimulationRunner(g, _settings(end=5)).run()
    all_s   = results.get_all_series()
    assert "Store" in all_s
    assert "storage" in all_s["Store"]


def test_get_series_not_tracked_raises():
    g, c, ws, th = _simple_graph()
    results = SimulationRunner(g, _settings(end=5)).run()
    with pytest.raises(KeyError):
        results.get_series(c.id, "value")   # Constant is not tracked (not in TH)


# ── Sub-daily timestep ────────────────────────────────────────────────────────

def test_hourly_timestep():
    """dt=1/24 (hourly), run 1 day → 24 steps."""
    g, c, ws, th = _simple_graph(inflow=24.0, initial=0.0, upper=10000.0)
    s = SimulationSettings(0.0, 1.0, 1.0/24, "elapsed", None)
    results = SimulationRunner(g, s).run()
    series  = results.get_series_by_name("Store", "storage")
    assert len(series) == 24
    # 24 steps × 24 mm/day × (1/24) day/step = 24 mm total
    assert series[-1] == pytest.approx(24.0, abs=1e-6)


# ── A run that is no whole number of steps ────────────────────────────────────

def test_data_is_read_at_the_start_of_each_step():
    """A year in steps of 30 days: the 12th begins on day 330, and what is exported says so."""
    g = ModelGraph()
    day   = TimeSeries(name="Day", data=[[0, 0], [365, 365]], interpolation=InterpolationType.LINEAR)
    month = LookupTable("Month", read_with="month", points=[[m, m] for m in range(1, 13)])
    total = RunningTotal("Total")
    chart = TimeHistoryResult(name="Plot")
    for element in (day, month, total, chart): g.add_element(element)
    g.add_connection(_conn(month, "value", total, "rate"))
    for n, element in enumerate((day, month, total), 1):
        g.add_connection(_conn(element, list(element.output_ports)[0], chart, f"series_{n}"))
    settings = SimulationSettings(0.0, 365.0, 30.0, "calendar", date(2023, 1, 1))
    shown = SimulationRunner(g, settings).run().export_dataframe()
    days  = [30 * step for step in range(12)]
    assert list(shown["time_days"]) == days and list(shown["Day.value"]) == pytest.approx(days)
    # 1 and 31 January, 2 March, 1 April, 1 and 31 May, 30 June, 30 July, 29 August ...
    assert list(shown["Month.value"]) == [1, 1, 3, 4, 5, 5, 6, 7, 8, 9, 10, 11]


# ── Every day begins on time, also if the time step is rounded ────────────────

MINUTES = {0.041666: 60, 0.041667: 60, 0.333333: 480, 0.083333: 120, 0.020833: 30, 0.166667: 240,
           0.666667: 960, 0.010417: 15, 0.208333: 300, 0.000694: 1,
           0.3333: 480, 0.33333: 480, 0.0417: 60, 0.0833: 120, 0.0208: 30}
MEANT   = {typed: Fraction(minutes, 1440) for typed, minutes in MINUTES.items()} | {
    0.142857: Fraction(1, 7), 0.071428: Fraction(1, 14), 0.090909: Fraction(1, 11), 0.7: Fraction(7, 10),
    0.1429: Fraction(1, 7)}
STARTS  = [(0, None), (100, None), (0, date(2021, 3, 1))]


def _run_days(first_date, years):
    return (first_date.replace(year=first_date.year + years) - first_date).days if first_date else 365 * years


def _on_time(begin, end, first, lasts, every):
    """
    The part of each step in which a schedule is on, if it is on at all, and how often it has
    begun. All times are whole numbers of a small unit, so nothing is rounded.
    """
    times   = np.maximum(0, (begin - first) // every)
    covered = sum(np.maximum(0, np.minimum(end, at + lasts) - np.maximum(begin, at))
                  for at in (first + times * every, first + (times + 1) * every))
    return covered / (end - begin), covered > 0, np.maximum(0, (end - 1 - first) // every + 1)


@pytest.mark.parametrize("typed, years", [(typed, 1) for typed in MEANT if typed != 0.000694] + [
    (0.041666, 10), (0.041667, 10), (0.142857, 10), (0.7, 10), (0.333333, 100), (0.666667, 100),
    (0.0417, 10), (0.3333, 10), (0.1429, 10)])
@pytest.mark.parametrize("start, first_date", STARTS)
def test_every_day_begins_on_time(typed, years, start, first_date):
    """Step 24 at 0.041666 is on day 1, and not a hair before it, where the data of day 0 still hold."""
    g     = ModelGraph()
    days  = _run_days(first_date, years)
    daily = TimeSeries(name="Daily", data=[[d, d] for d in range(start, start + days + 1)])
    month = LookupTable("Month", read_with="month", points=[[m, m] for m in range(1, 13)])
    pump  = Schedule("Pump", first_day=start, lasts=0.25, repeats=True, every=1)
    gate  = Schedule("Gate", first_day=start + 2, lasts=1, repeats=True, every=7)
    chart = TimeHistoryResult(name="Plot")
    for element in (daily, month, pump, gate, chart): g.add_element(element)
    ports = [(daily, "value"), (month, "value")] + [
        (schedule, port) for schedule in (pump, gate) for port in ("value", "on", "count")]
    for n, (element, port) in enumerate(ports, 1):
        g.add_connection(_conn(element, port, chart, f"series_{n}"))
    mode    = "calendar" if first_date else "elapsed"
    results = SimulationRunner(g, SimulationSettings(start, start + days, typed, mode, first_date)).run()
    shown   = [results.get_series(element.id, port) for element, port in ports]

    # What it must be. The unit is a part of a day of which every time here is a whole number
    step  = MEANT[typed]
    a_day = math.lcm(step.denominator, 4)
    begin = np.arange(round(days / step)) * int(step * a_day)
    end   = begin + int(step * a_day)
    day   = begin // a_day
    dates = [first_date + timedelta(d) if first_date else date(2001, 1, 1) + timedelta((start + d) % 365)
             for d in range(days)]

    expected = [start + day, np.array([d.month for d in dates])[day],
                *_on_time(begin, end, 0, a_day // 4, a_day), *_on_time(begin, end, 2 * a_day, a_day, 7 * a_day)]
    for (element, port), series, right in zip(ports, shown, expected):
        # Only the value of a schedule is a quotient, which can have other last digits
        miss = 1e-9 if element in (pump, gate) and port == "value" else 0
        assert len(series) == len(right) and np.abs(series - right).max() <= miss, (element.name, port)


@pytest.mark.parametrize("typed", MEANT)
@pytest.mark.parametrize("start, first_date", STARTS)
def test_every_step_of_a_long_run_is_in_its_day(typed, start, first_date):
    """Not one of 876,000 hours is before the day that it is in, but for the hair that all elements allow."""
    for years in (1, 10) if typed == 0.000694 else (1, 10, 100):
        days  = _run_days(first_date, years)
        times = SimulationSettings(start, start + days, typed, "elapsed", None).timesteps
        steps = np.arange(round(days / MEANT[typed]))
        exact = start + steps * MEANT[typed].numerator // MEANT[typed].denominator
        assert np.array_equal(np.floor(times + 1e-9), exact)


# ── A run begins on time, also if its start is rounded ───────────────────────

BEGINS = {0.2083: "5/24", 0.0417: "1/24", 0.3333: "1/3", 0.6667: "2/3", 10.7083: "257/24", 0.0556: "1/18",
          0.1429: "1/7", 0.208333: "5/24", 0.666667: "2/3", 10.708333: "257/24", 100.25: "401/4"}


@pytest.mark.parametrize("start, step, years, first_date", [
    (start, step, 1, first_date) for first_date in (None, date(2021, 3, 1)) for start in BEGINS
    for step in (1, 0.25, 0.0417, 0.041667, 0.3333, 0.333333)] + [
    (start, step, 10, None) for start in (0.2083, 0.6667, 0.0556, 10.708333) for step in (0.0417, 0.333333)])
def test_a_run_with_a_rounded_start(start, step, years, first_date):
    """
    What is typed with the same decimals as the start belongs to the step that begins then: the rows
    of data, the points of a table and the first day of a schedule. Whole days are where they were.
    """
    def typed(days):
        """So many days after the start, with as many decimals."""
        return round(start + days, 6 if start in (0.208333, 0.666667, 10.708333) else 4)

    days     = _run_days(first_date, years)
    whole    = [[day, day] for day in range(days + 101)]
    same     = [[typed(day), day] for day in range(days + 1)]
    elements = [
        TimeSeries("Midnight", data=whole), LookupTable("Days", read_with="elapsed", points=whole, between="previous"),
        TimeSeries("Same", data=same), LookupTable("Hours", read_with="elapsed", points=same, between="previous"),
        LookupTable("Month", read_with="month", points=[[m, m] for m in range(1, 13)]),
        Schedule("Pump", first_day=start, lasts=0.25, repeats=True, every=1),
        Schedule("Gate", first_day=typed(3), lasts=1, repeats=True, every=7)]
    g, ports = ModelGraph(), [(element, port) for element in elements for port in element.output_ports]
    for element in elements:
        chart = TimeHistoryResult(name=f"{element.name}_Plot")
        g.add_element(element); g.add_element(chart)
        for n, port in enumerate(element.output_ports, 1):
            g.add_connection(_conn(element, port, chart, f"series_{n}"))
    settings = SimulationSettings(start, typed(days), step, "calendar" if first_date else "elapsed", first_date)
    results  = SimulationRunner(g, settings).run()
    assert (settings.start_time, settings.end_time) == (start, typed(days))

    # What it must be, in a part of a day of which every time here is a whole number
    exact, step = Fraction(BEGINS[start]), MEANT.get(step, Fraction(step))
    a_day  = math.lcm(exact.denominator, step.denominator, 4)
    first  = int(exact * a_day)
    begin  = first + np.arange(round(days / step)) * int(step * a_day)
    end    = begin + int(step * a_day)
    day    = begin // a_day
    after  = (begin - first) // a_day
    months = np.array([(first_date + timedelta(d) if first_date else date(2001, 1, 1) + timedelta(d % 365)).month
                       for d in range(days + 101)])
    expected = [day, day, after, after, months[day], *_on_time(begin, end, first, a_day // 4, a_day),
                *_on_time(begin, end, first + 3 * a_day, a_day, 7 * a_day)]

    assert results.timesteps[0] == float(exact) and len(results.timesteps) == len(begin)
    assert np.abs(results.timesteps - begin / a_day).max() < 1e-9
    for (element, port), right in zip(ports, expected, strict=True):
        miss = 1e-9 if isinstance(element, Schedule) and port == "value" else 0
        assert np.abs(results.get_series(element.id, port) - right).max() <= miss, (element.name, port)


def test_the_elements_are_told_the_exact_start(monkeypatch):
    seen = []
    monkeypatch.setattr(Constant, "initialise", lambda self, state: seen.append(state.t))
    SimulationRunner(_simple_graph()[0], SimulationSettings(0.2083, 3.2083, 0.25, "elapsed", None)).run()
    assert seen == [5 / 24]


# ── So do the times of the elements ───────────────────────────────────────────

@pytest.mark.parametrize("step, first, lasts, every", [
    (0.041667, 5.208333, 0.041666, 0.333333),
    (0.0417, 5.2083, 0.0417, 0.3333),
    (0.041666, 5.208333, 0.333333, 0.333333),       # all the time
    (0.0208, 0.208333, 0.0833, 1),
    (0.333333, 1.666667, 0.333333, 7),
    (0.142857, 0.142857, 0.285714, 1),              # 2/7 is no such time, and stays as typed
    (0.125, -0.208333, 0.0417, 0.1667),
    (1, 2.37, 0.41, 3.01),                          # as typed
])
@pytest.mark.parametrize("years", [1, 10])
def test_a_schedule_with_rounded_times(step, first, lasts, every, years):
    """5.208333, 0.333333 and 0.041666 days are each a hair off, and all three meet the steps."""
    meant = {5.208333: "125/24", 5.2083: "125/24", 0.208333: "5/24", 1.666667: "5/3", -0.208333: "-5/24",
             0.041666: "1/24", 0.0417: "1/24", 0.041667: "1/24", 0.0208: "1/48", 0.0833: "1/12", 0.1667: "1/6",
             0.333333: "1/3", 0.3333: "1/3", 0.142857: "1/7"}
    exact = [Fraction(meant.get(typed, str(typed))) for typed in (step, first, lasts, every)]
    unit  = math.lcm(*(time.denominator for time in exact))
    step_units, *times = (int(time * unit) for time in exact)

    g        = ModelGraph()
    schedule = Schedule("Pump", first_day=first, lasts=lasts, repeats=True, every=every)
    chart    = TimeHistoryResult(name="Plot")
    for element in (schedule, chart): g.add_element(element)
    before   = schedule.to_dict()
    ports    = ("value", "on", "count")
    for n, port in enumerate(ports, 1):
        g.add_connection(_conn(schedule, port, chart, f"series_{n}"))
    results  = SimulationRunner(g, _settings(365 * years, step)).run()
    assert schedule.to_dict() == before     # the file and the dialog keep what was typed

    begin = np.arange(len(results.timesteps)) * step_units
    for port, right in zip(ports, _on_time(begin, begin + step_units, *times)):
        series = results.get_series(schedule.id, port)
        assert np.abs(series - right).max() <= (1e-9 if port == "value" else 0), port


@pytest.mark.parametrize("typed, step, steps", [
    (0.041666, 0.041667, 1), (0.0417, 0.041666, 1), (0.0833, 0.0417, 2), (0.3333, 0.041667, 8),
    (5.208333, 0.041666, 125), (0.142857, 0.1429, 1), (1.6667, 0.3333, 5), (3, 1, 3)])
@pytest.mark.parametrize("years", [1, 10])
def test_a_delay_with_a_rounded_time(typed, step, steps, years):
    """A delay of one step lets nothing through at once, and one of 125 steps ends with a step."""
    g     = ModelGraph()
    now   = Expression("Now", "t + 1")
    lag   = Lag("Late", days=typed)
    reach = Routing("Reach", days=typed)
    chart = TimeHistoryResult(name="Plot")
    for element in (now, lag, reach, chart): g.add_element(element)
    g.add_connection(_conn(now, "value", lag, "input"))
    g.add_connection(_conn(now, "value", reach, "inflow"))
    for n, (element, port) in enumerate(((lag, "value"), (reach, "outflow")), 1):
        g.add_connection(_conn(element, port, chart, f"series_{n}"))
    before  = [lag.to_dict(), reach.to_dict()]
    results = SimulationRunner(g, _settings(365 * years, step)).run()
    assert [lag.to_dict(), reach.to_dict()] == before

    expected = np.concatenate([np.zeros(steps), results.timesteps[:-steps] + 1])
    assert np.array_equal(results.get_series(lag.id, "value"), expected)
    assert np.array_equal(results.get_series(reach.id, "outflow"), expected)


# ── Results that come back as data ────────────────────────────────────────────

@pytest.mark.parametrize("typed", [typed for typed in MEANT if typed != 0.000694])
@pytest.mark.parametrize("years", [1, 10])
def test_exported_times_have_six_decimals(typed, years):
    """Hour 2 is exported as day 0.083333 and hour 1 as 0.041667, a hair after the hour begins."""
    times = _settings(365 * years, typed).timesteps
    g     = ModelGraph()
    again = TimeSeries("Again", data=[[float(f"{t:.6f}"), n] for n, t in enumerate(times)])
    chart = TimeHistoryResult(name="Plot")
    for element in (again, chart): g.add_element(element)
    g.add_connection(_conn(again, "value", chart, "series_1"))
    results = SimulationRunner(g, _settings(365 * years, typed)).run()
    assert np.array_equal(results.get_series(again.id, "value"), np.arange(len(times)))
