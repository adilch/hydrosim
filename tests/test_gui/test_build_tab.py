"""
The Build tab: a button for every element, which adds it by a click, by a key, from the menu of a
folded group, or where the mouse drops it. And the place that a new card gets.
"""
import itertools
import random

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QPoint, QPointF, QSizeF, Qt, QTimer
from PyQt6.QtGui import QDrag, QDragEnterEvent, QDragMoveEvent, QDropEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QToolButton

from hydrosim.gui import catalogue
from hydrosim.gui.canvas.element_item import ElementItem, card_size
from hydrosim.gui.canvas.scene import HydroScene
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.elements import ELEMENT_TYPES, Constant, Pool, Switch
from tests.test_gui.conftest import (
    LEFT, add_by_click, assert_in_step, click_in_menu, edit, element, element_button, item,
    move_mouse_to, no_dialog, open_example, place, press, run_state, state, text_field,
)
from tests.test_gui.test_look import colour_of
from tests.test_gui.test_ribbon import click, menu_opened_by, tooltip
from tests.test_gui.test_undo import HAWKESBURY, undo

GREEN, BLUE, VIOLET, ORANGE = "#4caf82", "#2e86c1", "#7650be", "#e8633a"
COLOURS = {
    "Constant": GREEN, "TimeSeries": GREEN, "LookupTable": GREEN, "Schedule": GREEN, "RandomValue": GREEN,
    "RainGenerator": GREEN,
    "WaterStore": BLUE, "Reservoir": BLUE, "RunningTotal": BLUE, "Pool": BLUE,
    "Lag": VIOLET, "Sum": VIOLET, "Splitter": VIOLET, "Allocator": VIOLET, "Routing": BLUE,
    "Expression": VIOLET, "Selector": VIOLET, "Switch": VIOLET, "Peak": VIOLET,
    "TimeHistoryResult": ORANGE,
}


def drawn_in(icon):
    return colour_of(icon.pixmap(40, 40))


def row(window):
    """The buttons below the tabs, from left to right, without Tidy up, which is no element."""
    shown = [button for button in window._ribbon.findChildren(QToolButton)
             if button.isVisible() and button.mapTo(window._ribbon, QPoint()).y() >= 32
             and button.defaultAction() is not window._act_tidy]
    return sorted(shown, key=lambda button: button.x())


def middle_of_view(window):
    canvas = window._canvas
    return canvas.mapToScene(canvas.viewport().rect().center())


def seen(window):
    """What can be seen of the canvas."""
    return window._canvas.mapToScene(window._canvas.viewport().rect()).boundingRect()


def cards(window):
    return list(window._scene.element_items.values())


def outline(card):
    """Of the card itself, without its shadow and its dots, on the canvas."""
    return card.mapRectToScene(card._card_rect())


def touching(outlines):
    """The pairs of cards that overlap, or that have an edge in common."""
    return [(a, b) for a, b in itertools.combinations(outlines, 2)
            if a.left() <= b.right() and b.left() <= a.right() and a.top() <= b.bottom() and b.top() <= a.bottom()]


@pytest.fixture
def wide(real_font, window):
    """The window with the look of the app, where every element has its button."""
    window.resize(2400, 900)
    window._ribbon.show_tab("Build")
    assert len(row(window)) == len(catalogue.ENTRIES)
    return window


@pytest.fixture
def usual(real_font, window):
    """The window as it opens, with the look of the app: some groups have their buttons, others are folded."""
    window._ribbon.show_tab("Build")
    assert element_button(window, "Constant") and folded(window)
    return window


@pytest.fixture
def narrow(real_font, window):
    """The smallest window, in which groups are folded."""
    window.resize(1024, 700)
    window._ribbon.show_tab("Build")
    return window


# ── What there is ─────────────────────────────────────────────────────────────

def test_build_is_the_tab_at_the_start(window):
    tabs = window._ribbon._tabs
    assert [tabs.tabText(n) for n in range(tabs.count())] == ["Home", "Build", "Run", "Results", "View"]
    assert window._ribbon.current == "Build" and window._ribbon.row_shown


