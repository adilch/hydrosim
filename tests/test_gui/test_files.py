"""Saving, closing, opening another file and restoring an autosave lose no work."""
import ctypes
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox

from hydrosim import __main__ as app
from hydrosim.gui import examples
from hydrosim.gui.main_window import MainWindow
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    _close_without_question, click_command, element, in_dialog, log_text, open_example, press, run_state,
)

HAWKESBURY = "Hawkesbury_Water_Balance_2020"
SIMPLE = "Simple water balance"
YES, NO = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
SAVE, DISCARD = QMessageBox.StandardButton.Save, QMessageBox.StandardButton.Discard
CANCEL, OK = QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Ok
REAL_QUESTION = QMessageBox.question   # before the fixture `boxes` replaces it


# ── Helpers ───────────────────────────────────────────────────────────────────

def add(window, name):
    """Add a constant, which leaves the model unsaved."""
    window._graph.add_element(Constant(name))
    window._after_edit()


def names(window):
    return {shown.name for shown in window._graph.elements.values()}


def metadata(path):
    return json.loads(path.read_text(encoding="utf-8"))["metadata"]


def autosaves():
    """All files in the autosave folder."""
    return set((Path.home() / ".hydrosim" / "autosave").glob("*"))


def elements_in(path):
    graph, _, _ = ModelSerialiser.load(path)
    return {shown.name for shown in graph.elements.values()}


def recent_files(window):
    return window._load_prefs().get("recent_files", [])


def choose_recent(window, path):
    """Choose a file from the Recent list."""
    entry = next(entry for entry in window._recent_menu.actions() if entry.data() == str(path))
    entry.trigger()


def choose_example(window, name):
    """Choose an example in Home > Examples."""
    next(entry for entry in window._example_menu.actions() if entry.text() == name).trigger()


def fail_to_replace(monkeypatch):
    """Every save fails at its last step."""
    def replace(*_):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(os, "replace", replace)


@pytest.fixture
def next_start(qtbot, home, boxes):
    """
    A function that starts HydroSim again, after a crash of the window before: it
    returns a new window, after the questions of the start and before it is shown.
    """
    windows = []

    def start():
        windows.append(MainWindow())
        app.offer_a_model(windows[-1])
        return windows[-1]

    yield start
    for started in windows:
        _close_without_question(started)


# ── Leaving a model with unsaved work ─────────────────────────────────────────

LEAVE = {
    "close":  lambda window, other: window.close(),
    "new":    lambda window, other: window._act_new.trigger(),
    "open":   lambda window, other: window._act_open.trigger(),
    "recent": choose_recent,
    "example": lambda window, other: choose_example(window, SIMPLE),
}


@pytest.fixture
def other(window):
    """Another model, in the Recent list. The window has a new, empty one again."""
    path = open_example(window, HAWKESBURY)
    window._act_new.trigger()
    return path


@pytest.mark.parametrize("problem", ["cancelled", "failed"])
@pytest.mark.parametrize("leave", LEAVE)
def test_cancelled_save_keeps_the_window(window, other, boxes, home, monkeypatch, leave, problem):
    add(window, "Rain")
    graph, target = window._graph, home / "mine.hydrosim"
    if problem == "failed":
        fail_to_replace(monkeypatch)
    boxes.replies = [SAVE, ""] if problem == "cancelled" else [SAVE, target, OK]
    if leave == "close":
        assert window.close() is False
    else:
        LEAVE[leave](window, other)

    titles = [title for title, _ in boxes.shown]
    assert titles == ["Unsaved Changes", "Save Model As", "Save Error"][:len(titles)]
    assert boxes.replies == []
    assert window.isVisible() and window._graph is graph and names(window) == {"Rain"}
    assert window._modified and window.windowTitle() == "HydroSim — Untitled*"
    assert window._model_path is None and not target.exists()


def test_failed_save_of_a_model_with_a_file(window, boxes, monkeypatch):
    path = open_example(window, HAWKESBURY)
    before = path.read_bytes()
    add(window, "Rain")
    fail_to_replace(monkeypatch)
    boxes.replies = [SAVE, OK]
    assert window.close() is False
    assert boxes.shown[-1] == ("Save Error", f"{path.name} could not be saved: Permission denied")
    assert window._modified and path.read_bytes() == before


@pytest.mark.parametrize("leave", LEAVE)
def test_saved_before_leaving(window, other, boxes, home, leave):
    add(window, "Rain")
    boxes.replies = [SAVE, home / "mine.hydrosim", *([other] if leave == "open" else [])]
    LEAVE[leave](window, other)
    assert boxes.replies == []
    assert elements_in(home / "mine.hydrosim") == {"Rain"}
    assert window.isVisible() == (leave != "close")
    assert window._graph.element_count == {
        "close": 1, "new": 0, "open": 11, "recent": 11, "example": 5}[leave]


