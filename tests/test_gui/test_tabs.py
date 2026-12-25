"""
The tabs of the main window: which commands there are and where, what each of them does, and why
one is off, whatever happened before.
"""
import json
from collections import Counter

import pytest
from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QDockWidget, QFileDialog, QLabel, QMessageBox, QPushButton, QToolButton,
)

from hydrosim.engine.results import ResultsStore
from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui import examples
from hydrosim.gui.main_window import MainWindow
from hydrosim.model import editing
from hydrosim.model.elements import Constant, TimeHistoryResult
from tests.test_gui.conftest import (
    _close_without_question, click_command, edit, element, in_dialog, item, open_example, press,
    progress_shown, text_contrast, text_field,
)
from tests.test_gui.test_many_runs import OK, lake_model, log, many, set_runs, start
from tests.test_gui.test_ribbon import click, menu_opened_by, tooltip
from tests.test_gui.test_undo import CTRL, HAWKESBURY, pill, run, undo

# The words of each tab, in groups. Those of Build are the elements, which are no commands
TABS = {
    "Home": [["New", "Open", "Recent", "Examples", "Save", "Save as"], ["Undo", "Redo", "Delete"], ["About", "Exit"]],
    "Build": [["Constant", "Time Series", "Lookup Table", "Schedule", "Random Value", "Rain Generator"],
              ["Water Store", "Reservoir", "Running Total", "Pool"],
              ["Lag", "Sum", "Splitter", "Allocator", "Routing"],
              ["Expression", "Selector", "Switch", "Peak"],
              ["Time History"]],
    "Run": [["Settings"], ["Run", "Stop", "Clear results"], ["Debug"]],
    "Results": [["Charts", "Export chart", "Export all"]],
    "View": [["Fit", "Zoom in", "Zoom out", "100 %"], ["Log"]],
}
KEYS = {
    "Ctrl+N": "New", "Ctrl+O": "Open", "Ctrl+S": "Save", "Ctrl+Shift+S": "Save as", "Ctrl+Q": "Exit",
    "Ctrl+Z": "Undo", "Ctrl+Y": "Redo", "Ctrl+Shift+Z": "Redo",
    "Ctrl+T": "Settings", "F5": "Run", "Escape": "Stop", "Ctrl+D": "Debug",
    "Ctrl+Shift+F": "Fit", "Ctrl+=": "Zoom in", "Ctrl+-": "Zoom out", "Ctrl+0": "100 %", "Ctrl+L": "Log",
}

# Why commands are off
NOTHING_DONE = {"Undo": "There is nothing to undo", "Redo": "There is nothing to redo"}
UNSELECTED   = {"Delete": "Select an element or a link first"}
NO_RUN       = {"Stop": "No run is going on"}
NEVER_OPENED = {"Recent": "You have not opened a model yet"}
OF_RESULTS   = ("Charts", "Export chart", "Export all")


def nothing_to_show(why):
    return dict.fromkeys((*OF_RESULTS, "Clear results"), why)


NO_RESULTS = nothing_to_show("Run the model first")
RUNNING    = dict.fromkeys(("Run", "Clear results"), "A run is going on")


def commands(window):
    """All of them by their words."""
    return {action.text(): action for action in window.actions()}


def off(window):
    """The commands that are off, and why, as their tooltips say it."""
    return {word: command.toolTip().split("\n", 1)[1]
            for word, command in commands(window).items() if not command.isEnabled()}


def tab_names(window):
    tabs = window._ribbon._tabs
    return [tabs.tabText(number) for number in range(tabs.count())]


def click_tab(window, name, double=False):
    tabs = window._ribbon._tabs
    click(tabs, tabs.tabRect(tab_names(window).index(name)).center(), double)


def row(window):
    """The words of the buttons below the tabs, from left to right."""
    shown = [button for button in window._ribbon.findChildren(QToolButton)
             if button.isVisible() and button.mapTo(window._ribbon, QPoint()).y() >= 32]
    return [button.text() for button in sorted(shown, key=lambda button: button.x())]


def store(window):
    return window._results_store


def finish(window, qtbot, held_run):
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    held_run.clear()


def preferences(home):
    return json.loads((home / ".hydrosim" / "preferences.json").read_text(encoding="utf-8"))


