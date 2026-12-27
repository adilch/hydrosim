"""
The line at the bottom of the window, the list of problems that it opens, and the log, which
nobody but the user opens.
"""
import time

import pytest
from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui import main_window
from hydrosim.gui.bottom_line import BottomLine, RunState, time_text
from hydrosim.gui.problem_list import ProblemList
from hydrosim.gui.results.hydrograph_widget import ResultsDashboard
from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant, Expression, Lag, TimeHistoryResult, TimeSeries
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level, Problem, problems_of
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.test_gui.conftest import (
    LEFT, add_by_click, click_command, edit, element, item, listed, log_text, move_mouse_to, offers_a_run,
    open_example, place, press, problems_shown, repeat, run_state, step_shown, text_contrast,
)
from tests.test_gui.test_many_runs import lake_model, many, set_runs, start
from tests.test_gui.test_undo import HAWKESBURY, redo, run, undo

NOTE, WARNING, ERROR = Level
YEAR  = SimulationSettings(0.0, 365.0, 1.0, "elapsed", None)
CLICK = "Click, or press Enter, to show this element"

# What the elements of model_with() are told
SHORT    = "Time Series 'Rain' ends"        # where the text of the warning begins
UNLINKED = ("error", "'Late' has nothing linked to its input 'input'. Link an output to this input.")


def model_with(*problems):
    """
    A chart with an input for each of these, which are all that is wrong with the model apart from
    notes: "error" for a Lag without an input, "warning" for a series that ends too early.
    """
    graph, chart = ModelGraph(), TimeHistoryResult("Chart", element_id="chart", position=(400.0, 0.0))
    editing.add(graph, chart)
    chart.description = "What is shown"
    good = Constant("Use", 1.0, element_id="use")
    for number, new in enumerate([good, *(
            {"error": lambda: Lag("Late", element_id="late"),
             "warning": lambda: TimeSeries("Rain", data=[(0.0, 1.0), (10.0, 2.0)], element_id="rain")}[kind]()
            for kind in problems)], start=1):
        new.position, new.description = (0.0, 150.0 * number), "What it stands for"
        editing.add(graph, new)
        editing.link(graph, new.id, "value", chart.id, chart.growing_inputs()[-1])
    return graph


def show(window, *problems, settings=YEAR):
    window._start_model(model_with(*problems), settings, saved=True)


def click_problems(window):
    QTest.mouseClick(window._bottom_line._problems, LEFT)


def rows(window):
    return window._problem_list._list


def row_of(window, text):
    """The number of the only row in the list with this text."""
    (number,) = [number for number, row in enumerate(rows(window).rows) if text in row.text]
    return number


def rect_of(window, number):
    return rows(window).visualRect(rows(window).model().index(number, 0))


def click_row(window, text):
    shown = rows(window)
    shown.scrollTo(shown.model().index(row_of(window, text), 0))
    middle = rect_of(window, row_of(window, text)).center()
    assert shown.isVisible() and shown.viewport().rect().contains(middle)
    QTest.mouseClick(shown.viewport(), LEFT, pos=middle)


def key(qtbot, which, modifier=Qt.KeyboardModifier.NoModifier):
    """Press a key where the keyboard is."""
    qtbot.keyClick(QApplication.focusWidget(), which, modifier)


def checked(qtbot, window):
    """Wait for the check after an edit."""
    qtbot.waitUntil(lambda: not window._check_timer.isActive(), timeout=2000)


@pytest.fixture
def checks(monkeypatch):
    """The models that are checked from now on, by the number of their elements."""
    seen = []

    def count(graph, settings):
        seen.append(graph.element_count)
        return problems_of(graph, settings)

    monkeypatch.setattr(main_window, "problems_of", count)
    return seen


@pytest.fixture
def failing(monkeypatch):
    """Every run fails."""
    monkeypatch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)


# ── The problems in the line ──────────────────────────────────────────────────

@pytest.mark.parametrize("problems, text, look", [
    ([], "No problems", "good"),
    ([NOTE, NOTE], "No problems", "good"),
    ([WARNING], "1 problem", "warning"),
    ([WARNING, NOTE, WARNING], "2 problems", "warning"),
    ([ERROR], "1 problem", "error"),
    ([WARNING, ERROR], "2 problems", "error"),
    ([WARNING] * 1200, "1,200 problems", "warning"),
])
def test_the_number_of_problems(qtbot, problems, text, look):
    line = BottomLine()
    qtbot.addWidget(line)
    line.set_problems([Problem(level, "Something is wrong") for level in problems])
    assert line._problems.text() == text and line._problems.property("look") == look
    assert not line._problems.icon().isNull()


def test_the_problems_of_the_model(window, qtbot):
    assert problems_shown(window) == "No problems"
    show(window)
    assert problems_shown(window) == "No problems"
    show(window, "warning")
    assert problems_shown(window) == "1 problem"
    show(window, "warning", "error")
    assert problems_shown(window) == "2 problems"


def test_ten_quick_edits_give_one_check(window, qtbot, checks):
    """300 ms after the last one."""
    show(window)
    checks.clear()
    for number in range(10):
        editing.add(window._graph, Constant(f"C{number}"))
        window._after_edit()
        qtbot.wait(20)
    last = time.perf_counter()
    assert checks == []
    qtbot.waitUntil(lambda: checks != [], timeout=2000)
    assert time.perf_counter() - last > 0.25
    qtbot.wait(400)
    assert checks == [12]


def test_the_old_number_stays_until_the_check(window, qtbot):
    show(window, "error")
    item(window, "Late").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert problems_shown(window) == "1 problem"
    checked(qtbot, window)
    assert problems_shown(window) == "No problems"


def test_another_model_is_checked_at_once(window, qtbot, home, checks):
    """The number of the model before is not that of this one."""
    path = home / "wrong.hydrosim"
    ModelSerialiser.save(model_with("warning", "error"), YEAR, path)
    window._load_file(path)
    assert checks == [4] and problems_shown(window) == "2 problems"
    item(window, "Late").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert checks == [4]
    undo(window, qtbot)
    assert checks == [4, 4] and problems_shown(window) == "2 problems"
    redo(window, qtbot)
    assert checks == [4, 4, 3] and problems_shown(window) == "1 problem"
    window._saved_state = window._history.current
    window._act_new.trigger()
    assert checks == [4, 4, 3, 0] and problems_shown(window) == "No problems"
    qtbot.wait(400)
    assert checks == [4, 4, 3, 0]


def test_a_check_changes_nothing_else(window, qtbot):
    show(window, "warning", "error")
    window._canvas.zoom_in()
    item(window, "Use").setSelected(True)
    edit(window, "Use", lambda dialog: dialog._value_spin.setValue(3))
    window._canvas.horizontalScrollBar().setValue(77)

    def all_of_it():
        canvas = window._canvas
        return (window._scene.selectedItems(), canvas.transform(), canvas.mapToScene(QPoint()), window._history.current,
                window._history.can_undo, window._modified, QApplication.focusWidget(), run_state(window),
                snapshot.take(window._graph, window._sim_settings), window.windowTitle())

    before = all_of_it()
    assert window._check_timer.isActive()
    checked(qtbot, window)
    assert all_of_it() == before


def test_a_check_that_fails_is_told_in_the_list(window, qtbot, boxes, monkeypatch):
    """No message, and not "No problems", which nobody knows."""
    show(window)
    monkeypatch.setattr(ModelValidator, "get_warnings", lambda *_: 1 / 0)
    editing.add(window._graph, Constant("Rain"))
    window._after_edit()
    checked(qtbot, window)
    assert problems_shown(window) == "1 problem" and boxes.shown == []
    click_problems(window)
    assert listed(window) == [("warning", "The model could not be checked. The log says why.")]
    assert "ZeroDivisionError" in log_text(window) and window._log_dock.isHidden()