def test_recent_file_asks_first(window, other, boxes):
    add(window, "Rain")
    boxes.replies = [CANCEL]
    choose_recent(window, other)
    assert [title for title, _ in boxes.shown] == ["Unsaved Changes"]
    assert names(window) == {"Rain"} and window._modified

    boxes.replies = [DISCARD]
    choose_recent(window, other)
    assert window._graph.element_count == 11 and not window._modified


def test_a_run_goes_on_when_leaving_is_cancelled(window, qtbot, boxes):
    path = open_example(window, HAWKESBURY)
    in_dialog(window._act_sim_settings.trigger, lambda dialog: (
        dialog._end_spin.setValue(1e6), dialog.accept()))   # takes minutes
    press(window, qtbot, Qt.Key.Key_F5)
    thread = window._sim_thread
    qtbot.waitSignal(thread.progress, timeout=20_000).wait()
    for leave in LEAVE:
        boxes.replies = [CANCEL]
        LEAVE[leave](window, path)
        assert window._sim_thread is thread and thread.isRunning()
        assert window._act_stop.isEnabled()

    boxes.replies = [DISCARD]
    assert window.close() is True
    assert thread.isFinished()


# ── What a save writes ────────────────────────────────────────────────────────

def test_saving_keeps_the_description(window, home):
    path = open_example(window, HAWKESBURY)
    before = metadata(path)
    assert before["description"] and before["author"]
    add(window, "Rain")
    window._act_undo.trigger()
    window._act_redo.trigger()
    window._act_save.trigger()
    after = metadata(path)
    assert after.pop("modified") > before.pop("modified")
    assert after == before


@pytest.fixture
def saved(window, boxes, tmp_path):
    """The file of the model on screen, alone in its folder. Nothing was changed since."""
    path = tmp_path / "models" / "Dam.hydrosim"
    path.parent.mkdir()
    add(window, "Rain")
    boxes.replies = [path]
    window._act_save.trigger()
    assert elements_in(path) == {"Rain"} and not window._modified
    boxes.shown.clear()
    return path


@pytest.mark.parametrize("gone", ["file", "folder"])
def test_save_writes_a_file_that_is_gone(window, qtbot, boxes, saved, gone):
    """Whoever saves to be safe closes the window after that, and nothing asks, as nothing was changed."""
    saved.unlink()
    if gone == "folder":
        saved.parent.rmdir()
    press(window, qtbot, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert elements_in(saved) == {"Rain"} and run_state(window) == "Saved"
    assert window.close() is True and boxes.shown == []


@pytest.mark.parametrize("gone", ["folder", "drive"])
def test_save_where_there_is_no_folder_any_more(window, boxes, saved, home, gone):
    if gone == "folder":
        saved.unlink()
        saved.parent.rmdir()
        saved.parent.write_text("a file in its place, so it cannot be made again")
    elif os.name == "nt":
        drives = ctypes.windll.kernel32.GetLogicalDrives()      # a bit for each letter, A first
        free   = next(f"{letter}:\\" for letter in "ZYXWVUTSRQPONML" if not drives >> ord(letter) - ord("A") & 1)
        window._model_path = Path(free, "models", "Dam.hydrosim")
    else:
        pytest.skip("only Windows has drives")
    path = window._model_path
    boxes.replies = [OK]
    click_command(window, window._act_save)
    assert boxes.shown == [("Save Error", (
        f"Dam.hydrosim could not be saved, because its folder cannot be found:\n{path.parent}\n\n"
        "Choose another folder with Home > Save as."))]
    assert window._model_path == path and names(window) == {"Rain"}

    boxes.replies = [home / "Dam.hydrosim"]
    click_command(window, window._act_save_as)
    assert boxes.shown[-1] == ("Save Model As", str(path))
    assert elements_in(home / "Dam.hydrosim") == {"Rain"} and window._model_path == home / "Dam.hydrosim"


def test_metadata_does_not_reach_the_next_model(window, home, boxes):
    open_example(window, HAWKESBURY)
    window._act_new.trigger()
    boxes.replies = [home / "mine.hydrosim"]
    window._act_save.trigger()
    saved = metadata(home / "mine.hydrosim")
    assert (saved["name"], saved["description"], saved["author"]) == ("mine", "", "")


def test_new_model_keeps_the_time_of_its_first_save(window, home, boxes, monkeypatch):
    path = home / "mine.hydrosim"
    add(window, "Rain")
    with monkeypatch.context() as broken:
        fail_to_replace(broken)
        boxes.replies = [home / "failed.hydrosim", OK]
        window._act_save.trigger()
    boxes.replies = [path]
    window._act_save.trigger()
    first = metadata(path)
    assert first["name"] == "mine"
    add(window, "Snow")
    window._act_save.trigger()
    second = metadata(path)
    assert elements_in(path) == {"Rain", "Snow"}
    assert (second["name"], second["created"]) == (first["name"], first["created"])


@pytest.mark.parametrize("answer", [YES, NO])
def test_a_name_without_its_ending_replaces_no_other_file(window, home, boxes, answer):
    """The file dialog asked about "mine", not about "mine.hydrosim"."""
    path = home / "mine.hydrosim"
    path.write_text("another model", encoding="utf-8")
    add(window, "Rain")
    boxes.replies = [home / "mine", answer]
    window._act_save_as.trigger()
    assert boxes.shown[-1] == (
        "Replace File", "mine.hydrosim already exists.\nDo you want to replace it?")
    if answer == YES:
        assert elements_in(path) == {"Rain"} and not window._modified
    else:
        assert path.read_text(encoding="utf-8") == "another model" and window._modified


@pytest.fixture
def locked(home):
    """The preferences cannot be saved. Gives their file."""
    path = home / ".hydrosim" / "preferences.json"
    path.mkdir(parents=True)
    return path


NOT_SAVED = "WARNING — Preferences Not Saved"


def test_saved_although_the_recent_list_is_not(window, home, boxes, locked, monkeypatch):
    """
    The log is closed, so a box says it: else the files that were open last are missing at the next
    start. The window behind it says that the model is saved.
    """
    behind = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: (
        behind.append((window.windowTitle(), run_state(window))), boxes.message(*args)))
    with pytest.raises(OSError) as refused:
        locked.write_text("")
    add(window, "Rain")
    boxes.replies = [home / "mine.hydrosim", OK]
    assert window._on_save() is True
    assert elements_in(home / "mine.hydrosim") == {"Rain"} and not window._modified
    assert behind == [("HydroSim — mine", "Saved")] and window._log_dock.isHidden()
    assert boxes.shown[1:] == [("Preferences Not Saved", (
        f"HydroSim could not save its preferences in {locked}: {refused.value.strerror}\n\n"
        "At the next start it will not know which files you opened last, whether you have hidden the "
        "buttons of the tabs, nor how wide the details panel was and whether you have hidden it. "
        "Your models are not affected."))]


