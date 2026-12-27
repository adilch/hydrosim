"""
Formulas among the fields of an element, in a line of their own or in a table: their
colours, the names that are offered while one is typed, and what is refused.
"""
import pytest
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QTableWidget, QWidget

from hydrosim.gui.dialogs.field_dialog import FieldDialog, FieldForm
from hydrosim.gui.styles.theme import SYNTAX_ELEM, SYNTAX_FN, SYNTAX_NUM
from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, Pool, Selector, Splitter, Switch
from hydrosim.model.graph import ModelGraph
from tests.test_gui.conftest import LEFT, assert_in_step, edit, element, state
from tests.test_gui.test_catalogue import (  # noqa: F401  (fixtures too)
    add_row, cells, dialog_of, open_cell, reason, type_into,
)
from tests.test_gui.test_undo import undo

CASES = [["Dam < 20", "0"], ["Dam < 50 and Rain > 0", "Rain * 2"]]


def others():
    """What a formula can name. Weir and Dam have several outputs."""
    return (Constant("Rain"), Constant("Rain_gauge"), Constant("Snow"), Pool("Dam"),
            Splitter("Weir", outlets=[["Town", 0.5]]))


def pick(cases=CASES, otherwise="10.5"):
    return Selector("Pick", cases=cases, otherwise=otherwise)


def model_of_others():
    graph = ModelGraph()
    for one in others():
        graph.add_element(one)
    return graph


def table_of(dialog):
    return dialog.findChild(QTableWidget)


def offered():
    """The names that are offered now, or None if there is no list."""
    popup = QApplication.activePopupWidget()
    if popup is None:
        return None
    return [popup.model().index(row, 0).data() for row in range(popup.model().rowCount())]


def key(qtbot, *keys):
    """Press keys where the keyboard is: in an open list, or else in what has the focus."""
    for one in keys:
        goes_to = QApplication.activePopupWidget() or QApplication.focusWidget()
        assert goes_to is not None      # or Qt would wait for ever
        qtbot.keyClick(goes_to, one)


@pytest.fixture(autouse=True)
def the_keyboard_comes_back(qapp):
    """
    To the window after a list was open, as on Windows, where it never leaves it. The
    offscreen platform gives it to the list, and leaves it there when the list is closed.
    """
    class Watch(QObject):
        window = None

        def eventFilter(self, widget, event):
            if isinstance(widget, QWidget) and widget.windowType() == Qt.WindowType.Popup:
                if event.type() == QEvent.Type.Show:
                    self.window = QApplication.activeWindow()
                elif event.type() == QEvent.Type.Hide and self.window is not None:
                    QTimer.singleShot(0, self.window.activateWindow)
            return False

    watch = Watch()
    qapp.installEventFilter(watch)
    yield
    qapp.removeEventFilter(watch)


# ── What is seen ──────────────────────────────────────────────────────────────

def colours_of(widget, rect=None):
    """Which of the colours of a formula there are among the pixels."""
    image = (widget.grab(rect) if rect else widget.grab()).toImage()
    found = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
    return [colour for colour in (SYNTAX_ELEM, SYNTAX_NUM, SYNTAX_FN) if colour.lower() in found]


def test_formulas_have_the_colours_of_the_expression_dialog(real_font, dialog_of, qtbot):
    dialog = dialog_of(pick([["rain", "77"], ["max", "t"]], otherwise="RAIN"), *others())
    table  = table_of(dialog)
    table.setCurrentCell(-1, -1)

    def cell(row, column):
        return colours_of(table.viewport(), table.visualItemRect(table.item(row, column)))

    assert (cell(0, 0), cell(0, 1), cell(1, 0), cell(1, 1)) == ([SYNTAX_ELEM], [SYNTAX_NUM], [SYNTAX_FN], [])
    assert colours_of(dialog._form._editors["otherwise"]) == [SYNTAX_ELEM]

    editor = open_cell(qtbot, table, 0, 1)      # and they follow what is typed
    type_into(qtbot, editor, "snow")
    assert colours_of(editor) == [SYNTAX_ELEM]


def test_a_long_formula_can_be_read_in_full(real_font, dialog_of):
    """Not all of it has room in the cell. The marks < and & are no commands to the box with the text."""
    long = "Rain < 2 and " * 30 + "Dam > 3"
    dialog = dialog_of(pick([[long, "0"]], otherwise=long + " <b>"), *others())
    line = dialog._form._editors["otherwise"]
    for shown, text in ((table_of(dialog).item(0, 0).toolTip(), long), (line.toolTip(), long + " <b>")):
        assert text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") in shown
    line.setText("Rain > 1")
    assert "Rain &gt; 1" in line.toolTip()
    line.setText("")
    assert line.toolTip() == ""


