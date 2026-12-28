"""What the details panel says is wrong with the element that it shows, or with the model."""
import gc
import re
import time

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant, Expression, RandomValue, TimeHistoryResult
from hydrosim.model.problems import Level, Problem
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import add_by_click, edit, element, fill, listed, text_contrast
from tests.test_gui.test_bottom_line import checked
from tests.test_gui.test_bottom_line import show as show_model_with
from tests.test_gui.test_cards import show
from tests.test_gui.test_details_panel import drag_edge, pages, select, small  # noqa: F401 (a fixture)
from tests.test_gui.test_details_values import box, reason, values
from tests.test_gui.test_marks import AMBER, dividing, marks, open_model
from tests.test_gui.test_undo import redo, run, undo

FAULT = ("Warning", "Most likely must be from Low to High.", "")
LONG  = "W" * 60


def shown_rows(window) -> list[QWidget]:
    return [row for row in window._details.findChildren(QWidget, "details_problem") if row.isVisible()]


def texts_of(row) -> list[QLabel]:
    """The labels of a row that have a text, from the top: the sentence, and the advice if there is any."""
    return sorted((label for label in row.findChildren(QLabel) if label.isVisible() and label.text()),
                  key=lambda label: label.mapTo(row, QPoint()).y())


def told(window) -> list[tuple[str, str, str]]:
    """What the panel says is wrong, from the top, as (what the sign means, sentence, advice)."""
    found = []
    for row in sorted(shown_rows(window), key=lambda row: top(window, row)):
        (sign,) = [label for label in row.findChildren(QLabel) if label.isVisible() and not label.pixmap().isNull()]
        text, advice = ([label.text().replace("\u200b", "") for label in texts_of(row)] + [""])[:2]
        found.append((sign.accessibleName(), text, advice))
    return found


def top(window, part) -> int:
    """How far from the top of the page it is."""
    return part.mapTo(window._details._scroll.widget(), QPoint()).y()


def faulty(name="Flood", **values) -> RandomValue:
    return RandomValue(name, **{"distribution": "triangular", "high": 0.3, **values})


def with_a_fault(window, qtbot) -> None:
    """A new element in the panel, with a fault that two values together make."""
    add_by_click(window, "RandomValue")
    fill(box(window, "high"), "0.3")
    kinds = box(window, "distribution")
    kinds.setCurrentIndex(kinds.findText("Triangular"))
    checked(qtbot, window)


# ── An element ────────────────────────────────────────────────────────────────

def test_a_fault_of_a_new_element_stands_below_its_head(real_font, window, qtbot):
    new = add_by_click(window, "RandomValue")
    fill(box(window, "high"), "0.3")
    kinds = box(window, "distribution")
    kinds.setCurrentIndex(kinds.findText("Triangular"))
    assert (new.high, new.distribution) == (0.3, "triangular")
    assert all(reason(window, key) == "" for key in ("name", "high", "likely", "low"))
    assert told(window) == [] and window._check_timer.isActive()

    checked(qtbot, window)
    QApplication.processEvents()
    assert told(window) == [FAULT]
    (row,), kind = shown_rows(window), window._details._kind
    assert top(window, kind) + kind.height() <= top(window, row)
    assert top(window, row) + row.height() <= top(window, values(window).name_row)
    assert marks(window) == {}


def test_linked_it_is_an_error_in_the_same_words(window, qtbot):
    show(window, faulty(), Expression("Loss", "Flod * 2"), TimeHistoryResult("Chart"))
    chart = element(window, "Chart")
    for name in ("Flood", "Loss"):
        of = element(window, name)
        editing.link(window._graph, of.id, editing.main_output(of), chart.id, chart.growing_inputs()[-1])
    window._after_edit()
    checked(qtbot, window)
    window._act_check.trigger()

    select(window, ("Flood",))
    assert told(window) == [("Error", *FAULT[1:])]
    select(window, ("Loss",))
    ((sign, text, advice),) = told(window)
    assert (sign, text) == ("Error", "The formula uses 'Flod', but no element has that name.")
    assert advice.startswith("Did you mean 'Flood'?")
    assert ("error", f"'Loss': {text} {advice}") in listed(window)


def test_it_goes_when_the_fault_is_put_right(window, qtbot):
    with_a_fault(window, qtbot)
    assert told(window) == [FAULT]
    fill(box(window, "high"), "2")
    assert told(window) == [FAULT]      # until the check
    checked(qtbot, window)
    assert told(window) == []


def test_undo_brings_it_back(window, qtbot):
    with_a_fault(window, qtbot)
    fill(box(window, "high"), "2")
    checked(qtbot, window)
    undo(window, qtbot)
    assert not window._check_timer.isActive() and told(window) == [FAULT]


