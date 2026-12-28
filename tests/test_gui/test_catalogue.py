"""
The catalogue of elements, what can be done with each of them in the window, and the
form and the tables that draw themselves from the fields of an element.
"""
import calendar
import copy
import re
from collections import Counter
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QImage, QPainter, QWheelEvent
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QWidget,
)

import hydrosim
from hydrosim.gui import catalogue
from hydrosim.gui.dialogs import NumberBox
from hydrosim.gui.dialogs.field_form import FieldForm
from hydrosim.gui.dialogs.table_window import TableWindow
from hydrosim.gui.styles.theme import FONT_MONO, FONT_UI
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings, ValidationError
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Lag, LookupTable, Reservoir, Routing, RunningTotal,
    Splitter, Sum, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.fields import Field
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_elements.test_field_element import EMPTY_CELLS, ODD_VALUES, Reach, Sample
from tests.test_gui.conftest import (
    LEFT, WITHOUT_A_CHANGE, add_by_click, assert_in_step, draw_link, edit, edit_table, element, fill, in_dialog, item,
    leave_as_it_is, listed, place, press, state,
)
from tests.test_gui.test_cards import bar_of, show
from tests.test_gui.test_details_panel import select
from tests.test_gui.test_details_values import editor, reason, steps_back, values
from tests.test_gui.test_editing import sources
from tests.test_gui.test_table_window import (  # noqa: F401 (fixtures too)
    button, cells, click_ok, grid, import_text, table_window, why_not, words,
)
from tests.test_gui.test_undo import results, undo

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


def test_each_description_is_one_short_sentence():
    """For a water engineer: it says what the element is, without the words of programs."""
    for e in catalogue.ENTRIES:
        assert 10 < len(e.description) <= 60 and e.description[0].isupper(), e.description
        assert not re.search(r"[.;:<>\n]", e.description), e.description
        assert not re.search(r"scalar|viewer|bounded|bathymetry|E-V|input from|class|port|object",
                             e.description, re.IGNORECASE), e.description
    assert len({e.description for e in catalogue.ENTRIES}) == len(catalogue.ENTRIES)


def add_from_the_tab(window, entry):
    """Click an element in the Build tab. Returns the element."""
    added = add_by_click(window, entry.type_name)
    assert type(added).__name__ == entry.type_name and window._graph.element_count == 1
    return added


@EVERY_ENTRY
def test_every_element_from_the_tab_to_the_file(window, qtbot, boxes, entry, tmp_path):
    added = add_from_the_tab(window, entry)
    window._scene.clearSelection()
    card = place(window, item(window, added.name))
    double_click = lambda: qtbot.mouseDClick(window._canvas.viewport(), LEFT, pos=card)
    if entry.type_name == "TimeSeries":     # it opens its table
        in_dialog(double_click, lambda dialog: dialog.reject())
    else:
        double_click()
    assert window._details._kind.text() == entry.label
    fill(values(window).description_box, "Checked")
    assert added.description == "Checked"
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
    added, graph = add_from_the_tab(window, entry), window._graph
    if added.output_ports:
        chart = TimeHistoryResult("Chart")
        editing.add(graph, chart)
        editing.link(graph, added.id, next(iter(added.output_ports)), chart.id, "series_1")
    if added.input_ports:
        feed = Constant("Feed", 1.0)
        editing.add(graph, feed)
        editing.link(graph, feed.id, "value", added.id, next(iter(added.input_ports)))
    window._after_edit()
    press(window, qtbot, Qt.Key.Key_F5)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    if listed(window):
        (sign, text), *_ = listed(window)
        assert sign == "error" and added.name in text and not text.startswith("The run failed")
        assert results(window) == "none"
    else:
        assert results(window) == "current"
    assert boxes.shown == []


# ── The window ────────────────────────────────────────────────────────────────

def test_the_panel_refuses_a_bad_value(window, qtbot):
    lag = add_from_the_tab(window, catalogue.entry("Lag"))
    fill(editor(window, "days"), "0")
    assert reason(window, "days") == "Delay (days) must be above 0" and lag.days == 1
    fill(editor(window, "days"), "2.5")
    assert reason(window, "days") == "" and lag.days == 2.5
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
    def bar(*amounts):
        editing.delete(window._graph, [e for e in list(window._graph.elements)], [])
        editing.add(window._graph, make("Dam", *amounts))
        window._after_edit()
        return bar_of(item(window, "Dam"))

    empty, half, full = bar(0, 100, 0), bar(0, 100, 50), bar(0, 100, 100)
    assert empty != half != full != empty
    assert bar(50, 150, 100) == half and bar(50, 150, 50) == empty
    assert bar(0, None, 50) == empty        # how full it is cannot be said


def test_canvas_shows_the_summary(real_font, window):
    editing.add(window._graph, Lag("L", days=2))
    window._after_edit()
    before = picture_of_card(window, "L")
    edit(window, "L", days=20)
    assert picture_of_card(window, "L") != before   # the days are nowhere else on the card
    edit(window, "L", days=2)
    assert picture_of_card(window, "L") == before


