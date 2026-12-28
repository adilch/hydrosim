"""An error that nothing foresaw loses no work and does not end the app."""
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt, QThread, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from hydrosim.gui import faults
from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model.elements import Constant
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    click_command, element, listed, log_text, on_the_page, open_example, press, repaint, run_alone,
    run_state,
)
from tests.test_gui.test_files import (
    OK, add, autosaves, elements_in, fail_to_replace, names, next_start,
)
from tests.test_gui.test_undo import HAWKESBURY

SAVED = ("A backup of your model was saved. If HydroSim stops working, it offers the "
         "backup at the next start.")
ADVICE = "You can go on, but it is safer to save your model and start HydroSim again."


@pytest.fixture
def seen_by_tests(window, qtbot):
    """
    Errors are reported to the window, as in the app. They still reach the hook of
    pytest-qt, which fails a test on them: here it keeps them in the list returned.
    """
    with qtbot.capture_exceptions() as errors:
        faults.report_to(window.report_fault)
        yield errors


def fail():
    raise LookupError("no such thing")


def happen(fault):
    """Let a slot fail, as pressing a button would."""
    QTimer.singleShot(0, fault)
    QApplication.processEvents()
    QApplication.processEvents()


def message(what, backup):
    return ("Unexpected Error", f"Something went wrong in HydroSim: {what}\n\n{backup}\n\n{ADVICE}")


def test_the_work_is_offered_at_the_next_start(window, boxes, seen_by_tests, next_start):
    open_example(window, HAWKESBURY)
    add(window, "Rain")
    boxes.replies = [OK]
    happen(fail)
    assert [kind for kind, _, _ in seen_by_tests] == [LookupError]
    assert boxes.shown == [message("LookupError: no such thing", SAVED)]
    log = window._log_dock._text.toPlainText()
    assert "in fail" in log and "LookupError: no such thing" in log

    restored = next_start()   # the window before was never closed
    on_the_page(restored, "Restore").click()
    assert "Rain" in names(restored) and restored._graph.element_count == 12


def test_the_backup_is_the_last_complete_step(window, boxes, seen_by_tests):
    """Not what an edit that failed halfway has left."""
    def half_an_edit():
        window._graph.add_element(Constant("Half"))
        fail()

    add(window, "Rain")
    boxes.replies = [OK]
    happen(half_an_edit)
    assert elements_in(window._autosave_file) == {"Rain"}


def test_without_unsaved_work(window, boxes, seen_by_tests):
    open_example(window, HAWKESBURY)
    boxes.replies = [OK]
    happen(fail)
    assert boxes.shown == [message(
        "LookupError: no such thing", "Your model has no changes that need a backup.")]
    assert autosaves() == set()


def test_the_backup_fails_too(window, boxes, seen_by_tests, monkeypatch):
    add(window, "Rain")
    fail_to_replace(monkeypatch)
    boxes.replies = [OK]
    happen(fail)
    assert boxes.shown == [message(
        "LookupError: no such thing", "A backup of your model could not be saved.")]


def test_the_commands_after_an_edit_that_could_not_be_drawn(window, boxes, seen_by_tests, monkeypatch):
    """The message says that it is safer to save the model."""
    path = open_example(window, HAWKESBURY)
    told = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *_: told.append(
        [command.isEnabled() for command in (window._act_save, window._act_undo, window._act_redo)]))
    with monkeypatch.context() as broken:
        broken.setattr(window._scene, "sync", lambda *_: fail())
        happen(lambda: add(window, "Rain"))
    assert len(seen_by_tests) == 1 and window._modified
    assert told == [[True, True, False]]        # while the message is open already
    click_command(window, window._act_save)
    assert "Rain" in elements_in(path) and not window._modified
    click_command(window, window._act_undo)
    assert element(window, "Rain") is None and window._graph.element_count == 11


def test_the_commands_when_the_same_drawing_error_comes_again(window, boxes, seen_by_tests, monkeypatch):
    """It is told only once, so the message does not put them right the next time."""
    monkeypatch.setattr(window._scene, "sync", lambda *_: fail())
    boxes.replies = [OK]
    for number, (step, undo, redo) in enumerate([
        (lambda: add(window, "Rain"), True, False), (window._act_undo.trigger, False, True),
        (lambda: add(window, "Snow"), True, False), (window._act_undo.trigger, False, True),
    ], start=1):
        happen(step)
        assert len(seen_by_tests) == number and len(boxes.shown) == 1
        assert (window._act_undo.isEnabled(), window._act_redo.isEnabled()) == (undo, redo), number


def test_an_error_while_the_commands_are_shown(window, boxes, seen_by_tests, monkeypatch):
    """The user still hears of the first one, and the other one is in the log."""
    add(window, "Rain")
    monkeypatch.setattr(window, "_show_commands", lambda: [][1])
    boxes.replies = [OK]
    happen(fail)
    assert [kind for kind, _, _ in seen_by_tests] == [LookupError]
    assert boxes.shown == [message("LookupError: no such thing", SAVED)]
    assert "IndexError" in window._log_dock._text.toPlainText()


