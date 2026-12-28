"""
Adding elements without a dialog, also with the box that a double click on the empty canvas opens;
selecting with a box, moving on the grid, and how much of a model is shown when it is opened.
"""
import json

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QMouseEvent, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from hydrosim.gui import catalogue
from hydrosim.gui.canvas.element_item import card_size
from hydrosim.gui.main_window import MainWindow
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.base import PortType
from hydrosim.model.elements import ELEMENT_TYPES, Constant, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    LEFT, _close_without_question, add_by_click, assert_in_step, drag, element, in_dialog, item, no_dialog,
    open_example, place, press, state, text_contrast, text_field,
)
from tests.test_gui.test_undo import CTRL, HAWKESBURY, redo, undo, view_place

ALT, NONE, MIDDLE = Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.NoModifier, Qt.MouseButton.MiddleButton
LABELS = [entry.label for entry in catalogue.ENTRIES]


def show(window, *elements, links=()):
    """Open a model with these elements and these links, each as (source, output, target, input)."""
    graph = ModelGraph()
    for new in elements:
        editing.add(graph, new)
    ids = {new.name: new.id for new in elements}
    for source, output, target, into in links:
        editing.link(graph, ids[source], output, ids[target], into)
    window._start_model(graph, window._default_settings(), saved=True)


def rain_and_tank(window):
    """Two cards at 100 %, with a link from one to the other and room around them."""
    show(window, Constant("Rain", position=(0.0, 0.0)), WaterStore("Tank", position=(300.0, 0.0)),
         links=[("Rain", "value", "Tank", "inflow")])


def in_view(window, x, y):
    """Where a place of the canvas is in the view."""
    return window._canvas.mapFromScene(QPointF(x, y))


def double_click(window, at):
    """All that a mouse does: QTest leaves the button down after the second press."""
    viewport = window._canvas.viewport()
    QTest.mouseClick(viewport, LEFT, pos=at)
    QTest.mouseDClick(viewport, LEFT, pos=at)
    QTest.mouseRelease(viewport, LEFT, pos=at)


def open_box(window, x=133.0, y=-47.0, typed=""):
    double_click(window, in_view(window, x, y))
    assert window._add_box.isVisible()
    QTest.keyClicks(QApplication.focusWidget(), typed)
    return window._add_box


def listed(window):
    """The labels in the list of the box."""
    rows = window._add_box._list
    return [rows.item(n).text() for n in range(rows.count())]


def key(which, modifier=NONE):
    """A key for whatever has the keyboard."""
    QTest.keyClick(QApplication.focusWidget(), which, modifier)


def selected(window):
    """The names of the selected cards, and how many links are selected."""
    chosen = window._scene.selectedItems()
    names  = {shown.element.name for shown in chosen if shown in window._scene.element_items.values()}
    return names, len(chosen) - len(names)


def draw_box(window, start, end, modifier=NONE):
    """Drag with the left button from one place of the canvas to another."""
    viewport, start, end = window._canvas.viewport(), in_view(window, *start), in_view(window, *end)
    QTest.mousePress(viewport, LEFT, modifier, start)
    move(window, start + (end - start) / 2, modifier)
    move(window, end, modifier)
    QTest.mouseRelease(viewport, LEFT, modifier, end)


def move(window, to, modifier=NONE, buttons=LEFT):
    """Move the mouse with a button and a key held, which QTest cannot do."""
    mouse(window, QEvent.Type.MouseMove, to, Qt.MouseButton.NoButton, buttons, modifier)


def mouse(window, kind, at, button, buttons, modifier=NONE):
    """What a real mouse sends. QTest never says that a second button is down."""
    viewport = window._canvas.viewport()
    QApplication.sendEvent(viewport, QMouseEvent(
        kind, QPointF(at), QPointF(viewport.mapToGlobal(at)), button, buttons, modifier))


def turn_wheel(widget, at, steps=-1):
    """Turn the wheel over a place of a widget, by default towards the user."""
    QApplication.sendEvent(widget, QWheelEvent(
        QPointF(at), QPointF(widget.mapToGlobal(at)), QPoint(), QPoint(0, 120 * steps), Qt.MouseButton.NoButton, NONE,
        Qt.ScrollPhase.NoScrollPhase, False))


def drag_with(window, card, by, modifier):
    viewport, start = window._canvas.viewport(), place(window, card)
    QTest.mousePress(viewport, LEFT, NONE, start)
    move(window, start + by / 2, modifier)
    move(window, start + by, modifier)
    QTest.mouseRelease(viewport, LEFT, NONE, start + by)


def seen(window):
    canvas = window._canvas
    return canvas.mapToScene(canvas.viewport().rect()).boundingRect()


def zoom_told(window):
    return window._bottom_line._zoom.text()


def assert_zooms_agree(window):
    zoom = window._canvas.transform().m11()
    assert window._canvas._zoom == zoom == window._canvas.transform().m22()
    assert zoom_told(window) == f"{round(zoom * 100)}%"


# ── Adding without a dialog ───────────────────────────────────────────────────

def by_a_click(window):
    return add_by_click(window, "Pool")


def by_a_drop(window):
    window._canvas.element_dropped.emit("Pool", QPointF(133.0, -47.0))


def by_the_box(window):
    open_box(window, typed="pool")
    key(Qt.Key.Key_Return)


@pytest.mark.parametrize("add", [by_a_click, by_a_drop, by_the_box])
def test_a_new_element_is_selected_and_no_window_opens(window, qtbot, add):
    show(window, Constant("Rain", position=(-500.0, -200.0)))
    item(window, "Rain").setSelected(True)
    before = state(window)
    with no_dialog():
        add(window)
    new = item(window, "Pool_1")
    assert window._graph.element_count == 2 and window._scene.selectedItems() == [new]
    assert new.x() % 20 == new.y() % 20 == 0
    assert QApplication.focusWidget() is window._details._values.name_box
    assert_in_step(window)
    after = state(window)
    undo(window, qtbot)
    assert state(window) == before and not window._act_undo.isEnabled()
    redo(window, qtbot)
    assert state(window) == after


def test_a_drop_lands_on_the_grid(window):
    with no_dialog():
        window._canvas.element_dropped.emit("Pool", QPointF(133.0, -47.0))
    assert element(window, "Pool_1").position == (140.0, -40.0)


