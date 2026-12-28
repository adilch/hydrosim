"""A box for a text of several lines that is as high as its text needs."""
from __future__ import annotations

from math import ceil

from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtGui import QFontMetricsF, QPaintEvent, QTextBlock, QTextLayout, QTextOption
from PyQt6.QtWidgets import QPlainTextEdit, QSizePolicy, QWidget

from hydrosim.gui.keyboard import is_undo_of_window


def make_room(part: QWidget | None) -> None:
    """
    Give what is in this part its height at once, after it has changed. Else each part around it would
    hear of that one moment after the part within it.
    """
    while part is not None and part.layout() is not None:       # up to what scrolls
        part.layout().activate()
        part = part.parentWidget()


class GrowingBox(QPlainTextEdit):
    """
    As high as its text, but not less than so many rows and not more, where it scrolls. Without
    `rows` it takes the height that there is. It wraps its text, and the Tab key leaves it. Ctrl+Z is
    about what is typed, as long as there is any. Where it scrolls, it shows whole lines only.
    """

    def __init__(self, rows: tuple[int, int] | None):
        super().__init__()
        self._rows = rows
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if rows:
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            self.textChanged.connect(self._fit)

    def event(self, event: QEvent) -> bool:
        if is_undo_of_window(event, self.document()):
            event.ignore()
            return False
        return super().event(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._rows:
            self._fit()

    def paintEvent(self, event: QPaintEvent) -> None:
        """The margins scroll with the text, so the next line would show in the room of the lower one."""
        seen = event.rect()
        seen.setBottom(min(seen.bottom(), self._end_of_whole_lines() - 1))
        super().paintEvent(QPaintEvent(seen))

    def _end_of_whole_lines(self) -> int:
        """Where the last line that is seen whole ends, or the lower edge if no other line follows it."""
        edge, end = self.viewport().height(), 0.0
        block     = self.firstVisibleBlock()
        while block.isValid():
            top, layout = self.blockBoundingGeometry(block).translated(self.contentOffset()).top(), block.layout()
            for n in range(layout.lineCount()):
                following = top + layout.lineAt(n).rect().bottom()
                if following > edge and end > 0:
                    return ceil(end)
                end = following
            block = block.next()
        return edge

    def _fit(self) -> None:
        # Qt would keep a bar that is there only because it makes the lines shorter itself
        fits = self._lines(self.width()) <= self._rows[1]
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff if fits else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        return self._with_fewest_rows(super().sizeHint())

    def minimumSizeHint(self) -> QSize:
        return self._with_fewest_rows(super().minimumSizeHint())

    def _with_fewest_rows(self, hint: QSize) -> QSize:
        """
        The least height. How much more the text needs is said by heightForWidth(). Qt's own hints are
        192 and 60 for any text, and what is around the box would keep that free.
        """
        return QSize(hint.width(), self._height_of(self._rows[0])) if self._rows else hint

    def hasHeightForWidth(self) -> bool:
        return self._rows is not None

    def heightForWidth(self, width: int) -> int:
        if not self._rows:
            return super().heightForWidth(width)
        least, most = self._rows
        return self._height_of(max(least, min(self._lines(width), most)))

    def _height_of(self, lines: int) -> int:
        return ceil(lines * QFontMetricsF(self.font()).lineSpacing() + self._around()) + 1      # with less, it scrolls

    def _around(self) -> float:
        """What the frame and the margins take, on both sides together."""
        self.ensurePolished()       # the style sheet gives the frame its width
        return 2 * (self.frameWidth() + self.document().documentMargin())

    def _lines(self, width: int) -> int:
        """How many lines the text needs in this width. Those of a long text are not all counted."""
        lines, block = 0, self.document().firstBlock()
        while block.isValid() and lines <= self._rows[1]:
            lines += self._lines_of(block, width - self._around())
            block = block.next()
        return lines

    def _lines_of(self, block: QTextBlock, width: float) -> int:
        """How many lines a paragraph needs, as far as that counts."""
        layout, option = QTextLayout(block.text(), self.font()), QTextOption()
        option.setWrapMode(self.wordWrapMode())
        layout.setTextOption(option)
        layout.setFormats(block.layout().formats())     # bold letters can be wider
        layout.beginLayout()
        while layout.lineCount() <= self._rows[1] and (line := layout.createLine()).isValid():
            line.setLineWidth(width)
        layout.endLayout()
        return max(1, layout.lineCount())
