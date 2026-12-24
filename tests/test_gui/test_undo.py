"""Undo and redo, the unsaved mark, and whether the results belong to the model."""
import json
import random
import threading

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui.canvas.connection_item import TempConnectionItem
from hydrosim.gui.palette.palette_panel import _PaletteItem
from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model import editing
from hydrosim.model.base import PortType, SimulationSettings
from hydrosim.model.elements import Constant, TimeHistoryResult, TimeSeries
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import (
    LEFT, assert_in_step, crowd, drag, draw_link, edit, element, in_dialog, item,
    open_example, place, press, repaint, run_alone, state,
)
from tests.test_model.test_examples import EXAMPLES

HAWKESBURY = "Hawkesbury_Water_Balance_2020"
BLUE_MOUNTAINS = "BlueMountains_Reservoir_2020"
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier


def undo(window, qtbot):
    press(window, qtbot, Qt.Key.Key_Z, CTRL)


def redo(window, qtbot):
    press(window, qtbot, Qt.Key.Key_Y, CTRL)


def starred(window):
    assert window._modified == window.windowTitle().endswith("*")
    return window._modified


def view_place(window):
    """The zoom, and what is in the middle of the canvas."""
    canvas = window._canvas
    return canvas.transform(), canvas.mapToScene(canvas.viewport().rect().center())


def run(window, qtbot):
    """Press F5 and wait for the end of the run."""
    press(window, qtbot, Qt.Key.Key_F5)
    assert not window._act_run.isEnabled()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)


def results(window):
    """'current', 'out of date' or 'none', as the window shows it."""
    enabled = window._toolbar._btn_results.isEnabled()
    banner = window._stale_banner.isVisible()
    assert not (enabled and banner)
    return "current" if enabled else "out of date" if banner else "none"


def change_settings(window, end_time, accept=True):
    def act(dialog):
        dialog._end_spin.setValue(end_time)
        (dialog.accept if accept else dialog.reject)()

    in_dialog(window._act_sim_settings.trigger, act)


@pytest.fixture
def held_run(window, monkeypatch):
    """Runs do not begin before held_run.set()."""
    go, original = threading.Event(), SimulationThread.run

    def wait_and_run(thread):
        go.wait(20)
        original(thread)

    monkeypatch.setattr(SimulationThread, "run", wait_and_run)
    yield go
    go.set()


# ── Undo and redo ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("redo_key, modifiers", [
    (Qt.Key.Key_Y, CTRL), (Qt.Key.Key_Z, CTRL | SHIFT),
])
def test_undo_and_redo_a_delete(window, qtbot, redo_key, modifiers):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_in()
    window._canvas.horizontalScrollBar().setValue(120)
    before, view = state(window), view_place(window)
    soil, old_place = element(window, "SoilMoisture").id, item(window, "SoilMoisture").pos()
    old_links = {link.id for link in (*window._graph.get_connections_to(soil),
                                      *window._graph.get_connections_from(soil))}
    assert len(old_links) == 4
    item(window, "SoilMoisture").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    after = state(window)
    item(window, "PET").setSelected(True)
    assert element(window, "SoilMoisture") is None

    undo(window, qtbot)
    assert item(window, "SoilMoisture").pos() == old_place
    assert element(window, "SoilMoisture").id == soil
    assert old_links <= set(window._scene.connection_items)
    assert state(window) == before
    assert_in_step(window)
    assert item(window, "PET").isSelected() and view_place(window) == view

    press(window, qtbot, redo_key, modifiers)
    assert element(window, "SoilMoisture") is None
    assert state(window) == after
    assert_in_step(window)
    assert item(window, "PET").isSelected() and view_place(window) == view