def test_one_message_for_an_error_in_every_repaint(window, boxes, seen_by_tests, monkeypatch):
    open_example(window, HAWKESBURY)
    card = type(next(iter(window._scene.element_items.values())))
    monkeypatch.setattr(card, "paint", lambda *_: fail())
    boxes.replies = [OK]
    repaint(window, times=5)
    assert len(seen_by_tests) > 5
    assert len(boxes.shown) == 1

    boxes.replies = [OK]
    happen(lambda: [][1])   # another error is told
    assert len(boxes.shown) == 2


def test_no_second_message_on_top_of_the_first(window, seen_by_tests, monkeypatch):
    def another_error_while_it_is_open(*box):
        shown.append(box)
        happen(lambda: [][1])
        return OK

    shown = []
    monkeypatch.setattr(QMessageBox, "critical", another_error_while_it_is_open)
    happen(fail)
    assert len(seen_by_tests) == 2 and len(shown) == 1
    assert "IndexError" in window._log_dock._text.toPlainText()


def test_an_error_while_an_error_is_reported(window, seen_by_tests, monkeypatch):
    monkeypatch.setattr(window, "log", lambda *_: 1 / 0)
    for _ in range(5):
        happen(fail)
    kinds = [kind for kind, _, _ in seen_by_tests]
    assert kinds.count(LookupError) == 5 and kinds.count(ZeroDivisionError) <= 2


def test_an_error_in_another_thread(window, qtbot, seen_by_tests, monkeypatch):
    """Only the thread of the window may show a message or touch the model."""
    class Failing(QThread):
        def run(self):
            fail()

    threads = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda *_: threads.append(threading.current_thread()))
    add(window, "Rain")
    thread = Failing()
    thread.start()
    assert thread.wait(5_000)
    qtbot.waitUntil(lambda: threads != [])
    assert threads == [threading.main_thread()] and len(autosaves()) == 1


def test_ctrl_c_in_the_console_ends_the_app(window, seen_by_tests, monkeypatch):
    codes = []
    monkeypatch.setattr(QApplication, "exit", codes.append)
    try:
        raise KeyboardInterrupt
    except KeyboardInterrupt:
        sys.excepthook(*sys.exc_info())
    assert codes == [1]


# ── Without pytest's own hook, which already keeps PyQt from ending the process ───────

def _an_error_in_a_slot(window):
    shown = []
    QMessageBox.critical = lambda *args: shown.append(args[1:3])
    faults.report_to(window.report_fault)
    window._graph.add_element(Constant("Rain"))
    window._after_edit()
    happen(fail)
    assert shown == [message("LookupError: no such thing", SAVED)]
    assert elements_in(window._autosave_file) == {"Rain"}


def test_an_error_does_not_end_the_process():
    run_alone(_an_error_in_a_slot)


def test_the_app_itself_reports_errors(home):
    """main() with a user who adds an element and then meets an error."""
    code = """
import sys
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox
from hydrosim import __main__ as app
from hydrosim.model.elements import Constant

def user():
    window = next(w for w in QApplication.topLevelWidgets() if hasattr(w, "_graph"))
    window._graph.add_element(Constant("Rain"))
    window._after_edit()
    QTimer.singleShot(0, lambda: 1 / 0)

def told(parent, title, text, *_):
    print(title, "-", text, flush=True)
    QApplication.exit(7)

QMessageBox.question = lambda *_: QMessageBox.StandardButton.No
QMessageBox.critical = told
start = QApplication.exec
def exec_(*_):
    QTimer.singleShot(0, user)
    return start()
QApplication.exec = exec_
app.main()
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[2],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 7, done.stderr[-3000:]
    assert done.stdout.startswith(
        "Unexpected Error - Something went wrong in HydroSim: ZeroDivisionError")
    assert "ZeroDivisionError" in done.stderr   # for whoever started it from a console
    assert [elements_in(path) for path in autosaves()] == [{"Rain"}]


# ── Errors that ended the app or left it waiting ──────────────────────────────

def test_an_error_before_the_first_timestep(window, qtbot, boxes, monkeypatch):
    """The run must not seem to go on for ever."""
    monkeypatch.setattr(SimulationThread, "_log_warnings", lambda _: 1 / 0)
    open_example(window, HAWKESBURY)
    press(window, qtbot, Qt.Key.Key_F5)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert listed(window)[-1] == ("error", "The run failed: division by zero.") and boxes.shown == []
    assert "ERROR — Simulation Error: division by zero" in log_text(window)
    assert run_state(window) == "The run failed" and window._sim_thread is None and window._ribbon._run.text() == "Run"


def test_an_infinite_constant_can_be_drawn(window):
    path = open_example(window, HAWKESBURY)
    element(window, "RunoffCoeff").value = float("inf")
    ModelSerialiser.save(window._graph, window._sim_settings, path)
    window._load_file(path)
    repaint(window)
    assert element(window, "RunoffCoeff").value == float("inf")


def test_a_backup_never_mixes_two_models(window, boxes, seen_by_tests, monkeypatch):
    """The elements of one, and the name of another that could not be shown."""
    path = open_example(window, HAWKESBURY)
    window._act_new.trigger()
    add(window, "Rain")
    monkeypatch.setattr(window._scene, "sync", lambda graph: fail())
    boxes.replies = [OK]
    happen(lambda: window._load_file(path))
    window._autosave()
    assert all("Rain" not in elements_in(saved) for saved in autosaves())
