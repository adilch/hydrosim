"""The canvas shows the model, and the fixtures that all window tests rely on."""
from pathlib import Path

import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtWidgets import QMessageBox

from hydrosim.gui.canvas.connection_item import TempConnectionItem
from hydrosim.gui.canvas.port_item import PortItem
from hydrosim.model import editing, snapshot
from hydrosim.model.base import PortType
from hydrosim.model.elements import Constant, Expression, LookupTable, TimeHistoryResult
from hydrosim.model.graph import ModelGraph
from tests.test_gui.conftest import crowd, in_dialog, item, open_example

HAWKESBURY = "Hawkesbury_Water_Balance_2020"


def dots(window):
    return sum(isinstance(i, PortItem) for i in window._scene.items())


def dot(window, name, side=PortType.INPUT):
    return item(window, name).dot(side)


def positions(graph):
    return {element.name: element.position for element in graph.elements.values()}


def show_chart(window, n_links):
    """Rain and Chart on the canvas, with this many links from one to the other."""
    graph = window._graph
    rain, chart = Constant("Rain", 2.0), TimeHistoryResult("Chart", position=(400.0, 0.0))
    editing.add(graph, rain)
    editing.add(graph, chart)
    links = [editing.link(graph, rain.id, "value", chart.id, f"series_{n}")
             for n in range(1, n_links + 1)]
    window._scene.sync(graph)
    return links


# ── Drawing the model ─────────────────────────────────────────────────────────

def test_redrawing_leaves_no_stray_dots(window):
    open_example(window, HAWKESBURY)
    old = {dot for shown in window._scene.element_items.values() for dot in shown.childItems()}
    assert dots(window) == len(old) == 16       # 4 inputs, 2 charts, and 5 with one on each side
    window._scene.sync(window._graph)
    assert {shown for shown in window._scene.items() if isinstance(shown, PortItem)} == old

    window._scene.sync(ModelGraph())            # so that every dot is made again
    window._scene.sync(window._graph)
    assert dots(window) == 16
    assert not old & set(window._scene.items())


def test_sync_shows_exactly_the_model(window):
    open_example(window, HAWKESBURY)
    keep = item(window, "SoilMoisture")
    keep.setSelected(True)
    editing.delete(window._graph, [item(window, "RunoffRate").element.id])
    window._scene.sync(window._graph)
    assert set(window._scene.element_items) == set(window._graph.elements)
    assert set(window._scene.connection_items) == set(window._graph.connections)
    assert item(window, "SoilMoisture") is keep and keep.isSelected()
    for link in window._scene.connection_items.values():
        assert link.from_port_item.scene() and link.to_port_item.scene()


def test_sync_adds_what_is_new(window):
    show_chart(window, n_links=1)
    editing.add(window._graph, Expression("Runoff", "Rain * 2", position=(200.0, 50.0)))
    window._scene.sync(window._graph)
    assert item(window, "Runoff").pos() == QPointF(200.0, 50.0)
    assert set(window._scene.connection_items) == set(window._graph.connections)
    assert len(window._scene.connection_items) == 2


def test_links_follow_after_ports_change(window):
    open_example(window, HAWKESBURY)
    runoff = item(window, "RunoffRate")
    editing.set_formula(window._graph, runoff.element.id, "RunoffCoeff * PET")
    window._scene.sync(window._graph)

    links = window._scene.connection_items.values()
    into   = [link for link in links if link.to_port_item.parentItem() is runoff]
    out_of = [link for link in links if link.from_port_item.parentItem() is runoff]
    assert into and out_of
    before = [link._end for link in into] + [link._start for link in out_of]
    runoff.moveBy(0, 300)
    after = [link._end for link in into] + [link._start for link in out_of]
    assert after == [point + QPointF(0, 300) for point in before]


def test_sync_shows_the_elements_of_a_restored_model(window):
    """An undo replaces the whole model by new objects with the same ids."""
    open_example(window, HAWKESBURY)
    before = snapshot.take(window._graph, window._sim_settings)
    old_places = positions(window._graph)
    card = item(window, "SoilMoisture")
    editing.move(window._graph, {card.element.id: (950.0, 580.0)})
    editing.delete(window._graph, [item(window, "RunoffRate").element.id])
    window._scene.sync(window._graph)

    window._graph, _ = snapshot.restore(before)
    window._scene.sync(window._graph)

    assert item(window, "SoilMoisture") is card
    for element_id, element in window._graph.elements.items():
        shown = window._scene.element_items[element_id]
        assert shown.element is element
        assert (shown.x(), shown.y()) == old_places[element.name]
        assert [one.side for one in shown.childItems()] == [
            side for side, needed in ((PortType.INPUT, element.input_ports), (PortType.OUTPUT, element.output_ports))
            if needed]
    for link_id, link in window._graph.connections.items():
        assert window._scene.connection_items[link_id].connection is link
    assert dots(window) == 16


