"""
Formulas among the fields of an element, in a line of their own or in a table: their
colours, the names that are offered while one is typed, and what is refused.
"""
import pytest
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QWidget

from hydrosim.gui.dialogs.field_form import FieldForm
from hydrosim.gui.dialogs.table_window import TableWindow
from hydrosim.gui.styles.theme import SYNTAX_ELEM, SYNTAX_FN, SYNTAX_NUM
from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, Pool, Selector, Splitter, Switch
from hydrosim.model.graph import ModelGraph
from tests.test_gui.conftest import LEFT, assert_in_step, edit, edit_table, element, fill, state
from tests.test_gui.test_cards import show
from tests.test_gui.test_catalogue import add_row, open_cell, rows_of, set_cell, type_into
from tests.test_gui.test_details_panel import select
from tests.test_gui.test_details_values import editor as editor_of
from tests.test_gui.test_details_values import reason
from tests.test_gui.test_table_window import (  # noqa: F401 (a fixture)
    cells, click_ok, grid, table_window, why_not,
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


@pytest.fixture
def form_of(qtbot):
    """The form of an element, which is in a model with what a formula can name."""
    def make(of) -> FieldForm:
        graph = model_of_others()
        graph.add_element(of)
        form = FieldForm(of, graph)
        qtbot.addWidget(form)
        form.show()
        return form
    return make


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


def test_formulas_have_their_colours(real_font, table_window, form_of, qtbot):  # noqa: F811
    table = grid(table_window(pick([["rain", "77"], ["max", "t"]]), *others()))
    table.setCurrentCell(-1, -1)

    def cell(row, column):
        return colours_of(table.viewport(), table.visualItemRect(table.item(row, column)))

    assert (cell(0, 0), cell(0, 1), cell(1, 0), cell(1, 1)) == ([SYNTAX_ELEM], [SYNTAX_NUM], [SYNTAX_FN], [])
    assert colours_of(form_of(pick(otherwise="RAIN"))._editors["otherwise"]) == [SYNTAX_ELEM]

    editor = open_cell(qtbot, table, 0, 1)      # and they follow what is typed
    type_into(qtbot, editor, "snow")
    assert colours_of(editor) == [SYNTAX_ELEM]


def test_a_long_formula_can_be_read_in_full(real_font, table_window, form_of):  # noqa: F811
    """Not all of it has room in the cell. The marks < and & are no commands to the box with the text."""
    long = "Rain < 2 and " * 30 + "Dam > 3"
    dialog = table_window(pick([[long, "0"]]), *others())
    line = form_of(pick(otherwise=long + " <b>"))._editors["otherwise"]
    for shown, text in ((grid(dialog).item(0, 0).toolTip(), long), (line.toolTip(), long + " <b>")):
        assert text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") in shown
    line.setText("Rain > 1")
    assert "Rain &gt; 1" in line.toolTip()
    line.setText("")
    assert line.toolTip() == ""


@pytest.mark.parametrize("width", [340, 640])
def test_a_long_formula_stays_in_its_cell(real_font, table_window, width):  # noqa: F811
    """Dots stand for what has no room. Bold letters can be wider than others."""
    dialog = table_window(pick([["Rain < 2 and " * 30, "0"], ["Rain", "0"]]), *others())
    dialog.resize(width, dialog.height())
    table = grid(dialog)
    table.setCurrentCell(-1, -1)
    table.setAlternatingRowColors(False)
    QApplication.processEvents()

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


def test_a_formula_that_is_far_too_long(real_font, window, table_window, qtbot):  # noqa: F811
    """It is refused and has no colours, for which Qt would need seconds. It can be shortened."""
    chosen = pick([["1", "2"]])
    show(window, *others(), chosen)
    select(window, ("Pick",))
    line, long = editor_of(window, "otherwise"), "7 +" + " " * 9_996 + "1"
    line.setFocus()
    line.setText("1" + long)
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert colours_of(line) == [] and reason(window, "otherwise").startswith("Otherwise: The formula is too long")
    assert chosen.otherwise == "10.5"
    line.setText(long)
    line.setCursorPosition(0)
    assert colours_of(line) == [SYNTAX_NUM]
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert reason(window, "otherwise") == "" and chosen.otherwise == long

    dialog = table_window(pick([["1", "2"]]), *others())
    editor = open_cell(qtbot, grid(dialog), 0, 1)
    editor.selectAll()
    editor.insert("Rain + " * 30_000 + "1")
    key(qtbot, Qt.Key.Key_Return)
    dialog.grab()
    assert why_not(dialog).startswith("Cases, row 1, Then: The formula is too long")
    set_cell(dialog, 0, 1, "3")
    assert why_not(dialog) == ""


def test_the_window_has_room_for_two_formulas(real_font, table_window):  # noqa: F811
    table = grid(table_window(pick(), *others()))
    assert table.columnWidth(0) > 230 and table.columnWidth(1) > 230


# ── Names while a formula is typed ────────────────────────────────────────────

def go_to(line, qtbot):
    """Give the keyboard to a line."""
    line.window().activateWindow()
    line.setFocus()
    qtbot.waitUntil(line.hasFocus)
    return line


@pytest.fixture(params=["cell", "line"])
def typing(request, table_window, form_of, qtbot):  # noqa: F811
    """A box in which a formula is typed, in the table and in the form, and what is taken from it."""
    if request.param == "cell":
        dialog = table_window(pick([["1", "2"]]), *others())
        return open_cell(qtbot, grid(dialog), 0, 1), lambda: rows_of(dialog)[0][1]
    form = form_of(pick([["1", "2"]]))
    return go_to(form._editors["otherwise"], qtbot), lambda: form.value("otherwise")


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
    if isinstance(editor.window(), TableWindow):
        key(qtbot, Qt.Key.Key_Escape)       # as in any other cell
        assert value() == before


@pytest.mark.parametrize("ends_with, cell", [(Qt.Key.Key_Return, (0, 0)), (Qt.Key.Key_Tab, (0, 1))])
def test_a_list_in_which_nothing_is_chosen_is_not_in_the_way(table_window, qtbot, ends_with, cell):  # noqa: F811
    """Enter ends the cell, and Tab goes on to the next one, as in the tables without formulas."""
    dialog = table_window(pick([["1", "2"]]), *others())
    table  = grid(dialog)
    type_into(qtbot, open_cell(qtbot, table, 0, 0), "ra")
    assert offered() == ["Rain", "Rain_gauge"]
    key(qtbot, ends_with)
    qtbot.waitUntil(lambda: table.item(0, 0).text() == "ra")
    assert offered() is None and dialog.isVisible()
    assert (table.currentRow(), table.currentColumn()) == cell
    assert table.hasFocus() == (ends_with == Qt.Key.Key_Return)


def test_enter_in_the_line_sets_it(window, qtbot):
    chosen = pick()
    show(window, *others(), chosen)
    select(window, ("Pick",))
    type_into(qtbot, go_to(editor_of(window, "otherwise"), qtbot), "Rain")
    assert offered() == ["Rain", "Rain_gauge"]
    key(qtbot, Qt.Key.Key_Return)       # nothing is chosen in the list
    assert offered() is None and chosen.otherwise == "Rain"


def test_a_form_without_a_model_offers_nothing(qtbot):
    form = FieldForm(pick())
    qtbot.addWidget(form)
    form.show()
    type_into(qtbot, go_to(form._editors["otherwise"], qtbot), "ra")
    assert offered() is None and form.value("otherwise") == "ra"


# ── What is refused ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("row, column, text, problem", [
    (1, 0, "Rain > (", "Cases, row 2, If: "),
    (1, 1, "", "Cases, row 2, Then: Formula is empty"),
    (0, 1, "Pick * 2", "Cases, row 1, Then: 'Pick' cannot use its own value"),
    (1, 0, "Late > 2", "Cases, row 2, If: 'Pick' cannot use 'Late'"),
    (0, 0, "Fog > 2", "Cases, row 1, If: Unknown element(s): Fog"),
    (0, 0, "Dam.depth > 2", "Cases, row 1, If: 'Dam' has no output 'depth'"),
])
def test_a_refused_formula_is_named_by_row_and_column(table_window, row, column, text, problem):  # noqa: F811
    dialog = table_window(pick(), *others(), Expression("Late", "Pick * 2"))
    assert why_not(dialog) == ""
    set_cell(dialog, row, column, text)
    assert why_not(dialog).startswith(problem)
    set_cell(dialog, row, column, "Rain")
    assert why_not(dialog) == ""


