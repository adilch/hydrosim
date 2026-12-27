"""Links that can be told apart: side by side, faded beside a selection, and easy to click. And the grid behind them."""
from pathlib import Path

import numpy as np
import pytest
from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QHelpEvent, QImage, QPainter
from PyQt6.QtWidgets import QApplication, QToolTip

from hydrosim.gui.canvas.connection_item import ConnectionItem, _bezier_path
from hydrosim.gui.canvas.scene import HydroScene, grid_step
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.base import PortType
from hydrosim.model.elements import Constant, TimeHistoryResult, WaterStore
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    LEFT, assert_in_step, crowd, draw_link, element, item, open_example, press, state,
)
from tests.test_gui.test_undo import HAWKESBURY, undo

OUTPUTS = ("storage", "overflow", "deficit")


def store_and_chart(window, outputs=OUTPUTS, chart_at=(500.0, 0.0)):
    """A store with links from these outputs to the series of a chart, in this order, at 100 %."""
    graph = window._graph
    store, chart = WaterStore("Store"), TimeHistoryResult("Chart", position=chart_at)
    editing.add(graph, store)
    editing.add(graph, chart)
    for n, output in enumerate(outputs, start=1):
        editing.link(graph, store.id, output, chart.id, f"series_{n}")
    window._after_edit()
    window._canvas.zoom_reset()
    window._canvas.centerOn(250, 20)


def links(window, source, target):
    """The links from one element to another as they are shown, by the output they come from."""
    ends = element(window, source).id, element(window, target).id
    return {shown.connection.from_port_name: shown for shown in window._scene.connection_items.values()
            if (shown.connection.from_element_id, shown.connection.to_element_id) == ends}


def beside_the_dots(window, source, target):
    """How far below the middle of the two dots each link begins and ends, by its output."""
    start = item(window, source).dot(PortType.OUTPUT).scene_connection_point()
    end   = item(window, target).dot(PortType.INPUT).scene_connection_point()
    places = {}
    for output, shown in links(window, source, target).items():
        path = shown.path()
        first, last = path.pointAtPercent(0) - start, path.pointAtPercent(1) - end
        assert (first.x(), last.x()) == pytest.approx((0, 0)) and first.y() == pytest.approx(last.y())
        places[output] = round(first.y(), 6)
    return places


def click(window, qtbot, x, y):
    """Click this place of the canvas, and say which links are selected then, by their outputs."""
    qtbot.mouseClick(window._canvas.viewport(), LEFT, pos=window._canvas.mapFromScene(QPointF(x, y)))
    return [shown.connection.from_port_name for shown in window._scene.selectedItems()]


def faded(window):
    """The links that are drawn faded. All others are at full strength."""
    shown = window._scene.connection_items.values()
    assert {link.opacity() for link in shown} <= {1.0, theme.CONN_FADED_OPACITY}
    return {link for link in shown if link.opacity() < 1}


def links_of(window, *names):
    ids = {element(window, name).id for name in names}
    return {shown for shown in window._scene.connection_items.values()
            if ids & {shown.connection.from_element_id, shown.connection.to_element_id}}


def colour_at(window, place):
    """The colour in which the canvas is drawn at this place of the scene."""
    image = window._canvas.viewport().grab().toImage()
    pixel = window._canvas.mapFromScene(place)
    return image.pixelColor(pixel)


# ── Side by side ──────────────────────────────────────────────────────────────

def test_three_links_to_a_chart_lie_side_by_side(window, qtbot):
    open_example(window, HAWKESBURY)
    draw_link(window, qtbot, "SoilMoisture", "deficit", "SoilMoisture_Plot", "series_3")
    assert beside_the_dots(window, "SoilMoisture", "SoilMoisture_Plot") == {
        "storage": -6, "overflow": 0, "deficit": 6}
    assert_in_step(window)

    window._scene.clearSelection()
    links(window, "SoilMoisture", "SoilMoisture_Plot")["overflow"].setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert beside_the_dots(window, "SoilMoisture", "SoilMoisture_Plot") == {"storage": -3, "deficit": 3}
    assert_in_step(window)