def test_canvas_tells_the_names_of_outlets_in_the_tooltip(real_font, window):
    """In full. The card itself only tells how many there are."""
    weir = Splitter("Weir", outlets=[["Town", 0.1]])
    editing.add(window._graph, weir)
    window._after_edit()
    before = picture_of_card(window, "Weir")
    for name in ("Farm_and_orchard_supply_of_the_whole_valley_north", "Farm_and_orchard_supply_of_the_whole_valley_south"):
        editing.set_parameters(window._graph, weir.id, {"outlets": [[name, 0.1]]})
        window._after_edit()
        assert name in item(window, "Weir").toolTip()
        assert picture_of_card(window, "Weir") == before
    editing.set_parameters(window._graph, weir.id, {"outlets": [["Town", 0.1], ["Farm", 0.1]]})
    window._after_edit()
    assert picture_of_card(window, "Weir") != before


@pytest.mark.parametrize("advice, shown", [("", ""), ("Use half of it", " Use half of it.")])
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
    press(window, qtbot, Qt.Key.Key_F5)
    assert listed(window)[0] == ("error", f"'Late' needs steps below 1.0 days.{shown}") and boxes.shown == []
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
    edit(window, "Smp", count=2)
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
        edit(window, "Curve", read_with=label)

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

    edit_table(window, "Weir", lambda dialog: set_cell(dialog, 0, 0, "City"))
    assert boxes.shown == [] and element(window, "X").formula == "Weir.City * 2"
    assert list(weir.output_ports) == ["City", "Farm", "remainder"] and len(graph.connections) == 2
    assert_in_step(window)

    boxes.replies = [OK]
    edit_table(window, "Weir", lambda dialog: remove_row(qtbot, dialog, 0))
    (title, text), = boxes.shown
    assert title == "Links removed"
    assert {"Weir.City → Chart", "Weir.City → X"} <= set(text.splitlines())
    assert_in_step(window)
    undo(window, qtbot)
    undo(window, qtbot)
    assert state(window) == before
    assert_in_step(window)


def remove_row(qtbot, dialog, row):
    grid(dialog).setCurrentCell(row, 0)
    qtbot.mouseClick(button(dialog, "Remove row"), LEFT)


def add_row(qtbot, dialog, *texts):
    qtbot.mouseClick(button(dialog, "Add row"), LEFT)
    type_over(qtbot, dialog, grid(dialog).rowCount() - 1, *texts)


def type_over(qtbot, dialog, row, *texts):
    """Type in the cells of a row with the keyboard, from the left."""
    table = grid(dialog)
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
    edit_table(window, "Weir", lambda dialog: change(qtbot, dialog))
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

    edit_table(window, "Weir", lambda dialog: set_cell(dialog, 0, 0, "City"))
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
        window._link(element(window, f"C{n}").id, "value", total.id, f"in_{n + 1}")
        assert_in_step(window)
    assert list(total.input_ports) == ["in_1", "in_2", "in_3", "in_4"]
    item(window, "C0").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert list(total.input_ports) == ["in_1", "in_2", "in_3"] and len(graph.connections) == 2
    assert_in_step(window)
    undo(window, qtbot)
    assert len(window._graph.connections) == 3
    assert_in_step(window)


# ── In the panel ──────────────────────────────────────────────────────────────

def type_into(qtbot, box, text):
    """Replace the text of a box with the keyboard."""
    box.selectAll()
    qtbot.keyClicks(box, text)


@pytest.fixture
def panel_of(window, monkeypatch):
    """Show an element in the details panel, which is in a model with the other elements."""
    for of_tests in (Sample, Reach):
        monkeypatch.setitem(ELEMENT_TYPES, of_tests.__name__, of_tests)
        monkeypatch.setitem(catalogue._BY_TYPE, of_tests.__name__, catalogue.entry("Lag"))

    def make(of, *others):
        show(window, *others, of)
        select(window, (of.name,))
        return values(window)
    return make


def test_name_and_description(window, panel_of):
    lag, formula = Lag("L", description="Old"), Expression("X", formula="L * 2")
    shown = panel_of(lag, Constant("Rain"), formula)
    for name, problem in [("rain", "Name 'rain' is already used by another element"),
                          ("", "Name is required")]:
        fill(shown.name_box, name)
        assert reason(window, "name") == problem and lag.name == "L"
    fill(shown.name_box, " Late ")
    fill(shown.description_box, "New")
    assert (lag.name, lag.description, formula.formula) == ("Late", "New", "Late * 2")


def test_each_problem_stands_below_its_own_field(window, panel_of):
    sample = Sample("S")
    shown = panel_of(sample)
    fill(editor(window, "share"), "0.7")
    fill(editor(window, "count"), "0")
    fill(shown.name_box, "2nd")
    assert reason(window, "name").startswith("Name must start with a letter")
    assert reason(window, "share") == "Share must be from 0 to 0.5"
    assert reason(window, "count") == "Count must be from 1 to 50"
    assert (sample.name, sample.share, sample.count) == ("S", 0.2, 2)
    fill(shown.name_box, "S")
    fill(editor(window, "share"), "0.1")
    assert reason(window, "name") == reason(window, "share") == ""
    assert reason(window, "count") == "Count must be from 1 to 50"
    fill(editor(window, "count"), "1")
    assert reason(window, "count") == "" and (sample.share, sample.count) == (0.1, 1)


