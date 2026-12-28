"""How a double click leads into the details panel, and where the keyboard is after an element was added."""
import copy
import importlib
import inspect
import pkgutil
import typing

import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog

import hydrosim.gui
from hydrosim.gui.dialogs.formula_box import FormulaWindow
from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
from hydrosim.gui.dialogs.table_window import CurvePreviewDialog, TableWindow
from hydrosim.model import editing
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, LookupTable, RandomValue, Reservoir, Routing, Splitter, TimeHistoryResult,
    TimeSeries, WaterStore,
)
from tests.test_gui.conftest import (
    LEFT, add_by_click, assert_in_step, click_in, drag, element, in_dialog, item, no_dialog, place, problems_shown,
    state, text_field,
)
from tests.test_gui.test_adding import double_click, key, mouse, move, open_box, seen, selected
from tests.test_gui.test_cards import show
from tests.test_gui.test_copy_paste import inner_clipboard  # noqa: F401 (a fixture)
from tests.test_gui.test_details_panel import pages, select
from tests.test_gui.test_details_typing import steps
from tests.test_gui.test_details_values import box, editor, fill, reason, values
from tests.test_gui.test_marks import marks
from tests.test_gui.test_table_window import grid, in_table
from tests.test_gui.test_undo import results, run

ENTER, ESCAPE, DELETE = Qt.Key.Key_Return, Qt.Key.Key_Escape, Qt.Key.Key_Delete
CTRL, NONE = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier
MIDDLE, RIGHT, NO_BUTTON = Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
PRESS, DOUBLE, RELEASE = (
    QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease)


# ── Helpers ───────────────────────────────────────────────────────────────────

def basin(window):
    """A model with a card of each kind of double click, all in view."""
    show(window, Constant("Rain", 2.0, position=(0.0, 0.0)), WaterStore("Lake", 10.0, 5.0, 100.0, position=(0.0, 100.0)),
         TimeSeries("Gauge", data=[[0, 1], [1, 2]], position=(0.0, 200.0)),
         TimeHistoryResult("Chart", position=(300.0, 0.0)), Expression("Runoff", "2 * Rain", position=(300.0, 100.0)),
         LookupTable("Curve", points=[[0, 1], [1, 2]], position=(300.0, 200.0)))


def double_click_on(window, name):
    """Fails if a dialog opens."""
    with no_dialog():
        double_click(window, place(window, item(window, name)))


def set_shown(window, shown):
    if window._act_details.isChecked() != shown:
        window._act_details.trigger()
        QApplication.processEvents()        # the canvas gets its new width
    assert window._details.isVisible() == shown


def assert_name_is_ready(window, name):
    """The panel shows this element alone, and what is typed next takes the place of its name."""
    assert selected(window) == ({name}, 0) and pages(window) == ["element"]
    assert window._details.isVisible() and window._act_details.isChecked()
    line = values(window).name_box
    assert QApplication.focusWidget() is line and line.text() == line.selectedText() == name
    room = window._details._scroll.viewport()
    assert room.rect().contains(line.mapTo(room, line.rect().center()))


def canvas_has_keyboard(window):
    return QApplication.focusWidget() is window._canvas


def add_with_button(window, type_name):
    add_by_click(window, type_name)


def add_with_drop(window, type_name):
    window._canvas.element_dropped.emit(type_name, QPointF(140.0, -40.0))


def add_with_box(window, type_name):
    open_box(window, 133, -147, typed=type_name)
    key(ENTER)
    assert not window._add_box.isVisible()


WAYS = {"button": add_with_button, "drop": add_with_drop, "box": add_with_box}


# ── A double click ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["Rain", "Lake", "Chart", "Runoff", "Curve"])
@pytest.mark.parametrize("shown", [True, False])
def test_a_double_click_puts_the_keyboard_into_the_name(window, shown, name):
    basin(window)
    set_shown(window, shown)
    before = state(window)
    double_click_on(window, name)
    assert_name_is_ready(window, name)
    assert not window._add_box.isVisible() and state(window) == before
    key(Qt.Key.Key_F4)
    assert not window._details.isVisible() and canvas_has_keyboard(window)


def test_a_double_click_sets_what_is_typed_and_selects_the_card_alone(window):
    basin(window)
    select(window, ("Lake",))
    fill(box(window, "initial_storage"), "42", leave_with=None)
    with no_dialog():
        window._scene.element_double_clicked.emit(element(window, "Rain").id)
    assert element(window, "Lake").initial_storage == 42
    assert_name_is_ready(window, "Rain")
    select(window, ("Rain", "Lake", "Runoff"), links=1)
    double_click_on(window, "Rain")
    assert_name_is_ready(window, "Rain")


