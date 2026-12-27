"""The panel at the right of the canvas: where it stands, and what it shows without one element."""
import json
from datetime import date

import pytest
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel

from hydrosim.gui.details_panel import DetailsPanel
from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
from hydrosim.gui.main_window import MainWindow
from hydrosim.gui.styles import theme
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant, Expression, WaterStore
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import (
    LEFT, _close_without_question, element, in_dialog, item, open_example, press, run_state, step_shown,
)
from tests.test_gui.test_cards import show
from tests.test_gui.test_undo import HAWKESBURY, change_settings, run

ENTER = Qt.Key.Key_Return
MOST_OF_A_CARD = "A" * 60


@pytest.fixture
def next_window(qtbot):
    """Open further windows with the same home folder, as after another start of the app."""
    opened = []

    def make() -> MainWindow:
        opened.append(MainWindow())
        opened[-1].show()
        qtbot.waitExposed(opened[-1])
        return opened[-1]

    yield make
    for one in opened:
        _close_without_question(one)


@pytest.fixture
def small(real_font, window):
    window.resize(theme.APP_MIN_WIDTH, theme.APP_MIN_HEIGHT)
    QApplication.processEvents()
    assert window.width() == 1024
    return window


def rect_in(window, widget) -> QRect:
    return QRect(widget.mapTo(window, QPoint()), widget.size())


def drag_edge(window, to: int) -> None:
    """Drag the left edge of the panel to this distance from the right edge of the window, with the mouse."""
    handle = window._middle.handle(1)

    def point(x):
        return handle.mapFrom(window, QPoint(x, 300))

    QTest.mousePress(handle, LEFT, pos=QPoint(0, 300))      # it begins a little beside the edge
    QTest.mouseMove(handle, point(window.width() - to))
    QTest.mouseRelease(handle, LEFT, pos=point(window.width() - to))
    QApplication.processEvents()


def f4(window, qtbot):
    press(window, qtbot, Qt.Key.Key_F4)
    QApplication.processEvents()


def describe(window, text, leave_with=ENTER):
    """Type a description in place of the present one."""
    box = window._details._description
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, text)
    if leave_with is not None:
        QTest.keyClick(box, leave_with)


def select(window, names, links=0):
    window._scene.clearSelection()
    for name in names:
        item(window, name).setSelected(True)
    for link in list(window._scene.connection_items.values())[:links]:
        link.setSelected(True)


def pages(window) -> list[str]:
    """Which of its three pages the panel shows."""
    details = window._details
    return [name for name in ("model", "element", "selection") if getattr(details, f"_{name}_page").isVisible()]


def three_and_two(window):
    show(window, Constant("Rain"), Constant("Area"), Expression("Runoff", "Rain * Area"))
    assert len(window._graph.connections) == 2


# ── Where it stands ───────────────────────────────────────────────────────────

def test_the_panel_is_280_wide_and_goes_from_260_to_420(real_font, window):
    canvas, details = window._canvas, window._details
    assert isinstance(details, DetailsPanel) and details.isVisible() and details.width() == 280
    assert canvas.width() == window.width() - 280
    place = rect_in(window, details)
    assert place.right() == window.rect().right()
    assert place.top() == rect_in(window, window._ribbon).bottom() + 1 == rect_in(window, canvas).top()
    assert place.bottom() == rect_in(window, window._bottom_line).top() - 1
    for whole in (window._ribbon, window._bottom_line):
        assert whole.width() == window.width()

    for to, width in ((350, 350), (900, 420), (420, 420), (30, 260), (0, 260), (300, 300)):
        drag_edge(window, to)
        assert (details.width(), canvas.width()) == (width, window.width() - width)
    for width in (1024, 1700, 1280):        # a wider window gives its room to the canvas
        window.resize(width, 768)
        QApplication.processEvents()
        assert (details.width(), canvas.width()) == (300, width - 300)


def test_f4_hides_it_and_the_canvas_gets_its_room(window, qtbot):
    details, command = window._details, window._act_details
    assert command.isCheckable() and command.isChecked()
    assert command.toolTip() == "Details (F4)\nShow or hide the values of what is selected"
    drag_edge(window, 333)
    f4(window, qtbot)
    assert not details.isVisible() and not command.isChecked() and window._canvas.width() == window.width()
    window.resize(1500, 800)
    QApplication.processEvents()
    assert window._canvas.width() == 1500
    f4(window, qtbot)
    assert details.isVisible() and command.isChecked()
    assert (details.width(), window._canvas.width()) == (333, 1500 - 333)