def test_a_double_click_on_a_new_card_leads_into_the_panel(window):
    add_by_click(window, "Pool")
    window._canvas.setFocus()
    with no_dialog():
        double_click(window, place(window, item(window, "Pool_1")))
    assert QApplication.focusWidget() is window._details._values.name_box
    assert window._details._values.name_box.text() == "Pool_1"
    assert not window._add_box.isVisible()


# ── The box: where it opens ───────────────────────────────────────────────────

def test_a_double_click_on_the_empty_canvas_opens_the_box_there(window):
    at  = in_view(window, 133, -47)
    box = open_box(window)
    assert box.parentWidget().mapToGlobal(box.pos()) == window._canvas.viewport().mapToGlobal(at)
    assert QApplication.focusWidget() is box._field and box._field.text() == ""
    assert listed(window) == LABELS
    assert all(not box._list.item(n).icon().isNull() for n in range(len(LABELS)))
    assert window._graph.element_count == 0


@pytest.mark.parametrize("corner", ["topLeft", "topRight", "bottomLeft", "bottomRight"])
def test_the_box_stays_within_the_window(window, corner):
    canvas = window._canvas.viewport()
    at = getattr(canvas.rect().adjusted(2, 2, -2, -2), corner)()
    double_click(window, at)
    box = window._add_box
    assert box.isVisible() and window.rect().contains(box.geometry())
    window.resize(1024, 700)
    QApplication.processEvents()
    assert box.isVisible() and window.rect().contains(box.geometry())


def test_no_box_opens_on_a_link_or_a_dot(window, real_font):
    rain_and_tank(window)
    link, = window._scene.connection_items.values()
    middle = link.path().pointAtPercent(0.5)
    double_click(window, in_view(window, middle.x(), middle.y()))
    assert not window._add_box.isVisible() and link.isSelected()
    double_click(window, in_view(window, middle.x(), middle.y() + 3))
    assert not window._add_box.isVisible()
    for name, side, beside in (("Rain", PortType.OUTPUT, 4), ("Tank", PortType.INPUT, -4)):
        at = place(window, item(window, name).dot(side), beside, 0)
        window._canvas.setFocus()
        double_click(window, at)
        assert not window._add_box.isVisible()
        # The left one belongs to the card
        assert window._canvas.hasFocus() == (side is PortType.OUTPUT)


@pytest.mark.parametrize("button", [Qt.MouseButton.RightButton, MIDDLE])
def test_only_the_left_button_opens_the_box(window, button):
    viewport, at = window._canvas.viewport(), in_view(window, 133, -47)
    QTest.mouseClick(viewport, button, pos=at)
    QTest.mouseDClick(viewport, button, pos=at)
    QTest.mouseRelease(viewport, button, pos=at)
    assert not window._add_box.isVisible()


# ── The box: its list ─────────────────────────────────────────────────────────

def test_the_list_is_narrowed_by_what_is_typed(window):
    box = open_box(window)

    def typed(text):
        box._field.clear()
        QTest.keyClicks(box._field, text)
        return listed(window)

    assert typed("res")[0] == "Reservoir"
    assert typed("RES") == typed("res") == typed(" res ")
    assert typed("res").index("Expression") == 1        # a label that has it goes before a group
    assert typed("sum") == ["Sum", "Running Total"]
    assert typed("stores") == ["Water Store", "Reservoir", "Running Total", "Pool"]
    assert typed("dam")[0] == "Reservoir"
    assert typed("zzz") == []
    assert typed("") == LABELS


def test_enter_adds_the_first_of_the_list(window):
    open_box(window, 133, -47, typed="res")
    key(Qt.Key.Key_Return)
    assert not window._add_box.isVisible()
    assert element(window, "Reservoir_1").position == (140.0, -40.0)
    assert window._scene.selectedItems() == [item(window, "Reservoir_1")]
    assert_in_step(window)


@pytest.mark.parametrize("zoom", [0.4, 2.0])
def test_the_place_at_another_zoom(window, zoom):
    window._canvas._zoom_by(zoom)
    middle = seen(window).center()
    x, y = middle.x() + 43, middle.y() - 57
    open_box(window, x, y, typed="lag")
    key(Qt.Key.Key_Enter)
    new = item(window, "Lag_1")
    assert abs(new.x() - x) <= 10 + 1 / zoom and abs(new.y() - y) <= 10 + 1 / zoom
    assert new.x() % 20 == new.y() % 20 == 0


def test_enter_does_nothing_if_nothing_is_left(window):
    box = open_box(window, typed="zzz")
    key(Qt.Key.Key_Return)
    key(Qt.Key.Key_Down)
    key(Qt.Key.Key_Return)
    assert box.isVisible() and window._graph.element_count == 0
    box._field.clear()
    key(Qt.Key.Key_Return)
    assert element(window, "Constant_1") is not None


def test_up_and_down_move_in_the_list(window):
    box = open_box(window)
    for keys, row in (([Qt.Key.Key_Up], 0), ([Qt.Key.Key_Down] * 2, 2), ([Qt.Key.Key_Up], 1),
                      ([Qt.Key.Key_Down] * 30, 19)):
        for one in keys:
            key(one)
        assert box._list.currentRow() == row and QApplication.focusWidget() is box._field
    assert box._list.viewport().rect().contains(box._list.visualItemRect(box._list.currentItem()))
    key(Qt.Key.Key_Up)
    key(Qt.Key.Key_Return)
    assert [new.name for new in window._graph.elements.values()] == ["Peak_1"]


def test_a_click_in_the_list_adds_that_element(window):
    box  = open_box(window, typed="stores")
    pool = box._list.item(3)
    QTest.mouseClick(box._list.viewport(), LEFT, pos=box._list.visualItemRect(pool).center())
    assert not box.isVisible() and element(window, "Pool_1").position == (140.0, -40.0)
    assert QApplication.focusWidget() is window._details._values.name_box


def test_every_element_can_be_added_from_the_box(window):
    for entry in catalogue.ENTRIES:
        open_box(window, -400, -200, typed=entry.label)
        key(Qt.Key.Key_Return)
        (card,) = window._scene.selectedItems()
        assert type(card.element) is ELEMENT_TYPES[entry.type_name]
        window._act_undo.trigger()