@pytest.fixture
def next_window(qtbot, boxes):
    """Opens another main window, as the next start does."""
    opened = []

    def open_one():
        opened.append(MainWindow())
        opened[-1].show()
        qtbot.waitExposed(opened[-1])
        return opened[-1]

    yield open_one
    for shown in opened:
        _close_without_question(shown)


# ── What there is ─────────────────────────────────────────────────────────────

def test_there_are_no_menus(window):
    assert window.menuBar().actions() == [] and not window.menuBar().isVisible()


def test_the_tabs_and_their_words(real_font, window):
    window.resize(2000, 800)
    assert window._ribbon.current == "Build"
    assert tab_names(window) == list(TABS)
    for name, groups in TABS.items():
        window._ribbon.show_tab(name)
        assert row(window) == [word for group in groups for word in group]
        shown = [[button.text() for button in items] for items, _ in window._ribbon._rows[name]._groups]
        assert shown == groups
    top = [button.text() for button in window._ribbon.findChildren(QToolButton)
           if button.isVisible() and button.mapTo(window._ribbon, QPoint()).y() < 32]
    assert top == ["Save", "Undo", "Redo", "Run"]


def test_every_command_belongs_to_the_window(window):
    """Its key works only then."""
    assert sorted(commands(window)) == sorted(
        word for name, groups in TABS.items() if name != "Build" for group in groups for word in group)


def test_every_command_says_what_it_does(window):
    """In a sentence of its own, without the names of the program for things."""
    for word, command in commands(window).items():
        command.set_available(True)
        heading, tip = command.toolTip().split("\n", 1)
        assert heading.split(" (")[0] == word and len(tip) > len(word) + 5 and not tip.endswith(".")
        assert not any(part in tip.lower() for part in ("csv export", "dashboard", "simulation", "canvas"))
    keys = {word: [key for key, of in KEYS.items() if of == word][0] for word in KEYS.values()} | {"Delete": "Del"}
    assert {word: command.toolTip().split("\n")[0] for word, command in commands(window).items()} == {
        word: f"{word} ({keys[word]})" if word in keys else word for word in commands(window)}


# ── The keyboard ──────────────────────────────────────────────────────────────

def test_every_key_works(window):
    ran = []
    for word, command in commands(window).items():
        command.triggered.disconnect()
        command.triggered.connect(lambda _, word=word: ran.append(word))
        command.set_available(True)
    for key, word in KEYS.items():
        QTest.keySequence(QApplication.focusWidget(), QKeySequence(key))
        assert ran == [word], key
        ran.clear()


def test_no_key_is_given_twice(window):
    keys = Counter(key.toString() for action in window.findChildren(QAction) for key in action.shortcuts())
    assert keys == Counter(QKeySequence(key).toString() for key in KEYS)


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_delete_works_after_clicks_on_the_buttons(window, qtbot, key):
    """They leave the keyboard to the canvas."""
    open_example(window, HAWKESBURY)
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    item(window, "PET").setSelected(True)
    click_command(window, window._act_undo)
    assert not window._history.can_undo
    click_tab(window, "View")
    click_command(window, window._act_zoom_in)
    qtbot.keyClick(QApplication.focusWidget(), key)
    assert element(window, "PET") is None


def test_the_canvas_has_the_keyboard(window, qtbot):
    """At the start, and after another model is opened from a text field."""
    assert QApplication.focusWidget() is window._canvas
    for change in (window._act_new.trigger, lambda: open_example(window, HAWKESBURY)):
        field = text_field(window)
        change()
        field.hide()
        assert QApplication.focusWidget() is window._canvas
    item(window, "PET").setSelected(True)
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Delete)
    assert element(window, "PET") is None


def test_ctrl_z_in_a_text_field_undoes_the_typing_only(window, qtbot):
    open_example(window, HAWKESBURY)
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    field = text_field(window)
    qtbot.keyClicks(field, "res")
    qtbot.keyClick(field, Qt.Key.Key_Z, CTRL)
    assert field.text() == "" and element(window, "RunoffCoeff").value == 0.5
    qtbot.keyClick(field, Qt.Key.Key_Z, CTRL)       # nothing is left of the typing
    assert window._history.can_undo and element(window, "RunoffCoeff").value == 0.5


