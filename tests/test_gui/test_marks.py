"""The marks on the cards for what is wrong, and the lines of the last run that lead to their element."""
import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QHelpEvent, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QStyleOptionGraphicsItem, QToolTip

from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui import main_window
from hydrosim.gui.canvas.element_item import card_size
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.base import PortType
from hydrosim.model.elements import Constant, Expression, Pool, TimeHistoryResult
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level
from tests.test_gui.conftest import (
    LEFT, assert_in_step, edit, element, item, open_example, place, press, problems_shown,
)
from tests.test_gui.test_bottom_line import (
    assert_in_sight, checked, click_problems, click_row, key, lines_of_the_run, row_of, rows, show,
    with_a_formula_that_fails,
)
from tests.test_gui.test_many_runs import many, start
from tests.test_gui.test_undo import HAWKESBURY, redo, run, undo

RED, AMBER = theme.ERR_RED, theme.WARN_AMBER
DIVISION   = "Expression 'Loss': a division by 0 in 30 of 30 steps"
SCALE      = 4


# ── Models, and what is on a card ─────────────────────────────────────────────

def charted(*elements):
    """These elements, from left to right, each linked to a chart below them. All are described."""
    graph, chart = ModelGraph(), TimeHistoryResult("Chart", element_id="chart", position=(0.0, 200.0))
    editing.add(graph, chart)
    for n, new in enumerate(elements):
        new.position = (240.0 * n, 0.0)
        editing.add(graph, new)
        editing.link(graph, new.id, editing.main_output(new), chart.id, chart.growing_inputs()[-1])
    for one in graph.elements.values():
        one.description = "What it stands for"
    return graph


def dividing(formula="Rain / Zero"):
    """'Loss' divides by 0 in every step, which only a run finds out."""
    return charted(Constant("Rain", 4.0), Constant("Zero", 0.0), Expression("Loss", formula, element_id="loss"))


def open_model(window, graph, settings=None):
    window._start_model(graph, settings or many(1), saved=True)


def set_formula(window, qtbot, formula):
    """Change the formula of 'Loss', and wait for the check."""
    editing.set_formula(window._graph, "loss", formula)
    window._after_edit()
    checked(qtbot, window)


