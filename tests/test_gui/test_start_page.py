"""The page with which HydroSim starts: what it offers, what a click does, and when it goes."""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt
from PyQt6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

import hydrosim
from hydrosim.gui import autosaves, examples
from hydrosim.gui.canvas.view import ELEMENT_MIME
from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
from hydrosim.gui.main_window import MainWindow
from hydrosim.gui.start_page import StartPage
from hydrosim.gui.styles import theme
from hydrosim.model.elements import Constant
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import (
    _close_without_question, add_by_click, click_command, click_in, in_dialog, in_window, make_active, move_mouse_to,
    offered, on_the_page, text_contrast,
)
from tests.test_gui.test_look import font_sizes
from tests.test_gui.test_ribbon import click, tooltip

SIMPLE = "Simple water balance"
OK, CANCEL = QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Cancel
DELETE    = QMessageBox.StandardButton.Discard      # its place in the box. It says "Delete" there
LONG_NAME = "Yield of the upper dam & the lower one with the new town, after the comments of June.hydrosim"


# ── Helpers ───────────────────────────────────────────────────────────────────

def remember(home: Path, *paths) -> None:
    """These files were open last, the newest first."""
    path = home / ".hydrosim" / "preferences.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"recent_files": [str(each) for each in paths]}), encoding="utf-8")


def write_model(path: Path, *names: str) -> Path:
    graph = ModelGraph()
    for name in names:
        graph.add_element(Constant(name))
    path.parent.mkdir(parents=True, exist_ok=True)
    ModelSerialiser.save(graph, MainWindow._default_settings(), path)
    return path


def keep(name: str, age: int = 0, unique: str = "0123abcd") -> Path:
    """An autosave of a model with this name, from 24 December, with one element. `age` tells which is older."""
    path = write_model(autosaves.folder() / f"{name}_autosave_{unique}.hydrosim", "Rain")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["metadata"]["modified"] = datetime(2026, 12, 24, 4, 41).isoformat()
    path.write_text(json.dumps(data), encoding="utf-8")
    os.utime(path, (1_000_000_000 - age, 1_000_000_000 - age))
    return path


def page_of(window: MainWindow) -> StartPage:
    return window._start_page


def open_page(window: MainWindow) -> StartPage:
    """As at a start, but in a window that is shown already."""
    window.show_start_page()
    make_active(window)
    return page_of(window)


def buttons(page: StartPage) -> list[QPushButton]:
    """Those that are shown, from the top to the bottom, first the left part and then the right one."""
    shown = [button for button in page.findChildren(QPushButton) if button.isVisible()]
    at    = {button: button.mapTo(page, QPoint()) for button in shown}
    top   = [button for button in shown if button.text()]       # Restore and Delete
    left  = min(at[button].x() for button in shown)
    rest  = [button for button in shown if not button.text()]
    return (sorted(top, key=lambda button: at[button].x())
            + sorted(rest, key=lambda button: (at[button].x() > left + 40, at[button].y())))


def words(page: StartPage) -> list[str]:
    return [button.accessibleName() for button in buttons(page)]


def texts(page: StartPage) -> list[str]:
    """All that can be read on it, without the places where a long word may be broken."""
    return [label.text().replace("\u200b", "") for label in page.findChildren(QLabel)
            if label.isVisible() and label.text()]


def focused() -> str:
    return QApplication.focusWidget().accessibleName()


def names(window: MainWindow) -> set[str]:
    return {element.name for element in window._graph.elements.values()}


def assert_on_the_page(window: MainWindow) -> None:
    assert page_of(window).isVisible() and names(window) == set() and not window._modified


def assert_on_the_canvas(window: MainWindow) -> None:
    assert not page_of(window).isVisible() and QApplication.focusWidget() is window._canvas


# ── What it shows ─────────────────────────────────────────────────────────────

