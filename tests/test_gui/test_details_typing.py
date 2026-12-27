"""What is typed in the details panel and not yet set, and the keys in its fields."""
import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QCheckBox, QMessageBox, QWidget

from hydrosim.gui import catalogue
from hydrosim.model import editing
from hydrosim.model.elements import (
    Constant, Expression, LookupTable, RandomValue, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import series_of
from tests.test_gui.conftest import (
    LEFT, add_by_click, assert_in_step, click_command, click_in_menu, element, in_dialog, item, listed, open_example,
    place, repeat, state,
)
from tests.test_gui.test_adding import key
from tests.test_gui.test_cards import show
from tests.test_gui.test_copy_paste import inner_clipboard  # noqa: F401 (a fixture)
from tests.test_gui.test_details_panel import describe, pages, select
from tests.test_gui.test_details_values import box, edits, editor, fill, reason, values  # noqa: F401 (a fixture)
from tests.test_gui.test_undo import HAWKESBURY

ENTER, TAB, ESCAPE = Qt.Key.Key_Return, Qt.Key.Key_Tab, Qt.Key.Key_Escape
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
REDO = [(Qt.Key.Key_Y, CTRL), (Qt.Key.Key_Z, CTRL | SHIFT)]
OF_THE_MODEL = "description of the model"

# A field of every kind that is typed in: its element, its key, what is typed, and what the model has then
FIELDS = [
    ("Lake", "initial_storage", "42", 42.0),
    ("Lake", "units", "ML", "ML"),
    ("Runoff", "formula", "Rain * 3", "Rain * 3"),
    ("Lake", "name", "Pond", "Pond"),
    ("Lake", "description", "Deep", "Deep"),
    ("", OF_THE_MODEL, "Two dams", "Two dams"),
]


def basin(window) -> None:
    """A model with a field of every kind, and with one problem in another element: Chart shows nothing."""
    show(window, WaterStore("Lake", 10.0, 5.0, 100.0), Constant("Rain", 2.0), Expression("Runoff", "Rain * 2"),
         TimeHistoryResult("Chart"))


def steps(window) -> int:
    """How many steps can be undone, without undoing them."""
    return len(window._history._undo)


def close_lists() -> None:
    """The lists of words that stand open below a field and get all keys."""
    while QApplication.activePopupWidget():
        QApplication.activePopupWidget().hide()


def field(window, name) -> QWidget:
    """The box of a field of the element that is shown, or of the model."""
    if name == OF_THE_MODEL:
        return window._details._description
    own = {"name": values(window).name_box, "description": values(window).description_box}
    return own[name] if name in own else box(window, name)


def text_in(widget) -> str:
    return widget.toPlainText() if hasattr(widget, "toPlainText") else widget.text()


def begin(window, of, name, typed) -> str:
    """Select the element, or none, and type in its field without setting it. Returns the id of the element."""
    select(window, (of,) if of else ())
    fill(field(window, name), typed, leave_with=None)
    return element(window, of).id if of else ""


def in_model(window, element_id, name) -> object:
    return window._description if name == OF_THE_MODEL else getattr(window._graph.get_element(element_id), name)


def click_card(window, name) -> None:
    QTest.mouseClick(window._canvas.viewport(), LEFT, pos=place(window, item(window, name)))


def click_problem_of(window, name) -> None:
    rows = window._problem_list._list
    number = next(n for n, row in enumerate(rows.rows) if row.element_id == element(window, name).id)
    QTest.mouseClick(rows.viewport(), LEFT, pos=rows._place(number).center())


def click_nothing(window) -> None:
    QTest.mouseClick(window._canvas.viewport(), LEFT, pos=QPoint(5, 5))


# ── It goes to its own element ────────────────────────────────────────────────

@pytest.mark.parametrize("of, name, typed, value", FIELDS)
@pytest.mark.parametrize("leave", ["card", "problem", "canvas", "selection"])
def test_a_typed_value_goes_to_its_own_element(window, edits, of, name, typed, value, leave):  # noqa: F811
    basin(window)
    window._act_check.trigger()
    element_id = begin(window, of, name, typed)
    before, count = in_model(window, element_id, name), steps(window)
    assert before != value
    window._details.apply_pending()
    assert in_model(window, element_id, name) == value and steps(window) == count + 1
    window._act_undo.trigger()
    assert in_model(window, element_id, name) == before
    begin(window, of, name, typed)

    said = []
    window._details.edited.connect(lambda *_: said.append(True))
    window._details.description_edited.connect(lambda *_: said.append(True))
    {"card":      lambda: click_card(window, "Chart"),
     "problem":   lambda: click_problem_of(window, "Chart"),
     "canvas":    lambda: click_nothing(window),
     "selection": lambda: select(window, ("Chart",))}[leave]()
    assert in_model(window, element_id, name) == value and steps(window) == count + 1
    assert said == [True]
    if leave != "canvas":
        assert values(window).name_box.text() == "Chart"
    elif of:
        assert pages(window) == ["model"]
    assert element(window, "Rain").value == 2 and element(window, "Chart").description == ""
    assert_in_step(window)
    window._act_undo.trigger()
    assert in_model(window, element_id, name) == before


def test_a_typed_value_that_is_not_allowed_is_dropped_with_its_element(window, edits):  # noqa: F811
    basin(window)
    begin(window, "Lake", "upper_bound", "3")
    count = steps(window)
    click_card(window, "Rain")
    assert values(window).name_box.text() == "Rain" and edits == [] and steps(window) == count
    click_card(window, "Lake")
    assert box(window, "upper_bound").text() == "100" and reason(window, "upper_bound") == ""


def test_a_new_element_leaves_the_typed_value_with_the_old_one(window):
    """By its button in the Build tab and by a drop, neither of which takes the keyboard from the field."""
    basin(window)
    for n, add in enumerate((lambda: add_by_click(window, "Lag"),
                             lambda: window._canvas.element_dropped.emit("Lag", window._canvas.mapToScene(5, 5)))):
        begin(window, "Lake", "initial_storage", f"4{n}")
        count = window._graph.element_count
        add()
        assert element(window, "Lake").initial_storage == 40 + n and window._graph.element_count == count + 1
        window._act_undo.trigger()      # the new element is the last step
        assert element(window, "Lake").initial_storage == 40 + n and window._graph.element_count == count


# ── Commands ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("of, name, typed, value", FIELDS)
def test_f5_and_ctrl_s_take_what_is_typed(window, qtbot, of, name, typed, value):
    path = open_example(window, HAWKESBURY)
    basin(window)
    editing.link(window._graph, element(window, "Lake").id, "storage", element(window, "Chart").id, "series_1")
    window._after_edit()
    element_id = begin(window, of, name, typed)
    key(Qt.Key.Key_S, CTRL)
    graph, _, metadata = ModelSerialiser.load(path)
    saved = metadata["description"] if name == OF_THE_MODEL else getattr(graph.get_element(element_id), name)
    assert saved == value and not window._modified and field(window, name).hasFocus()

    if name == "initial_storage":
        fill(field(window, name), "77", leave_with=None)
    key(Qt.Key.Key_F5)
    assert window._sim_thread is not None
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    if name == "initial_storage":
        assert element(window, "Lake").initial_storage == 77
        assert series_of(window._results_store, "Lake", "storage")[0] == 77
        assert not window._result_mgr.waits and window._run_numbers == window._numbers


@pytest.mark.parametrize("name", ["units", "formula"])
def test_keys_of_the_window_work_while_a_list_of_words_is_open(window, qtbot, name):
    path = open_example(window, HAWKESBURY)
    basin(window)
    of = "Lake" if name == "units" else "Runoff"
    begin(window, of, name, {"units": "m", "formula": "Ra"}[name])
    if name == "formula":       # a name that is not whole is no formula
        QTest.keyClicks(field(window, name), "in + R")
    popup = QApplication.activePopupWidget()
    assert popup is not None and popup.isVisible()
    QTest.keyClick(popup, Qt.Key.Key_A, CTRL)       # a key of the field leaves the list as it is
    QTest.keyClick(popup, Qt.Key.Key_S, CTRL)
    assert not popup.isVisible() and not (window._modified and name == "units")
    if name == "units":
        assert ModelSerialiser.load(path)[0].get_element_by_name("Lake").units == "m"
    else:
        assert reason(window, "formula")


def test_a_typed_value_that_is_not_allowed_does_not_stop_save(window):
    path = open_example(window, HAWKESBURY)
    basin(window)
    begin(window, "Lake", "upper_bound", "3")
    key(Qt.Key.Key_S, CTRL)
    assert ModelSerialiser.load(path)[0].get_element_by_name("Lake").upper_bound == 100
    assert reason(window, "upper_bound") and box(window, "upper_bound").text() == "3" and not window._modified
    begin(window, "Lake", "name", "Rain")
    key(Qt.Key.Key_S, CTRL)
    assert reason(window, "name") and element(window, "Lake") is not None


def test_a_command_that_is_added_later_takes_what_is_typed(window):
    """It is done where commands are made, and before what the command does."""
    basin(window)
    begin(window, "Lake", "initial_storage", "41")
    seen = []
    later = window._command("Later", "new", "Something of a later version")
    later.triggered.connect(lambda: seen.append(element(window, "Lake").initial_storage))
    later.trigger()
    assert seen == [41]


def test_the_other_buttons_take_what_is_typed(window, qtbot):
    basin(window)
    line = window._bottom_line
    begin(window, "Lake", "initial_storage", "41")
    QTest.mouseClick(line._problems, LEFT)
    assert element(window, "Lake").initial_storage == 41 and listed(window) is not None
    begin(window, "Lake", "initial_storage", "42")
    click_command(window, window._act_run)
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    assert element(window, "Lake").initial_storage == 42

    begin(window, "Lake", "initial_storage", "43")
    key(Qt.Key.Key_F4)      # hides the panel
    assert element(window, "Lake").initial_storage == 43 and window._canvas.hasFocus()
    key(Qt.Key.Key_F4)
    begin(window, "Lake", "initial_storage", "44")
    in_dialog(lambda: key(Qt.Key.Key_T, CTRL), lambda dialog: None)
    assert element(window, "Lake").initial_storage == 44

    select(window, ())
    describe(window, "Two dams", leave_with=None)
    in_dialog(lambda: QTest.mouseClick(window._details._settings, LEFT), lambda dialog: None)
    assert window._description == "Two dams"


def test_run_in_the_bottom_line_takes_what_is_typed(window, qtbot):
    basin(window)
    editing.link(window._graph, element(window, "Lake").id, "storage", element(window, "Chart").id, "series_1")
    window._after_edit()
    window._act_run.trigger()
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    begin(window, "Lake", "initial_storage", "41")
    key(ENTER)
    fill(field(window, "initial_storage"), "42", leave_with=None)
    QTest.mouseClick(window._bottom_line._run, LEFT)
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    assert series_of(window._results_store, "Lake", "storage")[0] == 42


# ── Another model, and closing ────────────────────────────────────────────────

@pytest.mark.parametrize("of, name, typed, value", FIELDS)
@pytest.mark.parametrize("way", ["new", "open", "recent", "example", "close"])
def test_closing_and_another_model_take_it_before_they_ask_about_unsaved_changes(
        window, boxes, tmp_path, of, name, typed, value, way):
    path = open_example(window, HAWKESBURY)
    basin(window)
    window._act_save.trigger()
    assert not window._modified
    other = tmp_path / "other.hydrosim"
    ModelSerialiser.save(window._graph, window._sim_settings, other, {"description": "Of the other"})
    element_id = begin(window, of, name, typed)

    boxes.replies = [QMessageBox.StandardButton.Save, *([str(other)] if way == "open" else [])]
    if way == "close":
        window.close()
    elif way == "recent":
        click_in_menu(_button(window, window._act_recent), window._recent_menu.actions()[0])
    elif way == "example":
        click_in_menu(_button(window, window._act_examples), window._example_menu.actions()[0])
    else:
        key(Qt.Key.Key_N if way == "new" else Qt.Key.Key_O, CTRL)
    assert boxes.shown[0][0] == "Unsaved Changes"
    graph, _, metadata = ModelSerialiser.load(path)
    assert (metadata["description"] if name == OF_THE_MODEL else getattr(graph.get_element(element_id), name)) == value
    if way == "new":
        assert window._graph.element_count == 0 and window._description == ""
    if way == "open":
        assert window._description == "Of the other" and element(window, "Lake").initial_storage == 10
    if way != "close":
        window._canvas.setFocus()
        assert not window._modified and not window._history.can_undo


def _button(window, command):
    window._ribbon.show_tab("Home")
    return next(button for button in window._ribbon._rows["Home"].widgets if button.action is command)


def test_a_typed_description_never_goes_to_another_model(window):
    """However that is shown, and also if both have the same description so far."""
    describe(window, "Of the old one", leave_with=None)
    window._start_model(type(window._graph)(), window._default_settings(), saved=True)
    window._canvas.setFocus()
    assert window._description == window._details._description.toPlainText() == ""
    assert not window._modified and not window._history.can_undo


def test_a_cancelled_question_keeps_what_was_typed(window, boxes):
    open_example(window, HAWKESBURY)
    describe(window, "Two dams", leave_with=None)
    boxes.replies = [QMessageBox.StandardButton.Cancel]
    key(Qt.Key.Key_N, CTRL)
    assert window._description == window._details._description.toPlainText() == "Two dams"
    boxes.replies = [QMessageBox.StandardButton.Discard]
    key(Qt.Key.Key_N, CTRL)
    assert window._description == "" and boxes.replies == []


def test_what_is_not_allowed_does_not_stop_another_model(window, boxes):
    open_example(window, HAWKESBURY)
    basin(window)
    window._act_save.trigger()
    begin(window, "Lake", "upper_bound", "3")
    key(Qt.Key.Key_N, CTRL)
    assert boxes.shown == [] and window._graph.element_count == 0 and pages(window) == ["model"]


# ── Escape ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("of, name, typed, value", [*FIELDS, ("Lake", "upper_bound", "3", 3.0)])
def test_escape_puts_the_old_value_back(held_run, window, qtbot, of, name, typed, value):
    basin(window)
    window._act_check.trigger()
    window._act_run.trigger()
    before = window._history.current
    select(window, (of,) if of else ())
    old = text_in(field(window, name))
    fill(field(window, name), typed, leave_with=None)
    if name == "upper_bound":
        key(ENTER)
        assert reason(window, name)
    close_lists()
    key(ESCAPE)
    assert text_in(field(window, name)) == old != typed and window._canvas.hasFocus()
    if name == "upper_bound":
        assert reason(window, name) == ""
    repeat(window, ESCAPE)      # the key is still held
    assert window._history.current == before
    assert window._sim_thread is not None and not window._sim_thread._stop_requested
    assert listed(window) is not None
    key(ESCAPE)     # on the canvas it is the key of Stop
    assert window._sim_thread._stop_requested


def test_escape_in_a_list_of_words_closes_the_list_alone(held_run, window):
    basin(window)
    window._act_run.trigger()
    begin(window, "Lake", "units", "m")
    popup = QApplication.activePopupWidget()
    QTest.keyClick(popup, ESCAPE)
    assert not popup.isVisible() and field(window, "units").text() == "m" and field(window, "units").hasFocus()
    assert not window._sim_thread._stop_requested


def test_escape_in_a_choice_closes_its_list_alone(held_run, window):
    show(window, RandomValue("Flood"))
    window._act_run.trigger()
    select(window, ("Flood",))
    choice = editor(window, "distribution")
    chosen = choice.currentText()
    choice.setFocus()
    choice.showPopup()
    QTest.keyClick(choice.view(), ESCAPE)
    window.activateWindow()     # Windows gives the keyboard back, the offscreen platform does not
    QApplication.processEvents()
    assert not choice.view().isVisible() and choice.hasFocus() and choice.currentText() == chosen
    assert not window._sim_thread._stop_requested
    QTest.keyClick(choice, ESCAPE)
    assert window._canvas.hasFocus() and not window._sim_thread._stop_requested


# ── Keys in a field ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("of, name, typed, value", FIELDS)
def test_keys_in_a_field_work_on_its_text(window, inner_clipboard, of, name, typed, value):  # noqa: F811
    basin(window)
    select(window, ("Rain",))
    window._act_copy.trigger()
    element_id = begin(window, of, name, typed)
    close_lists()
    kept, before, old = window._copied, window._history.current, in_model(window, element_id, name)
    one = field(window, name)
    key(Qt.Key.Key_A, CTRL)
    key(Qt.Key.Key_C, CTRL)
    key(Qt.Key.Key_X, CTRL)
    assert text_in(one) == ""
    for which in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):     # in an empty field too
        key(which)
    key(Qt.Key.Key_C, CTRL)
    key(Qt.Key.Key_V, CTRL)
    assert text_in(one) == typed
    key(Qt.Key.Key_Backspace)
    key(Qt.Key.Key_Home)
    key(Qt.Key.Key_Delete)
    assert text_in(one) == typed[1:-1]
    while text_in(one) != typed:
        key(Qt.Key.Key_Z, CTRL)
    key(*REDO[0])
    assert text_in(one) != typed
    key(Qt.Key.Key_Z, CTRL)
    assert text_in(one) == typed and one.hasFocus()
    assert window._copied == kept and window._history.current == before
    assert in_model(window, element_id, name) == old

    close_lists()
    key(TAB)
    assert in_model(window, element_id, name) == value and not one.hasFocus()
    assert QApplication.focusWidget() is not window._canvas