def test_no_check_after_the_window_is_closed(window, qtbot, checks):
    show(window)
    editing.add(window._graph, Constant("Rain"))
    window._after_edit()
    window._saved_state = window._history.current
    checks.clear()
    assert window.close()
    qtbot.wait(400)
    assert checks == []


# ── The list ──────────────────────────────────────────────────────────────────

def test_what_the_list_says(window, qtbot):
    """Errors, warnings and notes, each with what to do."""
    show(window, "warning", "error")
    element(window, "Use").description = ""
    window._after_edit()
    assert listed(window) is None
    click_problems(window)      # which checks at once
    shown = listed(window)
    assert [sign for sign, _ in shown] == ["error", "warning", "note"]
    assert shown[0] == UNLINKED
    assert shown[2] == ("note", "'Use' has no description. Write what it stands for, for others who read the model.")
    assert problems_shown(window) == "2 problems"
    model = rows(window).model()
    spoken = [model.data(model.index(n, 0), Qt.ItemDataRole.AccessibleTextRole).split(":")[0] for n in range(3)]
    assert spoken == ["Error", "Warning", "Note"]


def test_the_list_without_problems(window):
    show(window)
    click_command(window, window._act_check)
    assert listed(window) == [("no_problems", "No problems")]


def test_the_list_lies_at_the_left_above_the_line(window, qtbot):
    window.resize(1280, 768)
    window._start_model(crowd_of_problems(40), YEAR, saved=True)
    click_problems(window)
    panel, canvas = window._problem_list, window._canvas

    def corner():
        return panel.geometry().left(), panel.geometry().bottom()

    assert panel.width() == 420
    assert 0.38 * canvas.height() <= panel.height() <= 0.4 * canvas.height() + 1
    assert corner() == (canvas.geometry().left() + 8, canvas.geometry().bottom() - 8)
    assert rows(window).verticalScrollBar().maximum() > 0
    window.resize(1100, 740)
    assert corner() == (canvas.geometry().left() + 8, canvas.geometry().bottom() - 8)
    window._ribbon.set_row_shown(False)
    qtbot.waitUntil(lambda: corner() == (canvas.geometry().left() + 8, canvas.geometry().bottom() - 8))
    window._ribbon.set_row_shown(True)
    click_command(window, window._act_toggle_log)
    qtbot.waitUntil(lambda: corner() == (canvas.geometry().left() + 8, canvas.geometry().bottom() - 8))
    assert canvas.geometry().contains(panel.geometry())


def test_a_short_list_is_as_high_as_its_rows(window):
    show(window)
    click_problems(window)
    assert window._problem_list.height() < 80 and rows(window).verticalScrollBar().maximum() == 0


