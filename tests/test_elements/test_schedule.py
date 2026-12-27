"""Schedule: a value that applies at set times, once or again and again."""
import copy
import math
import random
from fractions import Fraction

import pytest

from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Schedule
from hydrosim.model.graph import ModelGraph
from tests.helpers import run_element, run_graph


def messages(**parameters):
    return [e.message for e in Schedule("Release", **parameters).validate()]


# ── What it gives ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw, dt, value, on, count", [
    (dict(amount=10, first_day=2, lasts=3), 1, [0, 0, 10, 10, 10, 0], [0, 0, 1, 1, 1, 0], [0, 0, 1, 1, 1, 1]),
    (dict(amount=10, first_day=2, lasts=3), 2, [0, 10, 5, 0], [0, 1, 1, 0], [0, 1, 1, 1]),
    (dict(amount=10, other=4, first_day=1, lasts=1), 2, [7, 4], [1, 0], [1, 1]),
    (dict(amount=5, first_day=0, lasts=1, repeats=True, every=3, times=2), 1, [5, 0, 0, 5, 0, 0, 0], [1, 0, 0, 1, 0, 0, 0], [1, 1, 1, 2, 2, 2, 2]),
])
def test_schedule(kw, dt, value, on, count):
    out = run_element(Schedule("Release", **kw), {}, dt, steps=len(value))
    assert out == {"value": value, "on": on, "count": count}


@pytest.mark.parametrize("typed, a_day", [
    (0.041666, 24), (0.333333, 3), (0.083333, 12), (0.020833, 48), (0.041667, 24)])
@pytest.mark.parametrize("first_day, lasts", [(1, 1), (1.3, 0.45)])
def test_volume_at_a_rounded_time_step(typed, a_day, first_day, lasts):
    graph    = ModelGraph()
    schedule = Schedule("Release", amount=10, first_day=first_day, lasts=lasts, repeats=True, every=2)
    graph.add_element(schedule)
    (value,) = run_graph(graph, SimulationSettings(0.0, 365.0, typed, "elapsed", None), [(schedule, "value")])
    assert sum(value) / a_day == pytest.approx(10 * lasts * 182, rel=1e-9)


def test_several_times_in_one_step():
    """Half a day on every second day, in steps of 7 days: 3.5 or 4 times in each."""
    out = run_element(Schedule("Pump", amount=14, lasts=0.5, repeats=True, every=2), {}, 7, steps=3)
    assert out == {"value": [4, pytest.approx(3), 4], "on": [1, 1, 1], "count": [4, 7, 11]}


@pytest.mark.parametrize("repeats", [False, True])
@pytest.mark.parametrize("lasts", [1, 2.5])
def test_volume_does_not_depend_on_the_step(repeats, lasts):
    """Also if it begins or ends within a step, or if 60 days are no whole number of steps."""
    schedule = Schedule("Release", amount=8, first_day=3.3, lasts=lasts, repeats=repeats, every=7)
    begins   = [3.3 + 7 * n for n in range(9 if repeats else 1)]    # up to day 59.3
    for dt, days in ((0.25, 60), (0.5, 60), (1, 60), (2, 60), (3, 60),
                     (7, 63), (8, 64), (11, 55), (0.7, 60.2), (45, 45)):
        graph = ModelGraph()
        graph.add_element(schedule)
        (value,) = run_graph(graph, SimulationSettings(0.0, 60.0, dt, "elapsed", None), [(schedule, "value")])
        assert len(value) * dt == pytest.approx(days)
        covered = sum(max(0, min(days, begin + lasts) - begin) for begin in begins)
        assert sum(value) * dt == pytest.approx(8 * covered, rel=1e-9)