def test_the_canvas_begins_at_the_left_edge(window):
    for canvas in (window._canvas, window._canvas.viewport()):
        assert canvas.mapTo(window, QPoint()).x() == 0 and canvas.width() == window.width() - window._details.width()


def test_every_element_has_its_button(wide):
    """In the groups and the order of the catalogue."""
    assert [button.text() for button in row(wide)] == [
        "Constant", "Time Series", "Lookup Table", "Schedule", "Random Value", "Rain Generator",
        "Water Store", "Reservoir", "Running Total", "Pool",
        "Lag", "Sum", "Splitter", "Allocator", "Routing",
        "Expression", "Selector", "Switch", "Peak",
        "Time History"]
    for button in row(wide):
        assert button.width() >= button.sizeHint().width() and button.height() >= button.sizeHint().height()
        assert button.parentWidget().rect().contains(button.geometry())
    groups = [[button.entry for button in items] for items, _ in wide._ribbon._rows["Build"]._groups[:-1]]
    assert groups == [[entry for entry in catalogue.ENTRIES if entry.group == name] for name in catalogue.GROUPS]


def test_the_colour_of_an_element(wide):
    """It is the one of its category, on the button as on its card."""
    assert COLOURS.keys() == ELEMENT_TYPES.keys()
    for button in row(wide):
        kind = button.entry.type_name
        assert drawn_in(button.icon()) == COLOURS[kind] == button.entry.colour.lower(), kind
        card = ElementItem(ELEMENT_TYPES[kind]("One"))
        assert card._colour.name() == COLOURS[kind]
        assert {dot._cat_colour.name() for dot in card.childItems()} == {COLOURS[kind]}


def test_the_tooltip_says_what_the_element_is(wide):
    for button in row(wide):
        assert tooltip(button) == button.entry.description


def test_the_button_under_the_mouse_has_one_colour(wide):
    button = element_button(wide, "TimeSeries")
    middle = button.height() // 2
    around = [QPoint(4, middle), QPoint(button.width() - 5, middle), QPoint(button.width() // 2, 3)]

    def behind():
        drawn = button.grab().toImage()
        ratio = drawn.devicePixelRatio()
        return {drawn.pixelColor((place * ratio)).name() for place in around}

    plain = behind()
    move_mouse_to(button)
    assert button.underMouse() and len(behind()) == 1 and behind() != plain


# ── A click ───────────────────────────────────────────────────────────────────

def test_a_click_adds_the_element(wide, qtbot):
    wide._canvas.zoom_in()
    wide._canvas.centerOn(300, -200)
    middle, before = middle_of_view(wide), state(wide)
    with no_dialog():
        click(element_button(wide, "Constant"))
    (card,) = cards(wide)
    assert wide._scene.selectedItems() == [card] and card.element.name == "Constant_1"
    centre = outline(card).center()
    assert abs(centre.x() - middle.x()) <= 10 and abs(centre.y() - middle.y()) <= 10
    assert card.x() % 20 == card.y() % 20 == 0
    assert_in_step(wide)

    after = state(wide)
    undo(wide, qtbot)
    assert state(wide) == before and not wide._act_undo.isEnabled()
    wide._act_redo.trigger()
    assert state(wide) == after


def test_a_value_in_the_panel_is_a_step_of_its_own(usual, qtbot):
    new = add_by_click(usual, "Constant")
    edit(usual, new.name, value=7.0)
    assert new.value == 7.0
    undo(usual, qtbot)
    assert element(usual, "Constant_1").value != 7.0
    undo(usual, qtbot)
    assert usual._graph.element_count == 0 and not usual._act_undo.isEnabled()


def test_the_new_element_alone_is_selected(usual, qtbot):
    """And its name has the keyboard, wherever that was."""
    open_example(usual, HAWKESBURY)
    for card in cards(usual):
        card.setSelected(True)
    next(iter(usual._scene.connection_items.values())).setSelected(True)
    text_field(usual)
    new, count = add_by_click(usual, "Pool"), usual._graph.element_count
    assert usual._scene.selectedItems() == [item(usual, new.name)]
    assert QApplication.focusWidget() is usual._details._values.name_box
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Escape)
    assert QApplication.focusWidget() is usual._canvas
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Delete)
    assert element(usual, new.name) is None and usual._graph.element_count == count - 1