def crowd_of_problems(number):
    """A model with this many errors, one of each element, E0 to E…"""
    graph = ModelGraph()
    for n in range(number):
        new = Lag(f"E{n}", element_id=f"e{n}", position=(-1900.0 + 220 * (n % 17), -1400.0 + 140 * (n // 17 % 20)))
        new.description = "What it stands for"
        editing.add(graph, new)
        if n % 8 == 0:
            chart = TimeHistoryResult(f"Chart{n // 8 or ''}", position=(1900.0, 1300.0))
            chart.description = "What is shown"
            editing.add(graph, chart)
        editing.link(graph, new.id, "value", chart.id, chart.growing_inputs()[-1])
    return graph


def named(number):
    return f"'E{number}' has nothing linked"


# ── A problem and its element ─────────────────────────────────────────────────

def middle_of(window, name):
    """Where the middle of a card is on the canvas."""
    card = item(window, name)
    return window._canvas.mapFromScene(card.mapToScene(card._card_rect().center()))


def outline(window, name):
    card = item(window, name)
    return window._canvas.mapFromScene(card.mapToScene(card._card_rect())).boundingRect()


def assert_in_sight(window, name):
    """Nothing hides the card, nor the edge of the canvas."""
    canvas, panel = window._canvas.viewport(), window._problem_list
    behind = QRect(canvas.mapFrom(panel.parentWidget(), panel.pos()), panel.size())
    assert canvas.rect().contains(outline(window, name)) and not behind.intersects(outline(window, name))


@pytest.mark.parametrize("zoom", [0.5, 1.0, 1.7])
def test_a_click_shows_the_element(window, qtbot, zoom):
    window.resize(1500, 900)
    window._start_model(crowd_of_problems(100), YEAR, saved=True)
    window._canvas.zoom_reset()
    window._canvas._zoom_by(zoom)
    item(window, "Chart").setSelected(True)
    click_problems(window)
    click_row(window, named(60))
    assert window._scene.selectedItems() == [item(window, "E60")]
    assert window._canvas.transform().m11() == pytest.approx(zoom)
    middle = window._canvas.viewport().rect().center()
    assert (middle_of(window, "E60") - middle).manhattanLength() <= 4
    assert_in_sight(window, "E60")
    assert not window._history.can_undo and not window._modified
    assert QApplication.focusWidget() is rows(window) and window._problem_list.isVisible()


@pytest.mark.parametrize("name", ["E0", "E16", "E50", "E99"])
@pytest.mark.parametrize("zoom", [0.4, 1.0, 2.0])
def test_the_element_is_not_behind_the_list(window, name, zoom):
    """Also in the smallest window, at the edge of the canvas and in a large picture."""
    window.resize(1024, 700)
    window._start_model(crowd_of_problems(100), YEAR, saved=True)
    window._canvas.zoom_reset()
    window._canvas._zoom_by(zoom)
    click_problems(window)
    click_row(window, named(name[1:]))
    assert_in_sight(window, name)


def test_a_large_card_is_seen_whole_beside_the_list(window):
    """In the smallest window, with the log open. Beside the details panel too, there would be no room for it."""
    window.resize(1024, 700)
    window._act_details.trigger()
    graph = crowd_of_problems(8)
    graph.get_element_by_name("Chart").description = ""
    window._start_model(graph, YEAR, saved=True)
    click_command(window, window._act_toggle_log)
    window._canvas.zoom_reset()
    window._canvas._zoom_by(2.0)
    click_problems(window)
    click_row(window, "'Chart' has no description")
    card = outline(window, "Chart")
    assert window._canvas.viewport().rect().contains(card)
    assert card.left() > window._problem_list.geometry().right()


def test_a_new_element_does_not_lie_behind_the_list(window):
    window.resize(1024, 700)
    window._start_model(crowd_of_problems(40), YEAR, saved=True)
    window._canvas.centerOn(3000, 3000)
    click_problems(window)
    for _ in range(9):
        assert_in_sight(window, add_by_click(window, "Constant").name)


def test_the_element_is_gone(window, qtbot):
    """Before the check has noticed: nothing happens, and the list is brought up to date."""
    show(window, "error", "warning")
    click_problems(window)
    item(window, "Late").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    item(window, "Use").setSelected(True)
    before = window._canvas.mapToScene(QPoint())
    assert [sign for sign, _ in listed(window)] == ["error", "warning"]
    click_row(window, "'Late' has nothing linked")
    assert [sign for sign, _ in listed(window)] == ["warning"] and problems_shown(window) == "1 problem"
    assert window._scene.selectedItems() == [item(window, "Use")]
    assert window._canvas.mapToScene(QPoint()) == before


def test_a_row_without_an_element_does_nothing(window, qtbot):
    start(window, graph=lake_model(charts=()))
    item(window, "Lake").setSelected(True)
    click_problems(window)
    asked = []
    window._problem_list.element_clicked.connect(asked.append)
    click_row(window, "nothing to show")
    key(qtbot, Qt.Key.Key_Return)
    assert asked == [] and window._scene.selectedItems() == [item(window, "Lake")]
    shown = rows(window)
    tips = {row.element_id is None: shown.model().data(shown.model().index(n, 0), Qt.ItemDataRole.ToolTipRole)
            for n, row in enumerate(shown.rows)}
    assert tips == {True: None, False: CLICK}


def test_a_click_while_a_card_is_dragged(window, qtbot):
    """The card goes back to its place, as with everything else that ends a drag."""
    show(window, "error")
    window._canvas.zoom_reset()
    click_problems(window)
    before = item(window, "Use").pos()
    viewport, start_at = window._canvas.viewport(), place(window, item(window, "Use"))
    qtbot.mousePress(viewport, LEFT, pos=start_at)
    qtbot.mouseMove(viewport, start_at + QPoint(30, 30))
    rows(window).setFocus()
    key(qtbot, Qt.Key.Key_Return)
    assert item(window, "Use").pos() == before and window._scene.mouseGrabberItem() is None
    assert window._scene.selectedItems() == [item(window, "Late")]


# ── While the list is open ────────────────────────────────────────────────────

def test_a_repaired_problem_goes_and_the_rest_stays_in_place(window, qtbot):
    window._start_model(crowd_of_problems(60), YEAR, saved=True)
    click_problems(window)
    shown = rows(window)
    click_row(window, named(30))
    click_row(window, named(31))
    chosen_at, height = rect_of(window, shown.currentIndex().row()).top(), window._problem_list.height()

    editing.delete(window._graph, ["e3", "e40"])        # one above and one below what is in view
    window._after_edit()
    checked(qtbot, window)
    assert problems_shown(window) == "58 problems" and len(listed(window)) == 58
    assert named(31) in shown.rows[shown.currentIndex().row()].text
    assert rect_of(window, shown.currentIndex().row()).top() == chosen_at
    assert window._problem_list.height() == height

    editing.delete(window._graph, ["e31"])              # the one that is chosen
    window._after_edit()
    checked(qtbot, window)
    assert named(32) in shown.rows[shown.currentIndex().row()].text
    assert rect_of(window, shown.currentIndex().row()).top() == chosen_at


def test_the_place_stays_if_the_text_of_the_chosen_problem_changes(window, qtbot):
    window._start_model(crowd_of_problems(60), YEAR, saved=True)
    click_problems(window)
    click_row(window, named(30))
    edit(window, "E30", lambda dialog: dialog._name_field.setText("Late"))
    checked(qtbot, window)
    assert "'Late' has nothing linked" in rows(window).rows[rows(window).currentIndex().row()].text


def test_the_last_problem_goes(window, qtbot):
    show(window, "error")
    click_problems(window)
    height = window._problem_list.height()
    editing.delete(window._graph, ["late"])
    window._after_edit()
    checked(qtbot, window)
    assert listed(window) == [("no_problems", "No problems")]
    assert window._problem_list.height() == height
    assert QApplication.focusWidget() is rows(window)       # so that Escape closes it
    key(qtbot, Qt.Key.Key_Escape)
    assert listed(window) is None
    click_problems(window)
    assert window._problem_list.height() < height       # nothing is under the mouse any more


def test_the_list_gets_higher_with_more_problems(window, qtbot):
    show(window)
    click_problems(window)
    low = window._problem_list.height()
    show(window, "error", "warning")
    assert window._problem_list.height() > low and rows(window).verticalScrollBar().maximum() == 0


class Paints(QObject):
    """Counts how often a widget is drawn or gets another place."""

    def __init__(self, *widgets):
        super().__init__()
        self.count = 0
        for widget in widgets:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        self.count += event.type() in (QEvent.Type.Paint, QEvent.Type.Resize, QEvent.Type.Move)
        return False


def test_a_check_that_finds_the_same_draws_nothing(window, qtbot):
    show(window, "error", "warning")
    click_problems(window)
    move_mouse_to(window._ribbon)
    qtbot.wait(50)
    paints = Paints(window._problem_list, rows(window), rows(window).viewport(), window._bottom_line._problems)
    window._check()
    qtbot.wait(50)
    assert paints.count == 0


def test_a_thousand_problems_open_quickly(real_font, window, qtbot):
    window._start_model(crowd_of_problems(1000), YEAR, saved=True)
    assert problems_shown(window) == "1,000 problems"
    window._canvas.viewport().repaint()     # else the canvas is drawn with the list, and counts
    problems = window._problems

    def times():
        """Of the first time that a list opens, of the second, and of a change while it is open."""
        shown = ProblemList(window._canvas)
        for _ in range(2):
            began = time.perf_counter()
            shown.show_problems(problems, [])
            shown.open()
            shown.repaint()
            yield time.perf_counter() - began
            assert len(shown._list.rows) == 1000 and shown._list.verticalScrollBar().maximum() > 10_000
            shown.hide()
        shown.open()
        began = time.perf_counter()
        shown.show_problems(problems[1:], [])
        shown.repaint()
        yield time.perf_counter() - began
        shown.hide()

    # The best of several tries, as other work on the computer can hold up any one of them
    best = [min(tries) for tries in zip(*(times() for _ in range(5)))]
    assert len(best) == 3 and max(best) < 0.2, best


# ── How it closes ─────────────────────────────────────────────────────────────

def test_escape_closes_the_list(window, qtbot):
    show(window, "error")
    click_problems(window)
    assert QApplication.focusWidget() is rows(window)
    key(qtbot, Qt.Key.Key_Escape)
    assert listed(window) is None and QApplication.focusWidget() is window._canvas
    item(window, "Late").setSelected(True)
    key(qtbot, Qt.Key.Key_Delete)
    assert element(window, "Late") is None


def test_escape_on_the_canvas_leaves_the_list_open(window, qtbot):
    show(window, "error")
    click_problems(window)
    window._canvas.setFocus()
    key(qtbot, Qt.Key.Key_Escape)
    assert listed(window) is not None


@pytest.mark.parametrize("at", ["row", "cross"])
def test_escape_in_the_list_does_not_stop_a_run(window, qtbot, held_run, at):
    """The next one does."""
    show(window, "warning")
    click_command(window, window._act_run)
    thread = window._sim_thread
    click_problems(window)
    if at == "cross":
        window._problem_list._close.setFocus()
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)        # Qt finds out who gets it
    assert listed(window) is None and not thread._stop_requested
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    assert thread._stop_requested


def test_a_held_escape_closes_the_list_and_no_more(window, qtbot, held_run):
    """The key repeats, and the canvas has the keyboard by then."""
    show(window, "warning")
    click_command(window, window._act_run)
    thread = window._sim_thread
    click_problems(window)
    QTest.keyPress(window.windowHandle(), Qt.Key.Key_Escape)
    assert listed(window) is None and QApplication.focusWidget() is window._canvas
    repeat(window, Qt.Key.Key_Escape)
    assert not thread._stop_requested
    QTest.keyRelease(window.windowHandle(), Qt.Key.Key_Escape)
    QTest.keyPress(window.windowHandle(), Qt.Key.Key_Escape)
    assert thread._stop_requested


def test_a_held_f5_makes_one_run(window, qtbot):
    start(window)
    for number in (1, 2):
        QTest.keyPress(window.windowHandle(), Qt.Key.Key_F5)
        assert window._run_count == number
        qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
        repeat(window, Qt.Key.Key_F5)
        assert window._run_count == number and window._sim_thread is None
        QTest.keyRelease(window.windowHandle(), Qt.Key.Key_F5)


def test_the_cross_and_a_second_click_close_the_list(window):
    show(window, "error")
    click_problems(window)
    # Without Escape: after a failed run the list is open, and the canvas has the keyboard
    assert window._problem_list._close.toolTip() == "Close the list"
    QTest.mouseClick(window._problem_list._close, LEFT)
    assert listed(window) is None and QApplication.focusWidget() is window._canvas
    click_problems(window)
    click_problems(window)
    assert listed(window) is None and QApplication.focusWidget() is window._canvas


def test_the_list_stays_open_at_a_click_elsewhere(window, qtbot):
    show(window, "error")
    click_problems(window)
    qtbot.mouseClick(window._canvas.viewport(), LEFT, pos=QPoint(900, 40))
    add_by_click(window, "Constant")
    assert listed(window) is not None


def test_check_opens_the_list_and_never_closes_it(window, qtbot):
    show(window, "error")
    window._ribbon.show_tab("Run")
    for _ in range(2):
        click_command(window, window._act_check)
        assert listed(window)[0] == UNLINKED and QApplication.focusWidget() is rows(window)
        window._canvas.setFocus()


def test_the_list_with_the_keyboard_alone(window, qtbot):
    """From the canvas to the problems, through the list, to an element, and back."""
    window._start_model(crowd_of_problems(5), YEAR, saved=True)
    details = [window._details._description, window._details._settings]
    for part in (*details, window._bottom_line._problems):
        key(qtbot, Qt.Key.Key_Tab)
        assert QApplication.focusWidget() is part
    key(qtbot, Qt.Key.Key_Space)
    shown = rows(window)
    assert QApplication.focusWidget() is shown and shown.currentIndex().row() == 0
    for _ in range(2):
        key(qtbot, Qt.Key.Key_Down)
    assert window._scene.selectedItems() == []
    key(qtbot, Qt.Key.Key_Return)
    assert window._scene.selectedItems() == [item(window, "E2")]
    key(qtbot, Qt.Key.Key_Up)
    key(qtbot, Qt.Key.Key_Enter)
    assert window._scene.selectedItems() == [item(window, "E1")]
    window._scene.clearSelection()
    key(qtbot, Qt.Key.Key_End)
    assert shown.currentIndex().row() == 4
    key(qtbot, Qt.Key.Key_Tab)
    assert QApplication.focusWidget() is window._problem_list._close
    for part in (*details, window._bottom_line._problems):
        key(qtbot, Qt.Key.Key_Tab)
        assert QApplication.focusWidget() is part
    for _ in range(4):
        key(qtbot, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is shown
    key(qtbot, Qt.Key.Key_Escape)
    assert listed(window) is None and QApplication.focusWidget() is window._canvas


def test_the_arrow_keys_pass_over_a_heading(window, qtbot):
    show(window, "warning")
    window._problem_list.show_problems(
        [Problem(ERROR, "One"), Problem(WARNING, "Two")], [Problem(WARNING, "Three"), Problem(NOTE, "Four")])
    window._problem_list.open()
    seen = []
    for _ in range(5):
        seen.append(rows(window).currentIndex().row())
        key(qtbot, Qt.Key.Key_Down)
    assert seen == [0, 1, 3, 4, 4]


@pytest.mark.parametrize("which", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_del_in_the_list_deletes_the_element_of_the_row(window, qtbot, which):
    window._start_model(crowd_of_problems(3), YEAR, saved=True)
    click_problems(window)
    click_row(window, named(1))
    key(qtbot, which)
    assert element(window, "E1") is None and window._graph.element_count == 3
    assert listed(window) is not None and QApplication.focusWidget() is rows(window)

    # Another one, before the check and after it: the next row was not asked for
    key(qtbot, which)
    checked(qtbot, window)
    assert named(2) in rows(window).rows[rows(window).currentIndex().row()].text
    key(qtbot, which)
    assert window._graph.element_count == 3 and problems_shown(window) == "2 problems"

    undo(window, qtbot)
    assert element(window, "E1") is not None and problems_shown(window) == "3 problems"
    assert listed(window) is not None and QApplication.focusWidget() is rows(window)


def test_del_in_the_list_after_the_arrow_keys(window, qtbot):
    """What is selected on the canvas is still the element of another row, and stays."""
    window._start_model(crowd_of_problems(3), YEAR, saved=True)
    click_problems(window)
    click_row(window, named(0))
    key(qtbot, Qt.Key.Key_Down)
    key(qtbot, Qt.Key.Key_Delete)
    assert window._graph.element_count == 4 and window._scene.selectedItems() == [item(window, "E0")]
    key(qtbot, Qt.Key.Key_Return)
    key(qtbot, Qt.Key.Key_Delete)
    assert element(window, "E1") is None and window._graph.element_count == 3


@pytest.mark.parametrize("selected", ["nothing", "another", "one more", "a link", "off"])
def test_del_in_the_list_deletes_nothing_else(window, qtbot, selected):
    """Only the element of the row, and only if it alone is selected."""
    show(window, "error")
    click_problems(window)
    click_row(window, "'Late' has nothing linked")
    if selected in ("nothing", "another"):
        window._scene.clearSelection()
    if selected in ("another", "one more"):
        item(window, "Use").setSelected(True)
    if selected == "a link":
        next(iter(window._scene.connection_items.values())).setSelected(True)
    if selected == "off":
        window._act_delete.set_available(False, "Not now")
    before = window._history.current
    key(qtbot, Qt.Key.Key_Delete)
    assert window._history.current is before and window._graph.element_count == 3
    assert listed(window) is not None and QApplication.focusWidget() is rows(window)


def test_del_on_a_row_without_an_element(window, qtbot):
    start(window, graph=lake_model(charts=()))
    item(window, "Lake").setSelected(True)
    click_problems(window)
    click_row(window, "nothing to show")
    key(qtbot, Qt.Key.Key_Delete)
    assert element(window, "Lake") is not None and window._scene.selectedItems() == [item(window, "Lake")]


def test_del_in_the_list_during_a_run(window, qtbot, held_run):
    """As on the canvas: the run has a model of its own."""
    show(window, "warning")
    click_command(window, window._act_run)
    click_problems(window)
    click_row(window, "'Rain' end")
    key(qtbot, Qt.Key.Key_Delete)
    assert element(window, "Rain") is None and window._sim_thread is not None
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert run_state(window) == "Results out of date"


# ── The state of the run ──────────────────────────────────────────────────────

def test_the_state_from_the_start_to_old_results(window, qtbot, held_run):
    assert run_state(window) == "Ready" and not offers_a_run(window)
    path = open_example(window, HAWKESBURY)
    assert run_state(window) == "Model loaded"
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.4))
    assert run_state(window) == "Ready" and not offers_a_run(window)

    press(window, qtbot, Qt.Key.Key_F5)
    assert run_state(window) == "Running, 0 %"
    window._sim_thread.progress.emit(0.4)
    assert run_state(window) == "Running, 40 %" and not offers_a_run(window)
    window._act_save.trigger()
    assert run_state(window) == "Running, 40 %"
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert run_state(window) == "Finished, 365 steps" and not offers_a_run(window)

    window._act_save.trigger()
    assert run_state(window) == "Saved" and not offers_a_run(window)
    edit(window, "RunoffCoeff", lambda dialog: dialog._value_spin.setValue(0.5))
    assert run_state(window) == "Results out of date" and offers_a_run(window)
    window._act_save.trigger()
    assert run_state(window) == "Saved, results out of date" and offers_a_run(window)
    undo(window, qtbot)
    assert run_state(window) == "Finished, 365 steps" and not offers_a_run(window)
    redo(window, qtbot)
    assert run_state(window) == "Results out of date"
    click_command(window, window._act_clear)
    assert run_state(window) == "Ready" and not offers_a_run(window)
    window._load_file(path)
    assert run_state(window) == "Model loaded"


def test_the_file_state_ends_with_an_edit_only(window, qtbot):
    """OK in a dialog without a change is none."""
    open_example(window, HAWKESBURY)
    edit(window, "RunoffCoeff", lambda dialog: None)
    assert run_state(window) == "Model loaded"
    edit(window, "RunoffCoeff", lambda dialog: dialog._name_field.setText("Coeff"))
    assert run_state(window) == "Ready"


@pytest.mark.parametrize("fraction, text", [
    (0.0, "0 %"), (0.29, "29 %"), (0.5749, "57 %"), (0.999, "99 %"), (1.0, "100 %")])
def test_the_percentage_of_a_run(window, qtbot, held_run, fraction, text):
    """It is 100 only when all is done."""
    start(window, runs=3)
    press(window, qtbot, Qt.Key.Key_F5)
    window._sim_thread.progress.emit(fraction)
    assert run_state(window) == f"Running, {text}"


def test_the_state_after_many_runs(window, qtbot):
    start(window, runs=100, steps=365)
    run(window, qtbot)
    assert run_state(window) == "Finished, 100 runs of 365 steps"
    assert step_shown(window) == "Daily, 365 steps, 100 runs"


@pytest.mark.parametrize("old_results", [False, True])
def test_the_state_after_a_stop(window, qtbot, held_run, old_results):
    start(window, runs=3)
    if old_results:
        held_run.set()
        run(window, qtbot)
        held_run.clear()
        set_runs(window, 4)
    press(window, qtbot, Qt.Key.Key_F5)
    press(window, qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert run_state(window) == ("Stopped, results out of date" if old_results else "Stopped")
    assert offers_a_run(window) == old_results
    set_runs(window, 5)
    assert run_state(window) == ("Results out of date" if old_results else "Ready")


def test_run_in_the_bottom_line(window, qtbot, held_run):
    start(window, runs=3)
    held_run.set()
    run(window, qtbot)
    set_runs(window, 5)
    held_run.clear()
    again = window._bottom_line._run
    assert again.text() == "Run" and again.isEnabled() and again.toolTip() == window._act_run.toolTip()
    again.setFocus()
    key(qtbot, Qt.Key.Key_Space)
    assert run_state(window) == "Running, 0 %" and not offers_a_run(window)
    assert QApplication.focusWidget() is window._canvas
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert run_state(window) == "Finished, 5 runs of 30 steps"
    window._start_model(lake_model(), many(3), saved=True)
    assert not offers_a_run(window)


def test_run_in_the_bottom_line_without_elements(window, qtbot):
    """A button that cannot be used is not offered, though the results are out of date."""
    start(window, runs=3)
    run(window, qtbot)
    set_runs(window, 4)
    assert offers_a_run(window)
    for card in window._scene.element_items.values():
        card.setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    assert window._graph.element_count == 0
    assert run_state(window) == "Results out of date" and not offers_a_run(window)
    undo(window, qtbot)
    assert run_state(window) == "Results out of date" and offers_a_run(window)


# ── The timestep ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("days, text", [
    (1.0, "Daily"), (1 / 24, "Hourly"), (0.041667, "Hourly"), (0.25, "Step 6 hours"), (0.5, "Step 12 hours"),
    (0.1667, "Step 4 hours"), (0.3, "Step 7.2 hours"), (7.0, "Step 7 days"), (2.5, "Step 2.5 days"),
    (30.4375, "Step 30.4375 days"), (0.010417, "Step 15 minutes"), (0.000694, "Step 1 minute"),
    (0.00034722222, "Step 30 seconds"), (1 / 86_400, "Step 1 second"), (0.142857, "Step 0.142857 days"),
    (1000.0, "Step 1000 days"),
])
def test_the_timestep_as_people_say_it(days, text):
    settings = SimulationSettings(0.0, 365.0, days, "elapsed", None)
    assert time_text(settings.dt, 365) == f"{text}, 365 steps"


def test_the_length_of_the_run(window):
    assert step_shown(window) == "Daily, 365 steps"
    for days, steps, runs, text in (
            (1 / 24, 8760, 1, "Hourly, 8,760 steps"), (0.25, 1460, 1, "Step 6 hours, 1,460 steps"),
            (1.0, 1, 1, "Daily, 1 step"), (1.0, 365, 100, "Daily, 365 steps, 100 runs"),
            (0.25, 1460, 1000, "Step 6 hours, 1,460 steps, 1,000 runs")):
        settings = SimulationSettings(0.0, days * steps, days, "elapsed", None, runs=runs)
        window._start_model(lake_model(), settings, saved=True)
        assert step_shown(window) == text


# ── What a run says ───────────────────────────────────────────────────────────

FAILED_FORMULA = "Expression 'Loss' could not be worked out in"


def with_a_formula_that_fails():
    """'Loss' has no value in any step, which only a run finds out."""
    graph = lake_model()
    editing.add(graph, Expression("Loss", "log(Rain - 5)", element_id="loss"))
    for shown in graph.elements.values():
        shown.description = "What it stands for"
    return graph


def lines_of_the_run(window):
    """What stands under the heading in the open list, or None if there is no heading."""
    shown = listed(window)
    if ("", "In the last run") not in shown:
        return None
    return shown[shown.index(("", "In the last run")) + 1:]


def test_the_warnings_of_a_run_are_seen(window, qtbot):
    start(window, graph=with_a_formula_that_fails())
    element(window, "Lake").upper_bound = 1e9       # nor does it overflow
    window._after_edit()
    checked(qtbot, window)
    before = window._problems
    count = sum(problem.level > NOTE for problem in before)
    run(window, qtbot)
    warnings = window._results_store.warnings
    assert any(line.startswith(FAILED_FORMULA) for line in warnings) and log_text(window) != ""
    assert problems_shown(window) == f"{count + len(warnings)} problem{'s' if count + len(warnings) > 1 else ''}"
    assert window._bottom_line._problems.property("look") == "warning"
    assert window._log_dock.isHidden() and listed(window) is None
    click_problems(window)
    assert lines_of_the_run(window) == [("warning", f"{line}.") for line in warnings]

    # They count while the results are those of the model, and stay in the list
    edit(window, "Use", lambda dialog: dialog._value_spin.setValue(0.7))
    checked(qtbot, window)
    counted = "No problems" if not count else f"{count} problem{'s' if count > 1 else ''}"
    assert problems_shown(window) == counted and lines_of_the_run(window) == [("warning", f"{line}.") for line in warnings]
    undo(window, qtbot)
    assert problems_shown(window) == f"{count + len(warnings)} problem{'s' if count + len(warnings) > 1 else ''}"


def overflows(window):
    """In how many steps the lake of lake_model() was over its 8, in each run, from the rain that it got."""
    counts = []
    for rain in window._results_store.get_runs("rain", "value"):
        level, count = 5.0, 0
        for inflow in rain:
            level += inflow - 0.8
            count += level > 8
            level = min(level, 8.0)
        counts.append(count)
    return counts


@pytest.mark.parametrize("runs", [1, 20])
def test_an_overflow_is_a_note_that_does_not_count(window, qtbot, runs):
    start(window, runs=runs)
    run(window, qtbot)
    counts = overflows(window)
    amount = f"{counts[0]} of 30 steps" if runs == 1 else f"{sum(map(bool, counts))} of 20 runs"
    line   = f"'Lake' overflowed in {amount}."
    assert problems_shown(window) == "No problems" and window._bottom_line._problems.property("look") == "good"
    click_problems(window)
    assert lines_of_the_run(window) == [("note", line)]
    model = rows(window).model()
    assert model.data(model.index(row_of(window, "overflowed"), 0), Qt.ItemDataRole.AccessibleTextRole) == f"Note: {line}"


def test_an_overflow_stands_below_the_warnings_of_the_run(window, qtbot):
    start(window, graph=with_a_formula_that_fails())
    run(window, qtbot)
    click_problems(window)
    (sign, warning), note = lines_of_the_run(window)
    assert sign == "warning" and warning.startswith(FAILED_FORMULA)
    assert note == ("note", f"'Lake' overflowed in {overflows(window)[0]} of 30 steps.")
    assert problems_shown(window) == "1 problem" and window._bottom_line._problems.property("look") == "warning"


def test_the_example_has_no_problems_after_its_run(window, qtbot):
    window._on_open_example("Water supply system")
    run(window, qtbot)
    assert problems_shown(window) == "No problems" and run_state(window) == "Finished, 100 runs of 365 steps"
    click_problems(window)
    assert lines_of_the_run(window) == [("note", "'Dam' overflowed in 61 of 100 runs.")]


@pytest.mark.parametrize("ending", ["next run", "clear", "new", "open"])
def test_the_warnings_of_a_run_go(window, qtbot, home, ending):
    start(window, graph=with_a_formula_that_fails())
    run(window, qtbot)
    click_problems(window)
    assert lines_of_the_run(window)
    if ending == "next run":
        editing.set_formula(window._graph, "loss", "Rain * 2")
        element(window, "Lake").upper_bound = 1e9
        window._after_edit()
        run(window, qtbot)
        assert window._results_store.warnings == []
    elif ending == "clear":
        click_command(window, window._act_clear)
    elif ending == "new":
        window._act_new.trigger()
    else:
        open_example(window, HAWKESBURY)
    assert lines_of_the_run(window) is None and problems_shown(window) == "No problems"


def test_a_stop_leaves_the_warnings_of_the_results(window, qtbot, held_run):
    held_run.set()
    start(window, graph=with_a_formula_that_fails())
    run(window, qtbot)
    held_run.clear()
    said = problems_shown(window)
    press(window, qtbot, Qt.Key.Key_F5)
    press(window, qtbot, Qt.Key.Key_Escape)
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert run_state(window) == "Stopped" and problems_shown(window) == said != "No problems"
    click_problems(window)
    assert lines_of_the_run(window)


def test_a_run_that_fails(window, qtbot, boxes, failing):
    start(window, runs=3)
    focus = QApplication.focusWidget()
    run(window, qtbot)
    assert run_state(window) == "The run failed" and boxes.shown == [] and window._log_dock.isHidden()
    assert lines_of_the_run(window) == [("error", "The run failed: division by zero.")]
    assert problems_shown(window) == "1 problem" and window._bottom_line._problems.property("look") == "error"
    assert QApplication.focusWidget() is focus      # nobody has asked for the list
    text = log_text(window)
    assert "ERROR: division by zero" in text and "ERROR — Simulation Error: division by zero" in text

    set_runs(window, 4)
    assert run_state(window) == "Ready"
    checked(qtbot, window)
    assert problems_shown(window) == "No problems"
    assert lines_of_the_run(window) == [("error", "The run failed: division by zero.")]


def test_the_reason_is_in_view_below_many_notes(window, qtbot, failing):
    graph = with_a_formula_that_fails()
    for n in range(30):
        editing.add(graph, Constant(f"C{n}"))
    start(window, graph=graph)
    for was_open in (False, True):
        if was_open:
            rows(window).scrollToTop()
        run(window, qtbot)
        shown = rows(window)
        assert listed(window)[shown.currentIndex().row()] == ("error", "The run failed: division by zero.")
        for text in ("In the last run", "The run failed"):
            assert shown.viewport().rect().contains(rect_of(window, row_of(window, text)))


def test_a_failed_run_after_old_results(window, qtbot, monkeypatch):
    start(window, graph=with_a_formula_that_fails())
    run(window, qtbot)
    set_runs(window, 1, seed=8)
    with monkeypatch.context() as patch:
        patch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)
        run(window, qtbot)
    assert run_state(window) == "The run failed, results out of date" and offers_a_run(window)
    assert lines_of_the_run(window) == [("error", "The run failed: division by zero.")]     # the others were said before
    run(window, qtbot)
    assert run_state(window) == "Finished, 30 steps"
    assert [sign for sign, _ in lines_of_the_run(window)] == ["warning", "note"]