@pytest.mark.parametrize("make, key", [
    (lambda: Lag("L", days=2), "days"), (lambda: Constant("C", 2.0), "value")], ids=["fields", "constant"])
def test_enter_sets_a_value(window, qtbot, panel_of, make, key):
    of = make()
    panel_of(of)
    type_into(qtbot, editor(window, key), "5")
    assert getattr(of, key) == 2
    qtbot.keyClick(editor(window, key), Qt.Key.Key_Return)
    assert getattr(of, key) == 5


@pytest.mark.parametrize("text", ["", "-"])
def test_an_empty_number_box_is_a_problem(window, panel_of, qtbot, text):
    """The old number does not come back unasked, and is not kept without a word."""
    lag = Lag("L", days=5)
    panel_of(lag)
    days = editor(window, "days")
    for leave in WITHOUT_A_CHANGE.values():
        fill(days, text, leave_with=None)
        leave(qtbot, days)
        days.clearFocus()
        assert days.text() in ("", text) and lag.days == 5
        assert reason(window, "days") == "Delay (days) needs a number"
    fill(days, "5")                             # the number that was there before
    assert reason(window, "days") == "" and lag.days == 5
    fill(days, "6")
    assert reason(window, "days") == "" and lag.days == 6


def test_the_arrows_fill_an_empty_number_box(window, panel_of, qtbot):
    sample = Sample("S", count=5)
    panel_of(sample)
    count = editor(window, "count")
    fill(count, "")
    assert reason(window, "count") == "Count needs a number"
    for _ in range(2):
        qtbot.keyClick(count, Qt.Key.Key_Up)
    qtbot.keyClick(count, Qt.Key.Key_Return)
    assert reason(window, "count") == "" and count.text() == str(sample.count) != ""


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
    Constant("A", 1.234e-7),
    Constant("A", 0.0123456789),
    Constant("A", 5e15),
    WaterStore("A", initial_storage=1 / 3, lower_bound=-2e9, upper_bound=3e9),
    WaterStore("A", initial_storage=2e9),
    Reservoir("A", initial_volume=1 / 3, min_volume=-5.0, max_volume=5e12),
    TimeHistoryResult("A", y_min=0.125, y_max=0.126),
    TimeHistoryResult("A", y_max=1e-3),
], ids=lambda of: type(of).__name__)


@WITH_LONG_NUMBERS
def test_enter_in_every_box_changes_nothing(window, panel_of, of):
    of = copy.deepcopy(of)
    panel_of(of)
    before, steps_before = everything(of), steps_back(window)
    leave_as_it_is(window, of.name)
    assert everything(element(window, of.name)) == before and steps_back(window) == steps_before


@pytest.mark.parametrize("key", ["Return", "Enter"])
@WITH_LONG_NUMBERS
def test_enter_keeps_the_numbers_that_were_not_changed(window, panel_of, qtbot, of, key):
    """In whichever number box it is pressed, also after another value was changed."""
    of = copy.deepcopy(of)
    shown  = panel_of(of)
    before = of.to_dict()
    fill(shown.description_box, "new")
    boxes = number_boxes(shown)
    assert boxes
    for box in boxes:
        WITHOUT_A_CHANGE[key](qtbot, box)
        assert repr(of.to_dict()) == repr({**before, "description": "new"})


def test_only_the_number_that_was_typed_changes(window, panel_of):
    store = WaterStore("A", initial_storage=1 / 3, upper_bound=3e9)
    panel_of(store)
    fill(editor(window, "initial_storage"), "0.5")
    assert (store.initial_storage, store.lower_bound, store.upper_bound) == (0.5, 0.0, 3e9)


def test_enter_without_a_change_is_no_step(window, qtbot):
    editing.add(window._graph, Lag("L", days=1 / 3))
    window._after_edit()
    before = state(window)
    leave_as_it_is(window, "L")
    assert state(window) == before
    undo(window, qtbot)
    assert window._graph.element_count == 0


@pytest.mark.parametrize("value", [*EMPTY_CELLS, *ODD_VALUES], ids=lambda value: repr(value)[:20])
def test_wrong_values_in_fields_that_do_not_apply(window, panel_of, value):
    """They come from a file, stay as they are, and are named once their field would apply."""
    reach = Reach("R", **{key: value for key in Reach.CONDITIONAL})
    before = everything(reach)
    form   = panel_of(reach).form
    assert repr({key: form.value(key) for key in reach.parameters()}) == repr(reach.parameters())

    editor(window, "method").setCurrentIndex(1)
    wrong = [field for field in Reach.FIELDS if field.when and field.problem(value)]
    assert reason(window, "method") == wrong[0].problem(value) and everything(reach) == before
    editor(window, "method").setCurrentIndex(0)
    assert reason(window, "method") == "" and everything(reach) == before


