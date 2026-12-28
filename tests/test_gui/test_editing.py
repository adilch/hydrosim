"""Edits in the window: what the canvas shows, the model and the saved file agree."""
import pytest
from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QCheckBox, QMessageBox, QPushButton, QTableWidget, QWidget

from hydrosim.model import editing
from hydrosim.model.base import PortType
from hydrosim.model.elements import (
    Constant, Expression, Lag, Reservoir, Splitter, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.test_gui.conftest import (
    LEFT, add_by_click, assert_in_step, click_in, crowd, drag, draw_link, drop_on, edit, edit_table, element, fill,
    in_dialog, in_panel, item, leave_as_it_is, listed, make_active, no_dialog, open_example, place, press, repaint,
    run_alone, state,
)

HAWKESBURY = "Hawkesbury_Water_Balance_2020"
BLUE_MOUNTAINS = "BlueMountains_Reservoir_2020"


def link_between(window, source, target):
    """The first link on the canvas between two elements, given their names."""
    ends = element(window, source).id, element(window, target).id
    return next(
        shown for shown in window._scene.connection_items.values()
        if (shown.connection.from_element_id, shown.connection.to_element_id) == ends)


def set_cell(dialog, row, column, text):
    dialog.findChild(QTableWidget).item(row, column).setText(text)


def sources(window, name):
    """{input: "Element.output"} for the linked inputs of an element."""
    graph = window._graph
    return {link.to_port_name:
            f"{graph.get_element(link.from_element_id).name}.{link.from_port_name}"
            for link in graph.get_connections_to(element(window, name).id)}


# ── Deleting ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_delete_key_removes_from_model_and_file(window, qtbot, boxes, key):
    path = open_example(window, HAWKESBURY)
    item(window, "SoilMoisture_Plot").setSelected(True)
    press(window, qtbot, key)

    assert element(window, "SoilMoisture_Plot") is None
    assert len(window._scene.element_items) == 10
    assert len(window._graph.connections) == 12
    assert window._modified
    assert_in_step(window)

    window._on_save()
    saved, _, _ = ModelSerialiser.load(path)
    assert saved.element_count == 10
    assert saved.get_element_by_name("SoilMoisture_Plot") is None
    assert boxes.shown == []


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_delete_key_removes_a_link(window, qtbot, key):
    open_example(window, HAWKESBURY)
    assert len(window._graph.connections) == 14
    link = link_between(window, "SoilMoisture", "SoilMoisture_Plot")
    link.setSelected(True)
    press(window, qtbot, key)

    assert link.connection.id not in window._graph.connections
    assert len(window._graph.connections) == len(window._scene.connection_items) == 13
    assert window._graph.element_count == 11
    assert sources(window, "SoilMoisture_Plot") == {"series_1": "SoilMoisture.overflow"}
    assert_in_step(window)


def test_delete_elements_and_links_together(window, qtbot):
    open_example(window, HAWKESBURY)
    item(window, "RunoffRate").setSelected(True)
    item(window, "PET").setSelected(True)
    link_between(window, "Daily_Rainfall", "RunoffRate").setSelected(True)   # goes twice
    link_between(window, "GW_Baseflow", "ShallowGroundwater").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert window._graph.element_count == 9
    assert len(window._graph.connections) == 14 - 3 - 1 - 1
    assert_in_step(window)


def test_delete_key_without_a_selection_does_nothing(window, qtbot):
    open_example(window, HAWKESBURY)
    before, sent = state(window), []
    window._scene.delete_requested.connect(lambda *ids: sent.append(ids))
    press(window, qtbot, Qt.Key.Key_Delete)
    press(window, qtbot, Qt.Key.Key_Backspace)
    assert state(window) == before
    assert not sent and not window._modified


def delete_in_every_way(window):
    """For the next test. No variable may hold a card, or the card stays alive."""
    def delete(*names, by=lambda: press(window, QTest, Qt.Key.Key_Delete)):
        print("delete", *names, flush=True)
        count = window._graph.element_count
        for name in names:
            item(window, name).setSelected(True)
        by()
        assert window._graph.element_count == count - len(names)
        repaint(window)

    def step(action):
        assert action.isEnabled()
        action.trigger()
        repaint(window)

    menu = window._act_delete.trigger
    for example in (None, HAWKESBURY, BLUE_MOUNTAINS):
        window._act_new.trigger()
        if example:
            open_example(window, example)
        else:
            crowd(window)
        window._canvas.zoom_to_fit()
        repaint(window)
        names = [shown.name for shown in window._graph.elements.values()]
        for name in names[::3]:
            delete(name)
        for name in names[::3]:
            step(window._act_undo)
        delete(*names[1:4], by=menu)
        step(window._act_undo)
        delete(*names)
        step(window._act_undo)
        step(window._act_redo)
        step(window._act_undo)

        window._canvas.zoom_in()
        for shown in window._graph.elements.values():
            for port in shown.all_ports.values():
                port.units = "new"   # so that every dot is made again
        window._scene.sync(window._graph)
        repaint(window)
        delete(*names[::2], by=menu)

    open_example(window, HAWKESBURY)   # over the model that is there
    repaint(window)
    window._act_new.trigger()
    repaint(window)
    assert window._scene.items() == []


def test_deleting_never_ends_the_app():
    """
    Qt used to abort the process shortly after a deletion. For that the card must
    have been at the border of two areas (see test_a_deleted_card_is_forgotten),
    must no longer exist, and its part of the canvas must be drawn again. The
    ordinary tests cannot see it: their models are too small to be divided, they
    hold the card in a variable, or they end before the next drawing. The abort
    would also end pytest, so this runs in a process of its own.
    """
    run_alone(delete_in_every_way)


# ── Moving ────────────────────────────────────────────────────────────────────

@pytest.fixture
def moves(window):
    """What the scene reports as finished moves."""
    reported = []
    window._scene.moves_finished.connect(reported.append)
    return reported


def test_drag_is_reported_once(window, qtbot, moves):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    card, soil = item(window, "SoilMoisture"), element(window, "SoilMoisture")
    old = soil.position
    during = []
    window._scene.element_moved.connect(lambda *_: during.append(soil.position))
    drag(window, qtbot, card, 20, 45, 70)      # each to another place of the grid

    assert len(during) == 3 and set(during) == {old}   # no edit before the release
    assert moves == [{soil.id: soil.position}]
    assert soil.position == (card.x(), card.y())
    assert soil.position[0] > old[0] and soil.position[1] > old[1]
    assert window._modified
    assert_in_step(window)


def test_cards_dragged_together_are_one_move(window, qtbot, moves):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    names = "SoilMoisture", "RunoffRate"
    for name in names:
        item(window, name).setSelected(True)
    drag(window, qtbot, item(window, "RunoffRate"), 10, 30)
    assert moves == [{element(window, n).id: element(window, n).position for n in names}]
    assert all(item(window, name).isSelected() for name in names)
    assert_in_step(window)


def test_a_click_is_no_move(window, qtbot, moves):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    qtbot.mouseClick(window._canvas.viewport(), LEFT, pos=place(window, item(window, "PET")))
    assert item(window, "PET").isSelected()
    assert not moves and not window._modified


def test_middle_button_during_a_drag(window, qtbot, moves):
    """The view keeps one release for itself, but the move must not get lost."""
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    viewport, middle = window._canvas.viewport(), Qt.MouseButton.MiddleButton
    start = place(window, item(window, "PET"))
    end = start + QPoint(20, 20)
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, end)
    qtbot.mousePress(viewport, middle, pos=end)
    qtbot.mouseRelease(viewport, LEFT, pos=end)
    qtbot.mouseRelease(viewport, middle, pos=end)
    assert len(moves) == 1
    assert_in_step(window)