def test_links_stay_side_by_side_when_a_card_moves(window):
    store_and_chart(window)
    item(window, "Store").moveBy(30, 70)
    item(window, "Chart").moveBy(-20, 10)
    assert beside_the_dots(window, "Store", "Chart") == {"storage": -6, "overflow": 0, "deficit": 6}


def test_one_link_ends_at_the_dots(window):
    open_example(window, HAWKESBURY)
    assert beside_the_dots(window, "SoilMoisture", "ShallowGroundwater") == {"overflow": 0}


def test_a_link_back_is_no_link_beside(window):
    store_and_chart(window, outputs=())
    other = WaterStore("Other", position=(300.0, 200.0))
    store = element(window, "Store")
    editing.add(window._graph, other)
    editing.link(window._graph, store.id, "overflow", other.id, "inflow")
    editing.link(window._graph, other.id, "overflow", store.id, "inflow")
    window._after_edit()
    assert beside_the_dots(window, "Store", "Other") == beside_the_dots(window, "Other", "Store") == {"overflow": 0}


def test_the_order_is_that_of_the_outputs(window):
    store_and_chart(window, outputs=("deficit", "overflow", "storage"))
    wanted = {"storage": -6, "overflow": 0, "deficit": 6}
    assert beside_the_dots(window, "Store", "Chart") == wanted
    path = Path.home() / "links.hydrosim"
    ModelSerialiser.save(window._graph, window._sim_settings, path)
    window._load_file(path)
    assert beside_the_dots(window, "Store", "Chart") == wanted


def test_links_from_one_output_are_in_the_order_of_the_inputs(window):
    store_and_chart(window, outputs=())
    store, other = element(window, "Store"), WaterStore("Other", position=(300.0, 200.0))
    editing.add(window._graph, other)
    for input_name in ("outflow", "inflow"):
        editing.link(window._graph, store.id, "overflow", other.id, input_name)
    window._after_edit()
    places = {shown.connection.to_port_name: shown._end.y() for shown in window._scene.connection_items.values()}
    middle = item(window, "Other").dot(PortType.INPUT).scene_connection_point().y()
    assert places == {"inflow": middle - 3, "outflow": middle + 3}


def corners(link):
    """The four points that make the curve of a link."""
    path = link.path()
    if path.elementCount() == 1:        # its ends are at the same place
        return 4 * [QPointF(path.elementAt(0).x, path.elementAt(0).y)]
    assert path.elementCount() == 4
    return [QPointF(path.elementAt(n).x, path.elementAt(n).y) for n in range(4)]


def nearest(first, second):
    """The smallest distance between two links, along all of their length."""
    return distance(curve(corners(first), 201), curve(corners(second), 401))


def curve(four, count=161):
    """So many places along the curve that these four points make, one row for each."""
    t = np.linspace(0, 1, count)[:, None]
    a, b, c, d = (np.array([corner.x(), corner.y()]) for corner in four)
    return (1 - t)**3 * a + 3 * (1 - t)**2 * t * b + 3 * (1 - t) * t**2 * c + t**3 * d


def distance(places, line):
    begins, steps = line[:-1], line[1:] - line[:-1]
    along = np.clip(((places[:, None] - begins) * steps).sum(2) / np.maximum((steps**2).sum(1), 1e-12), 0, 1)
    return np.sqrt(((places[:, None] - begins - along[..., None] * steps)**2).sum(2).min())


def cross(first, second):
    """
    Whether two lines of places go through each other. Lines that lie on each other do not: with
    one dot exactly below the other that cannot be avoided, and there only the rounding differs.
    """
    def side(a, b, place):
        """On which side of the line from a to b."""
        along, away = b - a, place - a
        product = along[..., 0] * away[..., 1] - along[..., 1] * away[..., 0]
        return np.where(np.abs(product) < 1e-6, 0, np.sign(product))

    a, b, c, d = first[:-1, None], first[1:, None], second[None, :-1], second[None, 1:]
    return bool(((side(a, b, c) * side(a, b, d) < 0) & (side(c, d, a) * side(c, d, b) < 0)).any())


def put_chart(window, right, below):
    """Move the chart until its dot is so far to the right of the dot of the store, and below it."""
    start = item(window, "Store").dot(PortType.OUTPUT).scene_connection_point()
    end   = item(window, "Chart").dot(PortType.INPUT).scene_connection_point()
    away  = start + QPointF(right, below) - end
    item(window, "Chart").moveBy(away.x(), away.y())


