"""Many runs of one model, each with random numbers of its own."""
import logging
import math
import tracemalloc
from datetime import date

import numpy as np
import pytest

from hydrosim.engine import results as results_module
from hydrosim.engine.results import ResultsStore
from hydrosim.engine.runner import SimulationRunner
from hydrosim.engine.solver import TimeStepSolver
from hydrosim.model import editing, snapshot
from hydrosim.model.base import (
    RunFailed, RunInfo, SimState, SimulationAborted, SimulationError, SimulationSettings,
)
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Pool, RainGenerator, RandomValue, Selector, TimeHistoryResult,
    WaterStore,
)
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.helpers import series_of
from tests.test_engine.test_water_balance import Tank
from tests.test_model.test_examples import EXAMPLES


def many(runs, steps=30, dt=1.0, seed=1, start_date=None):
    mode = "calendar" if start_date else "elapsed"
    return SimulationSettings(0.0, steps * dt, dt, mode, start_date, runs=runs, seed=seed)


def model(*elements, links=(), charts=()):
    """These elements, links as "Feed.value > Dam.inflow_1", and a chart of each output like "Dam.storage"."""
    graph = ModelGraph()
    for element in elements:
        editing.add(graph, element)
    ends = [[end.split(".") for end in link.split(" > ")] for link in links]
    for number, output in enumerate(charts):
        chart = TimeHistoryResult(f"Chart_{number}")
        editing.add(graph, chart)
        ends.append([output.split("."), [chart.name, "series_1"]])
    for (source, output), (target, port) in ends:
        editing.link(graph, graph.get_element_by_name(source).id, output,
                     graph.get_element_by_name(target).id, port)
    return graph


def feed(**parameters):
    """A new number in every step, the same ones in every session."""
    return RandomValue("Feed", element_id="feed", **{"drawn": "step", **parameters})


def filled_store():
    """A store that a random inflow fills, and that sometimes flows over."""
    return model(feed(high=2), Constant("Use", 0.8), WaterStore("Lake", initial_storage=5, upper_bound=8),
                 links=["Feed.value > Lake.inflow", "Use.value > Lake.outflow"], charts=["Lake.storage"])


def run(graph, settings, **callbacks):
    return SimulationRunner(graph, settings).run(**callbacks)


def of(results, output):
    """The id and the port of an output like "Dam.storage", for the methods of the results."""
    name, port = output.split(".")
    return next(eid for eid, known in results.element_names.items() if known == name), port


def runs_of(results, output):
    return results.get_runs(*of(results, output))


def warnings(caplog):
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]


# ── The runs ──────────────────────────────────────────────────────────────────

def test_runs_differ_and_repeat():
    graph, settings = filled_store(), many(50)
    results = run(graph, settings)
    rows = runs_of(results, "Lake.storage")
    assert results.runs == 50 and rows.shape == (50, 30)
    assert len({tuple(row) for row in rows}) == 50
    assert np.array_equal(rows, runs_of(run(graph, settings), "Lake.storage"))
    single = run(graph, many(1))
    assert np.array_equal(rows[:1], runs_of(single, "Lake.storage"))
    assert np.array_equal(rows[0], single.get_series(*of(single, "Lake.storage")))


def test_the_seed_chooses_the_numbers():
    graph = filled_store()
    rows = {seed: runs_of(run(graph, many(3, seed=seed)), "Lake.storage") for seed in (1, 2, 999_999_999, 0)}
    assert len({row.tobytes() for block in rows.values() for row in block}) == 12
    assert np.array_equal(rows[2], runs_of(run(graph, many(3, seed=2)), "Lake.storage"))


def test_median_and_band():
    graph = model(feed(drawn="once"), charts=["Feed.value"])
    results = run(graph, many(1000, steps=4))
    port = of(results, "Feed.value")
    median, (low, high) = results.get_series(*port), results.get_band(*port)
    for shown, expected in ((median, 0.5), (low, 0.05), (high, 0.95)):
        assert shown == pytest.approx([expected] * 4, abs=0.03)
    assert np.array_equal(median, np.median(results.get_runs(*port), axis=0))