def test_what_was_wrong_before_is_no_obstacle(table_window):  # noqa: F811
    """A formula can name what was deleted since. Another row can be changed all the same."""
    chosen = pick([["Fog > 1", "1"], ["Rain", "2"]])
    dialog = table_window(chosen, *others())
    assert why_not(dialog) == ""
    set_cell(dialog, 1, 1, "Mist")
    assert why_not(dialog) == "Cases, row 2, Then: Unknown element(s): Mist"
    set_cell(dialog, 1, 1, "Snow")
    click_ok(dialog)
    assert chosen.cases == [["Fog > 1", "1"], ["Rain", "Snow"]]


def test_a_new_formula_and_then_a_new_name(window):
    """The other way round Wait would be linked to the new name first, and then the formula makes a loop."""
    chosen = pick([], "1")
    show(window, Expression("Wait", "Choice * 2"), chosen)
    edit(window, "Pick", otherwise="Wait", name="Choice")
    (link,) = window._graph.connections.values()
    assert (chosen.name, chosen.otherwise) == ("Choice", "Wait") and link.to_element_id == chosen.id
    assert_in_step(window)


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

    edit_table(window, "Pick", type_two_cases)
    by_name = {"Dam": ("Dam", "storage"), "Rain": ("Rain", "value"), "Weir.Town": ("Weir", "Town")}
    assert links_of(window, "Pick") == by_name
    assert_in_step(window)
    typed = state(window)

    edit(window, "Rain", name="Wet")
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
    edit_table(window, "Pick", lambda dialog: set_cell(dialog, 0, 1, "5"))
    assert links_of(window, "Pick")["Rain"] == ("Snow", "value")
    assert_in_step(window)

    for _ in range(3):
        undo(window, qtbot)
    assert state(window) == typed
    undo(window, qtbot)
    assert state(window) == before and boxes.shown == []
    assert_in_step(window)