def test_the_box_begins_anew_each_time(window):
    open_box(window, typed="stores")
    key(Qt.Key.Key_Down)
    key(Qt.Key.Key_Escape)
    box = open_box(window)
    assert box._field.text() == "" and listed(window) == LABELS and box._list.currentRow() == 0


def bottom_of_the_last_row(box):
    rows = box._list
    last = rows.visualItemRect(rows.item(rows.count() - 1))
    return rows.viewport().mapTo(box, last.bottomLeft()).y() + 1


def test_the_box_is_as_high_as_its_rows(window, real_font):
    box = open_box(window)
    corner = box.pos()
    assert box.height() == theme.ADD_BOX_H
    for text in ("res", "stores", "sum", "reservoir"):
        box._field.clear()
        QTest.keyClicks(box._field, text)
        assert box.height() < theme.ADD_BOX_H and box.pos() == corner
        assert box.height() == bottom_of_the_last_row(box) + theme.ADD_BOX_GAP
        assert not box._list.verticalScrollBar().isVisible() and box._list.verticalScrollBar().maximum() == 0
        assert box._field.height() == box._field.sizeHint().height()
    box._field.clear()
    assert box.height() == theme.ADD_BOX_H and box.pos() == corner
    assert box._list.verticalScrollBar().isVisible()


def test_a_sentence_says_that_nothing_is_left(window, real_font):
    box = open_box(window)
    corner, words = box.pos(), box._nothing
    assert not words.isVisible()
    QTest.keyClicks(box._field, "zzz")
    assert words.isVisible() and words.text() == "No element matches 'zzz'."
    assert not box._list.isVisible() and listed(window) == []
    assert box.height() == words.geometry().bottom() + 1 + theme.ADD_BOX_GAP < theme.ADD_BOX_H
    assert words.y() == box._field.geometry().bottom() + 1 + theme.ADD_BOX_GAP and box.pos() == corner
    assert words.palette().color(words.foregroundRole()).name() == theme.TEXT_SECONDARY.lower()
    assert text_contrast(words) >= 4.5
    box._field.clear()
    assert not words.isVisible() and listed(window) == LABELS
    assert box.height() == theme.ADD_BOX_H and box.pos() == corner


@pytest.mark.parametrize("typed", ["a wide lake with " * 6, "W" * 80, "<b>&z"])
def test_the_sentence_fits_the_box_with_any_text(window, real_font, typed):
    box = open_box(window)
    box._field.setText(typed)
    words = box._nothing
    assert words.text().startswith("No element matches '" + typed[:3]) and words.text().endswith("'.")
    assert words.sizeHint().width() <= words.width() and box.width() == theme.ADD_BOX_W
    assert ("…" in words.text()) == (len(typed) > 5) and words.textFormat() == Qt.TextFormat.PlainText


def test_the_box_stays_within_the_window_at_any_text(window):
    canvas = window._canvas.viewport()
    double_click(window, canvas.rect().bottomRight() - QPoint(2, 2))
    box, corner = window._add_box, window._add_box.pos()
    assert corner.y() == canvas.mapTo(window, QPoint()).y() + canvas.height() - theme.ADD_BOX_H
    for text in ("", "res", "zzz", "stores", "W" * 80, "s", ""):
        box._field.setText(text)
        assert box.isVisible() and window.rect().contains(box.geometry()) and box.pos() == corner


# ── The box: closing it, and its keys ─────────────────────────────────────────

def test_escape_adds_nothing_and_gives_the_keyboard_back(window):
    rain_and_tank(window)
    before = state(window)
    open_box(window, 100, 200, typed="sum")
    item(window, "Rain").setSelected(True)
    key(Qt.Key.Key_Escape)
    assert not window._add_box.isVisible() and state(window) == before
    assert QApplication.focusWidget() is window._canvas
    key(Qt.Key.Key_Delete)
    assert element(window, "Rain") is None and element(window, "Tank") is not None


def test_escape_in_the_box_does_not_stop_the_run(window, qtbot, held_run):
    rain_and_tank(window)
    press(window, qtbot, Qt.Key.Key_F5)
    stops = []
    window._act_stop.triggered.connect(lambda: stops.append(True))
    open_box(window, 100, 200)
    key(Qt.Key.Key_Escape)
    assert not window._add_box.isVisible() and stops == [] and window._sim_thread is not None
    key(Qt.Key.Key_Escape)
    assert stops == [True]
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)


def test_a_click_outside_closes_the_box(window):
    rain_and_tank(window)
    before = state(window)
    open_box(window, 100, 200)
    QTest.mouseClick(window._canvas.viewport(), LEFT, pos=place(window, item(window, "Tank")))
    assert not window._add_box.isVisible() and state(window) == before
    assert selected(window) == ({"Tank"}, 0)        # the click does what it always does
    assert QApplication.focusWidget() is window._canvas

    open_box(window, 100, 200)
    QTest.mouseClick(window._bottom_line, LEFT)     # which does not take the keyboard
    assert not window._add_box.isVisible() and QApplication.focusWidget() is window._canvas


def test_a_click_in_the_box_leaves_it_open(window):
    box = open_box(window)
    QTest.mouseClick(box._field, LEFT)
    QTest.mouseClick(box, LEFT, pos=QPoint(1, 1))
    QTest.mousePress(box._list.verticalScrollBar(), LEFT)
    QTest.mouseRelease(box._list.verticalScrollBar(), LEFT)
    assert box.isVisible() and QApplication.focusWidget() is box._field


@pytest.mark.parametrize("over", ["canvas", "bottom line"])
def test_the_wheel_outside_closes_the_box(window, over):
    rain_and_tank(window)
    before = state(window)
    box  = open_box(window, 100, 200)
    away = box.geometry().right() + 50
    zoom = window._canvas._zoom
    if over == "canvas":
        canvas = window._canvas.viewport()
        at = canvas.mapFrom(window, QPoint(away, box.y()))
        turn_wheel(canvas, at)
        assert window._canvas._zoom == pytest.approx(zoom / 1.12)       # it zooms as always
    else:
        turn_wheel(window._bottom_line, QPoint(5, 5))
        assert window._canvas._zoom == zoom
    assert not box.isVisible() and QApplication.focusWidget() is window._canvas and state(window) == before