def test_wrong_values_can_be_put_right(window, panel_of, qtbot):
    """One after the other. Those that are still wrong are no reason to refuse the others."""
    reach = Reach("R", method="table", shares="x", count=2.5, weight=None, note=5, steady=1, rule="", side="up")
    panel_of(reach)
    for key in ("count", "weight", "note", "rule"):
        assert editor(window, key).text() == ""

    def add_a_share(dialog):
        qtbot.mouseClick(button(dialog, "Add row"), LEFT)
        click_ok(dialog)

    in_dialog(window._details.open_table, add_a_share)
    for key, text in (("count", "0"), ("weight", "0"), ("note", "n"), ("rule", "t")):
        fill(editor(window, key), text)
        assert reason(window, key) == ""
    editor(window, "steady").click()
    editor(window, "side").setCurrentIndex(0)
    assert reach.parameters() == dict(method="table", shares=[[1]], count=0, weight=0, note="n",
                                      steady=True, rule="t", side="left")


def test_the_wheel_changes_only_a_box_that_was_clicked(look, window, panel_of, qtbot):
    """Scrolling through the form passes over the boxes."""
    form   = panel_of(Sample("S")).form
    before = {key: form.value(key) for key in ("share", "count", "mode")}

    def turn(widget):
        middle = QPointF(widget.rect().center())
        QApplication.sendEvent(widget, QWheelEvent(
            middle, QPointF(widget.mapToGlobal(middle)), QPoint(0, 0), QPoint(0, -120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))

    for key in before:
        turn(form._editors[key])
    assert {key: form.value(key) for key in before} == before
    form._editors["count"].setFocus()
    qtbot.waitUntil(form._editors["count"].hasFocus)
    turn(form._editors["count"])
    assert {key: form.value(key) for key in before} == before | {"count": 1}


# ── The form ──────────────────────────────────────────────────────────────────

def problem(form):
    """What is wrong with the first value that is."""
    return next(filter(None, (field.problem(form.value(field.key)) for field in form._element.FIELDS)), "")


@pytest.fixture
def form(qtbot):
    """The form of a Sample, which has a field of every kind, and the keys of the values that were finished."""
    form = FieldForm(Sample("S"))
    form.finished = []
    form.committed.connect(form.finished.append)
    qtbot.addWidget(form)
    form.show()
    return form


def test_every_kind_can_be_changed(form, qtbot):
    editors, before = form._editors, form._element.parameters()
    assert {key: form.value(key) for key in before} == before and problem(form) == "" and form.finished == []
    for key, text in (("share", "0.25"), ("count", "7"), ("units", "ML"), ("rule", "t*2")):
        type_into(qtbot, editors[key], text)
        qtbot.keyClick(editors[key], Qt.Key.Key_Return)
    editors["mode"].setCurrentText("By month")
    editors["repeats"].click()
    assert form.finished == ["share", "count", "units", "rule", "mode", "repeats"]
    expected = dict(share=0.25, limit=None, count=7, units="ML", mode="changing", repeats=True,
                    rule="t*2", users=[["Town", 1, 40]], seasons=[[1.0], [2.0]])
    assert repr({key: form.value(key) for key in expected}) == repr(expected) and problem(form) == ""
    assert form._element.parameters() == before     # the panel changes it, not the form


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
@pytest.mark.parametrize("of", [
    Sample("S", share=1 / 3, limit=1 + 1e-13, count=3),
    Reach("R", method="table", count=2.5, weight="x"),      # their boxes are empty
], ids=["numbers", "no numbers"])
def test_the_form_knows_what_is_new(qtbot, of, key):
    """The details panel sets only a value that is another one."""
    form = FieldForm(of)
    qtbot.addWidget(form)
    form.show()
    boxes, before = number_boxes(form), repr(of.parameters())
    shown = [box.text() for box in boxes]
    assert len(boxes) >= 2
    for box in boxes:
        WITHOUT_A_CHANGE[key](qtbot, box)
    assert not [name for name in of.parameters() if form.is_new(name)]
    assert repr({name: form.value(name) for name in of.parameters()}) == before
    assert [box.text() for box in boxes] == shown

    type_into(qtbot, form._editors["count"], "7")
    for _ in range(2):
        assert form.is_new("count") and form.value("count") == 7
        WITHOUT_A_CHANGE[key](qtbot, form._editors["count"])


def test_an_optional_number(form, qtbot):
    limit = form._editors["limit"]
    box, no_limit = limit.findChild(QWidget, "box"), limit.findChild(QCheckBox)
    assert no_limit.text() == "No limit" and no_limit.isChecked() and not box.isEnabled()
    qtbot.mouseClick(no_limit, LEFT)
    assert box.isEnabled() and form.value("limit") == 1         # the lowest that is allowed
    type_into(qtbot, box, "0.5")
    assert problem(form) == "Limit must be 1 or more"
    type_into(qtbot, box, "8")
    qtbot.mouseClick(no_limit, LEFT)
    assert form.value("limit") is None and problem(form) == ""
    qtbot.mouseClick(no_limit, LEFT)
    assert form.value("limit") == 8


def test_an_optional_number_keeps_its_digits(qtbot):
    form = FieldForm(Sample("S", limit=1 + 1e-13))
    qtbot.addWidget(form)
    no_limit = form._editors["limit"].findChild(QCheckBox)
    assert not no_limit.isChecked()
    no_limit.click()
    no_limit.click()
    assert form.value("limit") == 1 + 1e-13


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
        assert problem(form) == "Limit needs a number"
    assert box.text() == ""
    no_limit.click()
    assert form.value("limit") is None and problem(form) == ""
    no_limit.click()
    assert box.text() == "" and problem(form) == "Limit needs a number"
    qtbot.keyClicks(box, "3")
    assert form.value("limit") == 3 and problem(form) == ""


@pytest.mark.parametrize("value, first", [(None, "Left"), ("right", "Right"), ("up", "up")])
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
    assert form.value("side") is None and not box.isEnabled() and problem(form) == ""
    no_limit.click()
    assert box.isEnabled() and box.currentText() == first
    assert problem(form) == ("Side must be one of: Left, Right" if value == "up" else "")
    box.setCurrentText("Right")
    assert form.value("side") == "right" and problem(form) == ""


@pytest.mark.parametrize("number, text", [
    (2, "2"), (2.5, "2.5"), (0.1 + 0.2, "0.3"), (0, "0"), (-1200.0, "-1200"), (5e20, "5" + "0" * 20),
])
def test_numbers_without_needless_zeros(qtbot, number, text):
    form = FieldForm(Lag("L", starting_value=number))
    qtbot.addWidget(form)
    assert form._editors["starting_value"].text() == text


def test_no_units(form, qtbot):
    """No units is a dash."""
    form._editors["units"].clear()
    assert form.value("units") == "-"
    type_into(qtbot, form._editors["units"], " mm ")
    assert form.value("units") == "mm"


@pytest.mark.parametrize("of", [
    Constant("A", units="mm"), TimeSeries("A", data=[[0, 1]], units="mm"), WaterStore("A", units="ML")],
    ids=lambda of: type(of).__name__)
def test_cleared_units(window, panel_of, of):
    """No units, and not other ones than before."""
    of = copy.deepcopy(of)
    panel_of(of)
    fill(editor(window, "units"), "")
    assert reason(window, "units") == "" and of.units == "-"


def test_only_fields_that_apply_are_shown(window, panel_of):
    form = panel_of(Sample("S")).form
    seasons = form._editors["seasons"]
    assert not seasons.isVisible()
    assert "Seasons" not in [label.text() for label in form.findChildren(QLabel) if label.isVisible()]
    form._editors["mode"].setCurrentIndex(1)
    assert seasons.isVisible() and seasons.text() == "2 rows"
    form._editors["mode"].setCurrentIndex(0)
    assert not seasons.isVisible()


def test_help_is_shown(qtbot):
    form = FieldForm(Lag("L"))
    qtbot.addWidget(form)
    shown = [label.text() for label in form.findChildren(QLabel)]
    for field in Lag.FIELDS:
        assert field.label in shown and (not field.help or field.help in shown)


# ── Tables ────────────────────────────────────────────────────────────────────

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


def rows_of(dialog):
    """The rows that OK would set."""
    return dialog._editor.rows()


def set_cell(dialog, row, column, text):
    grid(dialog).item(row, column).setText(text)


@pytest.mark.parametrize("make", [
    lambda: Sample("S"), lambda: Reservoir("S", bathymetry=[[0, 0, 1], [1, 5, 2]])], ids=["fields", "reservoir"])
def test_enter_in_a_cell_only_ends_the_cell(table_window, qtbot, make):
    dialog = table_window(make())
    editor = open_cell(qtbot, grid(dialog), 0, 0)
    type_into(qtbot, editor, "7")
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: grid(dialog).item(0, 0).text() == "7")
    assert dialog.isVisible()