@pytest.mark.parametrize("width", [300, 640])
def test_a_long_formula_stays_in_its_cell(real_font, qtbot, width):
    """Dots stand for what has no room. Bold letters can be wider than others."""
    form = FieldForm(pick([["Rain < 2 and " * 30, "0"], ["Rain", "0"]]), model_of_others())
    qtbot.addWidget(form)
    form.resize(width, 400)
    form.show()
    table = form.findChild(QTableWidget)
    table.setAlternatingRowColors(False)

    def drawn(row, column):
        room = table.visualItemRect(table.item(row, column))
        return table.viewport().grab(room).toImage()

    assert drawn(0, 1) == drawn(1, 1)
    image  = drawn(0, 0)
    inked  = [x for x in range(image.width())
              if len({image.pixel(x, y) for y in range(image.height())}) > 1]
    assert image.width() * 0.75 < inked[-1] < image.width() - 5
    dots = [x for x in inked if x > inked[-1] - 3]
    assert all(image.pixel(x, y) == image.pixel(0, 0) for x in dots for y in range(image.height() // 2 - 2))


def test_a_formula_that_is_far_too_long(real_font, dialog_of, qtbot):
    """It is refused and has no colours, for which Qt would need seconds. It can be shortened."""
    dialog = dialog_of(pick([["1", "2"]]), *others())
    line, long = dialog._form._editors["otherwise"], "7 +" + " " * 9_996 + "1"
    line.setText("1" + long)
    assert colours_of(line) == [] and reason(dialog).startswith("Otherwise: The formula is too long")
    line.setText(long)
    line.setCursorPosition(0)
    assert colours_of(line) == [SYNTAX_NUM] and dialog._ok_btn.isEnabled()

    editor = open_cell(qtbot, table_of(dialog), 0, 1)
    editor.selectAll()
    editor.insert("Rain + " * 30_000 + "1")
    key(qtbot, Qt.Key.Key_Return)
    dialog.grab()
    assert reason(dialog).startswith("Cases, row 1, Then: The formula is too long")
    table_of(dialog).item(0, 1).setText("3")
    assert dialog._ok_btn.isEnabled()


def test_the_window_has_room_for_two_formulas(real_font, dialog_of):
    table = table_of(dialog_of(pick(), *others()))
    assert table.columnWidth(0) > 230 and table.columnWidth(1) > 230


# ── Names while a formula is typed ────────────────────────────────────────────

def go_to_line(dialog, qtbot):
    """Give the keyboard to the formula below the table."""
    line = dialog._form._editors["otherwise"]
    dialog.activateWindow()
    line.setFocus()
    qtbot.waitUntil(line.hasFocus)
    return line


@pytest.fixture(params=["cell", "line"])
def typing(request, dialog_of, qtbot):
    """A box in which a formula is typed, in the table and below it, and what the form has for it."""
    dialog = dialog_of(pick([["1", "2"]]), *others())
    if request.param == "cell":
        editor = open_cell(qtbot, table_of(dialog), 0, 1)
        return editor, lambda: dialog._form.values()["cases"][0][1]
    return go_to_line(dialog, qtbot), lambda: dialog._form.values()["otherwise"]


@pytest.mark.parametrize("typed, names", [
    ("ra", ["Rain", "Rain_gauge"]), ("2 * RAIN_", ["Rain_gauge"]), ("weir.", ["Weir.Town", "Weir.remainder"]),
    ("max(1, sn", ["Snow"]), ("dam.st", ["Dam.storage"]),
    ("rain_gauge", None),           # is there already
    ("Pi", None),                   # not the element itself
    ("Rain + ", None), ("2r", None), ("x.ra", None), ("zz", None), ("", None),
])
def test_names_are_offered(typing, qtbot, typed, names):
    editor, _ = typing
    type_into(qtbot, editor, "1")
    key(qtbot, Qt.Key.Key_Backspace)
    qtbot.keyClicks(editor, typed)
    assert offered() == names


@pytest.mark.parametrize("chosen_with", [Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, None])
def test_a_name_is_chosen(typing, qtbot, chosen_with):
    """With the keyboard or the mouse. It counts at once, and typing goes on behind it."""
    editor, value = typing
    type_into(qtbot, editor, "2 * r")
    key(qtbot, Qt.Key.Key_Down, Qt.Key.Key_Down)
    popup = QApplication.activePopupWidget()
    if chosen_with:
        key(qtbot, chosen_with)
    else:
        spot = popup.visualRect(popup.model().index(1, 0)).center()
        qtbot.mouseClick(popup.viewport(), LEFT, pos=spot)
    assert offered() is None and editor.isVisible() and editor.hasFocus()
    assert editor.text() == value() == "2 * Rain_gauge"
    qtbot.keyClicks(editor, " + 1")
    assert value() == "2 * Rain_gauge + 1"


def test_nothing_is_offered_within_a_word(typing, qtbot):
    editor, _ = typing
    type_into(qtbot, editor, "gauge")
    editor.setCursorPosition(0)
    qtbot.keyClicks(editor, "Ra")
    assert editor.text() == "Ragauge" and offered() is None


def test_escape_closes_the_list_first(typing, qtbot):
    editor, value = typing
    before = value()
    type_into(qtbot, editor, "ra")
    key(qtbot, Qt.Key.Key_Escape)
    assert offered() is None and editor.isVisible() and value() == "ra"
    if isinstance(editor.window(), FieldDialog) and editor.parentWidget().parentWidget() is table_of(editor.window()):
        key(qtbot, Qt.Key.Key_Escape)       # as in any other cell
        assert value() == before


@pytest.mark.parametrize("ends_with, cell", [(Qt.Key.Key_Return, (0, 0)), (Qt.Key.Key_Tab, (0, 1))])
def test_a_list_in_which_nothing_is_chosen_is_not_in_the_way(dialog_of, qtbot, ends_with, cell):
    """Enter ends the cell, and Tab goes on to the next one, as in the tables without formulas."""
    dialog = dialog_of(pick([["1", "2"]]), *others())
    table  = table_of(dialog)
    type_into(qtbot, open_cell(qtbot, table, 0, 0), "ra")
    assert offered() == ["Rain", "Rain_gauge"]
    key(qtbot, ends_with)
    qtbot.waitUntil(lambda: table.item(0, 0).text() == "ra")
    assert offered() is None and dialog.isVisible()
    assert (table.currentRow(), table.currentColumn()) == cell
    assert table.hasFocus() == (ends_with == Qt.Key.Key_Return)


def test_enter_in_the_line_is_ok(dialog_of, qtbot):
    chosen = pick()
    dialog = dialog_of(chosen, *others())
    type_into(qtbot, go_to_line(dialog, qtbot), "Rain")
    assert offered() == ["Rain", "Rain_gauge"]
    key(qtbot, Qt.Key.Key_Return)       # nothing is chosen in the list
    assert not dialog.isVisible() and chosen.otherwise == "Rain"


def test_a_form_without_a_model_offers_nothing(qtbot):
    form = FieldForm(pick())
    qtbot.addWidget(form)
    form.show()
    type_into(qtbot, open_cell(qtbot, form.findChild(QTableWidget), 0, 0), "ra")
    assert offered() is None and form.problem() == ""


# ── What is refused ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("row, column, text, problem", [
    (1, 0, "Rain > (", "Cases, row 2, If: "),
    (1, 1, "", "Cases, row 2, Then: Formula is empty"),
    (0, 1, "Pick * 2", "Cases, row 1, Then: 'Pick' cannot use its own value"),
    (1, 0, "Late > 2", "Cases, row 2, If: 'Pick' cannot use 'Late'"),
    (0, 0, "Fog > 2", "Cases, row 1, If: Unknown element(s): Fog"),
    (0, 0, "Dam.depth > 2", "Cases, row 1, If: 'Dam' has no output 'depth'"),
])
def test_a_refused_formula_is_named_by_row_and_column(dialog_of, row, column, text, problem):
    chosen = pick()
    dialog = dialog_of(chosen, *others(), Expression("Late", "Pick * 2"))
    editing.link(dialog.graph, chosen.id, "value", dialog.graph.get_element_by_name("Late").id, "Pick")
    assert reason(dialog) == "" and dialog._ok_btn.isEnabled()
    table_of(dialog).item(row, column).setText(text)
    assert reason(dialog).startswith(problem) and not dialog._ok_btn.isEnabled()
    table_of(dialog).item(row, column).setText("Rain")
    assert reason(dialog) == "" and dialog._ok_btn.isEnabled()