def test_the_window_ends_well_with_an_element_selected(usual, qtbot):
    """The scene is deleted after the window was closed, and then still tells that its selection has changed."""
    add_by_click(usual, "Constant")
    usual._saved_state = usual._history.current
    with qtbot.capture_exceptions() as errors:
        assert usual.close()
        sip.delete(usual._scene)
    assert errors == []


@pytest.mark.parametrize("zoom", [0.4, 1.0, 2.0])
def test_ten_clicks_give_ten_cards_that_do_not_touch(usual, zoom):
    usual._canvas._zoom_by(zoom)
    for n in range(1, 11):
        new = add_by_click(usual, "Constant")
        assert len(cards(usual)) == n
        assert not touching(map(outline, cards(usual)))
        assert seen(usual).contains(outline(item(usual, new.name)))
        assert usual._canvas.transform().m11() == pytest.approx(zoom)
    assert all(card.x() % 20 == card.y() % 20 == 0 for card in cards(usual))
    assert_in_step(usual)


def test_every_kind_of_card_finds_its_place(usual):
    """Their widths are not the same. The example has cards that lie off the grid as well."""
    open_example(usual, HAWKESBURY)
    usual._canvas.zoom_to_fit()
    item(usual, "PET").element.position = (-333.25, 87.5)
    usual._after_edit()
    before = len(touching(map(outline, cards(usual))))
    for kind in ELEMENT_TYPES:
        new = item(usual, add_by_click(usual, kind).name)
        assert card_size(new.element) == outline(new).size()
        assert len(touching(map(outline, cards(usual)))) == before, kind
    assert {outline(card).width() for card in cards(usual)} >= {120, 140, 160, 180}


def test_the_view_stays_where_it_is_if_the_card_can_be_seen(usual):
    usual._canvas.centerOn(-700, 420)
    before = seen(usual)
    for _ in range(3):
        add_by_click(usual, "Constant")
    assert seen(usual) == before


def dialogs_opened_by(act):
    """How many dialogs open during act() and just after it. Each is cancelled, or act() would never end."""
    opened = []

    def cancel():
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            opened.append(dialog)
            dialog.reject()

    window, timer = QApplication.activeWindow(), QTimer()
    timer.timeout.connect(cancel)
    timer.start(0)
    act()
    QTest.qWait(20)
    timer.stop()
    window.activateWindow()     # as in in_dialog()
    return len(opened)


def test_a_double_click_adds_one_element(wide):
    """As it was needed in the list that the tab has replaced."""
    assert dialogs_opened_by(lambda: click(element_button(wide, "Sum"), double=True)) == 0
    assert [card.element.name for card in cards(wide)] == ["Sum_1"]
    add_by_click(wide, "Sum")       # the next click counts again
    assert len(cards(wide)) == 2


def test_the_space_bar_adds_the_element(wide, qtbot):
    element_button(wide, "Reservoir").setFocus()
    assert QApplication.focusWidget() is element_button(wide, "Reservoir")
    with no_dialog():
        qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Space)
    assert [card.element.name for card in wide._scene.selectedItems()] == ["Reservoir_1"]
    assert QApplication.focusWidget() is wide._details._values.name_box
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Escape)
    assert QApplication.focusWidget() is wide._canvas
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Delete)
    assert wide._graph.element_count == 0


def test_elements_can_be_added_during_a_run(usual, qtbot, held_run):
    open_example(usual, HAWKESBURY)
    count = usual._graph.element_count
    press(usual, qtbot, Qt.Key.Key_F5)
    assert usual._sim_thread is not None
    assert add_by_click(usual, "Peak").name == "Peak_1"
    assert usual._sim_thread is not None and usual._graph.element_count == count + 1
    held_run.set()
    qtbot.waitUntil(usual._act_run.isEnabled, timeout=20_000)
    assert usual._graph.element_count == count + 1 and run_state(usual) == "Results out of date"


# ── In the smallest window ────────────────────────────────────────────────────

