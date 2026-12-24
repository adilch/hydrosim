"""Rain Generator: made-up rain for each day, whatever the time step."""
import math
from datetime import date, timedelta

import numpy as np
import pytest
from scipy import stats

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.base import RunInfo, SimState, SimulationError, SimulationSettings
from hydrosim.model.elements import RainGenerator, TimeHistoryResult
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import run_element, run_graph, run_settings

USUAL = [0.2, 0.6, 8]
EVEN  = 1e30            # a shape for which every wet day has the mean


def rain_of(settings, *, seed=1, run=0, element_id="r", **parameters):
    """The values of each step in a run of its own, without a chart."""
    element = RainGenerator("Rain", element_id=element_id, **parameters)
    assert element.validate() == element.check_run(settings) == []
    state = SimState(settings.exact_start, settings.dt, 0, {}, {}, run=RunInfo(settings, {}, seed, run))
    element.initialise(state)
    values = []
    for state.step, state.t in enumerate(settings.timesteps):
        element.compute(state, {})
        values.append(state.get(element_id, "value"))
    return values


def days_of(count, start_date=None, **kw):
    return rain_of(run_settings(count, 1, start_date), **kw)


def by_month(others=USUAL, **months):
    """The table with these rows for all months but those named: Jan=[0, 0, 0]."""
    names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return [list(months.get(name, others)) for name in names]


def messages(**parameters):
    return [e.message.removeprefix("'Rain': ") for e in RainGenerator("Rain", **parameters).validate()]


# ── Rain like real rain ───────────────────────────────────────────────────────

def test_rain_of_many_days():
    rain = np.array(days_of(100_000))
    wet = rain > 0
    assert wet.mean() == pytest.approx(1 / 3, abs=0.01)
    assert wet[1:][wet[:-1]].mean() == pytest.approx(0.6, abs=0.01)
    assert wet[1:][~wet[:-1]].mean() == pytest.approx(0.2, abs=0.01)
    assert rain.mean() == pytest.approx(2.667, rel=0.03)


@pytest.mark.parametrize("shape", [0.3, 0.75, 1, 4])
def test_rain_on_wet_days_has_a_gamma_distribution(shape):
    rain = np.array(days_of(60_000, shape=shape, months=by_month([1, 1, 8])))
    assert stats.kstest(rain, stats.gamma(shape, scale=8 / shape).cdf).statistic < 0.007


def test_each_month_has_its_own_row():
    start = date(2020, 1, 1)
    rain = days_of(366, start, months=by_month(Jan=[0, 0, 0], Mar=[0, 0, 8], Apr=[1, 1, 0], May=[1, 1, 5]), shape=EVEN)
    of = {month: [] for month in range(1, 13)}
    for day, value in enumerate(rain):
        of[(start + timedelta(days=day)).month].append(value)
    assert set(of[1]) == set(of[3]) == set(of[4]) == {0}
    assert max(of[2]) > 0 and of[5] == pytest.approx([5] * 31)
    assert len(of[2]) == 29


def test_without_dates_a_year_has_365_days():
    rain = days_of(3 * 365, months=by_month([0, 0, 0], Jan=[1, 1, 5]), shape=EVEN)
    assert [day for day, value in enumerate(rain) if value] == [y * 365 + d for y in range(3) for d in range(31)]


# ── From one day to the next ──────────────────────────────────────────────────

def wet_days(start, count, **months):
    return [int(value > 0) for value in days_of(count, start, months=by_month([0, 0, 0], **months), shape=EVEN)]


def test_the_day_before_counts_across_the_change_of_the_month():
    end_of_january = date(2021, 1, 30)
    stays = [0, 1, 8]       # wet after a wet day, and dry after a dry one
    assert wet_days(end_of_january, 6, Jan=[1, 1, 8], Feb=stays) == [1] * 6
    assert wet_days(end_of_january, 6, Jan=[0, 0, 8], Feb=stays) == [0] * 6
    changes = [1, 0, 8]     # the other way round every day
    assert wet_days(end_of_january, 6, Jan=[1, 1, 8], Feb=changes) == [1, 1, 0, 1, 0, 1]
    assert wet_days(end_of_january, 6, Jan=[0, 0, 8], Feb=changes) == [0, 0, 1, 0, 1, 0]


@pytest.mark.parametrize("after_dry, after_wet, chance", [
    (0.2, 0.6, 1 / 3), (0.9, 0.1, 0.5), (1, 0, 0.5), (0, 0, 0), (0, 0.7, 0), (0, 1, 0), (1, 1, 1), (0.1, 1, 1),
    (1e-300, 1, 1), (0.3, 0.3, 0.3),
])
def test_the_first_day(after_dry, after_wet, chance):
    """As any other day. It is dry if no dry day is ever followed by rain, which leaves 0 / 0 for 0 and 1."""
    months = by_month([after_dry, after_wet, 8])
    first = [days_of(1, months=months, run=run)[0] > 0 for run in range(2000)]
    assert np.mean(first) == pytest.approx(chance, abs=0.03 if 0 < chance < 1 else 0)


