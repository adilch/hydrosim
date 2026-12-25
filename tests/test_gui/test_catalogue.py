"""
The catalogue of elements, the list on the left that shows it, and the dialog that
draws itself from the fields of an element.
"""
import calendar
import copy
from collections import Counter
from pathlib import Path

import matplotlib
import pytest
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QFont, QFontDatabase, QImage, QPainter, QWheelEvent
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QTableWidget, QWidget,
)

import hydrosim
from hydrosim.gui import catalogue
from hydrosim.gui.dialogs import NumberBox
from hydrosim.gui.dialogs.constant_dialog import ConstantDialog
from hydrosim.gui.dialogs.field_dialog import FieldDialog, FieldForm
from hydrosim.gui.dialogs.reservoir_dialog import ReservoirDialog
from hydrosim.gui.palette.palette_panel import PalettePanel, _PaletteItem
from hydrosim.gui.styles.theme import FONT_MONO, FONT_UI
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings, ValidationError
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Lag, LookupTable, Pool, Reservoir, Routing, RunningTotal,
    Splitter, Sum, TimeHistoryResult, WaterStore,
)
from hydrosim.model.fields import Field
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_elements.test_field_element import EMPTY_CELLS, ODD_VALUES, Reach, Sample
from tests.test_gui.conftest import (
    LEFT, WITHOUT_A_CHANGE, assert_in_step, draw_link, edit, element, in_dialog, item, place, press,
    state,
)
from tests.test_gui.test_editing import sources
from tests.test_gui.test_undo import list_entry, results, undo

ICONS = Path(hydrosim.__file__).parent / "resources" / "icons"
OK = QMessageBox.StandardButton.Ok
EVERY_ENTRY = pytest.mark.parametrize("entry", catalogue.ENTRIES, ids=lambda e: e.type_name)


# ── The catalogue ─────────────────────────────────────────────────────────────

def test_catalogue_is_complete():
    assert {e.type_name for e in catalogue.ENTRIES} == set(ELEMENT_TYPES)
    for e in catalogue.ENTRIES:
        assert (ICONS / f"{e.icon}.svg").exists() and e.group in catalogue.GROUPS
        assert catalogue.entry(e.type_name) is e
    assert [e.label for e in catalogue.ENTRIES if e.group == catalogue.INPUTS] == [
        "Constant", "Time Series", "Lookup Table", "Schedule", "Random Value", "Rain Generator"]
    assert [e.label for e in catalogue.ENTRIES if e.group == catalogue.FLOWS] == [
        "Lag", "Sum", "Splitter", "Allocator", "Routing"]
    assert [e.label for e in catalogue.ENTRIES if e.group == catalogue.STORES] == [
        "Water Store", "Reservoir", "Running Total", "Pool"]
    assert [e.label for e in catalogue.ENTRIES if e.group == catalogue.FORMULAS] == [
        "Expression", "Selector", "Switch", "Peak"]


def add_from_the_list(window, qtbot, entry):
    """Double-click an element in the list and cancel its dialog. Returns the element."""
    in_dialog(lambda: qtbot.mouseDClick(list_entry(window, entry.type_name), LEFT),
              lambda dialog: dialog.reject())
    (added,) = window._graph.elements.values()
    assert type(added).__name__ == entry.type_name
    return added


@EVERY_ENTRY
def test_every_element_from_list_to_file(window, qtbot, boxes, entry, tmp_path):
    added = add_from_the_list(window, qtbot, entry)
    may_be_changed = []

    def describe(dialog):
        assert entry.label in [label.text() for label in dialog.findChildren(QLabel)]
        dialog._desc_field.setText("Checked")
        may_be_changed.append(dialog._ok_btn.isEnabled())
        qtbot.mouseClick(dialog._ok_btn, LEFT)

    card = place(window, item(window, added.name))
    in_dialog(lambda: qtbot.mouseDClick(window._canvas.viewport(), LEFT, pos=card), describe)
    assert added.description == ("Checked" if may_be_changed[0] else "")
    assert_in_step(window)

    saved, path = added.to_dict(), tmp_path / "one.hydrosim"
    boxes.replies = [path]
    window._on_save()
    undo(window, qtbot)
    undo(window, qtbot)
    assert window._scene.items() == [] and window._graph.element_count == 0
    window._load_file(path)
    assert [el.to_dict() for el in window._graph.elements.values()] == [saved]


@EVERY_ENTRY
def test_untouched_element_never_crashes_a_run(window, qtbot, boxes, entry):
    added, graph = add_from_the_list(window, qtbot, entry), window._graph
    if added.output_ports:
        chart = TimeHistoryResult("Chart")
        editing.add(graph, chart)
        editing.link(graph, added.id, next(iter(added.output_ports)), chart.id, "series_1")
    if added.input_ports:
        feed = Constant("Feed", 1.0)
        editing.add(graph, feed)
        editing.link(graph, feed.id, "value", added.id, next(iter(added.input_ports)))
    window._after_edit()
    boxes.replies = [OK]
    press(window, qtbot, Qt.Key.Key_F5)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    if boxes.shown:
        assert added.name in boxes.shown[0][1]
    else:
        assert results(window) == "current"


# ── The list ──────────────────────────────────────────────────────────────────

@pytest.fixture
def real_font(look, qapp):
    """
    The look of the app with letters of the usual width. The offscreen platform finds
    no fonts, and draws every letter as a box twice as wide. This one comes with
    matplotlib, and is a little wider than the one that Windows takes.
    """
    usual = qapp.font().toString()
    folder = Path(matplotlib.get_data_path(), "fonts", "ttf")
    number = QFontDatabase.addApplicationFont(str(folder / "DejaVuSans.ttf"))
    yield
    QFontDatabase.removeApplicationFont(number)
    # A font that was used keeps the letters it had, so the app gets a new one
    font = QFont()
    font.fromString(usual)
    qapp.setFont(font)


@pytest.fixture
def panel(real_font, qtbot):
    """The list at the width that it has in the window."""
    panel = PalettePanel()
    qtbot.addWidget(panel)
    panel.resize(200, 600)
    panel.show()
    return panel


def is_whole(label):
    return (label.width() >= label.sizeHint().width()
            and label.height() >= label.sizeHint().height()
            and label.parentWidget().rect().contains(label.geometry()))


def test_list_rows_are_compact(panel):
    rows = panel.findChildren(_PaletteItem)
    assert {row.height() for row in rows} == {28}
    for row in rows:
        entry = catalogue.entry(row._type_name)
        (label,) = (label for label in row.findChildren(QLabel) if label.text())
        assert label.text() == entry.label and is_whole(label), entry.label
        assert entry.description in row.toolTip()

    headings = panel.findChildren(QPushButton)
    assert {heading.height() for heading in headings} == {24}
    assert all(heading.sizeHint().width() <= heading.width() for heading in headings)
    assert panel.findChild(QScrollArea).horizontalScrollBar().maximum() == 0


def test_list_shows_the_catalogue_by_groups(panel):
    shown = [widget.text().split(maxsplit=1)[-1] if isinstance(widget, QPushButton)
             else widget._type_name
             for widget in sorted(
                 [*panel.findChildren(QPushButton), *panel.findChildren(_PaletteItem)],
                 key=lambda widget: widget.mapTo(panel, QPoint(0, 0)).y())]
    expected = []
    for group in catalogue.GROUPS:
        expected += [group, *(e.type_name for e in catalogue.ENTRIES if e.group == group)]
    assert shown == expected


@pytest.mark.parametrize("typed, found", [
    ("lag", {"Lag"}), ("LAG", {"Lag"}), ("running", {"RunningTotal"}),
    ("time series", {"TimeSeries"}), ("double-click", set()), ("small", set()),
])
def test_search_looks_at_name_and_description(panel, typed, found):
    panel._search.setText(typed)
    rows = panel.findChildren(_PaletteItem)
    assert {row._type_name for row in rows if row.isVisible()} == found
    headings = [h for h in panel.findChildren(QPushButton) if h.isVisible()]
    assert len(headings) == len(found)


def test_the_row_below_the_mouse_has_one_colour(panel):
    row = panel.findChildren(_PaletteItem)[1]
    place = QRect(row.mapTo(panel, QPoint(0, 0)), row.size())
    plain = panel.grab(place).toImage()
    row.enterEvent(None)
    marked = panel.grab(place).toImage()
    corners = [(1, 1), *((label.x() + 1, label.y() + 1) for label in row.findChildren(QLabel))]
    assert len({marked.pixel(x, y) for x, y in corners}) == 1
    assert marked.pixel(1, 1) != plain.pixel(1, 1)


