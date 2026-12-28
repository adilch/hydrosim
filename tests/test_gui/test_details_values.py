"""The name, the description and the values of the selected element in the details panel."""
import time

import pytest
from PyQt6.QtCore import QEvent, QPoint, QRect, Qt
from PyQt6.QtGui import QFocusEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QAbstractButton, QApplication, QCheckBox, QComboBox, QLabel, QLineEdit, QPlainTextEdit, QWidget,
)

from hydrosim.gui.canvas.element_item import second_line
from hydrosim.gui.dialogs import COMMON_UNITS, NumberBox
from hydrosim.gui.dialogs.field_form import FieldForm
from hydrosim.gui.dialogs.formula_box import FormulaBox
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Lag, LookupTable, RandomValue, Reservoir, Selector, TimeHistoryResult,
    TimeSeries, WaterStore,
)
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import LEFT, assert_in_step, contrast, edit, element, fill, open_example, press, state
from tests.test_gui.test_cards import show
from tests.test_gui.test_details_panel import drag_edge, pages, select, small  # noqa: F401 (a fixture)
from tests.test_gui.test_undo import HAWKESBURY

ENTER, TAB = Qt.Key.Key_Return, Qt.Key.Key_Tab


@pytest.fixture
def edits(window):
    """What the panel says that it has changed."""
    said = []
    window._details.edited.connect(lambda links, old_name: said.append((links, old_name)))
    return said


def values(window):
    return window._details._values


def editor(window, key) -> QWidget:
    return values(window).form._editors[key]


def box(window, key) -> QWidget:
    """What is typed or chosen in, also if a check box stands beside it."""
    return editor(window, key).findChild(QWidget, "box") or editor(window, key)


def reason(window, key) -> str:
    """The reason that stands below a field in red, or ""."""
    row = values(window).name_row if key == "name" else values(window).form._rows[key]
    shown = [label for label in row.findChildren(QLabel) if label.isVisible() and theme.ERR_DARK in label.styleSheet()]
    line = values(window).name_box if key == "name" else box(window, key)
    assert bool(shown) == bool(line.property("wrong"))
    for label in shown:
        assert label.mapTo(row, QPoint()).y() >= line.mapTo(row, QPoint(0, line.height())).y()
    return "".join(label.text() for label in shown).replace("\u200b", "")


def steps_back(window) -> int:
    """How many steps can be undone."""
    count = 0
    while window._history.can_undo:
        window._act_undo.trigger()
        count += 1
    for _ in range(count):
        window._act_redo.trigger()
    return count


def lake(window) -> WaterStore:
    show(window, WaterStore("Lake", 10.0, 5.0, 100.0), Constant("Rain", 2.0))
    select(window, ("Lake",))
    return element(window, "Lake")


# ── How it looks ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("type_name", ELEMENT_TYPES)
def test_every_kind_fits_the_narrowest_panel(small, type_name):  # noqa: F811
    window, details = small, small._details
    window._act_toggle_log.trigger()
    window._add_at(type_name, window._canvas.mapToScene(QPoint(100, 100)))
    window._act_check.trigger()
    drag_edge(window, 0)
    QApplication.processEvents()
    assert details.width() == 260 and window._log_dock.isVisible() and window._problem_list.isVisible()

    room = details._scroll.viewport()
    assert details._scroll.horizontalScrollBar().maximum() == 0
    assert details._scroll.widget().width() == room.width()
    form = values(window).form
    shown = [form._editors[field.key] for field in form._element.FIELDS if form._element.applies(field)]
    assert shown and all(one.isVisible() for one in shown)
    for part in values(window).findChildren(QWidget):
        if not part.isVisible() or part.window() is not window:
            continue
        left = part.mapTo(room, QPoint()).x()
        assert 0 <= left and left + part.width() <= room.width(), part
        if isinstance(part, QCheckBox):
            assert part.width() >= part.sizeHint().width(), part.text()
        if isinstance(part, QLabel):
            assert part.height() >= part.heightForWidth(part.width()), part.text()


