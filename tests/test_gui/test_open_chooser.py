"""
A run that ends while the results window has a chooser, another dialog or a menu open. The
new results wait for it: it works with the old ones, and they are what the user sees.
"""
import gc

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib.image import imread
from PyQt6 import sip
from PyQt6.QtCore import QEventLoop, Qt, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication, QDialogButtonBox, QFileDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
)

from hydrosim.engine.results import ResultsStore
from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui.results.hydrograph_widget import ResultsDashboard, _SeriesRow
from hydrosim.model import editing
from hydrosim.model.elements import TimeHistoryResult, TimeSeries
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    click_command, click_in, element, in_dialog, item, listed, offers_a_run, progress_shown, run_state,
)
from tests.test_gui.test_many_runs import OK, lake_model, log, many, set_runs, shown_series, start
from tests.test_gui.test_undo import results, starred

READY = "New results are ready"
WHEN  = "They are shown when you close the open dialog."

# The real ones, because the fixture `boxes` puts others in their place
REAL = [(owner, name, getattr(owner, name)) for owner, name in (
    (QFileDialog, "getSaveFileName"), (QFileDialog, "getExistingDirectory"),
    (QMessageBox, "warning"), (QMessageBox, "information"), (QMessageBox, "critical"))]


@pytest.fixture
def second_run(window, qtbot, held_run, monkeypatch, tmp_path):
    """
    The results window shows 3 runs, and a second calculation is under way, of 5 longer runs
    with one more chart. It ends when second_run() is called.
    """
    for owner, name, real in REAL:
        monkeypatch.setattr(owner, name, real)
    monkeypatch.setitem(mpl.rcParams, "savefig.directory", str(tmp_path))   # it goes with the last picture
    native = Qt.ApplicationAttribute.AA_DontUseNativeDialogs
    before = QApplication.testAttribute(native)
    QApplication.setAttribute(native, True)     # none on the desktop of who runs the tests

    def end():
        held_run.set()
        qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
        qtbot.wait(50)      # what is to be deleted is deleted in the next round of events
        held_run.clear()

    start(window, runs=3)
    window._act_run.trigger()
    end()
    click_command(window, window._act_results)

    set_runs(window, 5, steps=40)
    chart = TimeHistoryResult("Use_chart", element_id="Use_chart")
    editing.add(window._graph, chart)
    editing.add(window._graph, TimeSeries("Gauge", data=[[0, 1], [1, 2]]))      # it has a table, and no links
    editing.link(window._graph, element(window, "Use").id, "value", chart.id, "series_1")
    window._after_edit()
    window._act_run.trigger()
    yield end
    QApplication.setAttribute(native, before)


def says_ready(window):
    """Whether the bottom line says that there are new results, and in its tooltip when they are shown."""
    ready = run_state(window) == READY
    assert (window._bottom_line._state.toolTip() == WHEN) == ready
    return ready


def dots(window):
    return {name for name, card in window._scene.element_items.items() if card._has_results}


def seen(window):
    """What the results window shows, to compare."""
    dashboard = window._result_mgr._dashboard
    return ({title: [list(line) for line in lines] for title, lines in shown_series(dashboard).items()},
            dashboard._status.currentMessage())


def assert_waiting(window, old, before, run_again=False):
    """
    The old results are shown, everywhere, and the window says that there are new ones. It offers
    another run only if the model was changed since these.
    """
    assert window._results_store is old and seen(window) == before
    assert dots(window) == {"Lake_chart", "Rain_chart"}
    assert says_ready(window) and offers_a_run(window) == run_again
    assert log(window)[-1] == f"{READY}. {WHEN}"
    assert window._act_run.isEnabled() and progress_shown(window) is None