# ── The window ────────────────────────────────────────────────────────────────

def test_dialog_refuses_a_bad_value(window, qtbot):
    lag = add_from_the_list(window, qtbot, catalogue.entry("Lag"))

    def act(dialog):
        days = dialog._form._editors["days"]
        type_into(qtbot, days, "0")
        assert not dialog._ok_btn.isEnabled()
        assert reason(dialog) == "Delay (days) must be above 0"
        qtbot.mouseClick(dialog._ok_btn, LEFT)
        assert dialog.isVisible() and lag.days == 1
        type_into(qtbot, days, "2.5")
        assert reason(dialog) == ""
        qtbot.mouseClick(dialog._ok_btn, LEFT)
        assert not dialog.isVisible()

    in_dialog(lambda: window._open_property_dialog(lag), act)
    assert lag.days == 2.5
    assert_in_step(window)
    undo(window, qtbot)
    assert element(window, "Lag_1").days == 1


def picture_of_card(window, name):
    image = QImage(300, 200, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    window._scene.render(painter, QRectF(image.rect()), item(window, name).sceneBoundingRect())
    painter.end()
    return image


@pytest.mark.parametrize("make", [
    lambda name, low, high, now: WaterStore(name, now, low, high),
    lambda name, low, high, now: Reservoir(name, now, low, high)], ids=["WaterStore", "Reservoir"])
def test_the_bar_on_the_card_of_a_store(window, make):
    """How full it is at the start, between its lowest and its highest amount."""
    def picture(*amounts):
        editing.delete(window._graph, [e for e in list(window._graph.elements)], [])
        editing.add(window._graph, make("Dam", *amounts))
        window._after_edit()
        return picture_of_card(window, "Dam")

    empty, half, full = picture(0, 100, 0), picture(0, 100, 50), picture(0, 100, 100)
    assert empty != half != full != empty
    assert picture(50, 150, 100) == half and picture(50, 150, 50) == empty
    assert picture(0, None, 50) == empty        # how full it is cannot be said


def test_canvas_shows_the_summary(window):
    editing.add(window._graph, Lag("L", days=2))
    window._after_edit()
    before = picture_of_card(window, "L")
    edit(window, "L", lambda dialog: dialog._form._editors["days"].setValue(20))
    assert picture_of_card(window, "L") != before   # the days are nowhere else on the card
    edit(window, "L", lambda dialog: dialog._form._editors["days"].setValue(2))
    assert picture_of_card(window, "L") == before


def test_canvas_shows_the_beginning_of_a_long_outlet(real_font, window):
    weir = Splitter("Weir", outlets=[["Town", 0.1]])
    editing.add(window._graph, weir)

    def picture(name):
        editing.set_parameters(window._graph, weir.id, {"outlets": [[name, 0.1]]})
        window._after_edit()
        return picture_of_card(window, "Weir")

    common = "Farm_and_orchard_supply_of_the_whole_valley"
    assert picture(f"{common}_north") == picture(f"{common}_south")     # the end has no room
    assert picture(f"West_{common}") != picture(f"East_{common}")


@pytest.mark.parametrize("advice, shown", [("", ""), ("Use half of it", "\n     Use half of it")])
def test_run_refusal_is_shown(window, qtbot, boxes, monkeypatch, advice, shown):
    def check_run(self, settings):
        return [ValidationError("X", self.id, f"'{self.name}' needs steps below {settings.dt} days", advice)]

    monkeypatch.setattr(Lag, "check_run", check_run)
    graph = window._graph
    rain, lag, chart = Constant("Rain", 1.0), Lag("Late"), TimeHistoryResult("Chart")
    for new in (rain, lag, chart):
        editing.add(graph, new)
    editing.link(graph, rain.id, "value", lag.id, "input")
    editing.link(graph, lag.id, "value", chart.id, "series_1")
    window._after_edit()
    boxes.replies = [OK]
    press(window, qtbot, Qt.Key.Key_F5)
    assert boxes.shown == [("Model has 1 error(s)", f"  • 'Late' needs steps below 1.0 days{shown}")]
    assert window._sim_thread is None and window._act_run.isEnabled()
    assert results(window) == "none"


def test_removed_links_are_named(window, boxes, monkeypatch):
    monkeypatch.setitem(ELEMENT_TYPES, "Sample", Sample)
    monkeypatch.setitem(catalogue._BY_TYPE, "Sample", catalogue.entry("Lag"))
    sample, chart = Sample("Smp", count=3), TimeHistoryResult("Chart")
    for new in (sample, chart):
        editing.add(window._graph, new)
    editing.link(window._graph, sample.id, "out_3", chart.id, "series_1")
    window._after_edit()
    boxes.replies = [OK]
    edit(window, "Smp", lambda dialog: dialog._form._editors["count"].setValue(2))
    (title, text), = boxes.shown
    assert title == "Links removed" and "Smp.out_3 → Chart" in text.splitlines()
    assert "curve" not in text
    assert_in_step(window)


def test_a_lookup_table_that_needs_no_input_any_more(window, qtbot, boxes):
    """Its link goes and is named, undo brings it back, and a new input is free."""
    graph = window._graph
    stage, curve = Constant("Stage", 5.0), LookupTable("Curve", points=[[1, 10], [9, 90]])
    chart = TimeHistoryResult("Chart")
    for n, new in enumerate((stage, curve, chart)):
        new.position = (260 * n, 0)
        editing.add(graph, new)
    editing.link(graph, stage.id, "value", curve.id, "input")
    editing.link(graph, curve.id, "value", chart.id, "series_1")
    window._after_edit()
    before = state(window)

    def read_with(label):
        edit(window, "Curve", lambda dialog: choose(dialog, "read_with", label))

    boxes.replies = [OK]
    read_with("The month (1 to 12)")
    (title, text), = boxes.shown
    assert title == "Links removed" and "Stage.value → Curve" in text.splitlines()
    assert list(curve.input_ports) == [] and len(window._graph.connections) == 1
    assert_in_step(window)
    undo(window, qtbot)
    assert state(window) == before
    assert_in_step(window)

    boxes.replies = [OK]
    read_with("Days since the start")
    read_with("A linked value")
    assert list(element(window, "Curve").input_ports) == ["input"]
    assert len(window._graph.connections) == 1 and len(boxes.shown) == 2
    assert_in_step(window)
    draw_link(window, qtbot, "Stage", "value", "Curve", "input")
    assert state(window) != before and len(window._graph.connections) == 2
    assert_in_step(window)


def test_an_outlet_in_the_window(window, qtbot, boxes):
    """Renamed in the table, it keeps its links and formulas; removed, its links are named."""
    graph = window._graph
    weir, chart = Splitter("Weir", outlets=[["Town", 0.2], ["Farm", 0.3]]), TimeHistoryResult("Chart")
    for n, new in enumerate((weir, chart, Expression("X", "Weir.Town * 2"))):
        new.position = (260 * n, 0)
        editing.add(graph, new)
    editing.link(graph, weir.id, "Town", chart.id, "series_1")
    window._after_edit()
    before = state(window)

    def rename(dialog):
        table = dialog.findChild(QTableWidget)
        table.item(0, 0).setText("City")

    edit(window, "Weir", rename)
    assert boxes.shown == [] and element(window, "X").formula == "Weir.City * 2"
    assert list(weir.output_ports) == ["City", "Farm", "remainder"] and len(graph.connections) == 2
    assert_in_step(window)

    def remove(dialog):
        dialog.findChild(QTableWidget).setCurrentCell(0, 0)
        next(b for b in dialog.findChildren(QPushButton) if "Remove row" in b.text()).click()

    boxes.replies = [OK]
    edit(window, "Weir", remove)
    (title, text), = boxes.shown
    assert title == "Links removed"
    assert {"Weir.City → Chart", "Weir.City → X"} <= set(text.splitlines())
    assert_in_step(window)
    undo(window, qtbot)
    undo(window, qtbot)
    assert state(window) == before
    assert_in_step(window)


def remove_row(qtbot, dialog, row):
    dialog.findChild(QTableWidget).setCurrentCell(row, 0)
    qtbot.mouseClick(button(dialog, "Remove row"), LEFT)


def add_row(qtbot, dialog, *texts):
    qtbot.mouseClick(button(dialog, "Add row"), LEFT)
    type_over(qtbot, dialog, dialog.findChild(QTableWidget).rowCount() - 1, *texts)


def type_over(qtbot, dialog, row, *texts):
    """Type in the cells of a row with the keyboard, from the left."""
    table = dialog.findChild(QTableWidget)
    for column, text in enumerate(texts):
        cell = open_cell(qtbot, table, row, column)
        type_into(qtbot, cell, text)
        qtbot.keyClick(cell, Qt.Key.Key_Return)
        # Qt puts the text into the table a moment after the key
        qtbot.waitUntil(lambda: table.item(row, column).text() == text and table.hasFocus())
        assert dialog.isVisible()


def lake_for_town(qtbot, dialog):
    remove_row(qtbot, dialog, 0)
    add_row(qtbot, dialog, "Lake", "40")


def farm_is_called_town(qtbot, dialog):
    remove_row(qtbot, dialog, 0)
    type_over(qtbot, dialog, 0, "Town")


def typed_over(qtbot, dialog):
    type_over(qtbot, dialog, 0, "Lake", "30")
    type_over(qtbot, dialog, 1, "Town")


def names_swapped(qtbot, dialog):
    type_over(qtbot, dialog, 2, "Other")        # or two rows would have one name
    type_over(qtbot, dialog, 1, "Mill")
    type_over(qtbot, dialog, 2, "Farm")


def another_town(qtbot, dialog):
    remove_row(qtbot, dialog, 0)
    add_row(qtbot, dialog, "Town", "40")


def last_row_again(qtbot, dialog):
    remove_row(qtbot, dialog, 2)
    add_row(qtbot, dialog, "Mill", "40")


def there_and_back(qtbot, dialog):
    type_over(qtbot, dialog, 0, "Lake", "7")
    add_row(qtbot, dialog, "Mill_2", "5")
    remove_row(qtbot, dialog, 3)
    type_over(qtbot, dialog, 0, "Town", "40")


TOWN_IS_GONE = ["Weir.Town → Chart", "Weir.Town → X"]


@pytest.mark.parametrize("change, table, formulas, series, removed", [
    (lake_for_town, [["Farm", 40], ["Mill", 40], ["Lake", 40]],
     ["Weir.Town", "Weir.Farm - Weir.Mill"], ["Farm", "Mill"], TOWN_IS_GONE),
    (farm_is_called_town, [["Town", 40], ["Mill", 40]],
     ["Weir.Town", "Weir.Town - Weir.Mill"], ["Town", "Mill"], TOWN_IS_GONE),
    (typed_over, [["Lake", 30], ["Town", 40], ["Mill", 40]],
     ["Weir", "Weir.Town - Weir.Mill"], ["Lake", "Town", "Mill"], []),
    (names_swapped, [["Town", 40], ["Mill", 40], ["Farm", 40]],
     ["Weir", "Weir.Mill - Weir.Farm"], ["Town", "Mill", "Farm"], []),
    (another_town, [["Farm", 40], ["Mill", 40], ["Town", 40]],
     ["Weir.Town", "Weir.Farm - Weir.Mill"], ["Farm", "Mill"], TOWN_IS_GONE),
    (last_row_again, [["Town", 40], ["Farm", 40], ["Mill", 40]],
     ["Weir", "Weir.Farm - Weir.Mill"], ["Town", "Farm"], ["Weir.Mill → Chart", "Weir.Mill → Y"]),
    (there_and_back, [["Town", 40], ["Farm", 40], ["Mill", 40]],
     ["Weir", "Weir.Farm - Weir.Mill"], ["Town", "Farm", "Mill"], []),
])
def test_outlets_are_told_apart_by_their_rows(
        window, qtbot, boxes, change, table, formulas, series, removed):
    """Three outlets of 40 each. X reads the first by the name of the Splitter, Y the others."""
    weir = Splitter("Weir", mode="amount", outlets=[["Town", 40], ["Farm", 40], ["Mill", 40]])
    feed, chart = Constant("Feed", 100.0), TimeHistoryResult("Chart")
    x, y = Expression("X", "Weir"), Expression("Y", "Weir.Farm - Weir.Mill")
    for n, new in enumerate((feed, weir, chart, x, y)):
        new.position = (260 * n, 0)
        editing.add(window._graph, new)
    editing.link(window._graph, feed.id, "value", weir.id, "inflow")
    for n, output in enumerate(("Town", "Farm", "Mill"), 1):
        editing.link(window._graph, weir.id, output, chart.id, f"series_{n}")
    window._after_edit()
    before = state(window)

    boxes.replies = [OK] * bool(removed)
    edit(window, "Weir", lambda dialog: change(qtbot, dialog))
    assert element(window, "Weir").outlets == table
    assert [element(window, name).formula for name in ("X", "Y")] == formulas
    assert sources(window, "Chart") == {
        f"series_{n}": f"Weir.{output}" for n, output in enumerate(series, 1)}
    # What is still linked in a formula is what it names
    linked = {**sources(window, "X"), **sources(window, "Y")}
    assert all(name in (source, "Weir") for name, source in linked.items())
    lost = {text.partition(" → ")[0] for text in removed}
    assert (sources(window, "X") == {}) == ("Weir.Town" in lost)
    assert len(sources(window, "Y")) == 2 - ("Weir.Mill" in lost)
    assert [title for title, _ in boxes.shown] == ["Links removed"] * bool(removed)
    if removed:
        assert sorted(boxes.shown[0][1].splitlines()[1:-1]) == removed
    assert_in_step(window)

    if change is not there_and_back:
        assert state(window) != before
        undo(window, qtbot)             # one step for all of it
    assert state(window) == before
    assert sources(window, "X") == {"Weir": "Weir.Town"} and len(sources(window, "Chart")) == 3
    assert_in_step(window)


def test_an_outlet_renamed_after_a_run(window, qtbot):
    """The results stay as they were, and are marked as out of date."""
    graph = window._graph
    feed, weir = Constant("Feed", 10.0), Splitter("Weir", outlets=[["Town", 0.2]])
    chart = TimeHistoryResult("Chart")
    for new in (feed, weir, chart):
        editing.add(graph, new)
    editing.link(graph, feed.id, "value", weir.id, "inflow")
    editing.link(graph, weir.id, "Town", chart.id, "series_1")
    window._after_edit()
    press(window, qtbot, Qt.Key.Key_F5)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "current"

    edit(window, "Weir", lambda dialog: dialog.findChild(QTableWidget).item(0, 0).setText("City"))
    assert results(window) == "out of date"
    window._on_element_double_clicked(chart.id)
    assert_in_step(window)
    press(window, qtbot, Qt.Key.Key_F5)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert results(window) == "current"
    assert list(window._results_store.get_series(weir.id, "City"))[:2] == [2.0, 2.0]


def test_links_to_a_sum_in_the_window(window, qtbot):
    graph, total = window._graph, Sum("Total")
    total.position = (300, 0)
    editing.add(graph, total)
    for n in range(3):
        feed = Constant(f"C{n}", 1.0)
        feed.position = (0, 150 * n)
        editing.add(graph, feed)
    window._after_edit()
    for n in range(3):
        window._on_connection_requested(element(window, f"C{n}").id, "value", total.id, f"in_{n + 1}")
        assert_in_step(window)
    assert list(total.input_ports) == ["in_1", "in_2", "in_3", "in_4"]
    item(window, "C0").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert list(total.input_ports) == ["in_1", "in_2", "in_3"] and len(graph.connections) == 2
    assert_in_step(window)
    undo(window, qtbot)
    assert len(window._graph.connections) == 3
    assert_in_step(window)


# ── The dialog ────────────────────────────────────────────────────────────────

def reason(dialog):
    """The whole message next to OK; its tooltip has it if there is no room."""
    return dialog._reason.toolTip() or " ".join(dialog._reason.text().split())


def type_into(qtbot, box, text):
    """Replace the text of a box with the keyboard."""
    box.selectAll()
    qtbot.keyClicks(box, text)


@pytest.fixture
def dialog_of(qtbot, monkeypatch):
    """Make the dialog of an element, which is in a model with the other elements."""
    for of_tests in (Sample, Reach, Weather):
        monkeypatch.setitem(catalogue._BY_TYPE, of_tests.__name__, catalogue.entry("Lag"))

    made = []

    def make(of, *others, kind=FieldDialog):
        graph = ModelGraph()
        for one in (*others, of):
            graph.add_element(one)
        dialog = kind(of, graph)
        made.append(dialog)     # or it is gone when a test only holds its form
        qtbot.addWidget(dialog)
        dialog.show()
        return dialog
    return make


def test_name_and_description(dialog_of, qtbot):
    lag, formula = Lag("L", description="Old"), Expression("X", formula="L * 2")
    dialog = dialog_of(lag, Constant("Rain"), formula)
    for name, problem in [("rain", "Name 'rain' is already used by another element"),
                          ("", "Name is required")]:
        dialog._name_field.setText(name)
        assert reason(dialog) == problem and not dialog._ok_btn.isEnabled()
    dialog._name_field.setText(" Late ")
    dialog._desc_field.setText(" New ")
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert (lag.name, lag.description, formula.formula) == ("Late", "New", "Late * 2")


def test_the_first_problem_is_shown(dialog_of):
    """The name comes first, then the fields from top to bottom."""
    dialog = dialog_of(Sample("S"))
    dialog._form._editors["share"].setValue(0.7)
    dialog._form._editors["count"].setValue(0)
    dialog._name_field.setText("2nd")
    assert reason(dialog).startswith("Name must start with a letter")
    dialog._name_field.setText("S")
    assert reason(dialog) == "Share must be from 0 to 0.5"
    dialog._form._editors["share"].setValue(0.1)
    assert reason(dialog) == "Count must be from 1 to 50"
    dialog._form._editors["count"].setValue(1)
    assert reason(dialog) == "" and dialog._ok_btn.isEnabled()


@pytest.mark.parametrize("make", [
    lambda: (FieldDialog, Lag("L", days=2)), lambda: (ConstantDialog, Constant("C", 2.0)),
], ids=["fields", "constant"])
def test_enter_is_ok(dialog_of, qtbot, make):
    """Not the × in the corner, which would throw away what was typed."""
    kind, of = make()
    dialog = dialog_of(of, kind=kind)
    box = dialog._form._editors["days"] if kind is FieldDialog else dialog._value_spin
    type_into(qtbot, box, "5")
    qtbot.keyClick(box, Qt.Key.Key_Return)
    assert not dialog.isVisible() and dialog.result() == dialog.DialogCode.Accepted
    assert (of.days if kind is FieldDialog else of.value) == 5


@pytest.mark.parametrize("make", [
    lambda: (FieldDialog, Sample("S")),
    lambda: (ReservoirDialog, Reservoir("S", bathymetry=[[0, 0, 1], [1, 5, 2]])),
], ids=["fields", "reservoir"])
def test_enter_in_a_cell_only_ends_the_cell(dialog_of, qtbot, make):
    kind, of = make()
    dialog = dialog_of(of, kind=kind)
    table = dialog.findChild(QTableWidget)
    dialog.activateWindow()
    table.setFocus()
    qtbot.waitUntil(table.hasFocus)
    table.setCurrentCell(0, 0)
    qtbot.keyClick(table, Qt.Key.Key_F2)
    editor = QApplication.focusWidget()
    type_into(qtbot, editor, "7")
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: table.item(0, 0).text() == "7")
    assert editor is not table and dialog.isVisible()