def test_right_button_during_a_drag(window, qtbot, moves):
    """Its release does not end the drag: the left button is still down."""
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    viewport, right = window._canvas.viewport(), Qt.MouseButton.RightButton
    start = place(window, item(window, "PET"))
    half, end = start + QPoint(20, 20), start + QPoint(40, 40)
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, half)
    for kind, buttons in ((QEvent.Type.MouseButtonPress, LEFT | right),
                          (QEvent.Type.MouseButtonRelease, LEFT)):
        # Made by hand, because QTest does not say which buttons are still down
        QApplication.sendEvent(viewport, QMouseEvent(
            kind, QPointF(half), QPointF(viewport.mapToGlobal(half)), right, buttons,
            Qt.KeyboardModifier.NoModifier))
    assert not moves
    qtbot.mouseMove(viewport, end)
    qtbot.mouseRelease(viewport, LEFT, pos=end)
    assert len(moves) == 1
    assert_in_step(window)


def test_delete_during_a_drag(window, qtbot, moves):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    viewport, start = window._canvas.viewport(), place(window, item(window, "PET"))
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, start + QPoint(20, 20))
    press(window, qtbot, Qt.Key.Key_Delete)
    qtbot.mouseMove(viewport, start + QPoint(40, 40))
    qtbot.mouseRelease(viewport, LEFT, pos=start + QPoint(40, 40))
    assert element(window, "PET") is None and not moves
    assert_in_step(window)