def test_a_cell_counts_while_it_is_typed(table_window, qtbot):
    """Or OK would stay off after the only bad cell was corrected."""
    sample = Sample("S", users=[["Town", 1, -1]])
    dialog = table_window(sample)
    assert why_not(dialog) == "Users, row 1: Demand must be 0 or more"
    editor = open_cell(qtbot, grid(dialog), 0, 2)
    type_into(qtbot, editor, "24")
    editor.setCursorPosition(1)
    qtbot.keyClicks(editor, "53")
    assert editor.text() == "2534" and editor.isVisible()
    qtbot.waitUntil(lambda: why_not(dialog) == "")
    qtbot.keyClicks(editor, "x")
    qtbot.waitUntil(lambda: why_not(dialog) == "Users, row 1: Demand must be a number")
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    qtbot.waitUntil(lambda: why_not(dialog) == "")
    click_ok(dialog)
    assert sample.users == [["Town", 1, 2534]]


@pytest.mark.parametrize("value", [1 / 3, None, "x"])
def test_escape_gives_a_cell_its_old_value_back(table_window, qtbot, value):
    dialog = table_window(Sample("S", users=[["Town", 1, value]]))
    before, shown, table = repr(rows_of(dialog)), cells(dialog), grid(dialog)
    editor = open_cell(qtbot, table, 0, 2)
    type_into(qtbot, editor, "7")
    assert rows_of(dialog) == [["Town", 1, 7]]
    qtbot.keyClick(editor, Qt.Key.Key_Escape)
    assert repr(rows_of(dialog)) == before and cells(dialog) == shown

    editor = open_cell(qtbot, table, 0, 0)      # and the next cell has its own old value
    type_into(qtbot, editor, "Farm")
    table.setCurrentCell(0, 1)
    assert rows_of(dialog) == [["Farm", 1, value]]