LONG = " + ".join(["max(0, Rain - 10) * 0.6"] * 6)
SHOWN = {
    **{name: lambda name=name: ELEMENT_TYPES[name]("Shown") for name in ELEMENT_TYPES},
    "a long formula":     lambda: Expression("Shown", LONG),
    "a long description": lambda: Expression("Shown", "2 * Rain", description="A long text about it. " * 20),
    "the model":          lambda: None,
}


@pytest.mark.parametrize("width", [260, 280, 420])
@pytest.mark.parametrize("what", SHOWN)
def test_the_panel_scrolls_only_when_it_must(real_font, window, what, width):
    shown, scroll = SHOWN[what](), window._details._scroll
    show(window, Constant("Rain", 2.0), *([shown] if shown else []))
    if shown:
        select(window, ("Shown",))
    room, page, bar = scroll.viewport(), scroll.widget(), scroll.verticalScrollBar()

    def seen(kind):
        return [part for part in page.findChildren(kind) if part.isVisible()]

    def bottom(part) -> int:
        """Where it ends on the page."""
        return part.mapTo(page, QPoint(0, part.height())).y()

    def check() -> int:
        """Nothing is cut off, and the page is as high as its parts or the view. Returns what the parts need."""
        for text_box in seen(QPlainTextEdit):
            lines = round(text_box.document().size().height())
            most  = theme.FORMULA_ROWS[1] if text_box.objectName() == "box" else 4
            assert (text_box.verticalScrollBar().maximum() > 0) == (lines > most)
            assert text_box.height() >= min(lines, most) * text_box.fontMetrics().lineSpacing()
        for label in seen(QLabel):
            assert label.height() >= label.heightForWidth(label.width()), label.text()
        for formula in seen(FormulaBox):
            places = [button.geometry() for button in formula.buttons]
            assert all(formula.rect().contains(place) for place in places)
            assert not any(one.intersects(other) for one in places for other in places if one is not other)
            assert min(place.top() for place in places) >= seen(QPlainTextEdit)[-1].geometry().bottom()
        parts  = seen(QLabel) + seen(QAbstractButton) + seen(QPlainTextEdit) + seen(QLineEdit) + seen(QComboBox)
        needed = max(bottom(part) for part in parts) + theme.DETAILS_MARGIN
        # A line of the links is a little higher than the letters in it
        assert page.height() <= max(room.height(), needed + 4)
        assert bar.maximum() == page.height() - room.height() and bar.isVisible() == (needed > room.height())
        return needed

    window.resize(1440, 860)
    drag_edge(window, width)
    assert window._details.width() == width
    needed = check()
    if what == "Expression":
        rows = {button.y() for button in values(window).form.formula_box().buttons}
        assert len(rows) == (1 if width == 420 else 2)

    # Too low for the parts: the bar is there, and leads to the last of them
    window.setMinimumHeight(0)
    window.resize(1440, window.height() - room.height() + min(needed - 60, room.height()))
    QApplication.processEvents()
    assert check() > room.height() and bar.maximum() > 0
    bar.setValue(bar.maximum())
    last = max(seen(QLabel) + seen(QAbstractButton), key=bottom)
    assert room.rect().contains(QRect(last.mapTo(room, QPoint()), last.size()))


def test_the_bar_goes_at_once_with_the_page_that_needed_it(small):  # noqa: F811
    """Else a short page is narrower for a moment, for the links of the one before."""
    window, bar = small, small._details._scroll.verticalScrollBar()
    show(window, Constant("Rain"), Lag("Later"), *(Expression(f"Z{n:02}", "Rain") for n in range(40)))
    for _ in range(2):
        select(window, ("Rain",))
        QApplication.processEvents()
        assert bar.isVisible() and bar.maximum() > 0
        select(window, ("Later",))
        QApplication.processEvents()
        assert not bar.isVisible() and bar.maximum() == 0