def test_without_random_elements_one_run_is_made(caplog):
    caplog.set_level(logging.INFO, "hydrosim")
    path = next(path for path in EXAMPLES if path.stem == "Hawkesbury_Water_Balance_2020")
    graph, settings, _ = ModelSerialiser.load(path)
    settings.runs = 100
    results = run(graph, settings)
    assert results.runs == 1
    for (name, port), (total, last) in EXAMPLES[path].items():
        series = series_of(results, name, port)
        assert series.sum() == pytest.approx(total, rel=1e-8) and series[-1] == pytest.approx(last, rel=1e-6)
    assert [line for line in caplog.messages if "run once" in line] == [
        "The model is run once and not 100 times, since every run would be the same: "
        "no Random Value or Rain Generator takes part"]
    caplog.clear()
    run(graph, many(1))
    assert not any("run once" in line for line in caplog.messages)


def test_a_random_element_that_is_not_connected_does_not_count():
    spare, used = RandomValue("Spare"), Constant("Use", 1.0)
    graph = model(spare, used, charts=["Use.value"])
    assert run(graph, many(100)).runs == 1
    assert ModelValidator(graph).number_of_runs(many(100)) == 1
    total = TimeHistoryResult("Second")
    editing.add(graph, total)
    editing.link(graph, spare.id, "value", total.id, "series_1")
    assert run(graph, many(100)).runs == 100


def test_stores_start_fresh_in_every_run():
    """Next to a random element, one that nothing random reaches is the same in every run."""
    still = WaterStore("Still", initial_storage=3, upper_bound=20)
    graph = model(feed(), Constant("Flow", 1.0), still, links=["Flow.value > Still.inflow"],
                  charts=["Still.storage", "Still.overflow", "Feed.value"])
    results = run(graph, many(20))
    assert (np.ptp(runs_of(results, "Feed.value"), axis=0) > 0).all()
    for output in ("Still.storage", "Still.overflow"):
        rows, port = runs_of(results, output), of(results, output)
        assert (rows == rows[0]).all() and rows[0][-1] != rows[0][0]
        for shown in (results.get_series(*port), *results.get_band(*port)):
            assert np.array_equal(shown, rows[0])


# Settings with which an element has something to remember, for those that have none by themselves
REMEMBERING = {
    "Constant":     [dict(value=2)],
    "TimeSeries":   [dict(data=[[0, 1], [3, 5], [9, 2]])],
    "WaterStore":   [dict(initial_storage=3, upper_bound=6)],
    "Reservoir":    [dict(initial_volume=3, max_volume=6, bathymetry=[[0, 0], [6, 12]])],
    "Expression":   [dict(formula="Feed * t + 1"), dict(formula="log(Feed - 1)")],
    "Lag":          [dict(days=3, starting_value=2)],
    "RunningTotal": [dict(starting_value=4)],
    "Splitter":     [dict(outlets=[["Town", 0.3]])],
    "Allocator":    [dict(demands=[["Town", 1, 1]])],
    "Pool":         [dict(initial=4, upper=6, outlets=[["Town", 1, 1.5]])],
    "Routing":      [dict(method="delay", days=2, starting_flow=1),
                     dict(method="reservoirs", days=2, count=3, starting_flow=1),
                     dict(method="muskingum", days=2, x=0.05, starting_flow=1),
                     dict(method="unit_hydrograph", shares=[[1], [2], [1]], starting_flow=1)],
    "LookupTable":  [dict(points=[[0, 1], [2, 7]])],
    "Schedule":     [dict(repeats=True, every=3)],
    "Selector":     [dict(cases=[["Feed > 2", "Feed"], ["t > 5", "log(Feed - 1)"]], otherwise="t")],
    "Switch":       [dict(on_at=2, off_at=1)],
    "RandomValue":  [dict(drawn="step"), dict(drawn="once")],
}


def run_by_itself(graph, settings, number):
    """All outputs in each step of the run with this number, worked out without the runner."""
    info  = RunInfo(settings, graph.build_name_to_id_map(), settings.seed, number)
    state = SimState(settings.exact_start, settings.dt, 0, {}, {}, run=info)
    order, solver, rows = graph.get_execution_order(), TimeStepSolver(graph), {}
    for element in order:
        element.prepare_run(info)
    for element in order:
        element.initialise(state)
    for state.step, state.t in enumerate(settings.timesteps):
        state.begin_step()
        for element in order:
            if element.READY_AT_START:
                element.start_step(state)
        for element in order:
            element.compute(state, solver.resolve_inputs(element, state))
        for element in order:
            for port in element.output_ports:
                rows.setdefault((element.id, port), []).append(state.get(element.id, port))
    return rows


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("dt, start_date", [(1.0, None), (0.25, date(2020, 2, 25))])
@pytest.mark.parametrize("type_name, parameters", [
    (name, parameters) for name in ELEMENT_TYPES for parameters in REMEMBERING.get(name, [{}])])