def open_cell(qtbot, table, row, column):
    """Open a cell with the keyboard. Returns what it is edited with."""
    table.window().activateWindow()
    table.setFocus()
    qtbot.waitUntil(table.hasFocus)
    table.setCurrentCell(row, column)
    qtbot.keyClick(table, Qt.Key.Key_F2)
    editor = QApplication.focusWidget()
    assert editor is not table and table.isAncestorOf(editor)
    return editor


def test_a_cell_counts_while_it_is_typed(dialog_of, qtbot):
    """Or OK would stay off after the only bad cell was corrected."""
    sample = Sample("S", users=[["Town", 1, -1]])
    dialog = dialog_of(sample)
    assert reason(dialog) == "Users, row 1: Demand must be 0 or more"
    editor = open_cell(qtbot, dialog.findChild(QTableWidget), 0, 2)
    type_into(qtbot, editor, "24")
    editor.setCursorPosition(1)
    qtbot.keyClicks(editor, "53")
    assert editor.text() == "2534" and editor.isVisible()
    assert reason(dialog) == "" and dialog._ok_btn.isEnabled()
    qtbot.keyClicks(editor, "x")
    assert reason(dialog) == "Users, row 1: Demand must be a number" and not dialog._ok_btn.isEnabled()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert not dialog.isVisible() and sample.users == [["Town", 1, 2534]]