def folded(window):
    return [button for button in row(window) if button.action.menu() is not None]


def test_every_element_can_be_reached_in_the_smallest_window(narrow):
    assert narrow.width() == 1024 and folded(narrow)
    reached, buttons = [], row(narrow)
    for button in buttons:
        left = button.mapTo(narrow, QPoint()).x()
        assert 0 <= left and left + button.width() <= 1024
        assert button.width() >= button.sizeHint().width()
        reached += [entry.text() for entry in button.action.menu().actions()] if button in folded(narrow) else [
            button.text()]
    assert reached == [entry.label for entry in catalogue.ENTRIES]


def test_a_folded_group(narrow, qtbot):
    """It has the icon of its first element, and both have the colour of the category."""
    for button in folded(narrow):
        entries = [entry for entry in catalogue.ENTRIES if entry.group == button.text()]
        assert drawn_in(button.icon()) == COLOURS[entries[0].type_name]
        menu = menu_opened_by(lambda: click(button), qtbot)
        assert button.icon().pixmap(40, 40).toImage() == menu.actions()[0].icon().pixmap(40, 40).toImage()
        assert [(entry.text(), entry.toolTip()) for entry in menu.actions()] == [
            (entry.label, entry.description) for entry in entries]
        assert menu.toolTipsVisible()
        assert [drawn_in(entry.icon()) for entry in menu.actions()] == [
            COLOURS[entry.type_name] for entry in entries]


def test_a_click_in_the_menu_of_a_folded_group(narrow):
    """It does the same as a click on the button."""
    group  = next(button for button in folded(narrow) if button.text() == "Formulas and logic")
    switch = next(entry for entry in group.action.menu().actions() if entry.text() == "Switch")
    middle = middle_of_view(narrow)
    group.setFocus()        # as after a way with the Tab key
    assert group.hasFocus()
    with no_dialog():
        click_in_menu(group, switch)
    (card,) = cards(narrow)
    assert card.element.name == "Switch_1" and card.isSelected()
    centre = outline(card).center()
    assert abs(centre.x() - middle.x()) <= 10 and abs(centre.y() - middle.y()) <= 10
    assert QApplication.focusWidget() is narrow._details._values.name_box


# ── A drag ────────────────────────────────────────────────────────────────────