def test_escape_in_a_dialog_does_not_stop_the_run(window, qtbot, held_run):
    open_example(window, HAWKESBURY)
    click_command(window, window._act_run)
    thread = window._sim_thread

    def act(dialog):
        qtbot.keyClick(QApplication.focusWidget() or dialog, Qt.Key.Key_Escape)
        assert not dialog.isVisible()

    in_dialog(lambda: click_command(window, window._act_sim_settings), act)
    assert window._sim_thread is thread and not thread._stop_requested
    press(window, qtbot, Qt.Key.Key_Escape)
    assert thread._stop_requested
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert pill(window) == "Stopped"


def test_escape_in_a_menu_closes_that_only(look, window, qtbot, held_run):
    """During a run. The next one stops it."""
    open_example(window, HAWKESBURY)
    click_command(window, window._act_run)
    thread, seen = window._sim_thread, []

    def escape():
        menu = QApplication.activePopupWidget()
        QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Escape)      # Qt finds out who gets it
        seen.append((menu, menu.isVisible()))
        menu.close()        # in any case, or the click below never returns

    QTimer.singleShot(30, escape)
    window._ribbon.show_tab("Home")
    click(next(button for button in window._ribbon.findChildren(QToolButton) if button.text() == "Examples"))
    qtbot.waitUntil(lambda: bool(seen))
    assert seen == [(window._example_menu, False)]
    assert window._sim_thread is thread and not thread._stop_requested
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    assert thread._stop_requested
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert pill(window) == "Stopped"


def test_run_keeps_the_keyboard_when_a_run_begins_and_ends(window, qtbot, held_run):
    open_example(window, HAWKESBURY)
    button = window._ribbon._run
    button.setFocus()
    qtbot.keyClick(button, Qt.Key.Key_Space)
    assert button.text() == "Stop" and QApplication.focusWidget() is button
    finish(window, qtbot, held_run)
    assert button.text() == "Run" and QApplication.focusWidget() is button


def buttons_of(window, command):
    """In the row, and at the top right if there is one."""
    for name, tab in window._ribbon._rows.items():
        if command in [button.action for button in tab.widgets]:
            window._ribbon.show_tab(name)
    return [button for button in window._ribbon.findChildren(QToolButton)
            if button.isVisible() and button.defaultAction() is command]


@pytest.mark.parametrize("at", [0, 1])
def test_a_key_pressed_twice_on_undo_deletes_nothing(window, qtbot, at):
    """Delete is the next button that is on."""
    open_example(window, HAWKESBURY)
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    item(window, "PET").setSelected(True)
    buttons_of(window, window._act_undo)[at].setFocus()
    for _ in range(2):
        qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Space)
    assert QApplication.focusWidget() is window._canvas
    assert element(window, "PET") is not None and window._act_redo.isEnabled()
    assert window._act_delete.isEnabled()


@pytest.mark.parametrize("word, at, switch_off", [
    *((word, at, None) for word in ("Undo", "Redo") for at in (0, 1)), ("Delete", 0, None), ("Clear results", 0, None),
    ("Delete", 0, "clear the selection"), *((word, 0, "Clear results") for word in OF_RESULTS),
    ("Run", 0, "New"), ("Run", 1, "New"),
])
def test_the_canvas_gets_the_keyboard_of_a_button_that_goes_off(window, qtbot, word, at, switch_off):
    """By a key on the button itself, or by something else."""
    start(window, runs=3)
    run(window, qtbot)
    if word in ("Undo", "Redo"):
        set_runs(window, 4)
    if word == "Redo":
        window._act_undo.trigger()
    item(window, "Lake_chart").setSelected(True)
    window._saved_state = window._history.current
    command = commands(window)[word]
    button = buttons_of(window, command)[at]
    button.setFocus()
    assert QApplication.focusWidget() is button
    if switch_off is None:
        qtbot.keyClick(button, Qt.Key.Key_Space)
    elif switch_off in commands(window):
        commands(window)[switch_off].trigger()
    else:
        window._scene.clearSelection()
    assert not command.isEnabled() and QApplication.focusWidget() is window._canvas


# ── Why a command is off ──────────────────────────────────────────────────────