def test_no_rain_on_wet_days():
    assert set(days_of(500, months=by_month([0.2, 0.6, 0]))) == {0}


# ── Days and steps ────────────────────────────────────────────────────────────

def test_parts_of_a_day_and_two_days():
    daily = days_of(400)
    parts = rain_of(run_settings(1600, 0.25))
    assert parts == [value for value in daily for _ in range(4)]
    assert rain_of(run_settings(200, 2)) == [(a + b) / 2 for a, b in zip(daily[::2], daily[1::2])]


@pytest.mark.parametrize("start_date", [None, date(2023, 12, 20)])
@pytest.mark.parametrize("dt", [0.25, 1 / 24, 0.7, 2, 7, 30])
def test_the_volume_does_not_depend_on_the_time_step(dt, start_date):
    """420 days, a whole number of every one of these steps."""
    months = by_month(Jan=[0, 0, 0], Feb=[0.9, 0.9, 30])
    daily = days_of(420, start_date, months=months)
    settings = run_settings(round(420 / dt), dt, start_date)
    values = np.array(rain_of(settings, months=months))
    fallen = np.concatenate(([0], np.cumsum(daily)))
    edges  = np.append(settings.timesteps, 420)
    assert np.cumsum(values) * settings.dt == pytest.approx(np.interp(edges[1:], range(421), fallen))
    # Not even a trace of rain in a step without any
    for first, last, value in zip(edges, edges[1:], values):
        covered = daily[math.floor(first + 1e-9):math.ceil(last - 1e-9)]
        assert (value > 0) == any(covered)


def test_a_start_within_a_day():
    """The first day is the one that the start lies in."""
    daily = days_of(5)
    half  = rain_of(SimulationSettings(0.5, 4.5, 0.5, "elapsed", None))
    assert half == [daily[n] for n in (0, 1, 1, 2, 2, 3, 3, 4)]
    whole = rain_of(SimulationSettings(0.5, 4.5, 1, "elapsed", None))
    assert whole == pytest.approx([(a + b) / 2 for a, b in zip(daily, daily[1:])])


def test_the_month_is_that_of_each_day():
    """A step from 21 January for 30 days has 11 days of January and 19 of February."""
    settings = SimulationSettings(20, 50, 30, "calendar", date(2021, 1, 1))
    for months, expected in ((dict(Jan=[1, 1, 60]), 22), (dict(Feb=[1, 1, 60]), 38)):
        value, = rain_of(settings, months=by_month([0, 0, 0], **months), shape=EVEN)
        assert value == pytest.approx(expected)


def test_steps_that_add_up_to_a_day_only_nearly():
    """Step 100 of 0.29 days begins at 28.999999999999996. It has nothing of the wet day 28."""
    settings = run_settings(200, 0.29, date(2021, 1, 3))
    assert settings.timesteps[100] < 29
    rain = rain_of(settings, months=by_month([0, 0, 0], Jan=[1, 1, 8]))
    assert rain[99] > 0 and set(rain[100:]) == {0}


def test_a_run_without_steps():
    assert rain_of(run_settings(0)) == []


# ── The same numbers again ────────────────────────────────────────────────────

def test_the_seed_and_the_run_make_the_rain():
    first = days_of(200)
    assert days_of(200) == first and all(type(value) is float for value in first)
    for other in (dict(seed=2), dict(run=1), dict(element_id="other")):
        assert days_of(200, **other) != first
    # A longer run begins with the rain of a shorter one
    assert days_of(900)[:200] == first


def test_other_elements_and_names_change_nothing():
    def values(graph):
        return run_graph(graph, run_settings(60), [(graph.elements["r"], "value")])[0]

    def model():
        graph = ModelGraph()
        editing.add(graph, RainGenerator("Rain", element_id="r"))
        return graph

    alone = values(model())
    assert alone == days_of(60)
    graph = model()
    editing.rename(graph, "r", "Another")
    editing.add(graph, RainGenerator("Second"))
    assert values(graph) == alone
    saved = ModelSerialiser.to_dict(model(), run_settings(60))
    assert values(ModelSerialiser.from_dict(saved)[0]) == alone


