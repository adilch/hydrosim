"""The property dialogs on their own: what OK takes over, and what it refuses."""
import copy
from datetime import date

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QMessageBox, QScrollArea

from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui.dialogs import NumberBox
from hydrosim.gui.dialogs.constant_dialog import ConstantDialog
from hydrosim.gui.dialogs.expression_dialog import ExpressionDialog, _FormulaHighlighter
from hydrosim.gui.dialogs.reservoir_dialog import ReservoirDialog
from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
from hydrosim.gui.dialogs.timehistory_dialog import TimeHistoryDialog
from hydrosim.gui.dialogs.timeseries_dialog import TimeSeriesDialog
from hydrosim.gui.dialogs.waterstore_dialog import WaterStoreDialog
from hydrosim.gui.results.hydrograph_widget import ResultTab
from hydrosim.model import editing
from hydrosim.model.base import InterpolationType, SimulationSettings
from hydrosim.model.elements import (
    Constant, Expression, LookupTable, Reservoir, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from tests.helpers import run_graph
from tests.test_gui.conftest import WITHOUT_A_CHANGE

DIALOGS = {
    Constant: ConstantDialog, TimeSeries: TimeSeriesDialog, WaterStore: WaterStoreDialog,
    Reservoir: ReservoirDialog, Expression: ExpressionDialog,
    TimeHistoryResult: TimeHistoryDialog,
}


@pytest.fixture
def dialog_of(qtbot):
    """Make the dialog of an element, which is in a model with the other elements."""
    def make(element, *others):
        graph = ModelGraph()
        for one in (*others, element):
            editing.add(graph, one)
        dialog = DIALOGS[type(element)](element, graph)
        qtbot.addWidget(dialog)
        dialog.show()
        return dialog
    return make


@pytest.fixture
def settings_dialog(qtbot):
    def make(*values):
        dialog = SimulationSettingsDialog(SimulationSettings(*values))
        qtbot.addWidget(dialog)
        dialog.show()
        return dialog
    return make


def type_into(qtbot, box, text):
    """Replace the text of a box with the keyboard."""
    box.selectAll()
    qtbot.keyClicks(box, text)


def fill(dialog, *rows):
    """Put texts into the table in place of its rows, as typed."""
    dialog._clear_all()
    for r, row in enumerate(rows):
        dialog._add_empty_row()
        for c, text in enumerate(row):
            dialog._table.item(r, c).setText(text)


# ── Numbers ───────────────────────────────────────────────────────────────────

WITH_LONG_NUMBERS = pytest.mark.parametrize("element", [
    Constant("A", 1.234e-7),
    Constant("A", 0.0123456789),
    Constant("A", 5e15),
    WaterStore("A", initial_storage=1 / 3, lower_bound=-2e9, upper_bound=3e9),
    WaterStore("A", initial_storage=2e9),
    Reservoir("A", initial_volume=1 / 3, min_volume=-5.0, max_volume=5e12),
    TimeHistoryResult("A", y_min=0.125, y_max=0.126),
    TimeHistoryResult("A", y_max=1e-3),
], ids=lambda element: type(element).__name__)


def number_boxes(dialog):
    return [box for box in dialog.findChildren(NumberBox) if box.isEnabled()]


@WITH_LONG_NUMBERS
def test_ok_keeps_the_numbers_that_were_not_changed(dialog_of, element):
    before = element.to_dict()
    dialog = dialog_of(element)
    dialog._desc_field.setText("new")
    assert dialog._errors == []
    dialog._ok_btn.click()
    assert element.to_dict() == {**before, "description": "new"}


@pytest.mark.parametrize("key", ["Return", "Enter"])
@WITH_LONG_NUMBERS
def test_enter_keeps_the_numbers_that_were_not_changed(dialog_of, qtbot, element, key):
    """Enter is OK, in whichever box it is pressed."""
    before = element.to_dict()
    for number in range(len(number_boxes(dialog_of(copy.deepcopy(element))))):
        unchanged = copy.deepcopy(element)
        dialog = dialog_of(unchanged)
        WITHOUT_A_CHANGE[key](qtbot, number_boxes(dialog)[number])
        assert dialog.result() == dialog.DialogCode.Accepted
        assert unchanged.to_dict() == before


def test_ok_changes_only_the_number_that_was_changed(dialog_of, qtbot):
    store = WaterStore("A", initial_storage=1 / 3, upper_bound=3e9)
    dialog = dialog_of(store)
    type_into(qtbot, dialog._initial_spin, "0.5")
    dialog._ok_btn.click()
    assert (store.initial_storage, store.lower_bound, store.upper_bound) == (0.5, 0.0, 3e9)


def test_settings_keep_the_numbers_that_were_not_changed(settings_dialog, qtbot):
    dialog = settings_dialog(1 / 3, 2e6, 1 / 24, "elapsed", None)
    assert dialog.get_settings() == SimulationSettings(1 / 3, 2e6, 1 / 24, "elapsed", None)
    type_into(qtbot, dialog._end_spin, "10")
    assert dialog.get_settings() == SimulationSettings(1 / 3, 10.0, 1 / 24, "elapsed", None)
    dialog._calendar_rb.setChecked(True)
    assert dialog.get_settings().start_time == 0.0


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
def test_keys_keep_the_settings_that_were_not_changed(settings_dialog, qtbot, key):
    for box in ("_start_spin", "_end_spin", "_dt_spin"):
        dialog = settings_dialog(1 / 3, 2e6, 1 / 24, "elapsed", None)
        WITHOUT_A_CHANGE[key](qtbot, getattr(dialog, box))
        assert dialog.isVisible() == (key not in ("Return", "Enter"))
        assert dialog.get_settings() == SimulationSettings(1 / 3, 2e6, 1 / 24, "elapsed", None)


def test_calendar_settings_keep_their_start_time(settings_dialog):
    from datetime import date
    dialog = settings_dialog(10.0, 20.0, 1.0, "calendar", date(2020, 5, 1))
    assert dialog.get_settings() == SimulationSettings(
        10.0, 20.0, 1.0, "calendar", date(2020, 5, 1))
    assert "10 timesteps" in dialog._computed_lbl.text()


@pytest.fixture
def number_box(qtbot):
    def make(number):
        box = NumberBox(number, decimals=2, lowest=0, highest=100)
        qtbot.addWidget(box)
        box.show()
        seen = []
        box.valueChanged.connect(lambda _: seen.append(box.number()))
        return box, seen
    return make


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
def test_number_box_keeps_the_number_until_it_is_changed(number_box, qtbot, key):
    for number, shown in ((0.001, 0.0), (500, 100.0), (-3.5, 0.0), (1 / 3, 0.33), (7, 7.0)):
        box, seen = number_box(number)
        box.setFocus()
        WITHOUT_A_CHANGE[key](qtbot, box)
        assert box.value() == shown and box.number() == number
        assert seen == []


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
def test_number_box_tells_a_change_once(number_box, qtbot, key):
    box, seen = number_box(1 / 3)
    type_into(qtbot, box, "5")
    before = list(seen)
    WITHOUT_A_CHANGE[key](qtbot, box)
    assert box.number() == 5 and seen == before


def test_enter_in_a_box_that_was_emptied(number_box, qtbot):
    """The box shows again what counts."""
    box, _ = number_box(1 / 3)
    type_into(qtbot, box, "5")
    box.selectAll()
    qtbot.keyClick(box, Qt.Key.Key_Delete)
    qtbot.keyClick(box, Qt.Key.Key_Return)
    assert box.text() == "5.00" and box.number() == 5


@pytest.mark.parametrize("number, change, result", [
    (0.001, lambda box, bot: type_into(bot, box, "0"), 0.0),       # what it shows already
    (0.001, lambda box, bot: type_into(bot, box, "0.5"), 0.5),
    (500, lambda box, bot: type_into(bot, box, "100"), 100.0),
    (1 / 3, lambda box, bot: type_into(bot, box, "0.33"), 0.33),
    (1 / 3, lambda box, bot: box.stepUp(), 1.33),
    (1 / 3, lambda box, bot: [bot.keyClick(box, key) for key in (Qt.Key.Key_Up, Qt.Key.Key_Down)],
     0.33),
    (1 / 3, lambda box, bot: box.setValue(2), 2.0),
])
def test_number_box_takes_what_the_user_enters(number_box, qtbot, number, change, result):
    box, seen = number_box(number)
    change(box, qtbot)
    assert box.number() == result
    qtbot.keyClick(box, Qt.Key.Key_Return)
    assert box.number() == result
    assert seen[-1] == result   # a slot of valueChanged gets the new number


# ── Units ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("element", [
    Constant("A", units="mm"), TimeSeries("A", data=[[0, 1]], units="mm"), WaterStore("A", units="ML")],
    ids=lambda element: type(element).__name__)