def test_every_run_is_the_single_run_with_its_number(type_name, parameters, dt, start_date):
    """
    With every kind of element, fed by random numbers: nothing is left over from the run
    before, and a run does not depend on how many there are.
    """
    element = ELEMENT_TYPES[type_name](name="X", element_id="x", **parameters)
    graph = model(feed(low=0, high=4), element)
    chart = TimeHistoryResult("All")
    editing.add(graph, chart)
    for port in set(element.input_ports) - {conn.to_port_name for conn in graph.get_connections_to("x")}:
        editing.link(graph, "feed", "value", "x", port)
    outputs = [("feed", "value"), *(("x", port) for port in element.output_ports)]
    for source, port in outputs:
        editing.link(graph, source, port, chart.id, chart.growing_inputs()[-1])

    settings = many(6, 12, dt, seed=7, start_date=start_date)
    text = snapshot.take(graph, settings)
    results = run(graph, settings)
    for number in range(6):
        alone = run_by_itself(*snapshot.restore(text), number)
        for output in outputs:
            assert np.array_equal(results.get_runs(*output)[number], alone[output], equal_nan=True)
    first = run(snapshot.restore(text)[0], many(1, 12, dt, seed=7, start_date=start_date))
    for output in outputs:
        assert np.array_equal(first.get_series(*output), results.get_runs(*output)[0], equal_nan=True)


@pytest.mark.parametrize("dt", [0.25, 1, 2])
def test_no_water_is_lost_in_any_run(dt):
    graph = filled_store()
    editing.add(graph, Pool("Dam", initial=2, upper=3, outlets=[["Town", 1, 0.5]]))
    dam = graph.get_element_by_name("Dam")
    editing.link(graph, "feed", "value", dam.id, "inflow_1")
    results = run(graph, many(30, 200, dt))
    assert [line for line in results.warnings if "balance" in line] == []


# ── Median and range ──────────────────────────────────────────────────────────

def store_of(rows, names=None, port="value"):
    """A ResultsStore with these rows, one for each run."""
    rows  = np.array(rows, dtype=float)
    store = ResultsStore(np.arange(rows.shape[1], dtype=float), [("a", port)], names or {"a": "A"}, len(rows))
    state = SimState(0.0, 1.0, 0, {}, {})
    for number, row in enumerate(rows):
        store.begin_run(number)
        for step, value in enumerate(row):
            state.set("a", port, value)
            store.record(step, state)
    return store


@pytest.mark.parametrize("runs", [2, 3, 10, 101])
@pytest.mark.parametrize("at_once", [1, 250, 10 ** 6])
def test_the_ranges_are_those_of_numpy(runs, at_once, monkeypatch):
    """However many steps are worked out at once."""
    monkeypatch.setattr(results_module, "_AT_ONCE", at_once)
    rows  = np.random.default_rng(3).normal(size=(runs, 37))
    store = store_of(rows)
    low, high = store.get_band("a", "value")
    assert store.get_series("a", "value") == pytest.approx(np.median(rows, axis=0), rel=1e-12)
    assert np.array([low, high]) == pytest.approx(np.percentile(rows, [5, 95], axis=0), rel=1e-12)
    assert np.array_equal(store.get_runs("a", "value"), rows)


def exact_percentile(values, percent):
    """By the definition, with whole numbers for the place in the row."""
    values, (place, rest) = sorted(values), divmod(percent * (len(values) - 1), 100)
    low, high = values[place], values[place + (rest > 0)]
    if low == high or math.isinf(low) and math.isfinite(high):
        return low
    return low + (high - low) * rest / 100


INF = float("inf")


@pytest.mark.filterwarnings("error")
@pytest.mark.parametrize("runs", [2, 3, 20, 21, 22, 41, 100, 101, 1000])
@pytest.mark.parametrize("infinite", [[INF], [-INF], [INF, INF], [-INF, -INF], [INF] * 3 + [-INF] * 2, [INF] * 60])
def test_the_ranges_next_to_infinite_values(runs, infinite):
    """
    A percentile that falls on a value is that value, whatever is next to it. Between two values
    of which one is infinite, it is infinite.
    """
    values = [*infinite, *range(1, 1001)][:runs]
    column = np.random.default_rng(runs).permutation(values)
    store  = store_of(column[:, None])
    (median,), ((low,), (high,)) = store.get_series("a", "value"), store.get_band("a", "value")
    expected = [exact_percentile(values, percent) for percent in (5, 50, 95)]
    assert [low, median, high] == pytest.approx(expected, rel=1e-12, nan_ok=True)
    if runs == 21 and infinite == [INF]:
        assert [low, median, high] == [2, 11, 20]