@pytest.mark.parametrize("right", [80, 150, 300, 600])
@pytest.mark.parametrize("count", [2, 3, 8])
def test_links_of_a_group_are_apart_along_their_whole_length(window, count, right):
    outputs = sorted((OUTPUTS * 3)[:count], key=OUTPUTS.index)
    store_and_chart(window, outputs)
    group = sorted(window._scene.connection_items.values(), key=lambda link: link.connection.to_port_name)
    assert [link.connection.from_port_name for link in group] == outputs
    too_near = {}
    for below in (0, 150, 300, 600, -150, -300, -600):
        put_chart(window, right, below)
        for end in (0, 3):
            heights = [corners(link)[end].y() for link in group]
            assert np.diff(heights) == pytest.approx(6)
        distance = min(nearest(*pair) for pair in zip(group, group[1:]))
        if distance < 4:
            too_near[below] = round(float(distance), 2)
    assert not too_near


@pytest.mark.parametrize("right", [0, 10, 20, 30, 40, 50, 60, 70])
@pytest.mark.parametrize("count", [2, 3, 8])
def test_links_of_a_group_do_not_cross_where_the_dots_are_close(window, count, right):
    """And they are nowhere nearer to each other than one curve moved straight down would be to itself."""
    outputs = sorted((OUTPUTS * 3)[:count], key=OUTPUTS.index)
    store_and_chart(window, outputs)
    group = sorted(window._scene.connection_items.values(), key=lambda link: link.connection.to_port_name)
    wrong = {}
    for below in (0, 5, -5, 15, -15, 40, -40, 150, -150, 600, -600):
        put_chart(window, right, below)
        path, _ = _bezier_path(QPointF(0, 0), QPointF(right, below))       # of one link alone
        alone = curve([QPointF(path.elementAt(n).x, path.elementAt(n).y) for n in range(4)])
        moved = alone + [0, 6]
        needed = 0 if cross(alone, moved) else distance(alone, moved)
        lines = [curve(corners(link)) for link in group]
        for end in (0, -1):
            assert np.diff([line[end][1] for line in lines]) == pytest.approx(6)
        pairs = list(zip(lines, lines[1:]))
        crossing, smallest = sum(cross(*pair) for pair in pairs), min(distance(*pair) for pair in pairs)
        if crossing or smallest < needed - 0.05:
            wrong[below] = crossing, round(float(smallest), 2), round(float(needed), 2)
    assert not wrong


@pytest.mark.parametrize("below", [5, 40, 150, -600])
@pytest.mark.parametrize("count", [2, 8])
def test_links_do_not_jump_when_the_dots_come_close(window, count, below):
    store_and_chart(window, sorted((OUTPUTS * 3)[:count], key=OUTPUTS.index))
    group = list(window._scene.connection_items.values())
    before = None
    for right in range(100, 59, -1):
        put_chart(window, right, below)
        lines = np.array([curve(corners(link)) for link in group])
        if before is not None:
            assert np.abs(lines - before).max() <= 3, right
        before = lines


def test_one_link_alone_keeps_its_curve(window):
    store_and_chart(window, outputs=("storage",))
    link, = window._scene.connection_items.values()
    for right, reach in ((80, 50), (300, 135), (600, 200), (-200, 90)):
        for below in (0, 150, -600):
            put_chart(window, right, below)
            start, first, second, end = corners(link)
            assert end - start == QPointF(right, below)
            assert (first - start, end - second) == (QPointF(reach, 0), QPointF(reach, 0))


def test_links_that_turn_back_are_one_below_the_other(window):
    """They would come together in the middle if they moved sideways like the others."""
    store_and_chart(window)
    group = links(window, "Store", "Chart")
    for below in (150, -300):
        put_chart(window, -200, below)
        middle = corners(group["overflow"])
        for output, beside in (("storage", -6), ("deficit", 6)):
            assert corners(group[output]) == [corner + QPointF(0, beside) for corner in middle]


# ── The links of the selection ────────────────────────────────────────────────

