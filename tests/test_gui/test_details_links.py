"""What comes into the selected element and what goes out of it, as the details panel lists it."""
import time

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QCheckBox

from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.elements import (
    Constant, Expression, Reservoir, Sum, TimeHistoryResult, WaterStore,
)
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import (
    LEFT, assert_in_step, contrast, draw_link, element, item, move_mouse_to, open_example, press, repeat, state,
)
from tests.test_gui.test_cards import show
from tests.test_gui.test_details_panel import drag_edge, pages, rect_in, select, small  # noqa: F401 (a fixture)
from tests.test_gui.test_details_typing import steps
from tests.test_gui.test_details_values import box, editor, fill, reason, values
from tests.test_gui.test_undo import HAWKESBURY

TAB, ENTER, SPACE = Qt.Key.Key_Tab, Qt.Key.Key_Return, Qt.Key.Key_Space
BACK = Qt.KeyboardModifier.ShiftModifier
NOTHING = "Nothing is linked here yet."


def lists(window):
    return window._details._links.coming_in, window._details._links.going_out


def rows(window) -> tuple[list, list]:
    """Both lists from the top, as (input or output of this element, what stands for the other one)."""
    QApplication.processEvents()
    shown = []
    for one in lists(window):
        assert [row.y() for row in one.rows] == sorted(row.y() for row in one.rows)
        assert all(row.isVisible() for row in one.rows) and one.nothing.isVisible() == (not one.rows)
        shown.append([(row.here.text(), row.other.text()) for row in one.rows])
    return tuple(shown)


def row_of(window, here, other):
    return next(row for one in lists(window) for row in one.rows
                if (row.here.text(), row.other.text()) == (here, other))


def click(window, button) -> None:
    """Scroll to it, and click it with the mouse."""
    QApplication.processEvents()
    window._details._scroll.ensureWidgetVisible(button)
    middle = window.mapFromGlobal(button.mapToGlobal(button.rect().center()))
    assert window.childAt(middle) is button
    QTest.mouseClick(button, LEFT)
    QApplication.processEvents()


def second_press(window, place) -> None:
    """The second press of a double click at a place of the window, as Qt sends it, and its release."""
    press_at(window, place, QEvent.Type.MouseButtonDblClick)