@pytest.mark.parametrize("over", ["list", "field"])
def test_the_wheel_over_the_box_scrolls_its_list(window, over):
    box, view = open_box(window), view_place(window)
    widget, bar = {"list": box._list.viewport(), "field": box._field}[over], box._list.verticalScrollBar()
    turn_wheel(widget, widget.rect().center())
    assert 0 < bar.value() < bar.maximum()
    for steps in (-30, -1, 30, 1):          # also when it is at its end
        turn_wheel(widget, widget.rect().center(), steps)
        assert bar.value() == (bar.maximum() if steps < 0 else 0)
    turn_wheel(box, QPoint(1, 1))
    QTest.keyClicks(box._field, "zzz")
    turn_wheel(box._nothing, QPoint(5, 5))
    assert box.isVisible() and QApplication.focusWidget() is box._field and view_place(window) == view


def test_the_box_closes_when_it_loses_the_keyboard(window):
    box = open_box(window)
    field = text_field(window)
    assert not box.isVisible() and field.hasFocus() and window._graph.element_count == 0


def test_the_box_closes_when_another_window_takes_the_keyboard(window, qtbot):
    box, other = open_box(window), QWidget()
    qtbot.addWidget(other)
    other.show()
    other.activateWindow()
    qtbot.waitUntil(lambda: not box.isVisible())
    window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is window._canvas)


def test_the_box_closes_when_the_model_is_replaced(window):
    box = open_box(window)
    open_example(window, HAWKESBURY)
    assert not box.isVisible() and QApplication.focusWidget() is window._canvas


def test_no_key_in_the_field_is_a_shortcut_of_the_window(window, qtbot):
    rain_and_tank(window)
    drag(window, qtbot, item(window, "Rain"), 40)
    item(window, "Tank").setSelected(True)
    before, view = state(window), view_place(window)
    double_click(window, in_view(window, 100, 200))
    item(window, "Tank").setSelected(True)
    ran = []
    for command in window.actions():
        command.triggered.connect(lambda *_, word=command.text(): ran.append(word))
    box = window._add_box
    QTest.keyClicks(box._field, "a b")
    key(Qt.Key.Key_Z, CTRL)
    assert box._field.text() != "a b"
    for command in window.actions():
        for keys in command.shortcuts():
            # The two keys of Find mean nothing in the field: they open the search, as test_search.py proves
            if keys.toString() not in ("Esc", "Ctrl+K", "Ctrl+F"):
                key(keys[0].key(), keys[0].keyboardModifiers())
    for one in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace, Qt.Key.Key_Space, Qt.Key.Key_Delete):
        key(one)
    assert ran == [] and box.isVisible()
    assert state(window) == before and view_place(window) == view and not window._canvas._space_held
    key(Qt.Key.Key_Escape)
    key(Qt.Key.Key_Z, CTRL)
    assert ran == ["Undo"]


def test_the_box_can_be_read(window, real_font):
    box = open_box(window)
    assert text_contrast(box._field) >= 4.5         # what stands in the empty field
    row = box._list.visualItemRect(box._list.item(0))
    row.setLeft(row.left() + theme.ADD_BOX_ICON + 14)
    row.moveTopLeft(box._list.viewport().mapTo(box, row.topLeft()))
    assert text_contrast(box, row) >= 4.5


# ── Selecting with a box ──────────────────────────────────────────────────────

def test_a_drag_on_the_empty_canvas_selects_the_cards_it_touches(window, real_font):
    rain_and_tank(window)
    before = state(window)
    tank = card_size(element(window, "Tank")).width()
    draw_box(window, (-60, -60), (10, 10))
    assert selected(window) == ({"Rain"}, 0)
    draw_box(window, (200, -60), (220, 60))
    assert selected(window) == (set(), 0)                       # only the link passes there
    draw_box(window, (300 + tank + 60, 100), (250, 20))         # to the left and up
    assert selected(window) == ({"Tank"}, 0)
    draw_box(window, (-60, -60), (500, 100))
    assert selected(window) == ({"Rain", "Tank"}, 0)
    draw_box(window, (-60, -60), (-20, 60))
    assert selected(window) == (set(), 0)
    assert state(window) == before


def test_a_box_over_the_charts_selects_no_link(window, real_font):
    open_example(window, HAWKESBURY)
    charts = {"SoilMoisture_Plot", "Groundwater_Plot"}
    around = item(window, "SoilMoisture_Plot").sceneBoundingRect().united(
        item(window, "Groundwater_Plot").sceneBoundingRect()).adjusted(-20, -20, 20, 20)
    draw_box(window, (around.right(), around.top()), (around.left(), around.bottom()))
    assert selected(window) == (charts, 0)


def test_a_link_is_selected_by_a_click_and_kept_by_a_box_with_ctrl(window, real_font):
    rain_and_tank(window)
    link, = window._scene.connection_items.values()
    middle = link.path().pointAtPercent(0.5)
    for modifier, both in ((CTRL, ({"Rain"}, 1)), (NONE, ({"Rain"}, 0))):
        window._scene.clearSelection()
        QTest.mouseClick(window._canvas.viewport(), LEFT, pos=in_view(window, middle.x(), middle.y() + 3))
        assert selected(window) == (set(), 1)
        draw_box(window, (-60, -60), (10, 10), modifier)
        assert selected(window) == both
    QTest.mouseClick(window._canvas.viewport(), LEFT, CTRL, in_view(window, middle.x(), middle.y()))
    assert selected(window) == ({"Rain"}, 1)


def test_delete_after_a_box_removes_no_other_link(window, qtbot, real_font):
    """The link from Rain to Tank passes behind the card of Loss."""
    show(window, Constant("Rain", position=(0.0, 0.0)), Constant("Loss", position=(300.0, 0.0)),
         WaterStore("Tank", position=(600.0, 0.0)), WaterStore("Pond", position=(600.0, 200.0)),
         links=[("Rain", "value", "Tank", "inflow"), ("Loss", "value", "Pond", "inflow")])
    draw_box(window, (280, -60), (440, 60))
    assert selected(window) == ({"Loss"}, 0) and len(window._graph.connections) == 2
    press(window, qtbot, Qt.Key.Key_Delete)
    assert element(window, "Loss") is None and window._graph.element_count == 3
    assert [link.to_element_id for link in window._graph.connections.values()] == [element(window, "Tank").id]