def drawn(card):
    """A card with all around it that it may draw on, enlarged, and without its dots."""
    around = card.boundingRect()
    image  = QImage(around.size().toSize() * SCALE, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.scale(SCALE, SCALE)
    painter.translate(-around.topLeft())
    card.paint(painter, QStyleOptionGraphicsItem())
    painter.end()
    return image


def places_of(card, colour):
    """The smallest rectangle around all that has this colour, in the measures of the card, or None."""
    image, start_at = drawn(card), card.boundingRect().topLeft()
    found = [(x, y) for x in range(image.width()) for y in range(image.height())
             if image.pixelColor(x, y).name() == colour.lower()]
    if not found:
        return None
    xs, ys = zip(*found)
    return QRectF(min(xs) / SCALE, min(ys) / SCALE,
                  (max(xs) - min(xs) + 1) / SCALE, (max(ys) - min(ys) + 1) / SCALE).translated(start_at)


def corner(card):
    """Where the middle of a mark is."""
    return QPointF(card_size(card.element).width() - 2, 2)


def colour_at(card, spot):
    return drawn(card).pixelColor(((spot - card.boundingRect().topLeft()) * SCALE).toPoint()).name()


def mark(card):
    """The colour of the mark that is drawn on a card, or None."""
    colour = colour_at(card, corner(card))
    return next((known for known in (RED, AMBER) if known.lower() == colour), None)


def marks(window):
    """The colour of the mark on each card that has one, by the name of its element."""
    found = {card.element.name: mark(card) for card in window._scene.element_items.values()}
    return {name: colour for name, colour in found.items() if colour}


def tip_end(card, count):
    """The last lines of the tooltip."""
    return card.toolTip().split("\n")[-count:]


def in_one_line(card):
    """The tooltip, whose long texts are wrapped."""
    return card.toolTip().replace("\n", " ")


# ── The problems of the model ─────────────────────────────────────────────────

def test_an_error_gives_a_red_mark_until_it_is_repaired(window, qtbot):
    open_model(window, charted(Constant("Rain"), Expression("Loss", "Rian * 2", element_id="loss")))
    (problem,) = [problem for problem in window._problems if problem.element_id == "loss"]
    assert problem.level is Level.ERROR and problem.advice
    assert marks(window) == {"Loss": RED}
    assert tip_end(item(window, "Loss"), 1) == [problem.text]
    assert problem.advice not in item(window, "Loss").toolTip()

    set_formula(window, qtbot, "Rain * 2")
    assert problems_shown(window) == "No problems" and marks(window) == {}
    assert problem.text not in item(window, "Loss").toolTip()
    undo(window, qtbot)
    assert marks(window) == {"Loss": RED} and tip_end(item(window, "Loss"), 1) == [problem.text]
    redo(window, qtbot)
    assert marks(window) == {}
    assert_in_step(window)


def test_a_warning_gives_an_amber_mark(window):
    show(window, "warning")
    assert marks(window) == {"Rain": AMBER}
    assert tip_end(item(window, "Rain"), 1)[0].startswith("The data of 'Rain' end on day 10")


def test_an_error_and_a_warning_on_one_card_give_red(window):
    """And both texts, in the order of the list. Such a name comes from a file made by hand."""
    graph = charted(Constant("Rain"), Expression("Loss", "Rian * 2", element_id="loss"))
    graph.get_element("loss").name = "Net loss"
    open_model(window, graph)
    said = [problem for problem in window._problems if problem.element_id == "loss"]
    assert [problem.level for problem in said] == [Level.ERROR, Level.WARNING]
    assert marks(window) == {"Net loss": RED}
    assert all(len(problem.text) > 40 for problem in said)      # so each stands on lines of its own
    assert in_one_line(item(window, "Net loss")).endswith(" ".join(problem.text for problem in said))
    assert f"\n{said[1].text[:40]}" in item(window, "Net loss").toolTip()


def test_a_note_gives_no_mark(window):
    """An element without links has one, and one without a description too."""
    graph = charted(Constant("Rain"))
    editing.add(graph, Constant("Alone", position=(240.0, 0.0)))
    graph.get_element_by_name("Rain").description = ""
    open_model(window, graph)
    assert {problem.level for problem in window._problems} == {Level.NOTE}
    assert len({problem.element_id for problem in window._problems}) == 2
    assert marks(window) == {}
    for card in window._scene.element_items.values():
        assert not any(problem.text in card.toolTip() for problem in window._problems)


def test_the_marks_are_what_the_bottom_line_counts(window):
    graph = charted(*(Expression(name, formula) for name, formula in (
        ("A", "Gone"), ("B", "1 / 0 +"), ("C", "2"), ("D", "3"))))
    graph.get_element_by_name("C").name = "Not a name"
    open_model(window, graph)
    assert problems_shown(window) == "3 problems"
    colours = [mark(card) for card in window._scene.element_items.values()]
    assert (colours.count(RED), colours.count(AMBER), colours.count(None)) == (2, 1, 2)


def test_a_card_made_anew_by_an_undo_has_its_mark(window, qtbot):
    show(window, "error", "warning")
    old = item(window, "Late")
    old.setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    checked(qtbot, window)
    assert marks(window) == {"Rain": AMBER}
    undo(window, qtbot)
    assert item(window, "Late") is not old
    assert marks(window) == {"Late": RED, "Rain": AMBER}


@pytest.mark.parametrize("ending", ["new", "open"])
def test_another_model_has_no_marks_of_the_old_one(window, home, ending):
    show(window, "error", "warning")
    assert len(marks(window)) == 2
    if ending == "new":
        window._act_new.trigger()
        assert window._scene.element_items == {}
    else:
        open_example(window, HAWKESBURY)
        assert window._scene.element_items
    assert marks(window) == {}


def test_the_same_model_without_its_problem_has_no_mark(window):
    """Its elements have the ids of those that were there."""
    show(window, "warning")
    assert marks(window) == {"Rain": AMBER}
    show(window, "warning", settings=many(1, steps=5))
    assert marks(window) == {}


def test_a_check_that_fails_leaves_no_mark(window, monkeypatch):
    """The list has none of the problems any more."""
    show(window, "error")
    monkeypatch.setattr(main_window, "problems_of", lambda *_: 1 / 0)
    window._check()
    assert problems_shown(window) == "1 problem" and marks(window) == {}


# ── What a run says ───────────────────────────────────────────────────────────

def test_a_division_by_0_marks_the_formula_as_long_as_it_counts(window, qtbot):
    open_model(window, dividing())
    assert marks(window) == {}
    run(window, qtbot)
    (line,) = window._results_store.warnings
    assert line.startswith(DIVISION)
    assert marks(window) == {"Loss": AMBER}
    assert in_one_line(item(window, "Loss")).endswith(line)

    edit(window, "Rain", lambda dialog: dialog._value_spin.setValue(5.0))
    checked(qtbot, window)
    assert problems_shown(window) == "No problems" and marks(window) == {}
    assert "division" not in item(window, "Loss").toolTip()
    undo(window, qtbot)
    assert problems_shown(window) == "1 problem" and marks(window) == {"Loss": AMBER}
    window._act_clear.trigger()
    assert marks(window) == {} and "division" not in item(window, "Loss").toolTip()


def test_a_click_on_a_line_of_the_run_shows_its_element(window, qtbot):
    open_model(window, dividing())
    run(window, qtbot)
    click_problems(window)
    window._canvas.zoom_reset()
    window._canvas.centerOn(1500, 1000)
    assert not window._canvas.viewport().rect().contains(place(window, item(window, "Loss")))
    click_row(window, DIVISION)
    assert window._scene.selectedItems() == [item(window, "Loss")]
    assert_in_sight(window, "Loss")


def test_a_line_of_old_results_still_leads_to_its_element(window, qtbot):
    open_model(window, dividing())
    run(window, qtbot)
    click_problems(window)
    set_formula(window, qtbot, "Rain")
    assert marks(window) == {}
    click_row(window, DIVISION)
    assert window._scene.selectedItems() == [item(window, "Loss")]


@pytest.mark.parametrize("after_the_check", [False, True])
def test_a_line_about_an_element_that_is_gone_does_nothing(window, qtbot, after_the_check):
    open_model(window, dividing())
    run(window, qtbot)
    click_problems(window)
    item(window, "Loss").setSelected(True)
    press(window, qtbot, Qt.Key.Key_Delete)
    if after_the_check:
        checked(qtbot, window)
    item(window, "Rain").setSelected(True)
    before = window._canvas.mapToScene(QPoint())
    click_row(window, DIVISION)
    assert window._scene.selectedItems() == [item(window, "Rain")]
    assert window._canvas.mapToScene(QPoint()) == before
    assert rows(window).rows[row_of(window, DIVISION)].element_id is None and marks(window) == {}


def test_an_overflow_leads_to_its_store_and_gives_no_mark(window, qtbot):
    start(window)
    run(window, qtbot)
    click_problems(window)
    ((sign, line),) = lines_of_the_run(window)
    assert sign == "note" and line.startswith("'Lake' overflowed")
    click_row(window, "'Lake' overflowed")
    assert window._scene.selectedItems() == [item(window, "Lake")]
    assert marks(window) == {} and "overflowed" not in item(window, "Lake").toolTip()


@pytest.mark.parametrize("runs", [1, 20])
def test_a_formula_that_fails_in_one_or_several_runs(window, qtbot, runs):
    start(window, runs=runs, graph=with_a_formula_that_fails())
    run(window, qtbot)
    assert marks(window) == {"Loss": AMBER}
    click_problems(window)
    click_row(window, "Expression 'Loss' could not")
    assert window._scene.selectedItems() == [item(window, "Loss")]


def test_a_failed_run_marks_the_element_that_it_names(window, qtbot, monkeypatch):
    show(window, "error")
    monkeypatch.setattr(main_window, "problems_of", lambda *_: [])
    window._check()
    assert marks(window) == {}
    run(window, qtbot)
    ((sign, line),) = lines_of_the_run(window)
    assert sign == "error" and line.startswith("The run failed: 'Late' has nothing linked")
    assert marks(window) == {"Late": RED}
    assert item(window, "Late").toolTip().split("\nThe run failed: ")[1].startswith("'Late' has nothing linked")
    click_row(window, "The run failed")
    assert window._scene.selectedItems() == [item(window, "Late")]
    window._act_clear.trigger()
    assert marks(window) == {}


def test_a_failure_in_one_of_several_runs(window, qtbot, monkeypatch):
    """Something unexpected in an element, which names itself."""
    def fail(*_):
        raise RuntimeError("Expression 'Loss': something unexpected")

    start(window, runs=3, graph=with_a_formula_that_fails())
    monkeypatch.setattr(Expression, "compute", fail)
    run(window, qtbot)
    assert lines_of_the_run(window) == [
        ("error", "The run failed: In run 1 of 3: Expression 'Loss': something unexpected.")]
    assert marks(window) == {"Loss": RED}


def test_a_failure_that_names_no_element_gives_no_mark(window, qtbot, monkeypatch):
    start(window)
    monkeypatch.setattr(SimulationRunner, "run", lambda *_, **__: 1 / 0)
    run(window, qtbot)
    assert problems_shown(window) == "1 problem" and marks(window) == {}


def test_of_two_elements_with_the_name_none_is_marked(window, qtbot):
    """A file made by hand can have them. The line is counted, and leads nowhere."""
    graph = dividing()
    twin  = Constant("Twin", 1.0, element_id="twin")
    editing.add(graph, twin)
    editing.link(graph, "twin", "value", "chart", graph.get_element("chart").growing_inputs()[-1])
    twin.name = "Loss"
    open_model(window, graph)
    run(window, qtbot)
    (line,) = window._results_store.warnings
    assert line.startswith("Expression 'Loss'")
    click_problems(window)
    assert rows(window).rows[row_of(window, "a division by 0")].element_id is None
    assert not any("division" in card.toolTip() for card in window._scene.element_items.values())


# ── The chosen row, while the model changes ───────────────────────────────────

def two_ponds():
    """
    'Pond' goes below 0 in a run, and 'Loss' divides by 0. Both ponds have an inflow in other units
    than their own, which is a warning of the model.
    """
    graph = charted(Constant("Take", -5.0, "ML/day", element_id="take"), Pool("Pond", element_id="pond"),
                    Constant("Give", 5.0, "ML/day", element_id="give"), Pool("Basin", element_id="basin"),
                    Constant("Rain", 4.0), Constant("Zero", 0.0), Expression("Loss", "Rain / Zero", element_id="loss"))
    editing.link(graph, "take", "value", "pond", "inflow_1")
    editing.link(graph, "give", "value", "basin", "inflow_1")
    return graph


def choose_after_a_run(window, qtbot, text):
    open_model(window, two_ponds())
    run(window, qtbot)
    click_problems(window)
    click_row(window, text)
    key(qtbot, Qt.Key.Key_Return)


def chosen(window):
    return rows(window).rows[rows(window).currentIndex().row()]


def selected(window):
    return [card.element.name for card in window._scene.selectedItems()]


def test_after_a_repair_the_next_problem_of_the_model_is_chosen(window, qtbot):
    """And not a line of the run about the element that was repaired."""
    choose_after_a_run(window, qtbot, "'Pond.inflow_1'")
    edit(window, "Take", lambda dialog: dialog._units_field.setText("m3/day"))
    checked(qtbot, window)
    assert "'Basin.inflow_1'" in chosen(window).text
    rows(window).setFocus()
    key(qtbot, Qt.Key.Key_Return)
    assert selected(window) == ["Basin"]


@pytest.mark.parametrize("by", ["canvas", "list"])
def test_a_line_of_the_run_stays_chosen_when_its_element_is_deleted(window, qtbot, by):
    """It leads nowhere then: Enter selects nothing, and Delete deletes nothing."""
    choose_after_a_run(window, qtbot, "'Pond' was below 0")
    if by == "canvas":
        window._canvas.setFocus()
    key(qtbot, Qt.Key.Key_Delete)
    checked(qtbot, window)
    assert element(window, "Pond") is None
    assert chosen(window).text.startswith("'Pond' was below 0") and chosen(window).element_id is None
    rows(window).setFocus()
    item(window, "Loss").setSelected(True)
    before = window._history.current
    for which in (Qt.Key.Key_Return, Qt.Key.Key_Delete):
        key(qtbot, which)
        assert selected(window) == ["Loss"] and window._history.current is before
    undo(window, qtbot)
    checked(qtbot, window)
    assert chosen(window).text.startswith("'Pond' was below 0") and chosen(window).element_id == "pond"


def test_a_line_of_the_run_keeps_its_element_under_a_new_name(window, qtbot):
    """It no longer counts, as the results are out of date with the new name, but it still leads there."""
    choose_after_a_run(window, qtbot, DIVISION)
    editing.rename(window._graph, "loss", "Share")
    window._after_edit()
    checked(qtbot, window)
    assert chosen(window).text.startswith(DIVISION) and chosen(window).element_id == "loss"
    window._scene.clearSelection()
    click_row(window, DIVISION)
    assert selected(window) == ["Share"]


def test_a_new_element_with_the_name_is_not_the_one_of_the_line(window, qtbot):
    choose_after_a_run(window, qtbot, DIVISION)
    editing.rename(window._graph, "loss", "Share")
    editing.add(window._graph, Constant("Loss", 1.0))
    window._after_edit()
    checked(qtbot, window)
    assert chosen(window).element_id == "loss"
    editing.delete(window._graph, ["loss"])
    window._after_edit()
    checked(qtbot, window)
    assert chosen(window).text.startswith(DIVISION) and chosen(window).element_id is None
    assert "division" not in item(window, "Loss").toolTip()


def test_an_element_renamed_during_the_run(window, qtbot, held_run):
    """The line has the name that the element had when the run began."""
    open_model(window, dividing())
    press(window, qtbot, Qt.Key.Key_F5)
    editing.rename(window._graph, "loss", "Share")
    window._after_edit()
    held_run.set()
    qtbot.waitUntil(window._act_run.isEnabled, timeout=20_000)
    click_problems(window)
    click_row(window, DIVISION)
    assert selected(window) == ["Share"]


def test_a_line_that_still_counts_keeps_its_mark_under_a_new_name(window, qtbot, monkeypatch):
    """The name of a chart is the only one that a run does not depend on."""
    def fail(*_, **__):
        raise RuntimeError("'Chart': something unexpected")

    open_model(window, dividing())
    monkeypatch.setattr(SimulationRunner, "run", fail)
    run(window, qtbot)
    assert marks(window) == {"Chart": RED}
    editing.rename(window._graph, "chart", "Losses")
    window._after_edit()
    checked(qtbot, window)
    assert problems_shown(window) == "1 problem" and marks(window) == {"Losses": RED}


@pytest.mark.parametrize("renamed", [False, True])
def test_del_on_a_line_of_the_run(window, qtbot, renamed):
    """It deletes the element that the line shows, and only if that alone is selected."""
    choose_after_a_run(window, qtbot, DIVISION)
    if renamed:
        editing.rename(window._graph, "loss", "Share")
        window._after_edit()
        checked(qtbot, window)
    rows(window).setFocus()
    window._scene.clearSelection()
    item(window, "Rain").setSelected(True)
    before = window._history.current
    key(qtbot, Qt.Key.Key_Delete)
    assert window._history.current is before and selected(window) == ["Rain"]
    key(qtbot, Qt.Key.Key_Return)
    key(qtbot, Qt.Key.Key_Delete)
    assert "loss" not in window._graph.elements and element(window, "Rain") is not None
    assert window._graph.element_count == 7


# ── How a mark looks ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("level, colour, box, around", [
    (Level.ERROR, RED, QRectF(-5, -5, 10, 10), [(-5.75, 0), (5.75, 0), (0, -5.75), (0, 5.75)]),
    # A triangle with its point up, and with its corners on the same circle
    (Level.WARNING, AMBER, QRectF(-4.33, -5, 8.66, 7.5), [(-2.8, -1.6), (2.8, -1.6), (0, -5.75), (0, 3.25)]),
])
@pytest.mark.parametrize("selected", [False, True])
def test_where_a_mark_lies(window, level, colour, box, around, selected):
    show(window)
    card = item(window, "Use")
    card.setSelected(selected)
    assert places_of(card, colour) is None
    window._scene.mark_problems({card.element.id: (level, ["Something is wrong"])})
    lies, middle = places_of(card, colour), corner(card)
    assert lies.translated(-middle).getRect() == pytest.approx(box.getRect(), abs=1)
    # A ring in the colour of the card around it, also where the shadow and the border are
    for x, y in around:
        assert colour_at(card, middle + QPointF(x, y)) == theme.PANEL_BG.lower()
    assert card.boundingRect().contains(QRectF(middle.x() - 6.5, middle.y() - 6.5, 13, 13))