def assert_shown(window, qtbot, old, said="Finished, 5 runs of 40 steps"):
    """Soon after the dialog is closed, the new results are shown, everywhere."""
    qtbot.waitUntil(lambda: window._results_store is not old, timeout=2000)
    new = window._results_store
    assert new.runs == 5 and new.completed_steps == 40
    lines = shown_series(window._result_mgr._dashboard)
    assert lines.keys() == {"Lake_chart", "Rain_chart", "Use_chart"} == dots(window)
    assert np.array_equal(lines["Lake_chart"], [new.get_series("lake", "storage")])
    assert "5 runs of 40 steps" in window._result_mgr._dashboard._status.currentMessage()
    assert results(window) == "current" and run_state(window) == said


def while_open(qtbot, open_it, kind, act):
    """
    Call open_it, which opens a window of this class, and act on that window as soon as it is
    there: open_it may wait for its end or not. A window that act leaves open is closed. An
    error in act reaches the test.
    """
    acted, errors = [], []

    def look():
        window = next((window for window in QApplication.topLevelWidgets()
                       if type(window).__name__ == kind and window.isVisible()), None)
        if window is None:
            return
        timer.stop()
        acted.append(window)
        try:
            act(window)
        except BaseException as error:      # pytest's own failures are no Exception
            errors.append(error)
        finally:
            if not sip.isdeleted(window) and window.isVisible():
                window.close()

    timer = QTimer()
    timer.timeout.connect(look)
    timer.start(0)
    try:
        open_it()
        qtbot.waitUntil(lambda: bool(acted), timeout=2000)
    finally:
        timer.stop()
        if errors:
            raise errors[0]


# ── What the results window can open ──────────────────────────────────────────

def menu_entry(dashboard, text):
    return next(entry for menu in dashboard.menuBar().actions()
                for entry in menu.menu().actions() if entry.text() == text)


def tool(dashboard, name):
    return dashboard._current_tab()._plot.toolbar._actions[name]


def colour_button(dashboard):
    return dashboard._current_tab().findChildren(_SeriesRow)[0]._colour_btn


def open_axis_options(dashboard):
    """They stay open beside the results window, which can be used meanwhile."""
    in_dialog(tool(dashboard, "edit_parameters").trigger, lambda choice: choice.accept())


def open_colour_of_axis_options(dashboard):
    open_axis_options(dashboard)
    options = next(window for window in QApplication.topLevelWidgets()
                   if type(window).__name__ == "FormDialog" and window.isVisible())
    try:
        next(button for button in options.findChildren(QPushButton)
             if type(button).__name__ == "ColorButton").click()
    finally:
        options.close()


def open_error_box(dashboard):
    dashboard._current_tab().export_csv("no such folder/out.csv")


def open_picture_error_box(dashboard):
    def choose(chooser):
        chooser.findChildren(QLineEdit)[0].setText("picture.txt")   # not a kind of picture
        chooser.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()

    in_dialog(tool(dashboard, "save_figure").trigger, choose)


WAYS = {
    "file for the table": ("QFileDialog", lambda dashboard: menu_entry(dashboard, "Export Current Tab CSV…").trigger()),
    "folder for all tables": ("QFileDialog", lambda dashboard: menu_entry(dashboard, "Export All Tabs CSV…").trigger()),
    "error of an export": ("QMessageBox", open_error_box),
    "colour of a line": ("QColorDialog", lambda dashboard: colour_button(dashboard).click()),
    "file for the picture": ("QFileDialog", lambda dashboard: tool(dashboard, "save_figure").trigger()),
    "error of a picture": ("QMessageBox", open_picture_error_box),
    "margins of the chart": ("SubplotToolQt", lambda dashboard: tool(dashboard, "configure_subplots").trigger()),
    "choice of an axis": ("QInputDialog", lambda dashboard: tool(dashboard, "edit_parameters").trigger()),
    "options of an axis": ("FormDialog", open_axis_options),
    "colour in the options": ("QColorDialog", open_colour_of_axis_options),
    "menu": ("QMenu", lambda dashboard: dashboard.menuBar().actions()[0].menu().popup(dashboard.pos())),
    "list of the legend": ("QFrame", lambda dashboard: dashboard._current_tab()._legend_combo.showPopup()),
}
# It stays open beside the results window. What opens the others often waits for the answer
WITHOUT_AN_ANSWER = "options of an axis"