@pytest.mark.parametrize("method, heading", [("fraction", "Share"), ("amount", "Amount")])
def test_headings_follow_the_method(table_window, method, heading):
    """The numbers of a Splitter are shares or amounts."""
    dialog = table_window(Splitter("Weir", mode=method, outlets=[["Town", -1]]))
    shown = grid(dialog).horizontalHeaderItem(1)
    assert (shown.text(), shown.toolTip()) == (heading, heading)
    assert why_not(dialog) == f"Outlets, row 1: {heading} must be 0 or more"
    assert cells(dialog) == [["Town", "-1"]] and rows_of(dialog) == [["Town", -1]]


def test_a_choice_in_a_cell_counts_at_once(table_window, qtbot):
    class Sides(Reach):
        FIELDS = (Field("sides", "Sides", "table", (("up",),), columns=(
            Field("side", "Side", "choice", options=(("left", "Left"), ("right", "Right"))),)),)

    dialog = table_window(Sides("S"))
    assert why_not(dialog) == "Sides, row 1: Side must be one of: Left, Right"
    box = open_cell(qtbot, grid(dialog), 0, 0)
    qtbot.keyClick(box, Qt.Key.Key_Down)
    assert box.isVisible() and rows_of(dialog) == [["right"]]
    qtbot.waitUntil(lambda: why_not(dialog) == "")
    qtbot.keyClick(box, Qt.Key.Key_Escape)
    assert rows_of(dialog) == [["up"]]


def test_a_row_can_be_added_while_a_cell_is_open(table_window, qtbot):
    dialog = table_window(Sample("S"))
    type_into(qtbot, open_cell(qtbot, grid(dialog), 0, 0), "Farm")
    button(dialog, "Add row").click()           # does not take the keyboard from the cell
    assert rows_of(dialog) == [["Farm", 1, 40], ["", 1, 0]]
    assert cells(dialog) == [["Farm", "1", "40"], ["", "1", "0"]]


def test_rows_of_a_table(table_window, qtbot):
    dialog = table_window(Sample("S"))
    add, remove = button(dialog, "Add row"), button(dialog, "Remove row")
    assert cells(dialog) == [["Town", "1", "40"]] and remove.isEnabled()
    qtbot.mouseClick(add, LEFT)
    assert rows_of(dialog) == [["Town", 1, 40], ["", 1, 0]]     # with the defaults
    set_cell(dialog, 1, 0, " Farm ")
    set_cell(dialog, 1, 2, "2.5")
    assert rows_of(dialog) == [["Town", 1, 40], ["Farm", 1, 2.5]] and why_not(dialog) == ""
    grid(dialog).setCurrentCell(0, 2)
    qtbot.mouseClick(remove, LEFT)
    assert cells(dialog) == [["Farm", "1", "2.5"]] and rows_of(dialog) == [["Farm", 1, 2.5]]
    qtbot.mouseClick(remove, LEFT)
    assert rows_of(dialog) == [] and not remove.isEnabled()
    qtbot.mouseClick(add, LEFT)
    assert cells(dialog) == [["", "1", "0"]]


def test_a_table_from_a_file(table_window, import_text):  # noqa: F811
    """In place of the rows that were there, as in the curve of a Reservoir."""
    dialog = table_window(LookupTable("Curve", points=[[7, 7], [8, 8]]))
    assert import_text(dialog, "Stage,Flow\n0,0\n1.5,20\n\n3,80\n") == []
    assert rows_of(dialog) == [[0, 0], [1.5, 20], [3, 80]] and why_not(dialog) == ""
    assert cells(dialog) == [["0", "0"], ["1.5", "20"], ["3", "80"]]

    assert import_text(dialog, "4,5\n6,?\n", OK) == [
        ("Rows Left Out", "1 row was left out, because a number in it is missing or cannot be read.")]
    assert rows_of(dialog) == [[4, 5]]
    (title, _), = import_text(dialog, "a,b\nc,d\n", OK)
    assert title == "Import Error" and rows_of(dialog) == [[4, 5]]


def test_a_table_with_one_column_from_a_file(table_window, import_text):  # noqa: F811
    dialog = table_window(Routing("Reach", method="unit_hydrograph"))
    assert import_text(dialog, "Share\n1\n3\n1\n") == []
    assert rows_of(dialog) == [[1], [3], [1]] and why_not(dialog) == ""


def test_only_tables_of_numbers_come_from_a_file(table_window):  # noqa: F811
    """Not one with names or choices, nor one with fixed rows."""
    for of in (Sample("S"), Weather("W")):
        assert "Import CSV" not in words(table_window(of))
    assert "Import CSV" in words(table_window(LookupTable("Curve")))


