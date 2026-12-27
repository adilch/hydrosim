"""
The line at the bottom of the window: the name of the model, its problems, the state of the run,
the timestep and the zoom. It shows what it is told, and knows nothing of the model.
"""
from __future__ import annotations

from collections.abc import Iterable
from enum import Enum, auto

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from hydrosim.gui import icons
from hydrosim.gui.keyboard import LeavesKeyboard
from hydrosim.gui.styles import theme
from hydrosim.model.fields import number_text, step_text, steps_text
from hydrosim.model.problems import Level, Problem, counted

_GAP = 16       # between two parts of the line


class RunState(Enum):
    """What there is to say about the run and the results. It gives the words their colour."""
    READY       = auto()    # also after a file was saved or opened, or a run was stopped
    RUNNING     = auto()
    WAITING     = auto()    # new results that cannot be shown yet
    FINISHED    = auto()
    OUT_OF_DATE = auto()
    FAILED      = auto()


_COLOURS = {
    RunState.READY:       theme.TEXT_SECONDARY,
    RunState.RUNNING:     theme.SEL_TEXT,
    RunState.WAITING:     theme.SEL_TEXT,
    RunState.FINISHED:    theme.OK_DARK,
    RunState.OUT_OF_DATE: theme.WARN_DARK,
    RunState.FAILED:      theme.ERR_DARK,
}


def time_text(dt: float, steps: int, runs: int = 1) -> str:
    """How time goes on in a run: "Daily, 365 steps", or "Step 6 hours, 1,460 steps, 100 runs"."""
    length = {1.0: "Daily", 1 / 24: "Hourly"}.get(dt) or f"Step {_length_text(dt)}"
    return f"{length}, {steps_text(steps)}" + (f", {runs:,} runs" if runs > 1 else "")


def _length_text(dt: float) -> str:
    """
    A number of days as people say it: "6 hours" for 0.25. Where that gives no round number, as for
    a seventh of a day, it is the number of days in the run settings.
    """
    for unit, per_day in (("hour", 24), ("minute", 1440), ("second", 86_400)):
        amount  = dt * per_day
        rounded = round(amount, 2)
        if dt < 1 and rounded >= 1 and abs(amount - rounded) <= 1e-8 * amount:
            return f"{number_text(rounded)} {unit}{'' if rounded == 1 else 's'}"
    return step_text(dt)


class ShortenedText(QLabel):
    """
    A text in one colour. Where there is no room for all of it, "…" stands at its end. Without a
    tooltip of its own it has all of the text there. `least` is a width in which it still says
    something, or None if it needs all of its room.
    """

    def __init__(self, colour: str = theme.TEXT_SECONDARY, bold: bool = False, least: int | None = None,
                 size: int = 13):
        super().__init__()
        self._colour = colour
        self._least  = least
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(theme.font(size, bold=bold))

    def show_text(self, text: str, colour: str | None = None, tip: str = "") -> None:
        self._colour = colour or self._colour
        self.setText(text)
        self.setToolTip(tip or text)
        self.update()

    def minimumSizeHint(self) -> QSize:
        whole = self.sizeHint()
        return whole if self._least is None else QSize(min(self._least, whole.width()), whole.height())

    def shown(self) -> str:
        """As much of the text as there is room for."""
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(QColor(self._colour))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine, self.shown())


class LineButton(QToolButton):
    """A flat button of the line. A click leaves the keyboard where it is, and the Tab key gives it."""

    def __init__(self, text: str, tip: str):
        super().__init__()
        self.setText(text)
        self.setToolTip(tip)
        self.setFont(theme.font(13))
        self.setIconSize(QSize(16, 16))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def set_look(self, look: str) -> None:
        """For the style sheet, which has the colours."""
        if look != self.property("look"):
            self.setProperty("look", look)
            self.style().unpolish(self)
            self.style().polish(self)