def press_at(window, place, kind=QEvent.Type.MouseButtonPress) -> None:
    """A press that follows the one before at once, and its release. The third of a triple click is a usual one."""
    handle = window.windowHandle()
    for kind, held in ((kind, LEFT), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(handle, QMouseEvent(
            kind, QPointF(place), handle.mapToGlobal(QPointF(place)), LEFT, held, Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()


def in_view(window, name) -> bool:
    card = item(window, name)
    shown = window._canvas.mapFromScene(card.sceneBoundingRect()).boundingRect()
    return window._canvas.viewport().rect().contains(shown.center())


def basin(window) -> None:
    show(window, Constant("Rain", 2.0), Expression("Runoff", "Rain * 2"), WaterStore("Lake", 10.0, 5.0, 100.0),
         TimeHistoryResult("Chart"))
    graph = window._graph
    for source, output, target, name in (("Runoff", "value", "Lake", "inflow"),
                                         ("Lake", "overflow", "Chart", "series_1"),
                                         ("Lake", "storage", "Chart", "series_2")):
        editing.link(graph, element(window, source).id, output, element(window, target).id, name)
    window._after_edit()


def crowded(window, letters="A") -> None:
    """A sum with 20 links into it, which is the most, and 40 out of it, whose elements have names of 60 characters."""
    names = [f"{letters}{n:02}".ljust(60, letters) for n in range(60)]
    show(window, Sum("Middle"), *(Constant(name) for name in names[:20]),
         *(Expression(name, "0") for name in names[20:]))
    middle = element(window, "Middle")
    for name in names[:20]:
        editing.link(window._graph, element(window, name).id, "value", middle.id, list(middle.input_ports)[-1])
    for name in names[20:]:
        editing.set_parameters(window._graph, element(window, name).id, {"formula": "Middle"})
    window._after_edit()


# ── What is listed ────────────────────────────────────────────────────────────

def test_the_rows_are_the_links_of_the_element(window):
    open_example(window, HAWKESBURY)
    select(window, ("SoilMoisture",))
    graph, soil = window._graph, element(window, "SoilMoisture")
    coming = [(link.to_port_name, graph.get_element(link.from_element_id).name)
              for link in graph.get_connections_to(soil.id)]
    outputs = list(soil.output_ports)
    going = sorted(((link.from_port_name, graph.get_element(link.to_element_id).name, link.to_port_name)
                    for link in graph.get_connections_from(soil.id)),
                   key=lambda link: (outputs.index(link[0]), link[1].lower()))
    assert len(coming) == 1 and len(going) == 3
    assert rows(window) == (coming, [(here, f"{name}.{there}") for here, name, there in going])
    assert [one.heading.text() for one in lists(window)] == ["Coming in", "Going out"]


def test_the_order_and_the_names_of_other_outputs(window):
    """Capitals do not count in the order. An element with one output or input goes by its name alone."""
    show(window, WaterStore("Lake"), Sum("beta"), Reservoir("Alpha"), WaterStore("Gamma"),
         Expression("Delta", "Lake"))
    for output, name, there in (("overflow", "Alpha", "inflow"), ("storage", "Gamma", "inflow"),
                                ("overflow", "beta", "in_1"), ("overflow", "Gamma", "outflow")):
        editing.link(window._graph, element(window, "Lake").id, output, element(window, name).id, there)
    editing.link(window._graph, element(window, "Alpha").id, "overflow", element(window, "Lake").id, "outflow")
    window._after_edit()
    select(window, ("Lake",))
    assert rows(window) == (
        [("outflow", "Alpha.overflow")],
        [("storage", "Delta"), ("storage", "Gamma.inflow"), ("overflow", "Alpha.inflow"),
         ("overflow", "beta.in_1"), ("overflow", "Gamma.outflow")])


def test_no_links_says_so(real_font, window):
    show(window, Constant("Rain"), Constant("Area"))
    select(window, ("Rain",))
    assert rows(window) == ([], [])
    for one in lists(window):
        assert one.nothing.text() == NOTHING
        assert theme.TEXT_SECONDARY in one.nothing.styleSheet()
    select(window, ())
    assert not window._details._links.isVisible()
    select(window, ("Rain", "Area"))
    assert not window._details._links.isVisible()


def test_the_words_can_be_read(real_font, window):
    basin(window)
    select(window, ("Lake",))
    QApplication.processEvents()
    links = window._details._links
    texts = [one.heading.text() for one in lists(window)] + [NOTHING]
    for one in lists(window):
        for row in one.rows:
            assert min(row.here.font().pixelSize(), row.other.font().pixelSize()) >= 11
            assert row.remove.toolTip() == row.remove.accessibleName() == "Remove this link"
            assert row.other.accessibleName() == row.other.toolTip() == row.other.text()
            texts.append(row.remove.toolTip())
    assert words_of_a_programmer(" ".join(texts)) == [] and links.isVisible()

    name = lists(window)[0].rows[0].other
    drawn = name.grab().toImage()
    colours = {drawn.pixelColor(x, y).name() for x in range(drawn.width()) for y in range(drawn.height())}
    assert theme.SEL_TEXT.lower() in colours and contrast(theme.SEL_TEXT, theme.PANEL_BG) >= 4.5


def test_a_name_is_underlined_under_the_mouse(real_font, window):
    basin(window)
    select(window, ("Lake",))
    QApplication.processEvents()
    name = lists(window)[0].rows[0].other

    def longest_line():
        drawn = name.grab().toImage()
        return max(sum(drawn.pixelColor(x, y).name() == theme.SEL_TEXT.lower() for x in range(drawn.width()))
                   for y in range(drawn.height()))

    move_mouse_to(window._canvas)
    plain = longest_line()
    move_mouse_to(name)
    assert longest_line() > max(plain, 0.8 * name.width() - 6)
    move_mouse_to(window._canvas)
    assert longest_line() == plain


def test_sixty_links_scroll_down_and_not_sideways(small):  # noqa: F811
    window, details = small, small._details
    crowded(window)
    select(window, ("Middle",))
    for to, width in ((0, 260), (280, 280), (900, 420)):
        drag_edge(window, to)
        assert details.width() == width
        coming, going = rows(window)
        assert (len(coming), len(going)) == (20, 40)
        bar = details._scroll.verticalScrollBar()
        assert bar.maximum() > 0 == details._scroll.horizontalScrollBar().maximum()
        room = details._scroll.viewport()
        assert details._scroll.widget().width() == room.width()
        for row in (row for one in lists(window) for row in one.rows):
            assert row.other.shown().endswith("…") and row.other.shown().startswith("A")
            assert len(row.other.toolTip().partition(".")[0]) == 60
            assert row.here.shown() == row.here.text()      # there is room for that
            parts = [row.here, row.other, row.remove]
            assert all(0 <= part.mapTo(room, QPoint()).x() for part in parts)
            assert all(left.geometry().right() < right.x() for left, right in zip(parts, parts[1:]))
            assert row.remove.mapTo(room, QPoint(row.remove.width(), 0)).x() <= room.width()
    last = lists(window)[1].rows[-1].remove
    details._scroll.ensureWidgetVisible(last)
    assert rect_in(window, details).contains(rect_in(window, last))


def test_an_input_with_a_long_name_leaves_room_for_the_other_element(small):  # noqa: F811
    window, name = small, "R" * 60
    show(window, Constant(name), Expression("Runoff", name))
    drag_edge(window, 0)
    select(window, ("Runoff",))
    rows(window)
    row = lists(window)[0].rows[0]
    assert row.here.shown().endswith("…") and row.other.shown().endswith("…")
    assert row.here.toolTip() == row.other.toolTip() == name
    assert abs(row.here.width() - row.other.width()) <= 2


# ── A click on a name ─────────────────────────────────────────────────────────

def test_a_click_on_a_name_shows_that_element(window):
    basin(window)
    element(window, "Chart").position = (6000.0, 3000.0)
    window._after_edit()
    window._canvas.zoom_reset()
    window._canvas.centerOn(item(window, "Lake"))
    select(window, ("Lake",))
    fill(box(window, "initial_storage"), "42", leave_with=None)
    count = steps(window)
    assert not in_view(window, "Chart") and element(window, "Lake").initial_storage == 10.0

    click(window, row_of(window, "storage", "Chart.series_2").other)
    assert window._selected_elements() == [element(window, "Chart").id]
    assert len(window._scene.selectedItems()) == 1 and in_view(window, "Chart")
    assert pages(window) == ["element"] and values(window).name_box.text() == "Chart"
    assert element(window, "Lake").initial_storage == 42.0 and steps(window) == count + 1
    assert rows(window) == ([("series_1", "Lake.overflow"), ("series_2", "Lake.storage")], [])


def no_limit(window):
    return rect_in(window, editor(window, "upper_bound").findChild(QCheckBox)).center()


def arrow_up(window):
    number = rect_in(window, box(window, "upper_bound"))
    return QPoint(number.right() - 9, number.top() + number.height() // 4)


@pytest.mark.parametrize("target", [no_limit, arrow_up])
@pytest.mark.parametrize("at_once, further", [(True, 0), (False, 0), (False, 1), (False, 2)])
def test_a_double_click_on_a_name_changes_nothing_there(small, target, at_once, further):  # noqa: F811
    """
    Nor does a triple click. The second press comes at once, or when the new page has been drawn. What
    stands under the mouse there would take a click.
    """
    window, lake = small, "L" * 60
    show(window, Constant("Rain"), WaterStore(lake, 10.0, 5.0, 100.0),
         *(Expression(f"Z{n:02}", "Rain") for n in range(40)))
    editing.link(window._graph, element(window, "Rain").id, "value", element(window, lake).id, "inflow")
    window._after_edit()
    select(window, (lake,))
    rows(window)
    place = target(window)
    before, count, number = state(window), steps(window), box(window, "upper_bound").text()

    def turn_to_rain():
        """With the name of the store where that part of its page was."""
        select(window, ("Rain",))
        rows(window)
        name, bar = row_of(window, "value", f"{lake}.inflow").other, window._details._scroll.verticalScrollBar()
        bar.setValue(bar.value() + rect_in(window, name).center().y() - place.y())
        QApplication.processEvents()
        assert window.childAt(place) is name

    turn_to_rain()
    window._canvas.setFocus()
    if at_once:
        QTest.mouseDClick(window.windowHandle(), LEFT, pos=place)
        QApplication.processEvents()
    else:
        QTest.mouseClick(window.windowHandle(), LEFT, pos=place)
        rows(window)
        assert target(window) == place
        second_press(window, place)
        for _ in range(further):
            press_at(window, place)
    assert values(window).name_box.text() == lake
    assert state(window) == before and steps(window) == count
    assert box(window, "upper_bound").text() == number and window._canvas.hasFocus()

    # A click that is not the second one of these works
    QTest.mouseClick(window.windowHandle(), LEFT, pos=place)
    assert state(window) != before or box(window, "upper_bound").hasFocus()


def test_a_double_click_elsewhere_works_after_a_row(small):  # noqa: F811
    window = small
    basin(window)
    editing.describe(window._graph, element(window, "Runoff").id, "Steep hills")
    window._after_edit()
    select(window, ("Lake",))
    click(window, row_of(window, "inflow", "Runoff").other)
    rows(window)
    text = values(window).description_box
    place = text.viewport().mapTo(window, text.cursorRect(text.textCursor()).center() + QPoint(8, 0))
    QTest.mouseDClick(window.windowHandle(), LEFT, pos=place)
    assert text.textCursor().selectedText() == "Steep"


# ── The button ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("of, here, other", [
    ("Lake", "overflow", "Chart.series_1"),
    ("Lake", "inflow", "Runoff"),
    ("Rain", "value", "Runoff"),        # which the formula of Runoff names
    ("Runoff", "Rain", "Rain"),
])
def test_the_button_removes_the_link_in_one_step(window, qtbot, of, here, other):
    basin(window)
    select(window, (of,))
    rows(window)
    row = row_of(window, here, other)
    link_id, before, count = row.line.link_id, state(window), steps(window)

    window._scene.clearSelection()
    window._scene.connection_items[link_id].setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    as_on_the_canvas = state(window)
    assert as_on_the_canvas != before
    window._act_undo.trigger()
    assert state(window) == before

    select(window, (of,))
    shown = rows(window)
    click(window, row_of(window, here, other).remove)
    assert state(window) == as_on_the_canvas and link_id not in window._graph.connections
    assert steps(window) == count + 1
    assert window._selected_elements() == [element(window, of).id] and window._canvas.hasFocus()
    assert (here, other) not in sum(rows(window), [])
    assert_in_step(window)

    window._act_undo.trigger()
    assert state(window) == before and rows(window) == shown
    window._act_redo.trigger()
    assert state(window) == as_on_the_canvas and (here, other) not in sum(rows(window), [])


def test_a_double_click_removes_one_link(small, qtbot):  # noqa: F811
    """After the first click the button of the next row comes under the mouse, and gets the second."""
    window = small
    basin(window)
    select(window, ("Lake",))
    rows(window)
    upper, lower = (row.remove for row in lists(window)[1].rows)
    place, count = rect_in(window, upper), steps(window)
    click(window, upper)
    qtbot.waitUntil(lambda: rect_in(window, lower) == place)
    second_press(window, place.center())
    assert rows(window)[1] == [("overflow", "Chart.series_1")] and steps(window) == count + 1
    click(window, lower)
    assert rows(window)[1] == []


def test_what_is_typed_is_set_before_the_link_goes(window):
    basin(window)
    select(window, ("Lake",))
    count = steps(window)
    fill(box(window, "initial_storage"), "42", leave_with=None)
    click(window, row_of(window, "inflow", "Runoff").remove)
    assert element(window, "Lake").initial_storage == 42.0 and steps(window) == count + 2
    assert rows(window)[0] == []
    window._act_undo.trigger()
    assert rows(window)[0] == [("inflow", "Runoff")] and element(window, "Lake").initial_storage == 42.0

    fill(box(window, "upper_bound"), "-5", leave_with=None)
    click(window, row_of(window, "inflow", "Runoff").remove)
    assert rows(window)[0] == [] and element(window, "Lake").upper_bound == 100.0 and reason(window, "upper_bound")


def test_a_link_that_goes_with_what_is_typed(window):
    """A new formula takes the link away before the button does."""
    basin(window)
    select(window, ("Runoff",))
    count = steps(window)
    fill(box(window, "formula"), "3", leave_with=None)
    click(window, row_of(window, "Rain", "Rain").remove)
    assert element(window, "Runoff").formula == "3" and rows(window) == ([], [("value", "Lake.inflow")])
    assert steps(window) == count + 1


def test_a_link_can_be_removed_during_a_run(held_run, window, qtbot):
    basin(window)
    select(window, ("Lake",))
    window._act_run.trigger()
    assert window._sim_thread is not None
    click(window, row_of(window, "overflow", "Chart.series_1").remove)
    assert ("overflow", "Chart.series_1") not in rows(window)[1]
    held_run.set()
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)


# ── The keyboard ──────────────────────────────────────────────────────────────

def test_the_tab_key_goes_through_the_rows(small):  # noqa: F811
    window = small
    basin(window)
    select(window, ("Lake",))
    editing.link(window._graph, element(window, "Rain").id, "value", element(window, "Lake").id, "outflow")
    window._after_edit()        # a row that comes later has its place in the order too
    rows(window)
    holder = values(window).in_tab_order()[-1]
    holder.setFocus()
    order = [part for one in lists(window) for row in one.rows for part in (row.other, row.remove)]
    assert len(order) == 8
    for part in order:
        QTest.keyClick(window.focusWidget(), TAB)
        assert window.focusWidget() is part
        assert rect_in(window, window._details._scroll).contains(rect_in(window, part))
    QTest.keyClick(part, TAB)
    assert window._bottom_line.isAncestorOf(window.focusWidget())
    QTest.keyClick(window.focusWidget(), TAB, BACK)
    assert window.focusWidget() is part


@pytest.mark.parametrize("key", [ENTER, Qt.Key.Key_Enter, SPACE])
def test_the_keys_of_a_row(window, key):
    basin(window)
    select(window, ("Lake",))
    rows(window)
    button = row_of(window, "storage", "Chart.series_2").remove
    button.setFocus()
    QTest.keyClick(button, key)
    assert rows(window)[1] == [("overflow", "Chart.series_1")]
    assert row_of(window, "overflow", "Chart.series_1").remove.hasFocus()

    name = row_of(window, "overflow", "Chart.series_1").other
    name.setFocus()
    QTest.keyClick(name, key)
    QApplication.processEvents()
    assert values(window).name_box.text() == "Chart" and window._canvas.hasFocus()


@pytest.mark.parametrize("part", ["other", "remove"])
@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_delete_on_a_row_removes_its_link_and_not_the_element(window, part, key):
    basin(window)
    select(window, ("Lake",))
    coming, going = rows(window)
    fill(box(window, "initial_storage"), "42")
    count, elements = steps(window), set(window._graph.elements)
    holder = getattr(row_of(window, "inflow", "Runoff"), part)
    holder.setFocus()
    QTest.keyClick(window.windowHandle(), key)      # through the shortcuts of the window
    assert rows(window) == ([], going) and set(window._graph.elements) == elements
    assert steps(window) == count + 1 and lists(window)[0].nothing.hasFocus()
    assert window._selected_elements() == [element(window, "Lake").id]
    repeat(window, key)     # the key is still held
    assert set(window._graph.elements) == elements and steps(window) == count + 1
    window._act_undo.trigger()
    assert rows(window) == (coming, going)


@pytest.mark.parametrize("part, key", [
    ("remove", Qt.Key.Key_Delete), ("remove", Qt.Key.Key_Backspace), ("remove", ENTER), ("remove", SPACE),
    ("other", Qt.Key.Key_Delete), ("other", Qt.Key.Key_Backspace),      # the others go to the element there
])
def test_the_keyboard_stays_in_the_list_after_a_key_removes_a_link(look, window, part, key):
    """A key that is pressed again removes the next link at most, and never the element."""
    basin(window)
    editing.link(window._graph, element(window, "Lake").id, "deficit", element(window, "Chart").id, "series_3")
    window._after_edit()
    select(window, ("Lake",))

    def outputs():
        """The chart numbers its series anew when a link goes."""
        return [here for here, _ in rows(window)[1]]

    coming, going = rows(window)[0], outputs()
    assert going == ["storage", "overflow", "deficit"]
    count, held = steps(window), lists(window)[1]
    getattr(held.rows[0], part).setFocus()
    for n in (1, 2, 3):
        QTest.keyClick(window.windowHandle(), key)
        assert rows(window)[0] == coming and outputs() == going[n:] and steps(window) == count + n
        assert window.focusWidget() is (getattr(held.rows[0], part) if held.rows else held.nothing)
        if key != SPACE:        # which works when it is let go
            repeat(window, key)
            assert outputs() == going[n:]
    before = state(window)
    for again in (key, key, Qt.Key.Key_Delete, Qt.Key.Key_Backspace, ENTER, SPACE):
        QTest.keyClick(window.windowHandle(), again)
        repeat(window, again)
        assert state(window) == before and steps(window) == count + 3
        assert held.nothing.hasFocus() and element(window, "Lake") is not None
        assert not window._canvas._space_held


@pytest.mark.parametrize("part", ["remove", "other"])
def test_after_the_last_row_the_one_before_it_has_the_keyboard(small, part):  # noqa: F811
    window = small
    crowded(window)
    select(window, ("Middle",))
    rows(window)
    going = lists(window)[1]
    getattr(going.rows[-1], part).setFocus()
    before = going.rows[-2]
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Delete)
    rows(window)
    assert going.rows[-1] is before and window.focusWidget() is getattr(before, part)
    assert rect_in(window, window._details._scroll).contains(rect_in(window, before))