def test_zooming_during_a_box_selects_no_link(window, real_font):
    """Qt draws the box anew then, without a move of the mouse."""
    rain_and_tank(window)
    viewport, start, end = window._canvas.viewport(), in_view(window, 200, -60), in_view(window, 220, 60)
    QTest.mousePress(viewport, LEFT, pos=start)
    move(window, end)
    turn_wheel(viewport, end)
    move(window, end + QPoint(1, 1))
    assert selected(window) == (set(), 0) and not window._canvas.rubberBandRect().isNull()
    QTest.mouseRelease(viewport, LEFT, pos=end)


def test_the_shadow_of_a_card_does_not_count(window, real_font):
    rain_and_tank(window)
    height = card_size(element(window, "Rain")).height()
    draw_box(window, (20, height + 60), (60, height + 4))
    assert selected(window) == (set(), 0)
    draw_box(window, (20, height + 60), (60, height - 2))
    assert selected(window) == ({"Rain"}, 0)


def test_ctrl_adds_to_the_selection(window, real_font):
    rain_and_tank(window)
    item(window, "Rain").setSelected(True)
    draw_box(window, (280, -60), (320, 60), CTRL)
    assert selected(window) == ({"Rain", "Tank"}, 0)
    draw_box(window, (280, 60), (320, 100), CTRL)
    assert selected(window) == ({"Rain", "Tank"}, 0)


def pan(window, button, by=QPoint(80, 80)):
    """Drag over the first card, or as far as `by` says, and return how far the view has moved."""
    viewport = window._canvas.viewport()
    start = in_view(window, -60, -60) if by == QPoint(80, 80) else viewport.rect().center()
    before = seen(window).topLeft()
    QTest.mousePress(viewport, button, pos=start)
    for part in (4, 1):
        move(window, start + by / part, buttons=button)
    assert window._canvas.rubberBandRect().isNull()
    QTest.mouseRelease(viewport, button, pos=start + by)
    return before - seen(window).topLeft()


def test_the_middle_button_and_space_still_pan(window):
    rain_and_tank(window)
    item(window, "Tank").setSelected(True)
    assert pan(window, MIDDLE) == QPointF(80, 80)
    QTest.keyPress(window._canvas, Qt.Key.Key_Space)
    assert pan(window, LEFT) == QPointF(80, 80)
    QTest.keyRelease(window._canvas, Qt.Key.Key_Space)
    assert selected(window) == ({"Tank"}, 0)
    draw_box(window, (-60, -60), (10, 10))
    assert selected(window) == ({"Rain"}, 0)


PRESS, DOUBLE, RELEASE = (
    QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease)
RIGHT, NO_BUTTON = Qt.MouseButton.RightButton, Qt.MouseButton.NoButton


@pytest.mark.parametrize("second", [PRESS, DOUBLE])
@pytest.mark.parametrize("other", [LEFT, RIGHT])
@pytest.mark.parametrize("first_up", ["the other", "the one that pans"])
@pytest.mark.parametrize("on", ["empty canvas", "card"])
def test_another_button_does_nothing_during_a_pan(window, on, first_up, other, second):
    rain_and_tank(window)
    before = state(window)
    start = in_view(window, -60, -60) if on == "empty canvas" else place(window, item(window, "Rain"))
    QTest.mouseClick(window._canvas.viewport(), LEFT, pos=in_view(window, 0, 200))
    item(window, "Tank").setSelected(True)
    corner, by, both = seen(window).topLeft(), QPoint(30, 40), MIDDLE | other

    def assert_only_panned(steps):
        assert window._canvas.rubberBandRect().isNull() and selected(window) == ({"Tank"}, 0)
        assert corner - seen(window).topLeft() == QPointF(by * steps)

    with no_dialog():
        mouse(window, PRESS, start, MIDDLE, MIDDLE)
        mouse(window, second, start, other, both)
        assert_only_panned(0)
        for n in (1, 2):
            move(window, start + by * n, buttons=both)
            assert_only_panned(n)
        if first_up == "the other":
            mouse(window, RELEASE, start + by * 2, other, MIDDLE)
            move(window, start + by * 3, buttons=MIDDLE)
            assert_only_panned(3)
            mouse(window, RELEASE, start + by * 3, MIDDLE, NO_BUTTON)
        else:
            mouse(window, RELEASE, start + by * 2, MIDDLE, other)
            move(window, start + by * 3, buttons=other)
            assert_only_panned(2)
            mouse(window, RELEASE, start + by * 3, other, NO_BUTTON)
    steps = 3 if first_up == "the other" else 2
    move(window, start + by * 5, buttons=NO_BUTTON)
    assert_only_panned(steps)
    assert state(window) == before and not window._add_box.isVisible()
    draw_box(window, (-60, -60), (10, 10))
    assert selected(window) == ({"Rain"}, 0)


def test_the_middle_button_does_nothing_during_a_pan_with_space(window):
    rain_and_tank(window)
    item(window, "Tank").setSelected(True)
    start, corner = in_view(window, -60, -60), seen(window).topLeft()
    QTest.keyPress(window._canvas, Qt.Key.Key_Space)
    mouse(window, PRESS, start, LEFT, LEFT)
    move(window, start + QPoint(20, 20))
    mouse(window, PRESS, start + QPoint(20, 20), MIDDLE, LEFT | MIDDLE)
    mouse(window, RELEASE, start + QPoint(20, 20), MIDDLE, LEFT)
    move(window, start + QPoint(70, 70))
    assert corner - seen(window).topLeft() == QPointF(70, 70)
    mouse(window, RELEASE, start + QPoint(70, 70), LEFT, NO_BUTTON)
    move(window, start + QPoint(90, 90), buttons=NO_BUTTON)
    assert corner - seen(window).topLeft() == QPointF(70, 70) and selected(window) == ({"Tank"}, 0)