def test_one_drag_is_one_step(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    before, old_place = state(window), item(window, "PET").pos()
    drag(window, qtbot, item(window, "PET"), 10, 25, 40)
    assert item(window, "PET").pos() != old_place
    undo(window, qtbot)
    assert item(window, "PET").pos() == old_place
    assert state(window) == before
    assert not window._act_undo.isEnabled()
    assert_in_step(window)


def test_undo_while_drawing_a_link(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    before = state(window)
    drag(window, qtbot, item(window, "PET"), 20)
    viewport = window._canvas.viewport()
    dot = item(window, "SoilMoisture").get_port_item("overflow", PortType.OUTPUT)
    start = place(window, dot, 0, 0)
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, start + QPoint(30, 30))
    assert any(isinstance(shown, TempConnectionItem) for shown in window._scene.items())

    undo(window, qtbot)
    assert not any(isinstance(shown, TempConnectionItem) for shown in window._scene.items())
    qtbot.mouseMove(viewport, start + QPoint(60, 60))
    qtbot.mouseRelease(viewport, LEFT, pos=start + QPoint(60, 60))
    assert state(window) == before
    assert_in_step(window)

    qtbot.mouseClick(viewport, LEFT, pos=place(window, item(window, "RunoffRate")))
    assert item(window, "RunoffRate").isSelected()
    drag(window, qtbot, item(window, "RunoffRate"), 20)
    assert state(window) != before
    assert_in_step(window)


def test_undo_during_a_drag_of_a_card(window, qtbot):
    """The card that is held disappears under the mouse."""
    in_dialog(lambda: window._palette.element_requested.emit("Constant"),
              lambda dialog: dialog.reject())
    viewport, start = window._canvas.viewport(), place(window, item(window, "Constant_1"))
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, start + QPoint(20, 20))
    undo(window, qtbot)
    qtbot.mouseMove(viewport, start + QPoint(40, 40))
    qtbot.mouseRelease(viewport, LEFT, pos=start + QPoint(40, 40))
    assert window._graph.element_count == 0 and window._act_redo.isEnabled()
    assert_in_step(window)


def test_undo_during_a_drag_of_a_card_that_stays(window, qtbot):
    """The undo ends the drag, and what the mouse does until the next press is no step."""
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    before, old_place = state(window), item(window, "PET").pos()
    drag(window, qtbot, item(window, "PET"), 30)
    after = state(window)
    viewport, start = window._canvas.viewport(), place(window, item(window, "PET"))
    qtbot.mousePress(viewport, LEFT, pos=start)
    qtbot.mouseMove(viewport, start + QPoint(20, 20))
    undo(window, qtbot)
    assert window._scene.mouseGrabberItem() is None
    assert item(window, "PET").pos() == old_place

    qtbot.mouseMove(viewport, start + QPoint(40, 40))
    qtbot.mouseRelease(viewport, LEFT, pos=start + QPoint(40, 40))
    assert item(window, "PET").pos() == old_place and state(window) == before
    assert not window._act_undo.isEnabled() and window._act_redo.isEnabled()
    assert_in_step(window)
    redo(window, qtbot)
    assert state(window) == after

    old_place, zoom = item(window, "RunoffRate").pos(), window._canvas.transform().m11()
    drag(window, qtbot, item(window, "RunoffRate"), 30)
    assert item(window, "RunoffRate").x() == pytest.approx(old_place.x() + 30 / zoom, abs=2)
    assert_in_step(window)


def test_a_card_lets_go_when_its_results_open(window, qtbot):
    """That window is no dialog, but it can get the release of the double-click too."""
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    window._canvas.zoom_to_fit()
    chart, before = item(window, "SoilMoisture_Plot"), state(window)
    qtbot.mouseDClick(window._canvas.viewport(), LEFT, pos=place(window, chart))
    assert window._result_mgr._dashboard.isVisible()
    assert window._scene.mouseGrabberItem() is None
    assert state(window) == before


