"""The box that finds elements and commands: what it finds, how it is shown, and what a choice does."""
import gc
import math
import time
from dataclasses import replace
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QFont, QFontMetrics, QFontMetricsF, QPainter, QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QStyleOptionViewItem, QToolButton

from hydrosim.gui import catalogue, examples
from hydrosim.gui.add_box import matching
from hydrosim.gui.commands import Command
from hydrosim.gui.ribbon import Group
from hydrosim.gui.search import Found, commands_of, found
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, Reservoir, WaterStore
from hydrosim.model.graph import ModelGraph
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import (
    LEFT, assert_in_step, click_command, element, item, make_active, move_mouse_to, open_example, press, state,
    text_contrast,
)
from tests.test_gui.test_adding import open_box, show, turn_wheel
from tests.test_gui.test_bottom_line import click_row as click_problem
from tests.test_gui.test_details_panel import rect_in, select, small  # noqa: F401 (a fixture)
from tests.test_gui.test_details_typing import OF_THE_MODEL, basin, begin, field, steps
from tests.test_gui.test_look import colours
from tests.test_gui.test_start_page import write_model
from tests.test_gui.test_undo import CTRL, HAWKESBURY

ENTER, ESCAPE, UP, DOWN = Qt.Key.Key_Return, Qt.Key.Key_Escape, Qt.Key.Key_Up, Qt.Key.Key_Down
CANCEL, DISCARD = QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Discard
RUNNING = "A run is going on"
AMPERSAND, QUOTES, LONG = "Dam & weir", "The \"old\" 'dam'", "Dam of the upper valley with a new town and its two farms 60"


# ── What is found ─────────────────────────────────────────────────────────────

def model(*names, kind=Constant) -> ModelGraph:
    graph = ModelGraph()
    for name in names:
        graph.add_element(kind(name))
    return graph


@pytest.fixture
def two(qapp) -> list[tuple[Command, str]]:
    """Two commands, each with its tab."""
    return [(Command(None, "Settings", "settings", "Set the start, the end and the timestep"), "Run"),
            (Command(None, "Dam wall", "new", "Something about a wall"), "View")]


def texts(rows, *kinds) -> list[str]:
    return [row.text for row in rows if not kinds or row.kind in kinds]


def test_elements_come_before_commands(two):
    rows = found("dam", model("Old dam", "Dam", kind=Reservoir), two, [Path("C:/Dam.hydrosim")])
    assert [(row.kind, row.text, row.note) for row in rows] == [
        ("element", "Dam", "Reservoir"), ("element", "Old dam", "Reservoir"), ("command", "Dam wall", "View"),
        ("add", "Add Reservoir", "Build"), ("recent", "Dam.hydrosim", "Recent")]


def test_names_that_begin_with_the_text_come_first(two):
    recent = [Path("C:/a/Old water.hydrosim"), Path("C:/a/Water.hydrosim")]
    rows   = found("wa", model("Raw", "Law", "Water", "Drawn water", "Waste"), two, recent)
    assert texts(rows, "element") == ["Water", "Waste", "Drawn water"]
    assert texts(rows, "recent") == ["Water.hydrosim", "Old water.hydrosim"]
    # A word goes before a tooltip
    first = Command(None, "Other", "new", "Show the wall")
    assert texts(found("wall", model(), [(first, "View"), *two], []), "command") == ["Other", "Dam wall"]
    assert texts(found("dam", model(), [(first, "View"), *two], []), "command") == ["Dam wall"]


def test_case_and_spaces_around_do_not_matter(two):
    graph = model("Dam", "Rain")
    assert texts(found("  DAM ", graph, two, []), "element", "command") == ["Dam", "Dam wall"]
    assert found("dam", graph, two, []) == found(" dAm", graph, two, [])


def test_a_command_is_found_by_a_word_of_its_tooltip(two):
    rows = found("timestep", model("Rain"), two, [])
    assert rows == [Found("command", "Settings", "Run", two[0][0])]
    two[0][0].set_available(False, RUNNING)     # and also while its tooltip says something else
    assert texts(found("timestep", model(), two, [])) == ["Settings"]


@pytest.mark.parametrize("text", ["res", "flow", "csv", "s", "", "Pool"])
def test_a_kind_is_found_as_in_the_add_box(text):
    kinds = [row for row in found(text, model(), [], []) if row.kind == "add"]
    expected = matching(text)
    assert [(row.text, row.note, row.target) for row in kinds] == [
        (f"Add {entry.label}", "Build", entry.type_name) for entry in expected]


def test_a_kind_is_found_by_all_of_its_row():
    assert texts(found("add pool", model(), [], [])) == ["Add Pool"]
    assert sorted(texts(found("add", model(), [], []), "add")) == sorted(f"Add {one.label}" for one in catalogue.ENTRIES)


def test_examples_and_recent_files_are_found_by_name():
    path = Path("C:/Models/Upper dam/Balance of June.hydrosim")
    rows = found("balance", model(), [], [path])
    assert rows == [
        Found("example", "Simple water balance", "Example", "Simple water balance"),
        Found("example", "Hawkesbury water balance", "Example", "Hawkesbury water balance"),
        Found("recent", "Balance of June.hydrosim", "Recent", path)]
    assert found("upper dam", model(), [], [path]) == []       # the folder is not its name