@pytest.mark.parametrize("way", WAYS)
def test_new_results_wait_until_it_is_closed(window, qtbot, second_run, way):
    kind, open_it = WAYS[way]
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)

    def act(dialog):
        second_run()
        assert_waiting(window, old, before)
        qtbot.wait(250)                         # nor do they come later
        assert_waiting(window, old, before)
        assert dialog.isVisible()

    while_open(qtbot, lambda: open_it(dashboard), kind, act)
    assert_shown(window, qtbot, old)
    assert window._result_mgr._dashboard is dashboard and dashboard.isVisible()


@pytest.mark.parametrize("way", [
    "file for the table", "folder for all tables", "error of an export", "colour of a line",
    "file for the picture", "error of a picture", "choice of an axis"])
def test_the_run_ends_just_after_the_answer(window, qtbot, second_run, way):
    """The dialog is closed then, but what opened it has yet to go on with the tab."""
    kind, open_it = WAYS[way]
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)

    def act(dialog):
        dialog.close()
        second_run()
        assert_waiting(window, old, before)
        qtbot.wait(250)
        assert_waiting(window, old, before)

    while_open(qtbot, lambda: open_it(dashboard), kind, act)
    assert_shown(window, qtbot, old)


def test_results_do_not_wait_for_a_tooltip(window, qtbot, second_run):
    old = window._results_store
    tip = QLabel("Click to change colour", window._result_mgr._dashboard, Qt.WindowType.ToolTip)
    tip.show()
    second_run()
    assert_shown(window, qtbot, old)
    assert tip.isVisible()


def test_results_do_not_wait_without_a_dialog(window, qtbot, second_run):
    old = window._results_store
    second_run()
    assert window._results_store is not old and READY not in log(window)
    assert_shown(window, qtbot, old)


# ── What it opened goes on with the old results ───────────────────────────────

def press_button(dialog, kind):
    dialog.findChild(QDialogButtonBox).button(kind).click()


def test_the_table_holds_what_was_on_screen(window, qtbot, second_run, tmp_path):
    dashboard, old = window._result_mgr._dashboard, window._results_store
    dashboard._current_tab().export_csv(str(tmp_path / "before.csv"))

    def act(chooser):
        second_run()
        chooser.findChildren(QLineEdit)[0].setText(str(tmp_path / "out.csv"))
        press_button(chooser, QDialogButtonBox.StandardButton.Save)

    while_open(qtbot, dashboard.export_current, "QFileDialog", act)
    assert (tmp_path / "out.csv").read_bytes() == (tmp_path / "before.csv").read_bytes()
    assert_shown(window, qtbot, old)


def test_all_tables_hold_what_was_on_screen(window, qtbot, second_run, tmp_path):
    """The message after it still belongs to the old results, and counts their files."""
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)
    for tab in dashboard._tabs.values():
        tab.export_csv(str(tmp_path / f"{tab.title}.csv"))
    folder, told = tmp_path / "all", []
    folder.mkdir()

    def act(chooser):
        second_run()
        chooser.findChildren(QLineEdit)[0].setText(str(folder))
        QTimer.singleShot(0, look_at_message)
        press_button(chooser, QDialogButtonBox.StandardButton.Open)

    def look_at_message():
        box = QApplication.activeModalWidget()
        if not isinstance(box, QMessageBox):
            QTimer.singleShot(0, look_at_message)
            return
        qtbot.wait(250)
        told.append((box.text(), window._results_store is old, seen(window) == before))
        box.close()

    while_open(qtbot, dashboard.export_all, "QFileDialog", act)
    ((text, *waiting),) = told
    assert text.startswith("Exported 2 file(s) to:") and waiting == [True, True]
    assert {path.name for path in folder.iterdir()} == {"Lake_chart.csv", "Rain_chart.csv"}
    for path in folder.iterdir():
        assert path.read_bytes() == (tmp_path / path.name).read_bytes()
    assert_shown(window, qtbot, old)