@pytest.mark.parametrize("said", [True, False])
def test_results_count_again_after_another_model_has_failed(window, qtbot, monkeypatch, said):
    """
    An undo leads back to the model that gave them. What counts is what a run said of the model as it
    is now, also if that was nothing.
    """
    start(window, graph=with_a_formula_that_fails() if said else lake_model())
    if not said:
        element(window, "Lake").upper_bound = 1e9
        window._after_edit()
    run(window, qtbot)
    of_the_results = (problems_shown(window), window._bottom_line._problems.property("look"))
    assert of_the_results == (("1 problem", "warning") if said else ("No problems", "good"))
    set_runs(window, 1, seed=8)
    with monkeypatch.context() as patch:
        patch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)
        run(window, qtbot)
    failed = [("error", "The run failed: division by zero.")]
    assert lines_of_the_run(window) == failed and window._bottom_line._problems.property("look") == "error"

    undo(window, qtbot)
    assert run_state(window) == "Finished, 30 steps"
    assert (problems_shown(window), window._bottom_line._problems.property("look")) == of_the_results
    if said:
        assert [sign for sign, _ in lines_of_the_run(window)] == ["warning", "note"]
    else:
        assert lines_of_the_run(window) is None
    redo(window, qtbot)
    assert lines_of_the_run(window) == failed
    assert problems_shown(window) == "1 problem" and window._bottom_line._problems.property("look") == "error"
    set_runs(window, 1, seed=9)         # which is neither of the two
    checked(qtbot, window)
    assert lines_of_the_run(window) == failed and problems_shown(window) == "No problems"