def test_an_open_input_stays_open_when_another_formula_changes(window):
    """Rain is linked by hand to Snow, and rain is open. The condition must not test Snow without a word."""
    chosen = pick([["rain > 6", "1"]], "Rain")
    show(window, *others(), chosen)
    graph = window._graph
    editing.delete(graph, [], graph.connections)
    editing.link(graph, element(window, "Snow").id, "value", chosen.id, "Rain")
    window._after_edit()
    edit(window, "Pick", otherwise="0")
    assert chosen.otherwise == "0" and graph.connections == {}


def test_the_levels_of_a_switch(window):
    """One value after the other: the choice is taken, and then the level that does not fit it is put right."""
    pump = Switch("Pump", on_at=80, off_at=40)
    show(window, pump)
    select(window, ("Pump",))
    wrong = "Off at (40) must not be lower than On at (80)"
    assert editing.parameters_problem(window._graph, pump.id, {"off_at": 90})     # not before the choice
    editor_of(window, "turns_on").setCurrentIndex(1)
    assert reason(window, "turns_on") == "" and [one.message for one in pump.validate()] == [f"'Pump': {wrong}"]
    fill(editor_of(window, "off_at"), "50")
    assert reason(window, "off_at") == wrong.replace("40", "50") and pump.off_at == 40
    fill(editor_of(window, "off_at"), "90")
    assert reason(window, "off_at") == "" and pump.validate() == []
    assert pump.parameters() == {"turns_on": "below", "on_at": 80, "off_at": 90, "on_at_start": False}