def test_the_exports_of_the_tab_write_what_is_shown(window, qtbot, second_run, monkeypatch, boxes, tmp_path):
    """While new results wait for a dialog that leaves the main window free. Not some of each."""
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)
    folder = tmp_path / "all"
    folder.mkdir()
    for tab in dashboard._tabs.values():
        tab.export_csv(str(tmp_path / f"{tab.title}.csv"))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(tmp_path / "one.csv"), ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(folder))
    monkeypatch.setattr(QMessageBox, "information", boxes.message)
    boxes.replies = [OK]
    written = []

    def act(options):
        second_run()
        window._act_export_chart.trigger()
        window._act_export_all.trigger()
        assert_waiting(window, old, before)
        written.extend(folder.iterdir())

    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", act)
    assert {path.name for path in written} == {"Lake_chart.csv", "Rain_chart.csv"}
    for path in written:
        assert path.read_bytes() == (tmp_path / path.name).read_bytes()
    title = dashboard._current_tab().title
    assert (tmp_path / "one.csv").read_bytes() == (tmp_path / f"{title}.csv").read_bytes()
    assert_shown(window, qtbot, old)


def test_the_picture_holds_what_was_on_screen(window, qtbot, second_run, tmp_path):
    dashboard, old = window._result_mgr._dashboard, window._results_store
    dashboard._current_tab()._plot.fig.savefig(tmp_path / "before.png")

    def act(chooser):
        second_run()
        chooser.findChildren(QLineEdit)[0].setText(str(tmp_path / "out.png"))
        press_button(chooser, QDialogButtonBox.StandardButton.Save)

    while_open(qtbot, tool(dashboard, "save_figure").trigger, "QFileDialog", act)
    assert np.array_equal(imread(tmp_path / "out.png"), imread(tmp_path / "before.png"))
    assert_shown(window, qtbot, old)


def test_the_colour_goes_to_the_line_it_was_chosen_for(window, qtbot, second_run):
    dashboard, old = window._result_mgr._dashboard, window._results_store
    tab = dashboard._current_tab()

    def act(chooser):
        second_run()
        chooser.setCurrentColor(QColor("#ff8800"))
        press_button(chooser, QDialogButtonBox.StandardButton.Ok)

    while_open(qtbot, colour_button(dashboard).click, "QColorDialog", act)
    assert tab._plot.ax1.get_lines()[0].get_color() == "#ff8800"
    assert_shown(window, qtbot, old)


def test_options_of_an_axis_are_applied_to_the_chart_on_screen(window, qtbot, second_run):
    dashboard, old = window._result_mgr._dashboard, window._results_store
    axis = dashboard._current_tab()._plot.ax1

    def act(options):
        second_run()
        options.formwidget.widgetlist[0].widgets[0].setText("Storage of the lake")
        press_button(options, QDialogButtonBox.StandardButton.Ok)

    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", act)
    assert axis.get_title(loc="center") == "Storage of the lake"
    assert_shown(window, qtbot, old)


def test_new_results_come_after_an_error_too(window, qtbot, second_run, monkeypatch, tmp_path):
    """One that nothing foresaw, in the code that goes on after the chooser."""
    dashboard, old = window._result_mgr._dashboard, window._results_store
    monkeypatch.setattr(dashboard._current_tab(), "export_csv", lambda path: 1 / 0)

    def act(chooser):
        second_run()
        chooser.findChildren(QLineEdit)[0].setText(str(tmp_path / "out.csv"))
        press_button(chooser, QDialogButtonBox.StandardButton.Save)

    with pytest.raises(ZeroDivisionError):
        while_open(qtbot, dashboard.export_current, "QFileDialog", act)
    assert_shown(window, qtbot, old)