def test_a_run_that_fails_after_an_undo_back_to_the_results(window, qtbot, held_run, monkeypatch):
    """The window says that the run failed, so the list has the reason, though the results are up to date."""
    held_run.set()
    start(window, graph=with_a_formula_that_fails())
    run(window, qtbot)
    held_run.clear()
    set_runs(window, 1, seed=8)
    monkeypatch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)
    press(window, qtbot, Qt.Key.Key_F5)
    undo(window, qtbot)
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert run_state(window) == "The run failed" and problems_shown(window) == "1 problem"
    assert window._bottom_line._problems.property("look") == "warning"      # that of the results
    assert lines_of_the_run(window)[0] == ("error", "The run failed: division by zero.")
    assert [sign for sign, _ in lines_of_the_run(window)] == ["error", "warning", "note"]


@pytest.mark.parametrize("ending", ["clear", "new", "open"])
def test_the_reason_of_a_failed_run_goes(window, qtbot, failing, ending):
    """Also that of the first run, which leaves no results."""
    start(window)
    run(window, qtbot)
    assert lines_of_the_run(window) == [("error", "The run failed: division by zero.")]
    if ending == "clear":
        click_command(window, window._act_clear)
    elif ending == "new":
        window._act_new.trigger()
    else:
        open_example(window, HAWKESBURY)
    assert lines_of_the_run(window) is None and problems_shown(window) == "No problems"
    assert run_state(window) == ("Model loaded" if ending == "open" else "Ready")
    assert not window._act_clear.isEnabled()


