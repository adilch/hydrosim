"""Edits in the window: what the canvas shows, the model and the saved file agree."""
import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTableWidget,
)

from hydrosim.model import editing
from hydrosim.model.base import PortType
from hydrosim.model.elements import (
    Constant, Expression, Lag, Reservoir, Splitter, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.test_gui.conftest import (
    LEFT, add_by_click, assert_in_step, crowd, drag, draw_link, drop_on, edit, element, in_dialog, item, listed,
    no_dialog, open_example, place, press, repaint, run_alone, state,
)

HAWKESBURY = "Hawkesbury_Water_Balance_2020"
BLUE_MOUNTAINS = "BlueMountains_Reservoir_2020"


def link_between(window, source, target):
    """The first link on the canvas between two elements, given their names."""
    ends = element(window, source).id, element(window, target).id
    return next(
        shown for shown in window._scene.connection_items.values()
        if (shown.connection.from_element_id, shown.connection.to_element_id) == ends)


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
def test_a_card_lets_go_when_its_dialog_opens(window, qtbot, moves, button):
    """The dialog gets the release of the double-click, the canvas never does."""
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()

    def act(dialog):
        assert window._scene.mouseGrabberItem() is None
        (dialog._ok_btn.click if button == "OK" else dialog.reject)()

    in_dialog(
        lambda: qtbot.mouseDClick(
            window._canvas.viewport(), LEFT, pos=place(window, item(window, "PET"))),
        act)
    assert window._scene.mouseGrabberItem() is None
    assert item(window, "PET").isSelected() and not window._modified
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
        edit(window, new.name, lambda dialog: None)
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
    show(window, Constant("Rain"), Expression("A", "Rain", position=(300.0, 0.0)),
         Expression("B", "A * Gone", position=(600.0, 0.0)))
    editing.set_formula(window._graph, element(window, "A").id, "Rain * Missing")
    window._scene.sync(window._graph)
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


# ── Dialogs ───────────────────────────────────────────────────────────────────

def test_rename_in_the_dialog(window):
    open_example(window, HAWKESBURY)
    edit(window, "RunoffCoeff", lambda dialog: dialog._name_field.setText("RunoffC"))
    assert element(window, "RunoffRate").formula == "Daily_Rainfall * RunoffC"
    assert not ModelValidator(window._graph).validate_all()
    assert len(window._graph.connections) == 14
    assert_in_step(window)


@pytest.mark.parametrize("example, name", [
    (HAWKESBURY, "RunoffCoeff"), (HAWKESBURY, "Daily_Rainfall"), (HAWKESBURY, "RunoffRate"),
    (HAWKESBURY, "SoilMoisture"), (HAWKESBURY, "SoilMoisture_Plot"),
    (BLUE_MOUNTAINS, "BlueReservoir"),
])
def test_every_dialog_renames(window, example, name):
    open_example(window, example)
    outputs = list(element(window, name).output_ports)   # a chart has none
    if outputs:
        show(window, Expression("User", f"{name}.{outputs[0]} * 2"))
    links = set(window._graph.connections)

    def change(dialog):
        dialog._name_field.setText("  NewName ")
        dialog._desc_field.setText("As measured")

    edit(window, name, change)
    assert element(window, name) is None
    assert element(window, "NewName").description == "As measured"
    if outputs:
        assert element(window, "User").formula == f"NewName.{outputs[0]} * 2"
    assert set(window._graph.connections) == links
    assert not ModelValidator(window._graph).validate_all()
    assert_in_step(window)


@pytest.mark.parametrize("name", ["Rain", "Store", "Lake", "Weir", "Sum"])
def test_no_dialog_fills_an_open_input(window, name):
    """The user removed the links. Neither a new name nor OK alone brings them back."""
    show(window, Constant("Rain"), WaterStore("Store"), Reservoir("Lake"), Splitter("Weir", outlets=[["Town", 0.1]]),
         Expression("Sum", "1 + 1"), Expression("User", f"{name} * 2 + {name}"))
    editing.delete(window._graph, [], window._graph.connections)
    window._after_edit()

    def change(dialog):
        next(box for box in dialog.findChildren(QLineEdit) if box.text() == name).setText("NewName")

    edit(window, name, lambda dialog: None)
    assert sources(window, "User") == {}
    edit(window, name, change)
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
    edit(window, "Rain", lambda dialog: dialog._name_field.setText("Rainfall"))
    assert boxes.shown == [("Formulas left alone", (
        "The formulas of these elements still say \"Rain\":\nBad\nWorse\nLong\n"
        "They cannot be read, or would have more than 10000 characters with the new name. Change them by hand."))]
    assert element(window, "Good").formula == "Rainfall * 2" and element(window, "Bad").formula == "max(Rain, 2"
    assert len(long) == 10_000 and element(window, "Long").formula == long
    assert_in_step(window)
    # Without a new name there is nothing to tell, and another spelling is the same name
    edit(window, "Rainfall", lambda dialog: dialog._desc_field.setText("As measured"))
    edit(window, "Bad", lambda dialog: dialog._name_field.setText("BAD"))
    assert len(boxes.shown) == 1


def test_removed_links_and_formulas_left_alone_are_told_in_one_box(window, boxes):
    lake = Reservoir("Lake", bathymetry=[[0.0, 0.0, 0.0], [1.0, 10.0, 5.0]])
    show(window, lake, Expression("Level", "Lake.level"))
    window._graph.add_element(Expression("Bad", "Lake +"))
    window._after_edit()
    boxes.replies = [QMessageBox.StandardButton.Ok]

    def change(dialog):
        dialog._name_field.setText("Dam")
        dialog._clear_all()

    edit(window, "Lake", change)
    (title, text), = boxes.shown
    assert title == "Links removed"
    assert text.splitlines() == [
        "These links used inputs or outputs that no longer exist:", "Dam.level → Level", "Undo brings them back.", "",
        "The formulas of these elements still say \"Lake\":", "Bad",
        "They cannot be read, or would have more than 10000 characters with the new name. Change them by hand."]
    assert_in_step(window)


@pytest.mark.parametrize("make", [
    lambda: Constant("Rain"), lambda: Expression("Rain", "1 + 1"), lambda: TimeSeries("Rain", data=[[0, 1]]),
    lambda: WaterStore("Rain"), lambda: Reservoir("Rain"), lambda: Lag("Rain"), lambda: TimeHistoryResult("Rain"),
], ids=["constant", "expression", "time series", "store", "reservoir", "fields", "chart"])
def test_every_dialog_tells_which_links_a_rename_removed(window, qtbot, boxes, make):
    """Rain and rain become one input, and it cannot keep both of their links."""
    show(window, make(), Constant("Snow"), Constant("Hail"), Expression("Total", "Rain + rain"))
    graph = window._graph
    editing.delete(graph, [], graph.connections)
    for source, port in (("Hail", "Rain"), ("Snow", "rain")):
        editing.link(graph, element(window, source).id, "value", element(window, "Total").id, port)
    window._after_edit()
    before = state(window)
    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit(window, "Rain", lambda dialog: dialog._name_field.setText("Wet"))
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
    edit(window, "Rain", lambda dialog: dialog._name_field.setText("Wet"))
    assert boxes.shown == [] and element(window, "Good").formula == "rain * 2"
    assert_in_step(window)


@pytest.mark.parametrize("name, problem", [
    ("", "Name is required"), ("2nd", "must start with a letter"),
    ("pet", "already used"), ("max", "its own meaning in formulas"),
])
def test_a_bad_name_disables_ok(window, name, problem):
    open_example(window, HAWKESBURY)
    before = state(window)

    def act(dialog):
        dialog._units_field.setText("mm")
        dialog._name_field.setText(name)
        assert problem in dialog._name_err.text()
        assert not dialog._ok_btn.isEnabled()
        dialog._on_ok()   # as if the button were enabled
        assert dialog.isVisible()

    in_dialog(lambda: window._open_property_dialog(element(window, "RunoffCoeff")), act)
    assert state(window) == before


@pytest.mark.parametrize("example, name, field, units", [
    (HAWKESBURY, "RunoffCoeff", "_units_field", "%"),
    (HAWKESBURY, "Daily_Rainfall", "_units_field", "inch"),
    (HAWKESBURY, "RunoffRate", "_units_field", "inch"),
    (HAWKESBURY, "SoilMoisture", "_units_field", "ML"),
    (BLUE_MOUNTAINS, "BlueReservoir", "_vol_units", "GL"),
    (BLUE_MOUNTAINS, "BlueReservoir", "_flow_units", "cfs"),
])
def test_a_card_tells_new_units(window, example, name, field, units):
    """As they do when the file is opened again."""
    open_example(window, example)

    def change(dialog):
        widget = getattr(dialog, field)
        (widget.setText if field == "_units_field" else widget.setCurrentText)(units)

    edit(window, name, change)
    assert f"({units}" in item(window, name).toolTip()
    assert_in_step(window)


# ── The reason why OK is grey ─────────────────────────────────────────────────

def reason(dialog):
    """
    What the bottom bar of a dialog says, all of it, or "" if nothing. Fails if a
    part of the text cannot be seen, or if not all of it is there and no tooltip has it.
    """
    QApplication.processEvents()
    bar, ok = dialog._ok_btn.parentWidget(), dialog._ok_btn
    said = [label for label in bar.findChildren(QLabel) if label.text()]
    if not said:
        return ""
    label, = said
    needed = label.fontMetrics().boundingRect(label.rect(), 0, label.text())
    assert label.rect().contains(needed) and label.text().count("\n") <= 1
    assert label.visibleRegion().boundingRect() == label.rect()
    assert dialog.rect().contains(bar.geometry()) and label.geometry().right() < ok.x()
    if label.toolTip():
        assert label.text().endswith("…")
        return label.toolTip()
    return label.text().replace("\n", " ")


def scrolls_sideways(dialog):
    return dialog.findChild(QScrollArea).horizontalScrollBar().maximum() > 0


def spoil_chart(dialog):
    dialog._ymin_auto.setChecked(False)
    dialog._ymax_auto.setChecked(False)
    dialog._ymin_spin.setValue(dialog._ymax_spin.value())


@pytest.mark.parametrize("example, name, spoil, repair, problem", [
    (HAWKESBURY, "RunoffCoeff",
     lambda dialog: dialog._name_field.setText("max"),
     lambda dialog: dialog._name_field.setText("Coefficient"),
     "Name 'max' has its own meaning in formulas and cannot be used"),
    (HAWKESBURY, "PET",
     lambda dialog: dialog._clear_all(),
     lambda dialog: dialog._add_empty_row(),
     "Time series must have at least one row"),
    (HAWKESBURY, "SoilMoisture",
     lambda dialog: dialog._upper_spin.setValue(-1),
     lambda dialog: dialog._unbounded_cb.setChecked(True),
     "Upper bound must be greater than lower bound"),
    (BLUE_MOUNTAINS, "BlueReservoir",
     lambda dialog: dialog._table.item(0, 1).setText("1e12"),
     lambda dialog: dialog._clear_all(),
     "Volumes must be non-decreasing with elevation"),
    (HAWKESBURY, "RunoffRate",
     lambda dialog: dialog._formula_edit.setPlainText("Rain * RunoffCoeff"),
     lambda dialog: dialog._formula_edit.setPlainText("PET * RunoffCoeff"),
     "Unknown element(s): Rain"),
    (HAWKESBURY, "SoilMoisture_Plot",
     spoil_chart,
     lambda dialog: dialog._ymax_auto.setChecked(True),
     "Y-axis minimum must be less than maximum"),
], ids=["Constant", "TimeSeries", "WaterStore", "Reservoir", "Expression", "Chart"])
def test_the_reason_for_a_grey_ok_is_in_sight(window, example, name, spoil, repair, problem):
    open_example(window, example)

    def act(dialog):
        assert reason(dialog) == "" and not scrolls_sideways(dialog)
        spoil(dialog)
        assert not dialog._ok_btn.isEnabled()
        assert reason(dialog) == problem and not scrolls_sideways(dialog)
        repair(dialog)
        assert dialog._ok_btn.isEnabled()
        assert reason(dialog) == ""

    in_dialog(lambda: window._open_property_dialog(element(window, name)), act)


def test_a_long_reason_is_in_the_tooltip(window):
    open_example(window, HAWKESBURY)

    def act(dialog):
        names = [f"Unknown_{n}" for n in range(60)]
        dialog._formula_edit.setPlainText(" + ".join(names))
        assert reason(dialog) == f"Unknown element(s): {', '.join(names)}"
        label = dialog._ok_btn.parentWidget().findChild(QLabel)
        assert label.toolTip() and "Unknown_1, " in label.text()
        before = len(label.text())
        dialog.resize(dialog.width() * 2, dialog.height())
        assert reason(dialog) == f"Unknown element(s): {', '.join(names)}"
        assert len(label.text()) > before

        dialog._name_field.setText("")   # the first of two errors
        assert reason(dialog) == "Name is required" and not label.toolTip()

    in_dialog(lambda: window._open_property_dialog(element(window, "RunoffRate")), act)


def test_long_names_do_not_widen_a_dialog_without_end(window):
    long_name = "Rain_" * 60
    show(window, Constant("PET"), Constant(long_name), Expression(long_name + "2", "1"))
    runoff = element(window, long_name + "2")

    def act(dialog):
        width = dialog.width()
        for formula in (long_name + "3", f"{long_name}2 * 2"):   # the name last, and first
            dialog._formula_edit.setPlainText(formula)
            assert long_name in reason(dialog)
            assert dialog.width() == width < 3000 and not scrolls_sideways(dialog)

    in_dialog(lambda: window._open_property_dialog(runoff), act)


# ── The formula dialog ────────────────────────────────────────────────────────

def test_formula_in_the_dialog(window, boxes):
    path = open_example(window, HAWKESBURY)
    edit(window, "RunoffRate",
         lambda dialog: dialog._formula_edit.setPlainText(" Daily_Rainfall * 0.25\n"))
    assert element(window, "RunoffRate").formula == "Daily_Rainfall * 0.25"
    assert_in_step(window)

    window._on_save()
    window._load_file(path)
    assert (window._graph.element_count, len(window._graph.connections)) == (11, 13)
    assert boxes.shown == []


def test_formula_links_new_inputs(window):
    open_example(window, HAWKESBURY)
    edit(window, "RunoffRate",
         lambda dialog: dialog._formula_edit.setPlainText("PET + SoilMoisture.overflow"))
    assert sources(window, "RunoffRate") == {
        "PET": "PET.value", "SoilMoisture.overflow": "SoilMoisture.overflow"}
    assert_in_step(window)


@pytest.mark.parametrize("formula, name", [
    ("NetSoilInflow * 2", "RunoffRate"),
    ("NetSoilInflow * 2", "Runoff"),      # a good new name does not help
    ("RunoffRate * 2", "RunoffRate"),
    ("Daily_Rainfall *", "RunoffRate"),
    ("", "RunoffRate"),
])
def test_formula_that_loops(window, formula, name):
    """Nothing of a refused change reaches the model, the other fields included."""
    open_example(window, HAWKESBURY)
    before, runoff = state(window), element(window, "RunoffRate")
    problem = editing.formula_problem(window._graph, runoff.id, formula)
    assert problem

    def act(dialog):
        dialog._name_field.setText(name)
        dialog._desc_field.setText("New")
        dialog._units_field.setText("inch")
        dialog._formula_edit.setPlainText(formula)
        assert dialog._formula_err.text() == problem
        assert not dialog._formula_err.isHidden()
        assert not dialog._ok_btn.isEnabled()
        dialog._on_ok()   # as if the button were enabled
        assert dialog.isVisible()

    in_dialog(lambda: window._open_property_dialog(runoff), act)
    assert state(window) == before
    assert_in_step(window)


def test_a_formula_cannot_use_its_own_new_name(window):
    open_example(window, HAWKESBURY)
    before = state(window)

    def act(dialog):
        dialog._name_field.setText("Runoff")
        dialog._formula_edit.setPlainText("Runoff * 2")
        assert not dialog._ok_btn.isEnabled()

    in_dialog(lambda: window._open_property_dialog(element(window, "RunoffRate")), act)
    assert state(window) == before


def test_new_name_and_new_formula_together(window):
    open_example(window, HAWKESBURY)

    def change(dialog):
        dialog._name_field.setText("Runoff")
        dialog._formula_edit.setPlainText("PET * RunoffCoeff")

    edit(window, "RunoffRate", change)
    assert sources(window, "Runoff") == {"PET": "PET.value", "RunoffCoeff": "RunoffCoeff.value"}
    assert element(window, "NetSoilInflow").formula == "Daily_Rainfall - Runoff - ActualET"
    assert not ModelValidator(window._graph).validate_all()
    assert_in_step(window)


def test_new_name_that_another_formula_waits_for(window):
    """
    C already uses B, which nobody has. The formula is fine as long as A is not
    called B, so OK must not stop halfway: both changes reach the model.
    """
    show(window, Constant("Rain"), Expression("A", "Rain"), Expression("C", "B * 2"))
    a = element(window, "A")

    def change(dialog):
        dialog._name_field.setText("B")
        dialog._formula_edit.setPlainText("C + Rain")

    edit(window, "A", change)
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
    problem = editing.formula_problem(window._graph, a.id, a.formula)
    assert problem

    def change(dialog):
        assert dialog._formula_err.text() == problem   # shown, but no obstacle
        assert reason(dialog) == problem
        dialog._name_field.setText("Sum")
        dialog._desc_field.setText("Both")
        dialog._units_field.setText("mm")

    edit(window, "A", change)
    assert (a.name, a.description, a.output_units) == ("Sum", "Both", "mm")
    assert a.formula == "Rain + B" and element(window, "B").formula == "Sum * 2"
    assert set(window._graph.connections) == links
    assert_in_step(window)


def test_a_formula_with_a_deleted_input_keeps_its_text(window, qtbot):
    open_example(window, HAWKESBURY)
    item(window, "PET").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    edit(window, "ActualET", lambda dialog: dialog._desc_field.setText("To do"))
    assert element(window, "ActualET").formula == "min(PET, Daily_Rainfall * 0.7)"
    assert element(window, "ActualET").description == "To do"
    assert_in_step(window)


# ── The reservoir's curve ─────────────────────────────────────────────────────

def test_clearing_the_curve_in_the_dialog(window, boxes):
    path = open_example(window, BLUE_MOUNTAINS)
    curve = element(window, "BlueReservoir").bathymetry
    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit(window, "BlueReservoir", lambda dialog: dialog._clear_all())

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
        for row in curve:
            dialog._add_table_row(*row)

    edit(window, "BlueReservoir", restore)
    assert sources(window, "EvapLoss")["BlueReservoir.area"] == "BlueReservoir.area"
    assert len(boxes.shown) == 1
    assert_in_step(window)


def test_links_that_stay_give_no_message(window, boxes):
    open_example(window, BLUE_MOUNTAINS)
    edit(window, "BlueReservoir", lambda dialog: dialog._initial_volume_spin.stepUp())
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

    def remove(dialog):
        dialog.findChild(QTableWidget).setCurrentCell(0, 0)
        next(b for b in dialog.findChildren(QPushButton) if "Remove row" in b.text()).click()

    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit(window, "Weir", remove)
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
def test_element_deleted_while_its_dialog_is_open(window, qtbot, example, name):
    open_example(window, example)
    window._canvas.zoom_to_fit()
    gone, after = element(window, name).id, []

    def act(dialog):
        editing.delete(window._graph, [gone])
        window._scene.sync(window._graph)
        after.append(state(window))
        dialog._name_field.setText("Other")
        dialog._ok_btn.click()
        assert not dialog.isVisible()

    in_dialog(
        lambda: qtbot.mouseDClick(
            window._canvas.viewport(), LEFT, pos=place(window, item(window, name))),
        act)
    assert after == [state(window)]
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
