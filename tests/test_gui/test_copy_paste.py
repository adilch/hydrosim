"""
Copy and paste of elements: what the two commands do in the window, when they are off, and that
their keys leave text fields alone.
"""
import re
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QPlainTextEdit

import hydrosim
from hydrosim.gui import icons
from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, TimeHistoryResult, WaterStore
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import (
    LEFT, assert_in_step, click_command, element, in_dialog, in_panel, item, log_text, no_dialog, open_example, place,
    press, run_state, state, text_field,
)
from tests.test_gui.test_adding import key, open_box, rain_and_tank, seen, selected, show
from tests.test_gui.test_undo import BLUE_MOUNTAINS, CTRL, HAWKESBURY, redo, results, run, starred, undo, view_place

ICONS  = Path(hydrosim.__file__).parent / "resources" / "icons"
CHOSEN = ("Daily_Rainfall", "RunoffCoeff", "RunoffRate")
COPIES = {f"{name}_2" for name in CHOSEN}


@pytest.fixture
def inner_clipboard(qapp):
    """Text fields copy to the clipboard of Qt's offscreen platform, which nothing else on the machine sees."""
    if QGuiApplication.platformName() != "offscreen":
        pytest.skip("This would write to the clipboard of the person at this machine")


def select(window, *names):
    window._scene.clearSelection()
    for name in names:
        item(window, name).setSelected(True)


def copy(window, *names):
    select(window, *names)
    key(Qt.Key.Key_C, CTRL)


def paste():
    key(Qt.Key.Key_V, CTRL)


def position(window, name):
    return tuple(element(window, name).position)


def moved(window, name, by):
    x, y = position(window, name)
    return x + by, y + by


def why_off(command):
    return "" if command.isEnabled() else command.toolTip().split("\n", 1)[1]


# ── What they do ──────────────────────────────────────────────────────────────

def test_copy_and_paste_of_three_elements(window, boxes):
    open_example(window, HAWKESBURY)
    with no_dialog():
        copy(window, *CHOSEN)
        assert selected(window) == (set(CHOSEN), 0) and not starred(window)
        paste()
    assert window._graph.element_count == 14 and starred(window)
    assert element(window, "RunoffRate_2").formula == "Daily_Rainfall_2 * RunoffCoeff_2"
    assert len(window._graph.get_connections_to(element(window, "RunoffRate_2").id)) == 2
    for name in CHOSEN:
        assert position(window, f"{name}_2") == moved(window, name, 20)
    assert_in_step(window)
    assert selected(window) == (COPIES, 0)      # alone
    assert QApplication.focusWidget() is window._canvas and boxes.shown == []


def test_the_buttons_do_the_same(window):
    open_example(window, HAWKESBURY)
    select(window, *CHOSEN)
    click_command(window, window._act_copy)
    click_command(window, window._act_paste)
    assert selected(window) == (COPIES, 0) and window._graph.element_count == 14
    assert QApplication.focusWidget() is window._canvas
    key(Qt.Key.Key_Delete)      # the copies, and no original
    assert window._graph.element_count == 11 and element(window, "RunoffRate") is not None


def test_one_undo_takes_a_paste_back(window, qtbot):
    open_example(window, HAWKESBURY)
    before = state(window)
    copy(window, *CHOSEN)
    assert not window._act_undo.isEnabled()     # to copy is no step
    paste()
    after = state(window)
    undo(window, qtbot)
    assert state(window) == before and not window._act_undo.isEnabled() and not starred(window)
    assert_in_step(window)
    redo(window, qtbot)
    assert state(window) == after
    assert_in_step(window)
    undo(window, qtbot)
    assert why_off(window._act_paste) == ""     # the copy is kept
    paste()
    assert {name for name in COPIES if element(window, name)} == COPIES


def test_every_paste_lies_further_away(window):
    open_example(window, HAWKESBURY)
    copy(window, "PET")
    for n in (2, 3, 4):
        paste()
        assert position(window, f"PET_{n}") == moved(window, "PET", 20 * (n - 1))
        assert selected(window) == ({f"PET_{n}"}, 0)
    copy(window, "PET")     # begins anew
    paste()
    assert position(window, "PET_5") == moved(window, "PET", 20)
    copy(window, "PET_4")
    paste()
    assert position(window, "PET_6") == moved(window, "PET_4", 20)