def test_the_links_of_a_selected_card_stand_out(window):
    open_example(window, HAWKESBURY)
    every = set(window._scene.connection_items.values())
    assert faded(window) == set()
    item(window, "SoilMoisture").setSelected(True)
    assert len(links_of(window, "SoilMoisture")) == 4
    assert faded(window) == every - links_of(window, "SoilMoisture")
    item(window, "PET").setSelected(True)
    assert faded(window) == every - links_of(window, "SoilMoisture", "PET")
    window._scene.clearSelection()
    assert faded(window) == set()


def test_all_of_a_link_fades(window):
    store_and_chart(window, outputs=("storage",))
    editing.add(window._graph, Constant("Alone", position=(0.0, 200.0)))
    window._after_edit()
    link, = window._scene.connection_items.values()
    parts = {"line": link.path().pointAtPercent(0.5), "circle": link._start + QPointF(2, 0),
             "arrowhead": link._end - QPointF(6, 0)}
    usual = {part: colour_at(window, place) for part, place in parts.items()}
    item(window, "Alone").setSelected(True)
    for part, place in parts.items():
        assert colour_at(window, place).lightness() > usual[part].lightness() + 40, part
    item(window, "Store").setSelected(True)
    assert {part: colour_at(window, place) for part, place in parts.items()} == usual


def test_the_links_stay_faded_after_an_edit(window):
    open_example(window, HAWKESBURY)
    item(window, "SoilMoisture").setSelected(True)
    editing.delete(window._graph, [], [next(iter(links_of(window, "PET"))).connection.id])
    window._after_edit()
    others = set(window._scene.connection_items.values()) - links_of(window, "SoilMoisture")
    assert faded(window) == others != set()

    editing.delete(window._graph, [element(window, "SoilMoisture").id])
    window._after_edit()
    assert not window._scene.selectedItems() and faded(window) == set()


def test_a_selected_link_stays_blue_beside_a_selected_card(window):
    store_and_chart(window)
    editing.add(window._graph, Constant("Alone", position=(0.0, 200.0)))
    window._after_edit()
    chosen = links(window, "Store", "Chart")["overflow"]
    chosen.setSelected(True)
    assert faded(window) == set()       # no card is selected
    item(window, "Alone").setSelected(True)
    assert faded(window) == links_of(window, "Store") - {chosen}
    assert colour_at(window, chosen.path().pointAtPercent(0.5)) == QColor(theme.SEL_BLUE)
    chosen.setSelected(False)
    assert faded(window) == links_of(window, "Store")


def test_links_are_faded_once_when_the_model_is_drawn(window, monkeypatch):
    """Not again for each selected link that is taken off the canvas."""
    open_example(window, HAWKESBURY)
    for shown in (*window._scene.element_items.values(), *window._scene.connection_items.values()):
        shown.setSelected(True)
    calls, original = [], ConnectionItem.set_faded
    monkeypatch.setattr(ConnectionItem, "set_faded", lambda link, faded: (calls.append(link), original(link, faded)))
    window._scene.sync(window._graph)
    assert len(window._scene.connection_items) == 14
    assert len(calls) == 14
    calls.clear()
    window._scene.clearSelection()      # it goes on as before afterwards
    assert len(calls) == 14


# ── A click on a link ─────────────────────────────────────────────────────────

def test_a_click_near_a_link_selects_it(window, qtbot):
    store_and_chart(window)         # three level lines, at 14, 20 and 26
    assert click(window, qtbot, 300, 14 - 3) == ["storage"]
    assert click(window, qtbot, 300, 14 - 8) == []
    assert click(window, qtbot, 300, 26 + 3) == ["deficit"]
    assert click(window, qtbot, 300, 26 + 8) == []
    for y, output in ((14, "storage"), (20, "overflow"), (26, "deficit")):
        assert click(window, qtbot, 300, y) == [output]


def click_on(window, qtbot, link, part, modifier=Qt.KeyboardModifier.NoModifier):
    """Click exactly on the line of a link, at this part of its length, and give what is selected then."""
    place = link.path().pointAtPercent(part)
    window._canvas.centerOn(place)
    qtbot.mouseClick(window._canvas.viewport(), LEFT, modifier, window._canvas.mapFromScene(place))
    return set(window._scene.selectedItems())


def wrong_clicks(window, qtbot, group):
    """The links of which a click on their own line does not select them alone, and where."""
    return [(link.toolTip(), part) for link in group for part in (0.25, 0.5, 0.75)
            if click_on(window, qtbot, link, part) != {link}]