def test_loaded_although_the_recent_list_is_not(window, home, boxes, locked, monkeypatch):
    """The window behind the box says that the model is loaded, and so does the log."""
    behind = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: (
        behind.append((window.windowTitle(), run_state(window), "Loaded: mine.hydrosim" in log_text(window))),
        boxes.message(*args)))
    graph = ModelGraph()
    graph.add_element(Constant("Rain", 1.0))
    ModelSerialiser.save(graph, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None), home / "mine.hydrosim")
    boxes.replies = [OK]
    window._load_file(home / "mine.hydrosim")
    assert [title for title, _ in boxes.shown] == ["Preferences Not Saved"]
    assert behind == [("HydroSim — mine", "Model loaded", True)]


def test_preferences_that_are_not_saved_are_told_once(window, boxes, locked):
    """The log gets every one."""
    boxes.replies = [OK]
    for shown in (False, True, False):
        window._ribbon.set_row_shown(shown)
    assert [title for title, _ in boxes.shown] == ["Preferences Not Saved"]
    assert log_text(window).count(NOT_SAVED) == 3


def test_no_box_about_the_preferences_while_the_window_closes(window, home, boxes, locked):
    add(window, "Rain")
    boxes.replies = [CANCEL]
    assert window.close() is False
    boxes.replies = [OK]
    window._ribbon.set_row_shown(False)         # the window has stayed, so this one is told
    assert [title for title, _ in boxes.shown] == ["Unsaved Changes", "Preferences Not Saved"]


def test_a_model_that_is_saved_while_the_window_closes(window, home, boxes, locked):
    add(window, "Rain")
    boxes.replies = [SAVE, home / "mine.hydrosim"]
    assert window.close() is True
    assert [title for title, _ in boxes.shown] == ["Unsaved Changes", "Save Model As"]
    assert elements_in(home / "mine.hydrosim") == {"Rain"} and log_text(window).count(NOT_SAVED) == 1


# ── Damaged files ─────────────────────────────────────────────────────────────

def test_damaged_file_opens(window, home, boxes):
    path = open_example(window, HAWKESBURY)
    data = json.loads(path.read_text(encoding="utf-8"))
    rate = element(window, "RunoffRate").id
    link = next(link for link in data["connections"]
                if (link["to_element_id"], link["to_port_name"]) == (rate, "RunoffCoeff"))
    link["to_port_name"] = "Gone"
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()

    boxes.replies = [OK]
    choose_recent(window, path)
    assert boxes.shown == [("Check This Model", (
        "The link RunoffCoeff.value → RunoffRate.Gone is left out, since one of its ends does not exist.\n"
        "The file is unchanged until you save."))]
    assert (window._graph.element_count, len(window._graph.connections)) == (11, 13)
    assert window.windowTitle() == f"HydroSim — {HAWKESBURY}*"
    assert path.read_bytes() == before

    add(window, "Rain")
    window._act_undo.trigger()
    assert window._modified   # no undo leads back to what is in the file
    boxes.replies = [SAVE]
    assert window.close() is True
    boxes.shown.clear()
    window._load_file(path)
    assert len(window._graph.connections) == 13
    assert not window._modified and boxes.shown == []