def test_a_failed_first_run_after_a_change_of_the_model(window, qtbot, failing):
    """The reason counts as long as the model is the one that failed, and can be cleared all the time."""
    start(window)
    run(window, qtbot)
    assert problems_shown(window) == "1 problem"
    set_runs(window, 3)
    checked(qtbot, window)
    assert problems_shown(window) == "No problems" and run_state(window) == "Ready"
    undo(window, qtbot)
    assert problems_shown(window) == "1 problem"
    redo(window, qtbot)
    assert problems_shown(window) == "No problems"
    assert lines_of_the_run(window) == [("error", "The run failed: division by zero.")]
    assert window._act_clear.toolTip() == "Clear results\nRemove the results of the last run, and what it said"
    click_command(window, window._act_clear)
    assert lines_of_the_run(window) is None and problems_shown(window) == "No problems"
    assert window._act_clear.toolTip() == "Clear results\nRun the model first"


def test_no_run_if_the_check_fails(window, qtbot, boxes, monkeypatch):
    """Nobody knows whether the model can run, and the list says so."""
    start(window)
    monkeypatch.setattr(ModelValidator, "get_warnings", lambda *_: 1 / 0)
    press(window, qtbot, Qt.Key.Key_F5)
    assert window._sim_thread is None and window._run_count == 0
    assert listed(window) == [("warning", "The model could not be checked. The log says why.")]
    assert boxes.shown == [] and run_state(window) == "Ready"


