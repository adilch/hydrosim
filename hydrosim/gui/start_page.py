"""
The page with which HydroSim starts: a new model, the files that were open last, the examples and
an autosave, if there is one. It only shows them and says what the user wants. The window does it.
"""
from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from hydrosim import __version__
from hydrosim.gui import autosaves, examples, icons
from hydrosim.gui.bottom_line import ShortenedText
from hydrosim.gui.commands import Command
from hydrosim.gui.dialogs import RedReason
from hydrosim.gui.styles import theme


class PageButton(QPushButton):
    """A button of the page. The Tab key gives it the keyboard, and Enter presses it as the space bar does."""

    def __init__(self, name: str, text: str = ""):
        super().__init__(text)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)    # a click leaves the keyboard where it is

    def keyPressEvent(self, event) -> None:
        if event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            super().keyPressEvent(event)
        elif not event.isAutoRepeat():      # the key may be held since it closed a message
            self.click()


class PageRow(PageButton):
    """
    A button as wide as its column: an icon, a name with a line below it, and the keys that do the
    same. A screen reader says the name, and then `about` or else the tooltip.
    """

    def __init__(self, name: str, below: QWidget | None = None, tip: str = "", command: Command | None = None,
                 about: str = ""):
        super().__init__(name)
        self.setToolTip(tip)
        self.setAccessibleDescription(about or tip)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(_shortened(name, theme.START_NAME_SIZE, theme.TEXT_PRIMARY))
        if below is not None:
            texts.addWidget(below)
        layout = QHBoxLayout(self)
        beside, above = theme.START_ROW_PAD_H, theme.START_ROW_PAD_V
        layout.setContentsMargins(beside, above, beside, above)
        layout.setSpacing(theme.START_ROW_GAP)
        if command is not None:
            sign = QLabel()
            sign.setPixmap(command.icon().pixmap(theme.START_ICON, theme.START_ICON))
            layout.addWidget(sign)
        layout.addLayout(texts, stretch=1)
        if command is not None:
            layout.addWidget(_text(command.shortcut().toString(), theme.START_LINE_SIZE, quiet=True))
        for part in self.findChildren(QWidget):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self) -> QSize:
        return self.layout().sizeHint()

    def minimumSizeHint(self) -> QSize:
        return self.layout().minimumSize()


class FolderText(ShortenedText):
    """The folder of a file. Its middle is left out where it is too long, as both ends tell more."""

    def shown(self) -> str:
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, self.width())


def _shortened(text: str, size: int, colour: str, kind: type[ShortenedText] = ShortenedText) -> ShortenedText:
    made = kind(colour, least=theme.START_LEAST, size=size)
    made.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    made.show_text(text)
    return made


def _text(text: str, size: int, bold: bool = False, quiet: bool = False, wraps: bool = False) -> QLabel:
    made = QLabel(text)
    made.setTextFormat(Qt.TextFormat.PlainText)
    made.setFont(theme.font(size, bold=bold))
    made.setProperty("quiet", quiet)
    made.setWordWrap(wraps)
    return made


