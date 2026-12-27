"""Links that can be told apart: side by side, faded beside a selection, and easy to click. And the grid behind them."""
from pathlib import Path

import pytest
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter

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


# ── A click on a link ─────────────────────────────────────────────────────────

def test_a_click_near_a_link_selects_it(window, qtbot):
    store_and_chart(window)         # three level lines, at 14, 20 and 26
    assert click(window, qtbot, 300, 14 - 3) == ["storage"]
    assert click(window, qtbot, 300, 14 - 8) == []
    assert click(window, qtbot, 300, 26 + 3) == ["deficit"]
    assert click(window, qtbot, 300, 26 + 8) == []
    for y, output in ((14, "storage"), (20, "overflow"), (26, "deficit")):
        assert click(window, qtbot, 300, y) == [output]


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
