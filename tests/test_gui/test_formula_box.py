"""The formula of an Expression: its box in the details panel, its window, and a drop that puts a name into it."""
import time

import pytest
from PyQt6.QtCore import QMimeData, QPoint, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QPushButton, QWidget

from hydrosim.gui.dialogs.field_form import FieldForm, PanelButton
from hydrosim.gui.dialogs.formula_box import FormulaBox, FormulaHighlighter, FormulaWindow
from hydrosim.gui.dialogs.formula_text import FormulaLine, FormulaWords
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Selector, TimeHistoryResult, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import (
    LEFT, assert_in_step, choose_link, contrast, drop_on, element, in_dialog, item, no_dialog,
    press, state,
)
from tests.test_gui.test_adding import key
from tests.test_gui.test_cards import message, show
from tests.test_gui.test_copy_paste import inner_clipboard  # noqa: F401 (a fixture)
from tests.test_gui.test_details_panel import drag_edge, pages, select, small  # noqa: F401 (a fixture)
from tests.test_gui.test_details_typing import steps
from tests.test_gui.test_details_values import box, edits, editor, fill, reason, values  # noqa: F401 (a fixture)
from tests.test_gui.test_formula_fields import offered

ENTER, TAB, ESCAPE = Qt.Key.Key_Return, Qt.Key.Key_Tab, Qt.Key.Key_Escape
DOWN = Qt.Key.Key_Down
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
LONG = " + ".join(f"max(0, Rain - {n}) * 0.6" for n in range(20))[:400]


# ── Helpers ───────────────────────────────────────────────────────────────────

def runoff(window, formula="", *others) -> QPlainTextEdit:
    """A model with Rain, Lake and the Expression Runoff, which is selected. Returns the box to type in."""
    show(window, Constant("Rain", 2.0), WaterStore("Lake", 10.0, 5.0, 100.0), Expression("Runoff", formula, "mm"),
         *others)
    select(window, ("Runoff",))
    return box(window, "formula")


def help_of(where: QWidget, word: str) -> PanelButton:
    return next(one for one in where.findChildren(PanelButton) if one.text() == word)


def has_keyboard(text_box) -> bool:
    """Also while a list is open below it. (After one, only Windows gives the keyboard back by itself.)"""
    if QApplication.activePopupWidget() is None:
        text_box.window().activateWindow()
        QApplication.processEvents()
    return text_box.window().focusWidget() is text_box


def click(where: QWidget, word: str) -> None:
    where.window().activateWindow()
    QApplication.processEvents()        # it gets its place
    button = help_of(where, word)
    assert button.isVisible() and button.isEnabled(), button.toolTip()
    QTest.mouseClick(button, LEFT)


def answer(where: QWidget) -> str:
    """What Test has said, or ""."""
    label = where.findChild(QLabel, "answer")
    return label.text().replace("\u200b", "") if label.isVisible() else ""