def test_a_copy_of_a_card_that_is_not_on_the_grid(window):
    show(window, Constant("Rain", position=(13.5, -7.0)))
    copy(window, "Rain")
    paste()
    assert position(window, "Rain_2") == (33.5, 13.0)
    assert_in_step(window)


def test_a_copy_is_of_the_moment(window, qtbot):
    """What changes afterwards does not change it, and nor does another selection."""
    open_example(window, HAWKESBURY)
    copy(window, "RunoffCoeff")
    value, there = element(window, "RunoffCoeff").value, position(window, "RunoffCoeff")
    editing.move(window._graph, {element(window, "RunoffCoeff").id: (500.0, 500.0)})
    element(window, "RunoffCoeff").value = 0.9
    window._after_edit()
    select(window, "PET")
    paste()
    assert element(window, "RunoffCoeff_2").value == value != 0.9
    assert position(window, "RunoffCoeff_2") == tuple(at + 20 for at in there)


def test_a_formula_that_is_copied_alone_works_at_once(window, qtbot):
    open_example(window, HAWKESBURY)
    copy(window, "RunoffRate")
    paste()
    new = element(window, "RunoffRate_2")
    editing.link(window._graph, new.id, "value", element(window, "SoilMoisture_Plot").id, "series_3")
    window._after_edit()
    run(window, qtbot)
    assert run_state(window) == "Finished, 365 steps"
    store = window._results_store
    assert list(store.get_series(new.id, "value")) == [
        rain * element(window, "RunoffCoeff").value
        for rain in store.get_series(element(window, "Daily_Rainfall").id, "value")]


def test_paste_in_another_model(window, qtbot, boxes):
    """The copies keep the names of the originals where these are free."""
    open_example(window, HAWKESBURY)
    copy(window, "RunoffRate", "RunoffCoeff")
    there = position(window, "RunoffRate")
    paste()
    boxes.replies = [QMessageBox.StandardButton.Discard]
    window._act_new.trigger()
    assert window._graph.element_count == 0 and why_off(window._act_paste) == ""
    paste()
    x = element(window, "RunoffRate")
    assert x.formula == "Daily_Rainfall * RunoffCoeff" and list(x.input_ports) == ["Daily_Rainfall", "RunoffCoeff"]
    assert len(window._graph.connections) == 1
    assert x.position == tuple(at + 20 for at in there)     # the count starts again
    assert_in_step(window)
    assert selected(window) == ({"RunoffRate", "RunoffCoeff"}, 0)
    window._saved_state = window._history.current
    open_example(window, BLUE_MOUNTAINS)
    before, count = state(window), window._graph.element_count
    assert element(window, "RunoffRate") is None and element(window, "RunoffCoeff") is None
    paste()
    assert window._graph.element_count == count + 2 and selected(window) == ({"RunoffRate", "RunoffCoeff"}, 0)
    assert_in_step(window)
    undo(window, qtbot)
    assert state(window) == before and not window._act_undo.isEnabled()


def test_links_that_are_selected_too_are_only_copied_among_the_elements(window):
    rain_and_tank(window)
    next(iter(window._scene.connection_items.values())).setSelected(True)
    item(window, "Tank").setSelected(True)
    key(Qt.Key.Key_C, CTRL)
    paste()
    assert {one.name for one in window._graph.elements.values()} == {"Rain", "Tank", "Tank_2"}
    assert len(window._graph.connections) == 1


def test_a_paste_that_is_refused_says_why(window, boxes):
    formula = " + ".join(["Rain"] * 1427) + " +  1"
    show(window, Constant("Rain"), Expression("Loss", formula))
    copy(window, "Rain", "Loss")
    before = state(window)
    boxes.replies = [QMessageBox.StandardButton.Ok]
    paste()
    (title, text), = boxes.shown
    assert title == "Cannot Paste" and text.startswith("The formula of 'Loss' would have more than 10000 characters")
    assert state(window) == before and not window._act_undo.isEnabled() and "Cannot Paste" in log_text(window)
    assert selected(window) == ({"Rain", "Loss"}, 0)
    copy(window, "Loss")
    paste()
    assert element(window, "Loss_2").formula == formula


