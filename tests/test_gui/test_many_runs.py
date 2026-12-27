"""Many runs in the window: the settings, the progress, and old results until new ones arrive."""
import csv
import gc
import re
import sys
import time
import weakref
from pathlib import Path

import numpy as np
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFileDialog, QLabel, QMessageBox

from hydrosim.engine import results as results_module
from hydrosim.engine.results import ResultsStore
from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui.results.hydrograph_widget import _SeriesRow
from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant, Expression, RandomValue, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    LEFT, click_command, edit, element, in_dialog, item, listed, log_text, offers_a_run, open_example, press,
    problems_shown, progress_shown, run_state, step_shown,
)
from tests.test_gui.test_undo import HAWKESBURY, results, run, starred, undo

OK = QMessageBox.StandardButton.Ok


def lake_model(charts=("Lake", "Rain")):
    """A store that a random inflow fills, and a chart of each of these elements."""
    graph = ModelGraph()
    rain = RandomValue("Rain", element_id="rain", high=2, drawn="step")
    lake = WaterStore("Lake", element_id="lake", initial_storage=5, upper_bound=8)
    for new in (rain, lake, Constant("Use", 0.8, position=(0.0, 200.0))):
        editing.add(graph, new)
    editing.link(graph, rain.id, "value", lake.id, "inflow")
    editing.link(graph, graph.get_element_by_name("Use").id, "value", lake.id, "outflow")
    for name in charts:
        chart = TimeHistoryResult(f"{name}_chart", element_id=f"{name}_chart")
        editing.add(graph, chart)
        source = graph.get_element_by_name(name)
        editing.link(graph, source.id, next(iter(source.output_ports)), chart.id, "series_1")
    return graph


def many(runs, steps=30, seed=1):
    return SimulationSettings(0.0, float(steps), 1.0, "elapsed", None, runs=runs, seed=seed)


def start(window, runs=1, steps=30, graph=None):
    window._start_model(graph or lake_model(), many(runs, steps), saved=True)


def set_runs(window, runs, seed=None, steps=None):
    """In the dialog, as a user does it."""
    def act(dialog):
        dialog._runs_box.setValue(runs)
        if seed is not None:
            dialog._seed_box.setValue(seed)
        if steps is not None:
            dialog._end_spin.setValue(steps)
        dialog.accept()

    in_dialog(window._act_sim_settings.trigger, act)


def log(window):
    """Its lines without their times."""
    return [re.sub(r"^\[[\d:]+\] ", "", line) for line in log_text(window).splitlines()]


def shown_series(dashboard):
    """What the lines of all the charts show, by the title of the tab."""
    return {tab.title: [line.get_ydata() for line in tab._plot.ax1.get_lines()]
            for tab in dashboard._tabs.values()}


# ── The settings ──────────────────────────────────────────────────────────────

def test_the_number_of_runs_in_the_settings(window, qtbot):
    start(window)
    run(window, qtbot)
    assert results(window) == "current" and step_shown(window) == "Daily, 30 steps"
    set_runs(window, 100, seed=7)
    assert (repr(window._sim_settings.runs), repr(window._sim_settings.seed)) == ("100", "7")
    assert results(window) == "out of date" and starred(window)
    assert step_shown(window) == "Daily, 30 steps, 100 runs"

    undo(window, qtbot)
    assert (repr(window._sim_settings.runs), repr(window._sim_settings.seed)) == ("1", "1")
    assert results(window) == "current" and not starred(window)
    assert step_shown(window) == "Daily, 30 steps"
    window._act_redo.trigger()
    assert window._sim_settings == many(100, seed=7)
    assert (repr(window._sim_settings.runs), repr(window._sim_settings.seed)) == ("100", "7")

    set_runs(window, 100, seed=8)       # the seed alone is a change too
    assert results(window) == "out of date"
    undo(window, qtbot)
    assert window._sim_settings.seed == 7


