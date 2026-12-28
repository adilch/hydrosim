"""
Build > Tidy up: the button, what a click does, and the files that are tidied when they are opened.
The places themselves are checked in tests/test_model/test_layout.py.
"""
import re
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import hydrosim
from hydrosim.gui import autosaves, catalogue, examples, icons
from hydrosim.gui.canvas.element_item import card_size
from hydrosim.gui.main_window import MainWindow
from hydrosim.gui.styles import theme
from hydrosim.model import editing, layout
from hydrosim.model.base import ElementCategory
from hydrosim.model.elements import ELEMENT_TYPES, Constant, Expression, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    LEFT, assert_in_step, click_command, click_in_menu, item, open_example, place, press, run_state, state,
)
from tests.test_gui.test_adding import (
    MIDDLE, all_cards, assert_zooms_agree, out_of_reach, pan, rain_and_tank, seen, selected, zoom_told,
)
from tests.test_gui.test_many_runs import many
from tests.test_gui.test_ribbon import click, menu_opened_by
from tests.test_gui.test_undo import BLUE_MOUNTAINS, HAWKESBURY, redo, results, run, starred, undo, view_place

ICONS   = Path(hydrosim.__file__).parent / "resources" / "icons"
TOO_FEW = "Tidy up\nAdd at least two elements first"


def positions(window):
    return {one.name: tuple(one.position) for one in window._graph.elements.values()}


def wanted(window):
    """Where Tidy up should put each element, with the cards as large as they are."""
    graph = window._graph
    sizes = {id_: (card_size(one).width(), card_size(one).height()) for id_, one in graph.elements.items()}
    return {graph.get_element(id_).name: place for id_, place in layout.tidy(graph, sizes).items()}


def assert_fitted(window):
    """As a model that was just opened: all of it, in the middle, at no more than 100 %."""
    view = view_place(window)
    window._canvas.zoom_to_fit(1.0)
    assert view_place(window) == view
    assert seen(window).contains(all_cards(window)) and window._canvas.transform().m11() <= 1
    assert_zooms_agree(window)


def saved(name, *places):
    """A file with a constant, a formula that uses it and a chart, or as many of them as there are places."""
    graph, settings = ModelGraph(), MainWindow._default_settings()
    kinds = (Constant("Rain", 3.0), Expression("Runoff", "Rain * 2"), TimeHistoryResult("Chart"))
    for new, where in zip(kinds, places):
        new.position = where
        editing.add(graph, new)
    if len(places) == 3:
        editing.link(graph, kinds[1].id, "value", kinds[2].id, "series_1")
    path = Path.home() / f"{name}.hydrosim"
    ModelSerialiser.save(graph, settings, path)
    return path


# ── The button ────────────────────────────────────────────────────────────────

def test_it_stands_in_a_group_of_its_own_at_the_end_of_build(real_font, window):
    groups = [[button.action for button in items] for items, _ in window._ribbon._rows["Build"]._groups]
    assert groups[-1] == [window._act_tidy] and len(groups) == len(catalogue.GROUPS) + 1
    assert window._act_tidy.text() == "Tidy up" and window._act_tidy.shortcuts() == []


def test_it_is_off_with_fewer_than_two_elements(window, qtbot):
    assert not window._act_tidy.isEnabled() and window._act_tidy.toolTip() == TOO_FEW
    editing.add(window._graph, Constant("Rain"))
    window._after_edit()
    assert not window._act_tidy.isEnabled() and window._act_tidy.toolTip() == TOO_FEW
    editing.add(window._graph, Constant("Loss"))
    window._after_edit()
    assert window._act_tidy.isEnabled() and window._act_tidy.toolTip() != TOO_FEW
    undo(window, qtbot)
    assert not window._act_tidy.isEnabled()
    open_example(window, HAWKESBURY)
    assert window._act_tidy.isEnabled()


def tidy_in_the_row(window):
    """The button with Tidy up in the row, or the one with the menu that has it."""
    shown = [button for button in window._ribbon._rows["Build"].widgets if button.isVisible()]
    for button in shown:
        left = button.mapTo(window, QPoint()).x()
        assert 0 <= left and left + button.width() <= window.width() and button.width() >= button.sizeHint().width()
    return next((button for button in shown if button.action is window._act_tidy), shown[-1])