def test_many_fields_scroll_down(small):  # noqa: F811
    window, scroll = small, small._details._scroll
    show(window, RandomValue("Flood", distribution="pearson3"), Constant("Rain"))
    select(window, ("Rain",))
    QApplication.processEvents()
    assert scroll.verticalScrollBar().maximum() == 0
    drag_edge(window, 0)
    select(window, ("Flood",))
    window._act_toggle_log.trigger()
    QApplication.processEvents()
    assert scroll.verticalScrollBar().maximum() > 0 == scroll.horizontalScrollBar().maximum()
    assert scroll.verticalScrollBar().isVisible()
    last = [one for one in values(window).findChildren(QLineEdit) if one.isVisible()][-1]
    values(window).name_box.setFocus()
    for _ in range(40):         # the Tab key brings each field into sight
        holder = window.focusWidget()
        QTest.keyClick(holder, TAB)
        if window.focusWidget() is last or window.focusWidget() is last.parentWidget():
            break
    assert scroll.viewport().rect().contains(QRect(last.mapTo(scroll.viewport(), QPoint()), last.size()))

    select(window, ("Rain",))
    QApplication.processEvents()
    assert scroll.verticalScrollBar().value() == 0


def test_the_labels_are_those_of_the_fields(real_font, window):
    for type_name in ELEMENT_TYPES:
        window._on_add_requested(type_name)
        of = window._graph.elements[window._selected_elements()[0]]
        texts = [part.text() for kind in (QLabel, QCheckBox) for part in values(window).findChildren(kind)]
        assert texts[0] == "Name" and "Description" in texts
        assert {field.label for field in of.FIELDS} <= set(texts)
        assert words_of_a_programmer(" ".join(field.label for field in of.FIELDS)) == []
        assert values(window).name_box.text() == of.name


def test_a_table_is_a_line_with_its_number_of_rows(window):
    rows = [[float(day), 1.0] for day in range(1365)]
    show(window, TimeSeries("Rain", data=rows), TimeSeries("One", data=rows[:1]), LookupTable("Curve", points=[]))
    for name, key, text in (("Rain", "data", "1,365 rows"), ("One", "data", "1 row"), ("Curve", "points", "0 rows")):
        select(window, (name,))
        assert editor(window, key).text() == text
    select(window, ("Rain",))
    assert second_line(element(window, "Rain")) == editor(window, "data").text()
    editing.set_parameters(window._graph, element(window, "Rain").id, {"data": rows[:7]})
    window._after_edit()
    assert editor(window, "data").text() == "7 rows"


# ── Setting a value ───────────────────────────────────────────────────────────

def test_the_form_says_when_a_value_is_finished(qtbot):
    form, said = FieldForm(WaterStore("Lake")), []
    form.committed.connect(said.append)
    qtbot.addWidget(form)
    with qtbot.waitActive(form):
        form.show()
        form.activateWindow()
    level, units = form._editors["initial_storage"], form._editors["units"]
    level.setFocus()
    said.clear()        # that of the first box
    fill(level, "12", leave_with=None)
    assert said == []
    QTest.keyClick(level, ENTER)
    assert said == ["initial_storage"] and form.value("initial_storage") == 12
    units.setFocus()
    assert said == ["initial_storage"] * 2
    no_limit = form._editors["upper_bound"].findChild(QCheckBox)
    said.clear()
    no_limit.click()
    assert "upper_bound" not in said        # the number is to be typed first
    QTest.keyClick(form._editors["upper_bound"].findChild(NumberBox), ENTER)
    assert said[-1] == "upper_bound"
    said.clear()
    no_limit.click()
    assert said == ["upper_bound"]


def test_enter_sets_a_value_as_one_undo_step(window, edits):
    of, before = lake(window), state(window)
    steps = steps_back(window)
    of = element(window, "Lake")
    select(window, ("Lake",))
    level = box(window, "initial_storage")
    fill(level, "42.5")
    assert of.initial_storage == 42.5 and edits == [([], "")]
    assert level.hasFocus() and level.text() == "42.5" and steps_back(window) == steps + 1
    assert_in_step(window)
    select(window, ("Lake",))
    window._act_undo.trigger()
    assert state(window) == before


@pytest.mark.parametrize("leave", ["tab", "canvas"])
def test_leaving_a_field_sets_it(window, edits, leave):
    of = lake(window)
    level = box(window, "initial_storage")
    fill(level, "42", leave_with=None)
    assert of.initial_storage == 10 and edits == []
    if leave == "tab":
        QTest.keyClick(level, TAB)
        assert window.focusWidget() is box(window, "lower_bound")       # the form is still the same one
    else:
        window._canvas.setFocus()
    assert of.initial_storage == 42 and edits == [([], "")]