def test_a_warning_and_an_error_differ_without_their_colours(window):
    """The mark of an error is as wide above its middle as below it. That of a warning has its point up."""
    show(window)
    card = item(window, "Use")

    def width_at(level, colour, y):
        window._scene.mark_problems({card.element.id: (level, ["Something is wrong"])})
        image, middle = drawn(card), corner(card) - card.boundingRect().topLeft()
        row = round((middle.y() + y) * SCALE)
        return sum(image.pixelColor(x, row).name() == colour.lower() for x in range(image.width())) / SCALE

    assert width_at(Level.ERROR, RED, -3) == pytest.approx(8, abs=0.6)
    assert width_at(Level.ERROR, RED, 1.5) == pytest.approx(9.5, abs=0.6)
    assert width_at(Level.ERROR, RED, 3.5) == pytest.approx(7, abs=0.8)
    assert width_at(Level.WARNING, AMBER, -3) == pytest.approx(2.3, abs=0.6)
    assert width_at(Level.WARNING, AMBER, 1.5) == pytest.approx(7.5, abs=0.6)
    assert width_at(Level.WARNING, AMBER, 3.5) == 0


def test_the_measures_of_the_mark_are_in_the_theme():
    assert (theme.CARD_MARK_R, theme.CARD_MARK_INSET, theme.CARD_MARK_RING_W) == (5, 2, 1.5)