def test_the_settings_say_what_the_numbers_do(window):
    start(window, runs=20)
    texts, ranges = [], []

    def act(dialog):
        texts.extend(label.text() for label in dialog.findChildren(QLabel))
        ranges.extend((box.minimum(), box.maximum(), box.value(), box.text())
                      for box in (dialog._runs_box, dialog._seed_box))
        dialog.accept()

    in_dialog(window._act_sim_settings.trigger, act)
    assert {"Number of runs", "Random seed",
            "Only used when the model has a Random Value or Rain Generator."} <= set(texts)
    assert ranges == [(1, 1000, 20, "20"), (0, 999_999_999, 1, "1")]
    assert not starred(window)      # OK without a change


def test_the_bottom_line_promises_no_runs_that_are_not_made(window, qtbot):
    """The list of problems has a note why there is only one run, and the log has the same words, once."""
    note = ("100 runs are asked for, but nothing in the model is random, so it is run once. Add a Random Value or "
            "a Rain Generator, or set the number of runs to 1 in Run > Settings.")
    open_example(window, HAWKESBURY)
    set_runs(window, 100)
    assert step_shown(window) == "Daily, 365 steps"
    run(window, qtbot)
    assert window._results_store.runs == 1
    assert run_state(window) == "Finished, 365 steps"
    assert [line for line in log(window) if "run once" in line] == [f"  ⚠  {note}"]
    click_command(window, window._act_check)
    assert ("note", note) in listed(window) and problems_shown(window) == "No problems"

    editing.add(window._graph, RandomValue("Spare"))
    window._after_edit()
    assert step_shown(window) == "Daily, 365 steps"      # it is not connected
    editing.link(window._graph, element(window, "Spare").id, "value", element(window, "SoilMoisture_Plot").id,
                 element(window, "SoilMoisture_Plot").growing_inputs()[-1])
    window._after_edit()
    assert step_shown(window) == "Daily, 365 steps, 100 runs"
    click_command(window, window._act_check)
    assert not any("run once" in text for _, text in listed(window))


def test_a_run_with_one_step(window, qtbot):
    """It is "1 step", wherever its length is told."""
    start(window, runs=1, steps=1)
    assert step_shown(window) == "Daily, 1 step"
    run(window, qtbot)
    assert run_state(window) == "Finished, 1 step"
    click_command(window, window._act_results)
    assert "•  1 step  •" in window._result_mgr._dashboard._status.currentMessage()
    assert any("1 step " in line for line in log(window)) and not any("1 steps" in line for line in log(window))
    set_runs(window, 100)
    assert step_shown(window) == "Daily, 1 step, 100 runs"


def test_an_autosave_and_a_file_keep_both_numbers(window, home, boxes, qtbot):
    start(window)
    set_runs(window, 250, seed=99)
    window._autosave()
    for path in (window._autosave_file, home / "mine.hydrosim"):
        if path == home / "mine.hydrosim":
            boxes.replies = [path]
            window._act_save.trigger()
        window._load_file(path)
        assert (repr(window._sim_settings.runs), repr(window._sim_settings.seed)) == ("250", "99")
        set_runs(window, 250, seed=99)


# ── What is said about many runs ──────────────────────────────────────────────

def test_the_bottom_line_after_many_runs(window, qtbot):
    start(window, runs=100)
    run(window, qtbot)
    assert window._results_store.runs == 100
    assert run_state(window) == "Finished, 100 runs of 30 steps"
    click_command(window, window._act_results)
    status = window._result_mgr._dashboard._status.currentMessage()
    assert "•  100 runs of 30 steps, of which the median is shown  •" in status


@pytest.mark.parametrize("runs, amount, more", [
    (1000, "1,000 runs of 3,650 steps", ", of which the median is shown"), (1, "3,650 steps", "")])
def test_the_time_that_a_run_took(window, runs, amount, more):
    """It stands in the results window. The bottom line has no room for it."""
    start(window, runs=runs, steps=3650)
    store = ResultsStore(np.arange(3650.0), [], {}, runs)
    store.completed_steps = 3650
    for seconds, shown in ((2.14, "2140 ms"), (0.345, "345 ms"), (75, "75000 ms")):
        store.run_duration_s = seconds
        window._on_sim_finished(store, window._graph, snapshot.numbers(window._history.current))
        assert run_state(window) == f"Finished, {amount}"
        status = window._result_mgr._dashboard._status.currentMessage()
        assert f"  •  {amount}{more}  •  " in status and status.endswith(f"  •  {shown}")