def test_it_can_be_on_all_the_time():
    out = run_element(Schedule("Weekly", amount=0.3, other=0.1, lasts=0.7, repeats=True, every=0.7),
                      {}, 0.1, steps=5000)
    assert set(out["value"]) == {0.3} and set(out["on"]) == {1}
    assert out["count"] == [step // 7 + 1 for step in range(5000)]


def test_a_time_before_the_run():
    """One that began before the run is still on at its start, and counts."""
    out = run_element(Schedule("Release", amount=6, first_day=-2, lasts=3.5), {}, steps=3)
    assert out == {"value": [6, 3, 0], "on": [1, 1, 0], "count": [1, 1, 1]}


def test_a_first_day_after_the_run():
    for repeats in (False, True):
        out = run_element(Schedule("Late", other=3, first_day=5, repeats=repeats), {}, steps=5)
        assert out == {"value": [3] * 5, "on": [0] * 5, "count": [0] * 5}


def test_a_run_that_starts_later():
    """The days are those of the run settings, as in a Time Series."""
    weekly, graph = Schedule("Weekly", repeats=True), ModelGraph()
    graph.add_element(weekly)
    settings = SimulationSettings(100.0, 107.0, 1.0, "elapsed", None)
    outputs = [(weekly, name) for name in ("on", "count")]
    assert run_graph(graph, settings, outputs) == [
        [0, 0, 0, 0, 0, 1, 0], [15] * 5 + [16] * 2]     # day 105 is the 16th


# ── Rounding ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("dt, first, lasts, every", [
    (1 / 24, 5, 2, 24), (1 / 24, 0, 24, 168), (0.1, 3, 2, 7), (0.1, 0, 1, 2), (0.29, 1, 3, 10), (0.01, 7, 1, 100)])