def test_keys_on_the_canvas_work_as_before(window):
    basin(window)
    select(window, ("Rain",))
    window._canvas.setFocus()
    key(Qt.Key.Key_C, CTRL)
    key(Qt.Key.Key_V, CTRL)
    assert element(window, "Rain_2") is not None
    key(Qt.Key.Key_Backspace)
    assert element(window, "Rain_2") is None
    key(Qt.Key.Key_Z, CTRL)
    assert element(window, "Rain_2") is not None
    key(*REDO[0])
    assert element(window, "Rain_2") is None


@pytest.mark.parametrize("redo", REDO)
@pytest.mark.parametrize("of, name, typed, value", FIELDS)
def test_undo_and_redo_are_never_dead_in_a_field(window, of, name, typed, value, redo):
    basin(window)
    element_id = begin(window, of, name, typed)
    old = in_model(window, element_id, name)
    close_lists()
    key(ENTER)
    count = steps(window)
    assert in_model(window, element_id, name) == value
    key(Qt.Key.Key_Z, CTRL)
    assert in_model(window, element_id, name) == old and steps(window) == count - 1
    assert text_in(field(window, name)) == str(old).removesuffix(".0") and field(window, name).hasFocus()
    key(*redo)
    assert in_model(window, element_id, name) == value and steps(window) == count
    assert text_in(field(window, name)) == typed and field(window, name).hasFocus()