def test_every_kind_of_edit_can_be_undone(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()

    def delete_link():
        next(iter(window._scene.connection_items.values())).setSelected(True)
        press(window, qtbot, Qt.Key.Key_Delete)

    edits = [
        lambda: edit(window, "RunoffCoeff", lambda d: d._name_field.setText("RunoffC")),
        lambda: edit(window, "RunoffCoeff" if element(window, "RunoffCoeff") else "RunoffC",
                     lambda d: d._value_spin.setValue(0.9)),
        lambda: edit(window, "RunoffRate",
                     lambda d: d._formula_edit.setPlainText("PET * 2")),
        lambda: drag(window, qtbot, item(window, "PET"), 30),
        delete_link,
        lambda: change_settings(window, 90),
        lambda: in_dialog(lambda: window._palette.element_requested.emit("Reservoir"),
                          lambda dialog: dialog.reject()),
    ]
    states = [state(window)]
    for change in edits:
        change()
        assert state(window) != states[-1]
        states.append(state(window))
    for expected in reversed(states[:-1]):
        undo(window, qtbot)
        assert state(window) == expected
        assert_in_step(window)
    assert not window._act_undo.isEnabled() and not starred(window)
    for expected in states[1:]:
        redo(window, qtbot)
        assert state(window) == expected
        assert_in_step(window)
    assert not window._act_redo.isEnabled()


def test_a_cleared_curve_comes_back(window, qtbot, boxes):
    """As the message about its links says: "Undo brings them back."."""
    open_example(window, BLUE_MOUNTAINS)
    before = state(window)
    boxes.replies = [QMessageBox.StandardButton.Ok]
    edit(window, "BlueReservoir", lambda dialog: dialog._clear_all())
    assert "Undo brings them back." in boxes.shown[0][1]
    assert len(window._graph.connections) == 10

    undo(window, qtbot)
    assert state(window) == before
    assert len(window._graph.connections) == 12
    assert {"level", "area"} <= set(element(window, "BlueReservoir").output_ports)
    assert_in_step(window)
    redo(window, qtbot)
    assert len(window._graph.connections) == 10
    assert_in_step(window)


@pytest.mark.parametrize("kind", [
    "Constant", "WaterStore", "Reservoir", "Expression", "TimeHistoryResult",
])
def test_ok_without_a_change_is_no_step(window, qtbot, kind):
    in_dialog(lambda: window._palette.element_requested.emit(kind),
              lambda dialog: dialog._ok_btn.click())
    assert window._graph.element_count == 1
    undo(window, qtbot)
    assert window._graph.element_count == 0
    assert not window._act_undo.isEnabled() and not starred(window)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_ok_without_a_change_in_the_examples(window, boxes, path):
    open_example(window, path.stem)
    for name in [shown.name for shown in window._graph.elements.values()]:
        edit(window, name, lambda dialog: None)
        assert not starred(window), name
    assert not window._act_undo.isEnabled()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_numbers_look_the_same_after_an_undo(window, qtbot, path):
    """An undo turns 80 into 80.0."""
    open_example(window, path.stem)

    def tables():
        shown = {}
        for shown_element in window._graph.elements.values():
            def read(dialog, name=shown_element.name):
                table = getattr(dialog, "_table", None)
                if table is not None:
                    shown[name] = [
                        table.item(row, column).text()
                        for row in range(table.rowCount())
                        for column in range(table.columnCount())]
            in_dialog(lambda: window._open_property_dialog(shown_element), read)
        return shown, window._toolbar._meta_label.text()

    before = tables()
    assert before[0] and before[1] == "Δt = 1 day · 365 steps"
    window._canvas.zoom_to_fit()
    drag(window, qtbot, next(iter(window._scene.element_items.values())), 20)
    undo(window, qtbot)
    assert tables() == before


def test_whole_numbers_of_a_series_look_the_same_after_an_undo(window, qtbot):
    editing.add(window._graph, TimeSeries("Rain", data=[[0, 80], [1, 2.5]]))
    window._after_edit()

    def shown():
        cells = []
        in_dialog(lambda: window._open_property_dialog(element(window, "Rain")),
                  lambda dialog: cells.extend(
                      dialog._table.item(row, column).text()
                      for row in range(2) for column in range(2)))
        return cells

    assert shown() == ["0", "80", "1", "2.5"]
    drag(window, qtbot, item(window, "Rain"), 20)
    undo(window, qtbot)
    assert element(window, "Rain").data[0] == [0.0, 80.0]
    assert shown() == ["0", "80", "1", "2.5"]


def random_edits(window):
    """
    For the next test. The dialog of a new element is left out. As in
    delete_in_every_way, no variable may hold a card.
    """
    rng = random.Random(1)
    window._open_property_dialog = lambda element: None
    kinds = ["Constant", "TimeSeries", "WaterStore", "Reservoir", "Expression",
             "TimeHistoryResult"]

    def some(most):
        ids = list(window._graph.elements)
        return rng.sample(ids, min(len(ids), rng.randint(1, most)))

    def add():
        place = QPointF(rng.randint(-600, 900), rng.randint(-400, 600))
        window._canvas.element_dropped.emit(rng.choice(kinds), place)

    def link():
        outputs = [(e.id, name) for e in window._graph.elements.values()
                   for name in e.output_ports]
        inputs = [(e.id, name) for e in window._graph.elements.values()
                  for name in e.input_ports]
        if outputs and inputs:   # refused if it makes no sense
            window._scene.connection_requested.emit(
                *rng.choice(outputs), *rng.choice(inputs))

    def delete(most=10):
        window._scene.clearSelection()
        for element_id in some(most):
            window._scene.element_items[element_id].setSelected(True)
        if rng.random() < 0.5:
            press(window, QTest, Qt.Key.Key_Delete)
        else:
            window._act_delete.trigger()

    def delete_many():
        delete(most=1000)

    def move():
        window._canvas.zoom_to_fit()
        for element_id in some(1):
            drag(window, QTest, window._scene.element_items[element_id],
                 rng.randint(-60, 60))

    def undo_some():
        for _ in range(rng.randint(1, 5)):
            window._act_undo.trigger()

    def redo_some():
        for _ in range(rng.randint(1, 5)):
            window._act_redo.trigger()

    def zoom():
        rng.choice([window._canvas.zoom_in, window._canvas.zoom_out,
                    window._canvas.zoom_reset, window._canvas.zoom_to_fit])()

    def new():
        window._act_new.trigger()
        crowd(window)

    def open_file():
        open_example(window, rng.choice([HAWKESBURY, BLUE_MOUNTAINS]))
        crowd(window)

    actions = {add: 6, link: 4, delete: 8, delete_many: 1, move: 4, undo_some: 6,
               redo_some: 4, zoom: 4, new: 1, open_file: 1}
    crowd(window)
    for number in range(300):
        action, = rng.choices(list(actions), actions.values())
        print(number, action.__name__, flush=True)
        action()
        repaint(window, times=1)
        if number % 10 == 0:
            assert_in_step(window)


def test_random_edits_never_end_the_app():
    """Why in another process: see test_deleting_never_ends_the_app."""
    run_alone(random_edits)


# ── The Edit menu and its keys ────────────────────────────────────────────────

def test_the_edit_menu(window, qtbot):
    menus = [action.menu() for action in window.menuBar().actions()]
    assert [menu.title() for menu in menus][:3] == ["File", "Edit", "Simulation"]
    entries = [action for action in menus[1].actions() if not action.isSeparator()]
    assert entries == [window._act_undo, window._act_redo, window._act_delete]
    assert [entry.text() for entry in entries] == ["Undo", "Redo", "Delete\tDel"]
    keys = [[key.toString() for key in action.shortcuts()] for action in entries]
    assert keys == [["Ctrl+Z"], ["Ctrl+Y", "Ctrl+Shift+Z"], []]

    open_example(window, HAWKESBURY)
    before = state(window)
    assert not window._act_delete.isEnabled()   # nothing is selected
    assert not window._act_undo.isEnabled() and not window._act_redo.isEnabled()

    item(window, "PET").setSelected(True)
    assert window._act_delete.isEnabled()
    window._act_delete.trigger()
    assert element(window, "PET") is None
    assert not window._act_delete.isEnabled()
    assert window._act_undo.isEnabled() and not window._act_redo.isEnabled()
    window._act_undo.trigger()
    assert state(window) == before
    assert not window._act_undo.isEnabled() and window._act_redo.isEnabled()
    window._act_redo.trigger()
    assert element(window, "PET") is None


def test_delete_is_active_while_something_is_selected(window):
    open_example(window, HAWKESBURY)
    link = next(iter(window._scene.connection_items.values()))
    link.setSelected(True)
    assert window._act_delete.isEnabled()
    link.setSelected(False)
    assert not window._act_delete.isEnabled()
    item(window, "PET").setSelected(True)
    window._act_new.trigger()
    assert not window._act_delete.isEnabled()


def test_all_keys_are_different(window):
    keys = [key.toString() for action in window.findChildren(type(window._act_undo))
            for key in action.shortcuts()]
    assert len(keys) == len(set(keys))
    assert window._act_debug.shortcut() == QKeySequence("Ctrl+D")


def test_text_fields_keep_ctrl_z(window, qtbot):
    open_example(window, HAWKESBURY)
    item(window, "PET").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    before = state(window)

    def act(dialog):
        for field, text in ((dialog._name_field, "RunoffRate"),
                            (dialog._formula_edit, element(window, "RunoffRate").formula)):
            read = getattr(field, "text", None) or field.toPlainText
            field.setFocus()
            assert field.hasFocus()
            qtbot.keyClick(field, Qt.Key.Key_End)
            qtbot.keyClicks(field, "X")
            assert read() == text + "X"
            qtbot.keyClick(field, Qt.Key.Key_Z, CTRL)
            assert read() == text
            qtbot.keyClick(field, Qt.Key.Key_Y, CTRL)
            assert read() == text + "X"
        assert state(window) == before

    in_dialog(lambda: window._open_property_dialog(element(window, "RunoffRate")), act)

    search = window._palette._search
    search.setFocus()
    assert search.hasFocus()
    qtbot.keyClicks(search, "store")
    qtbot.keyClick(search, Qt.Key.Key_Z, CTRL)
    assert search.text() == ""
    assert state(window) == before


def test_ctrl_z_after_adding_from_the_search(window, qtbot):
    """The search field had the focus, but the next Ctrl+Z is about the new element."""
    window._palette._search.setFocus()
    qtbot.keyClicks(window._palette._search, "const")
    in_dialog(lambda: qtbot.mouseDClick(list_entry(window, "Constant"), LEFT),
              lambda dialog: dialog.reject())
    assert window._graph.element_count == 1
    qtbot.keyClick(QApplication.focusWidget(), Qt.Key.Key_Z, CTRL)
    assert window._graph.element_count == 0


# ── Unsaved ───────────────────────────────────────────────────────────────────

def test_unsaved_mark(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    assert not starred(window)
    drag(window, qtbot, item(window, "PET"), 30)
    assert starred(window)
    undo(window, qtbot)
    assert not starred(window)

    change_settings(window, 100, accept=False)
    in_dialog(lambda: window._open_property_dialog(element(window, "PET")),
              lambda dialog: dialog._name_field.setText("Other"))
    assert not starred(window)
    change_settings(window, 365)   # the same as before
    assert not starred(window)

    change_settings(window, 100)
    assert starred(window)
    assert window._toolbar._meta_label.text() == "Δt = 1 day · 100 steps"
    undo(window, qtbot)
    assert not starred(window)
    assert window._sim_settings.end_time == 365
    assert window._toolbar._meta_label.text() == "Δt = 1 day · 365 steps"


def test_unsaved_mark_and_saving(window, qtbot):
    path = open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    drag(window, qtbot, item(window, "PET"), 30)
    window._act_save.trigger()
    assert not starred(window)
    undo(window, qtbot)   # still possible, and now this is what is not saved
    assert starred(window)
    redo(window, qtbot)
    assert not starred(window)
    graph, settings, _ = ModelSerialiser.load(path)
    assert graph.get_element_by_name("PET").position == element(window, "PET").position


def test_new_model_starts_clean(window, qtbot, boxes):
    assert not starred(window) and not window._act_undo.isEnabled()
    open_example(window, HAWKESBURY)
    change_settings(window, 100)
    window._act_save.trigger()
    window._act_new.trigger()
    assert not window._act_undo.isEnabled() and not window._act_redo.isEnabled()
    assert window._sim_settings == SimulationSettings(0.0, 365.0, 1.0, "elapsed", None)
    assert not starred(window)
    assert window.windowTitle() == "HydroSim — Untitled"
    assert window._statusbar._model_name_lbl.text() == "Untitled"
    assert window._statusbar._element_count_lbl.text() == "0 elements"
    assert window._toolbar._meta_label.text() == "Δt = 1 day · 365 steps"
    assert boxes.shown == []


@pytest.mark.parametrize("stored, dt, shown", [
    (0.041666, 1 / 24, "0.041667 days"), (0.333333, 1 / 3, "0.333333 days"), (0.5, 0.5, "0.5 days")])
def test_a_file_with_a_rounded_time_step(window, qtbot, boxes, stored, dt, shown):
    """The model is not changed by it, but the next time that it is saved, the file has the exact step."""
    path = open_example(window, HAWKESBURY)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["simulation_settings"].update(dt=stored, end_time=3)
    path.write_text(json.dumps(data), encoding="utf-8")
    window._load_file(path)
    steps, before = round(3 / dt), state(window)
    label = window._toolbar._meta_label

    def assert_unchanged():
        assert not starred(window) and not window._act_undo.isEnabled() and state(window) == before
        assert window._sim_settings.dt == dt and label.text() == f"Δt = {shown} · {steps} steps"

    assert_unchanged()
    change_settings(window, 3)      # OK without a change
    assert_unchanged()
    in_dialog(window._act_sim_settings.trigger, lambda dialog: (
        dialog._dt_spin.setValue(9), dialog._dt_spin.setValue(stored), dialog.accept()))    # typed again
    assert_unchanged()

    run(window, qtbot)
    assert f"Run: {steps} steps, Δt = {shown}" in window._log_dock._text.toPlainText()
    window._toolbar._btn_results.click()
    assert f"  Δt = {shown}  " in window._result_mgr._dashboard._status.currentMessage()

    change_settings(window, 4)
    undo(window, qtbot)
    assert state(window) == before and not starred(window)
    window._act_save.trigger()
    assert json.loads(path.read_text(encoding="utf-8"))["simulation_settings"] == {
        **data["simulation_settings"], "dt": dt}
    assert boxes.shown == []


def test_opening_starts_a_new_history(window, qtbot):
    path = open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    drag(window, qtbot, item(window, "PET"), 30)
    window._load_file(path)
    assert not window._act_undo.isEnabled() and not starred(window)
    assert window._statusbar._element_count_lbl.text() == "11 elements"


def test_element_count_follows(window, qtbot):
    open_example(window, HAWKESBURY)
    item(window, "PET").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert window._statusbar._element_count_lbl.text() == "10 elements"
    undo(window, qtbot)
    assert window._statusbar._element_count_lbl.text() == "11 elements"


# ── Results ───────────────────────────────────────────────────────────────────

def test_results_state(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    assert results(window) == "none"
    run(window, qtbot)
    assert results(window) == "current"
    drag(window, qtbot, item(window, "PET"), 30)
    edit(window, "SoilMoisture_Plot", lambda dialog: dialog._title_field.setText("Soil"))
    assert results(window) == "current"

    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.9))
    assert results(window) == "out of date"
    undo(window, qtbot)
    assert results(window) == "current"

    change_settings(window, 100)
    assert results(window) == "out of date"
    window._act_clear.trigger()
    assert results(window) == "none"
    undo(window, qtbot)
    assert results(window) == "none"


def assert_pinned(results_store):
    """The results of the unchanged Hawkesbury example."""
    pinned = next(values for path, values in EXAMPLES.items() if path.stem == HAWKESBURY)
    for (name, port), (total, last) in pinned.items():
        series = results_store.get_series_by_name(name, port)
        assert series.sum() == pytest.approx(total, rel=1e-8)
        assert series[-1] == pytest.approx(last, rel=1e-6, abs=1e-9)


def test_edit_during_a_run(window, qtbot, boxes, held_run):
    open_example(window, HAWKESBURY)
    press(window, qtbot, Qt.Key.Key_F5)
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.9))
    item(window, "ShallowGroundwater").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)

    assert_pinned(window._results_store)
    assert results(window) == "out of date"
    undo(window, qtbot)
    undo(window, qtbot)
    assert results(window) == "current"
    assert boxes.shown == []