@pytest.mark.parametrize("dragged", ["box", "card"])
def test_the_middle_button_does_nothing_during_a_drag(window, dragged):
    """The drag goes on, and ends when the left button is released."""
    rain_and_tank(window)
    corner = seen(window).topLeft()
    start = in_view(window, -60, -60) if dragged == "box" else place(window, item(window, "Rain"))
    mouse(window, PRESS, start, LEFT, LEFT)
    move(window, start + QPoint(20, 20))
    mouse(window, PRESS, start + QPoint(20, 20), MIDDLE, LEFT | MIDDLE)
    move(window, start + QPoint(30, 30), buttons=LEFT | MIDDLE)
    mouse(window, RELEASE, start + QPoint(30, 30), MIDDLE, LEFT)
    assert window._canvas.rubberBandRect().isNull() == (dragged == "card") and not window._modified
    move(window, start + QPoint(80, 80))
    mouse(window, RELEASE, start + QPoint(80, 80), LEFT, NO_BUTTON)
    assert window._canvas.rubberBandRect().isNull() and selected(window) == ({"Rain"}, 0)
    assert seen(window).topLeft() == corner
    assert element(window, "Rain").position == ((0.0, 0.0) if dragged == "box" else (80.0, 80.0))
    assert_in_step(window)


def test_a_dialog_opened_during_a_pan_ends_it(window):
    """The canvas never hears of the release."""
    rain_and_tank(window)
    start = in_view(window, -60, -60)
    mouse(window, PRESS, start, MIDDLE, MIDDLE)
    move(window, start + QPoint(20, 20), buttons=MIDDLE)
    in_dialog(window._act_sim_settings.trigger, lambda dialog: dialog.reject())
    corner = seen(window).topLeft()
    move(window, start + QPoint(60, 60), buttons=NO_BUTTON)
    assert seen(window).topLeft() == corner
    draw_box(window, (-60, -60), (10, 10))
    assert selected(window) == ({"Rain"}, 0)


@pytest.mark.parametrize("space", [False, True])
def test_a_pan_whose_release_was_never_seen_ends_at_the_next_press(window, space):
    """A menu that was opened by the keyboard can get it."""
    rain_and_tank(window)
    button, start = LEFT if space else MIDDLE, in_view(window, -60, -60)
    if space:
        QTest.keyPress(window._canvas, Qt.Key.Key_Space)
    mouse(window, PRESS, start, button, button)
    move(window, start + QPoint(20, 20), buttons=button)
    if space:
        QTest.keyRelease(window._canvas, Qt.Key.Key_Space)
    corner, card = seen(window).topLeft(), place(window, item(window, "Rain"))
    other = RIGHT if space else LEFT
    mouse(window, PRESS, card, other, other)
    mouse(window, RELEASE, card, other, NO_BUTTON)
    assert seen(window).topLeft() == corner and window._canvas._pan_button is None
    QTest.mouseClick(window._canvas.viewport(), LEFT, pos=card)
    assert selected(window) == ({"Rain"}, 0)


def test_a_pan_whose_release_was_never_seen_ends_at_the_next_move(window):
    rain_and_tank(window)
    start = in_view(window, -60, -60)
    mouse(window, PRESS, start, MIDDLE, MIDDLE)
    move(window, start + QPoint(20, 20), buttons=MIDDLE)
    corner = seen(window).topLeft()
    move(window, start + QPoint(60, 60), buttons=NO_BUTTON)
    assert seen(window).topLeft() == corner
    assert window._canvas.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_a_pan_whose_release_was_never_seen_begins_anew_with_the_same_button(window):
    rain_and_tank(window)
    start = in_view(window, -60, -60)
    mouse(window, PRESS, start, MIDDLE, MIDDLE)
    corner = seen(window).topLeft()
    mouse(window, PRESS, start + QPoint(50, 50), MIDDLE, MIDDLE)
    move(window, start + QPoint(60, 70), buttons=MIDDLE)
    assert corner - seen(window).topLeft() == QPointF(10, 20)
    mouse(window, RELEASE, start + QPoint(60, 70), MIDDLE, NO_BUTTON)


def test_a_double_click_after_a_pan_whose_release_was_never_seen(window):
    rain_and_tank(window)
    at = in_view(window, 0, 200)
    mouse(window, PRESS, at, MIDDLE, MIDDLE)
    mouse(window, DOUBLE, at, LEFT, LEFT)
    assert window._add_box.isVisible()


def test_an_unknown_kind_of_element_is_not_added(window):
    rain_and_tank(window)
    before = state(window)
    window._on_add_requested("Glacier")
    assert state(window) == before and not window._modified


def test_no_box_is_drawn_with_the_right_button(window):
    rain_and_tank(window)
    viewport, start, end = window._canvas.viewport(), in_view(window, -60, -60), in_view(window, 10, 10)
    QTest.mousePress(viewport, Qt.MouseButton.RightButton, pos=start)
    move(window, end, buttons=Qt.MouseButton.RightButton)
    assert window._canvas.rubberBandRect().isNull()
    QTest.mouseRelease(viewport, Qt.MouseButton.RightButton, pos=end)
    assert selected(window) == (set(), 0)


@pytest.mark.parametrize("on", ["card", "right dot", "left dot", "link"])
def test_no_box_begins_on_a_card_a_dot_or_a_link(window, real_font, on):
    rain_and_tank(window)
    link, = window._scene.connection_items.values()
    middle = link.path().pointAtPercent(0.5)
    start = {
        "card":      lambda: place(window, item(window, "Rain")),
        "right dot": lambda: place(window, item(window, "Rain").dot(PortType.OUTPUT), 3, 0),
        "left dot":  lambda: place(window, item(window, "Tank").dot(PortType.INPUT), -3, 0),
        "link":      lambda: in_view(window, middle.x(), middle.y()),
    }[on]()
    viewport = window._canvas.viewport()
    QTest.mousePress(viewport, LEFT, pos=start)
    for step in (20, 60):
        move(window, start + QPoint(step, step))
        assert window._canvas.rubberBandRect().isNull()
    QTest.mouseRelease(viewport, LEFT, pos=start + QPoint(60, 60))