def test_one_run_has_no_band():
    store = store_of([[1, 2, 3]])
    assert store.runs == 1 and store.get_band("a", "value") is None
    assert store.get_series("a", "value").tolist() == [1, 2, 3]
    assert store.get_runs("a", "value").tolist() == [[1, 2, 3]]


@pytest.mark.filterwarnings("error")
def test_a_value_that_is_no_number_leaves_a_gap_in_its_step():
    nan, inf = float("nan"), float("inf")
    store = store_of([[1, nan, 1, inf], [2, 5, 1, inf], [3, 5, 1, inf]])
    shown = [store.get_series("a", "value"), *store.get_band("a", "value")]
    assert [values[0] for values in shown] == pytest.approx([2, 1.1, 2.9])
    assert all(np.isnan(values[1]) and values[2] == 1 and not np.isfinite(values[3]) for values in shown)


@pytest.mark.filterwarnings("error")
def test_the_largest_values_give_no_warning():
    store = store_of([[-1.7e308, 1.7e308], [1.7e308, 1.7e308]])
    assert len(store.get_series("a", "value")) == len(store.get_band("a", "value")[0]) == 2


def test_results_are_complete_after_the_last_run():
    store, state = ResultsStore(np.arange(2.0), [("a", "value")], {"a": "A"}, 2), SimState(0, 1, 0, {}, {})
    for number, step, complete in ((0, 0, False), (0, 1, False), (1, 0, False), (1, 1, True)):
        if step == 0:
            store.begin_run(number)
        state.set("a", "value", number + step)
        store.record(step, state)
        assert store.is_complete == complete
    assert store.get_series("a", "value").tolist() == [0.5, 1.5]


def test_the_ranges_need_little_memory():
    rows  = 200
    store = ResultsStore(np.arange(20_000.0), [("a", "value"), ("b", "value")], {}, rows)
    for number in range(rows):
        store.begin_run(number)
        for values in store._rows.values():
            values[:] = number
    held = sum(store.get_runs(name, "value").nbytes for name in "ab")
    tracemalloc.start()
    store.work_out_ranges()
    _, most = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert most < 0.6 * held


# ── What is exported ──────────────────────────────────────────────────────────

def test_export_of_many_runs():
    results = run(filled_store(), many(20))
    table, port = results.export_dataframe(), of(results, "Lake.storage")
    assert list(table) == ["time_days", "Lake.storage", "Lake.storage_p5", "Lake.storage_p95"]
    assert table["time_days"].tolist() == list(range(30))
    low, high = results.get_band(*port)
    for column, values in (("Lake.storage", results.get_series(*port)),
                           ("Lake.storage_p5", low), ("Lake.storage_p95", high)):
        assert np.array_equal(table[column], values)
    assert list(run(filled_store(), many(1)).export_dataframe()) == ["time_days", "Lake.storage"]


@pytest.mark.parametrize("runs", [1, 3])
def test_export_of_some_series(runs):
    graph = model(feed(), Pool("Dam", initial=50, outlets=[["Town", 1, 1]]), links=["Feed.value > Dam.inflow_1"],
                  charts=["Dam.Town", "Dam.storage", "Feed.value"])
    results = run(graph, many(runs))
    whole   = results.export_dataframe()
    ends    = ("", "_p5", "_p95") if runs > 1 else ("",)
    assert list(whole) == ["time_days", *(name + end for name in ("Dam.Town", "Dam.storage", "Feed.value") for end in ends)]
    some = results.export_dataframe([of(results, "Feed.value"), of(results, "Dam.Town")])
    assert list(some) == ["time_days", *(name + end for name in ("Feed.value", "Dam.Town") for end in ends)]
    assert some.equals(whole[list(some)])
    none = results.export_dataframe([])
    assert list(none) == ["time_days"] and len(none) == len(whole)


