"""
The panel at the right of the canvas. It shows the model as a whole, the one element that is
selected, or how much is selected. It shows what it is told, and the window makes the changes.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time, timedelta
from math import ceil

from PyQt6.QtCore import QEvent, QLocale, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QFontMetricsF, QKeySequence, QTextLayout, QTextOption
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from hydrosim.gui import catalogue
from hydrosim.gui.bottom_line import ShortenedText, time_text
from hydrosim.gui.keyboard import LeavesKeyboard
from hydrosim.gui.styles import theme
from hydrosim.model.base import ElementBase, SimulationSettings
from hydrosim.model.fields import number_text
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator


def period_text(settings: SimulationSettings) -> str:
    """From the start to the end of a run: "Day 0 to day 365", or "1 July 2020 to 1 July 2021" with a calendar."""
    if settings.time_mode == "calendar" and settings.start_date is not None:
        try:
            return " to ".join(_date_text(settings, day) for day in (settings.exact_start, settings.exact_end))
        except OverflowError:       # after the year 9999 there are no dates
            pass
    return f"Day {number_text(settings.start_time)} to day {number_text(settings.end_time)}"


def _date_text(settings: SimulationSettings, day: float) -> str:
    """The date of a day of the run, with the time where a day does not begin."""
    exact  = datetime.combine(settings.start_date, time()) + timedelta(days=day, seconds=30)
    minute = exact.replace(second=0, microsecond=0)
    return QLocale.c().toString(minute.date(), "d MMMM yyyy") + ("" if minute.time() == time() else f", {minute:%H:%M}")


def selection_text(elements: int, links: int) -> str:
    """"3 elements and 2 links selected"."""
    counts = [f"{count:,} {word}{'' if count == 1 else 's'}"
              for count, word in ((elements, "element"), (links, "link")) if count]
    return f"{' and '.join(counts)} selected"


class PanelButton(QToolButton):
    """A command of the window as a button. A click leaves the keyboard where it is, and the Tab key gives it."""

    def __init__(self, command: QAction):
        super().__init__()
        self.setFont(theme.font(13))
        self.setIconSize(QSize(16, 16))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setDefaultAction(command)


class DescriptionBox(QPlainTextEdit):
    """
    The description of the model, in a box that is as high as its text needs, within limits. It is
    `described` when the user presses Enter or leaves the box, if the text is another one then.
    """

    described = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._given = ""        # what the model has
        self._shown = ""        # the same as the box writes it, which knows only one kind of line end
        self.setFont(theme.font(13))
        self.setAccessibleName("Description")
        self.setTabChangesFocus(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textChanged.connect(self._fit)

    def show_text(self, text: str) -> None:
        """Show what the model has. What is being typed stays, unless the model has got another text."""
        if text != self._given:
            self._given = text
            self.setPlainText(text)
            self._shown = self.toPlainText()

    def _set_typed(self) -> None:
        text = self.toPlainText()
        if text != self._shown:
            self._given = self._shown = text
            self.document().clearUndoRedoStacks()       # from now on it is a step of the model
            self.described.emit(text)

    def event(self, event: QEvent) -> bool:
        # With nothing typed to take back, the key is the Undo of the window
        if (event.type() == QEvent.Type.ShortcutOverride and event.matches(QKeySequence.StandardKey.Undo)
                and not self.document().isUndoAvailable()):
            event.ignore()
            return False
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._set_typed()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        # Another program or the menu of the box itself gives the keyboard back
        if event.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
            self._set_typed()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        # Qt would keep a bar that is there only because it makes the lines shorter itself
        fits = self._lines(self.width()) <= theme.DETAILS_TEXT_ROWS
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff if fits else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        """As high as the text in this width, up to so many lines. A longer one scrolls."""
        lines = min(self._lines(width), theme.DETAILS_TEXT_ROWS)
        return ceil(lines * QFontMetricsF(self.font()).lineSpacing() + self._around()) + 1      # with less, it scrolls

    def _around(self) -> float:
        """What the frame and the margins take, on both sides together."""
        self.ensurePolished()       # the style sheet gives the frame its width
        return 2 * (self.frameWidth() + self.document().documentMargin())

    def _lines(self, width: int) -> int:
        """How many lines the text needs in this width. Those of a long text are not all counted."""
        lines, block = 0, self.document().firstBlock()
        while block.isValid() and lines <= theme.DETAILS_TEXT_ROWS:
            lines += self._lines_of(block.text(), width - self._around())
            block = block.next()
        return lines

    def _lines_of(self, text: str, width: float) -> int:
        """How many lines a paragraph needs, as far as that counts."""
        layout, option = QTextLayout(text, self.font()), QTextOption()
        option.setWrapMode(self.wordWrapMode())
        layout.setTextOption(option)
        layout.beginLayout()
        while layout.lineCount() <= theme.DETAILS_TEXT_ROWS and (line := layout.createLine()).isValid():
            line.setLineWidth(width)
        layout.endLayout()
        return max(1, layout.lineCount())


class DetailsPanel(LeavesKeyboard):
    """
    What is selected, or the model if nothing is. Each has a page of its own, of which one is shown.
    What does not fit into the height scrolls.
    """

    edited                 = pyqtSignal(list, str)  # the links that went with a change, and the old name after a rename
    description_edited     = pyqtSignal(str)        # of the model
    element_requested      = pyqtSignal(str)        # show this element
    link_removal_requested = pyqtSignal(str)        # the id of a link

    def __init__(self, copy: QAction, delete: QAction, run_settings: QAction, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(theme.DETAILS_W_MIN)
        self.setMaximumWidth(theme.DETAILS_W_MAX)

        self._model_page     = self._build_model_page(run_settings)
        self._element_page   = self._build_element_page()
        self._selection_page = self._build_selection_page(copy, delete)

        pages = QWidget()
        pages.setObjectName("details_pages")
        in_pages = QVBoxLayout(pages)
        in_pages.setContentsMargins(*[theme.DETAILS_MARGIN] * 4)
        for page in (self._model_page, self._element_page, self._selection_page):
            page.hide()
            in_pages.addWidget(page)
        in_pages.addStretch()

        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidgetResizable(True)
        scroll.setWidget(pages)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 0, 0, 0)       # the line at the left
        layout.addWidget(scroll)

    # ── The pages ─────────────────────────────────────────────────────────────

    def _build_model_page(self, run_settings: QAction) -> QWidget:
        page, layout = self._page()
        self._name = ShortenedText(theme.TEXT_PRIMARY, bold=True, least=48, size=14)
        self._description = DescriptionBox()
        self._description.described.connect(self.description_edited)
        self._period   = self._value()
        self._step     = self._value()
        self._settings = PanelButton(run_settings)
        layout.addWidget(self._name)
        for label, shown in (("Description", self._description), ("Run period", self._period),
                             ("Time step", self._step)):
            layout.addLayout(self._labelled(label, shown))
        layout.addWidget(self._settings, alignment=Qt.AlignmentFlag.AlignLeft)
        self._description.textChanged.connect(layout.activate)     # at once, or the page is too low for a moment
        return page

    def _build_element_page(self) -> QWidget:
        page, layout = self._page()
        self._tile = QLabel()
        self._tile.setFixedSize(theme.DETAILS_TILE, theme.DETAILS_TILE)
        self._tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._element_name = ShortenedText(theme.TEXT_PRIMARY, bold=True, least=48, size=14)
        self._kind         = ShortenedText(least=48, size=12)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self._element_name)
        texts.addWidget(self._kind)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(self._tile)
        head.addLayout(texts, stretch=1)
        layout.addLayout(head)
        return page

    def _build_selection_page(self, copy: QAction, delete: QAction) -> QWidget:
        page, layout = self._page()
        self._how_many = QLabel()
        self._how_many.setFont(theme.font(14, bold=True))
        self._how_many.setWordWrap(True)
        self._copy   = PanelButton(copy)
        self._delete = PanelButton(delete)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self._copy)
        buttons.addWidget(self._delete)
        buttons.addStretch()
        layout.addWidget(self._how_many)
        layout.addLayout(buttons)
        return page

    @staticmethod
    def _page() -> tuple[QWidget, QVBoxLayout]:
        page   = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.DETAILS_GAP)
        return page, layout

    @staticmethod
    def _value() -> QLabel:
        value = QLabel()
        value.setFont(theme.font(13))
        value.setWordWrap(True)
        return value

    @staticmethod
    def _labelled(text: str, shown: QWidget) -> QVBoxLayout:
        """A value with its label above it."""
        label = QLabel(text)
        label.setFont(theme.font(12))
        label.setStyleSheet(f"color: {theme.TEXT_SECONDARY};")
        both = QVBoxLayout()
        both.setSpacing(theme.DETAILS_LABEL_GAP)
        both.addWidget(label)
        both.addWidget(shown)
        return both

    # ── What they show ────────────────────────────────────────────────────────

    def show_model(self, graph: ModelGraph, settings: SimulationSettings, name: str, description: str,
                   element_ids: Sequence[str], link_ids: Sequence[str]) -> None:
        """
        Show the model as it is now, with these elements and links selected. To call after every
        change of any of them. `name` is that of the model.
        """
        self._description.show_text(description)
        if not element_ids and not link_ids:
            page = self._model_page
            self._name.show_text(name)
            self._period.setText(period_text(settings))
            self._step.setText(time_text(settings.dt, settings.n_steps, ModelValidator(graph).number_of_runs(settings)))
        elif len(element_ids) == 1 and not link_ids:
            page = self._element_page
            self._show_head(graph.get_element(element_ids[0]))
        else:
            page = self._selection_page
            self._how_many.setText(selection_text(len(element_ids), len(link_ids)))
        # Last: a box that goes away sets what is typed in it, and this is called again meanwhile
        self._turn_to(page)

    def _show_head(self, element: ElementBase) -> None:
        entry = catalogue.entry(type(element).__name__)
        self._tile.setPixmap(entry.pixmap(theme.DETAILS_ICON))
        self._tile.setStyleSheet(f"background: {theme.DIALOG_ICON_BG[element.category.value]}; "
                                 f"border-radius: {theme.DETAILS_TILE_R}px;")
        self._element_name.show_text(element.name)
        self._kind.show_text(entry.label)

    def _turn_to(self, page: QWidget) -> None:
        """The old page goes first: a button of the new one must not get the keyboard, see LeavesKeyboard."""
        for other in (self._model_page, self._element_page, self._selection_page):
            if other is not page:
                other.hide()
        page.show()