def test_f4_in_the_panel_gives_the_keyboard_to_the_canvas(window):
    details = window._details
    details._description.setFocus()
    assert details._description.hasFocus()
    QTest.keyClick(details._description, Qt.Key.Key_F4)
    assert not details.isVisible() and window._canvas.hasFocus()


def test_shown_and_width_are_remembered(window, next_window):
    drag_edge(window, 377)
    second = next_window()
    assert second._details.isVisible() and second._details.width() == 377
    second._act_details.trigger()
    third = next_window()
    assert not third._details.isVisible() and not third._act_details.isChecked()
    assert third._canvas.width() == third.width()
    third._act_details.trigger()
    QApplication.processEvents()
    assert third._details.width() == 377 and third._ribbon.row_shown
    fourth = next_window()
    assert fourth._details.isVisible() and fourth._details.width() == 377


@pytest.mark.parametrize("stored, width", [
    (100, 260), (5000, 420), ("wide", 280), (None, 280), (True, 280), (300.5, 280)])
def test_a_width_in_the_preferences_that_cannot_be(next_window, home, stored, width):
    file = home / ".hydrosim" / "preferences.json"
    file.parent.mkdir()
    file.write_text(json.dumps({"details_width": stored}), encoding="utf-8")
    assert next_window()._details.width() == width


def test_the_canvas_keeps_744_px_at_1024(small):
    window, canvas = small, rect_in(small, small._canvas)
    assert canvas.width() == 744 and window._details.width() == 280
    window._act_check.trigger()
    assert window._problem_list.isVisible() and canvas.contains(rect_in(window, window._problem_list))

    viewport = window._canvas.viewport()
    for corner in ("topLeft", "topRight", "bottomLeft", "bottomRight"):
        at = getattr(viewport.rect().adjusted(2, 2, -2, -2), corner)()
        window._on_empty_double_clicked(window._canvas.mapToScene(at))
        assert window._add_box.isVisible() and canvas.contains(rect_in(window, window._add_box))
        window._add_box.close_box()
        window._pointer_message.show_at(viewport.mapToGlobal(at), "This link would make a circle. " * 4)
        assert window._pointer_message.isVisible() and canvas.contains(rect_in(window, window._pointer_message))


def test_what_lies_over_the_canvas_follows_it(small):
    window = small
    window._act_check.trigger()
    viewport = window._canvas.viewport()
    window._on_empty_double_clicked(window._canvas.mapToScene(viewport.rect().bottomRight() - QPoint(2, 2)))
    window._middle.setSizes([604, 420])
    QApplication.processEvents()
    canvas = rect_in(window, window._canvas)
    assert canvas.width() == 604
    assert canvas.contains(rect_in(window, window._add_box)) and canvas.contains(rect_in(window, window._problem_list))
    window._add_box.close_box()
    window._ribbon.set_row_shown(False)
    QApplication.processEvents()
    canvas, listed = rect_in(window, window._canvas), rect_in(window, window._problem_list)
    assert canvas.bottom() - listed.bottom() == 8 == listed.left()


# ── Nothing selected ──────────────────────────────────────────────────────────