def test_what_is_off_from_the_start_to_the_results(window, qtbot, held_run):
    at_the_start = {**NOTHING_DONE, **UNSELECTED, **NO_RUN, **NO_RESULTS}
    assert off(window) == {**at_the_start, **NEVER_OPENED, "Run": "Add elements first"}
    editing.add(window._graph, Constant("Rain"))
    window._after_edit()
    assert off(window) == {"Redo": NOTHING_DONE["Redo"], **UNSELECTED, **NO_RUN, **NO_RESULTS, **NEVER_OPENED}
    undo(window, qtbot)
    assert off(window) == {
        "Undo": NOTHING_DONE["Undo"], **UNSELECTED, **NO_RUN, **NO_RESULTS, **NEVER_OPENED,
        "Run": "Add elements first"}

    open_example(window, HAWKESBURY)
    assert off(window) == at_the_start
    item(window, "PET").setSelected(True)
    assert off(window) == {**NOTHING_DONE, **NO_RUN, **NO_RESULTS}
    next(iter(window._scene.connection_items.values())).setSelected(True)
    item(window, "PET").setSelected(False)
    assert "Delete" not in off(window)
    window._scene.clearSelection()

    press(window, qtbot, Qt.Key.Key_F5)
    during = {**NOTHING_DONE, **UNSELECTED, **nothing_to_show("A run is going on"), **RUNNING}
    assert off(window) == during
    finish(window, qtbot, held_run)
    assert off(window) == {**NOTHING_DONE, **UNSELECTED, **NO_RUN}

    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    assert window._stale_banner.isVisible()
    assert off(window) == {"Redo": NOTHING_DONE["Redo"], **UNSELECTED, **NO_RUN}
    press(window, qtbot, Qt.Key.Key_F5)
    assert off(window) == {"Redo": NOTHING_DONE["Redo"], **UNSELECTED, **RUNNING}
    finish(window, qtbot, held_run)
    window._act_save.trigger()
    assert off(window) == {"Redo": NOTHING_DONE["Redo"], **UNSELECTED, **NO_RUN}
    undo(window, qtbot)
    assert off(window) == {"Undo": NOTHING_DONE["Undo"], **UNSELECTED, **NO_RUN}

    click_command(window, window._act_clear)
    assert off(window) == {"Undo": NOTHING_DONE["Undo"], **UNSELECTED, **NO_RUN, **NO_RESULTS}


@pytest.mark.parametrize("ending", ["stop", "error", "new", "open"])
@pytest.mark.parametrize("results_before", [True, False])
def test_what_is_off_after_a_run_without_results(window, qtbot, boxes, held_run, monkeypatch, ending, results_before):
    path = open_example(window, HAWKESBURY)
    if results_before:
        press(window, qtbot, Qt.Key.Key_F5)
        finish(window, qtbot, held_run)
    press(window, qtbot, Qt.Key.Key_F5)
    assert off(window)["Run"] == "A run is going on"
    boxes.replies = [OK]
    if ending == "stop":
        click(window._ribbon._run)
    elif ending == "error":
        monkeypatch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)
        held_run.set()
    elif ending == "new":
        window._act_new.trigger()
    else:
        window._load_file(path)
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    assert progress_shown(window) is None and window._ribbon._run.text() == "Run"
    kept = results_before and ending in ("stop", "error")
    assert off(window) == {
        **NOTHING_DONE, **UNSELECTED, **NO_RUN, **({} if kept else NO_RESULTS),
        **({"Run": "Add elements first"} if ending == "new" else {})}


def test_a_model_that_is_emptied_during_a_run(window, qtbot, held_run):
    open_example(window, HAWKESBURY)
    press(window, qtbot, Qt.Key.Key_F5)
    for card in window._scene.element_items.values():
        card.setSelected(True)
    click_command(window, window._act_delete)
    assert window._graph.element_count == 0
    assert off(window)["Run"] == "A run is going on" and "Delete" in off(window)
    held_run.set()
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    assert off(window) == {"Redo": NOTHING_DONE["Redo"], **UNSELECTED, **NO_RUN, "Run": "Add elements first"}
    assert not window._run_now_btn.isEnabled() and window._stale_banner.isVisible()
    undo(window, qtbot)
    assert "Run" not in off(window) and window._run_now_btn.isEnabled()