def test_export_with_an_outlet_that_is_called_like_a_limit():
    """No column takes the place of another one."""
    pool = Pool("Dam", initial=50, outlets=[["Town", 1, 1], ["Town_p5", 1, 2]])
    graph = model(feed(), pool, links=["Feed.value > Dam.inflow_1"], charts=["Dam.Town", "Dam.Town_p5"])
    table = run(graph, many(3)).export_dataframe()
    assert list(table) == ["time_days", "Dam.Town", "Dam.Town_p5", "Dam.Town_p95",
                           "Dam.Town_p5", "Dam.Town_p5_p5", "Dam.Town_p5_p95"]
    assert table.iloc[0].tolist() == [0, 1, 1, 1, 2, 2, 2]


# ── What is refused ───────────────────────────────────────────────────────────

def test_too_many_values(monkeypatch):
    graph = filled_store()
    editing.link(graph, "feed", "value", graph.get_element_by_name("Chart_0").id, "series_2")
    settings = many(1000, steps=36_500)
    started = []
    monkeypatch.setattr(RandomValue, "initialise", lambda *_: started.append(1))
    (error,) = ModelValidator(graph).validate_all(settings)
    assert error.message == ("1,000 runs of 36,500 steps with 2 charted outputs give 73,000,000 values, "
                             "and at most 50,000,000 can be kept")
    assert error.suggestion == "Make at most 684 runs, or use a longer timestep or fewer outputs in charts"
    with pytest.raises(SimulationError) as refused:
        run(graph, settings)
    assert refused.value.errors == [error] and started == []
    assert ModelValidator(graph).validate_all(many(684, steps=36_500)) == []
    assert ModelValidator(graph).validate_all(many(1000, steps=25_000)) == []      # just 50 million


def test_too_many_values_for_more_than_one_run():
    (error,) = ModelValidator(filled_store()).validate_all(many(2, steps=40_000_000))
    assert error.suggestion == "Make a single run, or use a longer timestep or fewer outputs in charts"
    still = model(Constant("Flow", 1.0), charts=["Flow.value"])
    assert ModelValidator(still).validate_all(many(1000, steps=40_000_000)) == []      # it is run once


ONE_CHART, TWO_CHARTS = [Constant("Flow", 1.0)], [RainGenerator("Rain"), Constant("Flow", 1.0)]


@pytest.mark.parametrize("runs", [1, 1000])
@pytest.mark.parametrize("elements, charts, most, with_so_many", [
    (ONE_CHART, ["Flow.value"], 50_000_000, "With 1 charted output at"),
    (TWO_CHARTS, ["Rain.value", "Flow.value"], 25_000_000, "With 2 charted outputs at"),
    ([Constant("Flow", 1.0), WaterStore("Lake")], [], 50_000_000, "At"),       # as many as with one
])
def test_too_many_steps_for_a_single_run(monkeypatch, runs, elements, charts, most, with_so_many):
    """Nothing is made of the steps before that is known: an array of so many values is an error itself."""
    links = [] if charts else ["Flow.value > Lake.inflow"]
    graph = model(*elements, links=links, charts=charts)
    monkeypatch.setattr(SimulationSettings, "timesteps", property(lambda _: pytest.fail("steps were made")))
    for end in (most + 1, 1e18, 1e300):
        settings = SimulationSettings(0.0, end, 1.0, "calendar", date(2020, 1, 1), runs=runs)
        (error,) = ModelValidator(graph).validate_all(settings)
        assert error.message == f"The run settings give too many steps. {with_so_many} most {most:,} are possible"
        # With one chart that would not help: a run without any keeps as many steps
        fewer = ", or put fewer outputs in charts" if len(charts) > 1 else ""
        assert error.suggestion == f"Enter an earlier end time or a longer timestep{fewer}"
        with pytest.raises(SimulationError):
            run(graph, settings)
    if runs == 1:
        assert ModelValidator(graph).validate_all(many(1, steps=1_000_000)) == []


def test_as_many_steps_as_there_can_be():
    """The limit itself is allowed, also without charts."""
    flow, lake = Constant("Flow", 1.0), WaterStore("Lake")
    assert ModelValidator(model(flow, charts=["Flow.value"])).validate_all(many(1, steps=50_000_000)) == []
    graph = model(Constant("Flow", 1.0), lake, links=["Flow.value > Lake.inflow"])
    assert ModelValidator(graph).validate_all(many(1, steps=50_000_000)) == []


