"""One value for each run, and the median and the range of these over the runs."""
import math

import numpy as np
import pytest

from hydrosim.engine import statistics
from hydrosim.engine.runner import SimulationRunner
from hydrosim.engine.statistics import summarise
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Expression, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph

INF, NAN = float("inf"), float("nan")
NAMES = ["Lowest", "Highest", "Mean", "Last", "Total", "Days above 0"]


def test_summarise():
    one = summarise(np.array([[1.0, 4.0, 1.0]]), 0.5)
    assert one == {"Lowest": (1, None, None), "Highest": (4, None, None), "Mean": (2, None, None),
                   "Last": (1, None, None), "Total": (3, None, None), "Days above 0": (1.5, None, None)}
    many = summarise(np.arange(101.0)[:, None] * [1, 2], 1.0)       # run k is [k, 2k]
    assert many["Highest"] == (100, 10, 190) and many["Total"] == (150, 15, 285)
    assert many["Days above 0"] == (2, 2, 2)
    assert list(one) == list(many) == NAMES


def test_every_value_is_a_plain_number():
    for runs in (1, 3):
        for values in summarise(np.ones((runs, 4)), 1.0).values():
            assert {type(value) for value in values} <= {float, type(None)}


@pytest.mark.parametrize("at_once", [1, 1000, 1_000_000])
@pytest.mark.parametrize("runs", [1, 2, 7, 100])
def test_statistics_are_worked_out_for_each_run_first(monkeypatch, runs, at_once):
    monkeypatch.setattr(statistics, "_AT_ONCE", at_once)
    rows  = np.random.default_rng(runs).normal(1, 3, size=(runs, 50))
    given = rows.copy()
    found = summarise(rows, 0.25)
    of_each_run = {"Lowest": [min(row) for row in rows], "Highest": [max(row) for row in rows],
                   "Mean": [sum(row) / 50 for row in rows], "Last": [row[-1] for row in rows],
                   "Total": [sum(row) / 4 for row in rows],
                   "Days above 0": [sum(row > 0) / 4 for row in rows]}
    for name, values in of_each_run.items():
        if runs == 1:
            assert found[name] == (pytest.approx(values[0]), None, None)
        else:
            assert found[name] == pytest.approx(tuple(np.percentile(values, [50, 5, 95])), rel=1e-9)
    assert np.array_equal(rows, given)      # which are the results


@pytest.mark.parametrize("values, days", [
    ([0.0, 0.0, 0.0], 0), ([-1.0, 0.0, 2.0], 1), ([3e-13, 0.0, 1e-12], 0), ([1e-10, 1000.0, 5.0], 2),
    ([1e-6, 1e-8, 0.0], 2), ([5e-6, 1e6, 1e-4], 2), ([INF, 1.0, -INF], 2), ([1e308, 1e308, 0.0], 2),
], ids=str)
def test_rounding_is_not_above_0(values, days):
    assert summarise(np.array([values]), 1.0)["Days above 0"] == (days, None, None)


def test_what_a_formula_leaves_by_rounding_is_no_day_of_shortage():
    """The stores show 0 there on their own, but a formula does not."""
    graph = ModelGraph()
    graph.add_element(Expression("Shortage", "0.1 + 0.2 - 0.3", element_id="shortage"))
    graph.add_element(TimeHistoryResult("Chart", element_id="chart"))
    editing.link(graph, "shortage", "value", "chart", "series_1")
    store = SimulationRunner(graph, SimulationSettings(0.0, 5.0, 1.0, "elapsed", None)).run()
    runs  = store.get_runs("shortage", "value")
    assert np.all(runs > 0) and np.all(runs < 1e-15)
    assert summarise(runs, 1.0)["Days above 0"] == (0, None, None)


@pytest.mark.filterwarnings("error")
def test_a_run_with_something_that_is_no_number_has_no_statistics():
    """Else a "lowest" would be that of the other steps, or a "mean" of fewer days."""
    one = summarise(np.array([[1.0, NAN, 3.0]]), 1.0)
    assert all(math.isnan(value) and low is None and high is None for value, low, high in one.values())
    many = summarise(np.array([[1.0, 2.0], [NAN, 2.0], [3.0, 4.0]]), 1.0)
    assert all(math.isnan(value) for values in many.values() for value in values)
    assert list(one) == list(many) == NAMES


@pytest.mark.filterwarnings("error")
def test_infinite_and_huge_values():
    assert summarise(np.array([[1.0, INF, 3.0]]), 1.0) == {
        "Lowest": (1, None, None), "Highest": (INF, None, None), "Mean": (INF, None, None),
        "Last": (3, None, None), "Total": (INF, None, None), "Days above 0": (3, None, None)}
    both = summarise(np.array([[INF, 2.0, -INF]]), 1.0)
    assert math.isnan(both["Mean"][0]) and math.isnan(both["Total"][0])
    assert (both["Lowest"][0], both["Highest"][0]) == (-INF, INF)
    rows = np.ones((21, 4))
    rows[4, 1] = INF
    assert summarise(rows, 1.0)["Highest"] == (1, 1, 1)     # as in the chart, see median_and_range()
    assert summarise(np.full((1, 4), 1e308), 1.0)["Highest"] == (1e308, None, None)


@pytest.mark.parametrize("dt", [1 / 24, 0.5, 7.0])
def test_days_count_by_the_length_of_a_step(dt):
    found = summarise(np.array([[2.0, 0.0, 4.0]]), dt)
    assert found["Total"] == (pytest.approx(6 * dt), None, None)
    assert found["Days above 0"] == (pytest.approx(2 * dt), None, None)


def test_a_store_that_overflows_in_some_runs_only():
    """The median of every step is 0, though water is lost in 4 of 10 runs."""
    rows = np.zeros((10, 100))
    for run in range(4):
        rows[run, 10 * run:10 * run + 5] = 3.0
    assert not np.median(rows, axis=0).any()
    days = summarise(rows, 1.0)["Days above 0"]
    assert days == (0, 0, 5)


def test_results_know_the_length_of_a_step():
    """Also with only one step, where the times do not show it."""
    graph = ModelGraph()
    graph.add_element(WaterStore("Lake", element_id="lake"))
    graph.add_element(TimeHistoryResult("Chart", element_id="chart"))
    editing.link(graph, "lake", next(iter(graph.get_element("lake").output_ports)), "chart", "series_1")
    for dt, end in ((0.25, 0.25), (7.0, 70.0)):
        assert SimulationRunner(graph, SimulationSettings(0.0, end, dt, "elapsed", None)).run().dt == dt
