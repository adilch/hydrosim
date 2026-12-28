"""The tables of the elements: a line in the details panel, and a window to change them in."""
import copy
import time

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QPushButton, QTableWidget

from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui.dialogs import NumberBox, field_form
from hydrosim.gui.dialogs import table_window as table_window_module
from hydrosim.gui.dialogs.table_window import TableWindow
from hydrosim.gui.results.hydrograph_widget import ResultTab
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import (
    ELEMENT_TYPES, Allocator, Constant, Expression, LookupTable, Pool, RainGenerator, RandomValue, Reservoir,
    Routing, Selector, Splitter, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import LEFT, assert_in_step, contrast, element, in_dialog, no_dialog, state
from tests.test_gui.test_cards import show
from tests.test_gui.test_details_panel import drag_edge, select, small  # noqa: F401 (a fixture)
from tests.test_gui.test_details_typing import steps
from tests.test_gui.test_details_values import edits, editor, fill, reason, values  # noqa: F401 (a fixture)

ENTER, ESCAPE = Qt.Key.Key_Return, Qt.Key.Key_Escape
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
OK = QMessageBox.StandardButton.Ok

# Every kind that has a table: an element with two rows (the months are always twelve), the key of
# the table, its headings, and the words below it
ROWS    = ["Add row", "Remove row", "Clear all"]
NUMBERS = [*ROWS, "Import CSV"]
KINDS = {
    "TimeSeries": (lambda: TimeSeries("Elm", data=[[0, 1], [1, 2]]), "data", ["Time [days]", "Value"], NUMBERS),
    "Reservoir": (lambda: Reservoir("Elm", bathymetry=[[0, 0], [1, 5]]), "bathymetry",
                  ["Elevation", "Volume", "Area"], [*NUMBERS, "Preview"]),
    "Allocator": (lambda: Allocator("Elm", demands=[["Town", 1, 5], ["Farm", 2, 5]]), "demands",
                  ["Name", "Priority", "Demand"], ROWS),
    "Pool": (lambda: Pool("Elm", outlets=[["Town", 1, 5], ["Farm", 2, 5]]), "outlets",
             ["Name", "Priority", "Demand"], ROWS),
    "Splitter": (lambda: Splitter("Elm", outlets=[["Town", 0.2], ["Farm", 0.3]]), "outlets", ["Name", "Share"], ROWS),
    "Splitter by amount": (lambda: Splitter("Elm", mode="amount", outlets=[["Town", 2], ["Farm", 3]]), "outlets",
                           ["Name", "Amount"], ROWS),
    "LookupTable": (lambda: LookupTable("Elm", points=[[0, 1], [1, 2]]), "points", ["Read at", "Value"], NUMBERS),
    "RandomValue": (lambda: RandomValue("Elm", distribution="table", values=[[0, 1], [1, 2]]), "values",
                    ["Value", "Weight"], NUMBERS),
    "Routing": (lambda: Routing("Elm", method="unit_hydrograph", shares=[[1], [2]]), "shares", ["Share"], NUMBERS),
    "Selector": (lambda: Selector("Elm", cases=[["t > 1", "2"], ["t > 0", "1"]]), "cases", ["If", "Then"], ROWS),
    "RainGenerator": (lambda: RainGenerator("Elm"), "months", [
        "Chance of rain after a dry day", "Chance of rain after a wet day", "Mean rain on a wet day"], []),
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def in_table(window, act, key=None) -> None:
    """Open the table of the element that is shown, by its button if the key is given, and call act(its window)."""
    details = window._details
    open_it = details.open_table if key is None else lambda: QTest.mouseClick(editor(window, key).button, LEFT)

    def in_window(dialog):
        assert isinstance(dialog, TableWindow)
        act(dialog)

    in_dialog(open_it, in_window)


def button(dialog, word) -> QPushButton:
    return next(one for one in dialog.findChildren(QPushButton) if one.text() == word)


def words(dialog) -> list[str]:
    """Those on the buttons, without OK and Cancel."""
    return [one.text() for one in dialog.findChildren(QPushButton) if one.text() not in ("OK", "Cancel")]


def grid(dialog) -> QTableWidget:
    return dialog.findChild(QTableWidget)


def cells(dialog) -> list[list[str]]:
    table = grid(dialog)
    return [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())]


def why_not(dialog) -> str:
    """The reason below the table in red, or "". OK is off exactly as long as there is one."""
    shown = "".join(label.text() for label in dialog.findChildren(QLabel)
                    if label.isVisible() and theme.ERR_DARK in label.styleSheet()).replace("\u200b", "")
    assert button(dialog, "OK").isEnabled() == (not shown)
    return shown


def typed(dialog, row, column, text, end_with=ENTER) -> None:
    """Type over a cell with the keyboard."""
    table = grid(dialog)
    table.setFocus()
    table.setCurrentCell(row, column)
    QTest.keyClick(table, Qt.Key.Key_F2)
    cell = QApplication.focusWidget()
    assert cell is not table and table.isAncestorOf(cell)
    cell.selectAll()
    QTest.keyClick(cell, Qt.Key.Key_Delete)
    QTest.keyClicks(cell, text)
    if end_with is not None:
        QTest.keyClick(cell, end_with)
        QApplication.processEvents()


def click_ok(dialog) -> None:
    assert why_not(dialog) == ""
    QTest.mouseClick(button(dialog, "OK"), LEFT)
    assert not dialog.isVisible()


def series(window, rows) -> TimeSeries:
    show(window, TimeSeries("Rain", data=rows), WaterStore("Lake", 10.0, 5.0, 100.0))
    select(window, ("Rain",))
    return element(window, "Rain")


@pytest.fixture
def table_window(qtbot):
    """The window of the first table of an element, which is in a model with the other elements."""
    def make(of, *others) -> TableWindow:
        graph = ModelGraph()
        for one in (*others, of):
            editing.add(graph, one)
        dialog = TableWindow(of, next(field for field in of.FIELDS if field.kind == "table"), graph)
        qtbot.addWidget(dialog)
        with qtbot.waitActive(dialog):
            dialog.show()
            dialog.activateWindow()
        return dialog
    return make


# ── In the panel ──────────────────────────────────────────────────────────────

def test_these_are_all_the_kinds_with_a_table():
    assert {name.split()[0] for name in KINDS} == {
        name for name, cls in ELEMENT_TYPES.items() if any(field.kind == "table" for field in cls.FIELDS)}


@pytest.mark.parametrize("kind", KINDS)
def test_a_table_is_a_line_with_its_rows_and_a_button(small, kind):  # noqa: F811
    window = small
    make, key, headings, buttons = KINDS[kind]
    show(window, make())
    select(window, ("Elm",))
    drag_edge(window, 0)
    line = editor(window, key)
    count = 12 if key == "months" else 2
    assert line.isVisible() and line.text() == f"{count} rows" and not line.findChildren(QTableWidget)
    edit = line.button
    assert edit.text() == "Edit table" and not edit.icon().isNull() and edit.toolTip()
    assert edit.width() >= edit.sizeHint().width() and line.rect().contains(edit.geometry())

    def look_at(dialog):
        label = next(field.label for field in element(window, "Elm").FIELDS if field.key == key)
        assert dialog.windowTitle() == f"Elm — {label}"
        table = grid(dialog)
        shown = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
        assert shown == headings and table.rowCount() == count
        assert words(dialog) == buttons and why_not(dialog) == ""
        assert words_of_a_programmer(" ".join([dialog.windowTitle(), *words(dialog)])) == []

    in_table(window, look_at, key)
    in_table(window, look_at)


def test_an_element_without_a_table_opens_no_window(window, edits):  # noqa: F811
    show(window, WaterStore("Lake"), RandomValue("Dice", values=[[1, 1]]), TimeSeries("Rain", data=[[0, 1]]))
    for names in ((), ("Lake",), ("Dice",), ("Rain", "Lake")):     # the table of Dice does not apply
        select(window, names)
        with no_dialog():
            window._details.open_table()
    assert edits == []


def test_what_is_typed_in_another_field_is_set_first(window, edits):  # noqa: F811
    rain = series(window, [[0, 1]])
    fill(editor(window, "units"), "mm", leave_with=None)
    in_table(window, lambda dialog: None, "data")
    assert rain.units == "mm" and edits == [([], "")] and steps(window) == 2

    fill(values(window).name_box, "Snow", leave_with=None)
    titles = []
    in_table(window, lambda dialog: titles.append(dialog.windowTitle()))
    assert titles == ["Snow — Data"]


def test_a_value_that_is_refused_stays_while_a_table_is_changed(window):
    show(window, Reservoir("Dam", bathymetry=[[0, 0], [1, 5]]))
    select(window, ("Dam",))
    fill(editor(window, "initial_volume"), "-5")
    refused = reason(window, "initial_volume")
    assert refused
    in_table(window, lambda dialog: (typed(dialog, 1, 1, "7"), click_ok(dialog)))
    assert element(window, "Dam").bathymetry == [[0, 0], [1, 7]]
    assert reason(window, "initial_volume") == refused and editor(window, "initial_volume").text() == "-5"


def test_the_keys_on_the_button(window, edits):  # noqa: F811
    """It is no field: Escape has nothing to put back, and a command has nothing to set."""
    series(window, [[0, 1]])
    edit = editor(window, "data").button
    edit.setFocus()
    window._details.apply_pending()
    QTest.keyClick(edit, ESCAPE)
    assert edit.hasFocus() and edits == []
    in_dialog(lambda: QTest.keyClick(edit, Qt.Key.Key_Space), lambda dialog: None)
    assert edit.hasFocus()


# ── OK and Cancel ─────────────────────────────────────────────────────────────

def test_ok_sets_the_table_in_one_step(window, edits):  # noqa: F811
    rain, before = series(window, [[0, 1], [1, 2], [2, 3]]), state(window)
    count = steps(window)

    def change(dialog):
        typed(dialog, 1, 1, "7.5")
        QTest.mouseClick(button(dialog, "Add row"), LEFT)
        typed(dialog, 3, 0, "3")
        typed(dialog, 3, 1, "9")
        grid(dialog).setCurrentCell(0, 0)
        QTest.mouseClick(button(dialog, "Remove row"), LEFT)
        assert rain.data == [[0, 1], [1, 2], [2, 3]] and edits == []
        click_ok(dialog)

    in_table(window, change, "data")
    assert rain.data == [[1, 7.5], [2, 3], [3, 9]]
    assert edits == [([], "")] and steps(window) == count + 1
    assert editor(window, "data").text() == "3 rows" and editor(window, "data").button.hasFocus()
    assert_in_step(window)
    window._act_undo.trigger()
    assert state(window) == before and editor(window, "data").text() == "3 rows"
    window._act_redo.trigger()
    assert element(window, "Rain").data == [[1, 7.5], [2, 3], [3, 9]]


@pytest.mark.parametrize("leave", ["Cancel", "Escape"])
def test_cancel_changes_nothing(window, edits, leave):  # noqa: F811
    series(window, [[0, 1], [1, 2]])
    before, count = state(window), steps(window)

    def change(dialog):
        QTest.mouseClick(button(dialog, "Clear all"), LEFT)
        QTest.mouseClick(button(dialog, "Add row"), LEFT)
        typed(dialog, 0, 1, "9")
        if leave == "Cancel":
            QTest.mouseClick(button(dialog, "Cancel"), LEFT)
        else:
            QTest.keyClick(grid(dialog), ESCAPE)
        assert not dialog.isVisible()

    in_table(window, change, "data")
    assert state(window) == before and edits == [] and steps(window) == count
    assert editor(window, "data").button.hasFocus()


def test_escape_in_a_cell_ends_only_the_cell(qtbot, table_window):
    dialog = table_window(TimeSeries("Rain", data=[[0, 1], [1, 2]]))
    typed(dialog, 1, 0, "0", end_with=None)
    qtbot.waitUntil(lambda: why_not(dialog) == "Time values must be strictly increasing (row 2)")
    QTest.keyClick(QApplication.focusWidget(), ESCAPE)
    QApplication.processEvents()
    assert dialog.isVisible() and cells(dialog) == [["0", "1"], ["1", "2"]] and why_not(dialog) == ""
    QTest.keyClick(QApplication.focusWidget(), ESCAPE)
    assert not dialog.isVisible()


@pytest.mark.parametrize("change", [
    lambda dialog: None,
    lambda dialog: typed(dialog, 3000, 1, "1"),     # what is there already
    lambda dialog: (typed(dialog, 7, 1, "5"), typed(dialog, 7, 1, "1")),
], ids=["nothing", "the same number", "back again"])
def test_ok_without_a_change_is_no_step(window, edits, change):  # noqa: F811
    rain = series(window, [[day, 1] for day in range(3650)])
    before, count = state(window), steps(window)
    in_table(window, lambda dialog: (change(dialog), click_ok(dialog)), "data")
    assert edits == [] and steps(window) == count and state(window) == before
    assert rain.data == [[day, 1] for day in range(3650)]


@pytest.mark.parametrize("of", [
    TimeSeries("Elm", data=[[0, 1, "dry"], [1, 2, "wet"]]),                 # a third column
    Reservoir("Elm", bathymetry=[[0, 0, float("nan")], [1, 5]]),            # no area, in two old ways
    Splitter("Elm", outlets=[["Town", 0], ["Farm", 1]]),
], ids=["TimeSeries", "Reservoir", "Splitter"])
def test_a_table_as_a_file_has_it_is_left_as_it_is(table_window, of):
    before = repr(of.to_dict())
    dialog = table_window(of)
    click_ok(dialog)
    assert dialog.result() == QDialog.DialogCode.Accepted and not dialog.is_changed
    assert repr(of.to_dict()) == before


def test_an_undo_brings_another_table_back(window):
    """After an undo the panel has another object of the element."""
    series(window, [[0, 1]])
    in_table(window, lambda dialog: (typed(dialog, 0, 1, "5"), click_ok(dialog)))
    window._act_undo.trigger()
    in_table(window, lambda dialog: (typed(dialog, 0, 1, "6"), click_ok(dialog)), "data")
    assert element(window, "Rain").data == [[0, 6]]


def test_a_table_is_changed_during_a_run(window, held_run):
    series(window, [[0, 1]])
    editing.add(window._graph, TimeHistoryResult("Chart"))
    editing.link(window._graph, element(window, "Rain").id, "value", element(window, "Chart").id, "series_1")
    window._after_edit()
    window._act_run.trigger()
    in_table(window, lambda dialog: (typed(dialog, 0, 1, "5"), click_ok(dialog)), "data")
    assert element(window, "Rain").data == [[0, 5]]
    assert_in_step(window)


# ── Why a table is not allowed ────────────────────────────────────────────────

def test_ok_is_off_with_the_reason(qtbot, table_window):
    dialog = table_window(TimeSeries("Rain", data=[[0, 1], [1, 2], [2, 3]]))
    assert why_not(dialog) == ""
    typed(dialog, 2, 0, "0.5", end_with=None)       # a moment later, before the cell is left
    qtbot.waitUntil(lambda: why_not(dialog) == "Time values must be strictly increasing (row 3)")
    label = next(one for one in dialog.findChildren(QLabel) if theme.ERR_DARK in one.styleSheet())
    assert label.mapTo(dialog, QPoint()).y() >= grid(dialog).mapTo(dialog, QPoint(0, grid(dialog).height())).y()
    assert contrast(theme.ERR_DARK, theme.PANEL_BG) >= 4.5
    QTest.keyClick(QApplication.focusWidget(), ENTER)
    QTest.mouseClick(button(dialog, "OK"), LEFT)
    assert dialog.isVisible()
    for text, problem in (("x", "Data, row 3: Time [days] must be a number"),
                          ("", "Data, row 3: Time [days] needs a number"),
                          ("nan", "Row 3 must have a number for its time and for its value"), ("2", "")):
        typed(dialog, 2, 0, text)
        assert why_not(dialog) == problem


@pytest.mark.parametrize("of, problem", [
    (TimeSeries("Elm"), "Time series must have at least one row"),
    (TimeSeries("Elm", data=[[0, 1], [0, 2]]), "Time values must be strictly increasing (row 2)"),
    (Reservoir("Elm", bathymetry=[[1, 0], [1, 5]]), "Elevations must be strictly increasing"),
    (Reservoir("Elm", bathymetry=[[1, 0], [None, 5]]), "Bathymetry, row 2: Elevation must be a number"),
    (Splitter("Elm"), "Outlets must have at least one row"),
    (Splitter("Elm", outlets=[["Town", 0.8], ["Farm", 0.4]]),
     "Outlets: The shares add up to 1.2, and must not be more than 1"),
    (Splitter("Elm", outlets=[["Town", 0.8], ["town", 0.1]]),
     "Outlets, row 2 (town): Name is already used in row 1, even if capital letters differ"),
    (LookupTable("Elm", points=[[1, 0], [1, 5]]), "Points, row 2: Read at must not be the same as in row 1"),
    (Selector("Elm", cases=[["", "1"]]), "Cases, row 1, If: Formula is empty"),
])
def test_a_table_that_is_wrong_already_says_so_at_once(table_window, of, problem):
    dialog = table_window(of)
    assert why_not(dialog) == problem
    QTest.mouseClick(button(dialog, "Cancel"), LEFT)
    assert dialog.result() == QDialog.DialogCode.Rejected


def test_a_table_that_stays_wrong_is_not_taken(table_window):
    rain = TimeSeries("Rain", data=[[0, 1], [0, 2], [1, 3]])     # as a file can bring it
    dialog = table_window(rain)
    typed(dialog, 1, 1, "5")
    typed(dialog, 0, 0, "7")
    assert why_not(dialog) == "Time values must be strictly increasing (row 2)"
    typed(dialog, 0, 0, "-1")
    click_ok(dialog)
    assert rain.data == [[-1, 1], [0, 5], [1, 3]]

    dam = Reservoir("Dam", bathymetry=[[0, 0], [0, 1], [1, 5], [2, 9]])
    dialog = table_window(dam)
    typed(dialog, 0, 0, "-1")
    assert why_not(dialog) == ""
    typed(dialog, 3, 0, "1")
    assert why_not(dialog) == "Elevations must be strictly increasing"
    typed(dialog, 3, 0, "2")
    click_ok(dialog)
    assert dam.bathymetry == [[-1, 0], [0, 1], [1, 5], [2, 9]]


def test_a_formula_that_is_not_allowed(table_window):
    dialog = table_window(Selector("Pick", cases=[["Rain > 1", "2"]]), Constant("Rain"))
    assert why_not(dialog) == ""
    typed(dialog, 0, 1, "Snow")
    assert why_not(dialog) == "Cases, row 1, Then: Unknown element(s): Snow"
    typed(dialog, 0, 1, "Pick * 2")
    assert why_not(dialog) != ""
    typed(dialog, 0, 1, "Rain * 2")
    click_ok(dialog)


# ── Rows ──────────────────────────────────────────────────────────────────────

def test_clear_all_takes_every_row(table_window):
    dam = Reservoir("Dam", bathymetry=[[0, 0], [1, 5]])
    dialog = table_window(dam)
    QTest.mouseClick(button(dialog, "Clear all"), LEFT)
    assert cells(dialog) == [] and why_not(dialog) == ""
    assert not button(dialog, "Remove row").isEnabled() and not button(dialog, "Clear all").isEnabled()
    click_ok(dialog)
    assert dam.bathymetry == []

    dialog = table_window(TimeSeries("Rain", data=[[0, 1]]))
    QTest.mouseClick(button(dialog, "Clear all"), LEFT)
    assert why_not(dialog) == "Time series must have at least one row"


def test_a_new_row_of_a_series_has_the_next_time(table_window):
    rain   = TimeSeries("Rain", data=[[0, 4], [1, 5], [2.5, 6]])
    dialog = table_window(rain)
    table  = grid(dialog)

    def add_row() -> list[str]:
        """The new row, which is shown and has the keyboard's cell."""
        QTest.mouseClick(button(dialog, "Add row"), LEFT)
        last = table.rowCount() - 1
        assert (table.currentRow(), table.currentColumn()) == (last, 0)
        assert table.viewport().rect().contains(table.visualItemRect(table.item(last, 0)))
        return cells(dialog)[last]

    assert add_row() == ["3.5", "0"] and why_not(dialog) == ""
    click_ok(dialog)
    assert rain.data == [[0, 4], [1, 5], [2.5, 6], [3.5, 0]]

    dialog = table_window(rain)
    table  = grid(dialog)
    QTest.mouseClick(button(dialog, "Clear all"), LEFT)
    assert [add_row() for _ in range(20)] == [[str(n), "0"] for n in range(20)] and why_not(dialog) == ""
    typed(dialog, 19, 0, "40")      # the table as it stands counts, not the one of the element
    assert add_row() == ["41", "0"]
    typed(dialog, 20, 0, "noon")
    assert add_row() == ["0", "0"]

    # Any other table has the defaults of its columns
    dialog = table_window(LookupTable("Curve", points=[[5, 1], [7, 2]]))
    table  = grid(dialog)
    assert add_row() == ["0", "0"]


def test_enter_goes_to_the_cell_below(table_window):
    """And never to OK, also in the last row and in a cell that is not open."""
    dialog = table_window(TimeSeries("Rain", data=[[0, 1], [1, 2], [2, 3]]))
    table  = grid(dialog)
    QApplication.processEvents()
    assert table.hasFocus() and (table.currentRow(), table.currentColumn()) == (0, 0)
    table.setCurrentCell(0, 1)
    for row, text in enumerate("789"):
        assert (table.currentRow(), table.currentColumn()) == (row, 1)
        QTest.keyClicks(table, text)        # opens the cell
        QTest.keyClick(QApplication.focusWidget(), ENTER)
        QApplication.processEvents()
        assert dialog.isVisible() and table.hasFocus()
    assert (table.currentRow(), table.currentColumn()) == (2, 1)
    assert cells(dialog) == [["0", "7"], ["1", "8"], ["2", "9"]]
    table.setCurrentCell(0, 0)
    for row in (1, 2, 2):
        QTest.keyClick(table, ENTER)
        assert dialog.isVisible() and table.currentRow() == row


def press(key, *modifiers) -> None:
    """A key for the control that has the keyboard."""
    held = Qt.KeyboardModifier.NoModifier
    for modifier in modifiers:
        held |= modifier
    QTest.keyClick(QApplication.focusWidget(), key, held)
    QApplication.processEvents()


def keyboard_on(dialog) -> str:
    """The word on the button with the keyboard, or "table", or "cell" if one is open."""
    holder = QApplication.focusWidget()
    if holder is grid(dialog):
        return "table"
    return holder.text() if isinstance(holder, QPushButton) else "cell"


def place(dialog) -> tuple[int, int]:
    return grid(dialog).currentRow(), grid(dialog).currentColumn()


@pytest.fixture
def checks(monkeypatch) -> list:
    """The rows of each check of a table."""
    asked, table_problem = [], editing.table_problem

    def ask(graph, element_id, key, rows):
        asked.append([list(row) for row in rows])
        return table_problem(graph, element_id, key, rows)

    monkeypatch.setattr(editing, "table_problem", ask)
    return asked


@pytest.mark.parametrize("enter", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
@pytest.mark.parametrize("leaves_cell", [True, False])
def test_ok_is_reached_with_the_keyboard(window, edits, enter, leaves_cell):  # noqa: F811
    rain   = series(window, [[0, 1], [1, 2]])
    before = steps(window)
    keypad = [Qt.KeyboardModifier.KeypadModifier] if enter == Qt.Key.Key_Enter else []

    def with_ctrl_enter(dialog):
        press(Qt.Key.Key_Tab)
        press(Qt.Key.Key_7)
        assert keyboard_on(dialog) == "cell"
        if leaves_cell:
            press(ENTER)
            assert keyboard_on(dialog) == "table" and place(dialog) == (1, 1)
        press(enter, CTRL, *keypad)
        assert not dialog.isVisible() and dialog.is_changed

    in_table(window, with_ctrl_enter)
    assert rain.data == [[0, 7], [1, 2]] and edits == [([], "")] and steps(window) == before + 1

    def with_space(dialog):
        press(Qt.Key.Key_5)
        if leaves_cell:
            press(ENTER)
        press(Qt.Key.Key_Tab, CTRL)
        assert keyboard_on(dialog) == "Add row" and cells(dialog)[0][0] == "5"
        assert why_not(dialog) == "Time values must be strictly increasing (row 2)"
        press(enter, CTRL, *keypad)         # OK is off, and the button does not take the key
        assert dialog.isVisible() and len(cells(dialog)) == 2
        press(Qt.Key.Key_Backtab, SHIFT)
        assert keyboard_on(dialog) == "table"
        grid(dialog).setCurrentCell(0, 0)
        press(Qt.Key.Key_0)
        for word in ("Add row", "Remove row", "Clear all", "Import CSV", "Cancel", "OK"):
            press(Qt.Key.Key_Tab, *([CTRL] if word == "Add row" else []))
            assert keyboard_on(dialog) == word
        press(Qt.Key.Key_Space)
        assert not dialog.isVisible()

    edits.clear()
    in_table(window, with_space)
    assert rain.data == [[0, 7], [1, 2]] and edits == []        # the first time is 0 again

    def on_cancel(dialog):
        typed(dialog, 0, 1, "8")
        button(dialog, "Cancel").setFocus()
        press(enter, CTRL, *keypad)
        assert not dialog.isVisible()

    in_table(window, on_cancel)
    assert rain.data == [[0, 8], [1, 2]] and edits == [([], "")]


def test_tab_leaves_the_table_after_the_last_cell(table_window):
    dialog = table_window(TimeSeries("Rain", data=[[0, 1], [1, 2]]))
    visited = [place(dialog)]
    for _ in range(3):
        press(Qt.Key.Key_Tab)
        visited.append(place(dialog))
    assert visited == [(0, 0), (0, 1), (1, 0), (1, 1)] and keyboard_on(dialog) == "table"
    press(Qt.Key.Key_Tab)
    assert keyboard_on(dialog) == "Add row"
    press(Qt.Key.Key_Backtab, SHIFT)
    assert keyboard_on(dialog) == "table" and place(dialog) == (1, 1)
    for _ in range(3):
        press(Qt.Key.Key_Backtab, SHIFT)
    assert keyboard_on(dialog) == "table" and place(dialog) == (0, 0)
    press(Qt.Key.Key_Backtab, SHIFT)
    assert keyboard_on(dialog) == "OK"
    press(Qt.Key.Key_Tab)
    assert keyboard_on(dialog) == "table"

    # The same from an open cell, whose text is taken
    press(Qt.Key.Key_F2)
    press(Qt.Key.Key_Tab)
    assert keyboard_on(dialog) == "cell" and place(dialog) == (0, 1)
    typed(dialog, 1, 1, "6", end_with=Qt.Key.Key_Tab)
    assert keyboard_on(dialog) == "Add row" and cells(dialog)[1] == ["1", "6"]
    typed(dialog, 0, 0, "0.5", end_with=Qt.Key.Key_Backtab)
    assert keyboard_on(dialog) == "OK" and cells(dialog)[0] == ["0.5", "1"]
    typed(dialog, 0, 1, "9", end_with=None)
    press(Qt.Key.Key_Backtab, CTRL, SHIFT)
    assert keyboard_on(dialog) == "OK" and cells(dialog)[0] == ["0.5", "9"]

    # What is off is passed over, and a table without rows holds nothing
    QTest.mouseClick(button(dialog, "Clear all"), LEFT)
    grid(dialog).setFocus()
    order = []
    for _ in range(4):
        press(Qt.Key.Key_Tab)
        order.append(keyboard_on(dialog))
    assert order == ["Add row", "Import CSV", "Cancel", "table"]


@pytest.mark.parametrize("make, order", [
    (lambda: Reservoir("Dam", bathymetry=[[0, 0], [1, 5]]),
     ["Add row", "Remove row", "Clear all", "Import CSV", "Preview", "Cancel", "OK", "table"]),
    (lambda: RainGenerator("Gen"), ["Cancel", "OK", "table"]),
])
def test_the_order_of_the_controls(table_window, make, order):
    dialog = table_window(make())
    press(Qt.Key.Key_Tab, CTRL)
    visited = [keyboard_on(dialog)]
    while len(visited) < len(order):
        press(Qt.Key.Key_Tab)
        visited.append(keyboard_on(dialog))
    assert visited == order


def test_the_tooltip_of_ok_names_its_key(table_window):
    dialog = table_window(TimeSeries("Rain", data=[[0, 1]]))
    assert button(dialog, "OK").toolTip() == "OK (Ctrl+Enter)\nSet the table and close the window"


def test_the_keys_with_ctrl_while_names_are_offered(table_window):
    pick = Selector("Pick", cases=[["t > 1", "2"]])
    dialog = table_window(pick, Constant("Rain", value=1.0))

    def offer():
        typed(dialog, 0, 1, "Rai", end_with=None)
        popup = QApplication.activePopupWidget()
        assert popup is not None
        return popup

    popup = offer()
    QTest.keyClick(popup, Qt.Key.Key_Tab, CTRL)
    assert keyboard_on(dialog) == "Add row" and cells(dialog)[0][1] == "Rai"
    popup = offer()
    QTest.keyClick(popup, Qt.Key.Key_Down)
    assert popup.currentIndex().data() == "Rain"
    QTest.keyClick(popup, ENTER, CTRL)      # puts the chosen name in, and is OK
    assert not dialog.isVisible() and pick.cases == [["t > 1", "Rain"]]


def test_a_letter_does_not_check_the_whole_table(qtbot, table_window, checks):
    rain   = TimeSeries("Rain", data=[[0, 1], [1, 2], [2, 3]])
    dialog = table_window(rain)
    table  = grid(dialog)
    checks.clear()
    table.setCurrentCell(0, 0)
    for letter in "123456":
        press(getattr(Qt.Key, f"Key_{letter}"))
    assert keyboard_on(dialog) == "cell" and checks == [] and why_not(dialog) == ""
    qtbot.waitUntil(lambda: why_not(dialog) == "Time values must be strictly increasing (row 2)")
    assert len(checks) == 1 and checks[0][0] == [123456, 1]

    # A cell that is left is checked at once, and only if a check is owed
    press(ENTER)
    assert len(checks) == 1
    typed(dialog, 0, 0, "0.5")
    assert len(checks) == 2 and why_not(dialog) == ""
    typed(dialog, 0, 0, "77", end_with=None)
    press(ESCAPE)
    assert why_not(dialog) == "" and checks[-1][0] == [0.5, 1]

    # Neither Ctrl+Enter nor a click on OK takes what was not checked
    for act in (lambda: press(ENTER, CTRL), lambda: button(dialog, "OK").click(),
                lambda: QTest.mouseClick(button(dialog, "OK"), LEFT)):
        typed(dialog, 0, 0, "0.5")
        checks.clear()
        typed(dialog, 0, 0, "9", end_with=None)
        assert checks == [] and why_not(dialog) == ""
        act()
        assert dialog.isVisible() and rain.data == [[0, 1], [1, 2], [2, 3]] and len(checks) == 1
        assert why_not(dialog) == "Time values must be strictly increasing (row 2)"

    # A wrong table that was made right within the moment is taken
    typed(dialog, 0, 0, "0.25", end_with=None)
    checks.clear()
    press(ENTER, CTRL)
    assert not dialog.isVisible() and rain.data[0] == [0.25, 1] and len(checks) == 1


def test_a_name_is_offered_in_a_cell_with_a_formula(table_window):
    dialog = table_window(Selector("Pick", cases=[["t > 1", "2"], ["t > 0", "1"]]), Constant("Rainfall"))
    typed(dialog, 0, 1, "Rai", end_with=None)
    offered = QApplication.activePopupWidget()
    assert offered is not None
    QTest.keyClick(offered, Qt.Key.Key_Down)
    QTest.keyClick(offered, ENTER)
    assert QApplication.focusWidget().text() == "Rainfall"
    QTest.keyClick(QApplication.focusWidget(), ENTER)
    QApplication.processEvents()
    assert cells(dialog)[0][1] == "Rainfall" and grid(dialog).currentRow() == 1 and dialog.isVisible()


@pytest.mark.parametrize("kind", KINDS)
def test_the_window_shows_twelve_rows_and_all_columns(real_font, table_window, kind):
    of = KINDS[kind][0]()
    dialog = table_window(of)
    QApplication.processEvents()
    table = grid(dialog)
    assert table.viewport().height() >= 12 * table.rowHeight(0)
    assert table.horizontalScrollBar().maximum() == 0
    assert dialog.width() <= 1000 and dialog.height() <= 660       # of 1024 x 700, with a frame
    for one in dialog.findChildren(QPushButton):
        assert one.width() >= one.sizeHint().width() and one.parentWidget().rect().contains(one.geometry()), one.text()
    height = table.height()
    dialog.resize(dialog.width() + 200, dialog.height() + 200)
    QApplication.processEvents()
    assert table.height() == height + 200
    dialog.resize(dialog.minimumSizeHint())
    QApplication.processEvents()
    assert table.horizontalScrollBar().maximum() == 0


def test_the_widths_come_from_the_theme(qtbot, table_window, monkeypatch):
    assert (theme.TABLE_WINDOW_W, theme.TABLE_WINDOW_W_WIDE, theme.BOX_W_MIN) == (480, 640, 80)
    monkeypatch.setattr(table_window_module, "TABLE_WINDOW_W", 801)      # wider than its buttons
    monkeypatch.setattr(table_window_module, "TABLE_WINDOW_W_WIDE", 902)
    monkeypatch.setattr(field_form, "BOX_W_MIN", 93)
    numbers, formulas = table_window(TimeSeries("Rain", data=[[0, 1]])), table_window(Selector("Pick", cases=[["1", "2"]]))
    assert (numbers.width(), formulas.width(), grid(numbers).minimumWidth()) == (801, 902, 93)
    form = field_form.FieldForm(WaterStore("Lake"))
    qtbot.addWidget(form)
    boxes = form.findChildren(NumberBox)
    assert boxes and {one.minimumWidth() for one in boxes} == {93}


def test_twelve_months_fit_below_headings_of_several_lines(look, table_window):
    dialog = table_window(RainGenerator("Rain"))
    QApplication.processEvents()
    table = grid(dialog)
    assert table.horizontalHeader().height() > 2 * table.rowHeight(0)
    assert table.verticalScrollBar().maximum() == 0 and dialog.height() <= 660


def test_an_outlet_keeps_its_links_when_its_row_gets_another_name(window, boxes, edits):  # noqa: F811
    show(window, Splitter("Weir", outlets=[["Town", 0.2], ["Farm", 0.3]]), TimeHistoryResult("Chart"),
         Expression("X", "Weir.Town * 2"))
    graph, weir = window._graph, element(window, "Weir")
    editing.link(graph, weir.id, "Town", element(window, "Chart").id, "series_1")
    window._after_edit()
    select(window, ("Weir",))
    in_table(window, lambda dialog: (typed(dialog, 0, 0, "City"), click_ok(dialog)), "outlets")
    assert weir.outlets == [["City", 0.2], ["Farm", 0.3]]
    assert element(window, "X").formula == "Weir.City * 2" and len(graph.connections) == 2
    assert edits == [([], "")]
    assert_in_step(window)

    def take_out(dialog):       # and put an outlet of the same name in: it is another one
        QTest.mouseClick(button(dialog, "Remove row"), LEFT)
        QTest.mouseClick(button(dialog, "Remove row"), LEFT)
        for row, (name, share) in enumerate((("City", "0.2"), ("Farm", "0.3"))):
            QTest.mouseClick(button(dialog, "Add row"), LEFT)
            typed(dialog, row, 0, name)
            typed(dialog, row, 1, share)
        click_ok(dialog)

    edits.clear()
    boxes.replies = [OK]        # the window tells of the links
    in_table(window, take_out, "outlets")
    (links, _), = edits
    assert sorted(links) == ["Weir.City → Chart", "Weir.City → X"]


# ── What can stand in a cell ──────────────────────────────────────────────────

def put_in(dialog, *rows) -> None:
    """Put these texts into the table in place of its rows."""
    QTest.mouseClick(button(dialog, "Clear all"), LEFT)
    for r, row in enumerate(rows):
        QTest.mouseClick(button(dialog, "Add row"), LEFT)
        for c in range(grid(dialog).columnCount()):
            grid(dialog).item(r, c).setText(row[c] if c < len(row) else "")


@pytest.mark.parametrize("make, rows, problem", [
    (lambda: TimeSeries("A", data=[[0, 1]]), [("0", "1"), ("1", "12,5"), ("2", "abc")],
     "Data, row 2: Value must be a number"),
    (lambda: TimeSeries("A", data=[[0, 1]]), [("0", "1"), ("1", "2"), ("x", "3")],
     "Data, row 3: Time [days] must be a number"),
    (lambda: TimeSeries("A", data=[[0, 1]]), [("0", "1"), ("1", " ")], "Data, row 2: Value needs a number"),
    (lambda: TimeSeries("A", data=[[0, 1]]), [("0", "1"), ("1", "nan")],
     "Row 2 must have a number for its time and for its value"),
    (lambda: TimeSeries("A", data=[[0, 1]]), [("0", "1"), ("5", "1"), ("4", "1")],
     "Time values must be strictly increasing (row 3)"),
    (lambda: Reservoir("A"), [("0", "0"), ("1", "abc"), ("2", "9")], "Bathymetry, row 2: Volume must be a number"),
    (lambda: Reservoir("A"), [("0", "0"), ("1", "5", "1 000"), ("2", "9")],
     "Bathymetry, row 2: Area must be a number"),
    (lambda: Reservoir("A"), [("0", "0"), ("", "5"), ("2", "9")], "Bathymetry, row 2: Elevation needs a number"),
    (lambda: Reservoir("A"), [("0", "0", "nan"), ("1", "5")], "Bathymetry, row 1: Area must be a number"),
])
def test_a_row_that_cannot_be_read_is_named(table_window, make, rows, problem):
    """By the number that the table shows for it."""
    dialog = table_window(make())
    put_in(dialog, *rows)
    assert why_not(dialog) == problem
    assert all(grid(dialog).verticalHeaderItem(r) is None for r in range(len(rows)))


def test_spaces_around_a_number_and_cells_that_can_be_empty(table_window):
    rain, lake = TimeSeries("A", data=[[5, 5]]), Reservoir("A")
    dialog = table_window(rain)
    put_in(dialog, ("0", "1"), (" 1 ", "2e3"))
    click_ok(dialog)
    assert rain.data == [[0.0, 1.0], [1.0, 2000.0]]
    dialog = table_window(lake)
    put_in(dialog, ("0", "0", "4"), ("2", "9", " "))
    click_ok(dialog)
    assert lake.bathymetry == [[0.0, 0.0, 4.0], [2.0, 9.0]]


@pytest.mark.parametrize("gap", [None, float("nan")], ids=["none", "nan"])
def test_a_curve_with_gaps_opens(table_window, gap):
    curve = [[0, 0, gap], [1, 5, gap], [2, 9]]
    lake  = Reservoir("A", bathymetry=copy.deepcopy(curve))
    dialog = table_window(lake)
    assert [row[2] for row in cells(dialog)] == ["", "", ""]
    click_ok(dialog)
    assert repr(lake.bathymetry) == repr(curve)     # nan is not equal to nan


def test_an_edited_curve_with_gaps_is_stored_without_them(table_window):
    lake = Reservoir("A", bathymetry=[[0, 0, float("nan")], [1, 5]])
    dialog = table_window(lake)
    typed(dialog, 1, 1, "6")
    click_ok(dialog)
    assert lake.bathymetry == [[0, 0], [1, 6]]


def test_a_series_with_a_third_column_opens(table_window):
    dialog = table_window(TimeSeries("A", data=[[0, 1, "dry"], [1, 2, "wet"]]))
    assert why_not(dialog) == "" and cells(dialog) == [["0", "1"], ["1", "2"]]


# ── CSV files ─────────────────────────────────────────────────────────────────

@pytest.fixture
def import_text(tmp_path, boxes):
    """Import a CSV file with this text by the button, and return the boxes after it."""
    def run(dialog, text, *replies):
        path = tmp_path / "data.csv"
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        boxes.shown.clear()
        boxes.replies = [path, *replies]
        QTest.mouseClick(button(dialog, "Import CSV"), LEFT)
        assert boxes.replies == [] and boxes.shown[0] == ("Import CSV", "")
        return boxes.shown[1:]
    return run


SERIES = lambda: TimeSeries("Rain", data=[[5, 5], [6, 6]])
LAKE   = lambda: Reservoir("Lake", bathymetry=[[5, 5], [6, 6]])


@pytest.mark.parametrize("header", [
    "", "Time,Value\n", '"Time (d)","Rain, mm"\n', "Day,\n", "\ufeffTime,Value\n"])
def test_a_csv_file_fills_the_table(table_window, import_text, header):
    """In place of the rows that were there. Those of a series are put in the order of their times."""
    rain = SERIES()
    dialog = table_window(rain)
    assert import_text(dialog, header + "2,0.1\n0,12.5\n\n1, 7\n,\n") == []
    assert cells(dialog) == [["0", "12.5"], ["1", "7"], ["2", "0.1"]]
    click_ok(dialog)
    assert rain.data == [[0, 12.5], [1, 7], [2, 0.1]]


def test_exported_hourly_results_as_data(table_window, qtbot, boxes, tmp_path):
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

    rain = SERIES()
    dialog = table_window(rain)
    boxes.replies = [tmp_path / "results.csv"]
    QTest.mouseClick(button(dialog, "Import CSV"), LEFT)
    click_ok(dialog)
    assert run(copy.deepcopy(rain))[1] == shown


@pytest.mark.parametrize("header", ["", "Elevation,Volume,Area\n"])
def test_a_csv_file_fills_a_curve(table_window, import_text, header):
    lake = LAKE()
    dialog = table_window(lake)
    assert import_text(dialog, header + "0,0,\n5,100,20.5\n,,\n") == []
    assert cells(dialog) == [["0", "0", ""], ["5", "100", "20.5"]]
    assert import_text(dialog, "0,0\n5,100\n") == []
    assert cells(dialog) == [["0", "0", ""], ["5", "100", ""]]
    click_ok(dialog)
    assert lake.bathymetry == [[0, 0], [5, 100]]


def test_a_csv_file_with_points_and_with_one_column(table_window, import_text):
    dialog = table_window(LookupTable("Curve", points=[[7, 7]]))
    assert import_text(dialog, "Stage,Flow\n3,80\n0,0\n1.5,20\n") == []
    assert cells(dialog) == [["3", "80"], ["0", "0"], ["1.5", "20"]]       # as in the file
    dialog = table_window(Routing("Reach", method="unit_hydrograph"))
    assert import_text(dialog, "Share\n1\n3\n1\n") == []
    assert cells(dialog) == [["1"], ["3"], ["1"]] and why_not(dialog) == ""


def test_the_same_rows_from_a_file_are_no_change(table_window, import_text):
    dialog = table_window(SERIES())
    assert import_text(dialog, "5,5\n6,6\n") == []
    click_ok(dialog)
    assert not dialog.is_changed


@pytest.mark.parametrize("make, text, rows, message", [
    (SERIES, "Time,Value\n0,1\n1,\n2,x\n3,4\n", 2,
     "2 rows were left out, because a number in them is missing or cannot be read."),
    (SERIES, 'Time,Value\n0,1\n1,"12,5"\n', 1,
     "1 row was left out, because a number in it is missing or cannot be read."),
    (SERIES, "Time,Value\n0,1\nNA,NA\n2,NA\n", 1,
     "2 rows were left out, because a number in them is missing or cannot be read."),
    (SERIES, "0,x\n1,2\n", 1,       # has a number, so it is no header
     "1 row was left out, because a number in it is missing or cannot be read."),
    (LAKE, "Elevation,Volume,Area\n0,0,1\n1,?,2\n2,9,?\n3,12,4\n", 2,
     "2 rows were left out, because a number in them is missing or cannot be read."),
])
def test_an_import_tells_what_was_left_out(table_window, import_text, make, text, rows, message):
    dialog = table_window(make())
    assert import_text(dialog, text, OK) == [("Rows Left Out", message)]
    assert grid(dialog).rowCount() == rows and why_not(dialog) == ""


NEEDED = {
    SERIES: "the columns Time [days] and Value",
    LAKE: "the columns Elevation, Volume and Area (optional)"}
NO_NUMBERS = "No row of the file has the numbers that are needed."
SEMICOLONS = "The file has semicolons between its columns."
EXCEL = "This is an Excel file. Save its sheet as a CSV file first."


def dates(one):
    return (f"The file has dates, such as {one}, where a number is needed. "
            "Write a time as the number of days since the start date.")


@pytest.mark.parametrize("make", [SERIES, LAKE], ids=["series", "curve"])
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
def test_a_file_that_cannot_be_read_changes_nothing(table_window, import_text, make, content, wrong):
    """It says what is wrong, where that is known, and what the file has to look like."""
    dialog = table_window(make())
    assert import_text(dialog, content, OK) == [("Import Error", (
        f"{wrong}\n\nA CSV file for this table has {NEEDED[make]}, in this order, with commas between them. "
        "Decimals have a point, and there is at most one line of headings above the numbers."))]
    assert cells(dialog)[0][:2] == ["5", "5"] and grid(dialog).rowCount() == 2


def test_a_file_that_is_not_there(table_window, boxes, tmp_path):
    dialog = table_window(SERIES())
    boxes.replies = [tmp_path / "gone.csv", OK]
    QTest.mouseClick(button(dialog, "Import CSV"), LEFT)
    assert boxes.shown[-1] == ("Import Error", "The file could not be opened: No such file or directory")
    boxes.replies = [""]        # Cancel
    QTest.mouseClick(button(dialog, "Import CSV"), LEFT)
    assert cells(dialog) == [["5", "5"], ["6", "6"]]


def test_a_file_that_is_not_in_unicode(table_window, import_text):
    """As Excel saves a CSV file: only the heading has letters that are no ASCII."""
    dialog = table_window(LAKE())
    assert import_text(dialog, "Elevation,Volume,Area (m²)\n0,0,1\n5,9,2\n".encode("cp1252")) == []
    assert cells(dialog) == [["0", "0", "1"], ["5", "9", "2"]]


# ── The curves of a reservoir ─────────────────────────────────────────────────

def test_the_curves_of_a_reservoir_are_previewed(table_window, boxes):
    """As the table stands in the window, before OK."""
    dialog = table_window(Reservoir("Dam", volume_units="ML", bathymetry=[[1, 5], [0, 0]]))
    typed(dialog, 0, 1, "8")

    def axes_of(preview):
        assert preview.windowTitle() == "Bathymetry Curve Preview"
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        return preview.findChild(FigureCanvasQTAgg).figure.axes

    def without_areas(preview):
        (curve,) = axes_of(preview)
        assert curve.get_xlabel() == "Volume (ML)" and curve.lines[0].get_xydata().tolist() == [[0, 0], [8, 1]]

    def click():
        QTest.mouseClick(button(dialog, "Preview"), LEFT)

    in_dialog(click, without_areas)
    typed(dialog, 0, 2, "20")
    typed(dialog, 1, 2, "10")
    curves = []
    in_dialog(click, lambda preview: curves.extend(axes_of(preview)))
    assert [one.get_xlabel() for one in curves] == ["Volume (ML)", "Area (m²)"]
    assert curves[1].lines[0].get_xydata().tolist() == [[10, 0], [20, 1]]
    assert dialog.isVisible()

    typed(dialog, 0, 1, "x")
    boxes.replies = [OK]
    click()
    assert boxes.shown == [("No Preview", "Bathymetry, row 1: Volume must be a number")]
    QTest.mouseClick(button(dialog, "Remove row"), LEFT)
    QTest.mouseClick(button(dialog, "Clear all"), LEFT)
    boxes.replies = [OK]
    click()
    assert boxes.shown[1:] == [("No Data", "Enter at least 2 rows with Elevation and Volume values first.")]


# ── A long table ──────────────────────────────────────────────────────────────

def test_a_series_of_100_000_rows(window, edits):  # noqa: F811
    series(window, [[n / 24, 1.0] for n in range(100_000)])
    taken = {}

    def timed(what, act):
        start = time.perf_counter()
        act()
        taken[what] = time.perf_counter() - start

    def change(dialog):
        QApplication.processEvents()
        taken["open"] = time.perf_counter() - start
        timed("cell", lambda: typed(dialog, 7, 1, "5"))
        timed("OK", lambda: click_ok(dialog))
        ended.append(time.perf_counter())

    ended = []
    start = time.perf_counter()
    in_table(window, change, "data")
    taken["OK"] += time.perf_counter() - ended[0]
    assert element(window, "Rain").data[7] == [7 / 24, 5] and edits == [([], "")]
    print({what: f"{1000 * one:.0f} ms" for what, one in taken.items()})
    assert max(taken["open"], taken["OK"]) < 3, taken       # about one second, on a machine with nothing else to do


def look_of(dialog) -> dict:
    """All that a table shows."""
    table = grid(dialog)
    items = [[table.item(r, c) for c in range(table.columnCount())] for r in range(table.rowCount())]
    model = table.model()
    return {
        "texts":    [[item.text() for item in row] for row in items],
        "kinds":    [[type(item) for item in row] for row in items],
        "tooltips": [[item.toolTip() for item in row] for row in items],
        "labels":   [model.headerData(r, Qt.Orientation.Vertical) for r in range(table.rowCount())],
        "current":  (table.currentRow(), table.currentColumn()),
        "selected": [(index.row(), index.column()) for index in table.selectedIndexes()],
        "scrolled": (table.verticalScrollBar().value(), table.verticalScrollBar().maximum()),
        "open":     table.state(),
        "heights":  (table.horizontalHeader().height(), table.rowHeight(0)),
        "remove":   button(dialog, "Remove row").isEnabled(),
        "clear":    button(dialog, "Clear all").isEnabled(),
    }


def assert_as_built_anew(dialog, current) -> None:
    """The table is the same as if every cell was made again from the rows, with this row chosen."""
    QApplication.processEvents()
    shown, editor = look_of(dialog), dialog._editor
    assert editor._before is None and len(editor.old_rows()) == len(editor.rows())
    assert shown["current"] == ((current, 0) if current >= 0 else (-1, -1))
    editor._show_rows(current=current)
    QApplication.processEvents()
    assert shown == look_of(dialog)


LONG_TABLES = {
    "TimeSeries": lambda n: TimeSeries("Elm", data=[[r, r / 2] for r in range(n)]),
    "Reservoir":  lambda n: Reservoir("Elm", bathymetry=[[r, r * 2.5] if r % 2 else [r, r * 2.5, r] for r in range(n)]),
    "Selector":   lambda n: Selector("Elm", cases=[[f"t > {n - r}", f"{r} + 1"] for r in range(n)]),
}


@pytest.mark.parametrize("make", LONG_TABLES.values(), ids=LONG_TABLES)
@pytest.mark.parametrize("count", [0, 1, 12, 40])
def test_a_row_is_added_as_if_the_table_was_built_anew(table_window, make, count):
    dialog = table_window(make(count))
    for n in range(count, count + 2):
        before = [list(row) for row in dialog._editor.rows()]
        QTest.mouseClick(button(dialog, "Add row"), LEFT)
        assert dialog._editor.rows()[:-1] == before and dialog._editor.old_rows()[-1] is None
        table = grid(dialog)
        assert table.viewport().rect().contains(table.visualItemRect(table.item(n, 0)))
        assert_as_built_anew(dialog, n)


@pytest.mark.parametrize("make", LONG_TABLES.values(), ids=LONG_TABLES)
@pytest.mark.parametrize("count, row", [(1, 0), (2, 1), (13, 0), (40, 0), (40, 20), (40, 39)])
def test_a_row_is_removed_as_if_the_table_was_built_anew(table_window, make, count, row):
    dialog = table_window(make(count))
    old    = [list(cells) for cells in dialog._editor.rows()]
    grid(dialog).setCurrentCell(row, 1)
    QTest.mouseClick(button(dialog, "Remove row"), LEFT)
    assert dialog._editor.rows() == old[:row] + old[row + 1:]
    assert dialog._editor.old_rows() == [n for n in range(count) if n != row]
    assert_as_built_anew(dialog, min(row, count - 2))


@pytest.mark.parametrize("word", ["Add row", "Remove row"])
@pytest.mark.parametrize("by_mouse", [True, False])
@pytest.mark.parametrize("at", [0, 1])
def test_a_cell_that_is_typed_in_is_closed_by_a_row(table_window, word, by_mouse, at):
    """Its value counts, and each cell that was typed in is written as its value is: 5.0 as "5"."""
    dialog = table_window(TimeSeries("Rain", data=[[0, 1], [1, 2], [2, 3]]))
    typed(dialog, 2, 1, "7.50")
    typed(dialog, at, 1, "5.0", end_with=None)
    changed = []
    grid(dialog).itemChanged.connect(changed.append)
    if by_mouse:
        QTest.mouseClick(button(dialog, word), LEFT)        # which takes the keyboard, and so ends the cell
    else:
        button(dialog, word).click()
    assert len(changed) == by_mouse
    rows = [[0, 1], [1, 2], [2, 7.5]]
    rows[at][1] = 5
    if word == "Add row":
        rows.append([3, 0])
    else:
        del rows[at]
    assert dialog._editor.rows() == rows
    assert cells(dialog) == [[f"{cell:g}" for cell in row] for row in rows]
    assert_as_built_anew(dialog, 3 if word == "Add row" else at)


def test_a_row_is_added_and_removed_fast_in_a_long_table(table_window):
    """Next to building the table anew, timed here side by side. (The check of all rows after it is not counted.)"""
    dialog = table_window(TimeSeries("Rain", data=[[n / 24, 1.0] for n in range(100_000)]))
    editor = dialog._editor
    editor._store = lambda rows: None

    def best_of_three(act) -> float:
        taken = []
        for _ in range(3):
            start = time.perf_counter()
            act()
            taken.append(time.perf_counter() - start)
        return min(taken)

    built = best_of_three(lambda: editor._show_rows(current=50_000))
    taken = {word: best_of_three(button(dialog, word).click) for word in ("Remove row", "Add row")}
    assert len(editor.rows()) == grid(dialog).rowCount() == 100_000
    assert max(taken.values()) < built / 5, (built, taken)