def test_the_page_is_there_at_the_start(qtbot, home, boxes):
    window = MainWindow()
    window.show_start_page()        # before the window is shown, as main() does it
    window.show()
    make_active(window)
    page = page_of(window)
    top, bottom = (part.mapTo(window, QPoint()).y() for part in (page, window._bottom_line))
    assert page.isVisible() and page.width() == window.width()
    assert top == window._ribbon.height() and top + page.height() == bottom
    for covered in (window._canvas.viewport(), window._details):
        shown = window.childAt(covered.mapTo(window, covered.rect().center()))
        assert shown is page or page.isAncestorOf(shown)
    assert window._ribbon.isVisible() and window._bottom_line.isVisible()
    assert focused() == "New model" and offered(window) is None
    assert texts(page)[:2] == ["HydroSim", f"Version {hydrosim.__version__}"]
    assert not (home / ".hydrosim").exists() and boxes.shown == []
    _close_without_question(window)


def test_it_names_every_example_with_its_sentence(window):
    page = open_page(window)
    assert words(page) == ["New model", "Open a model", *examples.EXAMPLES]
    said = texts(page)
    for name, sentence in examples.ABOUT.items():
        assert said[said.index(name) + 1] == sentence
    assert {"Start", "Recent", "Examples", "Ctrl+N", "Ctrl+O"} <= set(said)
    assert words_of_a_programmer(" ".join(said).replace("HydroSim", "")) == []


def test_the_icons_and_the_keys_are_those_of_the_commands(window):
    page = open_page(window)
    for name, command in (("New model", window._act_new), ("Open a model", window._act_open)):
        row = on_the_page(window, name)
        assert tooltip(row) == command.toolTip()
        shown = [label.pixmap() for label in row.findChildren(QLabel) if not label.pixmap().isNull()]
        size  = theme.START_ICON
        assert [picture.toImage() for picture in shown] == [
            command.icon().pixmap(size, size).toImage()]
    assert page.isVisible()


def test_a_screen_reader_says_more_than_the_name(window, home):
    """Two files of one name can be told apart by ear, and an example says what it shows."""
    paths = [home / "North" / "Dam.hydrosim", home / "South" / "Dam.hydrosim"]
    remember(home, *paths)
    rows = buttons(open_page(window))
    assert [row.accessibleDescription() for row in rows if row.accessibleName() == "Dam.hydrosim"] == [
        str(path) for path in paths]
    for name, sentence in examples.ABOUT.items():
        assert on_the_page(window, name).accessibleDescription() == sentence
    for name, command in (("New model", window._act_new), ("Open a model", window._act_open)):
        assert on_the_page(window, name).accessibleDescription() == command.toolTip()


