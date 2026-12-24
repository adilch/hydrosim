"""
Whether texts can be read whole in the look of the app, whether a box shows what can be
done with it, and the results window.
"""
from datetime import date

import pytest
from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog, QPushButton,
    QTableWidget, QWidget,
)

from hydrosim.gui import catalogue
from hydrosim.gui.dialogs.expression_dialog import ExpressionDialog
from hydrosim.gui.dialogs.field_dialog import FieldDialog
from hydrosim.gui.dialogs.reservoir_dialog import ReservoirDialog
from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
from hydrosim.gui.dialogs.timeseries_dialog import TimeSeriesDialog
from hydrosim.gui.results.hydrograph_widget import ResultsDashboard
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import ELEMENT_TYPES, Expression, LookupTable, Reservoir, TimeSeries
from hydrosim.model.graph import ModelGraph
from tests.test_gui.conftest import edit, element, open_example
from tests.test_gui.test_undo import HAWKESBURY, results, run


def cut_off(parent: QWidget, *texts: str) -> dict[str, tuple]:
    """
    The buttons and lists with these texts that are smaller than they need to be.
    Fails if there is none with one of the texts.
    """
    found = {}
    for widget in [*parent.findChildren(QPushButton), *parent.findChildren(QComboBox)]:
        text = widget.text() if isinstance(widget, QPushButton) else widget.currentText()
        if text in texts and widget.isVisible():
            found[text] = widget
    assert found.keys() == set(texts)
    return {text: (widget.size(), widget.sizeHint()) for text, widget in found.items()
            if widget.size().expandedTo(widget.sizeHint()) != widget.size()}


def shown(qtbot, dialog: QDialog) -> QDialog:
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def test_run_now_on_the_yellow_line_can_be_read(look, window, qtbot):
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    assert results(window) == "out of date"
    assert not cut_off(window, "Run Now")
    button = next(b for b in window.findChildren(QPushButton) if b.text() == "Run Now")
    assert window._stale_banner.rect().contains(button.geometry())


@pytest.mark.parametrize("dialog, made, texts", [
    (ReservoirDialog, Reservoir, ["+ Add Row", "− Delete", "Import CSV", "Clear All"]),
    (TimeSeriesDialog, TimeSeries,
     ["+ Add Row", "− Delete Row", "Import CSV…", "Clear All"]),
    (ExpressionDialog, Expression, ["Test at t=0"]),
    (FieldDialog, LookupTable, ["+ Add row", "− Remove row", "Import"]),
])
def test_buttons_in_the_dialogs_can_be_read(look, qtbot, dialog, made, texts):
    graph, of = ModelGraph(), made("A")
    graph.add_element(of)
    assert not cut_off(shown(qtbot, dialog(of, graph)), *texts)


def is_drawn_on(widget: QWidget, *place: int) -> bool:
    """Whether there is more than the background in this part (x, y, width, height)."""
    image = widget.grab(QRect(*place)).toImage()
    colours = {image.pixel(x, y) for x in range(image.width()) for y in range(image.height())}
    return len(colours) > 1


def without_a_sign(parent: QWidget) -> list[QWidget]:
    """The boxes that do not show what they are: with an arrow, two arrows or a tick."""
    missing = []
    for box in parent.findChildren((QComboBox, QAbstractSpinBox, QCheckBox)):
        if not box.isVisibleTo(parent) or not box.isEnabled():
            continue
        right, middle = box.width() - 16, box.height() // 2
        if isinstance(box, QCheckBox):
            box.setChecked(True)
            places = [(4, middle - 4, 9, 8)]
        elif isinstance(box, (QComboBox, QDateEdit)):
            places = [(right, middle - 6, 12, 12)]
        else:
            places = [(right, middle - 8, 12, 7), (right, middle + 2, 12, 7)]
        if not all(is_drawn_on(box, *place) for place in places):
            missing.append(box)
    return missing


@pytest.mark.parametrize("name", ["settings", *ELEMENT_TYPES])
def test_boxes_show_what_they_are(look, qtbot, tmp_path, monkeypatch, name):
    """From whatever folder the app is started."""
    monkeypatch.chdir(tmp_path)
    if name == "settings":
        dialog = SimulationSettingsDialog(SimulationSettings(0.0, 9.0, 1.0, "calendar", date(2020, 5, 5)))
        assert dialog.findChild(QDateEdit).isVisibleTo(dialog)
    else:
        graph, of = ModelGraph(), ELEMENT_TYPES[name]("A")
        graph.add_element(of)
        dialog = catalogue.entry(name).dialog(of, graph)
    assert not without_a_sign(shown(qtbot, dialog))


def test_the_corner_of_a_table_looks_like_its_headings(look, qtbot):
    """A table with row headings, such as the months, has a cell above them."""
    table = QTableWidget(2, 2)
    table.setHorizontalHeaderLabels(["Value", "Other"])
    table.setVerticalHeaderLabels(["January", "February"])
    qtbot.addWidget(table)
    table.show()
    image  = table.grab().toImage()
    corner = table.findChild(QAbstractButton).geometry()
    for y in (corner.center().y(), corner.bottom()):    # what is behind the text, and the line below
        colours = {image.pixelColor(x, y).name() for x in range(corner.left(), corner.right())}
        assert colours == {image.pixelColor(corner.right() + 4, y).name()}


def test_an_empty_check_box_has_no_tick(look, qtbot):
    box = QCheckBox("Repeats")
    qtbot.addWidget(box)
    assert not is_drawn_on(box, 4, box.height() // 2 - 4, 9, 8)


def test_the_results_window_can_be_read(look, window, qtbot):
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    window._toolbar._btn_results.click()
    dashboard = window._result_mgr._dashboard
    assert not cut_off(dashboard, "Apply", "Reset", "Best (auto)", "L")
    assert not without_a_sign(dashboard)
    dashboard._current_tab()._btn_table.click()
    assert not cut_off(dashboard, "Copy")


def tab_text(window, name: str) -> str:
    dashboard = window._result_mgr._dashboard
    tabs = dashboard._tab_widget
    return tabs.tabText(tabs.indexOf(dashboard._tabs[element(window, name).id]))


def test_a_tab_shows_the_and_sign_of_a_title(window, qtbot, boxes, tmp_path, monkeypatch):
    """Qt takes a single & as the mark of a shortcut and leaves it out."""
    open_example(window, HAWKESBURY)
    chart = next(e for e in window._graph.elements.values() if "&" in getattr(e, "title", ""))
    run(window, qtbot)
    assert tab_text(window, chart.name) == chart.title.replace("&", "&&")

    edit(window, chart.name, lambda dialog: dialog._title_field.setText("Rain & flow"))
    assert tab_text(window, chart.name) == "Rain && flow"

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    boxes.replies = [None]
    window._result_mgr._dashboard._export_all_csv()
    assert (tmp_path / "Rain & flow.csv").exists()


def test_old_results_windows_do_not_stay_in_memory(window, qtbot):
    open_example(window, HAWKESBURY)
    for _ in range(3):
        run(window, qtbot)
        qtbot.waitUntil(lambda: len(window.findChildren(ResultsDashboard)) == 1)
    window._act_clear.trigger()
    qtbot.waitUntil(lambda: not window.findChildren(ResultsDashboard))