def test_nothing_typed_lists_everything(two):
    recent = [Path("C:/B.hydrosim"), Path("C:/A.hydrosim")]
    graph  = model("Rain", "Dam")
    rows   = found("", graph, two, recent)
    assert texts(rows) == [
        "Rain", "Dam", "Settings", "Dam wall", *(f"Add {entry.label}" for entry in catalogue.ENTRIES),
        *examples.EXAMPLES, "B.hydrosim", "A.hydrosim"]
    assert found("   ", graph, two, recent) == rows


def test_find_recent_and_examples_are_no_rows(two):
    find, recent, debug = (Command(None, word, "new", f"All about {word}") for word in ("Find", "Recent", "Debug"))
    menu = QMenu()
    recent.setMenu(menu)
    debug.setMenu(menu)
    debug.setCheckable(True)        # it is switched on and off, and has a list beside that
    settings, wall = (command for command, _ in two)
    tabs = {"Home": (Group("File", (recent, settings)), Group("Edit", (find,))),
            "Build": (Group("Kinds", (QToolButton(),)), Group("Arrange", (wall,))),
            "Run": (Group("Run", (settings, debug)),)}
    assert commands_of(tabs, find) == [(settings, "Home"), (wall, "Build"), (debug, "Run")]


def test_a_command_that_is_off_has_its_reason(two):
    settings, wall = (command for command, _ in two)
    assert settings.why_off == "" and [row.off for row in found("", model(), two, [])[:2]] == ["", ""]
    settings.set_available(False, RUNNING)
    wall.set_available(False)       # without a reason, its tab stands there and it cannot be chosen either
    assert (settings.why_off, wall.why_off) == (RUNNING, "")
    rows = found("", model(), two, [])
    assert (rows[0].note, rows[0].off) == ("Run", RUNNING) and (rows[1].note, rows[1].off) == ("View", "View")
    settings.set_available(True, RUNNING)
    assert settings.why_off == "" == found("", model(), two, [])[0].off


def test_200_elements_that_begin_alike_keep_the_order_of_the_model():
    names = [f"Tank_{n * 37 % 200}" for n in range(200)]
    assert texts(found("tank", model(*names), [], []), "element") == names


@pytest.mark.parametrize("name, text", [(AMPERSAND, "& w"), (QUOTES, "\"old\" '"), (LONG, "farms 60"), (LONG, LONG)])
def test_a_name_with_an_ampersand_quotes_or_60_characters(window, name, text):
    assert len(LONG) == 60
    assert texts(found(text, model("Rain", name), [], [])) == [name]
    # Nobody can type such a name in the panel, but it can come from a file
    window._start_model(model("Rain", name), window._default_settings(), saved=True)
    open_search(window, text)
    assert shown(window) == [name]
    QTest.keyClick(QApplication.focusWidget(), ENTER)
    assert window._scene.selectedItems() == [item(window, name)]


# ── Helpers for the box ───────────────────────────────────────────────────────

def key(which, modifier=Qt.KeyboardModifier.NoModifier) -> None:
    """Where the keyboard is."""
    QTest.keyClick(QApplication.focusWidget(), which, modifier)


def open_search(window, typed=""):
    key(Qt.Key.Key_K, CTRL)
    box = window._search_box
    assert box.isVisible() and QApplication.focusWidget() is box._field
    QTest.keyClicks(box._field, typed)
    return box


def rows_of(window) -> list[Found]:
    shown_rows = window._search_box._list
    return [shown_rows.item(n).data(Qt.ItemDataRole.UserRole) for n in range(shown_rows.count())]


def shown(window) -> list[str]:
    return texts(rows_of(window))


def row_of(window, kind, text):
    return next(window._search_box._list.item(n) for n, row in enumerate(rows_of(window))
                if (row.kind, row.text) == (kind, text))


def place_of(window, row) -> QRect:
    """Where the row is in the list, which scrolls to it."""
    window._search_box._list.scrollToItem(row)
    return window._search_box._list.visualItemRect(row)


def click_row(window, kind, text) -> None:
    row = row_of(window, kind, text)
    at  = place_of(window, row).center()
    QTest.mouseClick(window._search_box._list.viewport(), LEFT, pos=at)


def choose(window, kind, text) -> None:
    """Find it by all of its text, and click it."""
    open_search(window, text)
    click_row(window, kind, text)


def assert_in_the_middle(window) -> None:
    box, tabs = window._search_box, window._ribbon
    under = tabs.mapTo(window, QPoint()).y() + tabs.height()
    assert box.isVisible() and under <= box.y() <= under + 20 and window.rect().contains(box.geometry())
    assert abs(box.geometry().center().x() - window.rect().center().x()) <= 1


def top_button(window) -> QToolButton:
    """That of Find at the right end of the top row."""
    return next(button for button in window._ribbon._top.findChildren(QToolButton)
                if button.defaultAction() is window._act_find)


def holder_of(window, where):
    """The part of the window that can have the keyboard there."""
    return {"canvas": window._canvas, "name": field(window, "name"), "problems": window._problem_list._list,
            "tab": window._ribbon._tabs}[where]


def gone(window) -> bool:
    return not window._search_box.isVisible()