@pytest.mark.parametrize("runs", [1, 20])
@pytest.mark.parametrize("steps, text", [(1, "1 step"), (1500, "1,500 steps")])
def test_steps_are_counted_alike_everywhere(window, qtbot, runs, steps, text):
    start(window, runs=runs, steps=steps)
    run(window, qtbot)
    whole = text if runs == 1 else f"20 runs of {text}"
    assert step_shown(window) == f"Daily, {text}" + (", 20 runs" if runs > 1 else "")
    assert run_state(window) == f"Finished, {whole}"
    click_command(window, window._act_results)
    assert f"  •  {whole}" in window._result_mgr._dashboard._status.currentMessage()
    said = {steps for line in log(window) for steps in re.findall(r"[\d,]+ steps?\b", line)}
    assert said == {text}


def test_the_log_of_many_runs(window, qtbot):
    graph = lake_model()
    editing.add(graph, Expression("Loss", "log(Rain - 1)"))
    start(window, runs=40, graph=graph)
    run(window, qtbot)
    lines = log(window)
    assert "Run: 40 runs of 30 steps, Δt = 1 day" in lines
    assert "Starting simulation: 6 elements, 40 runs of 30 steps  (Δt = 1 day, random seed 1)" in lines
    assert any(line.startswith("Simulation complete: 40 runs of 30 steps in ") for line in lines)
    (overflow,) = [line for line in lines if "overflowed" in line]
    (failed,)   = [line for line in lines if "could not be worked out" in line]
    assert overflow.startswith("  'Lake' overflowed in ") and overflow.endswith(" of 40 runs")
    assert failed.startswith("  ⚠  Expression 'Loss' could not be worked out in 40 of 40 runs, and was 0 in those steps: ")
    assert not any("DEBUG" in line or "balance" in line for line in lines)


def test_the_debug_log_of_many_runs(window, qtbot):
    window._act_debug.setChecked(True)
    start(window, runs=40)
    run(window, qtbot)
    lines = log(window)
    assert sum("── Step 0 " in line for line in lines) == 1
    assert "[DEBUG] The steps that follow are those of the first of the 40 runs" in lines
    assert not any("Water balance of" in line for line in lines)

    set_runs(window, 1)
    window._log_dock._text.clear()
    run(window, qtbot)
    assert any("Water balance of 'Lake'" in line for line in log(window))
    assert not any("The steps that follow" in line for line in log(window))


# ── During the runs ───────────────────────────────────────────────────────────

@pytest.fixture
def progress(window, monkeypatch):
    """What the button at the top shows during a run, each time that this changes."""
    seen, set_progress = [], window._ribbon.set_progress

    def noted(fraction):
        set_progress(fraction)
        if fraction is not None:        # which is the end of the run
            seen.append(progress_shown(window))

    monkeypatch.setattr(window._ribbon, "set_progress", noted)
    return seen


def test_the_progress_never_goes_back(window, qtbot, progress):
    start(window, runs=300)
    for _ in range(2):
        progress.clear()
        press(window, qtbot, Qt.Key.Key_F5)
        assert progress == [0.0]        # and not where the run before it ended
        qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
        assert progress == sorted(progress) and progress[-1] == 1.0
        assert 100 < len(progress) <= 201