@pytest.mark.parametrize("chart_at", [(300.0, 150.0), (300.0, 300.0), (260.0, 600.0), (300.0, -300.0)])
def test_a_click_on_a_sloping_link_selects_it(window, qtbot, chart_at):
    store_and_chart(window, chart_at=chart_at)
    assert wrong_clicks(window, qtbot, links(window, "Store", "Chart").values()) == []


@pytest.mark.parametrize("name, count", [(HAWKESBURY, 2), ("BlueMountains_Reservoir_2020", 2),
                                         ("water_supply_system", 4)])
def test_a_click_on_a_link_in_the_examples(window, qtbot, name, count):
    open_example(window, name)
    window._canvas.zoom_reset()
    ends = [(link.from_port_item, link.to_port_item) for link in window._scene.connection_items.values()]
    group = [link for link in window._scene.connection_items.values()
             if ends.count((link.from_port_item, link.to_port_item)) > 1]
    assert len(group) == count
    assert wrong_clicks(window, qtbot, group) == []


def test_a_click_between_two_links_takes_the_nearer(window, qtbot):
    store_and_chart(window)         # three level lines, at 14, 20 and 26
    assert click(window, qtbot, 300, 16) == ["storage"]
    assert click(window, qtbot, 300, 18) == ["overflow"]
    assert click(window, qtbot, 300, 22) == ["overflow"]
    assert click(window, qtbot, 300, 24) == ["deficit"]


def point_at(window, qtbot, place):
    """Move the pointer to this place of the scene. Gives the links that are shown as hovered."""
    qtbot.mouseMove(window._canvas.viewport(), window._canvas.mapFromScene(place))
    QApplication.processEvents()
    return [link for link in window._scene.connection_items.values()
            if link.pen().widthF() == theme.CONN_HOVER_W]


def tooltip_at(window, place):
    """The tooltip that comes up when the pointer rests at this place of the scene."""
    viewport = window._canvas.viewport()
    pixel = window._canvas.mapFromScene(place)
    QToolTip.hideText()
    QApplication.sendEvent(viewport, QHelpEvent(QEvent.Type.ToolTip, pixel, viewport.mapToGlobal(pixel)))
    return QToolTip.text()


@pytest.mark.parametrize("chart_at", [(500.0, 0.0), (300.0, 150.0), (260.0, 600.0), (300.0, -300.0)])
def test_the_link_that_is_named_is_the_one_that_a_click_takes(window, qtbot, chart_at):
    store_and_chart(window, chart_at=chart_at)
    group = list(links(window, "Store", "Chart").values())
    wrong = []
    for link in group:
        middle = link.path().pointAtPercent(0.5)
        angle  = np.radians(link.path().angleAtPercent(0.5))
        across = QPointF(np.sin(angle), np.cos(angle))
        window._canvas.centerOn(middle)
        for beside in (-3, -2, -1, 0, 1, 2, 3):
            pixel = window._canvas.mapFromScene(middle + across * beside)
            place = window._canvas.mapToScene(pixel)        # the pointer is at whole pixels
            least = min(link.distance_to(place) for link in group)
            hovered, named = point_at(window, qtbot, place), tooltip_at(window, place)
            qtbot.mouseClick(window._canvas.viewport(), LEFT, pos=pixel)
            chosen, = window._scene.selectedItems()
            window._scene.clearSelection()
            if (hovered, named, chosen.distance_to(place)) != ([chosen], chosen.toolTip(), least):
                wrong.append((chosen.toolTip(), beside, [link.toolTip() for link in hovered], named))
    assert not wrong


def test_the_pointer_hovers_one_link_after_the_other(window, qtbot):
    store_and_chart(window)         # three level lines, at 14, 20 and 26
    group = links(window, "Store", "Chart")
    found = [point_at(window, qtbot, QPointF(300, y)) for y in range(4, 37)]
    assert all(len(hovered) <= 1 for hovered in found)
    assert found[0] == found[-1] == []
    in_turn = [hovered[0] for hovered in found if hovered]
    assert list(dict.fromkeys(in_turn)) == [group[output] for output in OUTPUTS]
    assert in_turn == sorted(in_turn, key=list(group.values()).index)
    assert [found[y - 4] for y in (14, 16, 18, 22, 24, 26)] == [
        [group[output]] for output in ("storage", "storage", "overflow", "overflow", "deficit", "deficit")]