def test_a_file_with_a_date_that_cannot_be_read(window, home, boxes):
    path = open_example(window, HAWKESBURY)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["simulation_settings"].update(time_mode="calendar", start_date="1 July 2020")
    path.write_text(json.dumps(data), encoding="utf-8")
    boxes.replies = [OK]
    choose_recent(window, path)
    assert boxes.shown == [("Check This Model", (
        'The start date "1 July 2020" cannot be read. The run takes 1 January of a year with 365 days instead. '
        "Set the date in Run > Settings.\nThe file is unchanged until you save."))]
    assert window._modified and len(window._graph.connections) == 14


@pytest.mark.parametrize("debug_mode", [False, True])
def test_a_file_of_a_newer_version(window, home, boxes, debug_mode):
    """It cannot be opened, so there is nothing to ask."""
    path = open_example(window, HAWKESBURY)
    graph = window._graph
    window._act_debug.setChecked(debug_mode)
    data = json.loads(path.read_text(encoding="utf-8"))
    newer = home / "newer.hydrosim"
    newer.write_text(json.dumps({**data, "file_format_version": "3"}), encoding="utf-8")
    boxes.replies = [newer, OK]
    window._act_open.trigger()
    assert boxes.shown[1:] == [("Could Not Open", (
        "The file was saved by a newer version of HydroSim. "
        "It has file format 3, and this version can open formats up to 2."))]
    assert window._graph is graph and window._model_path == path


def test_a_file_with_a_wrong_value(window, home, boxes):
    path = open_example(window, HAWKESBURY)
    graph = window._graph
    data = json.loads(path.read_text(encoding="utf-8"))
    rate = next(entry for entry in data["elements"] if entry["name"] == "RunoffCoeff")
    rate["parameters"]["value"] = "abc"
    (home / "wrong.hydrosim").write_text(json.dumps(data), encoding="utf-8")
    boxes.replies = [home / "wrong.hydrosim", OK]
    window._act_open.trigger()
    assert boxes.shown[1:] == [("Could Not Open", (
        "Could not load element 'RunoffCoeff': its value must be a number, not \"abc\""))]
    assert window._graph is graph and window._model_path == path and not window._modified


# ── Autosave ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("modified, when", [
    (datetime(2026, 12, 24, 4, 41, 59, 503754).astimezone(timezone.utc).isoformat(),
     "\nfrom 24 December 2026, 04:41."),
    (datetime(2026, 7, 1, 16, 5).isoformat(), "\nfrom 1 July 2026, 16:05."),
    ("yesterday", "."), ("", "."), (None, "."), (5, "."),
])
def test_the_time_of_an_autosave_can_be_read(window, boxes, next_start, modified, when):
    add(window, "Rain")
    window._autosave()
    data = json.loads(window._autosave_file.read_text(encoding="utf-8"))
    data["metadata"]["modified"] = modified
    window._autosave_file.write_text(json.dumps(data), encoding="utf-8")
    boxes.replies = [CANCEL]
    next_start()
    assert boxes.shown[-1] == ("Auto-save Found", (
        f"HydroSim found an auto-saved version of 'Untitled'{when}\n\nRestore it?\n"
        "If you choose No, the auto-saved version is deleted."))


def test_restored_autosave(window, home, boxes, next_start):
    path = open_example(window, HAWKESBURY)
    before = path.read_bytes()
    add(window, "Rain")
    window._autosave()
    autosave = window._autosave_file
    window._save_prefs({})

    boxes.replies = [YES]
    restored = next_start()
    title, text = boxes.shown.pop()
    assert title == "Auto-save Found" and f"'{HAWKESBURY}'" in text
    assert text.endswith("If you choose No, the auto-saved version is deleted.")
    assert "Rain" in names(restored) and restored._graph.element_count == 12
    assert restored._model_path is None and restored._modified
    assert restored.windowTitle() == f"HydroSim — {HAWKESBURY}*"
    assert recent_files(restored) == []

    add(restored, "Snow")   # still the same file
    restored._autosave()
    assert autosaves() == {autosave} and "Snow" in elements_in(autosave)

    boxes.replies = [""]
    restored._act_save.trigger()
    assert boxes.shown == [("Save Model As", f"{HAWKESBURY}.hydrosim")]
    assert autosaves() == {autosave} and restored._modified
    assert path.read_bytes() == before

    boxes.replies = [home / "kept.hydrosim"]
    restored._act_save.trigger()
    assert {"Rain", "Snow"} < elements_in(home / "kept.hydrosim")
    assert autosaves() == set() and not restored._modified
    assert recent_files(restored) == [str(home / "kept.hydrosim")]
    old, new = metadata(path), metadata(home / "kept.hydrosim")
    assert all(old[key] == new[key] for key in ("name", "description", "author", "created"))