def test_chart_renamed_during_a_run(window, qtbot, held_run):
    open_example(window, HAWKESBURY)
    press(window, qtbot, Qt.Key.Key_F5)
    edit(window, "SoilMoisture_Plot", lambda dialog: dialog._title_field.setText("Soil"))
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "current"
    dashboard = window._result_mgr._dashboard
    tab = dashboard._tabs[element(window, "SoilMoisture_Plot").id]
    assert dashboard._tab_widget.tabText(dashboard._tab_widget.indexOf(tab)) == "Soil"
    assert tab._plot.ax1.get_title(loc="left") == "Soil"


def test_chart_deleted_during_a_run(window, qtbot, boxes, held_run):
    open_example(window, HAWKESBURY)
    chart = element(window, "SoilMoisture_Plot").id
    press(window, qtbot, Qt.Key.Key_F5)
    item(window, "SoilMoisture_Plot").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "out of date"
    assert window._result_mgr.has(chart)   # it was part of what ran

    undo(window, qtbot)
    assert results(window) == "current"
    assert window._scene.element_items[chart]._has_results
    window._scene.element_double_clicked.emit(chart)
    assert window._result_mgr._dashboard.isVisible()
    assert boxes.shown == []


@pytest.mark.parametrize("ending", ["still going", "finished", "failed"])
@pytest.mark.parametrize("start_other", ["new", "open"])
def test_new_model_during_a_run(window, qtbot, boxes, monkeypatch, ending, start_other):
    """What the old run reports afterwards, or had just reported, is ignored."""
    path = open_example(window, HAWKESBURY)
    if ending == "still going":
        change_settings(window, 1e6)   # takes minutes
        window._act_save.trigger()
    if ending == "failed":
        monkeypatch.setattr(SimulationRunner, "run", lambda *args, **kwargs: 1 / 0)
    press(window, qtbot, Qt.Key.Key_F5)
    thread = window._sim_thread
    if ending == "still going":
        qtbot.waitSignal(thread.progress, timeout=20_000).wait()
        assert thread.isRunning()
    else:
        assert thread.wait(20_000)   # its signals are still on their way

    if start_other == "new":
        window._act_new.trigger()
    else:
        window._load_file(path)
    pill = window._statusbar._pill.text()
    assert thread.wait(5_000)
    qtbot.wait(50)
    assert results(window) == "none" and window._results_store is None
    assert not any(shown._has_results for shown in window._scene.element_items.values())
    assert window._statusbar._pill.text() == pill != "Running…"
    assert window._act_run.isEnabled() and not window._act_stop.isEnabled()
    assert window._toolbar._btn_run.isEnabled() and not window._toolbar._btn_stop.isEnabled()
    assert boxes.shown == []