def test_a_hovered_link_is_drawn_stronger(window, qtbot):
    store_and_chart(window, outputs=("storage",))
    link, = window._scene.connection_items.values()
    middle = link.path().pointAtPercent(0.5)
    usual = colour_at(window, middle)
    assert point_at(window, qtbot, middle) == [link]
    assert colour_at(window, middle) == QColor(theme.CAT_STOCK) != usual
    link.setSelected(True)
    assert colour_at(window, middle) == QColor(theme.SEL_BLUE)
    link.setSelected(False)
    assert colour_at(window, middle) == QColor(theme.CAT_STOCK)      # the pointer is still there
    point_at(window, qtbot, middle + QPointF(0, 60))
    assert colour_at(window, middle) == usual


def test_a_redraw_forgets_the_hovered_link(window, qtbot):
    store_and_chart(window)
    old, = point_at(window, qtbot, QPointF(300, 14))
    window._after_edit()
    new, = point_at(window, qtbot, QPointF(301, 14))
    assert new is not old and new is links(window, "Store", "Chart")["storage"]


def test_the_tooltip_of_a_card_over_a_link(window):
    store_and_chart(window)
    editing.add(window._graph, Constant("Between", position=(200.0, 0.0)))
    window._after_edit()
    window._canvas.centerOn(250, 20)
    assert tooltip_at(window, QPointF(250, 20)) == item(window, "Between").toolTip()


def test_ctrl_click_adds_a_link_and_takes_it_away(window, qtbot):
    store_and_chart(window, chart_at=(300.0, 300.0))
    group, ctrl = links(window, "Store", "Chart"), Qt.KeyboardModifier.ControlModifier
    first, second = group["storage"], group["overflow"]
    assert click_on(window, qtbot, first, 0.5) == {first}
    assert click_on(window, qtbot, second, 0.5, ctrl) == {first, second}
    assert click_on(window, qtbot, first, 0.5, ctrl) == {second}


def test_delete_after_a_click_on_a_sloping_link(window, qtbot):
    store_and_chart(window, chart_at=(300.0, 300.0))
    chosen = links(window, "Store", "Chart")["overflow"]
    click_on(window, qtbot, chosen, 0.5)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert set(links(window, "Store", "Chart")) == {"storage", "deficit"}
    assert_in_step(window)


def test_a_click_in_the_bend_of_a_link_does_not_select_it(window, qtbot):
    store_and_chart(window, outputs=("storage",), chart_at=(400.0, 300.0))
    link, = window._scene.connection_items.values()
    window._canvas.centerOn(link)
    bend = (link._start * 3 + link._end) / 4        # on the straight line between the ends
    on_it = link.path().pointAtPercent(0.25)
    assert click(window, qtbot, on_it.x(), on_it.y()) == ["storage"]
    assert click(window, qtbot, bend.x(), bend.y()) == []


def test_a_card_and_a_dot_get_the_click_before_a_link(window, qtbot):
    store_and_chart(window, outputs=("storage",))
    editing.add(window._graph, Constant("Between", position=(200.0, 0.0)))
    window._after_edit()
    window._canvas.centerOn(250, 20)
    canvas = window._canvas
    qtbot.mouseClick(canvas.viewport(), LEFT, pos=canvas.mapFromScene(QPointF(250, 20)))
    assert window._scene.selectedItems() == [item(window, "Between")]
    window._scene.clearSelection()
    dot = item(window, "Store").dot(PortType.OUTPUT)
    qtbot.mousePress(canvas.viewport(), LEFT, pos=canvas.mapFromScene(dot.scenePos() + QPointF(3, 0)))
    assert window._scene._drag_from_port is dot
    window._scene.end_drag()


def test_delete_removes_one_of_several_links(window, qtbot):
    store_and_chart(window)
    before = state(window)
    assert click(window, qtbot, 300, 20) == ["overflow"]
    press(window, qtbot, Qt.Key.Key_Delete)
    assert set(links(window, "Store", "Chart")) == {"storage", "deficit"}
    assert_in_step(window)
    undo(window, qtbot)
    assert state(window) == before
    assert set(links(window, "Store", "Chart")) == set(OUTPUTS)
    assert_in_step(window)