def test_cleared_units(dialog_of, element):
    """No units, and not other ones than before."""
    dialog = dialog_of(element)
    dialog._units_field.clear()
    dialog._ok_btn.click()
    assert dialog.result() == dialog.DialogCode.Accepted and element.units == "-"


# ── Run settings ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("table", [
    lambda rows: TimeSeries("Table", data=rows, interpolation=InterpolationType.STEP),
    lambda rows: LookupTable("Table", read_with="elapsed", between="previous", points=rows),
], ids=["TimeSeries", "LookupTable"])
def test_a_run_from_a_quarter_hour(settings_dialog, qtbot, table):
    """The boxes for the start and the end take 0:15 as exactly as the rows are typed."""
    dialog = settings_dialog(0.0, 365.0, 1.0, "elapsed", None)
    for box, text in ((dialog._start_spin, "0.010417"), (dialog._end_spin, "3.010417"), (dialog._dt_spin, "0.010417")):
        type_into(qtbot, box, text)
    settings = dialog.get_settings()
    assert (settings.start_time, settings.end_time, settings.n_steps) == (0.010417, 3.010417, 288)

    graph, gauge = ModelGraph(), table([[round(n / 96, 6), n] for n in range(300)])
    graph.add_element(gauge)
    assert run_graph(graph, settings, [(gauge, "value")]) == [list(range(1, 289))]