def test_the_chooser_of_windows(window, qtbot, second_run, monkeypatch, tmp_path):
    """
    Windows shows its own, in a loop of its own that hands Qt its events. For Qt the dialog
    is open, but not on the screen.
    """
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)
    dashboard._current_tab().export_csv(str(tmp_path / "before.csv"))

    def choose(parent, *_):
        chooser = QFileDialog(parent)
        chooser.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        chooser.setModal(True)
        chooser.show()
        second_run()
        for _ in range(3):
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 100)
            qtbot.wait(100)
        assert_waiting(window, old, before)
        chooser.hide()
        return str(tmp_path / "out.csv"), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose)
    dashboard.export_current()
    assert (tmp_path / "out.csv").read_bytes() == (tmp_path / "before.csv").read_bytes()
    assert_shown(window, qtbot, old)


# ── What else can happen meanwhile ────────────────────────────────────────────

def kept_results():
    """The number of results in memory."""
    gc.collect()
    return sum(isinstance(kept, ResultsStore) for kept in gc.get_objects())


def test_the_newest_results_win(window, qtbot, second_run):
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)

    def act(options):
        window._sim_settings = many(4, 20)
        window._after_edit()
        second_run()                                    # 5 runs of 40 steps
        assert_waiting(window, old, before, run_again=True)
        window._act_run.trigger()                       # 4 runs of 20 steps
        assert run_state(window) == "Running, 0 %" and window._result_mgr.waits and not offers_a_run(window)
        second_run()
        assert_waiting(window, old, before)

    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", act)
    qtbot.waitUntil(lambda: window._results_store is not old, timeout=2000)
    qtbot.wait(250)
    assert (window._results_store.runs, window._results_store.completed_steps) == (4, 20)
    assert results(window) == "current" and run_state(window) == "Finished, 4 runs of 20 steps"


def test_the_dialog_is_closed_during_the_next_run(window, qtbot, second_run):
    """The results that waited are shown, and the run goes on."""
    dashboard, old = window._result_mgr._dashboard, window._results_store

    def act(options):
        second_run()
        window._sim_settings = many(4, 20)
        window._after_edit()
        window._act_run.trigger()

    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", act)
    qtbot.waitUntil(lambda: window._results_store is not old, timeout=2000)
    assert window._results_store.runs == 5
    assert run_state(window) == "Running, 0 %" and progress_shown(window) is not None
    assert window._act_stop.isEnabled() and window._ribbon._run.text() == "Stop"
    assert not window._act_run.isEnabled()
    assert results(window) == "out of date" and not offers_a_run(window)
    second_run()
    assert window._results_store.runs == 4 and results(window) == "current"


@pytest.mark.parametrize("ending", ["error", "stop"])
def test_the_next_run_gives_no_results(window, qtbot, second_run, boxes, monkeypatch, ending):
    """Those that wait are shown all the same, and the bottom line tells of them first."""
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)
    monkeypatch.setattr(QMessageBox, "critical", boxes.message)     # none comes

    def act(options):
        second_run()
        window._act_run.trigger()
        if ending == "error":
            monkeypatch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)
        else:
            window._act_stop.trigger()
        second_run()
        assert says_ready(window) and not offers_a_run(window)
        assert (("error", "The run failed: division by zero.") in (listed(window) or [])) == (ending == "error")
        assert window._results_store is old and seen(window) == before

    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", act)
    assert_shown(window, qtbot, old, said="The run failed" if ending == "error" else "Stopped")
    assert boxes.shown == []