@pytest.mark.parametrize("by_command", [False, True])
@pytest.mark.parametrize("of, name, typed, value", FIELDS)
def test_a_text_that_is_set_is_no_longer_taken_back_as_typed(window, of, name, typed, value, by_command):
    """Also where the same text is typed over it, which changes nothing."""
    basin(window)
    element_id = begin(window, of, name, typed)
    old = in_model(window, element_id, name)
    close_lists()
    key(ENTER)
    fill(field(window, name), typed, leave_with=None)
    close_lists()
    if by_command:
        window._act_zoom_in.trigger()
    else:
        key(ENTER)
    key(Qt.Key.Key_Z, CTRL)
    assert in_model(window, element_id, name) == old


@pytest.mark.parametrize("of, name, typed, value", FIELDS)
def test_a_click_on_undo_while_typing_drops_the_text(window, of, name, typed, value):
    basin(window)
    editing.set_parameters(window._graph, element(window, "Rain").id, {"value": 5.0})
    window._after_edit()
    select(window, (of,) if of else ())
    old_text = text_in(field(window, name))
    element_id = begin(window, of, name, typed)
    old = in_model(window, element_id, name)
    close_lists()
    click_command(window, window._act_undo)
    assert element(window, "Rain").value == 2 and text_in(field(window, name)) == old_text
    window._canvas.setFocus()
    assert in_model(window, element_id, name) == old and window._history.can_redo

    begin(window, of, name, typed)
    close_lists()
    click_command(window, window._act_redo)
    assert element(window, "Rain").value == 5 and text_in(field(window, name)) == old_text
    key(Qt.Key.Key_Z, CTRL)     # and the field has nothing to take back
    assert element(window, "Rain").value == 2 and in_model(window, element_id, name) == old