def pill(window):
    """The text in the middle of the bottom line."""
    return window._statusbar._pill.text()


def test_the_bottom_line_agrees_with_the_results(window, qtbot):
    open_example(window, HAWKESBURY)
    assert pill(window) == "Model loaded"
    item(window, "PET").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert pill(window) == "Ready"
    undo(window, qtbot)

    run(window, qtbot)
    complete = pill(window)
    assert complete.startswith("Complete — 365 steps in ")
    drag(window, qtbot, item(window, "PET"), 40)   # the results are still those of the model
    assert results(window) == "current" and pill(window) == complete

    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    assert results(window) == "out of date" and pill(window) == "Ready"
    window._act_save.trigger()
    assert pill(window) == "Saved"
    undo(window, qtbot)
    assert results(window) == "current" and pill(window) == complete
    redo(window, qtbot)
    assert pill(window) == "Ready"
    undo(window, qtbot)
    window._act_clear.trigger()
    assert results(window) == "none" and pill(window) == "Ready"


def test_the_bottom_line_during_a_run(window, qtbot, held_run):
    open_example(window, HAWKESBURY)
    assert window._act_clear.isEnabled()
    press(window, qtbot, Qt.Key.Key_F5)
    assert pill(window) == "Running…" and not window._act_clear.isEnabled()
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    assert pill(window) == "Running…"
    window._act_save.trigger()
    assert not starred(window) and pill(window) == "Running…"
    undo(window, qtbot)
    assert pill(window) == "Running…"
    redo(window, qtbot)

    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "out of date" and pill(window) == "Ready"
    assert window._act_clear.isEnabled()