def test_sync_writes_nothing_into_the_model(window):
    open_example(window, HAWKESBURY)
    soil = window._graph.get_element_by_name("SoilMoisture")
    editing.move(window._graph, {soil.id: (11, 22)})
    before = positions(window._graph)
    reported = []
    window._scene.element_moved.connect(lambda *args: reported.append(args))
    window._scene.sync(window._graph)
    assert item(window, "SoilMoisture").pos() == QPointF(11, 22)
    assert positions(window._graph) == before
    assert not reported and not window._modified

    item(window, "SoilMoisture").moveBy(5, 0)   # moves are still reported afterwards
    assert reported == [(soil.id, 16.0, 22.0)]


@pytest.mark.parametrize("zoom_after", [1.0, 2.0])
def test_a_deleted_card_is_forgotten(window, zoom_after):
    """
    The scene files cards and dots by the areas of the canvas that they touch, and
    takes them out of the areas they touch when they are removed. If their outline
    is another one by then, an area keeps a pointer to a card that no longer
    exists, and the app is aborted when that area is drawn. A graphics effect on
    the card is enough for that: its margin counts, but it depends on the zoom and
    is lost for the dots of a card that leaves the scene.
    """
    everywhere = window._scene.sceneRect()
    crowd(window)
    assert len(window._scene.items(everywhere)) == 120   # each card has one dot
    window._canvas.scale(zoom_after, zoom_after)

    for element_id, card in list(window._scene.element_items.items()):
        gone = {card, *card.childItems()}
        editing.delete(window._graph, [element_id])
        window._scene.sync(window._graph)
        assert not gone & set(window._scene.items(everywhere)), card.pos()


# ── Dots ──────────────────────────────────────────────────────────────────────

def test_a_dot_is_kept_as_long_as_it_is_needed(window):
    show_chart(window, n_links=1)
    rain = window._graph.get_element_by_name("Rain")
    old = dot(window, "Rain", PortType.OUTPUT)
    rain.value = 3.0
    rain.output_ports["value"].units = "mm"   # what the Constant dialog does
    window._scene.sync(window._graph)
    assert dot(window, "Rain", PortType.OUTPUT) is old
    assert "(mm)" in item(window, "Rain").toolTip()
    assert dots(window) == 2


def test_a_dot_goes_with_the_last_input(window):
    """And comes back with the first."""
    curve = LookupTable("Curve")
    editing.add(window._graph, curve)
    for read_with, n_dots in (("month", 1), ("input", 2), ("month", 1), ("input", 2)):
        curve.set_parameters({"read_with": read_with})
        window._scene.sync(window._graph)
        assert bool(curve.input_ports) == (n_dots == 2) == (dot(window, "Curve") is not None)
        assert dots(window) == n_dots


def test_links_follow_a_renumbered_chart(window):
    """Deleting the first of three links makes series_2 and series_3 one less."""
    first, *others = show_chart(window, n_links=3)
    editing.delete(window._graph, [], [first.id])
    window._scene.sync(window._graph)

    assert set(window._scene.connection_items) == {link.id for link in others}
    for link, port_name, beside in zip(others, ("series_1", "series_2"), (-3, 3), strict=True):
        shown = window._scene.connection_items[link.id]
        assert shown.toolTip() == f"Rain.value → Chart.{port_name}"
        assert shown.to_port_item is dot(window, "Chart")
        assert shown._end == shown.to_port_item.scene_connection_point() + QPointF(0, beside)
    assert dot(window, "Chart")._connected
    assert "Inputs: series_1, series_2, series_3" in item(window, "Chart").toolTip()


def test_a_dot_is_connected_only_with_a_link(window):
    links = show_chart(window, n_links=2)
    rain = dot(window, "Rain", PortType.OUTPUT)
    editing.delete(window._graph, [], [links[0].id])
    window._scene.sync(window._graph)
    assert rain._connected
    editing.delete(window._graph, [], [links[1].id])
    window._scene.sync(window._graph)
    assert not rain._connected
    assert not dot(window, "Chart")._connected


def test_an_input_and_an_output_of_the_same_name(window):
    """An element named "value" gives a formula an input with its output's name."""
    editing.add(window._graph, Constant("value", 2.0))
    editing.add(window._graph, Expression("Double", "value * 2", position=(300.0, 0.0)))
    window._scene.sync(window._graph)
    link, = window._scene.connection_items.values()
    assert link.to_port_item is dot(window, "Double", PortType.INPUT)
    assert link.to_port_item._connected
    assert not dot(window, "Double", PortType.OUTPUT)._connected

    double = window._graph.get_element_by_name("Double")
    editing.set_formula(window._graph, double.id, "2")
    window._scene.sync(window._graph)
    assert not dot(window, "Double", PortType.INPUT)._connected
    assert dots(window) == 3        # a formula can name something at any time, so it keeps the left one


def test_a_card_changes_size_only_when_told(window):
    """
    Qt files the card under its outline. If that changed with the model, a card
    that got a shorter name and was then deleted would crash the app on a later click.
    """
    show_chart(window, n_links=1)
    chart = item(window, "Chart")
    editing.rename(window._graph, chart.element.id, "A_chart_with_a_long_name")
    window._scene.sync(window._graph)
    wide = chart.boundingRect()
    editing.rename(window._graph, chart.element.id, "C")
    assert chart.boundingRect() == wide
    window._scene.sync(window._graph)
    assert chart.boundingRect().width() < wide.width()