@pytest.fixture
def linked_by_hand(window):
    """`rain` in the formula of Total reads Other, which it does not name."""
    show(window, Constant("Rain", 1.0), Constant("Other", 100.0), Expression("Total", "Rain + rain"))
    graph, total = window._graph, element(window, "Total")
    link, = (link for link in graph.get_connections_to(total.id) if link.to_port_name == "rain")
    editing.delete(graph, [], [link.id])
    editing.link(graph, element(window, "Other").id, "value", total.id, "rain")
    window._after_edit()
    return window


def test_a_link_that_a_copy_cannot_keep_is_told(linked_by_hand, qtbot, boxes):
    window = linked_by_hand
    copy(window, "Rain", "Other", "Total")
    before = state(window)
    boxes.replies = [QMessageBox.StandardButton.Ok]
    paste()
    (title, text), = boxes.shown
    assert title == "Links not kept" and "Other_2.value → Total_2" in text.splitlines()
    assert not words_of_a_programmer(text.replace("Other_2.value → Total_2", ""))
    assert "Links not kept" in log_text(window) and element(window, "Total_2").formula == "Rain_2 + Rain_2"
    assert selected(window) == ({"Rain_2", "Other_2", "Total_2"}, 0)
    assert_in_step(window)
    undo(window, qtbot)
    assert state(window) == before


def test_nothing_is_told_if_every_link_is_kept(linked_by_hand, boxes):
    window = linked_by_hand
    copy(window, "Total")
    paste()
    new = element(window, "Total_2")
    assert boxes.shown == [] and {link.from_element_id for link in window._graph.get_connections_to(new.id)} == {
        element(window, "Rain").id, element(window, "Other").id}


def test_the_clipboard_is_left_alone(window, monkeypatch):
    """The window keeps the copy itself."""
    asked = []
    for app in (QApplication, QGuiApplication):
        monkeypatch.setattr(app, "clipboard", lambda *_: asked.append(True))
    open_example(window, HAWKESBURY)
    copy(window, *CHOSEN)
    paste()
    assert window._graph.element_count == 14 and asked == []


# ── During a run and a drag, and with results ─────────────────────────────────

def test_paste_during_a_run(window, qtbot, held_run):
    """As every other edit: the run goes on with the model that it began with."""
    open_example(window, HAWKESBURY)
    press(window, qtbot, Qt.Key.Key_F5)
    copy(window, "PET")
    assert why_off(window._act_copy) == why_off(window._act_paste) == ""
    paste()
    assert element(window, "PET_2") is not None and window._sim_thread is not None
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "out of date"
    undo(window, qtbot)
    assert results(window) == "current"


def test_paste_while_a_card_is_dragged(window):
    """The card goes back, as with every edit by a key."""
    rain_and_tank(window)
    copy(window, "Rain")
    viewport, start = window._canvas.viewport(), place(window, item(window, "Tank"))
    QTest.mousePress(viewport, LEFT, pos=start)
    QTest.mouseMove(viewport, start + QPoint(60, 60))
    paste()
    QTest.mouseRelease(viewport, LEFT, pos=start + QPoint(60, 60))
    assert position(window, "Tank") == (300, 0) and position(window, "Rain_2") == (20, 20)
    assert_in_step(window)


# ── Bringing the copies into view ─────────────────────────────────────────────

def cards(window, *names):
    whole = item(window, names[0]).sceneBoundingRect()
    for name in names[1:]:
        whole = whole.united(item(window, name).sceneBoundingRect())
    return whole


def test_the_view_stays_if_the_copies_are_seen(window):
    open_example(window, HAWKESBURY)
    view = view_place(window)
    copy(window, *CHOSEN)
    paste()
    assert view_place(window) == view


@pytest.mark.parametrize("away", [(2000, 1500), (-1500, 0), (0, -1200)])
def test_copies_that_are_not_seen_come_into_view(window, away):
    open_example(window, HAWKESBURY)
    copy(window, *CHOSEN)
    window._canvas.centerOn(QPointF(*away))
    zoom = window._canvas.transform()
    assert not seen(window).intersects(cards(window, *CHOSEN))
    paste()
    assert seen(window).adjusted(-2, -2, 2, 2).contains(cards(window, *COPIES))
    assert window._canvas.transform() == zoom


def test_copies_beyond_the_edge_of_the_canvas_come_into_view(window):
    show(window, Constant("Rain", position=(5000.0, 5000.0)))
    copy(window, "Rain")
    window._act_new.trigger()
    paste()
    assert seen(window).adjusted(-2, -2, 2, 2).contains(cards(window, "Rain"))