def test_restored_autosave_of_a_new_model(window, home, boxes, next_start):
    """It is offered though no file was ever opened or saved, as on the first start."""
    add(window, "Rain")
    window._autosave()
    autosaved = metadata(window._autosave_file)

    boxes.replies = [YES]
    restored = next_start()
    assert [title for title, _ in boxes.shown] == ["Auto-save Found"]
    assert restored.windowTitle() == "HydroSim — Untitled*"
    boxes.replies = [home / "mine.hydrosim"]
    restored._act_save.trigger()
    assert boxes.shown[-1] == ("Save Model As", "Untitled.hydrosim")
    saved = metadata(home / "mine.hydrosim")
    assert saved["name"] == "mine"
    assert saved["created"] > autosaved["created"]   # this is its first save


def test_declined_autosave_is_removed(window, boxes, next_start):
    open_example(window, HAWKESBURY)
    add(window, "Rain")
    window._autosave()
    boxes.replies = [NO]
    started = next_start()
    assert autosaves() == set()
    assert started._graph.element_count == 0 and not started._modified
    next_start()   # no question


def test_escape_keeps_the_autosave(window, monkeypatch, next_start):
    """Only No deletes it. With the real question, as the button for Escape is Qt's choice."""
    add(window, "Rain")
    window._autosave()
    monkeypatch.setattr(QMessageBox, "question", REAL_QUESTION)
    started = []
    in_dialog(lambda: started.append(next_start()),
              lambda box: QTest.keyClick(box, Qt.Key.Key_Escape))
    assert started[0]._graph.element_count == 0
    assert autosaves() == {window._autosave_file}


@pytest.mark.parametrize("leave", LEAVE)
def test_leaving_removes_the_autosave(window, other, boxes, leave):
    add(window, "Rain")
    window._autosave()
    autosave = window._autosave_file
    assert autosaves() == {autosave}

    boxes.replies = [CANCEL]
    LEAVE[leave](window, other)
    assert autosaves() == {autosave}

    boxes.replies = [DISCARD, *([other] if leave == "open" else [])]
    LEAVE[leave](window, other)
    assert autosaves() == set()


@pytest.mark.parametrize("leave", LEAVE)
def test_leaving_without_changes_removes_the_autosave(window, other, boxes, leave):
    add(window, "Rain")
    window._autosave()
    assert len(autosaves()) == 1
    window._act_undo.trigger()
    boxes.replies = [other] if leave == "open" else []
    LEAVE[leave](window, other)
    assert autosaves() == set()


@pytest.mark.parametrize("problem", ["cancelled", "unreadable"])
def test_autosave_stays_when_no_other_model_opens(window, home, boxes, problem):
    """After Discard, the model is still there if the file chooser is cancelled."""
    (home / "broken.hydrosim").write_text("{", encoding="utf-8")
    add(window, "Rain")
    window._autosave()
    boxes.replies = [DISCARD, ""] if problem == "cancelled" else [
        DISCARD, home / "broken.hydrosim", OK]
    window._act_open.trigger()
    assert boxes.replies == [] and names(window) == {"Rain"} and window._modified
    assert autosaves() == {window._autosave_file}


def test_saving_removes_the_autosave(window, boxes, monkeypatch):
    path = open_example(window, HAWKESBURY)
    add(window, "Rain")
    window._autosave()
    with monkeypatch.context() as broken:
        fail_to_replace(broken)
        boxes.replies = [OK]
        window._act_save.trigger()
    assert autosaves() == {window._autosave_file}
    window._act_save.trigger()
    assert autosaves() == set() and "Rain" in elements_in(path)


def test_models_with_the_same_name_have_their_own_autosaves(window, home, boxes, next_start):
    original = open_example(window, HAWKESBURY)
    paths = [home / folder / "Model.hydrosim" for folder in ("one", "two")]
    for path in paths:
        path.parent.mkdir()
        shutil.copy(original, path)
    window._load_file(paths[0])
    add(window, "Rain")
    window._autosave()

    second = MainWindow()   # while the first is open
    second._load_file(paths[1])
    add(second, "Snow")
    second._autosave()
    first_file, second_file = window._autosave_file, second._autosave_file
    assert autosaves() == {first_file, second_file} and first_file != second_file
    assert "Rain" in elements_in(first_file) and "Snow" in elements_in(second_file)
    os.utime(first_file, (1, 1))   # clearly the older one

    boxes.replies = [YES]
    restored = next_start()
    assert "Snow" in names(restored) and restored.windowTitle() == "HydroSim — Model*"
    boxes.replies = [DISCARD]
    assert restored.close() is True
    assert autosaves() == {first_file}

    window._act_save.trigger()
    assert autosaves() == set()
    _close_without_question(second)