# ── Opening it ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("letter", [Qt.Key.Key_K, Qt.Key.Key_F])
def test_ctrl_k_and_ctrl_f_open_the_box(real_font, window, letter):
    press(window, QTest, letter, CTRL)
    box = window._search_box
    assert_in_the_middle(window)
    assert QApplication.focusWidget() is box._field and box._field.text() == ""
    assert box._field.placeholderText() == "Find an element or a command" and box.width() == 480
    assert shown(window)[0] == "New" and box._list.currentRow() == 0
    # Ten rows, and a scroll bar for the others
    first, tenth = (box._list.visualItemRect(box._list.item(n)) for n in (0, 9))
    assert first.top() == 0 and tenth.bottom() + 1 == box._list.viewport().height()
    assert box._list.verticalScrollBar().isVisible()


def test_the_box_is_as_high_as_its_rows(real_font, window):
    box = open_search(window)
    corner, full = box.pos(), box.height()
    QTest.keyClicks(box._field, "zoom")
    assert shown(window) == ["Zoom in", "Zoom out"] and box.height() < full and box.pos() == corner
    assert box._list.verticalScrollBar().maximum() == 0
    assert box._list.visualItemRect(box._list.item(1)).bottom() + 1 == box._list.viewport().height()


@pytest.mark.parametrize("letter", [Qt.Key.Key_K, Qt.Key.Key_F])
def test_the_keys_in_the_open_box_select_its_text(window, letter):
    begin(window, "", OF_THE_MODEL, "A dam")
    box = open_search(window, "zoom")
    key(letter, CTRL)
    assert box.isVisible() and QApplication.focusWidget() is box._field
    assert box._field.selectedText() == "zoom" and shown(window) == ["Zoom in", "Zoom out"]
    key(ESCAPE)
    assert QApplication.focusWidget() is field(window, OF_THE_MODEL)        # it is still known


def test_the_box_begins_anew_each_time(window):
    box = open_search(window, "zoom")
    key(DOWN)
    key(ESCAPE)
    everything = open_search(window) and shown(window)
    assert box._field.text() == "" and box._list.currentRow() == 0 and "New" in everything


def test_the_box_stays_in_the_middle_when_the_window_changes(real_font, window):
    box = open_search(window)
    for size in ((1024, 700), (1700, 900), (1280, 768)):
        window.resize(*size)
        QApplication.processEvents()
        assert_in_the_middle(window)
        assert box.width() == 480


def test_the_button_of_the_top_row_opens_it(window):
    icons_ = [button for button in window._ribbon._top.findChildren(QToolButton)
              if button.isVisible() and button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly]
    assert min(icons_, key=lambda button: button.x()) is top_button(window)
    for name in ("Home", "Results"):
        window._ribbon.show_tab(name)
        QTest.mouseClick(top_button(window), LEFT)
        assert not gone(window) and QApplication.focusWidget() is window._search_box._field
        key(ESCAPE)
        assert QApplication.focusWidget() is window._canvas


def test_find_is_in_home(window):
    find = window._act_find
    edits = [[button.action for button in items] for items, _ in window._ribbon._rows["Home"]._groups][1]
    assert edits[-1] is find
    assert find.toolTip() == "Find (Ctrl+K)\nFind an element by its name, or a command by its word"
    assert [keys.toString() for keys in find.shortcuts()] == ["Ctrl+K", "Ctrl+F"]
    click_command(window, find)
    assert not gone(window)


def test_the_rows_of_the_window(window, home):
    """Each command once, with its first tab, and no row for what only opens a list."""
    write_model(home / "Dam & weir.hydrosim", "Rain")
    window._load_file(home / "Dam & weir.hydrosim")
    open_search(window)
    rows = rows_of(window)
    commands = [(row.text, row.note) for row in rows if row.kind == "command"]
    assert commands == [
        *((word, "Home") for word in ("New", "Open", "Save", "Save as", "Undo", "Redo", "Delete", "Copy", "Paste",
                                      "About", "Exit")),
        ("Tidy up", "Build"),
        *((word, "Run") for word in ("Settings", "Check", "Run", "Stop", "Clear results", "Debug")),
        *((word, "Results") for word in ("Charts", "Export chart", "Export all")),
        *((word, "View") for word in ("Fit", "Zoom in", "Zoom out", "100 %", "Details", "Log"))]
    assert [row.kind for row in rows] == sorted(
        (row.kind for row in rows), key=["element", "command", "add", "example", "recent"].index)
    assert rows[-1] == Found("recent", "Dam & weir.hydrosim", "Recent", home / "Dam & weir.hydrosim")
    assert row_of(window, "recent", "Dam & weir.hydrosim").toolTip() == str(home / "Dam & weir.hydrosim")
    # Whatever is off says why
    assert all(row.off != row.note for row in rows)
    assert not words_of_a_programmer(" ".join(f"{row.off} {row.note}" for row in rows))


# ── Choosing ──────────────────────────────────────────────────────────────────

def in_the_middle_of_the_canvas(window, name) -> bool:
    canvas = window._canvas
    card = canvas.mapFromScene(item(window, name).sceneBoundingRect()).boundingRect()
    away = card.center() - canvas.viewport().rect().center()
    return abs(away.x()) <= 3 and abs(away.y()) <= 3