def assert_only_this_one_moves(window, qtbot, moves, name):
    """The next drag moves the card that it takes, as far as the mouse, to the grid, and no other."""
    before = {shown.name: shown.position for shown in window._graph.elements.values()}
    card, zoom = item(window, name), window._canvas.transform().m11()
    moves.clear()
    drag(window, qtbot, card, 10, 30)
    assert moves == [{card.element.id: card.element.position}]
    x, y = before.pop(name)
    assert card.element.position == pytest.approx((x + 30 / zoom, y + 30 / zoom), abs=10 + 2)
    assert all(value % 20 == 0 for value in card.element.position)
    assert all(element(window, other).position == place for other, place in before.items())
    assert_in_step(window)


@pytest.mark.parametrize("button", ["OK", "Cancel"])
def test_a_card_lets_go_when_its_table_opens(window, qtbot, moves, button):
    """The window gets the release of the double-click, the canvas never does."""
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()

    def act(dialog):
        assert window._scene.mouseGrabberItem() is None
        click_in(dialog, button)

    in_dialog(
        lambda: qtbot.mouseDClick(
            window._canvas.viewport(), LEFT, pos=place(window, item(window, "PET"))),
        act)
    assert window._scene.mouseGrabberItem() is None
    assert item(window, "PET").isSelected() and not window._modified
    assert_only_this_one_moves(window, qtbot, moves, "RunoffRate")


def test_a_card_lets_go_when_the_panel_gets_the_keyboard(window, qtbot, moves):
    """Here the release comes to the canvas."""
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    viewport, middle = window._canvas.viewport(), place(window, item(window, "RunoffCoeff"))
    qtbot.mouseDClick(viewport, LEFT, pos=middle)
    qtbot.mouseMove(viewport, middle + QPoint(40, 40))
    assert window._scene.mouseGrabberItem() is None and not window._modified
    assert_only_this_one_moves(window, qtbot, moves, "RunoffRate")


@pytest.mark.parametrize("dragged", ["PET", "a link"])
def test_a_dialog_ends_any_drag(window, qtbot, moves, dragged):
    """It can be opened with a key while the button is down."""
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    before, viewport = state(window), window._canvas.viewport()
    item(window, "PET").setSelected(True)
    item(window, "SoilMoisture").setSelected(True)
    if dragged == "PET":
        start = place(window, item(window, "PET"))
    else:
        start = place(window, item(window, "PET").dot(PortType.OUTPUT), 0, 0)
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, start + QPoint(20, 20))

    def act(dialog):
        assert window._scene.mouseGrabberItem() is None
        assert_in_step(window)   # the cards and their links are back in place
        dialog.reject()

    in_dialog(window._act_sim_settings.trigger, act)
    qtbot.mouseMove(viewport, start + QPoint(40, 40))
    qtbot.mouseRelease(viewport, LEFT, pos=start + QPoint(40, 40))
    assert state(window) == before and not moves and not window._act_undo.isEnabled()
    window._scene.clearSelection()
    assert_only_this_one_moves(window, qtbot, moves, "RunoffRate")


# ── Adding ────────────────────────────────────────────────────────────────────

def test_new_elements_get_free_names(window, qtbot):
    def add():
        new = add_by_click(window, "Constant")
        leave_as_it_is(window, new.name)
        assert_in_step(window)
        return new.id

    first, second = add(), add()
    window._scene.clearSelection()
    window._scene.element_items[first].setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    third = add()
    names = {window._graph.get_element(i).name for i in (second, third)}
    assert len(names) == 2
    assert window._graph.element_count == 2


@pytest.mark.parametrize("kind, name", [
    ("Constant", "Constant_1"), ("TimeSeries", "TimeSeries_1"),
    ("WaterStore", "WaterStore_1"), ("Reservoir", "Reservoir_1"),
    ("Expression", "Expression_1"), ("TimeHistoryResult", "Result_1"),
])
def test_a_dropped_element(window, kind, name):
    with no_dialog():
        window._canvas.element_dropped.emit(kind, QPointF(120.0, -40.0))
    assert element(window, name).position == (120.0, -40.0)
    assert window._modified
    assert_in_step(window)


# ── Linking ───────────────────────────────────────────────────────────────────

def show(window, *elements):
    for new in elements:
        editing.add(window._graph, new)
    window._scene.sync(window._graph)


def test_drawing_links(window, qtbot, moves):
    show(window, WaterStore("S"), TimeHistoryResult("Chart", position=(400.0, 0.0)))
    draw_link(window, qtbot, "S", "storage", "Chart", "series_1")
    assert_in_step(window)
    draw_link(window, qtbot, "S", "overflow", "Chart", "series_2")
    assert_in_step(window)
    assert sources(window, "Chart") == {"series_1": "S.storage", "series_2": "S.overflow"}
    assert window._modified and not moves