def test_autosave_deleted_by_another_window(window, home, boxes, next_start):
    """
    A window that starts while this one is open offers the autosave of this one too.
    After No, neither gets in the way of the other, though both models have no name.
    """
    add(window, "Rain")
    window._autosave()
    boxes.replies = [NO]
    second = next_start()
    add(second, "Snow")
    second._autosave()
    window._autosave()
    assert elements_in(window._autosave_file) == {"Rain"}
    assert elements_in(second._autosave_file) == {"Snow"}


def test_autosave_of_an_earlier_version(window, home, boxes, next_start):
    """They were named after the model only, and their metadata after the file."""
    add(window, "Rain")
    old = home / ".hydrosim" / "autosave" / "My_autosave_test_autosave.hydrosim"
    ModelSerialiser.save(window._graph, window._sim_settings, old, {"name": old.name})
    boxes.replies = [YES]
    restored = next_start()
    assert restored.windowTitle() == "HydroSim — My_autosave_test*"
    boxes.replies = [home / "mine.hydrosim"]
    restored._act_save.trigger()
    assert metadata(home / "mine.hydrosim")["name"] == "mine" and autosaves() == set()


def spelled_differently(path):
    """The same file by another path."""
    return path.parent / ".." / path.parent.name / path.name


@pytest.mark.parametrize("spell", [Path, spelled_differently])
@pytest.mark.parametrize("name", ["the autosave", "mine", "mine_autosave.hydrosim"])
def test_a_model_is_not_saved_among_the_autosaves(window, home, boxes, spell, name):
    """It would be offered as an autosave at the next start, and could be deleted."""
    add(window, "Rain")
    window._autosave()
    autosave = window._autosave_file
    target = autosave if name == "the autosave" else autosave.with_name(name)
    boxes.replies = [str(spell(target)), OK]
    window._act_save.trigger()
    assert boxes.shown[-1] == ("Cannot Save Here", (
        "HydroSim keeps its automatic backups in this folder and deletes them when they "
        "are no longer needed. Choose another folder."))
    assert window._modified and window._model_path is None
    assert autosaves() == {autosave} and elements_in(autosave) == {"Rain"}


def test_an_autosave_opened_by_another_path_is_kept(window, home, boxes, next_start):
    add(window, "Rain")
    window._autosave()
    autosave = window._autosave_file
    boxes.replies = [YES, DISCARD, str(spelled_differently(autosave))]
    restored = next_start()
    restored._act_open.trigger()
    assert names(restored) == {"Rain"} and autosaves() == {autosave}
    boxes.replies = [home / "mine.hydrosim"]
    restored._act_save.trigger()
    assert autosaves() == set() and elements_in(home / "mine.hydrosim") == {"Rain"}


def test_an_autosave_that_is_opened_as_a_file(window, home, boxes):
    """It is restored too, so that later saves do not go to the hidden folder."""
    add(window, "Rain")
    window._autosave()
    autosave = window._autosave_file
    boxes.replies = [DISCARD, autosave]
    window._act_open.trigger()
    assert names(window) == {"Rain"}
    assert window._model_path is None and window._modified and recent_files(window) == []
    assert autosaves() == {autosave}


def test_an_autosave_that_fails_is_silent(window, home, boxes):
    (home / ".hydrosim").write_text("not a folder", encoding="utf-8")
    add(window, "Rain")
    window._autosave()
    assert boxes.shown == [] and window._modified


# ── The examples ──────────────────────────────────────────────────────────────

@pytest.fixture
def example_files(monkeypatch, tmp_path):
    """
    The files that come with HydroSim, by the name of the example. None of them may change.
    They are a copy of the folder, so that a test that fails does no harm to the real ones.
    """
    folder = Path(shutil.copytree(examples.FOLDER, tmp_path.resolve() / "examples"))
    for name, path in examples.EXAMPLES.items():
        monkeypatch.setitem(examples.EXAMPLES, name, folder / path.name)
    monkeypatch.setattr(examples, "FOLDER", folder)
    before = {path: path.read_bytes() for path in examples.FOLDER.iterdir()}
    yield examples.EXAMPLES
    assert {path: path.read_bytes() for path in examples.FOLDER.iterdir()} == before