def test_redo_takes_it_away_again(window, qtbot):
    with_a_fault(window, qtbot)
    fill(box(window, "high"), "2")
    checked(qtbot, window)
    undo(window, qtbot)
    redo(window, qtbot)
    assert not window._check_timer.isActive() and told(window) == []


def test_an_element_without_problems_has_no_such_part(real_font, window, qtbot):
    show(window, Constant("Rain"))
    select(window, ("Rain",))
    QApplication.processEvents()
    place = top(window, values(window).name_row)        # nothing was ever wrong

    show(window, faulty())
    checked(qtbot, window)
    select(window, ("Flood",))
    QApplication.processEvents()
    assert told(window) == [FAULT] and top(window, values(window).name_row) > place
    select(window, ("Rain",))
    QApplication.processEvents()
    assert told(window) == [] and top(window, values(window).name_row) == place

    select(window, ("Flood",))
    fill(box(window, "high"), "2")
    checked(qtbot, window)
    assert told(window) == [] and top(window, values(window).name_row) == place


def test_another_element_shows_its_own(window, qtbot):
    show(window, faulty(), RandomValue("Storm", low=5.0))
    checked(qtbot, window)
    select(window, ("Flood",))
    assert told(window) == [FAULT]
    select(window, ("Storm",))
    assert told(window) == [("Warning", "Low must not be above High.", "")]
    select(window, ("Flood",))
    assert told(window) == [FAULT] and not window._check_timer.isActive()


def test_a_new_name_leaves_the_sentence_as_it_is(window, qtbot):
    """The problems of the last check name the element as it was called then."""
    show(window, faulty())
    checked(qtbot, window)
    select(window, ("Flood",))
    fill(values(window).name_box, "Storm")
    assert element(window, "Storm") and told(window) == [FAULT]
    select(window, ())
    select(window, ("Storm",))
    assert window._check_timer.isActive() and told(window) == [FAULT]
    checked(qtbot, window)
    assert told(window) == [FAULT]


def test_a_plain_note_is_not_shown(window, qtbot):
    new = add_by_click(window, "Constant")
    checked(qtbot, window)
    assert {problem.level for problem in window._problems if problem.element_id == new.id} == {Level.NOTE}
    assert pages(window) == ["element"] and told(window) == []


def test_a_warning_of_the_list_has_the_sign_of_a_warning(window):
    show_model_with(window, "warning")
    select(window, ("Rain",))
    (problem,) = [problem for problem in window._problems if problem.level is Level.WARNING]
    assert told(window) == [("Warning", f"{problem.text}.", f"{problem.advice}.")]


def test_what_a_run_said_about_the_element(window, qtbot):
    open_model(window, dividing())
    select(window, ("Loss",))
    assert told(window) == []
    run(window, qtbot)
    (line,) = window._results_store.warnings
    said = [("Warning", line if line.endswith(".") else f"{line}.", "")]
    assert told(window) == said and marks(window) == {"Loss": AMBER}

    edit(window, "Rain", value=5.0)
    assert told(window) == said
    checked(qtbot, window)
    assert told(window) == [] and marks(window) == {}
    undo(window, qtbot)
    assert told(window) == said
    window._act_clear.trigger()
    assert told(window) == []


# ── The model, and several elements ───────────────────────────────────────────

def test_the_page_of_the_model_has_the_problems_of_no_element(real_font, window, qtbot):
    show(window, faulty())
    checked(qtbot, window)
    select(window, ())
    assert pages(window) == ["model"] and told(window) == []
    window._sim_settings = SimulationSettings(5.0, 5.0, 1.0, "elapsed", None)
    window._after_edit()
    checked(qtbot, window)
    QApplication.processEvents()
    assert told(window) == [("Error", "The run settings give no timestep.",
                             "Enter a later end time or a smaller timestep in Run > Settings.")]
    (row,), details = shown_rows(window), window._details
    assert top(window, details._name) < top(window, row) < top(window, details._description)
    select(window, ("Flood",))
    assert told(window) == [FAULT]

    window._saved_state = window._history.current
    window._act_new.trigger()
    assert pages(window) == ["model"] and told(window) == []


def test_several_selected_elements_show_none(window, qtbot):
    show(window, faulty(), faulty("Storm"))
    window._sim_settings = SimulationSettings(5.0, 5.0, 1.0, "elapsed", None)
    window._after_edit()
    checked(qtbot, window)
    select(window, ("Flood", "Storm"))
    assert pages(window) == ["selection"] and told(window) == []


# ── While the user types, and how it looks ────────────────────────────────────