def test_a_link_that_is_refused(window, qtbot, boxes):
    show(window, Constant("Rain"), Expression("A", "Rain * Missing", position=(300.0, 0.0)),
         Expression("B", "A * Gone", position=(600.0, 0.0)))
    before = state(window)
    drop_on(window, qtbot, "B", "A")
    text = window._pointer_message.text()
    assert window._pointer_message.isVisible() and "'B'" in text and "'A'" in text and boxes.shown == []
    boxes.replies = [QMessageBox.StandardButton.Ok]
    window._link(element(window, "B").id, "value", element(window, "A").id, "Missing")
    (title, text), = boxes.shown
    assert title == "Cannot Connect" and "'B'" in text and "'A'" in text
    assert state(window) == before and not window._modified
    assert_in_step(window)


# ── Names in the panel ───────────────────────────────────────────────────────────────────

def test_a_new_name(window):
    open_example(window, HAWKESBURY)
    edit(window, "RunoffCoeff", name="RunoffC")
    assert element(window, "RunoffRate").formula == "Daily_Rainfall * RunoffC"
    assert not ModelValidator(window._graph).validate_all()
    assert len(window._graph.connections) == 14
    assert_in_step(window)


@pytest.mark.parametrize("example, name", [
    (HAWKESBURY, "RunoffCoeff"), (HAWKESBURY, "Daily_Rainfall"), (HAWKESBURY, "RunoffRate"),
    (HAWKESBURY, "SoilMoisture"), (HAWKESBURY, "SoilMoisture_Plot"),
    (BLUE_MOUNTAINS, "BlueReservoir"),
])
def test_every_kind_gets_a_new_name(window, example, name):
    open_example(window, example)
    outputs = list(element(window, name).output_ports)   # a chart has none
    if outputs:
        show(window, Expression("User", f"{name}.{outputs[0]} * 2"))
    links = set(window._graph.connections)

    edit(window, name, name="  NewName ", description="As measured")
    assert element(window, name) is None
    assert element(window, "NewName").description == "As measured"
    if outputs:
        assert element(window, "User").formula == f"NewName.{outputs[0]} * 2"
    assert set(window._graph.connections) == links
    assert not ModelValidator(window._graph).validate_all()
    assert_in_step(window)


@pytest.mark.parametrize("name", ["Rain", "Store", "Lake", "Weir", "Sum"])
def test_no_edit_fills_an_open_input(window, name):
    """The user removed the links. Neither a new name nor Enter alone brings them back."""
    show(window, Constant("Rain"), WaterStore("Store"), Reservoir("Lake"), Splitter("Weir", outlets=[["Town", 0.1]]),
         Expression("Sum", "1 + 1"), Expression("User", f"{name} * 2 + {name}"))
    editing.delete(window._graph, [], window._graph.connections)
    window._after_edit()

    leave_as_it_is(window, name)
    assert sources(window, "User") == {}
    edit(window, name, name="NewName")
    assert element(window, "User").formula == "NewName * 2 + NewName"
    assert sources(window, "User") == {}
    assert_in_step(window)


def test_a_rename_tells_which_formulas_it_left_alone(window, boxes):
    """A file can hold formulas that cannot be read. Nobody can say what is a name in them."""
    show(window, Constant("Rain"), Expression("Good", "Rain * 2"))
    long = "Rain * " + "2 + " * 2_498 + "1"     # 10,000 characters
    for name, formula in (("Bad", "max(Rain, 2"), ("Worse", "2 * rain +"), ("Other", "Snow +"), ("Long", long)):
        window._graph.add_element(Expression(name, formula))
    window._after_edit()
    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit(window, "Rain", name="Rainfall")
    assert boxes.shown == [("Formulas left alone", (
        "The formulas of these elements still say \"Rain\":\nBad\nWorse\nLong\n"
        "They cannot be read, or would have more than 10000 characters with the new name. Change them by hand."))]
    assert element(window, "Good").formula == "Rainfall * 2" and element(window, "Bad").formula == "max(Rain, 2"
    assert len(long) == 10_000 and element(window, "Long").formula == long
    assert_in_step(window)
    # Without a new name there is nothing to tell, and another spelling is the same name
    edit(window, "Rainfall", description="As measured")
    edit(window, "Bad", name="BAD")
    assert len(boxes.shown) == 1