def test_another_program_does_not_end_the_typing(window, edits):
    of = lake(window)
    for key in ("initial_storage", "units"):
        fill(box(window, key), "7", leave_with=None)
        for why in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
            QApplication.sendEvent(box(window, key), QFocusEvent(QEvent.Type.FocusOut, why))
        assert edits == [] and of.initial_storage == 10 and of.units == "m3"
        fill(box(window, key), {"initial_storage": "10", "units": "m3"}[key])


def test_a_choice_is_set_at_once(window, edits):
    show(window, TimeSeries("Rain", data=[[0, 1]]), TimeHistoryResult("Chart"), RandomValue("Flood"))
    select(window, ("Rain",))
    editor(window, "interpolation").setCurrentText("Linear")
    assert element(window, "Rain").interpolation.value == "linear" and len(edits) == 1
    select(window, ("Chart",))
    QApplication.processEvents()        # it gets its place
    QTest.mouseClick(editor(window, "show_grid"), LEFT, pos=QPoint(8, editor(window, "show_grid").height() // 2))
    assert element(window, "Chart").show_grid is False and len(edits) == 2
    select(window, ("Flood",))      # another choice has other fields
    form = values(window).form
    assert not editor(window, "skew").isVisible()
    editor(window, "distribution").setCurrentText("Pearson III")
    assert values(window).form is form and editor(window, "skew").isVisible() and len(edits) == 3


def test_no_limit_is_set_at_once(window, edits):
    of = lake(window)
    no_limit = editor(window, "upper_bound").findChild(QCheckBox)
    assert no_limit.text() == "No limit" and not no_limit.isChecked()
    no_limit.click()
    assert of.upper_bound is None and not box(window, "upper_bound").isEnabled() and len(edits) == 1
    editing.set_parameters(window._graph, of.id, {"lower_bound": -5.0})
    window._after_edit()
    no_limit.click()        # it begins with a number, 0, that is not set before the box is left
    assert of.upper_bound is None and reason(window, "upper_bound") == ""
    QTest.keyClick(box(window, "upper_bound"), ENTER)
    assert of.upper_bound is None and reason(window, "upper_bound") == "Initial storage (10) must be from -5 to 0"
    editing.set_parameters(window._graph, of.id, {"units": "ML"})
    window._after_edit()
    assert box(window, "upper_bound").isEnabled() and not no_limit.isChecked()      # what is typed stays
    fill(box(window, "upper_bound"), "60")
    assert of.upper_bound == 60 and reason(window, "upper_bound") == ""


def test_the_same_value_is_no_step(window, edits):
    show(window, WaterStore("Lake", 1 / 3, 0, 7), Expression("Runoff", "2 *  3"), TimeHistoryResult("Chart"))
    before = repr([of.to_dict() for of in window._graph.elements.values()])
    history = window._history.current
    for name in ("Lake", "Runoff", "Chart"):
        select(window, (name,))
        for line in [values(window).name_box, values(window).description_box,
                     *values(window).findChildren(NumberBox),
                     *(one for one in values(window).form.findChildren(QLineEdit)
                       if not isinstance(one.parentWidget(), NumberBox))]:
            if line.isEnabled():
                line.setFocus()
                QTest.keyClick(line, ENTER)
                QTest.keyClick(line, TAB)
    select(window, ("Lake",))
    fill(box(window, "upper_bound"), "7")       # typed again
    level = box(window, "initial_storage")
    shown = level.text()
    QTest.keyClick(level, Qt.Key.Key_End)
    QTest.keyClick(level, Qt.Key.Key_Backspace)
    QTest.keyClicks(level, "3")                 # and typed back, though it is a rounded number
    QTest.keyClick(level, ENTER)
    assert level.text() == shown
    assert edits == [] and window._history.current == history
    assert repr([of.to_dict() for of in window._graph.elements.values()]) == before


def test_the_description_of_an_element(window, edits):
    of = lake(window)
    fill(values(window).description_box, "The upper lake")
    assert of.description == "The upper lake" and edits == [([], "")] and window._description == ""
    select(window, ("Rain",))
    assert values(window).description_box.toPlainText() == ""
    select(window, ("Lake",))
    assert values(window).description_box.toPlainText() == "The upper lake"
    fill(values(window).description_box, "Not kept", leave_with=None)
    window._act_undo.trigger()
    assert values(window).description_box.toPlainText() == ""
    window._canvas.setFocus()
    assert element(window, "Lake").description == ""


def test_what_is_typed_goes_to_the_element_it_was_typed_for(window):
    lake(window)
    fill(box(window, "initial_storage"), "33", leave_with=None)
    select(window, ("Rain",))
    assert element(window, "Lake").initial_storage == 33 and element(window, "Rain").value == 2
    assert box(window, "value").text() == "2" and window._canvas.hasFocus()
    fill(box(window, "value"), "8", leave_with=None)
    editing.delete(window._graph, [element(window, "Rain").id])
    window._after_edit()
    assert pages(window) == ["model"] and window._graph.element_count == 1
    assert_in_step(window)


def test_what_is_typed_does_not_go_to_another_model(window, boxes):
    """The same file opened again has the same elements in it."""
    path = open_example(window, HAWKESBURY)
    select(window, ("SoilMoisture",))
    fill(box(window, "initial_storage"), "33", leave_with=None)
    window._load_file(path)
    assert pages(window) == ["model"] and element(window, "SoilMoisture").initial_storage == 110
    assert not window._modified and not window._history.can_undo


# ── What is not allowed ───────────────────────────────────────────────────────

def test_a_value_that_is_not_allowed(real_font, window, edits):
    of, before = lake(window), state(window)
    said = editing.parameters_problem(window._graph, of.id, {"upper_bound": 3.0})
    assert said
    upper = box(window, "upper_bound")
    fill(upper, "3")
    QApplication.processEvents()
    assert reason(window, "upper_bound") == said
    assert of.upper_bound == 100 and upper.text() == "3" and edits == [] and state(window) == before
    label = next(one for one in values(window).form._rows["upper_bound"].findChildren(QLabel) if one.text() == said)
    assert label.fontInfo().pixelSize() >= 11 and label.height() >= label.heightForWidth(label.width())
    assert contrast(theme.ERR_DARK, theme.PANEL_BG) >= 4.5
    window._canvas.setFocus()
    edge = upper.grab().toImage()
    ratio = edge.devicePixelRatio()
    assert edge.pixelColor(int(20 * ratio), 0).name() == theme.ERR_RED.lower()

    fill(box(window, "initial_storage"), "50")      # another value does not hide it
    assert len(edits) == 1 and reason(window, "upper_bound") == said and upper.text() == "3"
    fill(upper, "80")
    assert of.upper_bound == 80 and reason(window, "upper_bound") == "" and len(edits) == 2
    fill(upper, "3")
    fill(upper, "80")       # the value that the model has
    assert reason(window, "upper_bound") == "" and len(edits) == 2
    fill(upper, "")
    assert reason(window, "upper_bound") == "Upper bound needs a number" and of.upper_bound == 80


def test_it_is_dropped_when_another_element_is_selected(window, edits):
    of = lake(window)
    for other in (("Rain",), (), ("Lake", "Rain")):
        fill(box(window, "upper_bound"), "3")
        assert reason(window, "upper_bound")
        select(window, other)
        select(window, ("Lake",))
        assert box(window, "upper_bound").text() == "100" and reason(window, "upper_bound") == ""
    assert of.upper_bound == 100 and edits == []


def test_a_new_element_with_an_error_takes_its_other_values(window):
    for type_name, key, typed in (("TimeSeries", "units", "mm"), ("Expression", "output_units", "mm")):
        window._on_add_requested(type_name)
        of = window._graph.elements[window._selected_elements()[0]]
        assert of.validate()
        fill(box(window, key), typed)
        assert getattr(of, key) == "mm" and reason(window, key) == ""


def test_a_formula(window):
    show(window, Constant("Rain"), Expression("Runoff", "1"), Selector("Choice"))
    select(window, ("Runoff",))
    formula = box(window, "formula")
    assert isinstance(editor(window, "formula"), FormulaBox)
    fill(formula, "Rain * ")
    assert element(window, "Runoff").formula == "1"
    assert reason(window, "formula") == editing.parameters_problem(
        window._graph, element(window, "Runoff").id, {"formula": "Rain *"})
    fill(formula, "Rain * 2")
    assert element(window, "Runoff").formula == "Rain * 2" and len(window._graph.connections) == 1
    assert reason(window, "formula") == ""

    editing.rename(window._graph, element(window, "Rain").id, "Storm")
    window._after_edit()
    assert editor(window, "formula").text() == "Storm * 2"
    fill(formula, "Sto", leave_with=None)       # the names are those of now
    assert formula._offer.currentCompletion() == "Storm"


def test_a_formula_of_a_selector_that_names_nothing(window, edits):
    show(window, Constant("Rain"), Selector("Choice", otherwise="1"))
    select(window, ("Choice",))
    fill(editor(window, "otherwise"), "Nope + 1")
    assert reason(window, "otherwise") == "Otherwise: Unknown element(s): Nope"
    assert element(window, "Choice").otherwise == "1" and edits == []
    fill(editor(window, "otherwise"), "Rain + 1")
    assert element(window, "Choice").otherwise == "Rain + 1" and reason(window, "otherwise") == ""


# ── The name ──────────────────────────────────────────────────────────────────

def test_a_new_name(window, edits):
    show(window, Constant("Rain"), Expression("Runoff", "Rain * 2"))
    select(window, ("Rain",))
    history = window._history.current
    fill(values(window).name_box, " Storm ")
    of = element(window, "Storm")
    assert edits == [([], "Rain")] and values(window).name_box.text() == "Storm"
    assert element(window, "Runoff").formula == "Storm * 2"
    assert window._scene.element_items[of.id].element.name == window._details._element_name.text() == "Storm"
    assert_in_step(window)
    window._act_undo.trigger()
    assert window._history.current == history and values(window).name_box.text() == "Rain"


def test_a_name_that_is_taken_is_refused(real_font, window, edits):
    long = "A" * 60
    show(window, Constant("Rain"), Constant("Area"), Constant(long))
    select(window, ("Rain",))
    name = values(window).name_box
    for typed in ("Area", "two words", "", long):
        fill(name, typed)
        QApplication.processEvents()
        assert reason(window, "name") == editing.name_problem(window._graph, typed, element(window, "Rain").id) != ""
        assert name.text() == typed and edits == []
        assert window._details._scroll.horizontalScrollBar().maximum() == 0
    fill(name, "Rain")
    assert reason(window, "name") == "" and edits == []


def test_a_chart_without_a_title_has_its_name(window, qtbot):
    """Also after a new name. A title of its own stays."""
    show(window, Constant("Rain"), TimeHistoryResult("Result_1"), TimeHistoryResult("Result_2", title="Soil water"))
    for name in ("Result_1", "Result_2"):
        editing.link(window._graph, element(window, "Rain").id, "value", element(window, name).id, "series_1")
    window._after_edit()
    for name, new, title in (("Result_1", "Flows", "Flows"), ("Result_2", "Levels", "Soil water")):
        edit(window, name, name=new)
        press(window, qtbot, Qt.Key.Key_F5)
        qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
        window._on_element_double_clicked(element(window, new).id)
        assert window._result_mgr._dashboard._current_tab().title == title
    edit(window, "Flows", title="My flows", name="Runoff")
    assert (element(window, "Runoff").title, element(window, "Levels").title) == ("My flows", "Soil water")


def test_what_went_with_a_change_is_told(window, boxes):
    """In the words that follow a dialog."""
    show(window, Constant("Rain"), Expression("Broken", "Rain +"), Lag("Late"))
    select(window, ("Rain",))
    boxes.replies = [None]
    fill(values(window).name_box, "Storm")
    (title, text), = boxes.shown
    assert title == "Formulas left alone" and 'still say "Rain"' in text and "Broken" in text.splitlines()

    boxes.shown.clear()
    boxes.replies = [None]
    window._details.edited.emit(["Weir.Town → Chart"], "")
    (title, text), = boxes.shown
    assert title == "Links removed" and "Weir.Town → Chart" in text.splitlines()


def test_the_letters_of_a_name_in_another_size_tell_nothing(window, boxes):
    show(window, Constant("Rain"), Expression("Broken", "Rain +"))
    select(window, ("Rain",))
    fill(values(window).name_box, "RAIN")
    assert element(window, "RAIN").name == "RAIN" and boxes.shown == []


# ── Undo and redo ─────────────────────────────────────────────────────────────

def test_undo_and_redo_are_shown(window):
    lake(window)
    level = box(window, "initial_storage")
    fill(level, "42")
    window._act_undo.trigger()
    assert box(window, "initial_storage") is level and level.text() == "10" and level.hasFocus()
    window._act_redo.trigger()
    assert level.text() == "42"
    fill(box(window, "upper_bound"), "3")
    fill(level, "7", leave_with=None)
    window._act_undo.trigger()          # drops what is typed
    assert level.text() == "10" and box(window, "upper_bound").text() == "100" and not reason(window, "upper_bound")
    window._canvas.setFocus()
    assert element(window, "Lake").initial_storage == 10 and window._history.can_redo

    window._on_add_requested("Lag")
    assert pages(window) == ["element"] and values(window).name_box.text() == "Lag_1"
    window._act_undo.trigger()
    assert element(window, "Lag_1") is None and pages(window) == ["model"]
    window._act_redo.trigger()
    assert element(window, "Lag_1") is not None
    select(window, ("Lag_1",))
    assert values(window).name_box.text() == "Lag_1"
    fill(box(window, "days"), "4")
    assert element(window, "Lag_1").days == 4


# ── Units and choices ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("of, key", [
    (Constant("One"), "units"), (Expression("One"), "output_units"), (TimeHistoryResult("One"), "y_axis_units")])