def test_choosing_an_element_selects_and_centres_it(window):
    show(window, Constant("Rain", position=(0.0, 0.0)), WaterStore("Tank", position=(900.0, 600.0)),
         Constant("Far", position=(4000.0, 3000.0)))
    window._canvas.zoom_reset()
    select(window, ("Rain", "Far"))
    before, zoom = state(window), window._canvas.transform().m11()
    open_search(window, "tan")
    key(ENTER)
    assert gone(window) and window._scene.selectedItems() == [item(window, "Tank")]
    assert in_the_middle_of_the_canvas(window, "Tank") and window._canvas.transform().m11() == zoom
    assert window._details._values.name_box.text() == "Tank" and QApplication.focusWidget() is window._canvas
    assert state(window) == before and not window._act_undo.isEnabled()

    window._act_check.trigger()
    assert window._problem_list.isVisible()
    choose(window, "element", "Far")
    assert window._scene.selectedItems() == [item(window, "Far")] and window._problem_list.isVisible()
    canvas = window._canvas
    card = canvas.mapFromScene(item(window, "Far").sceneBoundingRect()).boundingRect()
    assert canvas.viewport().rect().contains(card) and not card.intersects(window._behind_the_list())


@pytest.mark.parametrize("where", ["canvas", "name", "problems", "tab"])
def test_an_element_that_was_found_takes_the_keys(window, where):
    """Wherever the keyboard was before, so that Delete is about the element."""
    basin(window)
    select(window, ("Lake",))
    window._act_check.trigger()
    holder_of(window, where).setFocus()
    open_search(window, "rain")
    assert current_row(window).kind == "element"
    chosen = current_row(window).text
    key(ENTER)
    assert window._scene.selectedItems() == [item(window, chosen)]
    assert QApplication.focusWidget() is window._canvas
    key(Qt.Key.Key_Delete)
    assert element(window, chosen) is None and element(window, "Lake") is not None


def test_choosing_a_command_does_it(window, qtbot):
    show(window, Constant("Rain", position=(300.0, 40.0)), WaterStore("Tank", position=(0.0, 300.0)))
    before, undos = state(window), steps(window)
    open_search(window, "tidy")
    key(ENTER)
    assert gone(window) and state(window) != before and steps(window) == undos + 1
    assert_in_step(window)
    press(window, qtbot, Qt.Key.Key_Z, CTRL)
    assert state(window) == before


def test_choosing_what_switches_something_switches_it(window):
    for shown_now in (False, True):
        choose(window, "command", "Details")
        assert window._act_details.isChecked() == window._details.isVisible() == shown_now


def test_the_box_is_closed_before_a_question_comes(window, boxes, monkeypatch):
    show(window, Constant("Rain"))
    seen, answer = [], QMessageBox.question
    monkeypatch.setattr(QMessageBox, "question", lambda *about: seen.append(gone(window)) or answer(*about))
    window._description = "Changed"
    window._after_edit()
    boxes.replies = [CANCEL]
    open_search(window, "new")
    key(ENTER)
    assert seen == [True] and [title for title, _ in boxes.shown] == ["Unsaved Changes"]
    assert element(window, "Rain") is not None


def test_choosing_a_kind_adds_one(window, qtbot):
    show(window, Constant("Rain"))
    before = state(window)
    open_search(window, "add pool")
    key(ENTER)
    assert gone(window) and window._scene.selectedItems() == [item(window, "Pool_1")]
    assert QApplication.focusWidget() is window._details._values.name_box
    assert window._canvas.viewport().rect().contains(
        window._canvas.mapFromScene(item(window, "Pool_1").sceneBoundingRect()).boundingRect())
    assert_in_step(window)
    window._canvas.setFocus()
    press(window, qtbot, Qt.Key.Key_Z, CTRL)
    assert state(window) == before


def test_choosing_an_example_asks_about_unsaved_changes_first(window, boxes):
    show(window, Constant("Rain"))
    window._description = "Changed"
    window._after_edit()
    boxes.replies = [CANCEL, DISCARD]
    choose(window, "example", "Hawkesbury water balance")
    assert element(window, "Rain") is not None and [title for title, _ in boxes.shown] == ["Unsaved Changes"]
    choose(window, "example", "Hawkesbury water balance")
    assert window._get_model_name() == "Hawkesbury water balance" and window._model_path is None
    assert len(boxes.shown) == 2 and QApplication.focusWidget() is window._canvas


def test_choosing_a_recent_file_opens_it(window, home, boxes):
    paths = [write_model(home / folder / "Dam.hydrosim", folder) for folder in ("North", "South")]
    for path in paths:
        window._load_file(path)
    open_search(window, "dam.")
    assert [row.target for row in rows_of(window)] == paths[::-1]
    key(DOWN)
    key(ENTER)
    assert window._model_path == paths[0] and element(window, "North") is not None

    paths[1].unlink()
    boxes.replies = [QMessageBox.StandardButton.Ok]
    open_search(window, "dam.")
    key(DOWN)
    key(ENTER)
    assert boxes.shown == [("File Not Found", f"Could not find:\n{paths[1]}")] and window._model_path == paths[0]