def test_a_dialog_opened_during_a_box(window, qtbot):
    """The canvas never hears of the release. A press just after it is about what is there then."""
    rain_and_tank(window)
    viewport, start = window._canvas.viewport(), in_view(window, -60, -60)
    QTest.mousePress(viewport, LEFT, pos=start)
    move(window, start + QPoint(20, 20))
    assert not window._canvas.rubberBandRect().isNull()
    in_dialog(window._act_sim_settings.trigger, lambda dialog: dialog.reject())
    assert window._canvas.rubberBandRect().isNull() and not window._modified
    drag(window, qtbot, item(window, "Rain"), 20, 40)
    assert window._canvas.rubberBandRect().isNull() and element(window, "Rain").position == (40.0, 40.0)
    window._scene.clearSelection()
    draw_box(window, (-60, -60), (50, 50))
    assert selected(window) == ({"Rain"}, 0)


# ── Moving on the grid ────────────────────────────────────────────────────────

def test_a_card_that_is_dragged_lands_on_the_grid(window, qtbot):
    show(window, Constant("Rain", position=(7.25, -13.5)))
    before, card = state(window), item(window, "Rain")
    during = []
    window._scene.element_moved.connect(lambda _, x, y: during.append((x, y)))
    drag(window, qtbot, card, 20, 33)
    assert element(window, "Rain").position == (40.0, 20.0)     # of 40.25 and 19.5
    assert during == [(20.0, 0.0), (40.0, 20.0)]                # it follows the grid
    assert_in_step(window)
    undo(window, qtbot)
    assert element(window, "Rain").position == (7.25, -13.5) and state(window) == before
    assert not window._act_undo.isEnabled()
    assert_in_step(window)


def test_with_alt_a_card_moves_freely(window, qtbot):
    show(window, Constant("Rain", position=(7.25, -13.5)))
    drag_with(window, item(window, "Rain"), QPoint(33, 33), ALT)
    assert element(window, "Rain").position == (40.25, 19.5)
    assert_in_step(window)
    undo(window, qtbot)
    drag_with(window, item(window, "Rain"), QPoint(3, 0), ALT)      # as fine as one likes
    assert element(window, "Rain").position == (10.25, -13.5)


def test_alt_counts_at_the_moment_of_the_move(window):
    show(window, Constant("Rain", position=(0.0, 0.0)))
    viewport, card = window._canvas.viewport(), item(window, "Rain")
    start = place(window, card)
    QTest.mousePress(viewport, LEFT, pos=start)
    for by, modifier, at in ((33, NONE, 40), (33, ALT, 33), (51, ALT, 51), (52, NONE, 60)):
        move(window, start + QPoint(by, by), modifier)
        assert card.pos() == QPointF(at, at)
    QTest.mouseRelease(viewport, LEFT, pos=start + QPoint(52, 52))
    assert element(window, "Rain").position == (60.0, 60.0)


def test_each_card_of_a_drag_lands_on_the_grid_by_itself(window, qtbot):
    show(window, Constant("Rain", position=(3.0, 4.0)), Constant("Loss", position=(209.0, 111.0)),
         Constant("Rest", position=(-211.0, 77.0)))
    before = state(window)
    for name in ("Rain", "Loss"):
        item(window, name).setSelected(True)
    drag(window, qtbot, item(window, "Rain"), 20, 40)
    assert element(window, "Rain").position == (40.0, 40.0)         # of 43 and 44
    assert element(window, "Loss").position == (240.0, 160.0)       # of 249 and 151
    assert element(window, "Rest").position == (-211.0, 77.0)
    undo(window, qtbot)
    assert state(window) == before and not window._act_undo.isEnabled()


def test_a_click_with_a_hand_that_shakes_moves_nothing(window, qtbot):
    """Else a card that lies off the grid would jump to it."""
    show(window, Constant("Rain", position=(8.0, 9.0)))
    drag(window, qtbot, item(window, "Rain"), 1, 3)
    assert element(window, "Rain").position == (8.0, 9.0) and not window._modified
    assert item(window, "Rain").isSelected()
    drag(window, qtbot, item(window, "Rain"), 20, 3)        # away and nearly back is a drag
    assert element(window, "Rain").position == (20.0, 20.0)     # of 11 and 12


def test_only_the_card_that_is_dragged_gets_another_place(window, qtbot):
    path = open_example(window, HAWKESBURY)
    data = json.loads(path.read_text(encoding="utf-8"))
    for n, one in enumerate(data["elements"]):
        one["position"] = [one["position"][0] + 3.25 + n / 8, one["position"][1] + 7.5 + n / 8]
    path.write_text(json.dumps(data), encoding="utf-8")
    window._load_file(path)

    def places():
        return {one.name: tuple(one.position) for one in window._graph.elements.values()}

    before = places()
    assert before == {one["name"]: tuple(one["position"]) for one in data["elements"]}
    window._act_save.trigger()
    saved, _, _ = ModelSerialiser.load(path)
    assert {one.name: tuple(one.position) for one in saved.elements.values()} == before

    drag(window, qtbot, item(window, "PET"), 40)
    after = places()
    assert after["PET"] != before["PET"] and all(value % 20 == 0 for value in after["PET"])
    assert {**after, "PET": None} == {**before, "PET": None}


# ── Opening a model ───────────────────────────────────────────────────────────

def all_cards(window):
    whole = QRectF()
    for card in window._scene.element_items.values():
        whole = whole.united(card.sceneBoundingRect())
    return whole


def out_of_reach(window):
    """The names of the cards that cannot be brought wholly into the view by scrolling, at the present zoom."""
    canvas, found = window._canvas, set()
    bars   = canvas.horizontalScrollBar(), canvas.verticalScrollBar()
    before = [bar.value() for bar in bars]
    for card in window._scene.element_items.values():
        way = canvas.mapFromScene(card.sceneBoundingRect()).boundingRect().center() - canvas.viewport().rect().center()
        for bar, by in zip(bars, (way.x(), way.y())):
            bar.setValue(bar.value() + by)
        if not seen(window).contains(card.sceneBoundingRect()):
            found.add(card.element.name)
    for bar, value in zip(bars, before):
        bar.setValue(value)
    return found


@pytest.mark.parametrize("size", [(1024, 700), (1280, 768), (2400, 1300)])
def test_a_model_opens_fitted(window, size):
    window.resize(*size)
    QApplication.processEvents()
    window._canvas.zoom_in()
    window._canvas.centerOn(900, 900)
    open_example(window, HAWKESBURY)
    assert seen(window).contains(all_cards(window))
    assert window._canvas.transform().m11() <= 1
    assert_zooms_agree(window)