@pytest.mark.parametrize("level", [Level.ERROR, Level.WARNING])
def test_the_mark_belongs_to_the_card_for_the_pointer(window, level):
    show(window)
    card = item(window, "Use")
    plain, outside = card.shape(), QPointF(card_size(card.element).width() + 1.5, -1.5)
    assert not plain.contains(outside)
    window._scene.mark_problems({card.element.id: (level, ["Something is wrong"])})
    assert card.shape().contains(outside) and card.shape().contains(corner(card))
    assert card in window._scene.items(card.mapToScene(outside))
    window._scene.mark_problems({})
    assert card.shape() == plain and mark(card) is None
    assert "Something" not in card.toolTip()


def test_pointing_at_the_mark_shows_the_tooltip(window):
    show(window, "error")
    window._canvas.zoom_reset()
    card = item(window, "Late")
    window._canvas.centerOn(card)
    viewport = window._canvas.viewport()
    outside  = place(window, card, card_size(card.element).width() + 2, -2)
    QToolTip.hideText()
    QApplication.sendEvent(viewport, QHelpEvent(QEvent.Type.ToolTip, outside, viewport.mapToGlobal(outside)))
    assert QToolTip.text() == card.toolTip() and "nothing linked" in card.toolTip()
    QTest.mouseClick(viewport, LEFT, pos=outside)
    assert window._scene.selectedItems() == [card]