def test_a_run_ends_with_an_error_while_a_chooser_is_open(window, qtbot, second_run, boxes, monkeypatch, tmp_path):
    """Nothing waits. The reason is listed at once, and the export goes on."""
    dashboard, old = window._result_mgr._dashboard, window._results_store
    monkeypatch.setattr(QMessageBox, "critical", boxes.message)
    monkeypatch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)

    def act(chooser):
        second_run()
        assert listed(window)[-1] == ("error", "The run failed: division by zero.") and boxes.shown == []
        chooser.findChildren(QLineEdit)[0].setText(str(tmp_path / "out.csv"))
        press_button(chooser, QDialogButtonBox.StandardButton.Save)

    while_open(qtbot, dashboard.export_current, "QFileDialog", act)
    assert (tmp_path / "out.csv").exists() and window._results_store is old
    qtbot.wait(250)
    assert results(window) == "out of date" and dashboard.isVisible()
    assert run_state(window) == "The run failed, results out of date"


@pytest.mark.parametrize("way", ["file for the table", "error of an export", "options of an axis"])
@pytest.mark.parametrize("change, ended", [
    ("new", True), ("new", False), ("open", True), ("open", False), ("clear", True)])
def test_another_model_meanwhile(window, qtbot, second_run, tmp_path, change, way, ended):
    """
    The dialog is closed as with Cancel, the results that wait are forgotten, and nothing of
    either stays in memory.
    """
    kind, open_it = WAYS[way]
    path = tmp_path / "other.hydrosim"
    ModelSerialiser.save(lake_model(charts=("Lake",)), many(1), path)
    dashboard, of_other_tests = window._result_mgr._dashboard, kept_results() - 1
    window._saved_state = window._history.current

    def act(dialog):
        if ended:
            second_run()
        {"new": window._act_new.trigger, "clear": window._act_clear.trigger,
         "open": lambda: window._on_open_recent(path)}[change]()
        assert not dialog.isVisible() and not dashboard.isVisible()
        assert window._results_store is None and window._result_mgr._dashboard is None
        qtbot.wait(250)
        if way != WITHOUT_AN_ANSWER:    # what opened the dialog has yet to go on
            assert dashboard._tabs

    while_open(qtbot, lambda: open_it(dashboard), kind, act)
    del dashboard
    qtbot.waitUntil(lambda: not window.findChildren(ResultsDashboard), timeout=2000)
    qtbot.wait(250)
    assert window._results_store is None and window._result_mgr._dashboard is None
    assert results(window) == "none" and not offers_a_run(window) and dots(window) == set()
    assert run_state(window) == ("Model loaded" if change == "open" else "Ready")
    assert kept_results() <= of_other_tests


@pytest.mark.parametrize("ended", [True, False])
def test_another_model_at_the_end_of_an_export(window, qtbot, second_run, monkeypatch, tmp_path, ended):
    """Its message is closed too, and there is none for each file that could not be written."""
    dashboard, shown = window._result_mgr._dashboard, []
    window._saved_state = window._history.current
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path / "gone"))

    def close_box():
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox):
            shown.append(box.windowTitle())
            if len(shown) == 1:
                if ended:
                    second_run()
                window._act_new.trigger()       # which closes the box
            else:
                box.close()

    timer = QTimer()
    timer.timeout.connect(close_box)
    timer.start(150)
    dashboard.export_all()
    timer.stop()
    assert shown == ["Export Incomplete"]
    del dashboard
    qtbot.waitUntil(lambda: not window.findChildren(ResultsDashboard), timeout=2000)
    assert results(window) == "none" and window._result_mgr._dashboard is None


def test_undo_meanwhile(window, qtbot, second_run):
    """
    The old results belong to the model again, so they are current. The new ones take their
    place all the same, as at the end of any run, and are out of date.
    """
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)

    def act(options):
        second_run()
        window._act_undo.trigger()
        window._act_undo.trigger()
        assert window._act_results.isEnabled()
        assert says_ready(window)
        assert offers_a_run(window)     # those that wait are not of this model
        assert window._results_store is old and seen(window) == before

    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", act)
    qtbot.waitUntil(lambda: window._results_store is not old, timeout=2000)
    assert window._results_store.runs == 5 and results(window) == "out of date"
    assert run_state(window) == "Results out of date"