def test_what_was_wrong_before_is_only_shown(dialog_of, qtbot):
    """A formula can name what was deleted since. Another row can be changed all the same."""
    chosen = pick([["Fog > 1", "1"], ["Rain", "2"]])
    dialog = dialog_of(chosen, *others())
    assert reason(dialog) == "Cases, row 1, If: Unknown element(s): Fog" and dialog._ok_btn.isEnabled()
    table_of(dialog).item(1, 1).setText("Mist")
    assert reason(dialog) == "Cases, row 2, Then: Unknown element(s): Mist" and not dialog._ok_btn.isEnabled()
    table_of(dialog).item(1, 1).setText("Snow")
    assert dialog._ok_btn.isEnabled()
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert chosen.cases == [["Fog > 1", "1"], ["Rain", "Snow"]]


def test_a_new_name_and_a_new_formula_at_once(dialog_of, qtbot):
    """Wait would be linked to the new name first, and then the formula would make a loop."""
    chosen = pick([], "1")
    dialog = dialog_of(chosen, Expression("Wait", "Choice * 2"))
    dialog._name_field.setText("Choice")
    dialog._form._editors["otherwise"].setText("Wait")
    assert dialog._ok_btn.isEnabled()
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    (link,) = dialog.graph.connections.values()
    assert (chosen.name, chosen.otherwise) == ("Choice", "Wait") and link.to_element_id == chosen.id