# ── The grid ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("percent, step", [(40, 40), (69, 40), (70, 20), (100, 20), (200, 20)])
def test_the_step_of_the_grid(percent, step):
    assert grid_step(percent / 100) == step


class CountingPainter(QPainter):
    """Counts the calls that draw dots."""
    calls = 0

    def drawPoints(self, *args):
        self.calls += 1
        super().drawPoints(*args)

    def drawEllipse(self, *args):
        self.calls += 1
        super().drawEllipse(*args)


@pytest.mark.parametrize("zoom, step", [(0.4, 40), (0.5, 40), (1.0, 20), (2.0, 20)])
def test_the_grid_is_drawn_in_one_call(qapp, zoom, step):
    seen  = QRectF(-130, -90, 260, 180)
    image = QImage(int(seen.width() * zoom), int(seen.height() * zoom), QImage.Format.Format_RGB32)
    painter = CountingPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(zoom, zoom)
    painter.translate(-seen.topLeft())
    HydroScene().drawBackground(painter, seen)
    calls = painter.calls
    painter.end()
    assert calls == 1

    background = QColor(theme.APP_BG)
    for x in range(-120, 121, 10):
        for y in range(-80, 81, 10):
            pixel = image.pixelColor(int((x - seen.left()) * zoom), int((y - seen.top()) * zoom))
            assert (pixel != background) == (x % step == 0 and y % step == 0), (x, y)


@pytest.mark.parametrize("ratio", [1, 1.5, 2])
@pytest.mark.parametrize("zoom", [0.5, 1.0, 2.0])
def test_the_dots_of_the_grid_keep_their_size(qapp, zoom, ratio):
    """Also on a screen that Windows enlarges."""
    images = []
    for _ in range(2):
        image = QImage(round(120 * ratio), round(120 * ratio), QImage.Format.Format_RGB32)
        image.setDevicePixelRatio(ratio)
        image.fill(QColor(theme.APP_BG))
        images.append(image)
    seen = QRectF(0, 0, 120 / zoom, 120 / zoom)
    painters = [QPainter(image) for image in images]
    for painter in painters:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(zoom, zoom)
    HydroScene().drawBackground(painters[0], seen)
    painters[1].setPen(Qt.PenStyle.NoPen)
    painters[1].setBrush(QColor(theme.GRID_DOT))
    for x in range(0, 281, grid_step(zoom)):
        for y in range(0, 281, grid_step(zoom)):
            painters[1].drawEllipse(QPointF(x, y), 1.6, 1.6)
    for painter in painters:
        painter.end()
    drawn, wanted = images
    assert all(abs(drawn.pixelColor(x, y).lightness() - wanted.pixelColor(x, y).lightness()) <= 3
               for x in range(drawn.width()) for y in range(drawn.height()))


# ── With many cards ───────────────────────────────────────────────────────────

def test_links_and_grid_with_many_cards(window):
    crowd(window)
    charts = [TimeHistoryResult(f"Chart{n}", position=(200.0 * n, 400.0)) for n in range(8)]
    for chart in charts:
        editing.add(window._graph, chart)
    for n in range(60):
        editing.link(window._graph, element(window, f"C{n}").id, "value", charts[n // 8].id, f"series_{n % 8 + 1}")
    window._after_edit()
    every = set(window._scene.connection_items.values())
    assert len(every) == 60
    for n in (0, 31, 59):
        window._scene.clearSelection()
        item(window, f"C{n}").setSelected(True)
        assert faded(window) == every - links_of(window, f"C{n}")
        assert beside_the_dots(window, f"C{n}", f"Chart{n // 8}") == {"value": 0}
    item(window, "Chart0").setSelected(True)
    assert faded(window) == every - links_of(window, "C59", "Chart0")
    assert len(faded(window)) == 60 - 1 - 8

    window._canvas.zoom_reset()
    window._canvas.centerOn(300, 700)
    assert colour_at(window, QPointF(300, 700)) == QColor(theme.GRID_DOT)
    assert colour_at(window, QPointF(310, 710)) == QColor(theme.APP_BG)