def test_settings_without_a_step_are_refused(settings_dialog, qtbot):
    dialog = settings_dialog(0.0, 365.0, 1.0, "elapsed", None)
    assert dialog._computed_lbl.text() == "Computed: 365 timesteps"

    for box, text, count in ((dialog._end_spin, "0.001", "0"), (dialog._end_spin, "1", "1"),
                             (dialog._start_spin, "5", "0"), (dialog._end_spin, "7", "2"),
                             (dialog._dt_spin, "9", "0"), (dialog._dt_spin, "0.5", "4")):
        type_into(qtbot, box, text)
        assert dialog._computed_lbl.text() == f"Computed: {count} timesteps"
        assert dialog._ok_btn.isEnabled() == (count != "0")
        assert dialog._warn_lbl.isVisible() == (count == "0")
    assert dialog.get_settings().n_steps == 4


@pytest.mark.parametrize("start, end, dt, text", [
    (0.0, 365.0, 7.0, "52 timesteps, up to day 364"), (0.0, 11.0, 4.0, "3 timesteps, up to day 12"),
    (100.0, 465.0, 30.0, "12 timesteps, up to day 460"), (0.0, 10.0, 0.3, "33 timesteps, up to day 9.9"),
    (0.0, 0.35, 0.1, "3 timesteps, up to day 0.3"),     # and not 0.30000000000000004
    (0.0, 36.5, 0.1, "365 timesteps"), (0.0, 365.0, 1 / 24, "8,760 timesteps"),
    (0.0, 365.0, 0.04166666667, "8,760 timesteps"), (0.0, 365.0, 0.041667, "8,760 timesteps"),
    (999999.0, 1000000.0, 0.33334, "3 timesteps"),      # up to day 1000000.00002
    (0.0, 5.0, 30.0, "0 timesteps"),
    (0.2083, 3.2083, 0.25, "12 timesteps"), (0.0, 0.7083, 1 / 24, "17 timesteps"),      # rounded, as typed
    (0.2083, 3.5, 0.25, "13 timesteps, up to day 3.458333333"),
])
def test_settings_say_up_to_when_the_run_goes(settings_dialog, start, end, dt, text):
    """If that is not the end time."""
    assert settings_dialog(start, end, dt, "elapsed", None)._computed_lbl.text() == f"Computed: {text}"


@pytest.mark.parametrize("typed, dt, count", [
    ("0.0416666667", 1 / 24, "87,600"), ("0.041667", 1 / 24, "87,600"), ("0.333333333", 1 / 3, "10,950"),
    ("0.0006944", 1 / 1440, "5,256,000"), ("0.1428571", 1 / 7, "25,550"),
    ("0.285714", 0.285714, "12,775 timesteps, up to day 3649.99635"),
])
def test_a_typed_time_step_is_the_exact_one(settings_dialog, qtbot, typed, dt, count):
    """The box takes no more than six decimals, and cuts off the others."""
    dialog = settings_dialog(0.0, 3650.0, 1.0, "elapsed", None)
    type_into(qtbot, dialog._dt_spin, typed)
    assert dialog.get_settings().dt == dt
    assert dialog._computed_lbl.text() == f"Computed: {count}{'' if 'day' in count else ' timesteps'}"