@pytest.mark.parametrize("changed", [False, True])
def test_stop_keeps_the_results_before(window, qtbot, changed):
    start(window, runs=3)
    run(window, qtbot)
    before, summary = window._results_store, run_state(window)
    set_runs(window, 1000, steps=10_000)      # takes minutes
    if not changed:     # as if the results before were of this model
        window._run_numbers = snapshot.numbers(window._history.current)
        window._show_model_state()
    kept = "out of date" if changed else "current"
    assert results(window) == kept

    press(window, qtbot, Qt.Key.Key_F5)
    qtbot.waitSignal(window._sim_thread.progress, timeout=20_000).wait()
    assert results(window) == kept and window._results_store is before
    asked = time.perf_counter()
    press(window, qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert time.perf_counter() - asked < 2
    assert run_state(window) == ("Stopped, results out of date" if changed else "Stopped")
    assert results(window) == kept and window._results_store is before
    assert window._result_mgr.has("Lake_chart") and item(window, "Lake_chart")._has_results
    assert any(re.match(r"Simulation stopped by user in run \d+ of 1,000 at step \d+  \(t=", line)
               for line in log(window))

    undo(window, qtbot)
    if changed:
        assert results(window) == "current" and run_state(window) == summary


def test_stop_while_the_ranges_are_worked_out(window, qtbot, monkeypatch):
    """That can take seconds, and the window can be used meanwhile."""
    monkeypatch.setattr(results_module, "_AT_ONCE", 1)
    of_a_part = results_module.median_and_range
    monkeypatch.setattr(results_module, "median_and_range", lambda rows: (time.sleep(0.05), of_a_part(rows))[1])
    start(window, runs=2, steps=1000)     # 2 charts of 1000 steps, each step by itself: 100 seconds
    press(window, qtbot, Qt.Key.Key_F5)
    qtbot.waitUntil(lambda: progress_shown(window) == 1.0, timeout=20_000)
    qtbot.wait(100)
    assert not window._act_run.isEnabled() and results(window) == "none"
    asked = time.perf_counter()
    click_command(window, window._act_stop)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert time.perf_counter() - asked < 2
    assert results(window) == "none" and run_state(window) == "Stopped"


def test_an_error_keeps_the_results_before(window, qtbot, boxes, monkeypatch):
    start(window, runs=3)
    run(window, qtbot)
    before = window._results_store
    with monkeypatch.context() as patch:
        patch.setattr(SimulationRunner, "run", lambda *args, **kwargs: 1 / 0)
        run(window, qtbot)
    assert listed(window)[-1] == ("error", "The run failed: division by zero.") and boxes.shown == []
    assert results(window) == "current" and window._results_store is before
    window._result_mgr._dashboard._tabs["Lake_chart"]._draw()


def test_an_error_says_in_which_run_it_came_up(window, qtbot, boxes, monkeypatch):
    begin = RandomValue.initialise

    def fail(element, state):
        if state.run.run == 36:
            raise ValueError("out of rain")
        begin(element, state)

    monkeypatch.setattr(RandomValue, "initialise", fail)
    start(window, runs=100)
    run(window, qtbot)
    assert listed(window)[-1] == ("error", "The run failed: In run 37 of 100: out of rain.") and boxes.shown == []
    assert "ERROR: In run 37 of 100: out of rain" in log(window)


def test_too_many_values_are_refused_before_the_start(window, qtbot, boxes):
    start(window, runs=3)
    run(window, qtbot)
    before = window._results_store
    set_runs(window, 1000, steps=36_500)
    press(window, qtbot, Qt.Key.Key_F5)
    assert listed(window)[0] == ("error", (
        "1,000 runs of 36,500 steps with 2 charted outputs give 73,000,000 values, "
        "and at most 50,000,000 can be kept. "
        "Make at most 684 runs, or use a longer timestep or fewer outputs in charts."))
    assert problems_shown(window) == "1 problem" and boxes.shown == []
    assert window._sim_thread is None and window._act_run.isEnabled()
    assert results(window) == "out of date" and window._results_store is before


def test_a_new_model_during_the_runs(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    click_command(window, window._act_results)
    set_runs(window, 1000, steps=10_000)
    window._saved_state = window._history.current
    press(window, qtbot, Qt.Key.Key_F5)
    thread = window._sim_thread
    qtbot.waitSignal(thread.progress, timeout=20_000).wait()
    window._act_new.trigger()
    assert thread.isFinished()
    qtbot.wait(50)
    assert results(window) == "none" and window._results_store is None
    assert window._result_mgr._dashboard is None and run_state(window) == "Ready"
    assert step_shown(window) == "Daily, 365 steps"
    assert window._act_run.toolTip().endswith("Add elements first") and progress_shown(window) is None


@pytest.mark.parametrize("ending", ["finished", "error"])
def test_the_window_gets_its_turn_often_during_a_run(window, qtbot, boxes, monkeypatch, ending):
    """
    Python lets another thread wait 5 ms for its turn. A drawing of the window needs hundreds
    of turns, and took half a second.
    """
    usual, during, run_all = sys.getswitchinterval(), [], SimulationRunner.run

    def noted(*args, **kwargs):
        during.append(sys.getswitchinterval())
        return run_all(*args, **kwargs) if ending == "finished" else 1 / 0

    monkeypatch.setattr(SimulationRunner, "run", noted)
    start(window, runs=3)
    run(window, qtbot)
    assert during[0] <= 0.001 < usual == sys.getswitchinterval()


def test_no_second_run_from_the_bottom_line(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    set_runs(window, 1000, steps=10_000)
    run_now = window._bottom_line._run
    assert offers_a_run(window) and run_now.isEnabled()
    run_now.click()
    assert window._sim_thread is not None and results(window) == "out of date"
    assert not offers_a_run(window) and not run_now.isEnabled()
    window._act_stop.trigger()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert offers_a_run(window) and run_now.isEnabled()


# ── The results window ────────────────────────────────────────────────────────

def test_the_results_window_stays_open_and_shows_the_new_results(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    window._scene.element_double_clicked.emit("Lake_chart")
    dashboard = window._result_mgr._dashboard
    dashboard._current_tab()._btn_table.click()
    old, old_lines = window._results_store, shown_series(dashboard)

    set_runs(window, 50, steps=40)
    run(window, qtbot)
    new = window._results_store
    assert window._result_mgr._dashboard is dashboard and dashboard.isVisible()
    assert new is not old and new.runs == 50
    assert dashboard._current_tab()._result_element is element(window, "Lake_chart")
    assert dashboard._current_tab()._stack.currentIndex() == 1      # still the table
    assert dashboard._current_tab()._table._model.rowCount() == 40
    lines = shown_series(dashboard)
    assert lines.keys() == old_lines.keys() == {"Lake_chart", "Rain_chart"}
    assert np.array_equal(lines["Lake_chart"], [new.get_series("lake", "storage")])
    assert np.array_equal(lines["Rain_chart"], [new.get_series("rain", "value")])
    assert "50 runs of 40 steps" in dashboard._status.currentMessage()
    assert dashboard._status.currentMessage().startswith("  Tab 1 of 2  ")


def test_the_line_of_the_results_window_follows_the_tab(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    window._scene.element_double_clicked.emit("Rain_chart")
    dashboard = window._result_mgr._dashboard
    bar = dashboard._tab_widget.tabBar()

    def tab_shown():
        return dashboard._status.currentMessage().split("  •  ")[:2]

    amount = "3 runs of 30 steps, of which the median is shown"
    assert bar.count() == 2 and tab_shown() == ["  Tab 2 of 2", amount]
    qtbot.mouseClick(bar, LEFT, pos=bar.tabRect(0).center())
    assert tab_shown() == ["  Tab 1 of 2", amount]
    qtbot.keyClick(bar, Qt.Key.Key_Right)
    assert tab_shown() == ["  Tab 2 of 2", amount]

    said = []
    dashboard._status.messageChanged.connect(said.append)
    set_runs(window, 5)
    run(window, qtbot)
    amount = amount.replace("3 runs", "5 runs")
    assert tab_shown() == ["  Tab 2 of 2", amount]
    assert said and all("5 runs of 30 steps" in line for line in said)      # nothing of the old results
    qtbot.mouseClick(bar, LEFT, pos=bar.tabRect(0).center())
    assert tab_shown() == ["  Tab 1 of 2", amount]
    count = len(said)
    dashboard.close_all_tabs()
    assert len(said) == count


def test_old_results_can_be_looked_at_during_the_runs(window, qtbot, held_run):
    """They stay whole, though the model has other charts and settings by then."""
    held_run.set()
    start(window, runs=3)
    run(window, qtbot)
    held_run.clear()
    old = window._results_store
    lines = [old.get_series("lake", "storage")]
    set_runs(window, 20, steps=40)
    item(window, "Rain_chart").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    editing.link(window._graph, "rain", "value", "Lake_chart", "series_2")
    window._after_edit()

    press(window, qtbot, Qt.Key.Key_F5)
    assert results(window) == "out of date"
    window._scene.element_double_clicked.emit("Lake_chart")
    dashboard = window._result_mgr._dashboard
    assert dashboard.isVisible()
    assert np.array_equal(shown_series(dashboard)["Lake_chart"], lines)
    assert "  •  3 runs of 30 steps, " in dashboard._status.currentMessage()

    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    new = window._results_store
    assert results(window) == "current" and window._result_mgr._dashboard is dashboard
    shown = shown_series(dashboard)
    assert list(shown) == ["Lake_chart"]        # the chart that was deleted is gone
    assert np.array_equal(shown["Lake_chart"], [new.get_series("lake", "storage"), new.get_series("rain", "value")])


def test_a_run_without_charts_closes_the_results_window(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    click_command(window, window._act_results)
    for name in ("Lake_chart", "Rain_chart"):
        item(window, name).setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    run(window, qtbot)
    assert window._results_store.runs == 3 and run_state(window) == "Finished, 3 runs of 30 steps"
    assert window._result_mgr._dashboard is None and not offers_a_run(window)
    assert results(window) == "none"        # none that could be shown, see test_tabs.py for the reason


def test_old_results_do_not_stay_in_memory(window, qtbot):
    """Two times 400 MB would be too much for many computers."""
    start(window, runs=3)
    run(window, qtbot)
    click_command(window, window._act_results)
    window._result_mgr._dashboard._current_tab()._btn_table.click()
    old = weakref.ref(window._results_store)
    run(window, qtbot)
    gc.collect()
    assert old() is None
    old = weakref.ref(window._results_store)
    window._act_clear.trigger()
    gc.collect()
    assert old() is None


def test_export_of_many_runs(window, qtbot, tmp_path, monkeypatch):
    graph = lake_model()
    editing.link(graph, "lake", "storage", "Rain_chart", "series_2")
    start(window, runs=20, graph=graph)
    run(window, qtbot)
    window._result_mgr._dashboard._select_tab("Rain_chart")
    head, *rows = export_current(window, monkeypatch, tmp_path / "out.csv")
    assert head == ["time_days", "Rain.value", "Rain.value_p5", "Rain.value_p95",
                    "Lake.storage", "Lake.storage_p5", "Lake.storage_p95"]
    store = window._results_store
    low, high = store.get_band("lake", "storage")
    assert [row[4:] for row in rows] == [
        [f"{value:.12g}" for value in values] for values in zip(store.get_series("lake", "storage"), low, high)]


def export_current(window, monkeypatch, path):
    """The rows of the file, with the head first."""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
    window._result_mgr._dashboard.export_current()
    with open(path, newline="") as file:
        return list(csv.reader(file))


def test_each_export_has_the_series_of_its_chart(window, qtbot, boxes, folder, monkeypatch):
    """In their order, each once, and also those that are hidden at the moment."""
    graph = lake_model(charts=())
    charts = {"Both": (("rain", "value"), ("lake", "overflow"), ("rain", "value"), ("lake", "storage")),
              "Level": (("lake", "storage"),), "Empty": ()}
    for name, series in charts.items():
        chart = TimeHistoryResult(name, element_id=name)
        editing.add(graph, chart)
        for source, port in series:
            editing.link(graph, source, port, name, chart.growing_inputs()[-1])
    start(window, graph=graph)
    run(window, qtbot)
    dashboard, store = window._result_mgr._dashboard, window._results_store
    dashboard._select_tab("Both")
    for row in dashboard._current_tab()._series_panel.findChildren(_SeriesRow)[1:]:
        row._cb.click()

    boxes.replies = [OK]
    export_all(window, monkeypatch, folder)
    assert boxes.shown == [("Export Complete", f"Exported 3 file(s) to:\n{folder}")]
    files = {name.removesuffix(".csv"): [line.split(",") for line in lines] for name, lines in files_in(folder).items()}
    assert {name: rows[0] for name, rows in files.items()} == {
        "Both": ["time_days", "Rain.value", "Lake.overflow", "Lake.storage"],
        "Level": ["time_days", "Lake.storage"], "Empty": ["time_days"]}
    for name, rows in files.items():
        columns = [store.timesteps, *(store.get_series(*key) for key in dict.fromkeys(charts[name]))]
        assert rows[1:] == [[f"{time:.6f}", *(f"{value:.12g}" for value in values)] for time, *values in zip(*columns)]
        dashboard._select_tab(name)
        assert export_current(window, monkeypatch, folder / "one.csv") == rows


def export_all(window, monkeypatch, folder):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(folder))
    window._result_mgr._dashboard.export_all()


def test_export_of_all_charts(window, qtbot, boxes, tmp_path, monkeypatch):
    start(window)
    run(window, qtbot)
    boxes.replies = [OK]
    export_all(window, monkeypatch, tmp_path)
    assert boxes.shown == [("Export Complete", f"Exported 2 file(s) to:\n{tmp_path}")]
    assert {path.name for path in tmp_path.glob("*.csv")} == {"Lake_chart.csv", "Rain_chart.csv"}


def test_export_names_the_files_that_could_not_be_written(window, qtbot, boxes, tmp_path, monkeypatch):
    """In one message, however many there are."""
    start(window)
    run(window, qtbot)
    (tmp_path / "Rain_chart.csv").mkdir()       # as good as a file that is open in a spreadsheet
    boxes.replies = [OK, OK]
    export_all(window, monkeypatch, tmp_path)
    assert boxes.shown.pop() == ("Export Incomplete", (
        f"1 of 2 files were written to:\n{tmp_path}\n\nNot written:\nRain_chart.csv: Permission denied"))
    assert (tmp_path / "Lake_chart.csv").is_file()

    (tmp_path / "Lake_chart.csv").unlink()
    (tmp_path / "Lake_chart.csv").mkdir()
    export_all(window, monkeypatch, tmp_path)
    ((_, text),) = boxes.shown
    assert text.startswith("0 of 2 files were written to:")
    assert text.endswith("Lake_chart.csv: Permission denied\nRain_chart.csv: Permission denied")


def run_with_titles(window, qtbot, titles):
    """A run of a model with a chart for each of these, and what an exported file must hold."""
    graph = lake_model(charts=())
    for n, title in enumerate(titles):
        chart = TimeHistoryResult(f"Chart{n}", element_id=f"chart{n}", title=title)
        editing.add(graph, chart)
        editing.link(graph, "lake", "storage", chart.id, "series_1")
    start(window, graph=graph)
    run(window, qtbot)
    store = window._results_store
    return ["time_days,Lake.storage", *(
        f"{time:.6f},{value:.12g}" for time, value in zip(store.timesteps, store.get_series("lake", "storage")))]


@pytest.fixture
def folder(tmp_path):
    """An empty one for the files."""
    (tmp_path / "out").mkdir()
    return tmp_path / "out"


def files_in(folder):
    """What is really there. A name with ":" would be an empty file, with the numbers out of sight."""
    return {path.name: path.read_text(encoding="utf-8").splitlines() for path in folder.iterdir()}


@pytest.mark.filterwarnings("ignore:Glyph")      # not all of these can be drawn
@pytest.mark.parametrize("title, name", [
    ("Flow: dam", "Flow_ dam"), ("a/b", "a_b"), ("a:b", "a_b"), ('\\/:*?"<>|', "_________"),
    ("a\nb\tc\x7f", "a_b_c_"),
    ("CON", "_CON"), ("nul", "_nul"), ("Aux.old", "_Aux.old"), ("COM1 .x", "_COM1 .x"), ("lpt\u00b2", "_lpt\u00b2"),
    ("Console", "Console"), ("COM10", "COM10"),
    ("Lake. .", "Lake"), ("Lake?.", "Lake_"), (".5 m", ".5 m"),
    ("", "Chart0"), (" . ", "chart"), ("...", "chart"),
    ("x" * 300, "x" * 80), ("x" * 79 + " and more", "x" * 79),
    ("Zufluss f\u00fcr \u6c34", "Zufluss f\u00fcr \u6c34"), ("\u6c34" * 300, "\u6c34" * 80),
    ("Rain & flow, 100% (m\u00b3)", "Rain & flow, 100% (m\u00b3)"),
])
def test_a_chart_is_exported_whatever_its_title(window, qtbot, boxes, folder, monkeypatch, title, name):
    numbers = run_with_titles(window, qtbot, [title, "Other"])
    boxes.replies = [OK]
    export_all(window, monkeypatch, folder)
    assert files_in(folder) == {f"{name}.csv": numbers, "Other.csv": numbers} and len(numbers) == 31
    assert boxes.shown == [("Export Complete", f"Exported 2 file(s) to:\n{folder}")]


@pytest.mark.parametrize("titles, names", [
    (["Lake", "Lake", "Lake"], ["Lake", "Lake (2)", "Lake (3)"]),
    (["Lake", "lake", "LAKE"], ["Lake", "lake (2)", "LAKE (3)"]),
    (["\u00dcber", "\u00fcber"], ["\u00dcber", "\u00fcber (2)"]),
    (["a/b", "a:b", "a_b"], ["a_b", "a_b (2)", "a_b (3)"]),
    (["Lake", "Lake (2)", "lake"], ["Lake", "Lake (2)", "lake (3)"]),
    (["Lake", "lake", "Lake (2)"], ["Lake", "lake (2)", "Lake (2) (2)"]),
    ([" . ", "..", "Chart"], ["chart", "chart (2)", "Chart (3)"]),
    (["CON", "con", "_con"], ["_CON", "_con (2)", "_con (3)"]),
    (["x" * 300, "x" * 299 + "y", "X" * 80], ["x" * 80, "x" * 80 + " (2)", "X" * 80 + " (3)"]),
])
def test_each_chart_has_a_file_of_its_own(window, qtbot, boxes, folder, monkeypatch, titles, names):
    """Also where Windows takes two names for one, as Lake and lake."""
    numbers = run_with_titles(window, qtbot, titles)
    boxes.replies = [OK, OK]
    for _ in range(2):      # the second time over the files of the first
        export_all(window, monkeypatch, folder)
        assert files_in(folder) == {f"{name}.csv": numbers for name in names}
        assert boxes.shown.pop() == ("Export Complete", f"Exported {len(titles)} file(s) to:\n{folder}")


def test_an_export_takes_the_place_of_an_earlier_one(window, qtbot, boxes, folder, monkeypatch):
    numbers = run_with_titles(window, qtbot, ["Lake", "a:b"])
    for name in ("Lake.csv", "a_b.csv", "Lake (2).csv"):
        (folder / name).write_text("old")
    boxes.replies = [OK]
    export_all(window, monkeypatch, folder)
    assert files_in(folder) == {"Lake.csv": numbers, "a_b.csv": numbers, "Lake (2).csv": ["old"]}


def test_the_choosers_propose_the_name_of_the_export(window, qtbot, boxes):
    """For the numbers of one chart, and for its picture."""
    run_with_titles(window, qtbot, ["a/b", "A:B", "CON"])
    dashboard = window._result_mgr._dashboard

    def proposed():
        names = []
        for tab in dashboard._tabs.values():
            dashboard._tab_widget.setCurrentWidget(tab)
            boxes.replies = ["", ""]        # Cancel
            dashboard.export_current()
            tab._plot.toolbar.save_figure()
            names.append([Path(text).name for _, text in boxes.shown])
            boxes.shown.clear()
        return names

    assert proposed() == [["a_b.csv", "a_b.png"], ["A_B (2).csv", "A_B (2).png"], ["_CON.csv", "_CON.png"]]
    edit(window, "Chart0", lambda dialog: dialog._title_field.setText("Level?"))
    assert proposed() == [["Level_.csv", "Level_.png"], ["A_B.csv", "A_B.png"], ["_CON.csv", "_CON.png"]]


def test_what_a_card_shows_after_many_runs(window, qtbot):
    """Only that there are results: the numbers on a card are those of the model."""
    start(window, runs=1)
    before = {name: card.element.to_dict() for name, card in window._scene.element_items.items()}
    set_runs(window, 50)
    run(window, qtbot)
    cards = window._scene.element_items
    assert {name for name, card in cards.items() if card._has_results} == {"Lake_chart", "Rain_chart"}
    assert {name: card.element.to_dict() for name, card in cards.items()} == before


def test_a_saved_model_with_runs_opens_with_them(window, home, qtbot):
    path = home / "many.hydrosim"
    ModelSerialiser.save(lake_model(), many(30, seed=5), path)
    window._load_file(path)
    assert step_shown(window) == "Daily, 30 steps, 30 runs" and not starred(window)
    edit(window, "Use", lambda dialog: dialog._value_spin.setValue(0.5))
    undo(window, qtbot)
    assert not starred(window) and window._sim_settings == many(30, seed=5)