def test_the_grey_line_with_the_keyboard(look, window):
    basin(window)
    select(window, ("Lake",))
    rows(window)
    coming, going = lists(window)
    line = coming.nothing
    coming.rows[0].remove.setFocus()
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Delete)
    rows(window)

    def behind():
        return line.grab().toImage().pixelColor(line.width() - 2, 2).name()

    assert line.hasFocus() and behind() == theme.SEL_TINT.lower()
    QTest.keyClick(line, TAB)
    assert window.focusWidget() is going.rows[0].other and behind() != theme.SEL_TINT.lower()
    QTest.keyClick(window.focusWidget(), TAB, BACK)     # it is not in the order of the Tab key
    assert values(window).isAncestorOf(window.focusWidget())

    going.rows[0].other.setFocus()
    line.setFocus()
    window._act_undo.trigger()
    assert rows(window)[0] == [("inflow", "Runoff")] and window._canvas.hasFocus()


def test_a_removal_that_does_nothing_leaves_the_keyboard(window, monkeypatch):
    basin(window)
    select(window, ("Lake",))
    before = rows(window)
    monkeypatch.setattr(editing, "delete", lambda *_: None)
    button = row_of(window, "storage", "Chart.series_2").remove
    button.setFocus()
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Delete)
    assert rows(window) == before and button.hasFocus()