def test_a_rounded_start_stays_as_it_was_typed(settings_dialog, qtbot):
    dialog = settings_dialog(0.0, 3650.0, 1.0, "elapsed", None)
    type_into(qtbot, dialog._start_spin, "0.2083")
    type_into(qtbot, dialog._end_spin, "3.2083")
    settings = dialog.get_settings()
    assert (settings.start_time, settings.end_time, settings.n_steps) == (0.2083, 3.2083, 3)
    assert settings_dialog(0.2083, 3.2083, 1.0, "elapsed", None)._start_spin.number() == 0.2083


def test_settings_say_up_to_when_a_run_with_dates_goes(settings_dialog, qtbot):
    """In days, like the end time."""
    dialog = settings_dialog(0.0, 365.0, 1.0, "calendar", date(2023, 1, 1))
    assert dialog._computed_lbl.text() == "Computed: 365 timesteps"
    type_into(qtbot, dialog._dt_spin, "7")
    assert dialog._computed_lbl.text() == "Computed: 52 timesteps, up to day 364"


def test_settings_count_follows_the_time_mode(settings_dialog):
    """A calendar run starts at 0, whatever the start time is."""
    dialog = settings_dialog(300.0, 365.0, 1.0, "elapsed", None)
    dialog._calendar_rb.setChecked(True)
    assert dialog._computed_lbl.text() == "Computed: 365 timesteps"


# ── Tables ────────────────────────────────────────────────────────────────────

def series_dialog(dialog_of):
    return dialog_of(TimeSeries("A", data=[[0, 1], [1, 2]]))


def lake_dialog(dialog_of):
    return dialog_of(Reservoir("A", bathymetry=[[0, 0, 1], [1, 5, 2]]))


@pytest.mark.parametrize("make, rows, problem", [
    (series_dialog, [("0", "1"), ("1", "12,5"), ("2", "abc")], "Row 2: '12,5' is not a number"),
    (series_dialog, [("0", "1"), ("", ""), ("x", "3")], "Row 3: 'x' is not a number"),
    (series_dialog, [("0", "1"), ("1", " ")], "Row 2: a number is missing"),
    (series_dialog, [("0", "1"), ("1", "nan")], "Row 2: 'nan' is not a number"),
    (lake_dialog, [("0", "0"), ("1", "abc"), ("2", "9")], "Row 2: 'abc' is not a number"),
    (lake_dialog, [("0", "0"), ("1", "5", "1 000"), ("2", "9")], "Row 2: '1 000' is not a number"),
    (lake_dialog, [("0", "0"), ("", "5"), ("2", "9")], "Row 2: a number is missing"),
])
def test_a_row_that_cannot_be_read_is_an_error(dialog_of, make, rows, problem):
    dialog = make(dialog_of)
    fill(dialog, *rows)
    assert dialog._errors == [problem]
    assert dialog._reason.text() == problem
    assert not dialog._ok_btn.isEnabled()


def test_row_numbers_are_those_of_the_table(dialog_of):
    dialog = series_dialog(dialog_of)
    fill(dialog, ("0", "1"), ("", ""), ("", ""), ("5", "1"), ("4", "1"))
    assert dialog._errors == ["Time values must be strictly increasing (row 5)"]
    assert dialog._table.verticalHeaderItem(4) is None   # so the table shows 5


def test_empty_rows_and_cells_are_no_error(dialog_of):
    dialog = series_dialog(dialog_of)
    fill(dialog, ("", ""), ("0", "1"), (" ", ""), (" 1 ", "2e3"))
    assert dialog._errors == []
    dialog._ok_btn.click()
    assert dialog.element.data == [[0.0, 1.0], [1.0, 2000.0]]

    dialog = lake_dialog(dialog_of)
    fill(dialog, ("2", "9", ""), ("", "", ""), ("0", "0", "4"))
    assert dialog._errors == []
    dialog._ok_btn.click()
    assert dialog.element.bathymetry == [[0.0, 0.0, 4.0], [2.0, 9.0]]