def test_long_texts_are_wrapped_after_all_the_rest(window):
    show(window)
    card  = item(window, "Use")
    plain = card.toolTip()
    texts = ["One " + "word " * 40 + "end", "Two"]
    window._scene.mark_problems({card.element.id: (Level.WARNING, texts)})
    assert card.toolTip().startswith(plain + "\nOne word")
    added = card.toolTip().removeprefix(plain + "\n").split("\n")
    assert len(added) > 2 and all(len(line) <= 90 for line in added)
    assert " ".join(added[:-1]) == texts[0] and added[-1] == "Two"
    card.refresh()
    card.set_links(0, 3)
    assert card.toolTip().endswith("\nTwo")


def test_a_chart_with_results_has_its_green_dot_and_a_mark(window, qtbot, real_font):
    show(window)
    run(window, qtbot)
    card  = item(window, "Chart")
    green = places_of(card, theme.OK_GREEN)
    window._scene.mark_problems({"chart": (Level.WARNING, ["Something is wrong"])})
    assert places_of(card, theme.OK_GREEN) == green
    assert mark(card) == AMBER
    whole = QRectF(corner(card) - QPointF(6.5, 6.5), corner(card) + QPointF(6.5, 6.5))
    assert not whole.intersects(green)
    assert not whole.intersects(card.dot(PortType.INPUT).mapRectToParent(card.dot(PortType.INPUT).boundingRect()))