@pytest.mark.parametrize("width", [1024, 1280, 2400])
def test_it_can_be_reached_at_any_width(real_font, window, qtbot, width):
    """With the reason while it is off."""
    window.resize(width, 700)
    window._ribbon.show_tab("Build")
    QApplication.processEvents()
    assert window.width() == width
    button = tidy_in_the_row(window)
    if button.action is window._act_tidy:
        assert not button.isEnabled() and button.toolTip() == TOO_FEW
    else:
        menu = menu_opened_by(lambda: click(button), qtbot)
        assert window._act_tidy in menu.actions() and menu.toolTipsVisible()
        assert window._act_tidy.toolTip() == TOO_FEW
    open_example(window, HAWKESBURY)
    expected = wanted(window)
    button = tidy_in_the_row(window)
    if button.action is window._act_tidy:
        QTest.mouseClick(button, LEFT)
    else:
        click_in_menu(button, window._act_tidy)
    assert positions(window) == expected


# ── A click ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", [HAWKESBURY, BLUE_MOUNTAINS, "simple_water_balance", "water_supply_system"])
def test_a_click_puts_the_model_into_columns(real_font, window, qtbot, name):
    """In one step, which brings back every place, and the model is fitted."""
    open_example(window, name)
    window._canvas.zoom_in()
    window._canvas.centerOn(900, 900)
    before, old, expected = state(window), positions(window), wanted(window)
    assert expected != old
    click_command(window, window._act_tidy)
    after = state(window)
    assert positions(window) == expected and starred(window)
    assert_in_step(window)
    assert_fitted(window)

    view = view_place(window)
    undo(window, qtbot)
    assert state(window) == before and positions(window) == old
    assert not window._act_undo.isEnabled() and not starred(window)
    assert_in_step(window)
    redo(window, qtbot)
    assert state(window) == after
    assert view_place(window) == view       # an undo and a redo do not move it


def test_a_small_model_is_shown_at_100_percent(window):
    rain_and_tank(window)
    window._canvas.zoom_in()
    window._act_tidy.trigger()
    assert zoom_told(window) == "100%"
    assert_fitted(window)


def test_a_second_click_adds_no_step(window, qtbot):
    """But it shows the whole model again."""
    open_example(window, HAWKESBURY)
    before = state(window)
    click_command(window, window._act_tidy)
    after = state(window)
    window._canvas.zoom_in()
    window._canvas.centerOn(900, 900)
    click_command(window, window._act_tidy)
    assert state(window) == after
    assert_fitted(window)
    undo(window, qtbot)
    assert state(window) == before and not window._act_undo.isEnabled()


def test_a_tidy_model_stays_unchanged(window):
    path = open_example(window, HAWKESBURY)
    window._act_tidy.trigger()
    window._act_save.trigger()
    window._load_file(path)
    window._act_tidy.trigger()
    assert not window._act_undo.isEnabled() and not starred(window)


def test_it_arranges_all_elements_and_keeps_the_selection(window):
    open_example(window, HAWKESBURY)
    item(window, "PET").setSelected(True)
    item(window, "SoilMoisture").setSelected(True)
    expected = wanted(window)
    window._act_tidy.trigger()
    assert positions(window) == expected and selected(window) == ({"PET", "SoilMoisture"}, 0)


def test_the_results_stay_those_of_the_model(window, qtbot):
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    window._act_tidy.trigger()
    assert results(window) == "current"


def test_during_a_run(window, qtbot, held_run):
    """As a move of cards: the run goes on, and its results are those of the model."""
    open_example(window, HAWKESBURY)
    expected = wanted(window)
    press(window, qtbot, Qt.Key.Key_F5)
    window._act_tidy.trigger()
    assert window._sim_thread is not None and positions(window) == expected
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "current" and run_state(window).startswith("Finished")