def test_another_month_or_shape_changes_only_what_it_says():
    """So that two variants of a model can be compared: the other days have the same rain."""
    start = date(2021, 1, 1)
    usual, wetter = days_of(365, start), days_of(365, start, months=by_month(Mar=[0.2, 0.6, 16]))
    march = slice(59, 90)
    assert wetter[march] == pytest.approx([2 * value for value in usual[march]]) and sum(usual[march]) > 0
    assert wetter[:59] + wetter[90:] == usual[:59] + usual[90:]
    assert [value > 0 for value in days_of(365, start, shape=2)] == [value > 0 for value in usual]
    # With other chances in March, a day that is wet in both has the same rain
    often = days_of(365, start, months=by_month(Mar=[0.8, 0.9, 8]))
    both  = [(a, b) for a, b in zip(usual, often) if a and b]
    assert len(both) > 80 and all(a == b for a, b in both)
    assert sum(value > 0 for value in often[march]) > sum(value > 0 for value in usual[march])


# ── What is refused ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("parameters, message", [
    (dict(months=by_month(Jan=[1.2, 0.6, 8])), "Months, January: Chance of rain after a dry day must be from 0 to 1"),
    (dict(months=by_month(Dec=[0.2, -0.1, 8])), "Months, December: Chance of rain after a wet day must be from 0 to 1"),
    (dict(months=by_month(Feb=[0.2, 0.6, -1])), "Months, February: Mean rain on a wet day must be 0 or more"),
    (dict(months=by_month(Feb=[0.2, 0.6, ""])), "Months, February: Mean rain on a wet day needs a number"),
    (dict(months=[USUAL] * 11), "Months must have 12 rows"),
    (dict(shape=0), "Shape must be above 0"), (dict(shape=-1), "Shape must be 0 or more"),
    (dict(months=by_month(Jul=[0.2, 0.6, 1e308])), "The values would be too large to calculate with"),
    (dict(months=by_month(Jul=[0.2, 0.6, 1e307]), shape=1e-10), "The values would be too large to calculate with"),
])
def test_refused_with_a_reason(parameters, message):
    assert messages(**parameters) == [message]


@pytest.mark.parametrize("shape", [5e-324, 1e-300, 1e-3, 1e3, 1e300])
def test_a_run_never_gets_a_value_that_is_no_number(shape):
    assert np.isfinite(days_of(300, shape=shape)).all()


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("shape", [1e-15, 1e-3, 0.75, EVEN])
def test_the_largest_rain_that_is_not_refused(shape):
    """Also in a step of many days, whose rain is added up."""
    means = [10.0 ** power for power in range(280, 309)]
    allowed = [mean for mean in means if not messages(months=[[0.2, 1, mean]] * 12, shape=shape)]
    assert means[0] in allowed and means[-1] not in allowed
    settings = run_settings(3, 10_000)
    assert np.isfinite(rain_of(settings, months=[[0.2, 1, allowed[-1]]] * 12, shape=shape)).all()


@pytest.mark.parametrize("steps, dt, start, is_refused", [
    (4, 0.5, date(9999, 12, 30), False), (5, 0.5, date(9999, 12, 30), True), (1, 7, date(9999, 12, 25), False),
    (1, 7, date(9999, 12, 26), True), (10 ** 12, 1e-6, date(9999, 1, 1), True), (10 ** 12, 1, None, False),
])
def test_a_run_beyond_the_last_year_is_refused(steps, dt, start, is_refused):
    """A step needs the date of each of its days."""
    settings = run_settings(steps, dt, start)
    rain, chart, graph = RainGenerator("Rain"), TimeHistoryResult("C"), ModelGraph()
    assert bool(rain.check_run(settings)) == is_refused
    if is_refused:
        for element in (rain, chart):
            editing.add(graph, element)
        editing.link(graph, rain.id, "value", chart.id, "series_1")
        with pytest.raises(SimulationError) as refused:
            SimulationRunner(graph, settings).run()
        (error,) = refused.value.errors
        assert error.message == "'Rain': The run goes on after the year 9999, where the calendar ends"
        assert error.suggestion == "Use an earlier start date or end time"
    elif steps < 100:
        assert len(rain_of(settings)) == steps


# ── What it is set to ─────────────────────────────────────────────────────────

def test_defaults():
    rain = RainGenerator("Rain")
    assert rain.parameters() == {"months": [USUAL] * 12, "shape": 0.75, "units": "mm/day"}
    assert rain.input_ports == {} and list(rain.output_ports) == ["value"]
    assert rain.output_ports["value"].units == "mm/day"
    assert run_element(rain, {}, steps=5).keys() == {"value"}


@pytest.mark.parametrize("bad", [None, "x", [], [[1]], {}, 5, 10 ** 400, math.nan])
def test_a_damaged_file_is_refused_without_a_crash(bad):
    for field in RainGenerator.FIELDS:
        element = RainGenerator("Rain", **{field.key: bad})
        assert isinstance(element.summary(), str) and list(element.output_ports) == ["value"]
        assert field.key == "units" or bad == 5 or element.validate()