def test_of_copies_that_have_no_room_the_first_is_seen(window):
    show(window, Constant("Rain", position=(-1900.0, 0.0)), Constant("Loss", position=(1700.0, 1000.0)))
    window._act_zoom_reset.trigger()
    copy(window, "Rain", "Loss")
    window._canvas.centerOn(0, 0)
    paste()
    assert seen(window).adjusted(-2, -2, 2, 2).contains(cards(window, "Rain_2"))
    assert selected(window) == ({"Rain_2", "Loss_2"}, 0)


def test_copies_do_not_lie_behind_the_list_of_problems(window):
    open_example(window, HAWKESBURY)
    copy(window, "PET")
    window._act_check.trigger()
    covered = QRect(window._canvas.viewport().mapFrom(window, window._problem_list.mapTo(window, QPoint())),
                    window._problem_list.size())
    behind = window._canvas.mapToScene(covered.center())
    here = item(window, "PET").sceneBoundingRect().center()
    window._canvas.centerOn(seen(window).center() + here - behind)
    assert window._canvas.mapFromScene(cards(window, "PET")).boundingRect().intersects(covered)
    window._act_paste.trigger()
    assert not window._canvas.mapFromScene(cards(window, "PET_2")).boundingRect().intersects(covered)


def beside_the_list(window, places):
    """
    A model with a card at each of these places, at 100 % in the smallest window, with the list of
    problems open and all cards selected. The place (0, 0) is at the upper left of the view. The
    details panel is hidden, as the places are for a canvas as wide as the window.
    """
    window.resize(1024, 700)
    window._act_details.trigger()
    QApplication.processEvents()
    show(window, *[Constant(f"C{n}", position=place) for n, place in enumerate(places)])
    window._act_check.trigger()
    window._act_zoom_reset.trigger()
    QApplication.processEvents()
    corner = item(window, "C0").sceneBoundingRect().topLeft() - QPointF(*places[0])
    size   = window._canvas.viewport().size()
    window._canvas.centerOn(corner + QPointF(size.width() / 2, size.height() / 2))
    names = [f"C{n}" for n in range(len(places))]
    select(window, *names)
    return names


def block(columns, rows, x, y):
    return [(x + 200.0 * column, y + 120.0 * row) for row in range(rows) for column in range(columns)]


def hidden(window, names):
    """Which of these cards are not wholly in the view, and which are behind the list of problems."""
    canvas  = window._canvas
    covered = QRect(canvas.viewport().mapFrom(window, window._problem_list.mapTo(window, QPoint())),
                    window._problem_list.size())
    places  = {name: canvas.mapFromScene(cards(window, name)).boundingRect() for name in names}
    view    = canvas.viewport().rect().adjusted(-2, -2, 2, 2)
    return ({name for name, place in places.items() if not view.contains(place)},
            {name for name, place in places.items() if place.intersects(covered)})


def copy_and_paste_all(window, names):
    key(Qt.Key.Key_C, CTRL)
    paste()
    copies = [f"{name}_2" for name in names]
    assert selected(window) == (set(copies), 0) and window._problem_list.isVisible()
    return copies


@pytest.mark.parametrize("columns, rows, x, y, behind", [
    (4, 3, 140, 140, 2),        # has room above the list only
    (3, 3, 240, 140, 1),        # above it and at its right
    (2, 4, 40, 80, 4),          # at its right only
    (4, 2, 200, 400, 4),
    (1, 1, 100, 400, 1),
])
def test_copies_that_have_room_beside_the_list_are_all_seen(window, columns, rows, x, y, behind):
    names = beside_the_list(window, block(columns, rows, x, y))
    zoom  = window._canvas.transform()
    if (columns, rows) == (4, 3):
        assert len(hidden(window, names)[0]) == 0 and len(hidden(window, names)[1]) == behind
    assert hidden(window, names)[1]
    assert hidden(window, copy_and_paste_all(window, names)) == (set(), set())
    assert window._canvas.transform() == zoom


@pytest.mark.parametrize("columns, rows, x, y", [
    (4, 4, 140, 80), (4, 4, 20, 20), (4, 4, 260, 100), (8, 4, 20, 60), (8, 1, 20, 400), (5, 5, -500, 300), (3, 9, 40, 420),
])
def test_of_copies_without_room_beside_the_list_the_first_is_seen(window, columns, rows, x, y):
    """And no fewer of them than of the originals, none of which goes out of view."""
    names = beside_the_list(window, block(columns, rows, x, y))
    outside, behind = hidden(window, names)
    copies = copy_and_paste_all(window, names)
    outside_now, behind_now = hidden(window, copies)
    assert copies[0] not in outside_now | behind_now
    assert len(outside_now | behind_now) <= len(outside | behind)
    if (columns, rows) == (4, 4):
        assert not outside and not outside_now and len(behind_now) <= 1