def test_all_recent_files_of_the_menu_are_rows(window, home):
    window._save_prefs({"recent_files": [f"C:\\Models\\Dam {n}.hydrosim" for n in range(7)]})
    window._rebuild_recent_menu()
    open_search(window)
    listed = texts(rows_of(window), "recent")
    assert listed == [entry.text() for entry in window._recent_menu.actions()] and len(listed) == 7


def test_a_command_that_is_off_cannot_be_chosen(real_font, window):
    show(window, Constant("Rain"))
    before = state(window)
    box = open_search(window, "undo")
    row, = rows_of(window)
    assert row.off == window._act_undo.why_off == "There is nothing to undo"
    assert box._list.currentRow() == -1
    key(ENTER)
    key(DOWN)
    assert box._list.currentRow() == 0
    key(ENTER)
    click_row(window, "command", "Undo")
    assert box.isVisible() and QApplication.focusWidget() is box._field and state(window) == before
    # The reason is all there, at the right
    room = box._list.visualItemRect(box._list.item(0))
    assert text_contrast(box._list.viewport(), room.adjusted(room.width() // 2, 0, 0, 0)) >= 4.5
    # The current row is the first that can be chosen
    box._field.setText("un")
    assert shown(window)[0] == "Undo" and box._list.currentRow() == 1 and not rows_of(window)[1].off


# ── Closing it ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("where", ["canvas", "name", "problems", "tab"])
def test_escape_gives_the_keyboard_back(window, where):
    basin(window)
    select(window, ("Lake",))
    window._act_check.trigger()
    holder = holder_of(window, where)
    holder.setFocus()
    before = state(window)
    open_search(window, "zoom")
    key(ESCAPE)
    assert gone(window) and QApplication.focusWidget() is holder and state(window) == before
    assert window._scene.selectedItems() == [item(window, "Lake")] and window._problem_list.isVisible()


def test_escape_after_the_holder_of_the_keyboard_is_gone(window, qtbot):
    basin(window)
    select(window, ("Lake",))
    field(window, "name").setFocus()
    open_search(window)
    window._scene.clearSelection()      # the panel shows the model then
    editing.delete(window._graph, [element(window, "Lake").id], [])
    window._after_edit()
    qtbot.wait(20)
    key(ESCAPE)
    assert gone(window) and QApplication.focusWidget() is window._canvas


@pytest.mark.parametrize("where", ["canvas", "bottom line", "panel", "wheel"])
def test_a_click_elsewhere_closes_it(window, where):
    basin(window)
    select(window, ("Lake",))
    name = field(window, "name")
    name.setFocus()
    box = open_search(window, "zoom")
    if where == "canvas":
        QTest.mouseClick(window._canvas.viewport(), LEFT, pos=QPoint(5, window._canvas.viewport().height() - 5))
        assert QApplication.focusWidget() is window._canvas     # the click does what it always does
    elif where == "bottom line":
        QTest.mouseClick(window._bottom_line, LEFT)
        assert QApplication.focusWidget() is name
    elif where == "panel":
        QTest.mouseClick(field(window, "description"), LEFT)
        assert QApplication.focusWidget() is field(window, "description")
    else:
        turn_wheel(window._bottom_line, QPoint(5, 5))
        assert QApplication.focusWidget() is name
    assert not box.isVisible()


def test_a_click_in_the_box_leaves_it_open(window):
    box = open_search(window)
    QTest.mouseClick(box, LEFT, pos=QPoint(1, 1))
    turn_wheel(box._field, QPoint(5, 5))
    assert box.isVisible() and box._list.verticalScrollBar().value() > 0


def test_escape_in_the_box_does_not_stop_a_run(window, qtbot, held_run):
    show(window, Constant("Rain"))
    press(window, qtbot, Qt.Key.Key_F5)
    stops = []
    window._act_stop.triggered.connect(lambda: stops.append(True))
    open_search(window)
    key(ESCAPE)
    assert gone(window) and stops == [] and window._sim_thread is not None
    key(ESCAPE)
    assert stops == [True]
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)


def test_the_box_closes_when_the_model_is_replaced(window):
    open_search(window)
    open_example(window, HAWKESBURY)
    assert gone(window) and QApplication.focusWidget() is window._canvas


# ── With the other parts of the window ────────────────────────────────────────

def test_what_is_typed_in_the_panel_is_set_first(window):
    basin(window)
    begin(window, "Lake", "name", "Big_dam")
    undos = steps(window)
    open_search(window, "big")
    assert shown(window)[0] == "Big_dam" and element(window, "Big_dam") is not None and steps(window) == undos + 1


@pytest.mark.parametrize("letter", [Qt.Key.Key_K, Qt.Key.Key_F])
@pytest.mark.parametrize("of, name, typed", [
    ("Lake", "name", "Dam"), ("Lake", "description", "For the town"), ("", OF_THE_MODEL, "A dam"),
    ("Runoff", "formula", "Rain * 3"), ("Runoff", "formula", "Rain + R")])
def test_ctrl_k_in_a_box_of_text_opens_the_search(window, letter, of, name, typed):
    basin(window)
    begin(window, of, name, typed)
    popup, box = QApplication.activePopupWidget(), field(window, name)
    assert (popup is not None) == typed.endswith("R")
    QTest.keyClick(popup or QApplication.focusWidget(), letter, CTRL)
    if popup is not None:
        assert not popup.isVisible()
        make_active(window)     # only Windows gives the keyboard back by itself
    assert not gone(window) and window.focusWidget() is window._search_box._field
    QTest.keyClick(window._search_box._field, ESCAPE)
    assert gone(window) and window.focusWidget() is box
    text = box.text() if hasattr(box, "text") else box.toPlainText()
    assert text == typed


def test_it_works_during_a_run(window, qtbot, held_run):
    show(window, Constant("Rain"), WaterStore("Tank", position=(300.0, 0.0)))
    press(window, qtbot, Qt.Key.Key_F5)
    box = open_search(window, "run")
    row = row_of(window, "command", "Run").data(Qt.ItemDataRole.UserRole)
    assert row.off == window._act_run.why_off == RUNNING
    box._field.setText("tank")
    key(ENTER)
    assert window._scene.selectedItems() == [item(window, "Tank")] and window._sim_thread is not None
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    open_search(window, "run")
    assert not row_of(window, "command", "Run").data(Qt.ItemDataRole.UserRole).off


@pytest.mark.parametrize("way", ["click", "command"])
def test_the_add_box_closes_when_the_search_opens(window, way):
    add_box = open_box(window)
    if way == "click":
        QTest.mouseClick(top_button(window), LEFT)
    else:
        window._act_find.trigger()
    assert not add_box.isVisible() and not gone(window)
    assert QApplication.focusWidget() is window._search_box._field
    key(ESCAPE)
    assert QApplication.focusWidget() is window._canvas


@pytest.mark.parametrize("letter", [Qt.Key.Key_K, Qt.Key.Key_F])
def test_ctrl_k_in_the_add_box_opens_the_search(window, letter):
    show(window, Constant("Rain"))
    before  = state(window)
    add_box = open_box(window, typed="pool")
    key(letter, CTRL)
    assert not add_box.isVisible() and not gone(window) and state(window) == before
    box = window._search_box
    assert QApplication.focusWidget() is box._field and box._field.text() == ""
    key(ESCAPE)
    assert QApplication.focusWidget() is window._canvas


def current_row(window) -> Found | None:
    row = window._search_box._list.currentItem()
    return row and row.data(Qt.ItemDataRole.UserRole)


def off_rows(window) -> dict[str, str]:
    return {row.text: row.off for row in rows_of(window) if row.off}


@pytest.mark.parametrize("typed", ["", "run"])
def test_the_rows_follow_the_end_of_a_run(real_font, window, qtbot, held_run, typed):
    show(window, Constant("Rain"), *(Constant(f"Tank_{n}", position=(0.0, 60.0 + 60 * n)) for n in range(15)))
    press(window, qtbot, Qt.Key.Key_F5)
    box = open_search(window, typed)
    assert off_rows(window)["Run"] == off_rows(window)["Clear results"] == RUNNING
    key(DOWN)
    current, bar = current_row(window), box._list.verticalScrollBar()
    if not typed:
        turn_wheel(box._list.viewport(), QPoint(5, 5))      # the user reads on, and the current row is out of sight
        turn_wheel(box._list.viewport(), QPoint(5, 5))
        assert bar.value() > 1
    place, corner = bar.value(), box.geometry()

    held_run.set()
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    assert box._field.text() == typed and QApplication.focusWidget() is box._field
    off = off_rows(window)
    assert "Run" not in off and "Clear results" not in off and RUNNING not in off.values()
    assert off["Stop"] == window._act_stop.why_off == "No run is going on"
    now = current_row(window)
    assert (now.kind, now.text) == (current.kind, current.text)
    assert bar.value() == place and box.geometry() == corner

    click_row(window, "command", "Run")
    assert gone(window) and window._sim_thread is not None
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)