# ── In the window ─────────────────────────────────────────────────────────────

def links_of(window, name):
    graph = window._graph
    return {c.to_port_name: (graph.get_element(c.from_element_id).name, c.from_port_name)
            for c in graph.get_connections_to(element(window, name).id)}


def test_a_selector_in_the_window(window, qtbot, boxes):
    graph = window._graph
    for n, new in enumerate((*others(), pick([], "1"))):
        new.position = (260 * (n % 3), 220 * (n // 3))
        editing.add(graph, new)
    window._after_edit()
    before = state(window)

    def type_two_cases(dialog):
        add_row(qtbot, dialog, "Dam < 20", "0")
        add_row(qtbot, dialog, "Rain > 0", "Weir.Town")
        assert cells(dialog) == [["Dam < 20", "0"], ["Rain > 0", "Weir.Town"]]

    edit(window, "Pick", type_two_cases)
    by_name = {"Dam": ("Dam", "storage"), "Rain": ("Rain", "value"), "Weir.Town": ("Weir", "Town")}
    assert links_of(window, "Pick") == by_name
    assert_in_step(window)
    typed = state(window)

    edit(window, "Rain", lambda dialog: dialog._name_field.setText("Wet"))
    assert element(window, "Pick").cases[1] == ["Wet > 0", "Weir.Town"]
    assert_in_step(window)
    undo(window, qtbot)

    window._scene.clearSelection()
    (link,) = window._graph.get_connections_to_port(element(window, "Pick").id, "Rain")
    editing.delete(window._graph, [], [link.id])
    window._after_edit()
    # Another source than the formula names. A drop does not make that link, but a file can have it
    window._link(element(window, "Snow").id, "value", element(window, "Pick").id, "Rain")
    assert links_of(window, "Pick") == by_name | {"Rain": ("Snow", "value")}
    edit(window, "Pick", lambda dialog: table_of(dialog).item(0, 1).setText("5"))
    assert links_of(window, "Pick")["Rain"] == ("Snow", "value")
    assert_in_step(window)

    for _ in range(3):
        undo(window, qtbot)
    assert state(window) == typed
    undo(window, qtbot)
    assert state(window) == before and boxes.shown == []
    assert_in_step(window)


def test_an_open_input_stays_open_when_another_formula_changes(dialog_of, qtbot):
    """Rain is linked by hand to Snow, and rain is open. The condition must not test Snow without a word."""
    chosen = pick([["rain > 6", "1"]], "Rain")
    dialog = dialog_of(chosen, *others())
    graph  = dialog.graph
    editing.link(graph, graph.get_element_by_name("Snow").id, "value", chosen.id, "Rain")
    dialog._form._editors["otherwise"].setText("0")
    assert reason(dialog) == ""
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert chosen.parameters()["otherwise"] == "0" and graph.connections == {}


def test_the_levels_of_a_switch(dialog_of, qtbot):
    pump = Switch("Pump", on_at=80, off_at=40)
    dialog = dialog_of(pump)
    dialog._form._editors["turns_on"].setCurrentIndex(1)
    assert reason(dialog) == "Off at (40) must not be lower than On at (80)" and not dialog._ok_btn.isEnabled()
    dialog._form._editors["off_at"].setValue(90)
    qtbot.mouseClick(dialog._ok_btn, LEFT)
    assert pump.parameters() == {"turns_on": "below", "on_at": 80, "off_at": 90, "on_at_start": False}