def test_every_way_of_opening_fits(window, boxes):
    path = open_example(window, HAWKESBURY)
    fitted = view_place(window)

    def assert_fitted_after(act):
        window._canvas.zoom_in()
        window._canvas.centerOn(900, 900)
        act()
        assert view_place(window) == fitted and window._graph.element_count == 11

    boxes.replies = [str(path)]
    assert_fitted_after(window._act_open.trigger)
    assert_fitted_after(window._recent_menu.actions()[0].trigger)
    window._saved_state = None
    assert window._autosave()
    assert_fitted_after(lambda: window._load_file(window._autosave_file))

    boxes.replies = [QMessageBox.StandardButton.Discard]
    for example in window._example_menu.actions():
        window._canvas.zoom_in()
        window._canvas.centerOn(900, 900)
        example.trigger()
        assert seen(window).contains(all_cards(window)) and window._canvas.transform().m11() <= 1
        assert_zooms_agree(window)


def test_a_small_model_opens_at_100_percent(window):
    window._canvas.zoom_in()
    rain_and_tank(window)
    assert zoom_told(window) == "100%" and window._canvas.transform().m11() == 1
    middle = seen(window).center() - all_cards(window).center()
    assert abs(middle.x()) <= 1 and abs(middle.y()) <= 1
    assert_zooms_agree(window)


def test_a_model_far_out_is_seen_too(window):
    """Also beyond the edge of the canvas."""
    show(window, Constant("Rain", position=(1950.0, 5000.0)), Constant("Loss", position=(2200.0, 5000.0)))
    assert seen(window).contains(all_cards(window)) and zoom_told(window) == "100%"


@pytest.mark.parametrize("zoom", [0.4, 1.0])
@pytest.mark.parametrize("size", [(1280, 768), (2400, 1300)])
def test_every_card_can_be_reached_wherever_it_is(window, qtbot, size, zoom):
    """And the view stays where it is, also if it showed more than all of the canvas before."""
    window.resize(*size)
    QApplication.processEvents()
    show(window, Constant("Rain", position=(0.0, 0.0)), Constant("Loss", position=(200.0, 0.0)))
    window._canvas._zoom_by(zoom)
    view = view_place(window)
    ids  = [element(window, name).id for name in ("Rain", "Loss")]
    for places in ({ids[0]: (9000.0, 0.0)}, {ids[0]: (-9000.0, 7000.0)}, {ids[1]: (0.0, -7000.0)}):
        window._on_moves_finished(places)
        assert out_of_reach(window) == set() and view_place(window) == view
    for step in (undo, undo, undo, redo, redo, redo):
        step(window, qtbot)
        assert out_of_reach(window) == set() and view_place(window) == view
    item(window, "Rain").setSelected(True)
    key(Qt.Key.Key_C, CTRL)
    for _ in range(3):
        key(Qt.Key.Key_V, CTRL)
        assert out_of_reach(window) == set()
    window._canvas.show_element(ids[1])
    assert out_of_reach(window) == set()


def test_a_card_dragged_to_the_edge_can_be_reached(window, qtbot):
    rain_and_tank(window)
    for bar in (window._canvas.horizontalScrollBar(), window._canvas.verticalScrollBar()):
        bar.setValue(bar.maximum())
    corner = seen(window).bottomRight()
    window._on_moves_finished({element(window, "Rain").id: (corner.x() - 300, corner.y() - 300)})
    drag(window, qtbot, item(window, "Rain"), 100, 280)
    assert not seen(window).contains(item(window, "Rain").sceneBoundingRect())
    assert out_of_reach(window) == set()
    assert_in_step(window)


def test_an_empty_model_opens_at_100_percent(window):
    rain_and_tank(window)
    window._saved_state = window._history.current
    window._canvas.zoom_out()
    window._canvas.centerOn(900, 900)
    window._act_new.trigger()
    assert zoom_told(window) == "100%"
    middle = seen(window).center()
    assert abs(middle.x()) <= 1 and abs(middle.y()) <= 1
    assert_zooms_agree(window)


def test_a_model_opened_before_the_window_is_shown(qtbot, boxes, window):
    open_example(window, HAWKESBURY)
    fitted = view_place(window)
    later = MainWindow()
    try:
        open_example(later, HAWKESBURY)
        later.show()
        qtbot.waitExposed(later)
        assert seen(later).contains(all_cards(later)) and view_place(later) == fitted
        assert_zooms_agree(later)
        later._canvas.zoom_in()         # once is enough
        view = view_place(later)
        later.hide()
        later.show()
        qtbot.waitExposed(later)
        assert view_place(later) == view
    finally:
        _close_without_question(later)


def test_an_edit_and_its_undo_leave_the_view_where_it_is(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_in()
    window._canvas.centerOn(item(window, "PET"))
    view = view_place(window)
    drag(window, qtbot, item(window, "PET"), 40)
    with no_dialog():
        window._canvas.element_dropped.emit("Pool", QPointF(1500, 1200))
    assert view_place(window) == view
    for step in (undo, undo, redo, redo):
        step(window, qtbot)
        assert view_place(window) == view


@pytest.mark.parametrize("cards", [1, 2])
def test_fit_goes_up_to_200_percent(window, cards):
    elements = [Constant("Rain", position=(0.0, 0.0)), Constant("Loss", position=(200.0, 80.0))][:cards]
    show(window, *elements)
    window._act_zoom_fit.trigger()
    assert zoom_told(window) == "200%"
    assert_zooms_agree(window)
    assert seen(window).contains(all_cards(window))


def test_fit_goes_down_to_40_percent(window):
    show(window, Constant("Rain", position=(-3000.0, 0.0)), Constant("Loss", position=(3000.0, 0.0)))
    assert zoom_told(window) == "40%"
    window._act_zoom_fit.trigger()
    assert zoom_told(window) == "40%"
    assert_zooms_agree(window)
    middle = seen(window).center() - all_cards(window).center()
    assert abs(middle.x()) <= 3 and abs(middle.y()) <= 3