def test_while_a_card_is_dragged(window, qtbot):
    """The card counts where it was taken from, and the mouse has lost it."""
    rain_and_tank(window)
    expected, viewport = wanted(window), window._canvas.viewport()
    start = place(window, item(window, "Rain"))
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, start + QPoint(-40, 200))
    qtbot.mouseMove(viewport, start + QPoint(-80, 300))
    window._act_tidy.trigger()
    qtbot.mouseRelease(viewport, LEFT, pos=start + QPoint(-80, 300))
    assert positions(window) == expected
    assert_in_step(window)


def links_behind_cards(window):
    """The links that pass behind a card, without its shadow, that is neither their source nor their target."""
    cards, found = window._scene.element_items.values(), []
    for shown in window._scene.connection_items.values():
        link = shown.connection
        path = shown.mapToScene(shown.path())
        line = [path.pointAtPercent(n / 500) for n in range(501)]
        others = [card.mapRectToScene(card._card_rect()) for card in cards
                  if card.element.id not in (link.from_element_id, link.to_element_id)]
        if any(card.contains(point) for card in others for point in line):
            found.append(tuple(dot.parentItem().element.name for dot in (shown.from_port_item, shown.to_port_item)))
    return found


# Without lanes there were 4, 0, 7 and 5. None is not possible: a link is one curve from dot to dot
@pytest.mark.parametrize("name, most", [
    (HAWKESBURY, 2), ("simple_water_balance", 0), ("water_supply_system", 5), (BLUE_MOUNTAINS, 0)])
def test_few_links_pass_behind_cards(real_font, window, name, most):
    open_example(window, name)
    window._act_tidy.trigger()
    assert len(links_behind_cards(window)) <= most


def test_the_links_of_a_store_do_not_look_like_those_of_the_next(real_font, window):
    """Those to its chart came out from behind the other store."""
    open_example(window, HAWKESBURY)
    window._act_tidy.trigger()
    assert ("SoilMoisture", "SoilMoisture_Plot") not in links_behind_cards(window)


# ── Models that are too large for the smallest zoom ───────────────────────────