def test_a_model_that_only_the_run_refuses(window, qtbot, monkeypatch):
    """The list says what is wrong, and not only how much."""
    show(window, "error")
    monkeypatch.setattr(main_window, "problems_of", lambda *_: [])
    run(window, qtbot)
    sign, text = UNLINKED
    assert run_state(window) == "The run failed"
    assert lines_of_the_run(window) == [(sign, f"The run failed: {text}")]
    assert "validation error" not in log_text(window)


def test_the_numbers_are_worked_out_only_to_compare(window, qtbot, monkeypatch):
    """With a long series that takes a while, and it would be at every edit."""
    count, original = [], snapshot.numbers
    monkeypatch.setattr(snapshot, "numbers", lambda state: count.append(1) or original(state))

    def in_edits():
        count.clear()
        for runs in (5, 6):
            set_runs(window, runs)
            checked(qtbot, window)
        undo(window, qtbot)
        redo(window, qtbot)
        return len(count)

    start(window)
    assert in_edits() == 0
    run(window, qtbot)
    assert run_state(window) == "Finished, 6 runs of 30 steps"
    assert in_edits() == 4                  # once for each
    click_command(window, window._act_clear)
    assert in_edits() == 0
    with monkeypatch.context() as patch:
        patch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)
        run(window, qtbot)
    assert problems_shown(window) == "1 problem"
    assert in_edits() == 4 and problems_shown(window) == "1 problem"


def test_run_with_errors_opens_the_list(window, qtbot, boxes, checks):
    """At once, with the errors of the model as it is now."""
    show(window)
    editing.add(window._graph, Lag("Late", element_id="late"))
    editing.link(window._graph, "late", "value", "chart", element(window, "Chart").growing_inputs()[-1])
    window._after_edit()
    checks.clear()
    press(window, qtbot, Qt.Key.Key_F5)
    assert checks == [3] and window._sim_thread is None and window._act_run.isEnabled()
    assert listed(window)[0] == UNLINKED and problems_shown(window) == "1 problem"
    assert boxes.shown == [] and window._log_dock.isHidden() and run_state(window) == "Ready"
    assert QApplication.focusWidget() is rows(window)
    assert "✗" not in log_text(window)
    qtbot.wait(400)
    assert checks == [3]


def test_run_with_errors_in_debug_mode(window, qtbot, boxes):
    show(window, "error")
    click_command(window, window._act_debug)
    press(window, qtbot, Qt.Key.Key_F5)
    assert listed(window)[0] == UNLINKED and boxes.shown == []
    text = log_text(window)
    assert "Model validation failed — 1 error(s):" in text
    assert "  ✗  'Late' has nothing linked to its input 'input'  → Link an output to this input" in text


def test_a_run_without_elements_does_nothing(window, boxes):
    """Its command is off, and says why."""
    window._on_run()
    assert boxes.shown == [] and window._sim_thread is None and run_state(window) == "Ready"


# ── The log ───────────────────────────────────────────────────────────────────

def test_the_log_stays_closed(window, qtbot, boxes, home):
    """Whatever happens, also with a warning and an error."""
    open_example(window, HAWKESBURY)
    window._act_save.trigger()
    run(window, qtbot)
    window._start_model(with_a_formula_that_fails(), YEAR, saved=True)
    run(window, qtbot)
    boxes.replies = [QMessageBox.StandardButton.Ok] * 2
    lake, use = element(window, "Lake").id, element(window, "Use").id
    window._link(use, "value", lake, "nothing")
    window._load_file(home / "missing.hydrosim")
    assert [title for title, _ in boxes.shown] == ["Cannot Connect", "File Not Found"]
    text = log_text(window)
    for said in ("Loaded: ", "Simulation complete", FAILED_FORMULA, "WARNING — Cannot Connect", "ERROR — File Not Found"):
        assert said in text
    assert window._log_dock.isHidden() and not window._act_toggle_log.isChecked()


def test_the_log_opens_by_its_command_and_with_debug_mode(window):
    click_command(window, window._act_toggle_log)
    assert window._log_dock.isVisible()
    click_command(window, window._act_toggle_log)
    assert window._log_dock.isHidden()
    window._verb_actions[25].trigger()
    assert window._log_dock.isHidden()      # a level alone does not switch it on
    click_command(window, window._act_debug)
    assert window._log_dock.isVisible() and window._act_toggle_log.isChecked()
    assert "Debug Mode ON" in log_text(window)
    window._log_dock.close()
    click_command(window, window._act_debug)
    assert window._log_dock.isHidden() and "Debug Mode OFF" in log_text(window)


def test_a_warning_in_debug_mode_is_seen(window, boxes):
    """It stands in the log, as long as that is open."""
    start(window)
    click_command(window, window._act_debug)
    window._link("use", "value", "lake", "nothing")
    assert boxes.shown == [] and "WARNING — Cannot Connect" in log_text(window)
    window._log_dock.close()
    boxes.replies = [QMessageBox.StandardButton.Ok]
    window._link("use", "value", "lake", "nothing")
    assert [title for title, _ in boxes.shown] == ["Cannot Connect"]


def test_a_warning_in_debug_mode_is_in_sight(window, boxes):
    """Also if the user has scrolled up. While a box says it, the log stays where it is."""
    start(window)
    window._act_toggle_log.trigger()
    for number in range(200):
        window.log(f"Line {number}")
    place = window._log_dock._text.verticalScrollBar()
    assert window._log_dock.isVisible() and place.maximum() > 0
    place.setValue(0)
    boxes.replies = [QMessageBox.StandardButton.Ok]
    window._link("use", "value", "lake", "nothing")
    assert len(boxes.shown) == 1 and place.value() == 0
    click_command(window, window._act_debug)
    place.setValue(0)
    window._link("use", "value", "lake", "nothing")
    assert len(boxes.shown) == 1 and place.value() == place.maximum()


def test_the_tooltip_of_debug_says_that_the_log_opens(window):
    assert window._act_debug.toolTip() == (
        "Debug (Ctrl+D)\nOpen the log, and write the values of all elements to it during a run, and warnings as well")


# ── The results window ────────────────────────────────────────────────────────

NOTE_ON_OLD_RESULTS = "The model has changed since this run"