@pytest.mark.parametrize("content", [
    "[1]", "null", "5", "", "{", '{"recent_files": 5}', '{"recent_files": "abc"}', '{"recent_files": null}',
    '{"recent_files": {"a": 1}}', '{"recent_files": [5, null, "old.hydrosim", ["x"]]}'])
def test_damaged_preferences(next_start, home, example_files, content):
    """The program starts, and has what can still be read."""
    preferences = home / ".hydrosim" / "preferences.json"
    preferences.parent.mkdir(exist_ok=True)
    preferences.write_text(content, encoding="utf-8")
    window = next_start()
    readable = ["old.hydrosim"] if "old" in content else []
    entries = [action.text() for action in window._recent_menu.actions()]
    assert entries == readable and window._act_recent.isEnabled() == bool(readable)
    window._add_recent_file(home / "new.hydrosim")
    assert recent_files(window) == [str(home / "new.hydrosim"), *readable]


def test_the_menu_lists_every_example(window, example_files):
    names_in_menu = [entry.text() for entry in window._example_menu.actions()]
    assert names_in_menu == [
        SIMPLE, "Hawkesbury water balance", "Blue Mountains reservoir", "Water supply system"]
    assert set(example_files.values()) == set(examples.FOLDER.iterdir())
    assert window._act_examples.menu() is window._example_menu


@pytest.mark.parametrize("name", examples.EXAMPLES)
def test_an_example_opens_as_a_new_model(window, boxes, example_files, name):
    choose_example(window, name)
    assert names(window) == elements_in(example_files[name])
    assert window.windowTitle() == f"HydroSim — {name}" and not window._modified
    assert window._bottom_line._name.text() == name
    assert window._model_path is None and recent_files(window) == []
    window._autosave()
    assert autosaves() == set()     # nothing was changed
    assert window.close() is True and boxes.shown == []


def test_a_changed_example_is_unsaved_work(window, home, boxes, example_files):
    choose_example(window, SIMPLE)
    add(window, "Rain")
    assert window.windowTitle() == f"HydroSim — {SIMPLE}*"
    boxes.replies = [CANCEL]
    assert window.close() is False
    window._act_undo.trigger()
    assert window.windowTitle() == f"HydroSim — {SIMPLE}"
    window._act_redo.trigger()

    boxes.replies = [SAVE, home / "mine.hydrosim"]
    assert window.close() is True
    assert boxes.shown[-1] == ("Save Model As", f"{SIMPLE}.hydrosim")
    assert len(elements_in(home / "mine.hydrosim")) == 6


def test_an_example_is_saved_as_a_model_of_the_user(window, home, boxes, example_files):
    choose_example(window, SIMPLE)
    path = home / "mine.hydrosim"
    boxes.replies = [path]
    window._act_save.trigger()              # also one that was not changed
    assert boxes.shown == [("Save Model As", f"{SIMPLE}.hydrosim")]
    assert window.windowTitle() == "HydroSim — mine" and recent_files(window) == [str(path)]
    saved = metadata(path)
    assert saved["name"] == "mine"
    assert saved["created"] > metadata(example_files[SIMPLE])["created"]
    add(window, "Rain")
    window._act_save.trigger()              # without a question
    assert len(elements_in(path)) == 6 and not window._modified


def test_a_crash_with_a_changed_example(window, home, boxes, next_start, example_files):
    choose_example(window, SIMPLE)
    add(window, "Rain")
    window._autosave()
    boxes.replies = [YES]
    restored = next_start()
    title, text = boxes.shown.pop()
    assert title == "Auto-save Found" and f"'{SIMPLE}'" in text
    assert restored.windowTitle() == f"HydroSim — {SIMPLE}*" and "Rain" in names(restored)
    assert restored._model_path is None and recent_files(restored) == []

    boxes.replies = [home / "mine.hydrosim"]
    restored._act_save.trigger()
    assert boxes.shown == [("Save Model As", f"{SIMPLE}.hydrosim")]
    assert metadata(home / "mine.hydrosim")["name"] == "mine" and autosaves() == set()


def test_the_name_of_an_example_does_not_reach_the_next_model(window):
    choose_example(window, SIMPLE)
    window._act_new.trigger()
    assert window.windowTitle() == "HydroSim — Untitled"


@pytest.mark.parametrize("way", ["recent", "open", "open by another path"])
def test_an_example_that_is_opened_as_a_file(window, home, boxes, example_files, way):
    """
    Earlier versions opened it as a file, so it can be in the Recent list. Save would still
    write into the folder of the program.
    """
    path = example_files[SIMPLE]
    window._save_prefs({"recent_files": [str(path)]})
    window._rebuild_recent_menu()
    if way == "recent":
        choose_recent(window, path)
    else:
        boxes.replies = [path if way == "open" else spelled_differently(path)]
        window._act_open.trigger()
    assert window.windowTitle() == f"HydroSim — {SIMPLE}" and window._model_path is None
    add(window, "Rain")
    boxes.replies = [""]
    assert window._on_save() is False and boxes.shown[-1][0] == "Save Model As"