def test_a_look_at_another_chart_meanwhile(window, qtbot, second_run):
    """A double-click on a card brings the old results of its chart to the front."""
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)

    def act(options):
        second_run()
        window._scene.element_double_clicked.emit("Rain_chart")
        assert dashboard._current_tab().title == "Rain_chart"
        assert window._results_store is old and seen(window)[0] == before[0]

    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", act)
    assert_shown(window, qtbot, old)
    assert dashboard._current_tab().title == "Rain_chart"


@pytest.mark.parametrize("ended", [True, False])
@pytest.mark.parametrize("way", ["file for the table", "error of an export", "colour of a line", "options of an axis"])
def test_the_results_window_is_closed_meanwhile(window, qtbot, second_run, way, ended):
    """Its dialogs close with it, as with Cancel. It has the new results when it is opened again."""
    kind, open_it = WAYS[way]
    dashboard, old = window._result_mgr._dashboard, window._results_store

    def act(dialog):
        if ended:
            second_run()
        dashboard.close()
        assert not dialog.isVisible()
        qtbot.wait(250)
        if way != WITHOUT_AN_ANSWER:    # what opened the dialog has yet to go on
            assert window._results_store is old

    while_open(qtbot, lambda: open_it(dashboard), kind, act)
    if not ended:
        second_run()
    assert_shown(window, qtbot, old)
    assert not dashboard.isVisible()
    click_command(window, window._act_results)
    assert window._result_mgr._dashboard is dashboard and dashboard.isVisible()


@pytest.mark.parametrize("ended", [True, False])
@pytest.mark.parametrize("way", ["file for the table", "colour of a line", "options of an axis"])
def test_the_main_window_is_closed_meanwhile(window, qtbot, second_run, way, ended):
    kind, open_it = WAYS[way]
    dashboard = window._result_mgr._dashboard
    window._saved_state = window._history.current

    def act(dialog):
        if ended:
            second_run()
        window.close()
        assert not window.isVisible() and window._sim_thread is None

    while_open(qtbot, lambda: open_it(dashboard), kind, act)
    qtbot.wait(250)
    assert not window.isVisible()


# ── The dialogs of the main window ────────────────────────────────────────────

@pytest.mark.parametrize("dialog_of", ["table", "settings", "file"])
def test_a_run_does_not_wait_for_the_main_window(window, qtbot, second_run, tmp_path, dialog_of):
    """Its dialogs work with the model, which a run leaves alone, and their OK still counts."""
    old, path = window._results_store, tmp_path / "saved.hydrosim"

    def act(dialog):
        second_run()
        assert_shown(window, qtbot, old)
        assert dialog.isVisible()
        if dialog_of == "table":
            click_in(dialog, "Add row", "OK")
        elif dialog_of == "settings":
            dialog._end_spin.setValue(50)
            dialog.accept()
        else:
            dialog.findChildren(QLineEdit)[0].setText(str(path))
            press_button(dialog, QDialogButtonBox.StandardButton.Save)

    item(window, "Gauge").setSelected(True)
    in_dialog({"table": window._details.open_table,
               "settings": window._act_sim_settings.trigger,
               "file": window._on_save_as}[dialog_of], act)
    if dialog_of == "table":
        assert len(element(window, "Gauge").data) == 3
    elif dialog_of == "settings":
        assert window._sim_settings.n_steps == 50 and results(window) == "out of date"
    else:
        assert path.exists() and not starred(window)


def test_a_dialog_of_the_main_window_just_after_the_last_one(window, qtbot, second_run):
    """The results that waited then wait for this one too, and what the window says is still true."""
    dashboard, old, before = window._result_mgr._dashboard, window._results_store, seen(window)
    while_open(qtbot, lambda: open_axis_options(dashboard), "FormDialog", lambda options: second_run())
    assert_waiting(window, old, before)

    def act(dialog):
        qtbot.wait(250)
        assert_waiting(window, old, before)

    in_dialog(window._act_sim_settings.trigger, act)
    assert_shown(window, qtbot, old)