def test_the_window_says_which_row_was_which(qtbot):
    """It starts anew every time it is opened."""
    graph, weir, x = ModelGraph(), Splitter("Weir"), Expression("X", "Weir.Farm")
    weir.set_parameters({"outlets": [["Town", 0.1], ["Farm", 0.1], ["Mill", 0.1]]})
    for new in (weir, x):
        editing.add(graph, new)
    dialog = None

    def open_window():
        nonlocal dialog
        dialog = TableWindow(weir, next(field for field in weir.FIELDS if field.key == "outlets"), graph)
        qtbot.addWidget(dialog)
        dialog.show()

    def was():
        return dialog._editor.old_rows()

    def apply():
        click_ok(dialog)
        removed = dialog.removed_links
        open_window()
        return removed

    def remove(row):
        grid(dialog).setCurrentCell(row, 0)
        qtbot.mouseClick(button(dialog, "Remove row"), LEFT)

    open_window()
    assert was() == [0, 1, 2]
    remove(0)
    qtbot.mouseClick(button(dialog, "Add row"), LEFT)
    assert was() == [1, 2, None]
    set_cell(dialog, 2, 0, "Town")
    set_cell(dialog, 0, 0, "Lake")
    assert was() == [1, 2, None]
    assert apply() == [] and x.formula == "Weir.Lake"
    assert was() == [0, 1, 2]

    set_cell(dialog, 0, 0, "Farm")              # its first name again
    assert apply() == [] and x.formula == "Weir.Farm"
    remove(1)
    assert was() == [0, 2] and apply() == []
    remove(0)
    set_cell(dialog, 0, 0, "Farm")
    assert apply() == ["Weir.Farm → X"] and weir.outlets == [["Farm", 0]]


def test_the_rows_of_a_damaged_table_of_outlets(table_window):
    dialog = table_window(Splitter("Weir", outlets=[["Town"], "abc", [None, 1]]))
    assert dialog._editor.old_rows() == [0, 1, 2]
    for damaged in (None, "abc", 5):
        assert table_window(Splitter("Weir", outlets=damaged))._editor.old_rows() == []


@pytest.mark.parametrize("column, text, problem", [
    (2, "12,5", "Users, row 2: Demand must be a number"),
    (2, "", "Users, row 2: Demand needs a number"),
    (1, "", "Users, row 2: Priority needs a number"),
    (2, "nan", "Users, row 2: Demand must be a number"),
    (2, "-1", "Users, row 2: Demand must be 0 or more"),
    (1, "1.5", "Users, row 2: Priority must be a whole number"),
    (1, "one", "Users, row 2: Priority must be a whole number"),
])
def test_a_cell_that_cannot_be_read(table_window, qtbot, column, text, problem):
    """It is named with the row that the user sees, and stays until it is put right."""
    dialog = table_window(Sample("S"))
    qtbot.mouseClick(button(dialog, "Add row"), LEFT)
    set_cell(dialog, 1, column, text)
    assert why_not(dialog) == problem
    qtbot.mouseClick(button(dialog, "Add row"), LEFT)
    assert why_not(dialog) == problem and cells(dialog)[1][column] == text
    set_cell(dialog, 1, column, "2")
    assert why_not(dialog) == "" and rows_of(dialog)[1][column] == 2


def test_an_empty_row_is_not_lost(table_window, qtbot):
    """If it were left out, the numbers of the rows below it would not be those in the messages."""
    dialog = table_window(Sample("S"))
    for _ in range(2):
        qtbot.mouseClick(button(dialog, "Add row"), LEFT)
    for column in range(3):
        set_cell(dialog, 1, column, "")
    set_cell(dialog, 2, 2, "x")
    assert why_not(dialog) == "Users, row 2: Priority needs a number"
    grid(dialog).setCurrentCell(1, 0)
    qtbot.mouseClick(button(dialog, "Remove row"), LEFT)
    assert why_not(dialog) == "Users, row 2: Demand must be a number"


def seasons_of(sample, qtbot):
    """The window of the second table of a Sample."""
    graph = ModelGraph()
    editing.add(graph, sample)
    dialog = TableWindow(sample, next(field for field in sample.FIELDS if field.key == "seasons"), graph)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def test_fixed_rows(qtbot):
    dialog = seasons_of(Sample("S", mode="changing"), qtbot)
    assert [grid(dialog).verticalHeaderItem(r).text() for r in range(2)] == ["Summer", "Winter"]
    assert words(dialog) == []
    set_cell(dialog, 0, 0, "x")
    assert why_not(dialog) == "Seasons, Summer: Factor must be a number"


def test_damaged_tables(table_window, qtbot):
    """What can be read is shown, and the rest is empty and has to be filled in."""
    sample = Sample("S", mode="changing", seasons=[[0.5, 9]], users=[["Town"], "abc", [None, 1, "z"]])
    users  = table_window(sample)
    assert cells(users) == [["Town", "", ""], ["", "", ""], ["", "1", "z"]]
    assert why_not(users) == "Users, row 1: Priority must be a whole number"
    set_cell(users, 0, 1, "2")
    assert why_not(users) == "Users, row 1: Demand must be a number"
    set_cell(users, 0, 2, "3")
    assert why_not(users) == "Users, row 2: Name must be text"

    seasons = seasons_of(sample, qtbot)
    assert cells(seasons) == [["0.5"], [""]]
    set_cell(seasons, 1, 0, "4")
    assert rows_of(seasons) == [[0.5], [4]]