def test_units_offer_the_common_ones(window, of, key):
    show(window, type(of)("One"))
    select(window, ("One",))
    of, units = element(window, "One"), editor(window, key)
    offered = units.completer()
    fill(units, "m", leave_with=None)
    assert offered.popup().isVisible()
    assert [offered.model().index(n, 0).data() for n in range(offered.model().rowCount())] == COMMON_UNITS
    QTest.keyClick(offered.popup(), ENTER)              # nothing is chosen: what is typed counts
    assert getattr(of, key) == "m" and not offered.popup().isVisible()
    fill(units, "ML/", leave_with=None)
    QTest.keyClick(offered.popup(), Qt.Key.Key_Down)
    QTest.keyClick(offered.popup(), ENTER)
    assert getattr(of, key) == units.text() == "ML/day"
    fill(units, " L/s ")
    assert getattr(of, key) == units.text() == "L/s"
    fill(units, "")
    assert getattr(of, key) == units.text() == "-"
    fill(units, "")         # no step, and it is a dash again
    assert units.text() == "-"


def test_a_choice_shows_a_value_that_is_not_in_its_list(window, edits):
    show(window, Reservoir("Dam", volume_units="gal"), Constant("Rain"))
    history = window._history.current
    select(window, ("Dam",))
    units = editor(window, "volume_units")
    usual = [label for _, label in next(f for f in Reservoir.FIELDS if f.key == "volume_units").options]
    listed = lambda: [units.itemText(n) for n in range(units.count())]
    assert isinstance(units, QComboBox) and units.currentText() == "gal" and listed() == [*usual, "gal"]
    units.setFocus()
    QTest.keyClick(units, TAB)
    select(window, ("Rain",))
    assert element(window, "Dam").volume_units == "gal" and edits == [] and window._history.current == history
    select(window, ("Dam",))
    units = editor(window, "volume_units")
    fill(box(window, "initial_volume"), "5")
    assert units.currentText() == "gal" and len(edits) == 1
    units.setCurrentText("ML")
    assert element(window, "Dam").volume_units == "ML" and listed() == usual and len(edits) == 2
    window._act_undo.trigger()
    assert units.currentText() == "gal" and listed() == [*usual, "gal"]