# ── It follows the model ──────────────────────────────────────────────────────

def test_the_rows_follow_the_model(window, qtbot):
    basin(window)
    select(window, ("Lake",))
    before = rows(window)
    draw_link(window, qtbot, "Rain", "value", "Lake", "outflow")
    select(window, ("Lake",))
    assert rows(window) == ([("inflow", "Runoff"), ("outflow", "Rain")], before[1])

    kept = row_of(window, "inflow", "Runoff")
    window._on_element_edited(editing.rename(window._graph, element(window, "Runoff").id, "Creek"), "Runoff")
    assert rows(window)[0] == [("inflow", "Creek"), ("outflow", "Rain")]
    assert row_of(window, "inflow", "Creek") is kept and kept.other.toolTip() == "Creek"
    window._act_undo.trigger()
    assert rows(window)[0] == [("inflow", "Runoff"), ("outflow", "Rain")]
    window._act_undo.trigger()
    assert rows(window) == before
    window._act_redo.trigger()
    assert rows(window)[0] == [("inflow", "Runoff"), ("outflow", "Rain")]


def test_a_row_that_goes_gives_the_keyboard_to_the_canvas(window):
    """The next row must not get it: a key that is pressed twice would remove that link too."""
    basin(window)
    select(window, ("Lake",))
    rows(window)
    row = row_of(window, "storage", "Chart.series_2")
    row.remove.setFocus()
    editing.delete(window._graph, (), [row.line.link_id])
    window._after_edit()
    assert rows(window)[1] == [("overflow", "Chart.series_1")] and window._canvas.hasFocus()


def test_sixty_links_are_shown_in_less_than_50_ms(real_font, window):
    crowded(window)
    for n in range(139):
        window._graph.add_element(window._create_element_of_type("Constant", (150.0 * (n % 20), 60.0 * (n // 20 + 2))))
    window._after_edit()
    assert window._graph.element_count == 200
    card, times = item(window, "Middle"), []
    for _ in range(5):
        select(window, ("Constant_1",))     # no row stays from the last time
        assert rows(window) == ([], [])
        window._scene.clearSelection()
        QApplication.processEvents()
        start = time.perf_counter()
        card.setSelected(True)
        QApplication.processEvents()
        times.append(time.perf_counter() - start)
        assert [len(one.rows) for one in lists(window)] == [20, 40]
    print([f"{1000 * taken:.0f} ms" for taken in times])
    assert min(times) < 0.05, times