def test_a_model_without_a_chart_has_results_but_nothing_to_show(window, qtbot):
    """The reason must not say that the model has to be run, because it was."""
    start(window, graph=lake_model(charts=()))
    run(window, qtbot)
    assert store(window) is not None and pill(window).startswith("Complete")
    without_a_chart = {word: off(window).get(word) for word in OF_RESULTS}
    assert without_a_chart == dict.fromkeys(OF_RESULTS, (
        "The last run had no chart: add a Time History and run again"))
    assert "Clear results" not in off(window)

    editing.add(window._graph, TimeHistoryResult("Chart", element_id="chart"))
    editing.link(window._graph, "rain", "value", "chart", "series_1")
    window._after_edit()
    assert set(OF_RESULTS) <= set(off(window))      # not before the next run
    run(window, qtbot)
    assert not set(OF_RESULTS) & set(off(window))


def test_the_reason_stands_beside_the_mouse(look, window):
    """On the button of the row, and on the one that is always there."""
    window.resize(1440, 800)
    window._ribbon.show_tab("Home")
    undo_buttons = [button for button in window._ribbon.findChildren(QToolButton)
                    if button.isVisible() and button.defaultAction() is window._act_undo]
    assert len(undo_buttons) == 2
    for button in undo_buttons:
        assert tooltip(button) == "Undo (Ctrl+Z)\nThere is nothing to undo"
    assert tooltip(window._ribbon._run) == "Run (F5)\nAdd elements first"


def test_save_is_always_on(window, qtbot, boxes, home):
    """Without a change too: it writes the file again, and says so."""
    path = home / "mine.hydrosim"
    assert window._act_save.isEnabled()
    window._on_open_example(examples.FIRST)
    assert not window._modified and window._act_save.isEnabled()
    boxes.replies = [path]
    click_command(window, window._act_save)
    written = path.stat().st_mtime_ns
    run(window, qtbot)
    assert not window._modified and pill(window).startswith("Complete")
    click_command(window, window._act_save)
    assert path.stat().st_mtime_ns > written and pill(window) == "Saved"
    press(window, qtbot, Qt.Key.Key_S, CTRL)
    assert window._act_save.isEnabled() and window._act_save_as.isEnabled()


# ── Recent files and examples ─────────────────────────────────────────────────

def test_the_recent_files(look, window, qtbot, home, boxes):
    open_example(window, HAWKESBURY)
    boxes.replies = [home / "Rain & flow.hydrosim"]
    window._act_save_as.trigger()
    window._ribbon.show_tab("Home")
    button = next(button for button in window._ribbon.findChildren(QToolButton) if button.text() == "Recent")
    menu = menu_opened_by(lambda: click(button), qtbot)
    assert [(entry.text(), entry.toolTip()) for entry in menu.actions()] == [
        ("Rain && flow.hydrosim", str(home / "Rain & flow.hydrosim")),      # drawn with one &
        (f"{HAWKESBURY}.hydrosim", str(home / f"{HAWKESBURY}.hydrosim"))]
    assert menu.toolTipsVisible()
    menu.actions()[1].trigger()
    assert window._model_path == home / f"{HAWKESBURY}.hydrosim"


def test_the_examples(look, window, qtbot):
    window._ribbon.show_tab("Home")
    button = next(button for button in window._ribbon.findChildren(QToolButton) if button.text() == "Examples")
    menu = menu_opened_by(lambda: click(button), qtbot)
    assert [entry.text() for entry in menu.actions()] == list(examples.EXAMPLES)
    menu.actions()[1].trigger()
    assert window.windowTitle() == f"HydroSim — {list(examples.EXAMPLES)[1]}"


# ── Results ───────────────────────────────────────────────────────────────────

def test_charts_opens_results_that_are_out_of_date(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    dashboard = window._result_mgr._dashboard
    assert not dashboard.isVisible()        # a run does not open it
    set_runs(window, 5)
    assert window._stale_banner.isVisible()
    click_command(window, window._act_results)
    qtbot.waitUntil(dashboard.isActiveWindow)
    assert "3 runs of 30 steps" in dashboard._status.currentMessage()

    dashboard.showMinimized()
    window._act_results.trigger()
    assert not dashboard.isMinimized() and dashboard.isVisible()
    dashboard.close()
    window._act_results.trigger()
    assert dashboard.isVisible()


@pytest.mark.parametrize("before", ["never opened", "closed", "minimised", "open"])
def test_the_exports_of_the_tab(window, qtbot, boxes, monkeypatch, tmp_path, before):
    """They open the results window first, so that one sees what is written."""
    start(window, runs=3)
    run(window, qtbot)
    dashboard = window._result_mgr._dashboard
    if before != "never opened":
        dashboard.show()
        {"closed": dashboard.close, "minimised": dashboard.showMinimized, "open": lambda: None}[before]()
    seen, folder = [], tmp_path / "all"
    folder.mkdir()

    def choose(answer):
        def chooser(parent, *_):
            seen.append(parent is dashboard and dashboard.isVisible() and not dashboard.isMinimized())
            return answer
        return chooser

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose((str(tmp_path / "one.csv"), "")))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", choose(str(folder)))
    dashboard._current_tab().export_csv(str(tmp_path / "expected.csv"))
    set_runs(window, 5)     # also when they are out of date
    click_command(window, window._act_export_chart)
    assert (tmp_path / "one.csv").read_bytes() == (tmp_path / "expected.csv").read_bytes()
    boxes.replies = [OK]
    click_command(window, window._act_export_all)
    assert {path.name for path in folder.iterdir()} == {"Lake_chart.csv", "Rain_chart.csv"}
    assert boxes.shown[-1][0] == "Export Complete" and seen == [True, True]