def test_the_rows_follow_the_start_of_a_run(window, qtbot, held_run):
    """No key and no click can begin one while the box is open, but a screen reader can press the button."""
    show(window, Constant("Rain"))
    box = open_search(window, "run")
    assert current_row(window).text == "Run"
    window._act_run.trigger()
    assert box.isVisible() and off_rows(window)["Run"] == RUNNING and "Stop" not in off_rows(window)
    assert current_row(window).text == "Run"        # it is still there to read, with its reason
    key(ENTER)
    assert box.isVisible()
    held_run.set()
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    assert "Run" not in off_rows(window)


def test_a_row_that_comes_on_becomes_the_current_one_if_there_was_none(window):
    show(window, Constant("Rain"))
    open_search(window, "undo")
    assert current_row(window) is None
    editing.add(window._graph, Constant("Snow", position=(0.0, 200.0)))
    window._after_edit()
    assert not gone(window)
    assert current_row(window).text == "Undo" and not off_rows(window)


def test_a_closed_box_does_not_search(window, monkeypatch):
    show(window, Constant("Rain"))
    open_search(window, "rain")
    key(ESCAPE)
    asked = []
    monkeypatch.setattr(window._search_box, "_find", lambda text: asked.append(text) or [])
    window._show_commands()
    assert asked == [] and gone(window)