def test_an_axis_of_a_chart_says_automatic(window):
    show(window, TimeHistoryResult("Chart"))
    select(window, ("Chart",))
    for key in ("y_min", "y_max"):
        automatic = editor(window, key).findChild(QCheckBox)
        assert automatic.text() == "Automatic" and automatic.isChecked()
    automatic.click()
    fill(box(window, "y_max"), "50")
    assert element(window, "Chart").y_max == 50 and element(window, "Chart").y_min is None


# ── With other parts of the window ────────────────────────────────────────────

def test_a_value_can_be_set_during_a_run(held_run, window, qtbot):
    show(window, Constant("Rain", 2.0), TimeHistoryResult("Chart"))
    editing.link(window._graph, element(window, "Rain").id, "value", element(window, "Chart").id, "series_1")
    window._after_edit()
    select(window, ("Rain",))
    press(window, qtbot, Qt.Key.Key_F5)
    assert window._sim_thread is not None
    assert all(part.isEnabled() for part in values(window).findChildren(QWidget))
    fill(box(window, "value"), "9")
    assert element(window, "Rain").value == 9 and window._sim_thread is not None
    held_run.set()
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    assert window._result_mgr.has(element(window, "Chart").id) and box(window, "value").text() == "9"


def test_the_tab_key_goes_through_the_panel(window):
    """From the canvas side into the name and the fields, and on to the bottom line, though the form is a new one."""
    lake(window)
    select(window, ("Rain",))
    select(window, ("Lake",))
    values(window).name_box.setFocus()
    order = [values(window).name_box, values(window).description_box, box(window, "units"),
             box(window, "initial_storage"), box(window, "lower_bound"), box(window, "upper_bound"),
             editor(window, "upper_bound").findChild(QCheckBox)]
    for widget in order:
        assert window.focusWidget() is widget
        QTest.keyClick(widget, TAB)
    assert window._bottom_line.isAncestorOf(window.focusWidget())