def test_removed_links_and_formulas_left_alone_are_told_in_one_box(window, boxes):
    """Lake and lake become one input, and it cannot keep both of their links."""
    show(window, Constant("Lake"), Constant("Snow"), Constant("Hail"), Expression("Total", "Lake + lake"))
    graph = window._graph
    editing.delete(graph, [], graph.connections)
    for source, port in (("Hail", "Lake"), ("Snow", "lake")):
        editing.link(graph, element(window, source).id, "value", element(window, "Total").id, port)
    graph.add_element(Expression("Bad", "Lake +"))
    window._after_edit()
    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit(window, "Lake", name="Dam")
    (title, text), = boxes.shown
    assert title == "Links removed"
    assert text.splitlines() == [
        "These links used inputs or outputs that no longer exist:", "Hail.value → Total", "Snow.value → Total",
        "Undo brings them back.", "",
        "The formulas of these elements still say \"Lake\":", "Bad",
        "They cannot be read, or would have more than 10000 characters with the new name. Change them by hand."]
    assert_in_step(window)


@pytest.mark.parametrize("make", [
    lambda: Constant("Rain"), lambda: Expression("Rain", "1 + 1"), lambda: TimeSeries("Rain", data=[[0, 1]]),
    lambda: WaterStore("Rain"), lambda: Reservoir("Rain"), lambda: Lag("Rain"), lambda: TimeHistoryResult("Rain"),
], ids=["constant", "expression", "time series", "store", "reservoir", "fields", "chart"])
def test_every_kind_tells_which_links_a_new_name_removed(window, qtbot, boxes, make):
    """Rain and rain become one input, and it cannot keep both of their links."""
    show(window, make(), Constant("Snow"), Constant("Hail"), Expression("Total", "Rain + rain"))
    graph = window._graph
    editing.delete(graph, [], graph.connections)
    for source, port in (("Hail", "Rain"), ("Snow", "rain")):
        editing.link(graph, element(window, source).id, "value", element(window, "Total").id, port)
    window._after_edit()
    before = state(window)
    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit(window, "Rain", name="Wet")
    assert boxes.shown == [("Links removed", (
        "These links used inputs or outputs that no longer exist:\nHail.value → Total\nSnow.value → Total\n"
        "Undo brings them back."))]
    assert element(window, "Total").formula == "Wet + Wet" and sources(window, "Total") == {}
    assert_in_step(window)
    window._act_undo.trigger()
    assert state(window) == before


def test_a_healthy_formula_is_not_listed_after_a_rename(window, boxes):
    """Rain gets a new name. The formula of the element rain has nothing to do with it."""
    show(window, Constant("Rain"))
    for other in (Constant("rain"), Expression("Good", "rain * 2")):
        window._graph.add_element(other)
    window._after_edit()
    edit(window, "Rain", name="Wet")
    assert boxes.shown == [] and element(window, "Good").formula == "rain * 2"
    assert_in_step(window)


@pytest.mark.parametrize("name, problem", [
    ("", "Name is required"), ("2nd", "must start with a letter"),
    ("pet", "already used"), ("max", "its own meaning in formulas"),
])
def test_a_bad_name_is_refused(window, name, problem):
    open_example(window, HAWKESBURY)
    before = state(window)
    with in_panel(window, "RunoffCoeff") as shown:
        fill(shown.name_box, name)
        assert problem in shown.name_row._reason.text() and shown.name_row._reason.isVisible()
        assert state(window) == before
    assert state(window) == before


@pytest.mark.parametrize("example, name, field, units", [
    (HAWKESBURY, "RunoffCoeff", "units", "%"),
    (HAWKESBURY, "Daily_Rainfall", "units", "inch"),
    (HAWKESBURY, "RunoffRate", "output_units", "inch"),
    (HAWKESBURY, "SoilMoisture", "units", "ML"),
    (BLUE_MOUNTAINS, "BlueReservoir", "volume_units", "GL"),
    (BLUE_MOUNTAINS, "BlueReservoir", "flow_units", "cfs"),
])
def test_a_card_tells_new_units(window, example, name, field, units):
    """As they do when the file is opened again."""
    open_example(window, example)
    edit(window, name, **{field: units})
    assert f"({units}" in item(window, name).toolTip()
    assert_in_step(window)


# ── The reason why a value is refused ─────────────────────────────────────────

def reason(window, key):
    """What stands in red below a box of the panel, all of it. Fails if a part of it cannot be seen."""
    QApplication.processEvents()
    details = window._details
    row = details._values.name_row if key == "name" else details._values.form._rows[key]
    label = row._reason
    if label.isHidden():
        return ""
    assert label.height() >= label.heightForWidth(label.width()) and row.rect().contains(label.geometry())
    assert details._scroll.horizontalScrollBar().maximum() == 0
    return label.text().replace("\u200b", "")