def test_the_version_stands_in_one_place(home):
    """The app, the page and Home > About, all started with another version than this one."""
    code = """
import hydrosim
hydrosim.__version__ = "9.8.7"
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox
from hydrosim import __main__ as app

def look():
    window = next(w for w in QApplication.topLevelWidgets() if hasattr(w, "_start_page"))
    print("app", QApplication.applicationVersion())
    print("page", *[label.text() for label in window._start_page.findChildren(QLabel)
                    if label.text().startswith("Version")])
    window._act_about.trigger()
    QApplication.exit()

QMessageBox.about = lambda parent, title, text: print("about", text.partition("<br>")[0])
start = QApplication.exec
def exec_(*_):
    QTimer.singleShot(0, look)
    return start()
QApplication.exec = exec_
app.main()
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[2],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]
    assert done.stdout.splitlines() == ["app 9.8.7", "page Version 9.8.7", "about <b>HydroSim v9.8.7</b>"]


def test_without_recent_files_it_says_where_they_will_be(window, home):
    sentence = "Models that you open are listed here."
    assert sentence in texts(open_page(window))
    remember(home, home / "Dam.hydrosim")
    assert sentence not in texts(open_page(window))


def test_five_recent_files_in_their_order(window, home):
    remember(home, *(home / f"Model {n}.hydrosim" for n in range(7)))
    page = open_page(window)
    assert words(page)[2:-4] == [f"Model {n}.hydrosim" for n in range(5)]


def test_a_long_path_is_shortened_in_the_middle(real_font, window, home):
    folder = "C:\\" + "\\".join(["Water supply of the upper valley"] * 6)
    path   = f"{folder}\\{LONG_NAME}"
    assert len(path) >= 200
    remember(home, path, home / "Rain & flow.hydrosim")
    page = open_page(window)
    row  = on_the_page(window, LONG_NAME)
    name, below = (label for label in row.findChildren(QLabel) if label.text())
    assert name.text() == LONG_NAME and below.text() == folder and tooltip(row) == path
    start, end = below.shown().split("…")
    assert folder.startswith(start) and folder.endswith(end) and min(len(start), len(end)) > 10
    for label in (name, below):
        assert label.fontMetrics().horizontalAdvance(label.shown()) <= label.width()
        assert row.rect().contains(label.geometry())
    assert row.width() <= page.width() / 2

    # Drawn as "&", and not as a line under the letter behind it
    short = next(label for label in on_the_page(window, "Rain & flow.hydrosim").findChildren(QLabel))
    drawn = short.grab().toImage()
    short.show_text("Rain  flow.hydrosim")
    assert short.shown() == "Rain  flow.hydrosim" and short.grab().toImage() != drawn


# ── New and Open ──────────────────────────────────────────────────────────────

def test_new_leaves_the_page(window, boxes):
    open_page(window)
    click(on_the_page(window, "New model"))
    assert_on_the_canvas(window)
    assert window.windowTitle() == "HydroSim — Untitled" and not window._modified and boxes.shown == []
    window._act_new.trigger()       # it does not come back
    assert_on_the_canvas(window)


def test_the_search_opens_over_the_page(window, home):
    """Escape there gives the keyboard back to the row that had it, and New leaves the page as its command does."""
    remember(home, home / "Creek.hydrosim")
    window._rebuild_recent_menu()
    page = open_page(window)
    on_the_page(window, SIMPLE).setFocus()
    box = window._search_box
    for letter in (Qt.Key.Key_K, Qt.Key.Key_F):
        QTest.keyClick(QApplication.focusWidget(), letter, Qt.KeyboardModifier.ControlModifier)
        assert box.isVisible() and QApplication.focusWidget() is box._field
        middle = box.rect().center()
        assert box.isAncestorOf(window.childAt(box.mapTo(window, middle)))      # nothing of the page is over it
        QTest.keyClick(box._field, Qt.Key.Key_Escape)
        assert not box.isVisible() and focused() == SIMPLE
        assert_on_the_page(window)

    window._act_find.trigger()
    QTest.mouseClick(page, Qt.MouseButton.LeftButton, pos=QPoint(3, page.height() - 3))
    assert not box.isVisible() and focused() == SIMPLE

    window._act_find.trigger()
    QTest.keyClicks(box._field, "new")
    assert_on_the_page(window)
    QTest.keyClick(box._field, Qt.Key.Key_Return)
    assert not box.isVisible()
    assert_on_the_canvas(window)


@pytest.mark.parametrize("chosen", [SIMPLE, "Add Pool"])
def test_what_is_found_over_the_page_leaves_it(window, chosen):
    open_page(window)
    window._act_find.trigger()
    QTest.keyClicks(window._search_box._field, chosen)
    QTest.keyClick(window._search_box._field, Qt.Key.Key_Return)
    assert not page_of(window).isVisible() and names(window)


@pytest.mark.parametrize("way", ["Ctrl+N", "button of the tab", "saved"])
def test_the_page_goes_in_other_ways_too(window, boxes, home, way):
    open_page(window)
    if way == "saved":
        boxes.replies = [home / "mine.hydrosim"]
        window._act_save.trigger()
        assert window.windowTitle() == "HydroSim — mine"
    elif way == "Ctrl+N":
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    else:
        window._act_new.trigger()
    assert_on_the_canvas(window)


@pytest.mark.parametrize("way", ["Run > Check", "the number of problems", "the search"])
def test_the_list_of_problems_leaves_the_page(window, boxes, way):
    """The list lies on the canvas, so the page would hide it. No model was begun, and the autosave stays."""
    path = keep("Dam")
    open_page(window)
    if way == "Run > Check":
        click_command(window, window._act_check)
    elif way == "the search":
        window._act_find.trigger()
        QTest.keyClicks(window._search_box._field, "check")
        assert window._search_box._list.currentItem().text() == "Check"
        QTest.keyClick(window._search_box._field, Qt.Key.Key_Return)
    else:
        click(window._bottom_line._problems)
    list_ = window._problem_list
    assert not page_of(window).isVisible() and list_.isVisible()
    assert list_.isAncestorOf(window.childAt(list_.mapTo(window, list_.rect().center())))
    assert QApplication.focusWidget() is list_._list        # as without the page
    assert names(window) == set() and not window._modified and not window._act_undo.isEnabled()
    assert path.exists() and autosaves.kept() == [path] and boxes.shown == []
    following = MainWindow()
    following.show()
    open_page(following)
    assert offered(following).startswith("Unsaved changes to 'Dam'")
    _close_without_question(following)


def test_open_opens_a_model(window, boxes, home):
    path = write_model(home / "Dam.hydrosim", "Rain")
    open_page(window)
    boxes.replies = [path]
    click(on_the_page(window, "Open a model"))
    assert names(window) == {"Rain"} and window._model_path == path
    assert_on_the_canvas(window)


def test_a_cancelled_open_stays_on_the_page(window, boxes):
    open_page(window)
    boxes.replies = [""]
    click(on_the_page(window, "Open a model"))
    assert boxes.shown == [("Open Model", "")]
    assert_on_the_page(window)


def test_a_file_that_cannot_be_opened_stays_on_the_page(window, boxes, home):
    (home / "broken.hydrosim").write_text("{", encoding="utf-8")
    open_page(window)
    boxes.replies = [home / "broken.hydrosim", OK]
    click(on_the_page(window, "Open a model"))
    assert boxes.shown[1:] == [("Could Not Open", (
        "This is not a HydroSim model, or the file is damaged: line 1, column 2 cannot be read."))]
    assert_on_the_page(window)


# ── Recent files and examples ─────────────────────────────────────────────────

def test_a_recent_file_opens(window, home, boxes):
    paths = [write_model(home / f"{name}.hydrosim", name) for name in ("Dam", "Creek")]
    remember(home, *paths)
    open_page(window)
    click(on_the_page(window, "Creek.hydrosim"))
    assert names(window) == {"Creek"} and window._model_path == paths[1] and not window._modified
    assert boxes.shown == []
    assert_on_the_canvas(window)


def missing_drive() -> str:
    return next(f"{letter}:\\" for letter in "QXYZWVUTSRPONMLKJIHG" if not Path(f"{letter}:\\").exists())


@pytest.mark.parametrize("where", ["home", "drive"])
def test_a_recent_file_that_is_gone_says_so_and_stays(window, home, boxes, where):
    if where == "drive" and os.name != "nt":
        pytest.skip("only Windows has drives")
    path = Path(home if where == "home" else missing_drive()) / "Dam.hydrosim"
    remember(home, path)
    page = open_page(window)
    boxes.replies = [OK]
    click(on_the_page(window, "Dam.hydrosim"))
    assert boxes.shown == [("File Not Found", f"Could not find:\n{path}")]
    assert_on_the_page(window)
    assert "Dam.hydrosim" in words(page)


@pytest.mark.parametrize("name", examples.EXAMPLES)
def test_an_example_opens_as_a_new_model(window, name):
    open_page(window)
    click(on_the_page(window, name))
    assert window.windowTitle() == f"HydroSim — {name}" and len(names(window)) >= 5
    assert window._model_path is None and not window._modified
    assert_on_the_canvas(window)


def test_an_example_that_is_missing_says_so_and_stays(window, home, boxes, monkeypatch):
    monkeypatch.setitem(examples.EXAMPLES, SIMPLE, home / "gone.hydrosim")
    open_page(window)
    boxes.replies = [OK]
    click(on_the_page(window, SIMPLE))
    assert boxes.shown == [("File Not Found", f"Could not find:\n{home / 'gone.hydrosim'}")]
    assert_on_the_page(window)


# ── An autosave ───────────────────────────────────────────────────────────────

def test_an_autosave_is_offered_at_the_top(window):
    keep("Creek", age=60, unique="00000001")
    keep("Dam & creek")
    page = open_page(window)
    assert offered(window) == "Unsaved changes to 'Dam & creek' from 24 December 2026, 04:41 were kept."
    assert words(page)[:3] == ["Restore", "Delete", "New model"] and focused() == "Restore"
    assert on_the_page(window, "Restore").mapTo(page, QPoint()).y() < on_the_page(
        window, "New model").mapTo(page, QPoint()).y()


def test_without_a_time_the_sentence_has_none(window):
    keep("Dam").write_text("{", encoding="utf-8")
    open_page(window)
    assert offered(window) == "Unsaved changes to 'Dam' were kept."


def test_restore_opens_it_as_unsaved_work(window, boxes):
    path = keep("Dam")
    open_page(window)
    click(on_the_page(window, "Restore"))
    assert names(window) == {"Rain"} and window._modified and window._model_path is None
    assert window.windowTitle() == "HydroSim — Dam*" and window._autosave_file == path and path.exists()
    assert boxes.shown == []
    assert_on_the_canvas(window)


def test_delete_asks_first(window, monkeypatch):
    """With the real question, as its words and the button for Escape are at stake."""
    path = keep("Dam")
    open_page(window)
    monkeypatch.delattr(QMessageBox, "exec")        # the stand-in of the fixture `boxes`
    seen = []

    def look(box):
        seen.append((box.text(), {button.text().replace("&", "") for button in box.buttons()},
                     box.defaultButton().text().replace("&", "")))
        assert path.exists()
        click_in(box, next(one.text() for one in box.buttons() if one is not box.defaultButton()))

    in_dialog(lambda: click(on_the_page(window, "Delete")), look)
    assert seen == [("Delete the unsaved changes to 'Dam'? They cannot be brought back.",
                     {"Delete", "Cancel"}, "Cancel")]
    assert not path.exists()


def test_delete_removes_it_and_shows_the_next(window, boxes):
    older, newer = keep("Creek", age=60), keep("Dam")
    page = open_page(window)
    boxes.replies = [DELETE]
    click(on_the_page(window, "Delete"))
    assert not newer.exists() and older.exists()
    assert offered(window) == "Unsaved changes to 'Creek' from 24 December 2026, 04:41 were kept."
    boxes.replies = [DELETE]
    click(on_the_page(window, "Delete"))
    assert not older.exists() and offered(window) is None
    assert words(page)[0] == "New model" and focused() == "New model"
    assert [text for _, text in boxes.shown] == [
        f"Delete the unsaved changes to '{name}'? They cannot be brought back." for name in ("Dam", "Creek")]
    assert_on_the_page(window)


@pytest.mark.parametrize("way", ["Cancel", "Escape"])
def test_cancel_keeps_it(window, monkeypatch, way):
    path = keep("Dam")
    page = open_page(window)
    monkeypatch.delattr(QMessageBox, "exec")        # the stand-in of the fixture `boxes`
    in_dialog(lambda: click(on_the_page(window, "Delete")), lambda box: (
        QTest.keyClick(box, Qt.Key.Key_Escape) if way == "Escape" else box.defaultButton().click()))
    assert path.exists() and offered(window) is not None
    assert_on_the_page(window)


def held_open(monkeypatch, path: Path) -> None:
    """Another program has this file open, so Windows does not delete it."""
    unlink = Path.unlink

    def refuse(self, *args, **options):
        if self == path:
            raise PermissionError(13, "The process cannot access the file", str(path))
        unlink(self, *args, **options)

    monkeypatch.setattr(Path, "unlink", refuse)


@pytest.mark.parametrize("before", ["Restore", "Delete", SIMPLE])
def test_an_autosave_that_cannot_be_deleted_says_so_and_stays_offered(window, boxes, monkeypatch, before):
    """The keyboard stays where it was before the question, also if that is another row."""
    keep("Creek", age=60, unique="00000001")
    path = keep("Dam")
    held_open(monkeypatch, path)
    open_page(window)
    sentence = offered(window)
    on_the_page(window, before).setFocus()
    boxes.replies = [DELETE, OK]
    click(on_the_page(window, "Delete"))
    assert boxes.shown[1:] == [("Could Not Delete", (
        "The unsaved changes to 'Dam' could not be deleted. Another program may have the file open."))]
    assert path.exists() and offered(window) == sentence and "'Dam'" in sentence
    assert focused() == before
    assert_on_the_page(window)
    click(on_the_page(window, "Restore"))
    assert names(window) == {"Rain"} and window._modified
    assert_on_the_canvas(window)


def test_an_autosave_of_the_window_that_cannot_be_deleted_is_passed_over(window, boxes, home, monkeypatch):
    """After a save it is of no use any more. A message about it would only disturb."""
    add_by_click(window, "Constant")
    window._autosave()
    path = window._autosave_file
    held_open(monkeypatch, path)
    boxes.replies = [home / "mine.hydrosim"]
    window._act_save.trigger()
    assert path.exists() and window.windowTitle() == "HydroSim — mine"
    assert len(boxes.shown) == 1        # where to save


@pytest.mark.parametrize("leave", ["new", "example", "close"])
def test_leaving_the_page_keeps_it_for_the_next_start(window, boxes, qtbot, leave):
    path = keep("Dam")
    open_page(window)
    if leave == "close":
        assert window.close() is True
    else:
        click(on_the_page(window, "New model" if leave == "new" else SIMPLE))
        assert_on_the_canvas(window)
        window._act_new.trigger()       # also not with the model after it
    assert path.exists() and boxes.shown == []
    following = MainWindow()
    following.show()
    open_page(following)
    assert offered(following).startswith("Unsaved changes to 'Dam'")
    _close_without_question(following)


def test_an_autosave_that_cannot_be_read_says_so_and_stays_offered(window, boxes):
    path = keep("Dam")
    path.write_text("{", encoding="utf-8")
    page = open_page(window)
    boxes.replies = [OK]
    click(on_the_page(window, "Restore"))
    (title, text), = boxes.shown
    assert title == "Could Not Open" and "the file is damaged" in text
    assert offered(window) == "Unsaved changes to 'Dam' were kept." and path.exists()
    assert_on_the_page(window)


def test_the_autosaves_that_are_kept(home):
    """The newest first, and nothing else that lies in the folder."""
    assert autosaves.kept() == []
    paths = [keep(name, age) for name, age in (("B", 20), ("A", 10), ("C", 30))]
    write_model(autosaves.folder() / "mine.hydrosim", "Rain")
    (autosaves.folder() / "D_autosave_0123abcd.txt").write_text("")
    assert autosaves.kept() == [paths[1], paths[0], paths[2]]


def test_delete_answers_whether_the_autosave_is_gone(home, monkeypatch):
    free, held = keep("Creek"), keep("Dam")
    held_open(monkeypatch, held)
    assert autosaves.delete(free) is True and autosaves.delete(held) is False
    assert autosaves.kept() == [held]
    assert autosaves.delete(free) is True       # another window was first


# ── A change of the empty model ───────────────────────────────────────────────

def test_an_element_of_the_build_tab_closes_the_page(window):
    open_page(window)
    new = add_by_click(window, "Constant")
    assert not page_of(window).isVisible()
    card = window._scene.element_items[new.id]
    assert window._scene.selectedItems() == [card]
    seen = window._canvas.viewport().rect()
    assert seen.contains(window._canvas.mapFromScene(card.sceneBoundingRect()).boundingRect())
    assert QApplication.focusWidget() is window._details._values.name_box      # as without the page
    window._canvas.setFocus()
    QTest.keyClick(window._canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert names(window) == set() and not page_of(window).isVisible()


@pytest.mark.parametrize("changed", [True, False])
def test_new_run_settings_close_the_page(window, monkeypatch, changed):
    """OK without a change is no change of the model, and leaves the page."""
    page, days = open_page(window), window._sim_settings.end_time

    def answer(dialog):
        if changed:
            settings = MainWindow._default_settings()
            settings.end_time = days + 10
            monkeypatch.setattr(SimulationSettingsDialog, "get_settings", lambda _: settings)
        dialog.accept()

    in_dialog(window._act_sim_settings.trigger, answer)
    assert window._modified is changed and page.isVisible() is not changed
    if changed:
        assert window._sim_settings.end_time == days + 10
        assert_on_the_canvas(window)


# ── What lies under it ────────────────────────────────────────────────────────

def test_the_covered_canvas_takes_no_keys_and_no_mouse(window, home):
    remember(home, home / "Dam.hydrosim")
    page = open_page(window)
    under = window._middle

    # All around with the Tab key, both ways, and also from the last row
    buttons(page)[-1].setFocus()
    for key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
        reached = set()
        for _ in range(60):
            QTest.keyClick(QApplication.focusWidget(), key)
            holder = QApplication.focusWidget()
            assert not under.isAncestorOf(holder)
            reached.add(holder)
        assert set(buttons(page)) < reached

    on_the_page(window, "New model").setFocus()
    for key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace, Qt.Key.Key_Escape):
        QTest.keyClick(window.windowHandle(), key)
        assert focused() == "New model"
    free = QPoint(8, page.height() - 8)
    assert page.childAt(free) not in buttons(page)
    click(page, free, double=True)
    assert not window._add_box.isVisible()
    window._canvas.setFocus()       # nor by anything that the window does
    assert focused() == "New model"

    assert not window._act_run.isEnabled() and window._act_run.toolTip() == "Run (F5)\nAdd elements first"
    assert not window._act_paste.isEnabled() and window._act_paste.toolTip() == "Paste (Ctrl+V)\nCopy an element first"
    for keys in ("F5", "Ctrl+V"):
        QTest.keySequence(window, QKeySequence(keys))
    assert_on_the_page(window)


def test_escape_in_the_tabs_gives_the_keyboard_to_the_page(window):
    open_page(window)
    window._ribbon.keyboard_left.emit()
    assert focused() == "New model"


def dropped(window: MainWindow, place: QPoint) -> bool:
    """Whether an element of the Build tab is taken there. The system asks the window, and Qt finds the widget."""
    data = QMimeData()
    data.setData(ELEMENT_MIME, b"Constant")
    about = Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    taken = False
    for event in (QDragEnterEvent(place, *about), QDragMoveEvent(place, *about), QDropEvent(QPointF(place), *about)):
        event.ignore()
        QApplication.sendEvent(window.windowHandle(), event)
        taken = event.isAccepted()
    return taken


def test_a_drag_from_the_build_tab_is_not_taken(window):
    page = open_page(window)
    _, place = in_window(window._canvas.viewport())
    assert not dropped(window, place)
    assert_on_the_page(window)
    click(on_the_page(window, "New model"))
    assert not page.isVisible() and dropped(window, place) and len(names(window)) == 1


@pytest.mark.parametrize("presses", [1, 2])
def test_f4_under_the_page_is_seen_when_it_goes(window, presses):
    open_page(window)
    assert window._details.isVisible()
    for _ in range(presses):
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_F4)
    assert page_of(window).isVisible() and focused() == "New model"
    click(on_the_page(window, "New model"))
    assert window._details.isVisible() is (presses == 2) and window._details.isEnabled()
    assert window._act_details.isChecked() is (presses == 2)


# ── The keyboard ──────────────────────────────────────────────────────────────

def test_tab_goes_through_every_row(window, home):
    keep("Dam")
    remember(home, *(home / f"Model {n}.hydrosim" for n in range(5)))
    window.resize(1024, 700)
    page = open_page(window)
    page.show_page([home / "Model 0.hydrosim", home / "Model 1.hydrosim"], autosaves.kept()[0])    # shown anew
    QApplication.processEvents()
    there = [focused()]
    for _ in range(len(buttons(page)) - 1):
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
        holder = QApplication.focusWidget()
        there.append(holder.accessibleName())
        assert page.rect().contains(holder.mapTo(page, holder.rect().bottomRight())), "it scrolled out of sight"
    assert there == words(page) == [
        "Restore", "Delete", "New model", "Open a model", "Model 0.hydrosim", "Model 1.hydrosim", *examples.EXAMPLES]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space])
def test_enter_and_space_press_a_row(window, boxes, key):
    keep("Dam")
    page = open_page(window)
    boxes.replies = [CANCEL, ""]
    for name in ("Delete", "Open a model"):
        on_the_page(window, name).setFocus()
        QTest.keyClick(window.windowHandle(), key)
    assert [title for title, _ in boxes.shown] == ["Delete Unsaved Changes", "Open Model"] and page.isVisible()
    on_the_page(window, SIMPLE).setFocus()
    QTest.keyClick(window.windowHandle(), key)
    assert window.windowTitle() == f"HydroSim — {SIMPLE}"
    assert_on_the_canvas(window)


def test_the_row_with_the_mouse_or_the_keyboard_shows_it(look, window):
    open_page(window)
    row = on_the_page(window, SIMPLE)
    move_mouse_to(window._bottom_line)
    plain = row.grab().toImage()
    move_mouse_to(row)
    pointed = row.grab().toImage()
    move_mouse_to(window._bottom_line)
    row.setFocus()
    with_keyboard = row.grab().toImage()
    assert plain != pointed and plain != with_keyboard and pointed != with_keyboard


# ── Whether it can be read ────────────────────────────────────────────────────

def assert_nothing_is_cut(page: StartPage) -> None:
    area = page.findChild(type(page._scroll))
    assert area.horizontalScrollBar().maximum() == 0 and area.widget().width() <= area.viewport().width()
    for button in buttons(page):
        assert area.widget().rect().contains(button.rect().translated(button.mapTo(area.widget(), QPoint())))
        if button.text():
            assert button.size().expandedTo(button.sizeHint()) == button.size()
    for label in page.findChildren(QLabel):
        if not label.isVisible() or not label.text():
            continue
        assert label.parentWidget().rect().contains(label.geometry()), label.text()
        if label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
        else:
            assert label.height() >= label.sizeHint().height(), label.text()
            assert hasattr(label, "shown") or label.width() >= label.sizeHint().width(), label.text()


def columns(window: MainWindow) -> int:
    """How many there are, with the examples at the right of the rest or below it."""
    page = page_of(window)
    left, right = (on_the_page(window, name).mapTo(page, QPoint()) for name in ("New model", SIMPLE))
    if right.x() > left.x():
        assert right.y() == left.y()
        return 2
    assert right.x() == left.x() and right.y() > left.y()
    return 1


def assert_the_last_row_can_be_reached(page: StartPage) -> None:
    last = buttons(page)[-1]
    last.setFocus()
    assert page.rect().contains(last.mapTo(page, last.rect().bottomRight()))


@pytest.fixture
def full_page(real_font, window, home) -> StartPage:
    """In the smallest window, with all that it can have, and with long names."""
    keep("Hawkesbury_Water_Balance_with_a_name_that_is_longer_than_anybody_needs_it_2020")
    remember(home, *(f"C:\\{'folder of the models ' * 8}\\{n} {LONG_NAME}" for n in range(5)))
    window.resize(300, 300)
    return open_page(window)


def test_the_smallest_window_cuts_nothing(full_page, window):
    assert (window.width(), window.height()) == (1024, 700) and full_page.width() == 1024
    assert columns(window) == 2
    assert_nothing_is_cut(full_page)
    assert_the_last_row_can_be_reached(full_page)


@pytest.mark.parametrize("width, expected", [(760, 2), (759, 1), (420, 1)])
def test_a_page_below_760_px_has_one_column(full_page, window, qtbot, width, expected):
    """The page is narrower than the window if the log stands at its side."""
    full_page.setFixedWidth(width)
    qtbot.wait(20)
    assert full_page.width() == width and columns(window) == expected
    assert_nothing_is_cut(full_page)
    assert_the_last_row_can_be_reached(full_page)


def test_the_text_of_the_page_can_be_read(real_font, window, home):
    keep("Dam")
    remember(home, home / "Creek.hydrosim")
    window.resize(1280, 860)
    page = open_page(window)
    assert min(font_sizes(page)) >= 11
    move_mouse_to(window._bottom_line)
    for label in page.findChildren(QLabel):
        if label.isVisible() and label.text():
            assert text_contrast(label) >= 4.5, label.text()
    for button in buttons(page):
        for act in (lambda: move_mouse_to(button), button.setFocus, lambda: button.setDown(True)):
            act()
            for part in [label for label in button.findChildren(QLabel) if label.text()] or [button]:
                inside = part.rect() if part is not button else part.rect().adjusted(4, 4, -4, -4)
                assert text_contrast(part, inside) >= 4.5, button.accessibleName()
        button.setDown(False)