def test_a_link_without_its_port_is_left_out(window):
    """No edit in the window leaves one behind, but it must not close the app."""
    show_chart(window, n_links=1)
    runoff = Expression("Runoff", "Rain * 2")
    editing.add(window._graph, runoff)
    runoff.set_formula("2")
    window._scene.sync(window._graph)
    assert len(window._graph.connections) == 2
    assert len(window._scene.connection_items) == 1


# ── Drawing a link ────────────────────────────────────────────────────────────

def place(window, shown, x=0.0, y=0.0):
    """Where a point of a card or a dot is in the view, for the mouse."""
    return window._canvas.mapFromScene(shown.mapToScene(QPointF(x, y)))


def test_the_mouse_is_free_after_drawing_a_link(window, qtbot):
    show_chart(window, n_links=0)
    window._canvas.zoom_to_fit()
    viewport, left = window._canvas.viewport(), Qt.MouseButton.LeftButton
    end = place(window, dot(window, "Chart"))
    qtbot.mousePress(
        viewport, left, pos=place(window, dot(window, "Rain", PortType.OUTPUT)))
    qtbot.mouseMove(viewport, end)
    qtbot.mouseRelease(viewport, left, pos=end)
    assert len(window._graph.connections) == 1

    qtbot.mouseClick(viewport, left, pos=place(window, item(window, "Chart"), 80, 20))
    assert item(window, "Chart").isSelected()


@pytest.mark.parametrize("source_is_deleted", [False, True])
def test_sync_cancels_a_link_drag(window, qtbot, source_is_deleted):
    show_chart(window, n_links=1)
    window._canvas.zoom_to_fit()
    viewport = window._canvas.viewport()
    start = place(window, dot(window, "Rain", PortType.OUTPUT))
    end   = place(window, dot(window, "Chart"))
    qtbot.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(viewport, end)
    assert any(isinstance(i, TempConnectionItem) for i in window._scene.items())

    if source_is_deleted:
        editing.delete(window._graph, [item(window, "Rain").element.id])
    window._scene.sync(window._graph)
    assert not any(isinstance(i, TempConnectionItem) for i in window._scene.items())

    links = window._graph.connections
    qtbot.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    assert window._graph.connections == links


# ── New and Open ──────────────────────────────────────────────────────────────

def test_new_empties_the_canvas(window):
    open_example(window, HAWKESBURY)
    window._on_new()
    assert window._scene.items() == []
    assert not window._scene.element_items and not window._scene.connection_items


def test_opening_the_same_file_again_starts_fresh(window):
    """The ids are the same, but the cards keep nothing of their old state."""
    path = open_example(window, HAWKESBURY)
    chart = item(window, "SoilMoisture_Plot")
    chart.setSelected(True)
    window._scene.mark_results_available([chart.element.id])
    window._load_file(path)
    assert not window._scene.selectedItems()
    assert not any(i._has_results for i in window._scene.element_items.values())


# ── The fixtures ──────────────────────────────────────────────────────────────

def test_the_window_keeps_its_files_in_the_temporary_home(window, home):
    path = open_example(window, HAWKESBURY)
    editing.delete(window._graph, [item(window, "PET").element.id])
    window._after_edit()
    window._autosave()
    assert Path.home() == home and path.parent == home
    kept = {p.name for p in (home / ".hydrosim").rglob("*") if p.is_file()}
    assert kept == {"preferences.json", window._autosave_file.name}


def test_boxes_answer_from_the_replies(window, boxes):
    window._graph.add_element(Constant("Rain"))
    window._after_edit()
    boxes.replies = [QMessageBox.StandardButton.Save, ""]
    window._on_new()
    assert boxes.shown == [
        ("Unsaved Changes", "You have unsaved changes.\nDo you want to save before continuing?"),
        ("Save Model As", "Untitled.hydrosim"),
    ]


def test_a_box_without_a_reply_fails_the_test(window, boxes):
    window._graph.add_element(Constant("Rain"))
    window._after_edit()
    with pytest.raises(pytest.fail.Exception, match="Unsaved Changes"):
        window._on_new()
    assert boxes.shown == [
        ("Unsaved Changes", "You have unsaved changes.\nDo you want to save before continuing?")]


def test_in_dialog_works_on_the_dialog_that_opens(window):
    show_chart(window, n_links=0)
    rain = window._graph.get_element_by_name("Rain")

    def change_value(dialog):
        dialog._value_spin.setValue(7.0)
        dialog._ok_btn.click()

    in_dialog(lambda: window._open_property_dialog(rain), change_value)
    assert rain.value == 7.0


def test_in_dialog_passes_errors_on(window):
    show_chart(window, n_links=0)
    rain = window._graph.get_element_by_name("Rain")
    with pytest.raises(ZeroDivisionError):
        in_dialog(lambda: window._open_property_dialog(rain), lambda dialog: 1 / 0)
    with pytest.raises(pytest.fail.Exception, match="No dialog was opened"):
        in_dialog(lambda: None, lambda dialog: None)