@pytest.mark.parametrize("value", [1 / 3, None, "x"])
def test_escape_gives_a_cell_its_old_value_back(dialog_of, qtbot, value):
    form = dialog_of(Sample("S", users=[["Town", 1, value]]))._form
    before, table = repr(form.values()), form._editors["users"].findChild(QTableWidget)
    shown = cells(form._editors["users"])
    editor = open_cell(qtbot, table, 0, 2)
    type_into(qtbot, editor, "7")
    assert form.values()["users"] == [["Town", 1, 7]]
    qtbot.keyClick(editor, Qt.Key.Key_Escape)
    assert repr(form.values()) == before and cells(form._editors["users"]) == shown

    editor = open_cell(qtbot, table, 0, 0)      # and the next cell has its own old value
    type_into(qtbot, editor, "Farm")
    table.setCurrentCell(0, 1)
    assert form.values()["users"] == [["Farm", 1, value]]


def test_headings_follow_the_method(qtbot):
    """The numbers of a Splitter are shares or amounts."""
    form = FieldForm(Splitter("Weir", outlets=[["Town", -1]]))
    qtbot.addWidget(form)
    table, method = form.findChild(QTableWidget), form._editors["mode"]

    def heading():
        shown = table.horizontalHeaderItem(1)
        return shown.text(), shown.toolTip()

    assert heading() == ("Share", "Share")
    assert form.problem() == "Outlets, row 1: Share must be 0 or more"
    method.setCurrentIndex(1)
    assert heading() == ("Amount", "Amount")
    assert form.problem() == "Outlets, row 1: Amount must be 0 or more"
    assert table.item(0, 0).text() == "Town" and table.item(0, 1).text() == "-1"
    method.setCurrentIndex(0)
    assert heading() == ("Share", "Share")
    assert form.values()["outlets"] == [["Town", -1]]


def test_a_choice_in_a_cell_counts_at_once(qtbot):
    class Sides(Reach):
        FIELDS = (Field("sides", "Sides", "table", (("up",),), columns=(
            Field("side", "Side", "choice", options=(("left", "Left"), ("right", "Right"))),)),)

    form = FieldForm(Sides("S"))
    qtbot.addWidget(form)
    form.show()
    assert form.problem() == "Sides, row 1: Side must be one of: Left, Right"
    box = open_cell(qtbot, form.findChild(QTableWidget), 0, 0)
    qtbot.keyClick(box, Qt.Key.Key_Down)
    assert box.isVisible() and form.problem() == "" and form.values()["sides"] == [["right"]]
    qtbot.keyClick(box, Qt.Key.Key_Escape)
    assert form.values()["sides"] == [["up"]]


def test_a_row_can_be_added_while_a_cell_is_open(dialog_of, qtbot):
    form = dialog_of(Sample("S"))._form
    users = form._editors["users"]
    type_into(qtbot, open_cell(qtbot, users.findChild(QTableWidget), 0, 0), "Farm")
    button(users, "Add row").click()            # does not take the keyboard from the cell
    assert form.values()["users"] == [["Farm", 1, 40], ["", 1, 0]]
    assert cells(users) == [["Farm", "1", "40"], ["", "1", "0"]]


@pytest.mark.parametrize("text", ["", "-"])
def test_an_empty_number_box_is_a_problem(dialog_of, qtbot, text):
    """The old number does not come back unasked, and is not kept without a word."""
    lag = Lag("L", days=5)
    dialog = dialog_of(lag)
    form, box = dialog._form, dialog._form._editors["days"]
    box.selectAll()
    qtbot.keyClick(box, Qt.Key.Key_Delete)
    qtbot.keyClicks(box, text)
    for leave in [lambda *_: None, *WITHOUT_A_CHANGE.values()]:
        leave(qtbot, box)
        assert box.text() in ("", text)
        assert reason(dialog) == "Delay (days) needs a number" and not dialog._ok_btn.isEnabled()
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert dialog.isVisible() and lag.days == 5
    type_into(qtbot, box, "5")                  # the number that was there before
    assert reason(dialog) == "" and form.values()["days"] == 5
    type_into(qtbot, box, "6")
    qtbot.keyClick(box, Qt.Key.Key_Return)
    assert not dialog.isVisible() and lag.days == 6