def test_the_first_of_the_copies_is_the_one_at_the_upper_left(window):
    """And not the one that was added first."""
    names = beside_the_list(window, list(reversed(block(8, 6, 20, 400))))
    copies = copy_and_paste_all(window, names)
    assert not {copies[-1]} & set.union(*hidden(window, copies))


@pytest.mark.parametrize("places", [
    [*block(4, 1, 40, 40), *block(1, 3, 640, 160)],     # above the list and at its right, not behind it
    [(40.0, 40.0), (640.0, 440.0)],
    block(2, 4, 480, 40),
    block(4, 2, 40, 40),
])
def test_the_view_stays_if_no_card_is_behind_the_list(window, places):
    """An empty corner of all of them together may be."""
    names = beside_the_list(window, places)
    assert hidden(window, names) == (set(), set())
    view = view_place(window)
    copies = copy_and_paste_all(window, names)
    assert view_place(window) == view and hidden(window, copies) == (set(), set())


# ── When they are off ─────────────────────────────────────────────────────────

def test_when_the_two_commands_are_off(window, boxes):
    no_element, no_copy = "Select an element first", "Copy an element first"
    assert (why_off(window._act_copy), why_off(window._act_paste)) == (no_element, no_copy)
    press_both = lambda: (key(Qt.Key.Key_C, CTRL), key(Qt.Key.Key_V, CTRL))
    press_both()
    assert window._graph.element_count == 0

    open_example(window, HAWKESBURY)
    before = state(window)
    link = next(iter(window._scene.connection_items.values()))
    link.setSelected(True)      # which is not copied alone
    assert (why_off(window._act_copy), why_off(window._act_paste)) == (no_element, no_copy)
    press_both()
    assert state(window) == before and window._act_delete.isEnabled()

    item(window, "PET").setSelected(True)
    assert (why_off(window._act_copy), why_off(window._act_paste)) == ("", no_copy)
    window._act_copy.trigger()
    assert why_off(window._act_paste) == ""
    window._scene.clearSelection()
    assert (why_off(window._act_copy), why_off(window._act_paste)) == (no_element, "")
    key(Qt.Key.Key_C, CTRL)     # is off, so the copy stays as it is
    paste()
    assert element(window, "PET_2") is not None and boxes.shown == []


def test_they_stand_after_delete(window):
    groups = [[button.action for button in items] for items, _ in window._ribbon._rows["Home"]._groups]
    assert groups[1][2:] == [window._act_delete, window._act_copy, window._act_paste, window._act_find]


def test_every_command_of_home_is_reached_in_the_smallest_window(real_font, window):
    window.resize(1024, 700)
    window._ribbon.show_tab("Home")
    QApplication.processEvents()
    row = window._ribbon._rows["Home"]
    shown, end = [button for button in row.widgets if button.isVisible()], 0
    for button in sorted(shown, key=lambda button: button.mapTo(window, QPoint()).x()):
        left = button.mapTo(window, QPoint()).x()
        assert left >= end and left + button.width() <= 1024 and button.width() >= button.sizeHint().width()
        end = left + button.width()
    assert {window._act_copy, window._act_paste, window._act_exit} <= {button.action for button in shown}


# ── Text fields keep the keys ─────────────────────────────────────────────────

def test_the_keys_in_the_add_box_are_about_its_text(window, inner_clipboard):
    rain_and_tank(window)
    copy(window, "Tank")
    kept, before = window._copied, state(window)
    box = open_box(window, 100, 200, typed="sum")
    item(window, "Rain").setSelected(True)
    key(Qt.Key.Key_A, CTRL)
    key(Qt.Key.Key_C, CTRL)
    key(Qt.Key.Key_End)
    key(Qt.Key.Key_V, CTRL)
    assert box.isVisible() and box._field.text() == "sumsum"
    assert window._copied == kept and state(window) == before
    key(Qt.Key.Key_Escape)
    paste()
    assert element(window, "Tank_2") is not None and element(window, "Rain_2") is None