class StartPage(QWidget):
    """
    Two columns side by side, or in a narrow window one below the other, with the autosave above
    them. What does not fit into the height scrolls.
    """

    new_requested     = pyqtSignal()
    open_requested    = pyqtSignal()
    recent_requested  = pyqtSignal(Path)
    example_requested = pyqtSignal(str)     # its name
    restore_requested = pyqtSignal(Path)    # an autosave
    delete_requested  = pyqtSignal(Path)

    def __init__(self, new: Command, open_: Command):
        """The two commands are for their icons, keys and tooltips."""
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._autosave: Path | None = None

        self._content = QWidget()
        self._content.setObjectName("start_content")
        layout = QVBoxLayout(self._content)
        layout.setSpacing(theme.START_PART_GAP)
        layout.addLayout(self._build_head())
        self._offer = self._build_offer()
        layout.addWidget(self._offer)
        self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._columns.addLayout(self._build_left(new, open_), stretch=1)
        self._columns.addLayout(self._build_right(), stretch=1)
        layout.addLayout(self._columns)
        layout.addStretch()

        self._scroll = QScrollArea()
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self._content)
        around = QVBoxLayout(self)
        around.setContentsMargins(0, 0, 0, 0)
        around.addWidget(self._scroll)

    def show_page(self, recent: list[Path], autosave: Path | None) -> None:
        """Show these files, and give the keyboard to the first thing that the user may want."""
        self._autosave = autosave
        self._offer.setVisible(autosave is not None)
        if autosave is not None:
            time = autosaves.time_of(autosave)
            self._sentence.setText(RedReason.breakable(
                f"Unsaved changes to '{autosaves.name_in(autosave)}'{f' from {time}' if time else ''} were kept."))
        self._show_recent(recent)
        order = [self._restore, self._delete, self._new, self._open, *self._recent, *self._examples]
        for before, after in pairwise(order):
            QWidget.setTabOrder(before, after)
        self.show()
        self.take_keyboard()

    def take_keyboard(self) -> None:
        (self._new if self._autosave is None else self._restore).setFocus()

    # ── Its parts ─────────────────────────────────────────────────────────────

    def _build_head(self) -> QHBoxLayout:
        sign = QLabel()
        sign.setPixmap(icons.logo(theme.START_LOGO))
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(_text("HydroSim", theme.START_TITLE_SIZE, bold=True))
        texts.addWidget(_text(f"Version {__version__}", theme.START_LINE_SIZE, quiet=True))
        head = QHBoxLayout()
        head.setSpacing(theme.START_ROW_GAP)
        head.addWidget(sign)
        head.addLayout(texts)
        head.addStretch()
        return head

    def _build_offer(self) -> QFrame:
        """The row about an autosave."""
        self._sentence = _text("", theme.START_NAME_SIZE, wraps=True)
        self._restore  = self._listened_to(
            PageButton("Restore", "Restore"), lambda: self.restore_requested.emit(self._autosave))
        self._delete   = self._listened_to(
            PageButton("Delete", "Delete"), lambda: self.delete_requested.emit(self._autosave))
        offer = QFrame()
        offer.setObjectName("start_offer")
        layout = QHBoxLayout(offer)
        layout.setContentsMargins(*[theme.START_ROW_PAD_H] * 4)
        layout.setSpacing(theme.START_ROW_GAP)
        layout.addWidget(self._sentence, stretch=1)
        layout.addWidget(self._restore)
        layout.addWidget(self._delete)
        return offer

    def _build_left(self, new: Command, open_: Command) -> QVBoxLayout:
        self._new  = self._listened_to(
            PageRow("New model", tip=new.toolTip(), command=new), self.new_requested.emit)
        self._open = self._listened_to(
            PageRow("Open a model", tip=open_.toolTip(), command=open_), self.open_requested.emit)
        self._recent: list[PageRow] = []
        self._no_recent = _text("Models that you open are listed here.", theme.START_LINE_SIZE, quiet=True, wraps=True)
        self._no_recent.setContentsMargins(theme.START_ROW_PAD_H, theme.START_ROW_PAD_V, 0, 0)
        self._recent_rows = QVBoxLayout()
        self._recent_rows.setSpacing(0)
        column = self._column("Start", self._new, self._open)
        column.addSpacing(theme.START_PART_GAP)
        column.addWidget(self._heading("Recent"))
        column.addWidget(self._no_recent)
        column.addLayout(self._recent_rows)
        column.addStretch()
        return column

    def _build_right(self) -> QVBoxLayout:
        self._examples = [
            self._listened_to(
                PageRow(name, _text(examples.ABOUT[name], theme.START_LINE_SIZE, quiet=True, wraps=True),
                        about=examples.ABOUT[name]),
                lambda name=name: self.example_requested.emit(name))
            for name in examples.EXAMPLES]
        column = self._column("Examples", *self._examples)
        column.addStretch()
        return column

    def _column(self, heading: str, *rows: PageRow) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(0)
        column.addWidget(self._heading(heading))
        for row in rows:
            column.addWidget(row)
        return column

    @staticmethod
    def _heading(text: str) -> QLabel:
        heading = _text(text, theme.START_HEADING_SIZE, bold=True)
        heading.setContentsMargins(theme.START_ROW_PAD_H, 0, 0, theme.START_ROW_PAD_V)
        return heading

    def _show_recent(self, paths: list[Path]) -> None:
        for row in self._recent:
            self._recent_rows.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._recent = [
            self._listened_to(
                PageRow(
                    path.name,
                    _shortened(str(path.parent), theme.START_LINE_SIZE, theme.TEXT_SECONDARY, FolderText),
                    tip=str(path)),
                lambda path=path: self.recent_requested.emit(path))
            for path in paths]
        for row in self._recent:
            self._recent_rows.addWidget(row)
        self._no_recent.setVisible(not paths)

    def _listened_to(self, button: PageButton, act: Callable[[], None]) -> PageButton:
        button.clicked.connect(lambda: act())
        button.installEventFilter(self)
        return button

    # ── What happens to it ────────────────────────────────────────────────────

    def eventFilter(self, button: QObject, event: QEvent) -> bool:
        """Bring the button that gets the keyboard into view."""
        if event.type() == QEvent.Type.FocusIn:
            self._scroll.ensureWidgetVisible(button, 0, theme.START_ROW_GAP)
        return super().eventFilter(button, event)

    def resizeEvent(self, event) -> None:
        """One column or two, in the middle of the page and no wider than they need to be."""
        super().resizeEvent(event)
        narrow = self.width() < theme.START_NARROW
        self._columns.setDirection(
            QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        self._columns.setSpacing(theme.START_PART_GAP if narrow else theme.START_COLUMN_GAP)
        beside = max(theme.START_MARGIN, (self.width() - theme.START_W) // 2)
        self._content.layout().setContentsMargins(beside, theme.START_MARGIN, beside, theme.START_MARGIN)
