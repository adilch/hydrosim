"""
A card keeps what it draws, so that many of them are drawn quickly. Here is that it never shows an
old picture: after each change, the canvas looks like that of a window that was just opened.
"""
import pytest
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtWidgets import QApplication

from hydrosim.gui.canvas.element_item import ElementItem
from hydrosim.gui.main_window import MainWindow
from hydrosim.model import editing, snapshot
from hydrosim.model.elements import Constant, Expression, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level
from tests.helpers import set_formula
from tests.test_gui.conftest import _close_without_question, drag, edit, element, item, press, state
from tests.test_gui.test_cards import drawn_texts
from tests.test_gui.test_many_runs import many


@pytest.fixture
def model(window, look, real_font):
    """A window with a card of each look: a value, a formula, a store with its bar, and a chart."""
    graph = ModelGraph()
    for new, place in ((Constant("Rain", 4.0, "mm/day", element_id="rain"), (0.0, 0.0)),
                       (Expression("Loss", "Rain * 0.5", element_id="loss"), (240.0, 100.0)),
                       (WaterStore("Lake", 50.0, 0.0, 200.0, "mm", element_id="lake"), (240.0, 0.0)),
                       (TimeHistoryResult("Chart", element_id="chart"), (480.0, 0.0))):
        new.position = place
        editing.add(graph, new)
    editing.link(graph, "rain", "value", "lake", "inflow")
    editing.link(graph, "loss", "value", "chart", "series_1")
    window._start_model(graph, many(1), saved=True)
    window._canvas.zoom_reset()
    return window


# ── What the canvas shows ─────────────────────────────────────────────────────

def on_the_screen(window):
    """The canvas as it was last drawn on the screen. What was not drawn again after a change is old here."""
    for _ in range(3):
        QApplication.processEvents()
    viewport = window._canvas.viewport()
    place = QRect(viewport.mapTo(window, viewport.rect().topLeft()), viewport.size())
    return window.screen().grabWindow(window.winId(), *place.getRect()).toImage()


def shown_afresh(window):
    """What a new window shows of the same model, in the same state and at the same place."""
    fresh = MainWindow()
    try:
        fresh.resize(window.size())
        fresh.show()
        graph, settings = snapshot.restore(state(window))
        fresh._start_model(graph, settings, saved=True)
        there, here = window._canvas, fresh._canvas
        here._zoom = there._zoom
        here._apply_zoom()
        here.setSceneRect(there.sceneRect())
        for bar in ("horizontalScrollBar", "verticalScrollBar"):
            getattr(here, bar)().setValue(getattr(there, bar)().value())
        cards = window._scene.element_items
        fresh._scene.mark_problems({key: (card._mark, card._wrong) for key, card in cards.items() if card._mark is not None})
        fresh._scene.mark_results_available([key for key, card in cards.items() if card._has_results])
        for key, card in cards.items():
            fresh._scene.element_items[key].setSelected(card.isSelected())
        return on_the_screen(fresh)
    finally:
        _close_without_question(fresh)


# ── The changes. Each stops wherever the canvas is looked at ──────────────────

def a_rename(window, qtbot):
    for name in ("Heavy_rain", "A_name_that_is_far_too_long_for_a_card", "R"):
        editing.rename(window._graph, "rain", name)
        window._after_edit()
        yield


def a_value(window, qtbot):
    edit(window, "Rain", value=1234.5)
    yield
    for start in (150.0, 0.0, 75.0):
        edit(window, "Lake", initial_storage=start)
        yield
    element(window, "Lake").upper_bound = None      # its bar is empty then
    window._after_edit()
    yield


def a_formula(window, qtbot):
    for formula in ("Rain * 0.25 + 17", "Rain + Lake * 3.14159 - 2 * Rain + 100"):
        set_formula(window._graph, "loss", formula)
        window._after_edit()
        yield


def a_link(window, qtbot):
    window._link("lake", "storage", "chart", "series_2")
    yield
    window._scene.clearSelection()
    made, = (link for link in window._graph.get_connections_to("chart") if link.from_element_id == "lake")
    window._scene.connection_items[made.id].setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    yield


def a_move(window, qtbot):
    drag(window, qtbot, item(window, "Lake"), 15, 40, 70)
    yield
    drag(window, qtbot, item(window, "Lake"), -30)
    yield


def a_selection(window, qtbot):
    item(window, "Lake").setSelected(True)
    yield
    item(window, "Loss").setSelected(True)
    yield
    window._scene.clearSelection()
    yield


def a_mark(window, qtbot):
    for level in (Level.WARNING, Level.ERROR):
        window._scene.mark_problems({"lake": (level, ["Something is wrong"])})
        yield
    window._scene.mark_problems({})
    yield


def results(window, qtbot):
    window._act_run.trigger()
    assert not window._act_run.isEnabled()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert item(window, "Chart")._has_results
    yield
    window._act_clear.trigger()
    assert not item(window, "Chart")._has_results
    yield


def an_undo_and_a_redo(window, qtbot):
    set_formula(window._graph, "loss", "Rain * 2")
    window._after_edit()
    editing.delete(window._graph, [], [link.id for link in window._graph.get_connections_to("loss")])
    window._after_edit()
    window._check()
    assert item(window, "Loss")._mark is Level.ERROR        # its input is open
    yield
    for command in (window._act_undo, window._act_undo, window._act_redo, window._act_redo):
        command.trigger()
        yield


def an_undo_and_a_redo_of_a_name(window, qtbot):
    """The links stay as they are, so only the new element object tells the card of the other name."""
    editing.rename(window._graph, "lake", "Dam")
    window._after_edit()
    yield
    window._act_undo.trigger()
    yield
    window._act_redo.trigger()
    yield


def an_undo_and_a_redo_of_a_value(window, qtbot):
    edit(window, "Rain", value=12.5)
    yield
    window._act_undo.trigger()
    yield
    window._act_redo.trigger()
    yield


def a_zoom(window, qtbot):
    for zoom in (window._canvas.zoom_in, window._canvas.zoom_in, window._canvas.zoom_to_fit, window._canvas.zoom_out):
        zoom()
        yield


CHANGES = [a_rename, a_value, a_formula, a_link, a_move, a_selection, a_mark, results, an_undo_and_a_redo,
           an_undo_and_a_redo_of_a_name, an_undo_and_a_redo_of_a_value, a_zoom]


@pytest.mark.parametrize("change", CHANGES, ids=lambda change: change.__name__)
def test_a_card_never_shows_an_old_picture(model, qtbot, change):
    before = on_the_screen(model)
    assert before == shown_afresh(model)
    looks = [before]
    for _ in change(model, qtbot):
        now = on_the_screen(model)
        assert now != looks[-1], "Nothing has changed, so nothing is tested"
        assert now == shown_afresh(model), f"After look {len(looks)}"
        looks.append(now)
    assert len(looks) > 2


def test_a_chart_counts_its_links_anew_without_another_change(look, real_font):
    """The scene shows a card afresh before it counts its links, so the changes above do not need this."""
    chart = ElementItem(TimeHistoryResult("Chart"))
    before = drawn_texts(chart)
    chart.set_links(3, 0)
    after = drawn_texts(chart)
    assert after != before
    chart.refresh()
    assert after == drawn_texts(chart)
