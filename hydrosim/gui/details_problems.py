"""
What is wrong with the element or the model that the details panel shows, below its name. It has the
signs and the words of the list of problems, without the notes.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from hydrosim.gui import icons
from hydrosim.gui.dialogs import RedReason
from hydrosim.gui.dialogs.growing_box import make_room
from hydrosim.gui.problem_list import SIGNS, Row, rows_of
from hydrosim.gui.styles import theme
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level, Problem
from hydrosim.model.validator import without_name


def rows_by_element(problems: Sequence[Problem], graph: ModelGraph) -> dict[str | None, list[Row]]:
    """
    What is wrong with each element, by its id, and what belongs to no element, by None. An element
    that is left out has its faults one by one. No sentence begins with the name of its element.
    """
    found: dict[str | None, list[Problem]] = {}
    for problem in problems:
        for one in (problem, *problem.also):
            if one.level > Level.NOTE:
                element = graph.elements.get(one.element_id)
                if element:
                    one = replace(one, text=without_name(one.text, element.name))
                found.setdefault(one.element_id, []).append(one)
    return {element_id: rows_of(told) for element_id, told in found.items()}


class PageProblems(QWidget):
    """The part of a page that says what is wrong. Without anything wrong it is hidden and takes no room."""

    def __init__(self):
        super().__init__()
        self._rows:  list[Row]     = []
        self._shown: list[QWidget] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.DETAILS_PROBLEM_GAP)
        self.hide()

    def show_rows(self, rows: list[Row]) -> None:
        """Show these in place of the others."""
        if rows == self._rows:
            return
        for old in self._shown:
            old.hide()
            old.deleteLater()
        self._rows  = rows
        self._shown = [_problem(row) for row in rows]
        for new in self._shown:
            self.layout().addWidget(new)
            new.show()      # Qt would do it a moment later
        self.setVisible(bool(rows))
        make_room(self)


def _problem(row: Row) -> QWidget:
    """The sign, and beside it the sentence with its advice below."""
    colour, meaning = SIGNS[row.sign]
    sign = QLabel()
    sign.setPixmap(icons.pixmap(row.sign, theme.DETAILS_SIGN, colour))
    sign.setAccessibleName(meaning)
    texts = QVBoxLayout()
    texts.setSpacing(0)
    texts.addWidget(_text(row.text, theme.TEXT_PRIMARY))
    if row.advice:
        texts.addWidget(_text(row.advice, theme.TEXT_SECONDARY))
    problem = QWidget()
    problem.setObjectName("details_problem")
    layout = QHBoxLayout(problem)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(theme.DETAILS_SIGN_GAP)
    layout.addWidget(sign, alignment=Qt.AlignmentFlag.AlignTop)
    layout.addLayout(texts, stretch=1)
    return problem


def _text(text: str, colour: str) -> QLabel:
    """In as many lines as it needs, also with a name that is longer than a line."""
    label = QLabel(RedReason.breakable(text))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setFont(theme.font(12))       # the panel is narrower than the list, which has larger letters
    label.setStyleSheet(f"color: {colour};")
    label.setWordWrap(True)
    return label