@pytest.mark.parametrize("comes", [False, True])
def test_the_keyboard_stays_in_the_box(real_font, window, qtbot, comes):
    show(window, faulty(high=1.0 if comes else 0.3))
    checked(qtbot, window)
    select(window, ("Flood",))
    was_told = told(window)
    high = box(window, "high")
    fill(high, "2")
    assert window.focusWidget() is high and element(window, "Flood").high == 2
    if comes:       # the box itself would refuse a value that brings a fault
        element(window, "Flood").likely = 9.0
        window._after_edit()
    high.selectAll()
    QTest.keyClicks(high, "1234")
    QTest.keyClick(high, Qt.Key.Key_Left)
    assert window._check_timer.isActive() and told(window) == was_told

    checked(qtbot, window)
    QApplication.processEvents()
    assert told(window) != was_told and [FAULT] in (told(window), was_told)
    assert box(window, "high") is high and high.hasFocus()
    assert (high.text(), high.lineEdit().cursorPosition()) == ("1234", 3)
    QTest.keyClicks(high, "5")
    assert high.text() == "12354" and element(window, "Flood").high == 2


@pytest.fixture
def low(small):  # noqa: F811
    """A window in which the values of a Random Value are several times as high as the panel."""
    small.setMinimumHeight(0)
    small.resize(theme.APP_MIN_WIDTH, 420)
    QApplication.processEvents()
    return small


def in_view(window, part) -> tuple[int, int]:
    """How far the upper edge of a part is below that of the view, and the lower edge above that of the view."""
    view = window._details._scroll.viewport()
    above = part.mapTo(view, QPoint()).y()
    return above, view.height() - above - part.height()


def scroll_by(window, distance) -> None:
    bar = window._details._scroll.verticalScrollBar()
    to  = bar.value() + distance
    assert 0 < to < bar.maximum()
    bar.setValue(to)


def bring_a_fault(window, name="Flood") -> None:
    """By another way than its box, which would refuse the value. It is found by the next check."""
    element(window, name).likely = 9.0
    window._after_edit()
    assert window._check_timer.isActive()


def type_in(box) -> None:
    """Type something that is not finished, with the cursor before its last letter."""
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "1234")
    QTest.keyClick(box, Qt.Key.Key_Left)


def assert_typed(window, box) -> None:
    assert window.focusWidget() is box and box.hasFocus()
    assert (box.text(), box.lineEdit().cursorPosition()) == ("1234", 3)


def test_the_box_that_is_typed_in_stays_in_sight_when_the_part_comes(low, qtbot):
    window = low
    show(window, faulty(high=1.0))
    checked(qtbot, window)
    select(window, ("Flood",))
    bring_a_fault(window)
    high = box(window, "high")
    type_in(high)
    QApplication.processEvents()
    scroll_by(window, -in_view(window, high)[1])
    assert in_view(window, high)[1] == 0 and told(window) == []

    checked(qtbot, window)
    for _ in range(2):      # at once, and when all is laid out
        assert told(window) == [FAULT] and in_view(window, high)[1] == 0 < in_view(window, high)[0]
        assert_typed(window, high)
        QApplication.processEvents()


def test_it_stays_in_sight_when_the_part_goes(low, qtbot):
    window = low
    show(window, faulty())
    checked(qtbot, window)
    select(window, ("Flood",))
    high = box(window, "high")
    fill(high, "2")
    type_in(high)
    QApplication.processEvents()
    scroll_by(window, in_view(window, high)[0])
    assert in_view(window, high)[0] == 0 and told(window) == [FAULT]

    checked(qtbot, window)
    for _ in range(2):
        assert told(window) == [] and in_view(window, high)[0] == 0 < in_view(window, high)[1]
        assert_typed(window, high)
        QApplication.processEvents()


def test_the_page_does_not_move_when_the_box_is_still_in_sight(low, qtbot):
    window = low
    show(window, faulty(high=1.0))
    checked(qtbot, window)
    select(window, ("Flood",))
    bring_a_fault(window)
    name, bar = values(window).name_box, window._details._scroll.verticalScrollBar()
    name.setFocus()
    QApplication.processEvents()
    before = in_view(window, name)[0]
    assert bar.value() == 0 < bar.maximum()

    checked(qtbot, window)
    QApplication.processEvents()
    (row,) = shown_rows(window)
    assert bar.value() == 0 and min(in_view(window, row)) >= 0
    assert name.hasFocus() and in_view(window, name)[0] > before and min(in_view(window, name)) >= 0