def test_the_arrows_fill_an_empty_number_box(dialog_of, qtbot):
    form = dialog_of(Sample("S", count=5))._form
    box = form._editors["count"]
    box.selectAll()
    qtbot.keyClick(box, Qt.Key.Key_Delete)
    assert form.problem() == "Count needs a number"
    for _ in range(2):
        qtbot.keyClick(box, Qt.Key.Key_Up)
    assert form.problem() == "" and box.text() == str(form.values()["count"]) != ""


# ── What the user leaves alone ────────────────────────────────────────────────

def everything(of):
    """An element to the last digit and kind of number."""
    return repr(of.to_dict())


def number_boxes(parent):
    return [box for box in parent.findChildren(NumberBox) if box.isEnabled() and box.isVisible()]


WITH_LONG_NUMBERS = pytest.mark.parametrize("of", [
    Lag("L", days=1 / 3, starting_value=1.23456789e-13, units="  m3 ", description=" as typed "),
    RunningTotal("T", starting_value=123456789012345.678),
    Lag("L", days=7e22, starting_value=-1e300),
    Sample("S", share=0.1 + 0.2, limit=1e15 + 0.3, users=[["Zone 1.0", 3, 1 / 3], ["", 1, 1e-20]],
           rule="1 +  2", repeats=True, mode="changing"),
], ids=lambda of: type(of).__name__)


@WITH_LONG_NUMBERS
def test_ok_without_a_change(dialog_of, qtbot, of):
    of = copy.deepcopy(of)
    before, dialog = everything(of), dialog_of(of)
    assert dialog._ok_btn.isEnabled()
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert not dialog.isVisible() and everything(of) == before


@pytest.mark.parametrize("key", ["Return", "Enter"])
@WITH_LONG_NUMBERS
def test_enter_without_a_change(dialog_of, qtbot, of, key):
    """Enter is OK, in whichever box it is pressed."""
    before = everything(of)
    for number in range(len(number_boxes(dialog_of(copy.deepcopy(of))))):
        unchanged = copy.deepcopy(of)
        dialog = dialog_of(unchanged)
        WITHOUT_A_CHANGE[key](qtbot, number_boxes(dialog)[number])
        assert dialog.result() == dialog.DialogCode.Accepted
        assert everything(unchanged) == before


def test_ok_without_a_change_is_no_step(window, qtbot):
    editing.add(window._graph, Lag("L", days=1 / 3))
    window._after_edit()
    before = state(window)
    edit(window, "L", lambda dialog: None)
    assert state(window) == before
    in_dialog(lambda: window._open_property_dialog(element(window, "L")),
              lambda dialog: qtbot.keyClick(dialog._form._editors["days"], Qt.Key.Key_Return))
    assert state(window) == before
    undo(window, qtbot)
    assert window._graph.element_count == 0


@pytest.mark.parametrize("value", [*EMPTY_CELLS, *ODD_VALUES], ids=lambda value: repr(value)[:20])
def test_wrong_values_in_fields_that_do_not_apply(dialog_of, qtbot, value):
    """They come from a file, stay as they are, and are named once their field applies."""
    reach = Reach("R", **{key: value for key in Reach.CONDITIONAL})
    before, dialog = everything(reach), dialog_of(reach)
    form = dialog._form
    assert dialog._ok_btn.isEnabled() and repr(form.values()) == repr(reach.parameters())

    form._editors["method"].setCurrentIndex(1)
    wrong = [field for field in Reach.FIELDS if field.when and field.problem(value)]
    assert form.problem() == wrong[0].problem(value) == reason(dialog)
    assert not dialog._ok_btn.isEnabled()
    form._editors["method"].setCurrentIndex(0)
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert not dialog.isVisible() and everything(reach) == before


def test_wrong_values_can_be_put_right(dialog_of, qtbot):
    reach = Reach("R", method="table", shares="x", count=2.5, weight=None, note=5,
                  steady=1, rule="", side="up")
    form = dialog_of(reach)._form
    table = form._editors["shares"]
    for key in ("count", "weight", "note", "rule"):
        assert form._editors[key].text() == ""
    problems = [form.problem()]
    for put_right in (
        lambda: qtbot.mouseClick(button(table, "Add row"), LEFT),
        lambda: qtbot.keyClicks(form._editors["count"], "0"),
        lambda: qtbot.keyClicks(form._editors["weight"], "0"),
        lambda: qtbot.keyClicks(form._editors["note"], "n"),
        lambda: form._editors["steady"].click(),
        lambda: qtbot.keyClicks(form._editors["rule"], "t"),
        lambda: form._editors["side"].setCurrentIndex(0),
    ):
        put_right()
        problems.append(form.problem())
    assert problems == [
        "Shares must be a table", "Count must be a whole number", "Weight must be a number",
        "Note must be text", "Steady must be yes or no", "Rule: Formula is empty",
        "Side must be one of: Left", ""]
    assert form.values() == dict(method="table", shares=[[1]], count=0, weight=0, note="n",
                                 steady=True, rule="t", side="left")