class Drags:
    """
    Stands in for the part of a drag that the system does, which the platform of the tests does
    not have: what is done between the start of a drag and its end.
    """

    def __init__(self, window):
        self.window = window
        self.goal: QPoint | None = None     # where in the canvas the mouse lets go, None if nowhere
        self.seen:  list[QDrag] = []
        self.looks: list[tuple] = []        # the button during the drag: whether down or under the mouse

    def exec(self, drag, *_):
        button = drag.source()
        self.seen.append((drag.pixmap(), drag.hotSpot(), button))
        self.looks.append((button.isDown(), button.underMouse()))
        if self.goal is None:
            return Qt.DropAction.IgnoreAction
        viewport, about = self.window._canvas.viewport(), (
            Qt.DropAction.CopyAction, drag.mimeData(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        for event in (QDragEnterEvent(self.goal, *about), QDragMoveEvent(self.goal, *about),
                      QDropEvent(QPointF(self.goal), *about)):
            event.ignore()
            QApplication.sendEvent(viewport, event)
            assert event.isAccepted()
        return Qt.DropAction.CopyAction


@pytest.fixture
def drags(wide, monkeypatch):
    stand_in = Drags(wide)
    monkeypatch.setattr(QDrag, "exec", lambda drag, *about: stand_in.exec(drag, *about))
    return stand_in


def drag_away(button, by=QPoint(4, 40)):
    """Take a button with the mouse and move it, without letting go."""
    start = button.rect().center()
    QTest.mousePress(button, LEFT, pos=start)
    for part in (1, 2, 3, 4):
        QTest.mouseMove(button, start + by * part / 4)
        QApplication.processEvents()


@pytest.mark.parametrize("on_a_card", [False, True])
def test_a_drop_puts_the_element_where_the_mouse_lets_go(wide, qtbot, drags, on_a_card):
    """At the nearest place of the grid."""
    if on_a_card:
        editing.add(wide._graph, Constant("Rain", position=(-300.0, -100.0)))
        wide._after_edit()
        wide._start_model(wide._graph, wide._sim_settings, saved=True)
    before = state(wide)
    wide._canvas.zoom_in()
    wide._canvas.centerOn(-200, -100)
    drags.goal = wide._canvas.mapFromScene(-287.0, -61.0)
    assert wide._canvas.viewport().rect().contains(drags.goal)
    place = wide._canvas.mapToScene(drags.goal)
    text_field(wide)        # it has the keyboard until the drop
    with no_dialog():
        drag_away(element_button(wide, "Pool"))
    new = item(wide, "Pool_1")
    assert abs(new.x() - place.x()) <= 10 and abs(new.y() - place.y()) <= 10
    assert new.x() % 20 == new.y() % 20 == 0 and len(cards(wide)) == 1 + on_a_card
    assert wide._scene.selectedItems() == [new]
    assert QApplication.focusWidget() is wide._details._values.name_box
    assert_in_step(wide)
    undo(wide, qtbot)
    assert state(wide) == before and not wide._act_undo.isEnabled()


def test_a_drag_that_is_dropped_nowhere_adds_nothing(wide, drags):
    """It ends with Escape, or outside the canvas. A press that has become a drag is no click."""
    button = element_button(wide, "Constant")
    plain = wide.grab().toImage()
    drag_away(button)
    assert len(drags.seen) == 1 and drags.looks == [(False, False)]
    assert not button.isDown() and not button.underMouse()

    # The mouse may still be held, and come back to the button
    QTest.mouseMove(button, button.rect().center())
    assert not button.isDown()
    QTest.mouseRelease(button, LEFT)
    QApplication.processEvents()
    assert cards(wide) == [] and not wide._modified and len(drags.seen) == 1
    move_mouse_to(wide._canvas)
    assert wide.grab().toImage() == plain
    add_by_click(wide, "Constant")      # the next click counts again
    assert len(cards(wide)) == 1


def test_a_hand_that_shakes_makes_a_click(wide, drags):
    button = element_button(wide, "Constant")
    start  = button.rect().center()

    def click_with_a_move():
        QTest.mousePress(button, LEFT, pos=start)
        QTest.mouseMove(button, start + QPoint(2, 3))
        QTest.mouseRelease(button, LEFT, pos=start + QPoint(2, 3))

    with no_dialog():
        click_with_a_move()
    assert len(cards(wide)) == 1 and drags.seen == []


def test_what_is_under_the_mouse_during_a_drag(wide, drags):
    """The button, half transparent, held where the mouse has taken it."""
    button = element_button(wide, "Constant")
    drag_away(button)
    (picture, held_at, source), = drags.seen
    assert source is button and held_at == button.rect().center()
    assert picture.deviceIndependentSize().toSize() == button.size()
    drawn = picture.toImage()
    points = [drawn.pixelColor(x, y) for x in range(drawn.width()) for y in range(drawn.height())]
    assert {point.alpha() for point in points} <= {127, 128}
    solid = {tuple(point.getRgb()[:3]) for point in points}
    icon, word = (76, 175, 130), (26, 26, 46)       # green, and the colour of text
    for colour in (icon, word):
        assert any(max(abs(a - b) for a, b in zip(colour, point)) <= 40 for point in solid)


# ── The place of a new card ───────────────────────────────────────────────────

def scene_with(*elements):
    scene = HydroScene()
    for one in elements:
        scene.add_element(one)
    return scene


def nearest_by_trying(scene, near, new):
    """How far the nearest free place is, found by laying the card on every one."""
    size, best = card_size(new), None
    taken = [card.sceneBoundingRect() for card in scene.element_items.values()]
    card  = ElementItem(new)
    for x in range(-2000, 2001, 20):
        for y in range(-1500, 1501, 20):
            whole = card.boundingRect().translated(x, y)
            if not scene.sceneRect().contains(whole) or any(whole.intersects(other) for other in taken):
                continue
            far = QPointF(x + size.width() / 2, y + size.height() / 2) - near
            far = far.x() ** 2 + far.y() ** 2
            best = far if best is None else min(best, far)
    return best


@pytest.mark.parametrize("near", [(0, 0), (133.7, -48.2), (-1990, -1490), (1999, 1499)])
@pytest.mark.parametrize("new", [Constant, Switch, Pool])
def test_a_free_place_is_the_nearest_one(qapp, near, new):
    chance = random.Random(f"{near}{new.__name__}")
    scene  = scene_with(*(
        chance.choice([Constant, Pool, Switch])(f"E{n}", position=(
            near[0] + chance.uniform(-500, 300), near[1] + chance.uniform(-400, 300))) for n in range(9)))
    near, new = QPointF(*near), new("New")
    size  = card_size(new)
    place = scene.free_place(near, size)
    assert place.x() % 20 == place.y() % 20 == 0
    far = place + QPointF(size.width(), size.height()) / 2 - near
    assert far.x() ** 2 + far.y() ** 2 == pytest.approx(nearest_by_trying(scene, near, new))


def test_a_card_lies_around_the_wanted_place(qapp):
    size = QSizeF(200, 100)
    assert scene_with().free_place(QPointF(0, 0), size) in (QPointF(-100, -60), QPointF(-100, -40))
    assert scene_with().free_place(QPointF(7, 13), size) == QPointF(-100, -40)


def test_a_place_can_be_found_on_a_full_canvas(qapp):
    """Where nothing is free, the card lies on others, but where it is looked for."""
    scene = scene_with(*(Constant(f"C{x}_{y}", position=(float(x), float(y)))
                         for x in range(-2000, 2000, 200) for y in range(-1500, 1500, 90)))
    assert scene.free_place(QPointF(7, 13), QSizeF(200, 100)) == QPointF(-100, -40)


def test_the_view_moves_to_a_card_that_would_not_be_seen(usual):
    """It does not zoom."""
    usual._canvas.zoom_reset()
    middle = middle_of_view(usual)
    for n, (x, y) in enumerate(itertools.product(range(-1100, 1101, 210), range(-700, 701, 110))):
        editing.add(usual._graph, Constant(f"C{n}", position=(middle.x() + x, middle.y() + y)))
    usual._after_edit()
    before = seen(usual)
    new = outline(item(usual, add_by_click(usual, "Constant").name))
    assert not before.intersects(new) and seen(usual).contains(new)
    assert seen(usual).size() == before.size() and usual._bottom_line._zoom.text() == "100%"


def test_the_name_is_seen_in_a_view_that_is_lower_than_the_card(wide):
    wide.resize(2400, 700)
    wide._log_dock.show()
    wide.resizeDocks([wide._log_dock], [470], Qt.Orientation.Vertical)
    QApplication.processEvents()
    wide._canvas._zoom_by(2.0)
    card = item(wide, add_by_click(wide, "Switch").name)
    assert seen(wide).height() < card.sceneBoundingRect().height()
    head = outline(card)
    head.setHeight(theme.CARD_NAME_Y + theme.CARD_NAME_H)
    assert seen(wide).contains(head)


def test_a_new_card_keeps_away_from_one_that_is_being_dragged(wide):
    """That one goes back to where it was taken, which looks free while the mouse holds it elsewhere."""
    middle = middle_of_view(wide)
    editing.add(wide._graph, Constant("Rain", position=(middle.x() - 100, middle.y() - 50)))
    wide._after_edit()
    viewport, start = wide._canvas.viewport(), place(wide, item(wide, "Rain"))
    QTest.mousePress(viewport, LEFT, pos=start)
    for step in (20, 200, 400):
        QTest.mouseMove(viewport, start + QPoint(step, 0))
    assert item(wide, "Rain").x() > middle.x() + 200

    button = element_button(wide, "Constant")
    button.setFocus()
    assert button.hasFocus()
    with no_dialog():
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Space)
    QTest.mouseRelease(viewport, LEFT, pos=start + QPoint(400, 0))
    assert item(wide, "Rain").x() == middle.x() - 100 and len(cards(wide)) == 2
    assert not touching(map(outline, cards(wide)))
    assert_in_step(wide)