@pytest.mark.parametrize("example, name, key, before, wrong, right, problem", [
    (HAWKESBURY, "RunoffCoeff", "name", {}, "max", "Coefficient",
     "Name 'max' has its own meaning in formulas and cannot be used"),
    (HAWKESBURY, "SoilMoisture", "upper_bound", {}, "-1", "500", "Upper bound (-1) must be greater than lower bound (0)"),
    (HAWKESBURY, "RunoffRate", "formula", {}, "Rain * RunoffCoeff", "PET * RunoffCoeff", "Unknown element(s): Rain"),
    (HAWKESBURY, "SoilMoisture_Plot", "y_min", {"y_max": 5}, "5", "4", "Y-axis minimum (5) must be less than maximum (5)"),
], ids=["Constant", "WaterStore", "Expression", "Chart"])
def test_the_reason_for_a_refused_value_is_in_sight(window, example, name, key, before, wrong, right, problem):
    open_example(window, example)
    with in_panel(window, name) as shown:
        for one, value in [*before.items(), (key, wrong), (key, right)]:
            box = shown.name_box if one == "name" else shown.form._editors[one]
            for no_value in box.findChildren(QCheckBox):
                if no_value.isChecked():
                    no_value.click()
            fill(box.findChild(QWidget, "box") or box, str(value))
            assert reason(window, one) == (problem if value == wrong else "")


@pytest.mark.parametrize("example, name, spoil, repair, problem", [
    (HAWKESBURY, "PET", lambda dialog: click_in(dialog, "Clear all"), lambda dialog: click_in(dialog, "Add row"),
     "Time series must have at least one row"),
    (BLUE_MOUNTAINS, "BlueReservoir", lambda dialog: set_cell(dialog, 0, 1, "1e12"),
     lambda dialog: click_in(dialog, "Clear all"), "Volumes must be non-decreasing with elevation"),
], ids=["TimeSeries", "Reservoir"])
def test_the_reason_for_a_grey_ok_is_in_sight(window, example, name, spoil, repair, problem):
    open_example(window, example)

    def act(dialog):
        ok = next(one for one in dialog.findChildren(QPushButton) if one.text() == "OK")
        assert ok.isEnabled() and dialog._reason.text() == ""
        spoil(dialog)
        QApplication.processEvents()
        said = dialog._reason
        assert not ok.isEnabled() and said.text().replace("\u200b", "") == problem
        assert said.visibleRegion().boundingRect() == said.rect() and said.geometry().right() < ok.x()
        assert said.height() >= said.heightForWidth(said.width())
        repair(dialog)
        assert ok.isEnabled() and dialog._reason.text() == ""
        dialog.reject()

    with in_panel(window, name):
        in_dialog(window._details.open_table, act)


def test_a_long_reason_can_be_read_in_full(window):
    open_example(window, HAWKESBURY)
    names = [f"Unknown_{n}" for n in range(60)]
    with in_panel(window, "RunoffRate") as shown:
        fill(shown.form._editors["formula"]._text, " + ".join(names))
        assert reason(window, "formula") == f"Unknown element(s): {', '.join(names)}"


def test_long_names_do_not_widen_the_panel(window):
    long_name = "Rain_" * 60
    show(window, Constant("PET"), Constant(long_name), Expression(long_name + "2", "1"))
    width = window._details.width()
    with in_panel(window, long_name + "2") as shown:
        for formula in (long_name + "3", f"{long_name}2 * 2"):   # the name last, and first
            fill(shown.form._editors["formula"]._text, formula)
            assert long_name in reason(window, "formula")
            assert window._details.width() == width


# ── A formula in the panel ────────────────────────────────────────────────────

def test_a_new_formula(window, boxes):
    path = open_example(window, HAWKESBURY)
    edit(window, "RunoffRate", formula="Daily_Rainfall * 0.25")
    assert element(window, "RunoffRate").formula == "Daily_Rainfall * 0.25"
    assert_in_step(window)

    window._on_save()
    window._load_file(path)
    assert (window._graph.element_count, len(window._graph.connections)) == (11, 13)
    assert boxes.shown == []


def test_formula_links_new_inputs(window):
    open_example(window, HAWKESBURY)
    edit(window, "RunoffRate", formula="PET + SoilMoisture.overflow")
    assert sources(window, "RunoffRate") == {
        "PET": "PET.value", "SoilMoisture.overflow": "SoilMoisture.overflow"}
    assert_in_step(window)