# ── Debug and the log ─────────────────────────────────────────────────────────

def test_the_levels_of_debug_exclude_each_other(window):
    assert window._act_debug.menu().actions() == list(window._verb_actions.values())
    for interval in (0, 5, 5, 25, 10):
        window._verb_actions[interval].trigger()
        assert [each for each, action in window._verb_actions.items() if action.isChecked()] == [interval]
        assert window._debug_interval == interval
    assert not window._debug_mode       # a level alone does not switch it on


def test_debug_is_switched_by_a_click(look, window):
    window._ribbon.show_tab("Run")
    button = next(button for button in window._ribbon.findChildren(QToolButton)
                  if button.isVisible() and button.text() == "Debug")
    for on in (True, False):
        click(button, QPoint(10, button.height() // 2))
        assert window._debug_mode is on is window._act_debug.isChecked()
    said = "\n".join(log(window))
    assert "Run > Debug" in said and "→" not in said


def test_the_log_and_its_command_agree(window, qtbot):
    dock = window._log_dock
    assert isinstance(dock, QDockWidget) and not window._act_toggle_log.isChecked()
    click_command(window, window._act_toggle_log)
    assert dock.isVisible() and window._act_toggle_log.isChecked()
    dock.close()        # with the cross in its corner
    assert not window._act_toggle_log.isChecked()
    window.log("Rain")
    assert dock.isVisible() and window._act_toggle_log.isChecked()
    window.showMinimized()
    window.showNormal()
    assert dock.isVisible() and window._act_toggle_log.isChecked()
    click_command(window, window._act_toggle_log)
    assert not dock.isVisible() and not window._act_toggle_log.isChecked()


# ── View and About ────────────────────────────────────────────────────────────

def test_the_zoom(window):
    open_example(window, HAWKESBURY)

    def zoom():
        return round(window._canvas.transform().m11(), 3)

    click_command(window, window._act_zoom_reset)
    assert zoom() == 1
    click_command(window, window._act_zoom_in)
    assert zoom() == 1.1 and window._statusbar._zoom_pct_lbl.text() == "110%"
    for _ in range(2):
        click_command(window, window._act_zoom_out)
    assert zoom() < 1
    click_command(window, window._act_zoom_reset)
    assert zoom() == 1
    click_command(window, window._act_zoom_fit)
    shown = window._canvas.mapToScene(window._canvas.viewport().rect()).boundingRect()
    assert all(shown.contains(card.sceneBoundingRect()) for card in window._scene.element_items.values())


def test_about_and_exit(window, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "about", lambda _, title, text: shown.append(title))
    click_command(window, window._act_about)
    assert shown == ["About HydroSim"]
    click_command(window, window._act_exit)
    assert not window.isVisible()


# ── The row that is hidden ────────────────────────────────────────────────────

def test_a_hidden_row_stays_hidden_after_a_new_start(look, window, home, next_window):
    open_example(window, HAWKESBURY)
    kept = preferences(home)["recent_files"]
    click_tab(window, "Home", double=True)
    assert not window._ribbon.row_shown
    assert preferences(home)["recent_files"] == kept and len(preferences(home)) == 2

    again = next_window()
    assert not again._ribbon.row_shown and again._ribbon.height() == 32
    click_tab(again, "Run")
    assert again._ribbon.row_shown
    assert next_window()._ribbon.row_shown


@pytest.mark.parametrize("nonsense", ["null", "0", '"no"', "[]", "{}", "-1e999"])
def test_nonsense_about_the_row_in_the_preferences(look, window, home, next_window, nonsense):
    click_tab(window, "Home", double=True)
    path = home / ".hydrosim" / "preferences.json"
    text = path.read_text(encoding="utf-8")
    assert text.count("false") == 1
    path.write_text(text.replace("false", nonsense), encoding="utf-8")
    assert next_window()._ribbon.row_shown


def test_nothing_is_written_before_the_first_question(home, next_window):
    """A first start is known by the missing file."""
    next_window()
    assert not (home / ".hydrosim").exists()


# ── The smallest window ───────────────────────────────────────────────────────

def test_everything_fits_into_the_smallest_window(real_font, window, qtbot):
    """With the longest texts, the banner and the log."""
    name = "A model with a name that is much longer than anybody needs it"
    window._start_model(lake_model(), many(1000, 87_600), saved=True, name=name)
    window._sim_settings.dt = 1 / 24
    window._sim_settings.end_time = 3650.0
    window._after_edit()
    results = ResultsStore([], [], {}, 1000)
    results.completed_steps, results.run_duration_s = 87_600, 754.3
    window.set_simulation_complete(results)
    window._stale_banner.show()
    window._log_dock.show()
    window.resize(300, 300)
    qtbot.wait(10)
    assert (window.width(), window.height()) == (1024, 700)

    parts = [window._ribbon, window._stale_banner, window._canvas_panel, window._log_dock]
    tops = [part.mapTo(window, QPoint()).y() for part in parts]
    for part, top, below in zip(parts, tops, tops[1:]):
        assert part.height() > 0 and top + part.height() <= below
    assert window._canvas_panel.height() >= 200
    assert tops[-1] + window._log_dock.height() <= 700
    assert window._canvas_panel.mapTo(window, QPoint(window._canvas_panel.width(), 0)).x() <= 1024

    line = window._statusbar
    assert "87,600 steps" in line._pill.text() and "1,000 runs" in line._meta_label.text()
    texts = [part for part in (*line.findChildren(QLabel), *line.findChildren(QPushButton)) if part.isVisible()]
    texts.sort(key=lambda part: part.mapTo(line, QPoint()).x())
    ends = [(part.mapTo(line, QPoint()).x(), part.width()) for part in texts]
    for (left, width), (following, _) in zip(ends, ends[1:]):
        assert left + width <= following
    place = texts.index(line._pill)     # with some room beside it, as it has a colour of its own
    assert ends[place][0] - sum(ends[place - 1]) >= 10 and ends[place + 1][0] - sum(ends[place]) >= 10
    assert ends[-1][0] + ends[-1][1] <= line.width()
    for part in texts:
        if isinstance(part, QLabel) and part is not line._model_name_lbl:
            assert part.width() >= part.sizeHint().width(), part.text()

    label = line._model_name_lbl
    assert 60 < label.width() < label.sizeHint().width() and label.toolTip() == name
    for width in range(1024, 1034):     # it ends in "…", so no letter is cut at the edge
        window.resize(width, 700)
        qtbot.wait(1)
        drawn = label.grab().toImage()
        assert {drawn.pixel(drawn.width() - 1, y) for y in range(drawn.height())} == {drawn.pixel(0, 0)}


def test_the_time_step_and_the_zoom_can_be_read(real_font, window):
    line = window._statusbar
    for part in (line._meta_label, line._zoom_out_btn, line._zoom_pct_lbl, line._zoom_in_btn):
        assert text_contrast(part) >= 4.5


def test_the_text_in_the_middle_takes_the_room_it_needs(real_font, window):
    pill = window._statusbar._pill
    usual = pill.minimumWidth()
    window._statusbar.set_sim_state("complete", "Complete — 1,000 runs of 87,600 steps in 754.3 s")
    assert pill.minimumWidth() > usual
    window._statusbar.set_sim_state("idle")
    assert pill.minimumWidth() == usual


def test_the_time_step_stands_beside_the_zoom(look, window):
    line = window._statusbar
    assert line._meta_label.text() == "Δt = 1 day · 365 steps"
    right = line._meta_label.mapTo(line, QPoint(line._meta_label.width(), 0)).x()
    assert 0 <= line._zoom_out_btn.mapTo(line, QPoint()).x() - right <= 24
