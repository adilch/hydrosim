"""Whether texts can be read whole in the look of the app, and the results window."""
import pytest
from PyQt6.QtGui import QFontDatabase, QPalette
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QPushButton, QWidget,
)

from hydrosim.__main__ import apply_look
from hydrosim.gui.dialogs.expression_dialog import ExpressionDialog
from hydrosim.gui.dialogs.reservoir_dialog import ReservoirDialog
from hydrosim.gui.dialogs.timeseries_dialog import TimeSeriesDialog
from hydrosim.gui.results.hydrograph_widget import ResultsDashboard
from hydrosim.model.elements import Expression, Reservoir, TimeSeries
from hydrosim.model.graph import ModelGraph
from tests.test_gui.conftest import edit, element, open_example
from tests.test_gui.test_undo import HAWKESBURY, results, run


@pytest.fixture
def look():
    """The style, colours, fonts and style sheet with which the app starts."""
    app = QApplication.instance()
    style, palette = app.style().objectName(), QPalette(app.palette())
    apply_look(app)
    yield
    app.setStyleSheet("")
    app.setStyle(style)
    app.setPalette(palette)
    QFontDatabase.removeAllApplicationFonts()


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
])
def test_buttons_in_the_dialogs_can_be_read(look, qtbot, dialog, made, texts):
    graph, of = ModelGraph(), made("A")
    graph.add_element(of)
    assert not cut_off(shown(qtbot, dialog(of, graph)), *texts)


def test_the_results_window_can_be_read(look, window, qtbot):
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    window._toolbar._btn_results.click()
    dashboard = window._result_mgr._dashboard
    assert not cut_off(dashboard, "Apply", "Reset", "Best (auto)", "L")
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