class BottomLine(LeavesKeyboard):
    """[name] [problems] [state of the run] [Run, if old results can be replaced] [timestep]    [zoom]"""

    problems_clicked   = pyqtSignal()
    run_clicked        = pyqtSignal()
    zoom_in_clicked    = pyqtSignal()
    zoom_out_clicked   = pyqtSignal()
    zoom_reset_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(theme.STATUSBAR_HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)

        self._name     = ShortenedText(theme.TEXT_PRIMARY, bold=True, least=48)
        self._problems = LineButton("", "Show what is wrong with the model, or close the list again")
        self._state    = ShortenedText()
        self._run      = LineButton("Run", "")
        self._step     = ShortenedText()
        self._zoom_out = LineButton("−", "Show the model smaller")
        self._zoom     = LineButton("", "Show the model in its normal size")
        self._zoom_in  = LineButton("+", "Show the model larger")
        self._run.set_look("run")
        self._run.setIcon(icons.icon("run", theme.OK_DARK))
        self._run.setIconSize(QSize(14, 14))
        self._run_again = False     # whether the results are out of date
        for button in (self._zoom_out, self._zoom, self._zoom_in):
            button.set_look("zoom")
            button.setFixedSize(46 if button is self._zoom else 22, 22)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 1, 12, 0)     # 1 px is the line at the top
        layout.setSpacing(0)
        layout.addWidget(self._name)
        layout.addSpacing(_GAP - 6)     # the button has some room of its own
        layout.addWidget(self._problems)
        layout.addSpacing(_GAP - 6)
        layout.addWidget(self._state)
        layout.addSpacing(6)
        layout.addWidget(self._run)
        layout.addSpacing(_GAP - 6)
        layout.addWidget(self._step)
        layout.addSpacing(_GAP)
        layout.addStretch()
        for button in (self._zoom_out, self._zoom, self._zoom_in):
            layout.addWidget(button)

        self._problems.clicked.connect(self.problems_clicked)
        self._run.clicked.connect(self.run_clicked)
        self._zoom_out.clicked.connect(self.zoom_out_clicked)
        self._zoom.clicked.connect(self.zoom_reset_clicked)
        self._zoom_in.clicked.connect(self.zoom_in_clicked)
        self.set_problems([])
        self.set_run(RunState.READY, "Ready")
        self.set_zoom(100)

    def set_model(self, name: str) -> None:
        self._name.show_text(name)

    def set_problems(self, problems: Iterable[Problem]) -> None:
        """Those that are only notes do not count."""
        problems = list(problems)
        count = counted(problems)
        worst = max((problem.level for problem in problems), default=Level.NOTE)
        look, icon, colour = {
            Level.NOTE:    ("good", "no_problems", theme.OK_DARK),
            Level.WARNING: ("warning", "warning", theme.WARN_DARK),
            Level.ERROR:   ("error", "error", theme.ERR_DARK),
        }[worst]
        self._problems.setText(f"{count:,} problem{'' if count == 1 else 's'}" if count else "No problems")
        if look != self._problems.property("look"):
            self._problems.setIcon(icons.icon(icon, colour))
            self._problems.set_look(look)

    def set_run(self, state: RunState, text: str, run_again: bool = False, tip: str = "") -> None:
        """
        What is said about the run and the results. `run_again` offers a run beside it, because the
        results are out of date, and `tip` says more than the words.
        """
        # Else what follows would move with each number of digits
        self._state.setMinimumWidth(
            self._state.fontMetrics().horizontalAdvance("Running, 100 %") + 1 if state is RunState.RUNNING else 0)
        self._state.show_text(text, _COLOURS[state], tip)
        self._run_again = run_again
        self._run.setVisible(run_again and self._run.isEnabled())

    def set_run_available(self, on: bool, tip: str) -> None:
        """Whether a run can begin: else none is offered. The tooltip is the one of the command."""
        self._run.setEnabled(on)
        self._run.setToolTip(tip)
        self._run.setVisible(self._run_again and on)

    def set_step(self, text: str) -> None:
        self._step.show_text(text)

    def set_zoom(self, percent: int) -> None:
        self._zoom.setText(f"{percent}%")