def test_a_cell_is_edited_in_all_of_its_room(look, table_window):
    table = grid(table_window(Sample("S")))
    cell  = table.item(0, 0)
    table.editItem(cell)
    editor = table.viewport().findChild(QLineEdit)
    assert editor.geometry() == table.visualItemRect(cell)


@pytest.mark.parametrize("rows", [0, 10, 11, 12, 13, 30])
def test_a_new_row_is_in_sight(look, table_window, qtbot, rows):
    dialog = table_window(Sample("S", users=[["", 1, 0]] * rows))
    table  = grid(dialog)

    def is_in_sight(row):
        QApplication.processEvents()
        return table.viewport().rect().contains(table.visualItemRect(table.item(row, 0)))

    for row in (rows, rows + 1):
        qtbot.mouseClick(button(dialog, "Add row"), LEFT)
        assert is_in_sight(row)
    qtbot.mouseClick(button(dialog, "Remove row"), LEFT)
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


@pytest.mark.parametrize("width", [340, 480])
def test_long_headings_are_whole(real_font, table_window, width):
    dialog = table_window(Weather("W"))
    dialog.resize(width, dialog.height())
    QApplication.processEvents()
    assert dialog.width() == width
    heights = []
    for column in range(3):
        room, drawn = heading_in(grid(dialog), column)
        assert room.adjusted(3, 1, -3, 0).contains(drawn), column
        heights.append(drawn.height())
    assert heights[0] > 2 * heights[2]          # in several lines


def test_columns_of_other_kinds(table_window, qtbot):
    class Rules(Sample):
        FIELDS = (Field("rules", "Rules", "table", (("0", "above", True, None),), columns=(
            Field("rule", "If", "formula", "t > 1"),
            Field("side", "Side", "choice", "below", options=(("above", "Above"), ("below", "Below"))),
            Field("on", "On", "yes_no", False),
            Field("most", "Most", "number", optional=True))), *Sample.FIELDS)

    dialog = table_window(Rules("S"))
    assert cells(dialog) == [["0", "Above", "Yes", ""]] and why_not(dialog) == ""
    qtbot.mouseClick(button(dialog, "Add row"), LEFT)
    assert cells(dialog)[1] == ["t > 1", "Below", "No", ""] and why_not(dialog) == ""

    table = grid(dialog)
    for column, choice in ((1, "Above"), (2, "Yes")):
        table.setCurrentCell(1, column)
        table.editItem(table.item(1, column))
        box = table.indexWidget(table.currentIndex()) or QApplication.focusWidget()
        box.setCurrentText(choice)
        table.setCurrentCell(0, 0)      # leaves the cell
    set_cell(dialog, 1, 3, "5")
    set_cell(dialog, 1, 0, "")
    assert rows_of(dialog) == [["0", "above", True, None], ["", "above", True, 5]]
    assert why_not(dialog) == "Rules, row 2, If: Formula is empty"
    set_cell(dialog, 1, 0, "t")
    set_cell(dialog, 1, 3, "")
    assert rows_of(dialog)[1] == ["t", "above", True, None] and why_not(dialog) == ""


@EVERY_ENTRY
def test_the_panel_names_the_kind_as_the_list_does(window, panel_of, entry):
    shown = panel_of(ELEMENT_TYPES[entry.type_name]("Elm"))
    assert shown.name_box.text() == "Elm"
    assert window._details._kind.isVisible() and window._details._kind.text() == entry.label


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
        if widget.isVisibleTo(form):
            assert widget.parentWidget().rect().contains(widget.geometry()), widget
    for text in form.findChildren((QLabel, QCheckBox, QPushButton)):
        needed = text.heightForWidth(text.width()) if text.hasHeightForWidth() else text.sizeHint().height()
        assert text.height() >= needed, text.text()
        if not text.hasHeightForWidth():
            assert text.width() >= text.sizeHint().width(), text.text()


def test_a_long_message_is_whole(real_font, table_window):
    dialog = table_window(Weather("W"))
    set_cell(dialog, 8, 0, "2")
    QApplication.processEvents()
    assert dialog.width() >= 480
    assert why_not(dialog) == "Months, September: Chance of rain after a dry day must be from 0 to 1"
    said = dialog._reason
    assert dialog.rect().contains(said.geometry()) and said.height() >= said.heightForWidth(said.width())


def test_a_formula_has_its_own_font(look, form):
    fonts = {key: form._editors[key].font() for key in ("rule", "units")}
    assert fonts["rule"].families() == FONT_MONO and fonts["units"].families() == FONT_UI
    assert fonts["rule"].pixelSize() == fonts["units"].pixelSize()


def test_new_elements_are_kept_in_a_file(tmp_path, window, panel_of):
    """What the form gives is what a file can hold."""
    lag = Lag("L")
    panel_of(lag)
    fill(editor(window, "days"), "4")
    path = tmp_path / "m.hydrosim"
    ModelSerialiser.save(window._graph, SimulationSettings(0.0, 3.0, 1.0, "elapsed", None), path)
    kept = ModelSerialiser.load(path)[0].get_element(lag.id)
    assert kept.days == 4 and kept.to_dict() == lag.to_dict()