@pytest.mark.parametrize("numbers, message", [
    (dict(runs=0), "The number of runs must be a whole number from 1 to 1,000"),
    (dict(runs=1001), "The number of runs must be a whole number from 1 to 1,000"),
    (dict(runs=2.5), "The number of runs must be a whole number from 1 to 1,000"),
    (dict(seed=-1), "The random seed must be a whole number from 0 to 999,999,999"),
    (dict(seed=10 ** 9), "The random seed must be a whole number from 0 to 999,999,999"),
])
def test_numbers_that_cannot_be_used(numbers, message):
    settings = SimulationSettings(0.0, 10.0, 1.0, "elapsed", None, **numbers)
    with pytest.raises(SimulationError) as refused:
        run(filled_store(), settings)
    assert [error.message for error in refused.value.errors] == [message]


# ── Progress, stop and snapshots ──────────────────────────────────────────────

@pytest.mark.parametrize("runs, steps", [(1, 10), (1, 5000), (50, 30), (1000, 3)])
def test_progress_counts_all_steps_and_is_told_when_it_can_be_seen(runs, steps):
    seen = []
    run(filled_store(), many(runs, steps), progress_callback=seen.append)
    assert seen == sorted(seen) and seen[-1] == 1.0
    assert len(seen) == min(runs * steps, 200)
    assert max(np.diff([0.0, *seen])) < 1 / min(runs * steps, 200) + 0.005


def test_stop_during_the_runs():
    graph, settings = filled_store(), many(100)
    runner = SimulationRunner(graph, settings)
    with pytest.raises(SimulationAborted) as stopped:
        runner.run(progress_callback=lambda fraction: runner.stop() if fraction >= 0.25 else None)
    assert (stopped.value.run, stopped.value.step) == (25, 0)
    assert runner.run().runs == 100      # the runner can be used again


def test_stop_before_the_first_step():
    runner = SimulationRunner(filled_store(), many(5))
    runner.stop()
    with pytest.raises(SimulationAborted) as stopped:
        runner.run()
    assert (stopped.value.run, stopped.value.step) == (0, 0)
    assert runner.run().runs == 5


def test_stop_while_the_ranges_are_worked_out(monkeypatch):
    monkeypatch.setattr(results_module, "_AT_ONCE", 1)
    runner, worked_out = SimulationRunner(filled_store(), many(5)), []
    of_a_part = results_module.median_and_range

    def stop_after_two(rows):
        worked_out.append(1)
        if len(worked_out) == 2:
            runner.stop()
        return of_a_part(rows)

    monkeypatch.setattr(results_module, "median_and_range", stop_after_two)
    with pytest.raises(SimulationAborted):
        runner.run()
    assert len(worked_out) == 2


@pytest.mark.parametrize("steps, percent, between", [
    (200, 5, 10), (200, 10, 20), (200, 25, 50), (365, 10, 36), (365, 25, 91), (7, 25, 1), (3, 5, 1),
    (200, 0, 1), (7, 0, 1)])
def test_a_snapshot_every_so_many_per_cent_of_the_steps(steps, percent, between):
    """With 0 there is one of every step. The last step always has one."""
    seen = []
    run(filled_store(), many(1, steps), debug_callback=lambda state, order, step: seen.append(step),
        debug_interval=percent)
    assert seen == sorted({*range(0, steps, between), steps - 1})


def test_snapshots_are_those_of_the_first_run():
    seen = []
    run(filled_store(), many(5), debug_callback=lambda state, order, step: seen.append((state.run.run, step)))
    alone = []
    run(filled_store(), many(1), debug_callback=lambda state, order, step: alone.append((state.run.run, step)))
    assert seen == alone and len(seen) > 5


# ── Errors ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("runs, message", [
    (1, "out of rain"), (5, "In run 3 of 5: out of rain"), (1000, "In run 3 of 1,000: out of rain")])
def test_an_error_says_in_which_run_it_came_up(monkeypatch, runs, message):
    failing, draw = 0 if runs == 1 else 2, RandomValue.compute

    def fail(element, state, inputs):
        if (state.run.run, state.step) == (failing, 7):
            raise ValueError("out of rain")
        draw(element, state, inputs)

    monkeypatch.setattr(RandomValue, "compute", fail)
    with pytest.raises(ValueError if runs == 1 else RunFailed) as failed:
        run(filled_store(), many(runs))
    assert str(failed.value) == message
    if runs > 1:
        assert isinstance(failed.value.__cause__, ValueError)