def test_a_new_row_is_no_error(dialog_of):
    for make in (series_dialog, lake_dialog):
        dialog = make(dialog_of)
        dialog._add_empty_row()
        assert dialog._errors == []


def test_preview_needs_a_readable_table(dialog_of, boxes):
    dialog = lake_dialog(dialog_of)
    fill(dialog, ("0", "0"), ("1", "abc"), ("2", "9"))
    boxes.replies = [QMessageBox.StandardButton.Ok]
    dialog._preview_curves()
    assert boxes.shown == [("No Preview", "Row 2: 'abc' is not a number")]


@pytest.mark.parametrize("gap", [None, float("nan")], ids=["none", "nan"])
def test_a_curve_with_gaps_opens(dialog_of, gap):
    curve = [[0, 0, gap], [1, 5, gap], [2, 9]]
    dialog = dialog_of(Reservoir("A", bathymetry=[list(row) for row in curve]))
    assert dialog._errors == []
    assert [row[2] for row in table(dialog)] == ["", "", ""]
    dialog._ok_btn.click()
    assert repr(dialog.element.bathymetry) == repr(curve)   # nan is not equal to nan


def test_an_edited_curve_with_gaps_is_stored_without_them(dialog_of):
    dialog = dialog_of(Reservoir("A", bathymetry=[[0, 0, float("nan")], [1, 5]]))
    dialog._table.item(1, 1).setText("6")
    dialog._ok_btn.click()
    assert dialog.element.bathymetry == [[0, 0], [1, 6]]


def test_nan_typed_as_an_area_is_an_error(dialog_of):
    dialog = lake_dialog(dialog_of)
    fill(dialog, ("0", "0", "nan"), ("1", "5"))
    assert dialog._errors == ["Row 1: 'nan' is not a number"]


def test_a_series_with_a_third_column_opens(dialog_of):
    dialog = dialog_of(TimeSeries("A", data=[[0, 1, "dry"], [1, 2, "wet"]]))
    assert dialog._errors == []


# ── CSV files ─────────────────────────────────────────────────────────────────

@pytest.fixture
def import_text(tmp_path, boxes):
    """Import a CSV file with this text in a dialog, and return the boxes after it."""
    def run(dialog, text, *replies):
        path = tmp_path / "data.csv"
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        boxes.shown.clear()
        boxes.replies = [path, *replies]
        dialog._import_csv()
        assert boxes.replies == []
        return boxes.shown[1:]
    return run


def table(dialog):
    return [[dialog._table.item(r, c).text() for c in range(dialog._table.columnCount())]
            for r in range(dialog._table.rowCount())]


@pytest.mark.parametrize("header", [
    "", "Time,Value\n", '"Time (d)","Rain, mm"\n', "Day,\n", "\ufeffTime,Value\n"])
def test_import_series(dialog_of, import_text, header):
    dialog = series_dialog(dialog_of)
    assert import_text(dialog, header + "2,0.1\n0,12.5\n\n1, 7\n,\n") == []
    assert table(dialog) == [["0", "12.5"], ["1", "7"], ["2", "0.1"]]
    assert dialog._errors == []


def test_exported_hourly_results_as_data(dialog_of, qtbot, boxes, tmp_path):
    """The file has six decimals. Every hour reads its own row again, and not the one before."""
    def run(series):
        graph, chart = ModelGraph(), TimeHistoryResult("Chart")
        for one in (series, chart):
            editing.add(graph, one)
        editing.link(graph, series.id, "value", chart.id, "series_1")
        results = SimulationRunner(graph, SimulationSettings(0.0, 60.0, 0.041667, "elapsed", None)).run()
        tab = ResultTab(chart, results, graph)
        qtbot.addWidget(tab)
        return tab, results.get_series(series.id, "value").tolist()

    first, shown = run(TimeSeries("Rain", data=[[hour / 24, hour] for hour in range(60 * 24)]))
    assert shown == list(range(60 * 24))
    first.export_csv(str(tmp_path / "results.csv"))

    dialog = series_dialog(dialog_of)
    boxes.replies = [tmp_path / "results.csv"]
    dialog._import_csv()
    dialog._ok_btn.click()
    assert run(copy.deepcopy(dialog.element))[1] == shown