@pytest.mark.parametrize("keyboard", ["on the canvas", "in a box out of sight"])
def test_the_page_does_not_move_without_a_box_that_has_the_keyboard(low, qtbot, keyboard):
    """Nor for one that the user has scrolled away from."""
    window = low
    show(window, faulty(high=1.0))
    checked(qtbot, window)
    select(window, ("Flood",))
    bring_a_fault(window)
    holder = window._canvas if keyboard == "on the canvas" else values(window).name_box
    holder.setFocus()
    QApplication.processEvents()
    high, bar = box(window, "high"), window._details._scroll.verticalScrollBar()
    scroll_by(window, -in_view(window, high)[1])
    before = bar.value()
    assert in_view(window, values(window).name_box)[0] < 0

    checked(qtbot, window)
    QApplication.processEvents()
    assert told(window) == [FAULT] and bar.value() == before
    assert window.focusWidget() is holder and in_view(window, high)[1] < 0


def test_it_takes_no_keyboard(window, qtbot):
    with_a_fault(window, qtbot)
    (row,) = shown_rows(window)
    parts = [row.parentWidget(), row, *row.findChildren(QWidget)]
    assert all(part.focusPolicy() == Qt.FocusPolicy.NoFocus for part in parts)


def test_five_problems_and_a_long_sentence_fit_260_px(small, qtbot):  # noqa: F811
    window, details = small, small._details
    drag_edge(window, 0)
    show(window, Expression(LONG, "Rain"))
    checked(qtbot, window)
    select(window, (LONG,))
    of   = element(window, LONG).id
    long = f"'{LONG}.overflow' is given to '{LONG}' " + "and what is wrong with that takes many words " * 3
    long = long[:199] + "x"
    given = [Problem(Level.ERROR, long, f"Look at '{LONG}' again", of),
             *(Problem(Level.WARNING, f"'{LONG}': Number {n} of what is wrong", "Put it right", of) for n in range(4))]
    details.show_problems(given)
    QApplication.processEvents()

    assert details.width() == 260 and len(long) == 200
    assert told(window) == [("Error", f"{long}.", f"Look at '{LONG}' again."),
                            *(("Warning", f"Number {n} of what is wrong.", "Put it right.") for n in range(4))]
    scroll = details._scroll
    page   = scroll.widget()
    assert page.width() == scroll.viewport().width() and scroll.horizontalScrollBar().maximum() == 0
    assert scroll.verticalScrollBar().isVisible()       # which makes the page narrower still
    end = 0
    for row in shown_rows(window):
        for label in texts_of(row):
            assert top(window, label) >= end
            end = top(window, label) + label.height()
            assert label.height() >= label.heightForWidth(label.width())
            assert label.mapTo(page, QPoint(label.width(), 0)).x() <= page.width() - theme.DETAILS_MARGIN
            widest = max(map(label.fontMetrics().horizontalAdvance, re.split("[ \u200b]", label.text())))
            assert widest <= label.width(), label.text()
    assert end <= top(window, values(window).name_row)


def test_the_words_can_be_read(real_font, window, qtbot):
    show_model_with(window, "error", "warning")
    for name in ("Late", "Rain"):
        select(window, (name,))
        QApplication.processEvents()
        (row,) = shown_rows(window)
        text, advice = texts_of(row)
        for label in (text, advice):
            assert label.fontInfo().pixelSize() >= 11 and text_contrast(label) >= 4.5
        assert theme.TEXT_SECONDARY in advice.styleSheet() and theme.TEXT_SECONDARY not in text.styleSheet()
        assert not words_of_a_programmer(f"{text.text()} {advice.text()}")


def test_selecting_among_200_elements_still_takes_less_than_50_ms(real_font, window, qtbot):
    """With a fault on each. What the garbage collector costs depends on the tests before this one."""
    kinds = {
        "RandomValue":       {"low": 5.0},
        "WaterStore":        {"initial_storage": -5.0},
        "TimeHistoryResult": {"y_min": 5.0, "y_max": 1.0},
        "Expression":        {"formula": "2 * ("},
        "Reservoir":         {"initial_volume": -5.0},
    }
    for n in range(200):
        kind = list(kinds)[n % 5]
        new  = window._create_element_of_type(kind, (150.0 * (n % 20), 60.0 * (n // 20)))
        for key, value in kinds[kind].items():
            setattr(new, key, value)
        window._graph.add_element(new)
    window._after_edit()
    checked(qtbot, window)
    assert sum(bool(problem.also) for problem in window._problems) == 200
    cards, taken = list(window._scene.element_items.values()), {}
    was_on = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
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
                assert values(window).name_box.text() == card.element.name and len(told(window)) == 1
            taken[kind] = min(times)
    finally:
        if was_on:
            gc.enable()
    print({kind: f"{1000 * best:.0f} ms" for kind, best in taken.items()})
    assert max(taken.values()) < 0.05, taken