def test_nothing_selected_shows_the_model(window, qtbot):
    details = window._details
    open_example(window, HAWKESBURY)
    assert pages(window) == ["model"]
    assert details._name.text() == window._bottom_line._name.text() == HAWKESBURY
    assert details._step.text() == step_shown(window) == "Daily, 365 steps"

    shown = []
    in_dialog(lambda: QTest.mouseClick(details._settings, LEFT), shown.append)
    assert isinstance(shown[0], SimulationSettingsDialog)
    before = details._period.text(), details._step.text()
    change_settings(window, 50)
    after = details._period.text(), details._step.text()
    assert after == ("Day 0 to day 50" if window._sim_settings.time_mode == "elapsed" else after[0], "Daily, 50 steps")
    assert after[0] != before[0]
    press(window, qtbot, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert (details._period.text(), details._step.text()) == before
    press(window, qtbot, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert (details._period.text(), details._step.text()) == after
    window._saved_state = window._history.current
    window._act_new.trigger()
    assert details._name.text() == window._bottom_line._name.text() == "Untitled"
    assert details._period.text() == "Day 0 to day 365"


@pytest.mark.parametrize("settings, text", [
    ((0.0, 365.0, 1.0, "elapsed", None), "Day 0 to day 365"),
    ((2.5, 10.25, 0.25, "elapsed", None), "Day 2.5 to day 10.25"),
    ((0.0, 365.0, 1.0, "calendar", date(2020, 7, 1)), "1 July 2020 to 1 July 2021"),
    ((0.0, 1.5, 0.25, "calendar", date(2020, 1, 31)), "31 January 2020 to 1 February 2020, 12:00"),
    ((0.0, 0.3333, 1 / 24, "calendar", date(2020, 1, 31)), "31 January 2020 to 31 January 2020, 08:00"),
    ((0.0, 9.0, 1.0, "calendar", None), "Day 0 to day 9"),
    ((0.0, 1e6, 1.0, "calendar", date(7999, 1, 1)), "Day 0 to day 1000000"),     # there is no such date
])
def test_the_run_period(window, settings, text):
    window._sim_settings = SimulationSettings(*settings)
    window._after_edit()
    assert window._details._period.text() == text


def test_save_as_changes_the_name(window, boxes, tmp_path):
    boxes.replies = [str(tmp_path / "The new dam.hydrosim")]
    window._act_save_as.trigger()
    assert window._details._name.text() == "The new dam"


def test_a_description_of_the_model_is_one_undo_step(window, qtbot, boxes, tmp_path):
    details = window._details
    path = open_example(window, HAWKESBURY)
    first = details._description.toPlainText()
    run(window, qtbot)
    assert not window._modified and run_state(window).startswith("Finished")

    describe(window, "The catchment above the bridge")
    assert details._description.toPlainText() == "The catchment above the bridge"      # and no new line
    assert window._modified and window.windowTitle().endswith("*")
    assert run_state(window).startswith("Finished")
    describe(window, "The catchment above the bridge")      # the same again is no step
    window._act_undo.trigger()
    assert details._description.toPlainText() == first and not window._modified
    window._act_redo.trigger()
    assert details._description.toPlainText() == "The catchment above the bridge" and window._modified

    window._act_save.trigger()
    assert not window._modified
    assert ModelSerialiser.load(path)[2]["description"] == "The catchment above the bridge"
    window._act_new.trigger()
    assert details._description.toPlainText() == ""
    boxes.replies = [str(path)]
    window._act_open.trigger()
    assert details._description.toPlainText() == "The catchment above the bridge"
    assert not window._modified and not window._act_undo.isEnabled()


def test_leaving_the_box_sets_the_description(window):
    describe(window, "Two dams", leave_with=Qt.Key.Key_Tab)
    assert window._description == "Two dams" and not window._details._description.hasFocus()
    describe(window, "Three dams", leave_with=None)
    assert window._description == "Two dams"
    window._canvas.setFocus()
    assert window._description == "Three dams"
    window._act_undo.trigger()
    assert window._description == window._details._description.toPlainText() == "Two dams"


def test_typed_text_stays_through_an_edit_and_is_a_step_of_its_own(window):
    """The new element is selected, so the box goes away, and that sets the text."""
    describe(window, "Two dams", leave_with=None)
    window._on_add_requested("Constant")
    assert pages(window) == ["element"] and window._description == "Two dams"
    window._act_undo.trigger()
    assert window._description == "" and window._graph.element_count == 1
    window._act_undo.trigger()
    assert window._graph.element_count == 0


def test_ctrl_z_in_the_box(window):
    """It takes back what is typed. When nothing is, it is the Undo of the window."""
    box, ctrl = window._details._description, Qt.KeyboardModifier.ControlModifier
    describe(window, "Two dams")
    QTest.keyClicks(box, "!")
    QTest.keyClick(box, Qt.Key.Key_Z, ctrl)
    assert box.toPlainText() == window._description == "Two dams"
    QTest.keyClick(box, Qt.Key.Key_Z, ctrl)
    assert box.toPlainText() == window._description == ""


@pytest.mark.parametrize("key, modifiers", [
    (Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier),
    (Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier),
])
def test_redo_in_the_box(window, key, modifiers):
    """It brings back what was typed. When there is nothing to bring back, it is the Redo of the window."""
    box, ctrl = window._details._description, Qt.KeyboardModifier.ControlModifier
    describe(window, "Two dams")
    QTest.keyClick(box, Qt.Key.Key_Z, ctrl)
    assert box.toPlainText() == window._description == ""
    QTest.keyClick(box, key, modifiers)
    assert box.toPlainText() == window._description == "Two dams"

    state = window._history.current
    QTest.keyClick(box, Qt.Key.Key_End, ctrl)
    QTest.keyClicks(box, "!")
    QTest.keyClick(box, Qt.Key.Key_Z, ctrl)
    assert box.toPlainText() == "Two dams"
    QTest.keyClick(box, key, modifiers)
    assert box.toPlainText() == "Two dams!" and window._description == "Two dams"
    assert window._history.current == state and not window._history.can_redo


def test_a_description_with_several_lines_stays_as_it_is(window, home):
    path = open_example(window, HAWKESBURY)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["metadata"]["description"] = "One\r\ntwo\u00a0m\n\nthree"
    path.write_text(json.dumps(data), encoding="utf-8")
    window._load_file(path)
    box = window._details._description
    assert box.toPlainText().split("\n")[0] == "One"
    box.setFocus()
    QTest.keyClick(box, ENTER)
    window._canvas.setFocus()
    assert not window._modified
    window._act_save.trigger()
    assert ModelSerialiser.load(path)[2]["description"] == "One\r\ntwo\u00a0m\n\nthree"


def test_a_description_that_is_no_text(window):
    path = open_example(window, HAWKESBURY)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["metadata"]["description"] = 5
    path.write_text(json.dumps(data), encoding="utf-8")
    window._load_file(path)
    assert window._details._description.toPlainText() == ""


def test_the_description_is_in_the_automatic_backup(window, boxes):
    """Of a model that has no file, and of one that has."""
    window._on_add_requested("Constant")
    window._scene.clearSelection()
    describe(window, "Not saved yet")
    for _ in range(2):      # a backup of what was restored from one keeps it as well
        assert window._autosave()
        window._load_file(window._autosave_file)
        assert window._details._description.toPlainText() == "Not saved yet"
        assert window._model_path is None and window._metadata == {}
        window._saved_state = None
    open_example(window, HAWKESBURY)
    describe(window, "Changed")
    assert window._autosave()
    window._load_file(window._autosave_file)
    assert window._details._description.toPlainText() == "Changed"


def test_no_scroll_bar_stays_at_a_text_that_fits(window, real_font):
    """The bar makes the lines shorter: once it was there, it could need itself."""
    box = window._details._description
    for n in range(1, 60):
        for text in ("", "word " * n):
            window._on_description_edited(text)
            for _ in range(2):      # at once, and when all is laid out
                assert box.verticalScrollBar().isVisible() == (box._lines(box.width()) > 4), (n, text)
                QApplication.processEvents()


def test_the_box_is_as_high_as_its_text_up_to_four_lines(real_font, window):
    box, heights = window._details._description, []
    for text in ("", "one", "one\ntwo", "one\ntwo\nthree\nfour", "one\ntwo\nthree\nfour\nfive", "word " * 200):
        box.setPlainText(text)
        QApplication.processEvents()
        heights.append(box.height())
        assert (box.verticalScrollBar().maximum() > 0) == (text.count("\n") > 3 or len(text) > 100), text
        assert box.horizontalScrollBar().maximum() == 0
        page = window._details._model_page      # which leaves no gap around the box
        assert page.height() == page.layout().totalHeightForWidth(page.width())
    assert heights[0] == heights[1] < heights[2] < heights[3] == heights[4] == heights[5]
    box.setPlainText("A sentence that needs two lines in a narrow panel")
    QApplication.processEvents()
    narrow = box.height()
    drag_edge(window, 420)
    assert heights[0] <= box.height() <= narrow and box.verticalScrollBar().maximum() == 0


# ── Several, and links ────────────────────────────────────────────────────────

def test_a_selection_says_how_many(window, qtbot):
    three_and_two(window)
    details = window._details
    for names, links, text in (
            (("Rain", "Area", "Runoff"), 0, "3 elements selected"),
            ((), 1, "1 link selected"),
            ((), 2, "2 links selected"),
            (("Rain",), 1, "1 element and 1 link selected"),
            (("Rain", "Area", "Runoff"), 2, "3 elements and 2 links selected")):
        select(window, names, links)
        assert pages(window) == ["selection"] and details._how_many.text() == text
        assert details._copy.isVisible() and details._copy.isEnabled() == bool(names)
        assert details._delete.isVisible() and details._delete.isEnabled()
    select(window, (), 1)
    assert "Select an element first" in details._copy.toolTip()

    select(window, ("Rain", "Area"))
    QTest.mouseClick(details._copy, LEFT)
    assert window._act_paste.isEnabled() and window._graph.element_count == 3
    QTest.mouseClick(details._delete, LEFT)
    assert list(window._graph.elements.values()) == [element(window, "Runoff")]
    assert pages(window) == ["model"]
    window._act_undo.trigger()
    assert window._graph.element_count == 3 and len(window._graph.connections) == 2


def test_delete_with_the_keyboard_gives_it_to_the_canvas(window):
    """A second press must not reach a button of the next page."""
    three_and_two(window)
    select(window, ("Rain", "Area"))
    button = window._details._delete
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    assert window._graph.element_count == 1 and window._canvas.hasFocus()


# ── One element ───────────────────────────────────────────────────────────────

def test_one_element_shows_its_name_and_kind(real_font, window):
    show(window, WaterStore("Lake"), Constant(MOST_OF_A_CARD))
    details = window._details
    select(window, ("Lake",))
    assert pages(window) == ["element"]
    assert (details._element_name.text(), details._kind.text()) == ("Lake", "Water Store")
    assert details._element_name.shown() == "Lake"
    tile = details._tile.grab().toImage()
    middle = tile.width() // 2
    assert tile.pixelColor(middle, 2).name() == theme.DIALOG_ICON_BG["stock"].lower()
    assert theme.CAT_STOCK.lower() in {tile.pixelColor(x, middle).name() for x in range(tile.width())}

    select(window, (MOST_OF_A_CARD,))
    name = details._element_name
    assert details._kind.text() == "Constant"
    assert name.shown().endswith("…") and name.shown().startswith("AAA") and name.toolTip() == MOST_OF_A_CARD
    assert details.width() == 280 and rect_in(details, name).right() < details.width()
    element(window, MOST_OF_A_CARD).name = "Rain"
    window._after_edit()
    assert name.shown() == "Rain"


def test_an_undo_that_takes_the_shown_element_away(window):
    window._on_add_requested("Constant")
    assert pages(window) == ["element"]
    window._act_undo.trigger()
    assert pages(window) == ["model"]


def test_the_words_are_for_an_engineer_and_can_be_read(real_font, window):
    three_and_two(window)
    seen = set()
    for names in ((), ("Rain",), ("Rain", "Area")):
        select(window, names)
        for label in window._details.findChildren(QLabel):
            if label.isVisible() and label.text():
                assert label.fontInfo().pixelSize() >= 11, label.text()
                seen.add(label.text())
    assert {"Description", "Run period", "Time step", "Constant"} <= seen
    assert words_of_a_programmer(" ".join(seen)) == []


# ── The run settings ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("settings", [
    (0.0, 365.0, 1.0, "elapsed", None),
    (0.0, 365.0, 1.0, "calendar", date(2020, 1, 1)),
    (0.0, 365.0, 7.0, "elapsed", None),             # "up to day 364"
    (0.0, 365.0, 0.001, "elapsed", None),           # a warning
    (5.0, 5.0, 1.0, "elapsed", None),               # another one
])
def test_no_note_of_the_run_settings_is_cut_off(real_font, qtbot, settings):
    dialog = SimulationSettingsDialog(SimulationSettings(*settings))
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    usual, smallest = dialog.size(), dialog.minimumSize()
    assert smallest.height() > 0
    for size in (usual, smallest.expandedTo(dialog.minimumSizeHint()), smallest):
        dialog.resize(size)
        QApplication.processEvents()
        for note in dialog.findChildren(QLabel):
            if note.isVisible():
                needed = note.heightForWidth(note.width()) if note.wordWrap() else note.sizeHint().height()
                assert note.height() >= needed, (note.text(), size)
                assert note.wordWrap() or note.width() >= note.sizeHint().width(), (note.text(), size)