def test_selecting_among_200_elements_takes_less_than_50_ms(real_font, window):
    kinds = ["RandomValue", "WaterStore", "TimeHistoryResult", "Expression", "Reservoir"]
    for n in range(200):
        window._graph.add_element(window._create_element_of_type(kinds[n % 5], (150.0 * (n % 20), 60.0 * (n // 20))))
    window._after_edit()
    cards = list(window._scene.element_items.values())
    taken = {}
    for kind, card in zip(kinds, cards):
        times = []
        for _ in range(5):
            select(window, ())
            cards[-1].setSelected(True)
            QApplication.processEvents()
            cards[-1].setSelected(False)
            start = time.perf_counter()
            card.setSelected(True)
            QApplication.processEvents()
            times.append(time.perf_counter() - start)
            assert values(window).name_box.text() == card.element.name and values(window).isVisible()
        taken[kind] = min(times)
    print({kind: f"{1000 * best:.0f} ms" for kind, best in taken.items()})
    assert max(taken.values()) < 0.05, taken


def test_a_long_series_is_shown_as_fast(real_font, window):
    for n in range(199):
        window._graph.add_element(window._create_element_of_type("Constant", (150.0 * (n % 20), 60.0 * (n // 20))))
    window._graph.add_element(TimeSeries("Rain", data=[[n / 24, 1.0] for n in range(100_000)]))
    window._after_edit()
    card = window._scene.element_items[element(window, "Rain").id]
    selecting, showing = [], []
    for n in range(5):
        select(window, ())
        QApplication.processEvents()
        start = time.perf_counter()
        card.setSelected(True)
        QApplication.processEvents()
        selecting.append(time.perf_counter() - start)
        assert values(window).name_box.text() == "Rain" and editor(window, "data").text() == "100,000 rows"

        editing.set_parameters(window._graph, card.element.id, {"units": f"mm{n}"})
        start = time.perf_counter()
        window._show_details()
        QApplication.processEvents()
        showing.append(time.perf_counter() - start)
        assert editor(window, "units").text() == f"mm{n}"
    taken = {"selecting": min(selecting), "showing again": min(showing)}
    print({what: f"{1000 * best:.0f} ms" for what, best in taken.items()})
    assert max(taken.values()) < 0.05, taken