def test_the_list_of_problems_stays_open(window):
    basin(window)
    window._act_check.trigger()
    click_problem(window, "'Chart' has no description")
    open_search(window)
    assert window._problem_list.isVisible()
    key(ESCAPE)
    assert window._problem_list.isVisible()


def test_an_element_that_is_gone_breaks_nothing(window, boxes):
    show(window, Constant("Rain"))
    window._on_add_requested("Pool")
    window._canvas.setFocus()
    box = open_search(window, "pool")
    pool = current_row(window)
    assert (pool.kind, pool.text) == ("element", "Pool_1")
    window._act_undo.trigger()
    assert box.isVisible() and element(window, "Pool_1") is None
    assert "Pool_1" not in shown(window) and current_row(window).text == "Add Pool"
    assert not current_row(window).off
    # Even if it had been chosen just before. The keyboard stays where it is then
    key(ESCAPE)
    window._ribbon._tabs.setFocus()
    before = state(window)
    box.chosen.emit(pool)
    assert window._scene.selectedItems() == [] and state(window) == before and boxes.shown == []
    assert QApplication.focusWidget() is window._ribbon._tabs
    assert_in_step(window)


# ── How it looks ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("typed", ["zzz", "W" * 100, "a wide lake with " * 6])
def test_nothing_matches_says_so(real_font, window, typed):
    box = open_search(window, typed)
    words = box._nothing
    assert words.isVisible() and not box._list.isVisible() and rows_of(window) == []
    assert words.text().startswith("Nothing matches '" + typed[:3]) and words.text().endswith("'.")
    assert ("…" in words.text()) == (len(typed) > 5) and words.sizeHint().width() <= words.width()
    assert box.width() == 480 and text_contrast(words) >= 4.5
    # Nothing is cut off, neither the sentence nor the field
    assert words.height() >= words.sizeHint().height() and box._field.height() == box._field.sizeHint().height()
    assert box.height() == words.geometry().bottom() + 1 + theme.ADD_BOX_GAP
    key(ENTER)
    key(DOWN)
    assert box.isVisible()
    box._field.clear()
    assert not words.isVisible() and box._list.currentRow() == 0