@pytest.mark.parametrize("header", ["", "Elevation,Volume,Area\n"])
def test_import_curve(dialog_of, import_text, header):
    dialog = lake_dialog(dialog_of)
    assert import_text(dialog, header + "0,0,\n5,100,20.5\n,,\n") == []
    assert table(dialog) == [["0", "0", ""], ["5", "100", "20.5"]]
    assert import_text(dialog, "0,0\n5,100\n") == []
    assert table(dialog) == [["0", "0", ""], ["5", "100", ""]]
    assert dialog._errors == []


@pytest.mark.parametrize("make, text, rows, message", [
    (series_dialog, "Time,Value\n0,1\n1,\n2,x\n3,4\n", 2,
     "2 rows were left out, because a number in them is missing or cannot be read."),
    (series_dialog, 'Time,Value\n0,1\n1,"12,5"\n', 1,
     "1 row was left out, because a number in it is missing or cannot be read."),
    (series_dialog, "Time,Value\n0,1\nNA,NA\n2,NA\n", 1,
     "2 rows were left out, because a number in them is missing or cannot be read."),
    (series_dialog, "0,x\n1,2\n", 1,   # has a number, so it is no header
     "1 row was left out, because a number in it is missing or cannot be read."),
    (lake_dialog, "Elevation,Volume,Area\n0,0,1\n1,?,2\n2,9,?\n3,12,4\n", 2,
     "2 rows were left out, because a number in them is missing or cannot be read."),
])
def test_import_tells_what_was_left_out(dialog_of, import_text, make, text, rows, message):
    dialog = make(dialog_of)
    assert import_text(dialog, text, QMessageBox.StandardButton.Ok) == [
        ("Rows Left Out", message)]
    assert dialog._table.rowCount() == rows
    assert dialog._errors == []


NEEDED = {
    series_dialog: "the columns Time (days) and Value",
    lake_dialog: "the columns Elevation (m), Volume and Area (m²) (optional)"}
NO_NUMBERS = "No row of the file has the numbers that are needed."
SEMICOLONS = "The file has semicolons between its columns."
EXCEL = "This is an Excel file. Save its sheet as a CSV file first."


def dates(one):
    return (f"The file has dates, such as {one}, where a number is needed. "
            "Write a time as the number of days since the start date.")


@pytest.mark.parametrize("make", [series_dialog, lake_dialog])
@pytest.mark.parametrize("content, wrong", [
    ("a;b\n1;2\n", SEMICOLONS),
    ("Time;Value\n0;1,5\n1;2,5\n", SEMICOLONS), ("0;1,5\n1;2\n", SEMICOLONS),
    ("Time,Value\n2020-01-01,5\n2020-01-02,6\n", dates("2020-01-01")),
    ("1/2/2020 06:00,5\n1/3/2020 06:00,6\n", dates("1/2/2020 06:00")), ("01.02.2020,5\n", dates("01.02.2020")),
    (b"PK\x03\x04\x14\x00\x06\x00\xff\xfe", EXCEL), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1\x00", EXCEL),
    ("Time,Value\nx,y\n", NO_NUMBERS), ("Rain gauge\nTime,Value\n0,1\n", NO_NUMBERS), ("", NO_NUMBERS),
    ("0\n1\n", NO_NUMBERS), ("0\t1\n1\t2\n", NO_NUMBERS), ("NA,NA\nNA,NA\n", NO_NUMBERS),
    ("0,1\n".encode("utf-16"), NO_NUMBERS), (bytes(range(256)), NO_NUMBERS),
])
def test_import_of_a_file_that_cannot_be_read(dialog_of, import_text, make, content, wrong):
    """It says what is wrong, where that is known, and what the file has to look like. Nothing is changed."""
    dialog = make(dialog_of)
    before = table(dialog)
    assert import_text(dialog, content, QMessageBox.StandardButton.Ok) == [("Import Error", (
        f"{wrong}\n\nA CSV file for this table has {NEEDED[make]}, in this order, with commas between them. "
        "Decimals have a point, and there is at most one line of headings above the numbers."))]
    assert table(dialog) == before


def test_import_of_a_file_that_is_not_there(dialog_of, boxes, tmp_path):
    dialog = series_dialog(dialog_of)
    boxes.replies = [tmp_path / "gone.csv", QMessageBox.StandardButton.Ok]
    dialog._import_csv()
    assert boxes.shown[-1] == ("Import Error", "The file could not be opened: No such file or directory")


def test_import_of_a_file_that_is_not_in_unicode(dialog_of, import_text):
    """As Excel saves a CSV file: only the heading has letters that are no ASCII."""
    dialog = lake_dialog(dialog_of)
    assert import_text(dialog, "Elevation,Volume,Area (m²)\n0,0,1\n5,9,2\n".encode("cp1252")) == []
    assert table(dialog) == [["0", "0", "1"], ["5", "9", "2"]]