def as_device(path):
    return Path(f"\\\\?\\{path}")


def on_the_network(path):
    """By the share that Windows has for each drive, which may be switched off."""
    drive = Path(f"\\\\localhost\\{path.drive[0]}$\\")
    if not drive.exists():
        pytest.skip("this computer does not share its drives")
    return drive / path.relative_to(path.anchor)


SPELLINGS = [Path, spelled_differently, *([as_device, on_the_network] if os.name == "nt" else [])]


@pytest.mark.parametrize("spell", SPELLINGS)
def test_which_paths_lie_among_the_examples(example_files, home, spell):
    folder = examples.FOLDER
    (folder / "kept" / "below").mkdir(parents=True)
    try:
        for name in ("mine.hydrosim", "kept/mine.hydrosim", "kept/below/mine.hydrosim", "new/folder/mine.hydrosim"):
            assert examples.is_among_the_examples(spell(folder / name)), name
        for path in (home / "mine.hydrosim", folder.parent / "mine.hydrosim", folder.with_name("examples 2") / "mine.hydrosim"):
            assert not examples.is_among_the_examples(spell(path)), path
        assert not examples.is_among_the_examples(folder / "kept" / ".." / ".." / "mine.hydrosim")
    finally:
        shutil.rmtree(folder / "kept")


@pytest.mark.parametrize("spell", SPELLINGS)
def test_save_does_not_change_a_model_among_the_examples(window, home, boxes, example_files, spell):
    """An earlier version let the user save there."""
    path = spell(examples.FOLDER / "old.hydrosim")
    window._start_model(ModelGraph(), window._default_settings(), saved=True, path=path)
    add(window, "Rain")
    boxes.replies = [OK, home / "mine.hydrosim"]
    window._act_save.trigger()
    assert boxes.shown == [
        ("Cannot Save Here", "This folder belongs to HydroSim and holds its examples. Choose another folder."),
        ("Save Model As", "old.hydrosim")]
    assert window._model_path == home / "mine.hydrosim" and elements_in(home / "mine.hydrosim") == {"Rain"}
    assert not path.exists()


@pytest.mark.parametrize("spell", SPELLINGS)
@pytest.mark.parametrize("name", ["simple_water_balance.hydrosim", "simple_water_balance", "mine", "new/mine"])
def test_a_model_is_not_saved_among_the_examples(window, boxes, example_files, spell, name):
    """It would change one, or be lost with the next version of HydroSim."""
    choose_example(window, SIMPLE)
    boxes.replies = [str(spell(examples.FOLDER / name)), OK]
    window._act_save.trigger()
    assert boxes.shown[-1] == ("Cannot Save Here", (
        "This folder belongs to HydroSim and holds its examples. Choose another folder."))
    assert window._model_path is None


@pytest.mark.parametrize("problem", ["missing", "damaged"])
def test_an_example_that_cannot_be_opened(window, home, boxes, monkeypatch, problem):
    path = home / "example.hydrosim"
    if problem == "damaged":
        path.write_text("{", encoding="utf-8")
    monkeypatch.setitem(examples.EXAMPLES, SIMPLE, path)
    add(window, "Rain")
    boxes.replies = [DISCARD, OK]
    choose_example(window, SIMPLE)
    title, text = boxes.shown[-1]
    if problem == "missing":
        assert (title, text) == ("File Not Found", f"Could not find:\n{path}")
    else:
        assert title == "Could Not Open" and text == (
            "This is not a HydroSim model, or the file is damaged: line 1, column 2 cannot be read.")
    assert names(window) == {"Rain"} and window._modified


# ── The first start ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer", [YES, NO])
def test_only_the_first_start_offers_an_example(boxes, next_start, example_files, answer):
    boxes.replies = [answer]
    window = next_start()
    (title, text), = boxes.shown
    assert title == "Welcome to HydroSim v0.1.0" and "Home > Examples" in text
    if answer == YES:
        assert names(window) == elements_in(example_files[SIMPLE])
        assert window.windowTitle() == f"HydroSim — {SIMPLE}"
    else:
        assert names(window) == set() and window.windowTitle() == "HydroSim — Untitled"
    assert window._model_path is None and recent_files(window) == [] and not window._modified
    next_start()   # no question, though nothing was opened or saved as a file


def test_the_offered_example_is_missing(home, boxes, next_start, monkeypatch):
    monkeypatch.setitem(examples.EXAMPLES, SIMPLE, home / "gone.hydrosim")
    boxes.replies = [YES, OK]
    window = next_start()
    assert boxes.shown[-1] == ("File Not Found", f"Could not find:\n{home / 'gone.hydrosim'}")
    assert names(window) == set() and not window._modified