def test_a_long_run_of_steps_that_a_computer_rounds(dt, first, lasts, every):
    """
    Times that begin and end with a step, given in numbers of steps. No hair of a value
    gets into the step before or after, and none is counted too early or too late.
    """
    steps = 36_500
    schedule = Schedule("Release", amount=0.3, other=0.1, first_day=first * dt, lasts=lasts * dt,
                        repeats=True, every=every * dt)
    out = run_element(schedule, {}, dt, steps=steps)
    is_on = [step >= first and (step - first) % every < lasts for step in range(steps)]
    assert out["on"] == is_on and out["value"] == [0.3 if on else 0.1 for on in is_on]
    assert out["count"] == [max(0, (step - first) // every + 1) for step in range(steps)]


def test_hours_as_people_type_them():
    """With 10 digits: 5/24 and 2/24 of a day."""
    schedule = Schedule("Peak", first_day=0.2083333333, lasts=0.0833333333, repeats=True, every=1)
    out = run_element(schedule, {}, 1 / 24, steps=24 * 1000)
    assert out["value"] == out["on"] == [step % 24 in (5, 6) for step in range(24 * 1000)]
    assert out["count"] == [(step + 19) // 24 for step in range(24 * 1000)]


def test_any_times_by_exact_fractions():
    """The share of every step, as the overlap with each of the times."""
    rng = random.Random(1)
    for _ in range(150):
        dt = rng.choice([Fraction(1, 24), Fraction(1, 10), Fraction(1, 4), Fraction(1), Fraction(7, 2), Fraction(30)])
        first, every = Fraction(rng.randint(-40, 200), 20), Fraction(rng.randint(1, 200), 20)
        lasts = every * Fraction(rng.randint(1, 8), 8)
        times = rng.choice([None, 1, 2, 9])
        steps = 80
        begins = [first + n * every for n in range(min(times or 10 ** 6, math.ceil((steps * dt - first) / every)))]
        out = run_element(
            Schedule("Release", amount=9, other=-3, first_day=float(first), lasts=float(lasts), repeats=True,
                     every=float(every), times=times), {}, float(dt), steps=steps)
        for step in range(steps):
            start, end = step * dt, (step + 1) * dt
            share = sum(max(Fraction(0), min(end, b + lasts) - max(start, b)) for b in begins) / dt
            assert out["value"][step] == pytest.approx(float(-3 + 12 * share), rel=1e-9, abs=1e-9)
            assert out["on"][step] == (share > 0)
            assert out["count"][step] == sum(b < end for b in begins)


# ── What it is set to ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("parameters, message", [
    (dict(lasts=0), "Lasts (days) must be above 0"),
    (dict(lasts=-1, repeats=True), "Lasts (days) must be above 0"),
    (dict(repeats=True, every=0), "Every (days) must be above 0"),
    (dict(repeats=True, lasts=8), "Lasts (days) must not be more than Every (days)"),
    (dict(repeats=True, lasts=0.0421, every=0.0417), "Lasts (days) must not be more than Every (days)"),
    (dict(repeats=True, times=0), "How many times must be 1 or more"),
    (dict(repeats=True, times=2.5), "How many times must be a whole number"),
    (dict(first_day=math.nan), "First day must be a number"),
    (dict(amount=None), "Value must be a number"),
])
def test_refused(parameters, message):
    assert messages(**parameters) == [f"'Release': {message}"]


@pytest.mark.parametrize("parameters", [
    dict(), dict(lasts=8), dict(every=0, times=0), dict(repeats=True), dict(repeats=True, lasts=7),
    dict(repeats=True, times=3), dict(first_day=-5, amount=-1, other=2),
    dict(repeats=True, lasts=0.041667, every=0.041666), dict(repeats=True, lasts=0.3334, every=0.3334),
    dict(repeats=True, lasts=0.33333, every=0.3333), dict(first_day=10 ** 306, lasts=10 ** 306),
])
def test_allowed(parameters):
    assert messages(**parameters) == []


def test_ports():
    schedule = Schedule("Release", units="ML/day")
    assert not schedule.input_ports
    assert [(p.name, p.units) for p in schedule.output_ports.values()] == [
        ("value", "ML/day"), ("on", "-"), ("count", "-")]
    assert Schedule("Release").parameters() == dict(
        amount=1, other=0, first_day=0, lasts=1, repeats=False, every=7, times=None, units="-")


def test_every_run_starts_anew():
    schedule = Schedule("Release", repeats=True, every=2)
    before = copy.deepcopy(vars(schedule))
    first, second = (run_element(schedule, {}, steps=9) for _ in range(2))
    assert first == second and vars(schedule) == before


@pytest.mark.parametrize("parameters, text", [
    (dict(), "1 for 1 day"), (dict(amount=2.50, lasts=3), "2.5 for 3 days"),
    (dict(amount=5, repeats=True), "5 for 1 day, every 7 days"),
    (dict(repeats=True, every=1, lasts=0.5), "1 for 0.5 days, every 1 day"),
])
def test_summary(parameters, text):
    assert Schedule("Release", **parameters).summary() == text


@pytest.mark.parametrize("start, first, step, off", [
    (0.2083, 0.2083, 0.25, 0), (0.0417, 0.0417, 1, 0), (0.2083, 3.2083, 0.25, 12), (0.2083, 0.25, 1 / 24, 1),
    (0.2083, 0.2917, 1 / 24, 2),        # 7/24 is no whole number of steps after 0.2083
    (0.0556, 1.0556, 1 / 24, 24), (0.0556, 0.3056, 0.25, 1), (0.1429, 7.1429, 1, 7),
    (0.6667, 0, 1 / 3, 0), (100.25, 100.2917, 1 / 24, 1), (0, 1.0556, 1.0556, 1),
])
def test_a_first_day_that_begins_with_a_step(start, first, step, off):
    """It is on for 1 of 4 steps, and neither a hair of the one before nor of the one after."""
    pump, graph = Schedule("Pump", amount=100, first_day=first, lasts=step, repeats=True, every=4 * step), ModelGraph()
    graph.add_element(pump)
    settings = SimulationSettings(start, round(start + 40 * step, 6), step, "elapsed", None)
    value, on, count = run_graph(graph, settings, [(pump, port) for port in ("value", "on", "count")])
    shift = 2 if first == 0 else 0      # it began 2 steps before the run
    right = [float(n >= off and (n - off + shift) % 4 == 0) for n in range(40)]
    assert on == right and value == pytest.approx([100 * part for part in right], abs=1e-9)
    assert count == [float(max(0, (n - off + shift) // 4 + 1)) for n in range(40)]