def test_a_double_click_with_ctrl_selects_the_card_alone(window):
    """The clicks alone would turn its selection on and off."""
    basin(window)
    select(window, ("Lake",))
    viewport, at = window._canvas.viewport(), place(window, item(window, "Rain"))
    with no_dialog():
        QTest.mouseClick(viewport, LEFT, CTRL, at)
        QTest.mouseDClick(viewport, LEFT, CTRL, at)
        QTest.mouseRelease(viewport, LEFT, CTRL, at)
    assert_name_is_ready(window, "Rain")


def test_a_double_click_shows_the_name_again(window):
    """Also in a panel that was scrolled down, with a value that is refused, which stays there."""
    window.resize(1024, 700)
    window._act_toggle_log.trigger()        # the log leaves less room than the values need
    show(window, Reservoir("Dam", bathymetry=[[0, 0], [1, 5]]))
    double_click_on(window, "Dam")
    fill(editor(window, "initial_volume"), "-5")
    assert reason(window, "initial_volume")
    bar = window._details._scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    assert bar.value() > 0
    double_click_on(window, "Dam")
    assert_name_is_ready(window, "Dam")
    assert editor(window, "initial_volume").text() == "-5" and reason(window, "initial_volume")


def test_the_card_lets_go_after_a_double_click(window, qtbot):
    """The hand can move before it lets the button go: the keyboard is in the panel by then."""
    basin(window)
    before = state(window)
    viewport, at = window._canvas.viewport(), place(window, item(window, "Rain"))
    with no_dialog():
        QTest.mouseClick(viewport, LEFT, pos=at)
        QTest.mouseDClick(viewport, LEFT, pos=at)
    assert window._scene.mouseGrabberItem() is None
    move(window, at + (at - place(window, item(window, "Lake"))))
    QTest.mouseRelease(viewport, LEFT, pos=at)
    assert state(window) == before
    assert_name_is_ready(window, "Rain")
    drag(window, qtbot, item(window, "Rain"), 40)
    assert element(window, "Rain").position != (0.0, 0.0)
    assert_in_step(window)


@pytest.mark.parametrize("shown", [True, False])
def test_a_double_click_on_a_time_series_opens_its_table(window, shown):
    basin(window)
    set_shown(window, shown)
    seen_there = []

    def look(dialog):
        assert isinstance(dialog, TableWindow)
        seen_there.append(dialog.windowTitle())
        assert window._details.isVisible() and window._act_details.isChecked()
        assert selected(window) == ({"Gauge"}, 0) and values(window).name_box.text() == "Gauge"

    in_dialog(lambda: double_click(window, place(window, item(window, "Gauge"))), look)
    assert seen_there == ["Gauge — Data"]
    assert editor(window, "data").button.hasFocus() and window._scene.mouseGrabberItem() is None


def chart_with_results(window, qtbot):
    basin(window)
    editing.link(window._graph, element(window, "Rain").id, "value", element(window, "Chart").id, "series_1")
    window._after_edit()
    run(window, qtbot)


@pytest.mark.parametrize("shown", [True, False])
def test_a_chart_with_results(window, qtbot, shown):
    chart_with_results(window, qtbot)
    set_shown(window, shown)
    double_click_on(window, "Chart")
    dashboard = window._result_mgr._dashboard
    assert dashboard.isVisible() and dashboard._current_tab()._result_element is element(window, "Chart")
    assert window._details.isVisible() == shown and selected(window) == ({"Chart"}, 0)
    dashboard.close()
    window.activateWindow()
    QApplication.processEvents()
    assert canvas_has_keyboard(window)

    set_shown(window, True)
    count = steps(window)
    fill(box(window, "title"), "Rain of the year")
    assert element(window, "Chart").title == "Rain of the year" and steps(window) == count + 1
    assert results(window) == "current" and window._act_clear.isEnabled()
    window._act_clear.trigger()
    double_click_on(window, "Chart")
    assert_name_is_ready(window, "Chart")


# ── A new element ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("way", WAYS)
def test_a_new_element_has_its_name_ready(window, way):
    basin(window)
    count = steps(window)
    WAYS[way](window, "Pool")
    assert_name_is_ready(window, "Pool_1")
    assert steps(window) == count + 1
    QTest.keyClicks(QApplication.focusWidget(), "Town")
    key(ENTER)
    assert element(window, "Town") is not None and element(window, "Pool_1") is None and steps(window) == count + 2
    assert_in_step(window)
    window._act_undo.trigger()
    assert element(window, "Pool_1") is not None and element(window, "Town") is None
    window._act_undo.trigger()
    assert element(window, "Pool_1") is None and steps(window) == count