def values_and_their_sum(count):
    """As many values, in rows of six, a formula that adds them up and a chart."""
    graph = ModelGraph()
    for n in range(count):
        editing.add(graph, Constant(f"In{n}", position=(200.0 * (n % 6), 80.0 * (n // 6))))
    total = Expression("Total", " + ".join(f"In{n}" for n in range(count)), position=(1300.0, 0.0))
    chart = TimeHistoryResult("Chart", position=(1500.0, 0.0))
    editing.add(graph, total)
    editing.add(graph, chart)
    editing.link(graph, total.id, "value", chart.id, "series_1")
    return graph


def chain(count):
    """Formulas that each use the one before."""
    graph = ModelGraph()
    for n in range(count):
        editing.add(graph, Expression(f"E{n}", f"E{n - 1} + 1" if n else "1", position=(20.0 * (n % 7), 60.0 * (n // 7))))
    return graph


@pytest.mark.parametrize("make, count", [(values_and_their_sum, 36), (values_and_their_sum, 60), (chain, 40)])
def test_every_card_of_a_large_model_can_be_reached(window, qtbot, make, count):
    window.resize(1280, 800)
    window._start_model(make(count), many(1), saved=True)
    window._act_tidy.trigger()
    assert zoom_told(window) == "40%" and not seen(window).contains(all_cards(window))
    assert out_of_reach(window) == set()
    undo(window, qtbot)
    assert out_of_reach(window) == set()
    redo(window, qtbot)
    assert out_of_reach(window) == set()


def test_the_last_card_of_a_chain_can_be_reached_by_panning(window):
    window.resize(1280, 800)
    window._start_model(chain(40), many(1), saved=True)
    window._act_tidy.trigger()
    last = item(window, "E39").sceneBoundingRect()
    for _ in range(60):
        pan(window, MIDDLE, QPoint(-200, 0))
    assert seen(window).left() <= last.left() and last.right() <= seen(window).right()


def test_every_card_of_a_large_file_that_opens_tidied_can_be_reached(window):
    window.resize(1280, 800)
    graph = ModelGraph()
    for n in range(200):
        editing.add(graph, Constant(f"C{n}", position=(0.0, 0.0)))
    path = Path.home() / "Heap.hydrosim"
    ModelSerialiser.save(graph, window._default_settings(), path)
    window._load_file(path)
    assert not starred(window) and not window._act_undo.isEnabled()
    assert not seen(window).contains(all_cards(window))
    assert out_of_reach(window) == set()


# ── Files with all elements in one place ──────────────────────────────────────

def test_a_file_with_all_in_one_place_opens_tidied(window):
    path = saved("Heap", *[(100.0, 40.0)] * 3)
    bytes_before = path.read_bytes()
    window._load_file(path)
    assert positions(window) == wanted(window)
    xs = [positions(window)[name][0] for name in ("Rain", "Runoff", "Chart")]
    assert xs[0] == 100 and xs[0] < xs[1] < xs[2]
    assert not starred(window) and not window._act_undo.isEnabled() and not window._act_redo.isEnabled()
    assert_in_step(window)
    assert_fitted(window)
    assert path.read_bytes() == bytes_before

    window._act_tidy.trigger()
    assert not window._act_undo.isEnabled()
    window._act_save.trigger()
    window._load_file(path)
    assert positions(window) == wanted(window)      # as it was saved


@pytest.mark.parametrize("places", [
    [(100.0, 40.0), (100.0, 40.0), (130.0, 45.0)], [(7.5, 3.0)], [(7.5, 3.0), (8.5, 3.0)]])
def test_any_other_file_opens_as_it_is(window, places):
    window._load_file(saved("Two", *places))
    assert list(positions(window).values()) == places
    assert not starred(window) and not window._act_undo.isEnabled()


def test_an_autosave_and_an_example_are_tidied_too(window, monkeypatch):
    """An autosave still counts as not saved, and an example as saved."""
    path = saved("Heap", *[(0.0, 0.0)] * 3)
    folder = autosaves.folder()
    folder.mkdir(parents=True, exist_ok=True)
    autosave = path.replace(folder / "Heap_autosave_0123abcd.hydrosim")
    window._load_file(autosave)
    assert positions(window) == wanted(window) and len(set(positions(window).values())) == 3
    assert starred(window) and not window._act_undo.isEnabled()

    window._saved_state = window._history.current
    path = saved("Heap", *[(0.0, 0.0)] * 3)
    name = next(iter(examples.EXAMPLES))
    monkeypatch.setitem(examples.EXAMPLES, name, path.resolve())
    window._on_open_example(name)
    assert positions(window) == wanted(window) and len(set(positions(window).values())) == 3
    assert not starred(window) and not window._act_undo.isEnabled()


# ── What it is made of ────────────────────────────────────────────────────────

def test_the_charts_of_the_model_are_those_of_the_catalogue():
    """The layout knows a chart by its category, as it cannot see the catalogue."""
    charts = {name for name, kind in ELEMENT_TYPES.items() if kind("One").category is ElementCategory.RESULT}
    assert charts == {entry.type_name for entry in catalogue.ENTRIES if entry.group == catalogue.RESULTS}


def test_the_window_has_the_measures_of_the_layout():
    assert theme.GRID_SPACING == layout.GRID and theme.CARD_HEIGHT == layout.CARD_HEIGHT


def test_the_icon_has_the_form_of_the_others(qapp):
    text = (ICONS / "tidy.svg").read_text(encoding="utf-8")
    assert 'width="20" height="20" viewBox="0 0 20 20" fill="none"' in text
    assert text.count("<!--") == 1 and not re.search(r"#[0-9a-fA-F]{3}", text)
    assert set(re.findall(r'stroke="([^"]*)"', text)) == {"currentColor"}
    assert set(re.findall(r'stroke-width="([^"]*)"', text)) == {"1.7"}
    image = icons.pixmap("tidy", 20, "#112233").toImage()
    others = [icons.pixmap(name, 20, "#112233").toImage() for name in ("examples", "fit", "charts")]
    assert image not in others