# ── No value ──────────────────────────────────────────────────────────────────

def no_limit_of(window) -> QCheckBox:
    return editor(window, "upper_bound").findChild(QCheckBox)


def click(check_box) -> None:
    QApplication.processEvents()        # it gets its place
    QTest.mouseClick(check_box, LEFT, pos=QPoint(8, check_box.height() // 2))


def test_unticking_no_limit_waits_for_the_number(window, edits):  # noqa: F811
    window._on_add_requested("WaterStore")
    of, count = window._graph.elements[window._selected_elements()[0]], steps(window)
    no_limit, upper = no_limit_of(window), box(window, "upper_bound")
    assert no_limit.isChecked() and of.upper_bound is None
    click(no_limit)
    assert steps(window) == count and edits == [] and reason(window, "upper_bound") == ""
    assert upper.hasFocus() and upper.lineEdit().selectedText() == upper.text() == "0"
    QTest.keyClicks(upper, "150")
    assert of.upper_bound is None and edits == []
    key(ENTER)
    assert of.upper_bound == 150 and steps(window) == count + 1
    click(no_limit)
    assert of.upper_bound is None and steps(window) == count + 2 and not upper.isEnabled()


@pytest.mark.parametrize("typed", ["", "150"])
def test_ticking_no_limit_again_is_as_if_nothing_was(window, edits, typed):  # noqa: F811
    window._on_add_requested("WaterStore")
    of, history = window._graph.elements[window._selected_elements()[0]], window._history.current
    for again in ("click", "escape", *(["space"] if not typed else [])):
        click(no_limit_of(window))
        QTest.keyClicks(box(window, "upper_bound"), typed)
        if again == "click":
            click(no_limit_of(window))
        elif again == "escape":
            key(ESCAPE)
        else:
            key(TAB)
            assert no_limit_of(window).hasFocus()
            key(Qt.Key.Key_Space)
        assert no_limit_of(window).isChecked() and not box(window, "upper_bound").isEnabled()
    window._canvas.setFocus()
    assert of.upper_bound is None and edits == [] and window._history.current == history


@pytest.mark.parametrize("leave", ["tab", "canvas", "check box", "save"])
def test_the_number_after_no_limit_is_set_by_leaving(window, leave):
    path = open_example(window, HAWKESBURY)
    window._on_add_requested("WaterStore")
    of = window._graph.elements[window._selected_elements()[0]]
    click(no_limit_of(window))
    QTest.keyClicks(box(window, "upper_bound"), "150")
    if leave == "tab":
        key(TAB)
    elif leave == "canvas":
        window._canvas.setFocus()
    elif leave == "check box":      # the mouse goes there, and does not tick it
        QTest.mousePress(no_limit_of(window), LEFT, pos=QPoint(8, 8))
        QTest.mouseRelease(no_limit_of(window), LEFT, pos=QPoint(-50, -50))
        assert of.upper_bound is None
        window._canvas.setFocus()
    else:
        key(Qt.Key.Key_S, CTRL)
        assert ModelSerialiser.load(path)[0].get_element(of.id).upper_bound == 150
    assert of.upper_bound == 150


# ── What is red ───────────────────────────────────────────────────────────────

def test_a_red_reason_is_never_out_of_date(window, edits):  # noqa: F811
    show(window, WaterStore("Lake", 10.0, 5.0, 100.0))
    select(window, ("Lake",))
    of, upper = element(window, "Lake"), box(window, "upper_bound")
    fill(box(window, "initial_storage"), "10")
    fill(upper, "3")
    assert "5" in reason(window, "upper_bound") and of.upper_bound == 100
    fill(box(window, "lower_bound"), "4")
    said = editing.parameters_problem(window._graph, of.id, {"upper_bound": 3.0})
    assert reason(window, "upper_bound") == said and "4" in said and "5" not in said and upper.text() == "3"
    fill(box(window, "lower_bound"), "1")
    fill(box(window, "initial_storage"), "2")
    assert of.lower_bound == 1 and reason(window, "upper_bound") == ""
    assert of.upper_bound == 100 and upper.text() == "3"
    fill(box(window, "lower_bound"), "1.5")
    fill(box(window, "initial_storage"), "9")       # it would be refused again, and says so again
    assert reason(window, "upper_bound") and of.initial_storage == 9
    fill(box(window, "initial_storage"), "2")
    assert reason(window, "upper_bound") == ""
    upper.setFocus()
    key(ENTER)
    assert of.upper_bound == 3 and reason(window, "upper_bound") == ""


def test_a_red_name_is_never_out_of_date(window):
    basin(window)
    select(window, ("Lake",))
    fill(values(window).name_box, "Rain")
    assert reason(window, "name")
    editing.rename(window._graph, element(window, "Rain").id, "Storm")
    window._after_edit()
    assert reason(window, "name") == "" and values(window).name_box.text() == "Rain"
    key(ENTER)
    assert type(element(window, "Rain")) is WaterStore


@pytest.mark.parametrize("kind", [entry.type_name for entry in catalogue.ENTRIES])
def test_nothing_happens_where_nothing_is_typed(window, edits, kind):  # noqa: F811
    """In every box, check box and button of every kind of element, with a command and with Escape."""
    window._on_add_requested(kind)
    before, count = state(window), steps(window)
    boxes = values(window).in_tab_order()
    assert len(boxes) >= 2
    for one in boxes:
        one.setFocus()
        window._act_zoom_in.trigger()
        one.setFocus()
        key(ESCAPE)
    assert edits == [] and state(window) == before and steps(window) == count


def test_an_odd_value_from_a_file_stays(window, edits):  # noqa: F811
    long = "A" * 60
    show(window, WaterStore(long, 1 / 3, 1e-14, None), Constant("Rain"), LookupTable("Curve", points=[]),
         TimeSeries("Series", data=[[0, 1]]))
    element(window, "Rain").value = "none"
    element(window, long).initial_storage = 0.1 + 1e-13
    window._after_edit()
    before, count = state(window), steps(window)
    for name in (long, "Rain", "Curve", "Series"):
        select(window, (name,))
        values(window).name_box.setFocus()
        for _ in range(len(values(window).in_tab_order())):
            key(TAB)
            window._details.apply_pending()
        select(window, ("Curve",) if name != "Curve" else ())
    assert edits == [] and state(window) == before and steps(window) == count