@pytest.mark.parametrize("way", WAYS)
def test_a_new_element_with_the_panel_hidden(window, way):
    """It stays hidden, and Delete removes the element at once."""
    basin(window)
    set_shown(window, False)
    WAYS[way](window, "Pool")
    assert not window._details.isVisible() and not window._act_details.isChecked()
    assert selected(window) == ({"Pool_1"}, 0) and canvas_has_keyboard(window)
    key(DELETE)
    assert element(window, "Pool_1") is None and window._graph.element_count == 6


@pytest.mark.parametrize("type_name", ELEMENT_TYPES)
def test_each_kind_has_its_name_ready(window, type_name):
    new = add_by_click(window, type_name)
    assert_name_is_ready(window, new.name)


@pytest.mark.parametrize("way", WAYS)
def test_escape_in_the_new_name_leads_to_the_canvas(window, way):
    basin(window)
    WAYS[way](window, "Pool")
    assert_name_is_ready(window, "Pool_1")
    count = steps(window)
    QTest.keyClicks(QApplication.focusWidget(), "Tow")
    key(ESCAPE)
    assert canvas_has_keyboard(window) and values(window).name_box.text() == "Pool_1" and steps(window) == count
    key(DELETE)
    assert element(window, "Pool_1") is None


@pytest.mark.parametrize("way", WAYS)
def test_ctrl_z_in_the_new_name_takes_the_element_away(window, way):
    basin(window)
    before, count = state(window), steps(window)
    WAYS[way](window, "Pool")
    assert_name_is_ready(window, "Pool_1")
    key(Qt.Key.Key_Z, CTRL)
    assert state(window) == before and steps(window) == count
    assert pages(window) == ["model"] and canvas_has_keyboard(window)
    key(Qt.Key.Key_Y, CTRL)
    assert element(window, "Pool_1") is not None and canvas_has_keyboard(window)


def test_a_taken_name_for_a_new_element(window):
    basin(window)
    add_by_click(window, "Pool")
    QTest.keyClicks(QApplication.focusWidget(), "lake")
    key(ENTER)
    assert "already" in reason(window, "name") and element(window, "Pool_1") is not None
    assert values(window).name_box.text() == "lake" and values(window).name_box.hasFocus()


def test_the_name_is_ready_from_wherever_the_keyboard_was(window):
    basin(window)
    text_field(window)
    add_by_click(window, "Pool")
    assert_name_is_ready(window, "Pool_1")
    add_by_click(window, "Pool")        # from the name of the one before
    assert_name_is_ready(window, "Pool_2")
    assert element(window, "Pool_1") is not None


def test_paste_leaves_the_keyboard_on_the_canvas(window, inner_clipboard):  # noqa: F811
    """And so do undo and redo."""
    basin(window)
    select(window, ("Lake",))
    window._canvas.setFocus()
    key(Qt.Key.Key_C, CTRL)
    key(Qt.Key.Key_V, CTRL)
    copy, = selected(window)[0]
    assert copy != "Lake" and pages(window) == ["element"] and values(window).name_box.text() == copy
    for which in (None, Qt.Key.Key_Z, Qt.Key.Key_Y):
        if which is not None:
            key(which, CTRL)
        assert canvas_has_keyboard(window)
    select(window, (copy,))
    key(DELETE)
    assert element(window, copy) is None


# ── The other buttons of the mouse ────────────────────────────────────────────

@pytest.mark.parametrize("name", ["Rain", "Gauge", "Chart"])
@pytest.mark.parametrize("shown", [True, False])
def test_a_middle_double_click_opens_nothing(window, qtbot, name, shown):
    chart_with_results(window, qtbot)
    set_shown(window, shown)
    select(window, ("Lake",))
    window._canvas.setFocus()
    before, view = state(window), seen(window)
    viewport, at = window._canvas.viewport(), place(window, item(window, name))
    with no_dialog():
        for kind in (PRESS, RELEASE, DOUBLE, RELEASE):
            mouse(window, kind, at, MIDDLE, NO_BUTTON if kind == RELEASE else MIDDLE)
    assert selected(window) == ({"Lake"}, 0) and window._details.isVisible() == shown
    assert state(window) == before and seen(window) == view and canvas_has_keyboard(window)
    assert not (window._result_mgr._dashboard and window._result_mgr._dashboard.isVisible())
    assert viewport.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_the_second_middle_press_moves_the_view_too(window):
    basin(window)
    at, corner = place(window, item(window, "Rain")), seen(window).topLeft()
    with no_dialog():
        for kind in (PRESS, RELEASE, DOUBLE):
            mouse(window, kind, at, MIDDLE, NO_BUTTON if kind == RELEASE else MIDDLE)
    move(window, at + (at - place(window, item(window, "Rain"), 60, 10)), buttons=MIDDLE)
    moved = corner - seen(window).topLeft()
    assert (moved.x(), moved.y()) == pytest.approx((20, 10), abs=1)
    mouse(window, RELEASE, at, MIDDLE, NO_BUTTON)