@pytest.mark.parametrize("formula", ["NetSoilInflow * 2", "RunoffRate * 2", "Daily_Rainfall *", ""])
def test_formula_that_loops(window, formula):
    """Nothing of a refused formula reaches the model, and it does not stop the other values."""
    open_example(window, HAWKESBURY)
    before, runoff = state(window), element(window, "RunoffRate")
    problem = editing.formula_problem(window._graph, runoff.id, formula)
    assert problem
    with in_panel(window, "RunoffRate") as shown:
        fill(shown.form._editors["formula"]._text, formula)
        assert reason(window, "formula") == problem and state(window) == before
        make_active(window)
        fill(shown.description_box, "New")
        assert reason(window, "formula") == problem and runoff.description == "New"
    window._act_undo.trigger()
    assert state(window) == before
    assert_in_step(window)


def test_a_good_new_name_does_not_help_a_formula_that_loops(window):
    open_example(window, HAWKESBURY)
    old = element(window, "RunoffRate").formula
    with in_panel(window, "RunoffRate") as shown:
        fill(shown.name_box, "Runoff")
        for formula in ("NetSoilInflow * 2", "Runoff * 2"):
            fill(shown.form._editors["formula"]._text, formula)
            assert reason(window, "formula") and element(window, "Runoff").formula == old


def test_new_name_and_new_formula_together(window):
    open_example(window, HAWKESBURY)
    edit(window, "RunoffRate", name="Runoff", formula="PET * RunoffCoeff")
    assert sources(window, "Runoff") == {"PET": "PET.value", "RunoffCoeff": "RunoffCoeff.value"}
    assert element(window, "NetSoilInflow").formula == "Daily_Rainfall - Runoff - ActualET"
    assert not ModelValidator(window._graph).validate_all()
    assert_in_step(window)


def test_new_name_that_another_formula_waits_for(window):
    """
    C already uses B, which nobody has. The formula is fine as long as A is not
    called B, and the new name is not refused after it.
    """
    show(window, Constant("Rain"), Expression("A", "Rain"), Expression("C", "B * 2"))
    a = element(window, "A")
    edit(window, "A", formula="C + Rain", name="B")
    assert (a.name, a.formula) == ("B", "C + Rain")
    assert_in_step(window)


def test_an_unchanged_formula_blocks_nothing(window):
    """
    A uses B, which nobody had. Then C, which is calculated from A, is renamed to
    B: now the formula of A is one that could not be typed in.
    """
    show(window, Constant("Rain"), Expression("A", "Rain + B"), Expression("C", "A * 2"))
    editing.rename(window._graph, element(window, "C").id, "B")
    window._scene.sync(window._graph)
    a, links = element(window, "A"), set(window._graph.connections)
    assert editing.formula_problem(window._graph, a.id, a.formula)
    edit(window, "A", name="Sum", description="Both", output_units="mm")
    assert (a.name, a.description, a.output_units) == ("Sum", "Both", "mm")
    assert a.formula == "Rain + B" and element(window, "B").formula == "Sum * 2"
    assert set(window._graph.connections) == links
    assert_in_step(window)


def test_a_formula_with_a_deleted_input_keeps_its_text(window, qtbot):
    open_example(window, HAWKESBURY)
    item(window, "PET").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    edit(window, "ActualET", description="To do")
    assert element(window, "ActualET").formula == "min(PET, Daily_Rainfall * 0.7)"
    assert element(window, "ActualET").description == "To do"
    assert_in_step(window)


# ── The reservoir's curve ─────────────────────────────────────────────────────

def test_clearing_the_curve(window, boxes):
    path = open_example(window, BLUE_MOUNTAINS)
    curve = element(window, "BlueReservoir").bathymetry
    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit_table(window, "BlueReservoir", lambda dialog: click_in(dialog, "Clear all"))

    (title, text), = boxes.shown
    assert title == "Links removed"
    first, *links, last = text.splitlines()
    assert first == "These links used inputs or outputs that no longer exist:"
    assert sorted(links) == ["BlueReservoir.area → EvapLoss", "BlueReservoir.level → Level_Plot"]
    assert last == "Undo brings them back."
    assert len(window._graph.connections) == 10
    assert_in_step(window)

    window._on_save()
    window._load_file(path)
    assert (window._graph.element_count, len(window._graph.connections)) == (10, 10)
    assert len(boxes.shown) == 1

    # With the curve back, the formula finds its input again
    def restore(dialog):
        for r, row in enumerate(curve):
            click_in(dialog, "Add row")
            for c, value in enumerate(row):
                set_cell(dialog, r, c, str(value))

    edit_table(window, "BlueReservoir", restore)
    assert sources(window, "EvapLoss")["BlueReservoir.area"] == "BlueReservoir.area"
    assert len(boxes.shown) == 1
    assert_in_step(window)