def press_key(which, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    """Where the keyboard is: in the list of names, if one is open."""
    popup = QApplication.activePopupWidget()
    if popup is None:
        key(which, modifiers)
    else:
        QTest.keyClick(popup, which, modifiers)


def write(text) -> None:
    """Type letters where the keyboard is."""
    for letter in text:
        QTest.keyClicks(QApplication.activePopupWidget() or QApplication.focusWidget(), letter)


def put_cursor(text_box, at, to=None) -> None:
    cursor = text_box.textCursor()
    cursor.setPosition(at)
    if to is not None:
        cursor.setPosition(to, QTextCursor.MoveMode.KeepAnchor)
    text_box.setTextCursor(cursor)


def colours(text_box) -> dict[str, str]:
    """The parts with a colour, each with its colour."""
    found, block = {}, text_box.document().firstBlock()
    while block.isValid():
        for part in block.layout().formats():
            found[block.text()[part.start:part.start + part.length]] = part.format.foreground().color().name()
        block = block.next()
    return found


def rows_seen(text_box) -> int:
    """How many lines the text takes in the box."""
    return round(text_box.document().size().height())


def in_larger(window, act) -> None:
    """Click "Larger", and call act(its window, the box to type in there)."""
    def in_window(dialog):
        assert isinstance(dialog, FormulaWindow)
        act(dialog, dialog.findChild(QPlainTextEdit))

    in_dialog(lambda: click(editor(window, "formula"), "Larger"), in_window)


def ok_of(dialog) -> QPushButton:
    return next(one for one in dialog.findChildren(QPushButton) if one.text() == "OK")


def why_not(dialog) -> str:
    """The reason in red beside OK, which is off exactly as long as there is one."""
    (label,) = [one for one in dialog.findChildren(QLabel)
                if theme.ERR_DARK in one.styleSheet() and one.objectName() != "answer"]
    assert ok_of(dialog).isEnabled() == (not label.text())
    return label.text().replace("\u200b", "")


# ── How it looks ──────────────────────────────────────────────────────────────

def test_only_the_formula_of_an_expression_has_a_box(qtbot):
    with_a_box = [(name, field.key) for name, of in ELEMENT_TYPES.items() for field in of.FIELDS if field.box]
    assert with_a_box == [("Expression", "formula")]
    form = FieldForm(Selector("Choice"))
    qtbot.addWidget(form)
    assert isinstance(form._editors["otherwise"], FormulaLine)


def test_the_formula_of_an_expression_is_a_box(small):  # noqa: F811
    window = small
    text_box = runoff(window, "2 * Rain")
    drag_edge(window, 0)
    assert window._details.width() == 260
    formula = editor(window, "formula")
    assert isinstance(formula, FormulaBox) and formula.text() == "2 * Rain"
    assert colours(text_box) == {
        "2": theme.SYNTAX_NUM.lower(), "*": theme.SYNTAX_OP.lower(), "Rain": theme.SYNTAX_ELEM.lower()}

    heights = {}
    for name, typed in (("short", "2 * Rain"), ("three", LONG[:75]), ("long", LONG), ("one word", "R" + "a" * 59)):
        fill(text_box, typed)
        assert has_keyboard(text_box) and offered() is None
        heights[name] = text_box.height()
        assert text_box.horizontalScrollBar().maximum() == 0
        assert (text_box.verticalScrollBar().maximum() > 0) == (rows_seen(text_box) > 6)
        assert not text_box.horizontalScrollBar().isVisible()
        room = window._details._scroll.viewport()
        assert window._details._scroll.horizontalScrollBar().maximum() == 0
        for part in formula.findChildren(QWidget):
            if part.isVisible():
                left = part.mapTo(room, QPoint()).x()
                assert 0 <= left and left + part.width() <= room.width()
        for button in formula.findChildren(PanelButton):
            assert button.size().width() >= button.sizeHint().width() and not button.icon().isNull()
            assert formula.rect().contains(button.geometry())
    line = text_box.fontMetrics().lineSpacing()
    assert heights["short"] >= 2 * line and heights["short"] < heights["three"] < heights["long"]
    assert 6 * line <= heights["long"] <= 7 * line + 6
    assert [one.text() for one in formula.findChildren(PanelButton)] == ["Insert name", "Test", "Larger"]


def lines_in(text_box) -> list[tuple[float, float]]:
    """Where each line that can be seen, also in part, begins and ends in what the box shows."""
    places, block = [], text_box.firstVisibleBlock()
    while block.isValid():
        top = text_box.blockBoundingGeometry(block).translated(text_box.contentOffset()).top()
        for n in range(block.layout().lineCount()):
            line = block.layout().lineAt(n).rect()
            places.append((top + line.top(), top + line.bottom()))
        block = block.next()
    return [(top, end) for top, end in places if end > 0 and top < text_box.viewport().height()]


def inked_rows(text_box) -> list[bool]:
    """For each row of what the box shows, whether anything is drawn there on its ground."""
    picture = text_box.viewport().grab().toImage()
    assert picture.height() == text_box.viewport().height()
    ground = picture.pixel(picture.width() - 1, 0)
    return [any(picture.pixel(x, y) != ground for x in range(picture.width())) for y in range(picture.height())]


def check_whole_lines(text_box) -> None:
    """At the top, in the middle and at the end: each line is drawn whole or not at all, also if it is selected."""
    bar, height = text_box.verticalScrollBar(), text_box.viewport().height()
    assert bar.maximum() > 0
    for at in sorted({0, 1, bar.maximum() // 2, bar.maximum()}):
        for is_selected in (False, True):
            if is_selected:
                text_box.selectAll()
            else:
                put_cursor(text_box, 0)
            bar.setValue(at)
            places, inked = lines_in(text_box), inked_rows(text_box)
            whole = [(top, end) for top, end in places if top >= 0 and end <= height]
            assert len(whole) >= min(rows_seen(text_box), height // text_box.fontMetrics().lineSpacing() - 1)
            for top, end in whole:
                assert any(inked[round(top):round(end)]), (at, top)
            assert not any(inked[round(whole[-1][1]):]), (at, places[-1], height, inked)


@pytest.mark.parametrize("width", [260, 280, 420])
@pytest.mark.parametrize("key, most", [("description", 4), ("formula", 6)])
def test_a_long_text_shows_whole_lines_only(real_font, window, key, most, width):  # noqa: F811
    window.resize(1440, 860)
    text_box = runoff(window)
    if key == "description":
        text_box = values(window).description_box
    drag_edge(window, width)
    assert window._details.width() == width
    for count in (5, 8, 30):
        for text in ("\n".join(["Ågh"] * count), "Ågh jq " * 12 * count):       # with line breaks, and wrapped
            text_box.setPlainText(text)
            for _ in range(5):
                QApplication.processEvents()        # it gets its height
            assert rows_seen(text_box) >= count
            if rows_seen(text_box) > most:
                check_whole_lines(text_box)


def test_a_long_text_shows_whole_lines_only_in_the_larger_window(real_font, formula_window):
    dialog   = formula_window(Expression("A"))
    text_box = dialog.findChild(QPlainTextEdit)
    text_box.setPlainText("Ågh jq " * 400)
    for more in range(0, 20, 3):        # at any height
        dialog.resize(dialog.width(), theme.FORMULA_WINDOW[1] + more)
        QApplication.processEvents()
        check_whole_lines(text_box)


def test_lines_are_whole_on_the_screen_after_scrolling(real_font, window):
    """If Qt only moved what is drawn already, there would be a gap where a line was left out before."""
    text_box = runoff(window)
    text_box.setPlainText("Ågh jq " * 200)
    for _ in range(5):
        QApplication.processEvents()
    for at in (1, 2, 5, 4, 3, 0):
        text_box.verticalScrollBar().setValue(at)
        QApplication.processEvents()
        view, corner = text_box.viewport(), text_box.viewport().mapTo(window, QPoint())
        on_screen = window.screen().grabWindow(window.winId(), corner.x(), corner.y(), view.width(), view.height())
        assert on_screen.toImage().convertToFormat(QImage.Format.Format_RGB32) == (
            view.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)), at


def test_the_colours_follow_the_names_of_the_model(window):
    text_box = runoff(window, "2 * Rain + Chart", TimeHistoryResult("Chart"))
    assert "Chart" in colours(text_box)
    editing.rename(window._graph, element(window, "Chart").id, "Plot")
    window._after_edit()
    assert text_box.toPlainText() == "2 * Rain + Plot" and "Plot" in colours(text_box)
    editing.delete(window._graph, [element(window, "Rain").id])
    window._after_edit()
    assert "Rain" not in colours(text_box)


def test_the_words_of_the_helps_are_plain(window, qtbot):
    runoff(window, "1")
    for button in editor(window, "formula").findChildren(PanelButton):
        assert button.toolTip().startswith(button.text()) and "\n" in button.toolTip()
        assert words_of_a_programmer(button.toolTip()) == []


# ── Setting it ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("modifiers", [Qt.KeyboardModifier.NoModifier, SHIFT, CTRL])
def test_enter_sets_the_formula_and_links_it(window, edits, modifiers):  # noqa: F811
    text_box, count = runoff(window, "1"), steps(window)
    fill(text_box, "2 * Rain", leave_with=None)
    assert element(window, "Runoff").formula == "1" and edits == []
    QApplication.activePopupWidget() and QApplication.activePopupWidget().hide()
    key(ENTER, modifiers)
    assert element(window, "Runoff").formula == text_box.toPlainText() == "2 * Rain"
    assert len(window._graph.connections) == 1 and steps(window) == count + 1 and has_keyboard(text_box)
    assert_in_step(window)
    key(ENTER)
    assert steps(window) == count + 1 and len(edits) == 1
    key(Qt.Key.Key_Z, CTRL)     # what was typed is a step of the model now
    assert element(window, "Runoff").formula == text_box.toPlainText() == "1"


def test_a_formula_that_is_not_allowed(window, edits):  # noqa: F811
    text_box = runoff(window, "1")
    for typed, said in (("Nope * 2", "Unknown element(s): Nope"), ("Runoff + 1", "'Runoff' cannot use its own value"),
                        ("", "Formula is empty")):
        fill(text_box, typed)
        assert reason(window, "formula") == said and text_box.toPlainText() == typed
    fill(text_box, "Storm * 2")
    assert element(window, "Runoff").formula == "1" and edits == []
    editing.rename(window._graph, element(window, "Rain").id, "Storm")
    window._after_edit()
    assert reason(window, "formula") == "" and text_box.toPlainText() == "Storm * 2"    # it is asked again
    key(ENTER)
    assert element(window, "Runoff").formula == "Storm * 2"


@pytest.mark.parametrize("formula, problem", [
    ("Lake.nope * 2", "'Lake' has no output 'nope'"),
    ("Lake + Plot", "'Plot' has no output"),
    ("Nope.nope", "Unknown element(s): Nope"),
    ("LAKE.Storage + lake + Rain.value", ""),
])
def test_an_unknown_output_is_a_reason(window, formula, problem):
    text_box = runoff(window, "1", TimeHistoryResult("Plot"))
    fill(text_box, formula)
    assert reason(window, "formula") == problem
    assert element(window, "Runoff").formula == ("1" if problem else formula)


@pytest.fixture
def formula_window(qtbot):
    """The window of the formula of an Expression, which is in a model with the other elements."""
    def make(of, *others) -> FormulaWindow:
        graph = ModelGraph()
        for one in (*others, of):
            editing.add(graph, one)
        dialog = FormulaWindow(of, graph)
        qtbot.addWidget(dialog)
        with qtbot.waitActive(dialog):
            dialog.show()
            dialog.activateWindow()
        return dialog
    return make


def test_an_unknown_output_in_an_old_formula_is_no_obstacle(formula_window):
    """Test tells of it."""
    dialog = formula_window(Expression("A", formula="Soil.nope"), WaterStore("Soil"))
    assert why_not(dialog) == ""
    click(dialog, "Test")
    assert answer(dialog) == "'Soil' has no output 'nope'"


def test_a_very_long_formula_has_no_colours(formula_window, monkeypatch):
    """They would stop the window. The text is there from beginning to end, to be shortened."""
    long   = "(Rain * 2\n+ max(12" + ", 2" * 3_327 + "))"
    dialog = formula_window(Expression("A", formula=long), Constant("Rain"))
    typed  = dialog.findChild(QPlainTextEdit)

    def coloured():
        """For each line of the box, if it has colours."""
        document = typed.document()
        return [bool(document.findBlockByNumber(n).layout().formats()) for n in range(document.blockCount())]

    assert len(long) == 10_001 and typed.toPlainText() == long and coloured() == [False, False]
    typed.moveCursor(QTextCursor.MoveOperation.End)
    for _ in range(2):      # only the second line changes
        QTest.keyClick(typed, Qt.Key.Key_Backspace)
        assert coloured() == [True, True]
        QTest.keyClick(typed, Qt.Key.Key_ParenRight)
        assert coloured() == [False, False]
    assert typed.toPlainText() == long
    typed.setPlainText("1 + " + long)
    assert why_not(dialog) == "The formula is too long: it has 10005 characters, and 10000 is the most"
    typed.setPlainText("Rain * 2")
    assert coloured() == [True] and why_not(dialog) == ""

    drawn = []
    monkeypatch.setattr(FormulaHighlighter, "setFormat", lambda *args: drawn.append(args))
    typed.setPlainText(long)    # not even for a moment
    assert drawn == [] and coloured() == [False, False]


@pytest.mark.parametrize("given", ["max(Rain,\n    2)", "max(Rain,\r\n    2)"])
def test_a_formula_with_a_line_break_stays(window, edits, given):  # noqa: F811
    text_box, count = runoff(window, given), steps(window)
    before = state(window)
    assert text_box.toPlainText() == "max(Rain,\n    2)" and editor(window, "formula").text() == given
    text_box.setFocus()
    for leave in (ENTER, TAB):
        key(leave)
    text_box.setFocus()
    key(Qt.Key.Key_X)
    key(Qt.Key.Key_Backspace)
    key(ENTER)
    in_larger(window, lambda dialog, typed: QTest.mouseClick(ok_of(dialog), LEFT))
    assert state(window) == before and edits == [] and steps(window) == count
    assert element(window, "Runoff").formula == given

    text_box.moveCursor(QTextCursor.MoveOperation.End)
    write(" + 1")
    key(ENTER)
    assert element(window, "Runoff").formula == "max(Rain,     2) + 1" == text_box.toPlainText()
    window._act_undo.trigger()
    assert element(window, "Runoff").formula == given and state(window) == before


def test_pasted_text_has_no_line_breaks(window, inner_clipboard):  # noqa: F811
    text_box = runoff(window, "1")
    fill(text_box, "", leave_with=None)
    pasted = QMimeData()
    pasted.setText("max(Rain,\r\n2)\n+\t1\n")
    QGuiApplication.clipboard().setMimeData(pasted)
    key(Qt.Key.Key_V, CTRL)
    assert text_box.toPlainText() == "max(Rain, 2) + 1"
    key(Qt.Key.Key_Z, CTRL)
    assert text_box.toPlainText() == ""


def test_tab_and_escape(window, edits):  # noqa: F811
    text_box = runoff(window, "1")
    fill(text_box, "2", leave_with=TAB)
    assert element(window, "Runoff").formula == text_box.toPlainText() == "2"
    order = [help_of(window, word) for word in ("Insert name", "Test", "Larger")]
    for part in [*order, box(window, "output_units")]:
        assert window.focusWidget() is part
        key(TAB)
    fill(text_box, "3", leave_with=ESCAPE)
    assert text_box.toPlainText() == "2" and has_keyboard(window._canvas) and len(edits) == 1


# ── The names ─────────────────────────────────────────────────────────────────

def among_200(window) -> QPlainTextEdit:
    for n in range(199):
        window._graph.add_element(Constant(f"Gauge_{n:03}", position=(150.0 * (n % 20), 60.0 * (n // 20))))
    window._graph.add_element(Expression("Runoff", "2 *  + 1"))
    window._after_edit()
    select(window, ("Runoff",))
    return box(window, "formula")


def test_names_are_offered_and_inserted_at_the_cursor(window):
    text_box = among_200(window)
    text_box.setFocus()
    put_cursor(text_box, 4)
    write("gauge_01")
    assert offered() == [f"Gauge_01{n}" for n in range(10)]
    for _ in range(2):
        press_key(DOWN)
    press_key(ENTER)
    assert text_box.toPlainText() == "2 * Gauge_011 + 1" and offered() is None
    assert element(window, "Runoff").formula == "2 *  + 1"
    key(ENTER)
    assert element(window, "Runoff").formula == "2 * Gauge_011 + 1"

    # The button gives all names, and typing narrows them
    text_box.moveCursor(QTextCursor.MoveOperation.End)
    window._canvas.setFocus()
    click(editor(window, "formula"), "Insert name")
    assert has_keyboard(text_box) and offered() == [f"Gauge_{n:03}" for n in range(199)]
    write("GAUGE_19")
    assert offered() == [f"Gauge_19{n}" for n in range(9)]
    press_key(Qt.Key.Key_Backspace)
    assert offered() == [f"Gauge_{n}" for n in range(100, 199)]
    write("98")
    press_key(ENTER)
    assert text_box.toPlainText() == "2 * Gauge_011 + 1 Gauge_198" and has_keyboard(text_box)
    assert element(window, "Runoff").formula == "2 * Gauge_011 + 1"


def test_a_click_on_a_name_puts_it_in(window):
    text_box = runoff(window, "2 *")
    click(editor(window, "formula"), "Insert name")
    assert offered() == ["Rain", "Lake.storage", "Lake.overflow", "Lake.deficit"]
    popup = QApplication.activePopupWidget()
    row = popup.model().index(2, 0)
    QTest.mouseClick(popup.viewport(), LEFT, pos=popup.visualRect(row).center())
    assert text_box.toPlainText() == "2 * Lake.overflow" and has_keyboard(text_box)
    write(" + ")
    put_cursor(text_box, 0, 1)       # what is selected gives way to the name
    click(editor(window, "formula"), "Insert name")
    write("ra")
    press_key(TAB)
    assert text_box.toPlainText() == "Rain * Lake.overflow + "


def test_all_names_come_back_when_the_letters_are_deleted(window):
    runoff(window, "2 *")
    click(editor(window, "formula"), "Insert name")
    write("R")
    assert offered() == ["Rain"]
    press_key(Qt.Key.Key_Backspace)
    assert len(offered()) == 4
    press_key(Qt.Key.Key_Backspace)
    assert offered() is None


def test_escape_closes_the_list_alone(held_run, window):
    text_box = runoff(window, "2")
    window._act_run.trigger()
    fill(text_box, "Ra", leave_with=None)
    assert offered() == ["Rain"]
    press_key(ESCAPE)
    assert offered() is None and text_box.toPlainText() == "Ra" and has_keyboard(text_box)
    click(editor(window, "formula"), "Insert name")
    press_key(ESCAPE)
    assert offered() is None and text_box.toPlainText() == "Ra" and has_keyboard(text_box)
    write("i")          # the list of the button is over: this is the word that is typed
    press_key(DOWN)
    press_key(ENTER)
    assert text_box.toPlainText() == "Rain" and has_keyboard(text_box)
    key(ESCAPE)
    assert text_box.toPlainText() == "2" and has_keyboard(window._canvas)
    assert not window._sim_thread._stop_requested


def test_a_list_goes_when_the_cursor_does(window):
    text_box = runoff(window, "2")
    fill(text_box, "Ra", leave_with=None)
    assert offered() == ["Rain"]
    press_key(Qt.Key.Key_Left)
    assert offered() is None and text_box.toPlainText() == "Ra"


@pytest.mark.parametrize("others", [(), (TimeHistoryResult("Chart"),)])
def test_without_another_element_there_is_no_name_to_insert(window, others):
    show(window, Expression("Runoff", "1"), *others)
    select(window, ("Runoff",))
    button = help_of(window, "Insert name")
    assert not button.isEnabled() and button.toolTip() == "Insert name\nAdd another element that gives a value first"
    editing.add(window._graph, Constant("Rain"))
    window._after_edit()
    assert button.isEnabled() and "first" not in button.toolTip()


# ── Test ──────────────────────────────────────────────────────────────────────

def test_the_test_says_the_value_or_the_error(window, edits):  # noqa: F811
    text_box, before = runoff(window, "Rain + 3", Expression("Other", "Runoff * 2")), state(window)
    formula = editor(window, "formula")
    assert answer(formula) == ""
    click(formula, "Test")
    assert answer(formula) == "= 3  mm"
    text_box.setFocus()
    write("1")
    assert answer(formula) == ""        # it was about another text
    loop = editing.parameters_problem(window._graph, element(window, "Runoff").id, {"formula": "Other + 1"})
    assert "Other" in loop
    for typed, said in (("t + dt / 4", "= 0.25  mm"), ("2 * Rain", "= 0  mm"), ("Rain +", "Error: "), ("", "Error: "),
                        ("Runoff * 2", "'Runoff' cannot use its own value"), ("Other + 1", loop),
                        ("Runoff * ", "Error: "), ("Rain + 3", "= 3  mm"),
                        ("2 *", "Error: "), ("2 * Nobody", "Unknown element(s): Nobody"),
                        ("sqrt(Nobody - 1)", "Unknown element(s): Nobody"),
                        ("2 * Lake.depth", "'Lake' has no output 'depth'"),
                        ("Nobody +", "Error: "), ("sqrt() + Nobody", "Error: ")):
        fill(text_box, typed, leave_with=None)
        click(formula, "Test")
        assert answer(formula).startswith(said) and has_keyboard(text_box)
        assert said == "Error: " or answer(formula) == said
        label = formula.findChild(QLabel, "answer")
        assert (theme.ERR_DARK in label.styleSheet()) == (not said.startswith("="))
        assert not text_box.property("wrong")       # that is for Enter
        assert label.height() >= label.heightForWidth(label.width()) and label.y() > help_of(formula, "Test").y()
        assert words_of_a_programmer(answer(formula)) == []
    assert state(window) == before and edits == [] and reason(window, "output_units") == ""
    assert contrast(theme.OK_DARK, theme.PANEL_BG) >= 4.5


def test_the_test_in_the_window_knows_the_names_too(window):
    runoff(window, "2 * Rain")

    def act(dialog, typed):
        for text, said in (("2 * Nobody", "Unknown element(s): Nobody"), ("2 * Rain", "= 0  mm"),
                           ("Runoff * 2", "'Runoff' cannot use its own value")):
            typed.selectAll()
            write(text)
            click(dialog, "Test")
            assert answer(dialog) == said and why_not(dialog) == ("" if said.startswith("=") else said)
            is_red = theme.ERR_DARK in dialog.findChild(QLabel, "answer").styleSheet()
            assert is_red == (not said.startswith("="))

    in_larger(window, act)


def test_a_function_with_too_few_values_is_named_by_test_and_by_ok(formula_window):
    """Also in the side of an if_() that Test, with 0 for every element, does not work out."""
    dialog  = formula_window(Expression("A", formula="Dam"), Constant("Dam"))
    typed   = dialog.findChild(QPlainTextEdit)
    message = "if_() needs 3 values: condition, value if true, value if not. It has 2 here."
    typed.setPlainText("if_(Dam < 300, 3, if_(Dam < 600, 4))")
    click(dialog, "Test")
    assert answer(dialog) == f"Error: {message}" and why_not(dialog) == message
    typed.setPlainText("if_(Dam < 300, 3, if_(Dam < 600, 4, 5))")
    click(dialog, "Test")
    assert answer(dialog).startswith("= 3") and why_not(dialog) == ""


def seen(widget) -> bool:
    """Whether all of it is on the screen."""
    return not widget.size().isEmpty() and widget.visibleRegion().boundingRect() == widget.rect()


ANSWERS = pytest.mark.parametrize("formula, text", [
    ("t + 3", "= 3  -"), ("-1.23456e-100", "= -1.23456e-100  -"),
    ("log(t)", "Error: log() needs a number above 0, and got 0"),
    ("sqrt(t - 1000)", "Error: sqrt() needs a number of 0 or more, and got -1000"),
    ("(t - 1234.5) ** 0.25", "Error: A number below 0 needs a whole power, and this is (-1234.5) ** 0.25"),
    ("t // 2",      # the longest that there is
     "Error: Only numbers, names, functions, + - * / ** %, comparisons, and, or, not can be used")])


@ANSWERS
def test_the_answer_of_test_is_seen_at_once(real_font, formula_window, formula, text):
    """At every height of the window, from the smallest on. It makes the window no wider."""
    dialog = formula_window(Expression("Loss", formula))
    said   = dialog.findChild(QLabel, "answer")
    for height in (1, 300, 520, 700):
        dialog.resize(420, height)
        QApplication.processEvents()
        width = dialog.width()
        click(dialog, "Test")
        for _ in range(3):      # a change of the layout can bring another one
            QApplication.processEvents()
        assert answer(dialog) == text and dialog.width() == width
        assert seen(said) and seen(help_of(dialog, "Test")) and said.height() >= said.heightForWidth(said.width())


@ANSWERS
def test_the_answer_of_test_is_seen_in_the_panel(small, formula, text):  # noqa: F811
    window = small
    show(window, Expression("Loss", formula))
    select(window, ("Loss",))
    drag_edge(window, 0)
    click(editor(window, "formula"), "Test")
    for _ in range(3):
        QApplication.processEvents()
    assert answer(editor(window, "formula")) == text
    assert window._details._scroll.horizontalScrollBar().maximum() == 0
    assert seen(editor(window, "formula").findChild(QLabel, "answer"))


def test_the_answer_of_test_follows_the_model(window):
    text_box = runoff(window, "2 * Rain")
    formula, unknown = editor(window, "formula"), "Unknown element(s): Rain"

    def change(act) -> str:
        """The answer after it, which has the colour of what it says."""
        act()
        QApplication.processEvents()
        said = answer(formula)
        look = formula.findChild(QLabel, "answer").styleSheet()
        assert editor(window, "formula") is formula
        assert not said or (theme.ERR_DARK in look) == (not said.startswith("="))
        assert_in_step(window)
        return said

    def delete():
        editing.delete(window._graph, [element(window, "Rain").id])
        window._after_edit()

    undo, redo = window._act_undo.trigger, window._act_redo.trigger
    # What is not shown stays away
    assert [change(delete), change(undo), change(redo)] == ["", "", ""]
    click(formula, "Test")
    assert answer(formula) == unknown
    assert change(undo) == "= 0  mm"
    assert change(redo) == unknown
    assert change(undo) == "= 0  mm"
    text_box.setFocus()
    assert change(lambda: key(ENTER)) == "= 0  mm"

    # Also where the change of the model is one of the formula, or of the units
    def rename():
        editing.rename(window._graph, element(window, "Rain").id, "Storm")
        window._after_edit()

    assert change(rename) == "= 0  mm" and text_box.toPlainText() == "2 * Storm"
    assert change(lambda: fill(box(window, "output_units"), "ML")) == "= 0  ML"
    assert change(undo) == "= 0  mm"
    assert change(undo) == "= 0  mm" and text_box.toPlainText() == "2 * Rain"
    fill(text_box, "3 * Rain")
    assert answer(formula) == ""
    assert change(undo) == ""


# ── The larger window ─────────────────────────────────────────────────────────

def test_the_larger_window_sets_it_in_one_step(window, edits):  # noqa: F811
    text_box, count = runoff(window, "1"), steps(window)
    fill(text_box, "2 +", leave_with=None)

    def write_it(dialog, typed):
        assert typed.toPlainText() == "2 +" and has_keyboard(typed) and dialog.windowTitle() == "Runoff — Formula"
        assert element(window, "Runoff").formula == "1" and edits == []
        assert why_not(dialog).startswith("The formula is not finished")
        press_key(ENTER)
        assert dialog.isVisible()
        write(" Nope")
        assert why_not(dialog) == "Unknown element(s): Nope"
        typed.selectAll()
        write("3 * ")
        click(dialog, "Insert name")
        press_key(ENTER)
        assert typed.toPlainText() == "3 * Rain" and why_not(dialog) == ""
        click(dialog, "Test")
        assert answer(dialog) == "= 0  mm"
        QTest.mouseClick(ok_of(dialog), LEFT)
        assert not dialog.isVisible()

    in_larger(window, write_it)
    assert element(window, "Runoff").formula == text_box.toPlainText() == "3 * Rain"
    assert steps(window) == count + 1 and edits == [([], "")] and has_keyboard(text_box)
    assert_in_step(window)
    key(Qt.Key.Key_Z, CTRL)
    assert element(window, "Runoff").formula == text_box.toPlainText() == "1"

    # Cancel changes nothing, and what was typed in the panel is still there
    fill(text_box, "5", leave_with=None)
    before = state(window)
    in_larger(window, lambda dialog, typed: (write("7"), press_key(ESCAPE)))
    assert state(window) == before and text_box.toPlainText() == "5" and has_keyboard(text_box)
    key(ENTER)
    assert element(window, "Runoff").formula == "5"


@pytest.mark.parametrize("ends_with", ["Enter", "Ctrl+Enter", "Ctrl+Enter in a list", "Ctrl+Enter on Test"])
def test_the_keys_of_ok(window, ends_with):
    text_box = runoff(window, "1")

    def act(dialog, typed):
        assert ok_of(dialog).toolTip() == "OK (Ctrl+Enter)\nSet the formula and close the window"
        typed.selectAll()
        write("Ra" if "list" in ends_with else "4")
        if "list" in ends_with:
            press_key(DOWN)
        if "Test" in ends_with:
            key(TAB)
            key(TAB)
            assert dialog.focusWidget() is help_of(dialog, "Test")
        press_key(ENTER, CTRL if "Ctrl" in ends_with else Qt.KeyboardModifier.NoModifier)
        assert not dialog.isVisible()

    in_larger(window, act)
    assert element(window, "Runoff").formula == text_box.toPlainText() == ("Rain" if "list" in ends_with else "4")


def test_ok_without_a_change_is_no_step(window, edits):  # noqa: F811
    text_box, count = runoff(window, "1"), steps(window)
    fill(text_box, "2", leave_with=None)

    def back_to_the_old_one(dialog, typed):
        typed.selectAll()
        write("1")
        key(ENTER)

    in_larger(window, back_to_the_old_one)
    assert steps(window) == count and edits == [] and text_box.toPlainText() == "1"


def test_larger_sets_what_is_typed_elsewhere(window):
    text_box = runoff(window, "1")
    fill(box(window, "output_units"), "ML", leave_with=None)
    in_larger(window, lambda dialog, typed: None)
    assert element(window, "Runoff").output_units == "ML" and has_keyboard(text_box)


def test_the_larger_window_fits_the_smallest_screen(real_font, qtbot):
    graph, of = ModelGraph(), Expression("Runoff", LONG)
    for one in (Constant("Rain"), of):
        editing.add(graph, one)
    dialog = FormulaWindow(of, graph)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    typed = dialog.findChild(QPlainTextEdit)
    assert dialog.width() <= 1000 and dialog.height() <= 660 and typed.verticalScrollBar().maximum() == 0
    assert [one.text() for one in dialog.findChildren(PanelButton)] == ["Insert name", "Test"]
    size = typed.size()
    dialog.resize(dialog.width() + 100, dialog.height() + 100)
    QApplication.processEvents()
    assert (typed.width(), typed.height()) == (size.width() + 100, size.height() + 100)


# ── A drop ────────────────────────────────────────────────────────────────────

def test_a_drop_on_an_empty_formula_links_at_once(window, qtbot):
    runoff(window)
    select(window, ("Rain",))
    before, count = state(window), steps(window)
    with no_dialog():
        drop_on(window, qtbot, "Rain", "Runoff")
    assert element(window, "Runoff").formula == "Rain" and steps(window) == count + 1
    (link,) = window._graph.connections.values()
    assert (link.from_port_name, link.to_port_name) == ("value", "Rain")
    assert values(window).name_box.text() == "Rain"       # what is selected stays
    assert_in_step(window)
    window._act_undo.trigger()
    assert state(window) == before


@pytest.mark.parametrize("formula, typed, after, said", [
    ("7", "2 * ", "2 * Rain", ""), ("2", None, "2 Rain", 'The formula cannot be read from "Rain" on')])
def test_a_drop_on_a_formula_puts_the_name_at_the_cursor(window, qtbot, formula, typed, after, said):
    text_box = runoff(window, formula)
    if typed:
        fill(text_box, typed, leave_with=None)
    before, count = state(window), steps(window)
    with no_dialog():
        drop_on(window, qtbot, "Rain", "Runoff")
    text_box = box(window, "formula")
    assert text_box.toPlainText() == after and has_keyboard(text_box) and state(window) == before
    assert element(window, "Runoff").formula == formula and steps(window) == count and message(window) is None
    key(ENTER)
    assert reason(window, "formula") == said
    assert element(window, "Runoff").formula == (formula if said else after)
    assert steps(window) == count + (not said) and len(window._graph.connections) == (not said)
    assert_in_step(window)


@pytest.mark.parametrize("text, at, after, cursor", [
    ("", 0, "Rain", 4),
    ("2*", 2, "2* Rain", 7),
    ("2 * ", 4, "2 * Rain", 8),
    ("max(, 2)", 4, "max(Rain , 2)", 8),
    ("(2 + )", 5, "(2 + Rain)", 9),
    ("(2 +)", 4, "(2 + Rain)", 9),
    ("1 +  + 2", 4, "1 + Rain + 2", 8),
    ("* 2", 0, "Rain * 2", 4),
    ("2+3", 2, "2+ Rain 3", 7),
    ("max(1,\n2)", 7, "max(1,\nRain 2)", 11),
])
def test_the_spaces_around_a_name(qtbot, text, at, after, cursor):
    formula = FormulaBox(text, FormulaWords(None, Expression("X")))
    qtbot.addWidget(formula)
    with qtbot.waitActive(formula):
        formula.show()
        formula.activateWindow()
    text_box = formula.findChild(QPlainTextEdit)
    text_box.setFocus()
    put_cursor(text_box, at)
    formula.insert("Rain")
    assert text_box.toPlainText() == after and text_box.textCursor().position() == cursor
    text_box.undo()
    assert text_box.toPlainText() == text


def test_the_name_goes_where_the_cursor_was_last(window, qtbot):
    text_box = runoff(window, "1 + 2")
    text_box.setFocus()
    put_cursor(text_box, 0, 1)
    drop_on(window, qtbot, "Rain", "Runoff")
    assert box(window, "formula") is text_box and text_box.toPlainText() == "Rain + 2"
    with choose_link("overflow → formula"):     # and the next one after it
        drop_on(window, qtbot, "Lake", "Runoff")
    assert text_box.toPlainText() == "Rain Lake.overflow + 2" and element(window, "Runoff").formula == "Rain + 2"

    select(window, ("Rain",))       # it is shown anew, and was not entered since
    select(window, ("Runoff",))
    assert box(window, "formula").toPlainText() == "Rain + 2"
    with choose_link("deficit → formula"):
        drop_on(window, qtbot, "Lake", "Runoff")
    assert box(window, "formula").toPlainText() == "Rain + 2 Lake.deficit"


def test_a_drop_shows_the_panel_and_selects_the_expression(window, qtbot):
    runoff(window, "2 *")
    select(window, ("Rain", "Lake"))
    window._canvas.setFocus()
    press(window, qtbot, Qt.Key.Key_F4)
    assert not window._details.isVisible()
    drop_on(window, qtbot, "Rain", "Runoff")
    assert window._details.isVisible() and window._act_details.isChecked() and pages(window) == ["element"]
    assert window._selected_elements() == [element(window, "Runoff").id]
    text_box = box(window, "formula")
    assert text_box.toPlainText() == "2 * Rain" and has_keyboard(text_box)
    scroll = window._details._scroll.viewport()
    assert scroll.rect().contains(text_box.mapTo(scroll, text_box.rect().center()))


def test_what_is_typed_elsewhere_is_set_before_a_drop(window, qtbot):
    runoff(window, "2 *")
    select(window, ("Lake",))
    fill(box(window, "initial_storage"), "42", leave_with=None)
    drop_on(window, qtbot, "Rain", "Runoff")
    assert element(window, "Lake").initial_storage == 42 and box(window, "formula").toPlainText() == "2 * Rain"
    key(ESCAPE)
    select(window, ("Rain",))
    fill(values(window).name_box, "Storm", leave_with=None)
    window._scene.link_dropped.emit(element(window, "Rain").id, element(window, "Runoff").id, QPoint())
    assert box(window, "formula").toPlainText() == "2 * Storm"


def test_a_formula_that_is_typed_and_not_set_is_not_lost_by_a_drop(window, qtbot):
    """Though the model has no formula, so that the name alone could be one."""
    text_box = runoff(window)
    fill(text_box, "2 * ", leave_with=None)
    drop_on(window, qtbot, "Rain", "Runoff")
    assert text_box.toPlainText() == "2 * Rain" and element(window, "Runoff").formula == ""


def test_a_drop_during_a_run(held_run, window, qtbot):
    text_box = runoff(window, "2")
    window._act_run.trigger()
    fill(text_box, "2 *", leave_with=None)
    drop_on(window, qtbot, "Rain", "Runoff")
    key(ENTER)
    assert element(window, "Runoff").formula == "2 * Rain" and window._sim_thread is not None
    assert not window._sim_thread._stop_requested


def test_a_name_that_cannot_be_written_is_refused(window, qtbot, boxes):
    """A damaged file can bring one."""
    runoff(window)
    rain = element(window, "Rain")
    rain.name = "No name"
    boxes.replies = [None]
    before = state(window)
    window._scene.link_dropped.emit(rain.id, element(window, "Runoff").id, QPoint())
    assert boxes.shown[0][0] == "Cannot Connect" and state(window) == before


def test_a_drop_on_a_selector_says_select(window, qtbot):
    show(window, Constant("Rain"), Selector("Choice", otherwise="1"))
    before = state(window)
    drop_on(window, qtbot, "Rain", "Choice")
    assert message(window) == (
        "The formulas of 'Choice' do not use 'Rain', so select 'Choice' and write the name there.")
    assert state(window) == before


# ── How fast ──────────────────────────────────────────────────────────────────

def test_it_is_fast_among_200_elements(real_font, window):
    text_box = among_200(window)
    card = item(window, "Runoff")
    editing.set_parameters(window._graph, card.element.id, {"formula": "+".join(f"Gauge_{n:03}" for n in range(12))})
    window._after_edit()
    taken = {"selecting": [], "a letter": [], "the list": []}

    def measure(what, act):
        start = time.perf_counter()
        act()
        QApplication.processEvents()
        taken[what].append(time.perf_counter() - start)

    for _ in range(5):
        select(window, ("Gauge_001",))
        QApplication.processEvents()
        measure("selecting", lambda: (select(window, ("Runoff",))))
        text_box = box(window, "formula")
        text_box.setFocus()
        text_box.moveCursor(QTextCursor.MoveOperation.End)
        write(" + ")
        for letter in "Gauge":
            measure("a letter", lambda: write(letter))
        press_key(ESCAPE)
        measure("the list", lambda: click(editor(window, "formula"), "Insert name"))
        press_key(ESCAPE)
        key(ESCAPE)
    best = {what: sorted(times)[len(times) // 2] for what, times in taken.items()}
    print({what: f"{1000 * time_:.1f} ms" for what, time_ in best.items()})
    assert best["selecting"] < 0.05 and best["a letter"] < 0.05 and best["the list"] < 0.1, best