def test_a_right_double_click_opens_nothing(window):
    basin(window)
    viewport, at = window._canvas.viewport(), place(window, item(window, "Gauge"))
    with no_dialog():
        QTest.mouseClick(viewport, RIGHT, pos=at)
        QTest.mouseDClick(viewport, RIGHT, pos=at)
        QTest.mouseRelease(viewport, RIGHT, pos=at)
    assert selected(window) == (set(), 0) and pages(window) == ["model"]


# ── A choice and what it brings ───────────────────────────────────────────────

@pytest.mark.parametrize("of, choice, table, problem", [
    (RandomValue("New"), ("distribution", "Table of values"), "values", "Values must have at least one row"),
    (Routing("New"), ("method", "Unit hydrograph"), "shares", "Shares must have at least one row"),
], ids=["RandomValue", "Routing"])
def test_a_table_behind_a_choice_can_be_reached(window, of, choice, table, problem):
    """The choice is a step, with the mark of a new Splitter. The table that puts it right is another one."""
    show(window, Constant("Rain"), copy.deepcopy(of), Splitter("Parts"), TimeHistoryResult("Chart"))
    new, parts, rain = (element(window, name) for name in ("New", "Parts", "Rain"))
    for reader in (new, parts):         # without a link they would only have a note
        if "inflow" in reader.input_ports:
            editing.link(window._graph, rain.id, "value", reader.id, "inflow")
    editing.link(window._graph, new.id, next(iter(new.output_ports)), element(window, "Chart").id, "series_1")
    window._after_edit()
    select(window, ("New",))
    before, count = state(window), steps(window)
    window._check()
    assert list(marks(window)) == ["Parts"]
    problems_before = problems_shown(window)
    key, label = choice
    assert not editor(window, table).isVisible()
    editor(window, key).setCurrentIndex(editor(window, key).findText(label))
    assert steps(window) == count + 1 and reason(window, key) == "" and editor(window, table).button.isVisible()
    assert [error.message for error in element(window, "New").validate()] == [f"'New': {problem}"]
    window._check()
    assert marks(window)["New"] == marks(window)["Parts"] and problems_shown(window) != problems_before
    assert_in_step(window)

    def add_a_row(dialog):
        click_in(dialog, "Add row")
        for column in range(grid(dialog).columnCount()):
            grid(dialog).item(0, column).setText("1")
        click_in(dialog, "OK")

    in_table(window, add_a_row, key=table)
    assert steps(window) == count + 2 and element(window, "New").validate() == []
    window._check()
    assert list(marks(window)) == ["Parts"] and problems_shown(window) == problems_before
    assert_in_step(window)
    window._act_undo.trigger()
    window._act_undo.trigger()
    assert state(window) == before and not editor(window, table).isVisible()


def test_a_wrong_value_behind_a_choice_can_be_put_right(window):
    """It comes from a file that was changed by hand."""
    show(window, RandomValue("Fails", chance=5))
    select(window, ("Fails",))
    distribution = editor(window, "distribution")
    distribution.setCurrentIndex(distribution.findText("Yes or no"))
    of = element(window, "Fails")
    assert of.distribution == "yes_no" and of.chance == 5 and box(window, "chance").text() == "5"
    fill(box(window, "chance"), "2")
    assert reason(window, "chance") == "Chance of yes must be from 0 to 1" and of.chance == 5
    fill(box(window, "chance"), "0.2")
    assert of.chance == 0.2 and of.validate() == [] and reason(window, "chance") == ""
    assert_in_step(window)


# ── No dialogs ────────────────────────────────────────────────────────────────

def test_no_element_has_a_dialog():
    """The windows for a table, a formula and the curves of a reservoir are no dialog of an element."""
    allowed = {SimulationSettingsDialog, TableWindow, FormulaWindow, CurvePreviewDialog}
    found = set()
    for part in pkgutil.walk_packages(hydrosim.gui.__path__, "hydrosim.gui."):
        module = importlib.import_module(part.name)
        found |= {one for one in vars(module).values()
                  if inspect.isclass(one) and issubclass(one, QDialog) and one.__module__.startswith("hydrosim.")}
    with_an_element = {
        one for one in found
        if any("element" in f"{name} {given.annotation}".lower()
               for name, given in inspect.signature(one).parameters.items())}
    assert {TableWindow, FormulaWindow} <= with_an_element <= allowed
    entry = importlib.import_module("hydrosim.gui.catalogue").Entry
    assert "dialog" not in typing.get_type_hints(entry)