def test_the_note_on_old_results(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    click_command(window, window._act_results)
    dashboard = window._result_mgr._dashboard
    note = dashboard._old
    assert not note.isVisible()
    set_runs(window, 4)
    assert note.isVisible() and note._text.text() == NOTE_ON_OLD_RESULTS
    undo(window, qtbot)
    assert not note.isVisible()
    redo(window, qtbot)
    dashboard.close()
    click_command(window, window._act_results)
    assert note.isVisible()
    run(window, qtbot)
    assert window._result_mgr._dashboard is dashboard and not note.isVisible()


def test_the_note_after_an_edit_during_the_run(window, qtbot, held_run):
    """The window of these results is made after the edit."""
    start(window, runs=3)
    press(window, qtbot, Qt.Key.Key_F5)
    set_runs(window, 4)
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    assert run_state(window) == "Results out of date"
    click_command(window, window._act_results)
    assert window._result_mgr._dashboard._old.isVisible()


# ── Whether it can be read ────────────────────────────────────────────────────

def text_of(button):
    """Where the words of a button are, without its icon and its frame."""
    left = 24 if not button.icon().isNull() else 3
    return button.rect().adjusted(left, 3, -3, -3)


@pytest.mark.parametrize("state", list(RunState))
def test_every_state_can_be_read(real_font, qtbot, state):
    line = BottomLine()
    qtbot.addWidget(line)
    line.resize(1024, 28)
    line.set_model("Lake")
    line.set_step("Daily, 365 steps")
    line.set_run(state, "Something about it", run_again=True)
    line.show()
    for text in (line._name, line._state, line._step):
        assert text_contrast(text) >= 4.5, text.text()


@pytest.mark.parametrize("level", [NOTE, WARNING, ERROR])
@pytest.mark.parametrize("which", ["_problems", "_run", "_zoom", "_zoom_in", "_zoom_out"])
def test_every_button_can_be_read_in_every_state(real_font, window, which, level):
    line = window._bottom_line
    line.set_problems([Problem(level, "Something is wrong")])
    line.set_run(RunState.OUT_OF_DATE, "Results out of date", run_again=True)
    line.set_run_available(True, "")
    button = getattr(line, which)
    part = text_of(button)
    move_mouse_to(window._ribbon)
    assert text_contrast(button, part) >= 4.5
    button.setFocus()
    assert button.hasFocus() and text_contrast(button, part) >= 4.5
    move_mouse_to(button)
    assert button.underMouse() and text_contrast(button, part) >= 4.5
    button.setDown(True)
    assert text_contrast(button, part) >= 4.5


def test_the_keyboard_and_the_mouse_are_seen_on_the_buttons(real_font, window):
    line = window._bottom_line
    line.set_run(RunState.OUT_OF_DATE, "Results out of date", run_again=True)
    line.set_run_available(True, "")
    move_mouse_to(window._ribbon)
    for button in (line._problems, line._run, line._zoom, line._zoom_in, line._zoom_out):
        window._canvas.setFocus()
        pictures = [button.grab().toImage()]
        button.setFocus()
        pictures.append(button.grab().toImage())
        window._canvas.setFocus()
        move_mouse_to(button)
        pictures.append(button.grab().toImage())
        assert pictures[0] != pictures[1] and pictures[0] != pictures[2]


@pytest.mark.parametrize("sign", ["error", "warning", "note", "of the run"])
@pytest.mark.parametrize("look", ["plain", "under the mouse", "chosen", "with the keyboard"])
def test_every_row_can_be_read(real_font, window, sign, look):
    problems = [Problem(level, "Something is wrong here", "Do something about it", "chart")
                for level in (ERROR, WARNING, NOTE)]
    show(window)
    window._problem_list.show_problems(problems, [Problem(WARNING, "The run has said this")])
    window._problem_list.open(take_keyboard=False)
    shown  = rows(window)
    number = ["error", "warning", "note", "of the run"].index(sign) + (sign == "of the run")
    shown.setCurrentIndex(shown.model().index(number if look in ("chosen", "with the keyboard") else (number + 1) % 3, 0))
    if look == "with the keyboard":
        shown.setFocus()
    place_of_row = rect_of(window, number)
    if look == "under the mouse":
        move_mouse_to(shown.viewport(), place_of_row.center())
    else:
        move_mouse_to(window._ribbon)
    lines = [place_of_row.adjusted(36, 4, -4, 0)]
    lines[0].setHeight(18)
    if sign != "of the run":
        lines.append(lines[0].translated(0, 19))
    for part in lines:
        assert text_contrast(shown.viewport(), part) >= 4.5
    icon = QRect(place_of_row.left() + 12, place_of_row.top() + 7, 16, 16)
    assert text_contrast(shown.viewport(), icon) >= 3


def test_the_note_and_the_heading_can_be_read(real_font, window, qtbot):
    dashboard = ResultsDashboard()
    qtbot.addWidget(dashboard)
    dashboard.set_out_of_date(True)
    dashboard.show()
    assert text_contrast(dashboard._old._text) >= 4.5
    show(window)
    window._problem_list.show_problems([], [Problem(WARNING, "The run has said this")])
    window._problem_list.open()
    assert text_contrast(rows(window).viewport(), rect_of(window, 0)) >= 4.5


def test_a_long_name_fits_into_the_list(real_font, window):
    """It has no spaces, and is broken where the line ends."""
    show(window)
    name = "Farm_and_orchard_supply_of_the_whole_valley_" * 3
    window._problem_list.show_problems([Problem(ERROR, f"'{name}' has nothing linked to its input 'input'")], [])
    window._problem_list.open()
    window._problem_list.resize(420, 300)
    shown = rows(window)
    assert shown._painter._layout(shown.rows[0])[0].size().width() <= 420 - 36 - 14 + 1
    assert rect_of(window, 0).height() >= 3 * 15


def test_the_line_fits_into_the_smallest_window(real_font, window, qtbot):
    """With a long name, which is shortened with "…", and whole beside the mouse."""
    name = "A model of the lower Hawkesbury River for the dry years 1997-"
    assert len(name) >= 60
    settings = SimulationSettings(0.0, 3650.0, 1 / 24, "elapsed", None, runs=1000)
    window._start_model(lake_model(), settings, saved=True, name=name)
    window._bottom_line.set_problems([Problem(ERROR, "Something is wrong")] * 1234)
    window._bottom_line.set_run(RunState.OUT_OF_DATE, "The run failed, results out of date", run_again=True)
    window.resize(300, 300)
    qtbot.wait(10)
    assert (window.width(), window.height()) == (1024, 700)

    line  = window._bottom_line
    order = [line._name, line._problems, line._state, line._run, line._step, line._zoom_out, line._zoom, line._zoom_in]
    assert all(part.isVisible() for part in order) and line.width() == 1024
    ends = [(part.x(), part.x() + part.width()) for part in order]
    assert ends[0][0] >= 0 and ends[-1][1] <= line.width()
    assert all(end <= following for (_, end), (following, _) in zip(ends, ends[1:]))
    assert line._step.text() == "Hourly, 87,600 steps, 1,000 runs"
    for part in order[1:]:
        assert part.width() >= part.sizeHint().width() or part.width() == part.minimumWidth(), part.text()
    assert 60 < line._name.width() < line._name.sizeHint().width() and line._name.toolTip() == name
    for width in range(1024, 1034):     # it ends in "…", so no letter is cut at the edge
        window.resize(width, 700)
        qtbot.wait(1)
        drawn = line._name.grab().toImage()
        assert {drawn.pixel(drawn.width() - 1, y) for y in range(drawn.height())} == {drawn.pixel(0, 0)}


def test_words_that_are_too_long_for_the_line_are_shortened(real_font, window, qtbot):
    """Nothing lies on anything else, and the window does not get wider."""
    line = window._bottom_line
    window.resize(1024, 700)
    line.set_model("A model with a long name " * 4)
    line.set_problems([Problem(ERROR, "Something is wrong")] * 1234)
    line.set_run(RunState.OUT_OF_DATE, "The run failed, results out of date", run_again=True)
    line.set_run_available(True, "")
    line.set_step(time_text(1 / 7, 10 ** 300, 1000))
    qtbot.wait(10)
    order = [line._name, line._problems, line._state, line._run, line._step, line._zoom_out, line._zoom, line._zoom_in]
    ends  = [(part.x(), part.x() + part.width()) for part in order]
    assert all(part.isVisible() for part in order)
    assert window.width() == 1024 and ends[-1][1] <= 1024
    assert all(end <= following for (_, end), (following, _) in zip(ends, ends[1:]))
    assert line._step.toolTip() == line._step.text()


def test_the_step_stays_in_place_while_a_run_goes_on(real_font, window, qtbot, held_run):
    start(window, runs=3)
    press(window, qtbot, Qt.Key.Key_F5)
    places = set()
    for fraction in (0.0, 0.09, 0.1, 0.55, 1.0):
        window._sim_thread.progress.emit(fraction)
        qtbot.wait(5)
        places.add(window._bottom_line._step.x())
    assert len(places) == 1