def test_links_that_stay_give_no_message(window, boxes):
    open_example(window, BLUE_MOUNTAINS)
    edit(window, "BlueReservoir", initial_volume=element(window, "BlueReservoir").initial_volume + 1)
    assert len(window._graph.connections) == 12
    assert boxes.shown == []
    assert_in_step(window)


def test_a_removed_link_is_an_open_input(window, qtbot, boxes):
    """
    X reads the first outlet, by the name of the Splitter only. When that outlet is
    removed, the message, the formula and the model check speak of the same input.
    """
    feed, weir = Constant("Feed", 100.0), Splitter("Weir", outlets=[["Town", 0.1], ["Farm", 0.2]])
    show(window, feed, weir, Expression("X", "Weir * 2"), TimeHistoryResult("Chart"))
    editing.link(window._graph, feed.id, "value", weir.id, "inflow")
    editing.link(window._graph, element(window, "X").id, "value", element(window, "Chart").id, "series_1")
    window._after_edit()
    before = state(window)
    assert sources(window, "X") == {"Weir": "Weir.Town"}

    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit_table(window, "Weir", lambda dialog: click_in(dialog, "Remove row"))      # the first is the current one
    press(window, qtbot, Qt.Key.Key_F5)
    ((removed, links),) = boxes.shown
    assert removed == "Links removed" and links.splitlines()[1:-1] == ["Weir.Town → X"]
    assert element(window, "X").formula == "Weir.Town * 2" and sources(window, "X") == {}
    assert [row for row in listed(window) if row[0] == "error"] == [("error", (
        "'X': The formula uses 'Weir.Town', but 'Weir' has no output 'Town'. "
        "Use one of the outputs of 'Weir': 'Farm', 'remainder'."))]
    assert window._sim_thread is None
    assert_in_step(window)

    window._act_undo.trigger()      # one step for all of it
    assert state(window) == before and element(window, "X").formula == "Weir * 2"
    assert sources(window, "X") == {"Weir": "Weir.Town"}
    assert_in_step(window)


# ── Elements that are gone ────────────────────────────────────────────────────

@pytest.mark.parametrize("example, name", [
    (HAWKESBURY, "RunoffCoeff"), (HAWKESBURY, "Daily_Rainfall"), (HAWKESBURY, "RunoffRate"),
    (HAWKESBURY, "SoilMoisture"), (HAWKESBURY, "SoilMoisture_Plot"),
    (BLUE_MOUNTAINS, "BlueReservoir"),
])
def test_element_deleted_while_its_name_is_typed(window, qtbot, example, name):
    """By a Redo, which drops what is typed. The box of the name goes with the element."""
    open_example(window, example)
    make_active(window)
    before = state(window)
    item(window, name).setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    without, details = state(window), window._details
    window._act_undo.trigger()
    assert state(window) == before
    window._scene.clearSelection()
    item(window, name).setSelected(True)
    box = details._values.name_box
    fill(box, "Other", leave_with=None)
    QTest.keyClick(box, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)

    def nothing_is_set():
        return (state(window) == without and element(window, "Other") is None
                and window._history.can_undo and not window._history.can_redo)

    assert nothing_is_set() and details._values is None
    assert details._model_page.isVisible() and not details._element_page.isVisible()
    assert window._canvas.hasFocus() and not box.isVisible()
    for holder in (box, window._canvas):        # the box is there until Qt has time to delete it
        QTest.keyClick(holder, Qt.Key.Key_Return)
        assert nothing_is_set()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(box) and nothing_is_set()
    assert_in_step(window)
    window._act_undo.trigger()          # one step, and it is the deletion
    assert state(window) == before and not window._history.can_undo
    assert_in_step(window)


def test_signals_about_elements_that_are_gone(window, boxes):
    show(window, Constant("Rain"), TimeHistoryResult("Chart"))
    rain, chart = element(window, "Rain").id, element(window, "Chart").id
    editing.delete(window._graph, [rain])
    window._scene.sync(window._graph)
    window._scene.element_double_clicked.emit(rain)
    window._scene.moves_finished.emit({rain: (1.0, 2.0)})
    window._scene.delete_requested.emit([rain], ["no such link"])
    boxes.replies = [QMessageBox.StandardButton.Ok]
    window._scene.link_dropped.emit(rain, chart, QPoint())
    window._scene.link_dropped.emit(chart, rain, QPoint())
    assert boxes.shown == [] and not window._pointer_message.isVisible()
    window._link(rain, "value", chart, "series_1")
    assert [title for title, _ in boxes.shown] == ["Cannot Connect"]
    assert_in_step(window)