def test_the_wheel_changes_only_a_box_that_was_clicked(look, dialog_of, qtbot):
    """Scrolling through the form passes over the boxes."""
    dialog = dialog_of(Sample("S"))
    form, before = dialog._form, dialog._form.values()

    def turn(widget):
        middle = QPointF(widget.rect().center())
        QApplication.sendEvent(widget, QWheelEvent(
            middle, QPointF(widget.mapToGlobal(middle)), QPoint(0, 0), QPoint(0, -120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))

    for key in ("share", "count", "mode"):
        turn(form._editors[key])
    assert form.values() == before
    dialog.activateWindow()
    form._editors["count"].setFocus()
    qtbot.waitUntil(form._editors["count"].hasFocus)
    turn(form._editors["count"])
    assert form.values() == before | {"count": 1}


# ── The form ──────────────────────────────────────────────────────────────────

def button(parent, text):
    return next(b for b in parent.findChildren(QPushButton) if text in b.text())


def cells(editor):
    table = editor.findChild(QTableWidget)
    return [[table.item(r, c).text() for c in range(table.columnCount())]
            for r in range(table.rowCount())]


def set_cell(editor, row, column, text):
    editor.findChild(QTableWidget).item(row, column).setText(text)


@pytest.fixture
def form(qtbot):
    """The form of a Sample, which has a field of every kind, and how often it changed."""
    form = FieldForm(Sample("S"))
    form.times = 0

    def count():
        form.times += 1

    form.changed.connect(count)
    qtbot.addWidget(form)
    form.show()
    return form


def test_every_kind_can_be_changed(form, qtbot):
    editors, before = form._editors, form._element.parameters()
    assert form.values() == before and form.problem() == "" and form.times == 0
    editors["share"].setValue(0.25)
    editors["count"].setValue(7)
    type_into(qtbot, editors["units"], "ML")
    editors["mode"].setCurrentText("By month")
    editors["repeats"].click()
    type_into(qtbot, editors["rule"], "t*2")
    set_cell(editors["users"], 0, 1, "3")
    set_cell(editors["seasons"], 1, 0, "0.5")
    assert form.times == 2 + 2 + 1 + 1 + 3 + 1 + 1
    expected = dict(share=0.25, limit=None, count=7, units="ML", mode="changing", repeats=True,
                    rule="t*2", users=[["Town", 3, 40]], seasons=[[1.0], [0.5]])
    assert repr(form.values()) == repr(expected) and form.problem() == ""
    assert form._element.parameters() == before     # OK or the panel changes it, not the form


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
@pytest.mark.parametrize("of", [
    Sample("S", share=1 / 3, limit=1 + 1e-13, count=3),
    Reach("R", method="table", count=2.5, weight="x"),      # their boxes are empty
], ids=["numbers", "no numbers"])
def test_the_form_tells_only_of_changes(qtbot, of, key):
    """The details panel applies the values whenever the form tells of a change."""
    form, times = FieldForm(of), []
    form.changed.connect(lambda: times.append(1))
    qtbot.addWidget(form)
    form.show()
    boxes, before = number_boxes(form), repr(of.parameters())
    shown = [box.text() for box in boxes]
    assert len(boxes) >= 2
    for box in boxes:
        WITHOUT_A_CHANGE[key](qtbot, box)
    assert times == [] and repr(form.values()) == before
    assert [box.text() for box in boxes] == shown

    type_into(qtbot, form._editors["count"], "7")
    after_typing = list(times)
    assert after_typing and form.values()["count"] == 7
    WITHOUT_A_CHANGE[key](qtbot, form._editors["count"])
    assert times == after_typing and form.values()["count"] == 7


def test_an_optional_number(form, qtbot):
    limit = form._editors["limit"]
    box, no_limit = limit.findChild(QWidget, "box"), limit.findChild(QCheckBox)
    assert no_limit.text() == "No limit" and no_limit.isChecked() and not box.isEnabled()
    qtbot.mouseClick(no_limit, LEFT)
    assert box.isEnabled() and form.values()["limit"] == 1      # the lowest that is allowed
    type_into(qtbot, box, "0.5")
    assert form.problem() == "Limit must be 1 or more"
    type_into(qtbot, box, "8")
    qtbot.mouseClick(no_limit, LEFT)
    assert form.values()["limit"] is None and form.problem() == ""
    qtbot.mouseClick(no_limit, LEFT)
    assert form.values()["limit"] == 8


def test_an_optional_number_keeps_its_digits(qtbot):
    form = FieldForm(Sample("S", limit=1 + 1e-13))
    qtbot.addWidget(form)
    no_limit = form._editors["limit"].findChild(QCheckBox)
    assert not no_limit.isChecked()
    no_limit.click()
    no_limit.click()
    assert form.values()["limit"] == 1 + 1e-13


@pytest.mark.parametrize("limit", ["x", 5])
def test_an_optional_number_that_is_empty(qtbot, limit):
    """Only what the box shows is stored."""
    form = FieldForm(Sample("S", limit=limit))
    qtbot.addWidget(form)
    form.show()
    editor = form._editors["limit"]
    box, no_limit = editor.findChild(QWidget, "box"), editor.findChild(QCheckBox)
    if limit == 5:
        box.selectAll()
        qtbot.keyClick(box, Qt.Key.Key_Delete)
        assert form.problem() == "Limit needs a number"
    assert box.text() == ""
    no_limit.click()
    assert form.values()["limit"] is None and form.problem() == ""
    no_limit.click()
    assert box.text() == "" and form.problem() == "Limit needs a number"
    qtbot.keyClicks(box, "3")
    assert form.values()["limit"] == 3 and form.problem() == ""


@pytest.mark.parametrize("value, first", [(None, "Left"), ("right", "Right"), ("up", "")])
def test_an_optional_choice(qtbot, value, first):
    class Optional(Sample):
        FIELDS = (*Sample.FIELDS, Field("side", "Side", "choice", optional=True, options=(
            ("left", "Left"), ("right", "Right"))))

    form = FieldForm(Optional("S", side=value))
    qtbot.addWidget(form)
    editor = form._editors["side"]
    box, no_limit = editor.findChild(QWidget, "box"), editor.findChild(QCheckBox)
    if value is not None:
        no_limit.click()
    assert form.values()["side"] is None and not box.isEnabled() and form.problem() == ""
    no_limit.click()
    assert box.isEnabled() and box.currentText() == first
    assert form.problem() == ("" if first else "Side must be one of: Left, Right")
    box.setCurrentText("Right")
    assert form.values()["side"] == "right" and form.problem() == ""


@pytest.mark.parametrize("number, text", [
    (2, "2"), (2.5, "2.5"), (0.1 + 0.2, "0.3"), (0, "0"), (-1200.0, "-1200"), (5e20, "5" + "0" * 20),
])
def test_numbers_without_needless_zeros(qtbot, number, text):
    form = FieldForm(Lag("L", starting_value=number))
    qtbot.addWidget(form)
    assert form._editors["starting_value"].text() == text


def test_no_units(form, qtbot):
    """As in the other dialogs, no units is a dash."""
    form._editors["units"].clear()
    assert form.values()["units"] == "-"
    type_into(qtbot, form._editors["units"], " mm ")
    assert form.values()["units"] == "mm"


def test_only_fields_that_apply_are_shown(form):
    seasons = form._editors["seasons"]
    assert not seasons.isVisible()
    assert "Seasons" not in [label.text() for label in form.findChildren(QLabel) if label.isVisible()]
    form._editors["mode"].setCurrentIndex(1)
    assert seasons.isVisible() and cells(seasons) == [["1"], ["2"]]
    form._editors["mode"].setCurrentIndex(0)
    assert not seasons.isVisible()


def test_help_is_shown(qtbot):
    form = FieldForm(Lag("L"))
    qtbot.addWidget(form)
    shown = [label.text() for label in form.findChildren(QLabel)]
    for field in Lag.FIELDS:
        assert field.label in shown and (not field.help or field.help in shown)


# ── Tables ────────────────────────────────────────────────────────────────────

def test_rows_of_a_table(form, qtbot):
    users = form._editors["users"]
    add, remove = button(users, "Add row"), button(users, "Remove row")
    assert cells(users) == [["Town", "1", "40"]] and not remove.isEnabled()
    qtbot.mouseClick(add, LEFT)
    assert form.values()["users"] == [["Town", 1, 40], ["", 1, 0]]      # with the defaults
    set_cell(users, 1, 0, " Farm ")
    set_cell(users, 1, 2, "2.5")
    assert form.values()["users"] == [["Town", 1, 40], ["Farm", 1, 2.5]] and form.problem() == ""
    users.findChild(QTableWidget).setCurrentCell(0, 2)
    qtbot.mouseClick(remove, LEFT)
    assert cells(users) == [["Farm", "1", "2.5"]] and form.values()["users"] == [["Farm", 1, 2.5]]
    qtbot.mouseClick(remove, LEFT)
    assert form.values()["users"] == [] and not remove.isEnabled()
    qtbot.mouseClick(add, LEFT)
    assert cells(users) == [["", "1", "0"]]


@pytest.fixture
def import_text(tmp_path, boxes, qtbot):
    """Click "Import" below a table, and return the boxes after that for the file."""
    def run(editor, text, *replies):
        path = tmp_path / "data.csv"
        path.write_text(text, encoding="utf-8")
        boxes.shown.clear()
        boxes.replies = [path, *replies]
        qtbot.mouseClick(button(editor, "Import"), LEFT)
        assert boxes.replies == []
        return boxes.shown[1:]
    return run


def test_a_table_from_a_file(qtbot, import_text):
    """In place of the rows that were there, as in the curve of a Reservoir."""
    form = FieldForm(LookupTable("Curve", points=[[7, 7], [8, 8]]))
    qtbot.addWidget(form)
    form.show()
    points = form._editors["points"]
    assert import_text(points, "Stage,Flow\n0,0\n1.5,20\n\n3,80\n") == []
    assert form.values()["points"] == [[0, 0], [1.5, 20], [3, 80]] and form.problem() == ""
    assert cells(points) == [["0", "0"], ["1.5", "20"], ["3", "80"]]

    assert import_text(points, "4,5\n6,?\n", OK) == [
        ("Rows Left Out", "1 row was left out, because a number in it is missing or cannot be read.")]
    assert form.values()["points"] == [[4, 5]]
    (title, _), = import_text(points, "a,b\nc,d\n", OK)
    assert title == "Import Error" and form.values()["points"] == [[4, 5]]


def test_a_table_with_one_column_from_a_file(qtbot, import_text):
    form = FieldForm(Routing("Reach", method="unit_hydrograph"))
    qtbot.addWidget(form)
    form.show()
    assert import_text(form._editors["shares"], "Share\n1\n3\n1\n") == []
    assert form.values()["shares"] == [[1], [3], [1]] and form.problem() == ""


def test_only_tables_of_numbers_come_from_a_file(form):
    """Not one with names or choices, nor one with fixed rows."""
    for editor in (form._editors["users"], FieldForm(Weather("W"))._editors["months"]):
        assert not [b for b in editor.findChildren(QPushButton) if "Import" in b.text()]


def test_the_form_says_which_row_was_which(qtbot):
    """A form that stays open starts anew after every edit that was applied."""
    graph, weir, x = ModelGraph(), Splitter("Weir"), Expression("X", "Weir.Farm")
    weir.set_parameters({"outlets": [["Town", 0.1], ["Farm", 0.1], ["Mill", 0.1]]})
    for new in (weir, x):
        editing.add(graph, new)
    form = outlets = None

    def open_form():
        nonlocal form, outlets
        form = FieldForm(weir)
        qtbot.addWidget(form)
        outlets = form._editors["outlets"]

    def apply():
        removed = editing.set_parameters(graph, weir.id, form.values(), form.outlet_rows())
        open_form()
        return removed

    def remove(row):
        outlets.findChild(QTableWidget).setCurrentCell(row, 0)
        qtbot.mouseClick(button(outlets, "Remove row"), LEFT)

    open_form()
    assert form.outlet_rows() == [0, 1, 2]
    remove(0)
    qtbot.mouseClick(button(outlets, "Add row"), LEFT)
    assert form.outlet_rows() == [1, 2, None]
    set_cell(outlets, 2, 0, "Town")
    set_cell(outlets, 0, 0, "Lake")
    assert form.outlet_rows() == [1, 2, None]
    assert apply() == [] and x.formula == "Weir.Lake"
    assert form.outlet_rows() == [0, 1, 2]

    set_cell(outlets, 0, 0, "Farm")             # its first name again
    assert apply() == [] and x.formula == "Weir.Farm"
    remove(1)
    assert form.outlet_rows() == [0, 2] and apply() == []
    remove(0)
    set_cell(outlets, 0, 0, "Farm")
    assert apply() == ["Weir.Farm → X"] and form.values()["outlets"] == [["Farm", 0]]


def test_a_form_without_outlets_has_no_rows_to_tell(qtbot, form):
    assert form.outlet_rows() is None
    assert form.values() == Sample("S").parameters()


def test_the_rows_of_a_damaged_table_of_outlets(qtbot):
    form = FieldForm(Splitter("Weir", outlets=[["Town"], "abc", [None, 1]]))
    qtbot.addWidget(form)
    assert form.outlet_rows() == [0, 1, 2]
    for damaged in (None, "abc", 5):
        form = FieldForm(Splitter("Weir", outlets=damaged))
        qtbot.addWidget(form)
        assert form.outlet_rows() == []


@pytest.mark.parametrize("column, text, problem", [
    (2, "12,5", "Users, row 2: Demand must be a number"),
    (2, "", "Users, row 2: Demand needs a number"),
    (1, "", "Users, row 2: Priority needs a number"),
    (2, "nan", "Users, row 2: Demand must be a number"),
    (2, "-1", "Users, row 2: Demand must be 0 or more"),
    (1, "1.5", "Users, row 2: Priority must be a whole number"),
    (1, "one", "Users, row 2: Priority must be a whole number"),
])
def test_a_cell_that_cannot_be_read(form, qtbot, column, text, problem):
    """It is named with the row that the user sees, and stays until it is put right."""
    users = form._editors["users"]
    qtbot.mouseClick(button(users, "Add row"), LEFT)
    set_cell(users, 1, column, text)
    assert form.problem() == problem
    qtbot.mouseClick(button(users, "Add row"), LEFT)
    assert form.problem() == problem and cells(users)[1][column] == text
    set_cell(users, 1, column, "2")
    assert form.problem() == "" and form.values()["users"][1][column] == 2


def test_an_empty_row_is_not_lost(form, qtbot):
    """If it were left out, the numbers of the rows below it would not be those in the messages."""
    users = form._editors["users"]
    for _ in range(2):
        qtbot.mouseClick(button(users, "Add row"), LEFT)
    for column in range(3):
        set_cell(users, 1, column, "")
    set_cell(users, 2, 2, "x")
    assert form.problem() == "Users, row 2: Priority needs a number"
    users.findChild(QTableWidget).setCurrentCell(1, 0)
    qtbot.mouseClick(button(users, "Remove row"), LEFT)
    assert form.problem() == "Users, row 2: Demand must be a number"


def test_fixed_rows(form):
    form._editors["mode"].setCurrentIndex(1)
    seasons = form._editors["seasons"]
    table = seasons.findChild(QTableWidget)
    assert [table.verticalHeaderItem(r).text() for r in range(2)] == ["Summer", "Winter"]
    assert not seasons.findChildren(QPushButton)
    set_cell(seasons, 0, 0, "x")
    assert form.problem() == "Seasons, Summer: Factor must be a number"


def test_damaged_tables(qtbot):
    """What can be read is shown, and the rest is empty and has to be filled in."""
    form = FieldForm(Sample("S", mode="changing", seasons=[[0.5, 9]], users=[["Town"], "abc", [None, 1, "z"]]))
    qtbot.addWidget(form)
    users, seasons = form._editors["users"], form._editors["seasons"]
    assert cells(users) == [["Town", "", ""], ["", "", ""], ["", "1", "z"]]
    assert cells(seasons) == [["0.5"], [""]]
    assert form.problem() == "Users, row 1 must have 3 values"
    set_cell(users, 0, 1, "2")
    assert form.problem() == "Users, row 1: Demand must be a number"
    set_cell(users, 0, 2, "3")
    assert form.problem() == "Users, row 2: Name must be text"
    set_cell(seasons, 1, 0, "4")
    assert form.values()["seasons"] == [[0.5], [4]]


def test_a_cell_is_edited_in_all_of_its_room(look, form):
    table = form._editors["users"].findChild(QTableWidget)
    cell = table.item(0, 0)
    table.editItem(cell)
    editor = table.viewport().findChild(QLineEdit)
    assert editor.geometry() == table.visualItemRect(cell)


def test_a_table_is_as_high_as_its_rows(real_font, form, qtbot):
    """The twelve months of a year are seen at once, and only a longer table scrolls."""
    users = form._editors["users"]
    table = users.findChild(QTableWidget)

    def empty_room():
        return table.viewport().height() - table.rowHeight(0) * table.rowCount()

    assert table.horizontalHeader().height() == table.rowHeight(0)      # its headings are short
    for _ in range(11):
        assert empty_room() == 0
        qtbot.mouseClick(button(users, "Add row"), LEFT)
        QApplication.processEvents()
    assert table.rowCount() == 12 and empty_room() == 0
    qtbot.mouseClick(button(users, "Add row"), LEFT)
    QApplication.processEvents()
    assert table.verticalScrollBar().maximum() > 0


@pytest.mark.parametrize("rows", [0, 10, 11, 12, 13, 30])
def test_a_new_row_is_in_sight(look, qtbot, rows):
    form = FieldForm(Sample("S", users=[["", 1, 0]] * rows))
    qtbot.addWidget(form)
    form.show()
    users = form._editors["users"]
    table = users.findChild(QTableWidget)

    def is_in_sight(row):
        QApplication.processEvents()
        return table.viewport().rect().contains(table.visualItemRect(table.item(row, 0)))

    for row in (rows, rows + 1):
        qtbot.mouseClick(button(users, "Add row"), LEFT)
        assert is_in_sight(row)
    qtbot.mouseClick(button(users, "Remove row"), LEFT)
    assert is_in_sight(rows)


class Weather(Reach):
    """With headings and messages as long as they get."""
    FIELDS = (Field(
        "months", "Months", "table", ((0.2, 0.6, 8),) * 12,
        row_labels=tuple(calendar.month_name[1:]), columns=(
            Field("dry", "Chance of rain after a dry day", "number", low=0, high=1),
            Field("wet", "Chance of rain after a wet day", "number", low=0, high=1),
            Field("mean", "Mean", "number", low=0))),)


def heading_in(table, column):
    """The room of a heading, and the part of it with letters."""
    header = table.horizontalHeader()
    image = header.grab(QRect(header.sectionViewportPosition(column), 0,
                              header.sectionSize(column), header.height() - 2)).toImage()
    pixels = {(x, y): image.pixel(x, y) for x in range(1, image.width() - 1)
              for y in range(1, image.height())}
    background = Counter(pixels.values()).most_common(1)[0][0]
    drawn = QRect()
    for (x, y), colour in pixels.items():
        if colour != background:
            drawn |= QRect(x, y, 1, 1)
    return image.rect(), drawn


@pytest.mark.parametrize("width", [300, 440])
def test_long_headings_are_whole(real_font, qtbot, width):
    form = FieldForm(Weather("W"))
    qtbot.addWidget(form)
    form.show()
    form.resize(width, form.heightForWidth(width))
    QApplication.processEvents()
    table = form._editors["months"].findChild(QTableWidget)
    heights = []
    for column in range(3):
        room, drawn = heading_in(table, column)
        assert room.adjusted(3, 1, -3, 0).contains(drawn), column
        heights.append(drawn.height())
    assert heights[0] > 2 * heights[2]          # in several lines
    assert table.verticalScrollBar().maximum() == 0
    assert table.viewport().height() == 12 * table.rowHeight(0)


def test_columns_of_other_kinds(qtbot):
    class Rules(Sample):
        FIELDS = (*Sample.FIELDS, Field("rules", "Rules", "table", (("0", "above", True, None),), columns=(
            Field("rule", "If", "formula", "t > 1"),
            Field("side", "Side", "choice", "below", options=(("above", "Above"), ("below", "Below"))),
            Field("on", "On", "yes_no", False),
            Field("most", "Most", "number", optional=True))))

    form = FieldForm(Rules("S"))
    qtbot.addWidget(form)
    form.show()
    rules = form._editors["rules"]
    assert cells(rules) == [["0", "Above", "Yes", ""]] and form.problem() == ""
    qtbot.mouseClick(button(rules, "Add row"), LEFT)
    assert cells(rules)[1] == ["t > 1", "Below", "No", ""] and form.problem() == ""

    table = rules.findChild(QTableWidget)
    for column, choice in ((1, "Above"), (2, "Yes")):
        table.setCurrentCell(1, column)
        table.editItem(table.item(1, column))
        box = table.indexWidget(table.currentIndex()) or QApplication.focusWidget()
        box.setCurrentText(choice)
        table.setCurrentCell(0, 0)      # leaves the cell
    set_cell(rules, 1, 3, "5")
    set_cell(rules, 1, 0, "")
    assert form.values()["rules"] == [["0", "above", True, None], ["", "above", True, 5]]
    assert form.problem() == "Rules, row 2, If: Formula is empty"
    set_cell(rules, 1, 0, "t")
    set_cell(rules, 1, 3, "")
    assert form.values()["rules"][1] == ["t", "above", True, None] and form.problem() == ""


@EVERY_ENTRY
def test_the_title_names_the_element_as_the_list_does(dialog_of, entry):
    dialog = dialog_of(ELEMENT_TYPES[entry.type_name]("Elm"), kind=entry.dialog)
    assert dialog.windowTitle() == f"{entry.label} — Elm"


# ── Room ──────────────────────────────────────────────────────────────────────

NEW_ELEMENTS = [name for name, cls in ELEMENT_TYPES.items() if hasattr(cls, "FIELDS")]


@pytest.mark.parametrize("make", [*(ELEMENT_TYPES[name] for name in NEW_ELEMENTS),
                                  lambda name: Sample(name, mode="changing"), Weather],
                         ids=[*NEW_ELEMENTS, "Sample", "Weather"])
def test_form_fits_in_300_pixels(real_font, qtbot, make):
    scroll = QScrollArea()
    qtbot.addWidget(scroll)
    scroll.setWidgetResizable(True)
    form = FieldForm(make("Elm"))
    scroll.setWidget(form)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    scroll.resize(300 + scroll.verticalScrollBar().sizeHint().width(), 100)
    scroll.show()
    qtbot.waitExposed(scroll)
    QApplication.processEvents()
    assert form.width() == 300
    assert scroll.horizontalScrollBar().maximum() == 0
    for widget in form.findChildren(QWidget):
        # Not the parts of a table, some of which are away from sight
        if widget.isVisibleTo(form) and not isinstance(widget.parentWidget(), QAbstractItemView):
            assert widget.parentWidget().rect().contains(widget.geometry()), widget
    for table in form.findChildren(QTableWidget):
        assert table.horizontalScrollBar().maximum() == 0
        assert table.verticalScrollBar().maximum() == 0
    for text in form.findChildren((QLabel, QCheckBox, QPushButton)):
        needed = text.heightForWidth(text.width()) if text.hasHeightForWidth() else text.sizeHint().height()
        assert text.height() >= needed, text.text()
        if not text.hasHeightForWidth():
            assert text.width() >= text.sizeHint().width(), text.text()


def test_a_long_message_is_whole(real_font, dialog_of):
    dialog = dialog_of(Weather("W"))
    set_cell(dialog._form._editors["months"], 8, 0, "2")
    assert dialog.width() >= 480
    assert dialog._reason.toolTip() == ""       # which has what is cut off
    assert " ".join(dialog._reason.text().split()) == (
        "Months, September: Chance of rain after a dry day must be from 0 to 1")


def test_a_formula_has_its_own_font(look, form):
    fonts = {key: form._editors[key].font() for key in ("rule", "units")}
    assert fonts["rule"].families()[0] == FONT_MONO and fonts["units"].families()[0] == FONT_UI
    assert fonts["rule"].pixelSize() == fonts["units"].pixelSize()


@pytest.mark.parametrize("name", NEW_ELEMENTS)
def test_dialog_is_as_high_as_its_fields(real_font, dialog_of, name):
    dialog = dialog_of(ELEMENT_TYPES[name]("Elm"))
    scroll, body = dialog.findChild(QScrollArea), dialog._body_widget
    assert scroll.verticalScrollBar().maximum() == 0
    assert body.height() == body.heightForWidth(body.width())


def test_a_dialog_takes_the_room_that_the_screen_has(real_font, dialog_of):
    """Qt gives a new window at most two thirds of it. Fields that do not fit scroll."""
    def of(users):
        return dialog_of(Pool("Dam", outlets=[[f"User_{n}", 1, 5] for n in range(users)]))

    dialog, room = of(3), QApplication.primaryScreen().availableGeometry().height()
    assert dialog.height() == dialog.sizeHint().height() > room * 2 / 3
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0
    dialog = of(12)
    assert room * 0.9 < dialog.height() < room < dialog.sizeHint().height()


def choose(dialog, key, label):
    dialog._form._editors[key].setCurrentText(label)


def shows_all(dialog):
    return (dialog.height() == dialog.sizeHint().height()
            and dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0)


def test_an_open_dialog_is_always_as_high_as_its_fields(real_font, dialog_of, qtbot):
    dialog = dialog_of(Routing("Reach"))
    heights = [dialog.height()]
    for label in ("Reservoirs in series", "Muskingum", "Unit hydrograph", "Delay"):
        choose(dialog, "method", label)
        assert shows_all(dialog), label
        heights.append(dialog.height())
    assert min(heights[1:3]) > heights[0] == heights[4]

    choose(dialog, "method", "Unit hydrograph")
    for _ in range(3):      # the table has room for one row from the start
        qtbot.mouseClick(button(dialog, "+ Add row"), LEFT)
        assert shows_all(dialog)
    assert dialog.height() > heights[3]


def test_a_dialog_grows_only_as_far_as_the_screen(real_font, dialog_of):
    """One at the lower end of the screen moves up, and what has no room scrolls."""
    screen = QApplication.primaryScreen().availableGeometry()
    dialog = dialog_of(Routing("Reach", shares=[[1]] * 12))
    dialog.move(30, screen.bottom() - dialog.height() + 1)
    choose(dialog, "method", "Muskingum")
    assert shows_all(dialog) and dialog.x() == 30
    assert dialog.frameGeometry().bottom() == screen.bottom()

    choose(dialog, "method", "Unit hydrograph")
    assert screen.contains(dialog.frameGeometry()) and dialog.height() > screen.height() * 0.9
    assert dialog.height() < dialog.sizeHint().height()
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() > 0


def test_a_dialog_keeps_the_height_that_the_user_gave_it(real_font, dialog_of):
    dialog = dialog_of(Routing("Reach"))
    chosen = dialog.height() + 45
    dialog.resize(dialog.width() + 20, chosen)
    choose(dialog, "method", "Muskingum")
    assert dialog.height() > chosen and dialog.width() == dialog.sizeHint().width() + 20
    choose(dialog, "method", "Delay")
    assert dialog.height() == chosen

    # One that was made too small stays so while its fields are the same
    dialog.resize(dialog.width(), chosen - 150)
    dialog._form._editors["days"].setValue(4)
    assert dialog.height() == chosen - 150
    choose(dialog, "method", "Reservoirs in series")
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0


def test_dialog_has_room_for_long_headings(real_font, dialog_of):
    dialog = dialog_of(Weather("W"))
    dialog.resize(dialog.sizeHint())        # Qt gives a new window only a part of a small screen
    QApplication.processEvents()
    scroll, table = dialog.findChild(QScrollArea), dialog.findChild(QTableWidget)
    assert scroll.verticalScrollBar().maximum() == table.verticalScrollBar().maximum() == 0
    assert dialog._body_widget.height() == dialog._body_widget.heightForWidth(scroll.width())


def test_new_elements_are_kept_in_a_file(tmp_path, dialog_of, qtbot):
    """What the form gives is what a file can hold."""
    lag = Lag("L")
    dialog = dialog_of(lag)
    dialog._form._editors["days"].setValue(4)
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    path = tmp_path / "m.hydrosim"
    ModelSerialiser.save(dialog.graph, SimulationSettings(0.0, 3.0, 1.0, "elapsed", None), path)
    assert ModelSerialiser.load(path)[0].get_element(lag.id).to_dict() == lag.to_dict()