# ── Names and formulas ────────────────────────────────────────────────────────

@pytest.mark.parametrize("title", ["", "Result_1"])
def test_a_title_that_was_not_edited_follows_the_name(dialog_of, qtbot, title):
    chart = TimeHistoryResult("Result_1", title=title)
    dialog = dialog_of(chart)
    type_into(qtbot, dialog._name_field, "Flows")
    assert dialog._title_field.text() == "Flows"
    dialog._ok_btn.click()
    assert (chart.name, chart.title) == ("Flows", "Flows")


@pytest.mark.parametrize("old, typed, result", [
    ("Soil water", None, "Soil water"), ("", "My flows", "My flows"), ("", "Result_1", "Result_1")])
def test_a_title_of_its_own_stays(dialog_of, qtbot, old, typed, result):
    chart = TimeHistoryResult("Result_1", title=old)
    dialog = dialog_of(chart)
    if typed:
        type_into(qtbot, dialog._title_field, typed)
    type_into(qtbot, dialog._name_field, "Flows")
    dialog._ok_btn.click()
    assert (chart.name, chart.title) == ("Flows", result)


@pytest.mark.parametrize("formula, problem", [
    ("Soil.nope * 2", "'Soil' has no output 'nope'"),
    ("Soil + Plot", "'Plot' has no output"),
    ("Nope.nope", "Unknown element(s): Nope"),
    ("SOIL.Storage + soil + Rain.value", ""),
])
def test_an_unknown_output_is_a_reason(dialog_of, formula, problem):
    others = WaterStore("Soil"), TimeHistoryResult("Plot"), Constant("Rain")
    dialog = dialog_of(Expression("A", formula="1"), *others)
    dialog._formula_edit.setPlainText(formula)
    assert dialog._errors == ([problem] if problem else [])
    assert dialog._ok_btn.isEnabled() == (not problem)


def test_a_very_long_formula_has_no_colours(dialog_of, qtbot, monkeypatch):
    """They would stop the window. The text is there from beginning to end, to be shortened."""
    def coloured():
        """For each line of the box, if it has colours."""
        document = dialog._formula_edit.document()
        return [bool(document.findBlockByNumber(n).layout().formats()) for n in range(document.blockCount())]

    long   = "(Rain * 2\n+ max(12" + ", 2" * 3_327 + "))"
    dialog = dialog_of(Expression("A", formula=long), Constant("Rain"))
    box    = dialog._formula_edit
    assert len(long) == 10_001 and box.toPlainText() == long and coloured() == [False, False]
    assert dialog._formula_err.text() == "The formula is too long: it has 10001 characters, and 10000 is the most"

    box.moveCursor(QTextCursor.MoveOperation.End)
    for _ in range(2):      # only the second line changes
        qtbot.keyClick(box, Qt.Key.Key_Backspace)
        assert coloured() == [True, True]
        qtbot.keyClick(box, Qt.Key.Key_ParenRight)
        assert coloured() == [False, False]
    assert box.toPlainText() == long
    box.setPlainText("Rain * 2")
    assert coloured() == [True] and dialog._formula_err.text() == ""

    drawn = []
    monkeypatch.setattr(_FormulaHighlighter, "setFormat", lambda *args: drawn.append(args))
    box.setPlainText(long)      # not even for a moment
    assert drawn == [] and coloured() == [False, False]


def test_a_function_with_too_few_values_is_named_by_test_and_by_ok(dialog_of):
    """Also in the side of an if_() that Test, with 0 for every element, does not work out."""
    dialog  = dialog_of(Expression("A", formula="Dam"), Constant("Dam"))
    message = "if_() needs 3 values: condition, value if true, value if not. It has 2 here."
    dialog._formula_edit.setPlainText("if_(Dam < 300, 3, if_(Dam < 600, 4))")
    dialog._run_test()
    assert dialog._test_result.text() == f"Error: {message}"
    assert dialog._formula_err.text() == message and not dialog._ok_btn.isEnabled()
    dialog._formula_edit.setPlainText("if_(Dam < 300, 3, if_(Dam < 600, 4, 5))")
    dialog._run_test()
    assert dialog._test_result.text().startswith("= 3") and dialog._ok_btn.isEnabled()