@pytest.mark.parametrize("end_time", [0.0, 0.4, -5.0])
def test_a_run_without_a_timestep_is_refused(window, qtbot, boxes, end_time):
    """Such settings can come from a file; the dialog does not accept them."""
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    window._sim_settings.end_time = end_time
    window._after_edit()
    boxes.replies = [QMessageBox.StandardButton.Ok]
    press(window, qtbot, Qt.Key.Key_F5)
    assert boxes.shown == [("Cannot Run", (
        "The run settings give no timestep. Enter a later end time or a smaller "
        "timestep in Simulation > Simulation Settings."))]
    assert window._sim_thread is None and window._act_run.isEnabled()
    assert results(window) == "out of date"   # those of the last run are not lost


def test_a_run_of_one_timestep(window, qtbot):
    open_example(window, HAWKESBURY)
    change_settings(window, 1.0)
    run(window, qtbot)
    assert results(window) == "current" and pill(window).startswith("Complete — 1 step")


def test_stopping_a_run(window, qtbot, boxes):
    open_example(window, HAWKESBURY)
    change_settings(window, 1e6)   # takes minutes
    press(window, qtbot, Qt.Key.Key_F5)
    press(window, qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert window._statusbar._pill.text() == "Stopped" and window._act_clear.isEnabled()
    assert results(window) == "none" and boxes.shown == []
    undo(window, qtbot)
    run(window, qtbot)
    assert results(window) == "current"


def test_a_run_that_fails(window, qtbot, boxes, monkeypatch):
    open_example(window, HAWKESBURY)
    with monkeypatch.context() as patch:
        patch.setattr(SimulationRunner, "run", lambda *args, **kwargs: 1 / 0)
        boxes.replies = [QMessageBox.StandardButton.Ok]
        run(window, qtbot)
        assert boxes.shown == [("Simulation Error", "division by zero")]
    assert results(window) == "none"
    run(window, qtbot)
    assert results(window) == "current"


def test_stop_before_the_run_has_begun(window, qtbot):
    """The runner forgets a stop that it gets before its first step."""
    open_example(window, HAWKESBURY)
    thread = SimulationThread(window._graph, window._sim_settings)
    thread.request_stop()
    with qtbot.waitSignal(thread.stopped, timeout=20_000):
        thread.start()
    assert thread.wait(5_000)


def test_run_again_at_once(window, qtbot):
    """The end of a run is reported just before its thread ends."""
    open_example(window, HAWKESBURY)
    for _ in range(5):
        run(window, qtbot)
    assert results(window) == "current"
    window._on_stop()   # nothing to stop
    assert_pinned(window._results_store)


def test_closing_during_a_run(window, qtbot):
    open_example(window, HAWKESBURY)
    change_settings(window, 1e6)   # takes minutes
    window._act_save.trigger()
    press(window, qtbot, Qt.Key.Key_F5)
    thread = window._sim_thread
    assert window.close()
    assert thread.isFinished()


def test_cancelled_closing_leaves_the_run_alone(window, qtbot, boxes, held_run):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    drag(window, qtbot, item(window, "PET"), 30)
    press(window, qtbot, Qt.Key.Key_F5)
    boxes.replies = [QMessageBox.StandardButton.Cancel]
    assert not window.close()
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "current"


# ── The results window ────────────────────────────────────────────────────────

def double_click(window, qtbot, name):
    viewport, point = window._canvas.viewport(), place(window, item(window, name))
    qtbot.mouseClick(viewport, LEFT, pos=point)
    qtbot.mouseDClick(viewport, LEFT, pos=point)
    qtbot.mouseRelease(viewport, LEFT, pos=point)   # mouseDClick leaves the button down


def test_chart_added_after_the_run(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    run(window, qtbot)
    in_dialog(
        lambda: window._canvas.element_dropped.emit("TimeHistoryResult", QPointF(0, 900)),
        lambda dialog: dialog.reject())
    window._canvas.zoom_to_fit()
    titles = []
    in_dialog(lambda: double_click(window, qtbot, "Result_1"),
              lambda dialog: titles.append(dialog.windowTitle()))
    assert titles == ["Time History Result — Result_1"]
    assert not item(window, "Result_1")._has_results

    double_click(window, qtbot, "SoilMoisture_Plot")
    dashboard = window._result_mgr._dashboard
    assert dashboard.isVisible()
    assert dashboard._current_tab()._result_element is element(window, "SoilMoisture_Plot")


def test_the_results_window_follows_the_model(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    run(window, qtbot)
    chart = element(window, "SoilMoisture_Plot").id
    window._toolbar._btn_results.click()
    dashboard = window._result_mgr._dashboard
    tab = dashboard._tabs[chart]
    old_title = element(window, "SoilMoisture_Plot").title

    def titles():
        return (dashboard._tab_widget.tabText(dashboard._tab_widget.indexOf(tab)),
                tab._plot.ax1.get_title(loc="left"))

    assert titles() == (old_title, old_title)
    edit(window, "SoilMoisture_Plot", lambda dialog: dialog._title_field.setText("Soil"))
    assert titles() == ("Soil", "Soil")
    undo(window, qtbot)
    assert titles() == (old_title, old_title)
    assert tab._result_element is element(window, "SoilMoisture_Plot")

    tab._plot.ax1.set_xlim(10, 20)
    drag(window, qtbot, item(window, "PET"), 30)
    undo(window, qtbot)
    assert tab._plot.ax1.get_xlim() == (10, 20)   # other edits leave its zoom alone

    item(window, "SoilMoisture_Plot").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert titles() == (old_title, old_title) and window._result_mgr.has(chart)
    undo(window, qtbot)
    assert tab._result_element is element(window, "SoilMoisture_Plot")
    assert window._result_mgr.has(chart) and item(window, "SoilMoisture_Plot")._has_results
    window._act_clear.trigger()
    assert not window._result_mgr.has(chart)


def test_a_run_leaves_the_open_dialog_alone(window, qtbot, held_run):
    """The results are filled in behind it; the keyboard stays with the dialog."""
    open_example(window, HAWKESBURY)
    press(window, qtbot, Qt.Key.Key_F5)

    def act(dialog):
        dialog._name_field.setFocus()
        assert QApplication.focusWidget() is dialog._name_field
        held_run.set()
        qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
        assert QApplication.focusWidget() is dialog._name_field
        assert not window._result_mgr._dashboard.isVisible()

    in_dialog(lambda: window._open_property_dialog(element(window, "RunoffCoeff")), act)
    assert results(window) == "current"


# ── From an empty canvas and back ─────────────────────────────────────────────

def list_entry(window, type_name):
    return next(entry for entry in window._palette.findChildren(_PaletteItem)
                if entry._type_name == type_name)


def test_build_link_run_undo(window, qtbot, boxes):
    def add(type_name, change):
        def act(dialog):
            change(dialog)
            qtbot.mouseClick(dialog._ok_btn, LEFT)

        in_dialog(lambda: qtbot.mouseDClick(list_entry(window, type_name), LEFT), act)

    def type_into(field, text):
        field.selectAll()
        qtbot.keyClicks(field, text)

    add("Constant", lambda dialog: type_into(dialog._name_field, "Rain"))
    add("TimeHistoryResult", lambda dialog: type_into(dialog._title_field, "Flows"))
    drag(window, qtbot, item(window, "Result_1"), 60, 160)   # it lies on the constant
    draw_link(window, qtbot, "Rain", "value", "Result_1", "series_1")
    assert len(window._graph.connections) == 1
    assert_in_step(window)
    run(window, qtbot)
    assert results(window) == "current"

    counts = []
    while window._act_undo.isEnabled():
        undo(window, qtbot)
        assert_in_step(window)
        counts.append((window._graph.element_count, len(window._graph.connections)))
    # The link, the move, the chart's title, the chart, the constant's name, the constant
    assert counts == [(2, 0), (2, 0), (2, 0), (1, 0), (1, 0), (0, 0)]
    assert window._scene.items() == [] and not starred(window)
    assert boxes.shown == []


def test_results_after_undoing_everything_and_back(window, qtbot):
    for new in (Constant("Rain", 2.0), TimeHistoryResult("Chart", position=(400.0, 0.0))):
        editing.add(window._graph, new)
        window._after_edit()
    draw_link(window, qtbot, "Rain", "value", "Chart", "series_1")
    run(window, qtbot)
    for _ in range(3):
        undo(window, qtbot)
    assert window._scene.items() == [] and results(window) == "out of date"
    for _ in range(3):
        redo(window, qtbot)
    assert results(window) == "current"
    assert item(window, "Chart")._has_results