def test_the_keys_in_a_field_of_the_window_are_about_its_text(window, inner_clipboard):
    rain_and_tank(window)
    copy(window, "Tank")
    item(window, "Rain").setSelected(True)
    kept, before = window._copied, state(window)
    field = text_field(window)
    key(Qt.Key.Key_C, CTRL)         # nothing is marked in it, and still it is no command
    QTest.keyClicks(field, "res")
    key(Qt.Key.Key_A, CTRL)
    key(Qt.Key.Key_C, CTRL)
    key(Qt.Key.Key_End)
    key(Qt.Key.Key_V, CTRL)
    assert field.text() == "resres" and window._copied == kept and state(window) == before


def test_the_keys_in_the_panel_and_its_windows_are_about_their_text(window, inner_clipboard):
    open_example(window, HAWKESBURY)
    copy(window, "PET")
    kept, before = window._copied, state(window)

    def double_the_text(field):
        read = getattr(field, "text", None) or field.toPlainText
        text = read()
        field.setFocus()
        QTest.keyClick(field, Qt.Key.Key_A, CTRL)
        QTest.keyClick(field, Qt.Key.Key_C, CTRL)
        QTest.keyClick(field, Qt.Key.Key_End)
        QTest.keyClick(field, Qt.Key.Key_V, CTRL)
        assert read() == text + text

    with in_panel(window, "RunoffRate") as shown:
        double_the_text(shown.name_box)
        QTest.keyClick(shown.name_box, Qt.Key.Key_Escape)
        in_dialog(lambda: shown.edit_formula("formula"),
                  lambda dialog: (double_the_text(dialog.findChild(QPlainTextEdit)), dialog.reject()))
    assert window._copied == kept and state(window) == before


def test_marked_text_of_the_log_can_be_copied(window, inner_clipboard):
    rain_and_tank(window)
    window._act_toggle_log.trigger()
    window.log("Marked")
    item(window, "Rain").setSelected(True)
    log = window._log_dock._text
    log.selectAll()
    log.setFocus()
    key(Qt.Key.Key_C, CTRL)
    assert window._copied == ""
    field = text_field(window)
    key(Qt.Key.Key_V, CTRL)
    assert "Marked" in field.text()


# ── The icons ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["copy", "paste"])
def test_the_icons_have_the_form_of_the_others(qapp, name):
    svg = (ICONS / f"{name}.svg").read_text(encoding="utf-8")
    assert 'width="20" height="20" viewBox="0 0 20 20"' in svg and svg.count("<!--") == 1
    assert set(re.findall(r'stroke-width="([^"]*)"', svg)) == {"1.7"}
    assert set(re.findall(r'(?:stroke|fill)="([^"]*)"', svg)) == {"none", "currentColor"}
    assert set(re.findall(r'fill-opacity="([^"]*)"', svg)) == {"0.28"}
    assert svg.count('stroke-linecap="round" stroke-linejoin="round"') == svg.count("stroke-width")
    image = icons.pixmap(name, 20, "#112233").toImage()
    drawn = sum(image.pixelColor(x, y).alpha() > 128 for x in range(20) for y in range(20))
    assert 60 < drawn < 300


def test_the_two_icons_differ(qapp):
    images = [icons.pixmap(name, 20, "#112233").toImage() for name in ("copy", "paste", "new", "delete")]
    assert all(one != other for n, one in enumerate(images) for other in images[:n])


# ── A large model ─────────────────────────────────────────────────────────────

def test_a_large_model_is_copied_whole(window):
    elements = [Constant(f"Rain{n}", position=(200.0 * (n % 10), 60.0 * (n // 10))) for n in range(100)]
    elements += [WaterStore(f"Tank{n}", position=(200.0 * (n % 10), 700.0 + 60.0 * (n // 10))) for n in range(99)]
    show(window, *elements, TimeHistoryResult("Plot", position=(0.0, 1400.0)),
         links=[(f"Rain{n}", "value", f"Tank{n}", "inflow") for n in range(99)])
    for card in window._scene.element_items.values():
        card.setSelected(True)
    key(Qt.Key.Key_C, CTRL)
    paste()
    assert window._graph.element_count == 400 and len(window._graph.connections) == 198
    names, links = selected(window)
    assert len(names) == 200 and all(name.endswith("_2") for name in names) and links == 0
    assert_in_step(window)