def test_the_list_follows_a_letter_in_less_than_50_ms(real_font, window):
    for n in range(200):
        window._graph.add_element(Constant(f"Tank_{n}", position=(150.0 * (n % 20), 60.0 * (n // 20))))
    window._after_edit()
    box, times = open_search(window), []
    was_on = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        for _ in range(5):
            box._field.clear()
            QApplication.processEvents()
            start = time.perf_counter()
            QTest.keyClick(box._field, Qt.Key.Key_T)
            QApplication.processEvents()
            times.append(time.perf_counter() - start)
            assert shown(window)[:200] == [f"Tank_{n}" for n in range(200)]
    finally:
        if was_on:
            gc.enable()
    print(f"{1000 * min(times):.1f} ms")
    assert min(times) < 0.05, times


def test_the_box_fits_the_smallest_window(small):
    box = open_search(small)
    assert_in_the_middle(small)
    assert box.width() == 480 and box.geometry().bottom() < rect_in(small, small._bottom_line).top()


def test_the_rows_can_be_read(real_font, window):
    show(window, Constant("Rain"), Reservoir(LONG.replace(" ", "_")), Expression("Runoff", "Rain * 2"))
    box  = open_search(window)
    list_, view = box._list, box._list.viewport()

    def parts(room):
        """Where a row has its name, without the icon, and where its note."""
        name, note = QRect(room), QRect(room)
        name.setLeft(room.left() + theme.ADD_BOX_ICON + 14)
        name.setRight(room.center().x())
        note.setLeft(room.right() - 60)
        return name, note

    for current in (0, 1):
        list_.setCurrentRow(current)
        for n in range(3):
            room = list_.visualItemRect(list_.item(n))
            assert room.height() >= 20
            name, note = parts(room)
            assert text_contrast(view, name) >= 4.5 and text_contrast(view, note) >= 4.5, (current, n)
    # The note is quieter than the name, and the kind has its own colour
    drawn = colours(view.grab(list_.visualItemRect(list_.item(2))))
    assert drawn[theme.TEXT_PRIMARY.lower()] and drawn[theme.TEXT_SECONDARY.lower()]
    assert drawn[catalogue.entry("Expression").colour.lower()]
    # A row that is off has no letter in the colour of the others
    window._act_paste.set_available(False, "Copy an element first")
    box._field.setText("paste")
    drawn = colours(view.grab(list_.visualItemRect(list_.item(0))))
    assert drawn[theme.TEXT_SECONDARY.lower()] and not drawn[theme.TEXT_PRIMARY.lower()]
    # Under the mouse the background is darker, also below a row that is off, which is all in the quiet colour
    for typed, n, current in (("paste", 0, -1), ("", 1, 0), ("", 1, 1)):
        box._field.setText(typed)
        list_.setCurrentRow(current)
        room   = list_.visualItemRect(list_.item(n))
        before = view.grab(room).toImage()
        move_mouse_to(view, room.center())
        assert view.grab(room).toImage() != before, "it does not show that the mouse is on it"
        name, note = parts(room)
        assert text_contrast(view, name) >= 4.5 and text_contrast(view, note) >= 4.5, (typed, n, current)
        move_mouse_to(box._field)


def test_a_long_name_leaves_room_for_the_kind(real_font, window):
    """It is cut where the kind begins, and its tooltip has all of it."""
    show(window, Reservoir("W" * 60), Reservoir("W"))
    box = open_search(window)
    list_ = box._list
    long_row, short_row = (list_.visualItemRect(list_.item(n)) for n in range(2))
    kind = QRect(long_row.right() - 70, 0, 70, long_row.height())
    box._list.setCurrentRow(2)
    first, second = (list_.viewport().grab(kind.translated(0, row.top())).toImage() for row in (long_row, short_row))
    assert first == second and list_.item(0).toolTip() == "W" * 60


class Listening(QPainter):
    """Keeps the words that it is given to draw."""

    def __init__(self, on: QPixmap):
        super().__init__(on)
        self.words = []

    def drawText(self, part, flags, words) -> None:
        self.words.append(words)
        super().drawText(part, flags, words)


def drawn_words(window, row: Found, width: int) -> list[str]:
    """What a row of this width draws: its text and its note."""
    box = window._search_box
    box.open_with(lambda text: [row])
    option = QStyleOptionViewItem()
    option.widget, option.rect = box._list, QRect(0, 0, width, theme.SEARCH_ROW_H)
    on = QPixmap(option.rect.size())
    painter = Listening(on)
    try:
        box._list.itemDelegate().paint(painter, option, box._list.model().index(0, 0))
    finally:
        painter.end()
    return painter.words


def round_down(monkeypatch, words: str, size: int) -> None:
    """
    Space the letters of all fonts so that these words are a part of a pixel wider than their
    rounded width, as on a screen at 125 %.
    """
    plain = theme.font

    def spaced(by: float):
        def font(*args, **kwargs) -> QFont:
            made = plain(*args, **kwargs)
            made.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, by)
            return made
        return font

    for hundredths in range(2, 100):
        font = spaced(hundredths / 100)
        real = QFontMetricsF(font(size)).horizontalAdvance(words)
        rounded = QFontMetrics(font(size)).horizontalAdvance(words)
        if rounded + 0.1 < real < rounded + 0.5:
            monkeypatch.setattr(theme, "font", font)
            return
    raise AssertionError(f"no spacing makes the width of {words!r} one that is rounded down")


@pytest.mark.parametrize("note, off", [
    ("Home", ""), ("View", ""), ("Constant", ""), ("Time Series", ""), ("Water Store", ""),
    ("Home", "There is nothing to undo"), ("Run", RUNNING)])
def test_a_note_that_has_room_is_whole_on_a_scaled_screen(real_font, window, monkeypatch, note, off):
    round_down(monkeypatch, off or note, 12)
    assert drawn_words(window, Found("example", "Dam", note, "", off), theme.SEARCH_W) == ["Dam", off or note]


@pytest.mark.parametrize("rounded_down", ["text", "note"])
def test_a_row_is_cut_only_if_it_is_too_narrow_on_a_scaled_screen(real_font, window, monkeypatch, rounded_down):
    """The narrowest row with room for both draws both whole, and with a pixel less the note is cut."""
    text, note = "Dam", "There is nothing to undo"
    round_down(monkeypatch, *((text, 13) if rounded_down == "text" else (note, 12)))
    needed = sum(math.ceil(QFontMetricsF(theme.font(size)).horizontalAdvance(words))
                 for words, size in ((text, 13), (note, 12)))
    width = needed + theme.ADD_BOX_ICON + 4 * theme.SEARCH_PAD      # one at each end, and two between the three
    row = Found("example", text, note, "")
    assert drawn_words(window, row, width) == [text, note]
    whole, cut = drawn_words(window, row, width - 1)
    assert whole == text and cut.endswith("…") and note.startswith(cut[:-1]) and len(cut) > 10


def test_each_row_has_the_icon_of_what_it_is(real_font, window, home):
    window._load_file(write_model(home / "Weir.hydrosim", "Rain"))
    open_search(window)
    for row in range(window._search_box._list.count()):
        icon = window._search_box._list.item(row).icon()
        assert not icon.isNull() and isinstance(icon.pixmap(18, 18), QPixmap), row

    def drawn(kind, text):
        return row_of(window, kind, text).icon().pixmap(18, 18).toImage()

    assert drawn("element", "Rain") == drawn("add", "Add Constant") != drawn("add", "Add Pool")
    assert drawn("command", "Fit") == window._act_zoom_fit.icon().pixmap(18, 18).toImage()
    assert drawn("example", "Simple water balance") == window._act_examples.icon().pixmap(18, 18).toImage()
    assert drawn("recent", "Weir.hydrosim") == window._act_recent.icon().pixmap(18, 18).toImage()


def test_the_icon_of_an_element_does_not_depend_on_its_note(window):
    show(window, Reservoir("Lake"))
    box, (lake, *_) = window._search_box, found("lake", window._graph, [], [])
    box.open_with(lambda text: [replace(lake, note="A lake or a dam")])
    icon = row_of(window, "element", "Lake").icon().pixmap(theme.ADD_BOX_ICON, theme.ADD_BOX_ICON)
    assert icon.toImage() == catalogue.entry("Reservoir").pixmap(theme.ADD_BOX_ICON).toImage()