@pytest.mark.parametrize("formula, reason", [
    ("sqrt(t - 1000)", "sqrt() needs a number of 0 or more, and got -1000"),
    ("(t - 1234.5) ** 0.25", "A number below 0 needs a whole power, and this is (-1234.5) ** 0.25")])
def test_a_long_reason_does_not_push_the_form_sideways(dialog_of, qapp, formula, reason):
    dialog = dialog_of(Expression("Loss", formula))
    qapp.processEvents()
    form = dialog.findChild(QScrollArea).widget()
    width = form.width()
    dialog._run_test()
    for _ in range(3):      # a change of the layout can bring another one
        qapp.processEvents()
    result = dialog._test_result
    assert result.text() == f"Error: {reason}" and form.width() <= width
    assert result.height() >= result.heightForWidth(result.width()) > 0      # all of its lines are there


def seen(widget) -> bool:
    """Whether all of it is on the screen."""
    return not widget.size().isEmpty() and widget.visibleRegion().boundingRect() == widget.rect()


@pytest.mark.parametrize("others", [0, 2, 12])
@pytest.mark.parametrize("formula, text, lines", [
    ("t + 3", "= 3  -", 1),
    ("-1.23456e-100", "= -1.23456e-100  -", 1),
    ("log(t)", "Error: log() needs a number above 0, and got 0", 1),
    ("(t - 1234.5) ** 0.25",
     "Error: A number below 0 needs a whole power, and this is (-1234.5) ** 0.25", 2),
    ("t // 2",      # the longest that there is
     "Error: Only numbers, names, functions, + - * / ** %, comparisons, and, or, not can be used", 2)])
def test_the_result_of_test_is_seen_at_once_and_nothing_moves(real_font, dialog_of, qapp, qtbot, others, formula, text, lines):
    """At every height, from the smallest on, for one who scrolled down to the button."""
    dialog = dialog_of(Expression("Loss", formula), *(Constant(f"Dam_{n}") for n in range(others)))
    area   = dialog.findChild(QScrollArea)
    button, result, box = dialog._test_btn, dialog._test_result, dialog._formula_edit

    def places() -> list:
        for _ in range(3):      # a change of the layout can bring another one
            qapp.processEvents()
        return [(widget.mapTo(dialog, QPoint()), widget.size()) for widget in (button, box, area.widget())]

    box_heights, frame = [], box.parentWidget()
    for height in (1, 520, 580, 640, 700, 1000):
        result.clear()
        dialog.resize(580, height)
        places()
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
        before = places()
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
        assert places() == before and seen(result), height
        assert result.text() == text
        assert result.height() >= result.heightForWidth(result.width())
        assert result.height() // result.fontMetrics().lineSpacing() == lines
        assert result.geometry().right() < area.widget().width()
        if lines == 1:      # the coloured background is only behind the text
            assert result.width() < result.fontMetrics().horizontalAdvance(text) + 40
        box_heights.append(box.height())
        assert frame.height() - box.height() < 40       # the rest is the line above the box
    assert box_heights == sorted(box_heights)       # the box uses the room of a taller window
    assert (box_heights[0], box_heights[-1]) == (90, 150)


@pytest.mark.parametrize("formula, units", [
    ("(t - 1234.5) ** 0.25", "-"),
    ("t + 3", "cubic metres of water in a day " * 6)])      # more lines than there is room for
def test_the_form_scrolls_to_a_result_that_is_below_its_edge(real_font, dialog_of, qapp, qtbot, formula, units):
    dialog = dialog_of(Expression("Loss", formula, units), *(Constant(f"Dam_{n}") for n in range(12)))
    qapp.processEvents()
    area = dialog.findChild(QScrollArea)
    area.ensureWidgetVisible(dialog._test_btn, 0, 0)
    assert area.verticalScrollBar().value() < area.verticalScrollBar().maximum()
    qtbot.mouseClick(dialog._test_btn, Qt.MouseButton.LeftButton)
    for _ in range(3):
        qapp.processEvents()
    assert seen(dialog._test_result) and seen(dialog._test_btn)


def test_an_unknown_output_in_an_old_formula_is_only_shown(dialog_of):
    dialog = dialog_of(Expression("A", formula="Soil.nope"), WaterStore("Soil"))
    assert dialog._reason.text() == "'Soil' has no output 'nope'"
    assert dialog._ok_btn.isEnabled()