def test_an_error_outside_the_runs_names_no_run(monkeypatch):
    graph = filled_store()
    with monkeypatch.context() as patch:
        patch.setattr(RandomValue, "prepare_run", lambda *_: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            run(graph, many(5))
    monkeypatch.setattr(results_module, "median_and_range", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run(graph, many(5))


# ── Warnings ──────────────────────────────────────────────────────────────────

def test_an_overflow_is_told_once_with_the_number_of_runs(caplog):
    graph = model(feed(low=0, high=1, drawn="once"), Constant("Use", 0.5),
                  WaterStore("Lake", initial_storage=5, upper_bound=10),
                  links=["Feed.value > Lake.inflow", "Use.value > Lake.outflow"], charts=["Feed.value"])
    results = run(graph, many(100, steps=20))
    # The store gets 10 more than it gives in 20 steps if the inflow is 1, so it is full from 0.75 on
    count = int((runs_of(results, "Feed.value")[:, 0] > 0.75).sum())
    assert 10 < count < 40
    assert results.notes == [f"'Lake' overflowed in {count} of 100 runs"]
    assert results.warnings == warnings(caplog) == []


def test_a_formula_that_fails_is_told_once_with_the_number_of_runs(caplog):
    graph = model(feed(low=0, high=2, drawn="once"), Expression("Loss", "log(Feed - 1)"),
                  Selector("Pick", cases=[["Feed > 1", "1"]], otherwise="sqrt(Feed - 1)"),
                  charts=["Loss.value", "Pick.value", "Feed.value"])
    results = run(graph, many(100, steps=20))
    count = int((runs_of(results, "Feed.value")[:, 0] < 1).sum())
    assert 30 < count < 70 and results.warnings == warnings(caplog)
    loss, pick = results.warnings
    assert loss.startswith(f"Expression 'Loss' could not be worked out in {count} of 100 runs, and was 0 in those steps: ")
    assert pick.startswith(f"Selector 'Pick', Otherwise could not be worked out in {count} of 100 runs, "
                           "and was 0 in those steps: ")
    caplog.clear()
    alone = run(graph, many(1, steps=20, seed=next(
        seed for seed in range(50) if runs_of(run(graph, many(1, 1, seed=seed)), "Feed.value")[0, 0] < 1)))
    assert [line.partition(":")[0] for line in alone.warnings] == [
        "Expression 'Loss' could not be worked out in 20 of 20 steps, and was 0 there",
        "Selector 'Pick', Otherwise could not be worked out in 20 of 20 steps, and was 0 there"]
    assert warnings(caplog)[-2:] == alone.warnings


def test_a_balance_that_does_not_close_is_told_once(caplog, monkeypatch):
    monkeypatch.setattr(Tank, "LOST", 0.5)
    graph = model(feed(), Tank("Tank"), links=["Feed.value > Tank.filling"])
    results = run(graph, many(7))
    assert results.warnings == ["The water balance of 'Tank' does not close in 7 of 7 runs"] == warnings(caplog)


@pytest.mark.filterwarnings("ignore:overflow encountered")
def test_a_balance_that_is_unknown_is_told_once(caplog):
    huge = RandomValue("Feed", element_id="feed", distribution="table", values=[[1, 1], [1e308, 1]])
    graph = model(huge, Expression("Same", "Feed"), Pool("Dam"),
                  links=["Feed.value > Dam.inflow_1", "Same.value > Dam.inflow_2"], charts=["Feed.value"])
    results = run(graph, many(40))
    count = int((runs_of(results, "Feed.value")[:, 0] > 1).sum())
    assert 0 < count < 40
    line = f"The water balance of 'Dam' is unknown in {count} of 40 runs, since a flow was not a number"
    assert results.warnings == [line] == warnings(caplog)


def test_only_a_single_run_has_balances():
    graph = filled_store()
    assert run(graph, many(3)).balances == {}
    single = run(graph, many(1))
    assert len(single.balances) == 1 and single.warnings == []


# ── The rain ──────────────────────────────────────────────────────────────────

def test_the_rain_of_every_run_is_another_one():
    graph = model(RainGenerator("Rain", element_id="rain"), charts=["Rain.value"])
    rows  = runs_of(run(graph, many(200, 365)), "Rain.value")
    assert len({row.tobytes() for row in rows}) == 200
    assert rows.mean() == pytest.approx(8 / 3, rel=0.02)
