"""
The list of what is wrong with the model and of what the last run had to say. It stays open over
the canvas while the user works through it. It shows what it is told, and knows nothing of the model.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate

from PyQt6.QtCore import (
    QAbstractListModel, QEvent, QModelIndex, QPointF, QRect, QSize, Qt, pyqtBoundSignal, pyqtSignal,
)
from PyQt6.QtGui import QColor, QFont, QPainter, QStaticText, QTextOption
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QListView, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget,
)

from hydrosim.gui import icons
from hydrosim.gui.keyboard import LeavesKeyboard
from hydrosim.gui.styles import theme
from hydrosim.model.fields import sentences
from hydrosim.model.problems import Level, Problem

OF_THE_RUN = "In the last run"

_WIDTH  = 420
_MARGIN = 8         # between the list and the edges of what it lies over
_SHARE  = 0.4       # of the height of that, at most
_LEAST  = 120       # but where that is little, the list still shows a problem or two
_HEAD   = 32        # the height of the line with the title


@dataclass(frozen=True)
class Row:
    """A problem, a line of the last run, or a heading, which has no sign."""
    sign:       str                 # the name of an icon
    text:       str
    advice:     str = ""
    element_id: str | None = None


SIGNS = {      # colour, and what it means in a word
    "error":       (theme.ERR_DARK, "Error"),
    "warning":     (theme.WARN_DARK, "Warning"),
    "note":        (theme.TEXT_SECONDARY, "Note"),
    "no_problems": (theme.OK_DARK, ""),
}
SIGN_OF = {Level.ERROR: "error", Level.WARNING: "warning", Level.NOTE: "note"}


def rows_of(told: Sequence[Problem]) -> list[Row]:
    """A row for each of these, in their order."""
    return [Row(SIGN_OF[problem.level], sentences(problem.text), sentences(problem.advice), problem.element_id)
            for problem in told]


class _Rows(QAbstractListModel):

    def __init__(self):
        super().__init__()
        self.rows: list[Row] = []

    def replace(self, rows: list[Row]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return " ".join(filter(None, (row.text, row.advice)))
        if role == Qt.ItemDataRole.AccessibleTextRole:
            word = SIGNS[row.sign][1] if row.sign else ""
            return ": ".join(filter(None, (word, " ".join(filter(None, (row.text, row.advice))))))
        if role == Qt.ItemDataRole.ToolTipRole and row.element_id:
            return "Click, or press Enter, to show this element"
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        """The arrow keys pass over a heading."""
        if not self.rows[index.row()].sign:
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


class _RowPainter(QStyledItemDelegate):
    """Draws a row: its sign, the text, and the advice below it. Both take as many lines as they need."""

    LEFT, RIGHT = 36, 14    # beside the text. The scroll bar has 10 px
    ABOVE       = 6         # and below it

    def __init__(self, rows: _Rows):
        super().__init__()
        self._rows = rows
        self._laid_out: dict[Row, tuple[QStaticText, QStaticText, int, int]] = {}
        self._font, self._small, self._bold = theme.font(13), theme.font(12), theme.font(12, bold=True)
        self.width = _WIDTH

    def forget(self) -> None:
        """What is no longer in the list. The others need not be laid out again."""
        self._laid_out = {row: self._laid_out[row] for row in self._rows.rows if row in self._laid_out}

    def set_width(self, width: int) -> None:
        if width != self.width:
            self.width = width
            self._laid_out.clear()

    def height(self, row: Row) -> int:
        _, _, text_height, advice_height = self._layout(row)
        return text_height + advice_height + 2 * self.ABOVE

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        return QSize(0, self.height(self._rows.rows[index.row()]))      # as wide as the list

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        row, place = self._rows.rows[index.row()], option.rect
        text, advice, text_height, _ = self._layout(row)
        chosen   = bool(option.state & QStyle.StateFlag.State_Selected)
        keyboard = chosen and bool(option.state & QStyle.StateFlag.State_Active) and option.widget.hasFocus()
        pointed  = bool(option.state & QStyle.StateFlag.State_MouseOver) and row.element_id is not None
        painter.save()
        if chosen or pointed:
            painter.fillRect(place, QColor(theme.SEL_TINT if chosen else theme.APP_BG))
        if keyboard:
            painter.setPen(QColor(theme.SEL_BLUE))
            painter.drawRect(place.adjusted(0, 0, -1, -1))
        x, y = place.left() + (self.LEFT if row.sign else 12), place.top() + self.ABOVE
        if row.sign:
            painter.drawPixmap(place.left() + 12, y + 1, icons.pixmap(row.sign, 16, SIGNS[row.sign][0]))
        painter.setPen(QColor(theme.TEXT_PRIMARY if row.sign else theme.TEXT_SECONDARY))
        painter.setFont(self._font if row.sign else self._bold)
        painter.drawStaticText(QPointF(x, y), text)
        if row.advice:      # grey letters are too pale on a coloured ground
            painter.setPen(QColor(theme.TEXT_PRIMARY if chosen or pointed else theme.TEXT_SECONDARY))
            painter.setFont(self._small)
            painter.drawStaticText(QPointF(x, y + text_height), advice)
        painter.restore()

    def _layout(self, row: Row) -> tuple[QStaticText, QStaticText, int, int]:
        """The text and the advice, and how high each is."""
        if row not in self._laid_out:
            text   = self._wrapped(row.text, self._font if row.sign else self._bold)
            advice = self._wrapped(row.advice, self._small)
            self._laid_out[row] = (text, advice, round(text.size().height()),
                                   round(advice.size().height()) if row.advice else 0)
        return self._laid_out[row]

    def _wrapped(self, text: str, font: QFont) -> QStaticText:
        """In lines. A name of an element can be longer than one, and has no spaces."""
        lines, option = QStaticText(text), QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        lines.setTextFormat(Qt.TextFormat.PlainText)
        lines.setTextOption(option)
        lines.setTextWidth(self.width - self.LEFT - self.RIGHT)
        lines.prepare(font=font)
        return lines


class ProblemRows(QListView):
    """The rows. One with an element emits its id: `chosen` at a click or Enter, and `delete_pressed` at Del."""

    chosen         = pyqtSignal(str)
    delete_pressed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._rows    = _Rows()
        self._painter = _RowPainter(self._rows)
        self.setModel(self._rows)
        self.setItemDelegate(self._painter)
        self.setAccessibleName("Problems")
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.clicked.connect(self._choose)

    @property
    def rows(self) -> list[Row]:
        return self._rows.rows

    def set_width(self, width: int) -> None:
        """How wide a row is, before the list has its place."""
        self._painter.set_width(width)

    def height_of_rows(self, most: int) -> int:
        """What all rows need together, as far as that is less than `most`."""
        needed = 0
        for row in self.rows:
            needed += self._painter.height(row)
            if needed >= most:
                return most
        return needed

    def show_rows(self, rows: list[Row]) -> None:
        """
        Show these in place of the others. What is in view stays where it is, and the row that is
        chosen stays chosen, or the one that takes its place.
        """
        before = self.rows
        if rows == before:
            return
        if not self.isVisible():        # then start() comes before anybody sees them
            self._rows.replace(rows)
            self._painter.forget()
            return
        chosen      = self.currentIndex().row()
        was_in_view = chosen >= 0 and self.viewport().rect().intersects(self._place(chosen))
        # The first row in view that stays in the list, and where its upper edge is
        first    = max(0, self.indexAt(self.viewport().rect().topLeft()).row())
        place_of = {row: number for number, row in reversed(list(enumerate(rows)))}
        stays    = next((number for number in range(first, len(before)) if before[number] in place_of), None)
        top      = 0 if stays is None else self._place(stays).top()

        self._rows.replace(rows)
        self._painter.forget()
        if stays is not None:
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + self._place(place_of[before[stays]]).top() - top)
        if chosen >= 0:
            self._set_current(self._same(before, chosen), scroll=was_in_view)

    def start(self, after: str = "") -> None:
        """Choose the first row of all, or the first one below this heading, which is shown as well."""
        heading = next((number for number, row in enumerate(self.rows) if not row.sign and row.text == after), None)
        first   = heading + 1 if heading is not None else next(n for n, row in enumerate(self.rows) if row.sign)
        self._set_current(first, scroll=False)
        self.scrollTo(self._rows.index(first if heading is None else heading), QListView.ScrollHint.PositionAtTop)
        if heading is None:
            self.scrollToTop()

    def _place(self, number: int) -> QRect:
        return self.visualRect(self._rows.index(number))

    def _same(self, before: list[Row], number: int) -> int:
        """
        Where the row is now that had this number before. The text of a problem can have changed, such
        as a number in it: then it is one of the same element, but not what a run said in place of a
        problem of the model, nor the other way round. If it is repaired, it is the row that took its place.
        """
        row, under = before[number], self._headings(before)[number]
        there = [(other, it, heading == under)
                 for other, (it, heading) in enumerate(zip(self.rows, self._headings(self.rows))) if it.sign]
        with_the_text = [(not beside, it.element_id != row.element_id, abs(other - number), other)
                         for other, it, beside in there if (it.sign, it.text) == (row.sign, row.text)]
        if with_the_text:
            return min(with_the_text)[-1]
        of_the_element = [(abs(other - number), other) for other, it, beside in there
                          if beside and row.element_id is not None
                          and (it.element_id, it.sign) == (row.element_id, row.sign)]
        if of_the_element:
            return min(of_the_element)[-1]
        return next((other for other, _, _ in there if other >= number), there[-1][0])

    @staticmethod
    def _headings(rows: list[Row]) -> list[str]:
        """For each row the heading that it stands below, "" for the problems of the model."""
        return list(accumulate(rows, lambda heading, row: heading if row.sign else row.text, initial=""))[1:]

    def _set_current(self, number: int, scroll: bool) -> None:
        self.setAutoScroll(scroll)
        self.setCurrentIndex(self._rows.index(number))
        self.setAutoScroll(True)

    def _choose(self, index: QModelIndex) -> None:
        self._tell(self.chosen, index)

    def _tell(self, signal: pyqtBoundSignal, index: QModelIndex) -> None:
        if index.isValid() and self.rows[index.row()].element_id:
            signal.emit(self.rows[index.row()].element_id)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._choose(self.currentIndex())
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._tell(self.delete_pressed, self.currentIndex())
        elif event.key() == Qt.Key.Key_Escape:
            event.ignore()      # for the whole list, see ProblemList
        else:
            super().keyPressEvent(event)
            if not any(row.sign for row in self.rows[:max(0, self.currentIndex().row())]):
                self.scrollToTop()      # a heading above the first row can be read again

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        index = self.indexAt(event.position().toPoint())
        leads = index.isValid() and self.rows[index.row()].element_id is not None
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if leads else Qt.CursorShape.ArrowCursor)


class ProblemList(LeavesKeyboard):
    """
    The panel with the list. It lies over the lower left corner of a widget, such as the canvas, and
    follows it. It is as high as its rows need, within limits, and does not get lower while it is
    open: else the rows would move under the mouse with every problem that is repaired.
    """

    element_clicked = pyqtSignal(str)
    delete_pressed  = pyqtSignal(str)       # on the row of this element

    def __init__(self, over: QWidget):
        super().__init__(over.parentWidget())
        self._over = over
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        title = QLabel("Problems")
        title.setFont(theme.font(13, bold=True))
        self._close = QToolButton()
        self._close.setIcon(icons.icon("close", theme.TEXT_SECONDARY))
        self._close.setIconSize(QSize(14, 14))
        self._close.setFixedSize(22, 22)
        self._close.setToolTip("Close the list")
        self._close.setAccessibleName("Close the list")
        self._close.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._close.clicked.connect(self.hide)
        self._list = ProblemRows()
        self._list.chosen.connect(self.element_clicked)
        self._list.delete_pressed.connect(self.delete_pressed)

        head = QWidget()
        head.setObjectName("problem_head")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        head.setFixedHeight(_HEAD)
        in_head = QHBoxLayout(head)
        in_head.setContentsMargins(12, 0, 5, 0)
        in_head.addWidget(title)
        in_head.addStretch()
        in_head.addWidget(self._close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)       # the border
        layout.setSpacing(0)
        layout.addWidget(head)
        layout.addWidget(self._list, stretch=1)
        QWidget.setTabOrder(self._list, self._close)
        self.show_problems([], [])
        self.hide()
        over.installEventFilter(self)

    def show_problems(self, problems: Sequence[Problem], of_the_run: Sequence[Problem]) -> None:
        """
        The problems of the model, and below them what the last run said about itself, such as why
        it failed. Both in their order.
        """
        rows = rows_of(problems)
        if of_the_run:
            rows += [Row("", OF_THE_RUN), *rows_of(of_the_run)]
        self._list.show_rows(rows or [Row("no_problems", "No problems")])
        if self.isVisible():
            self._fit()

    def open(self, take_keyboard: bool = True, at_the_run: bool = False) -> None:
        """
        Show the list from its beginning, or from what the last run said. One that is open stays
        where it is, unless the run has something new to say.
        """
        was_open = self.isVisible()
        if not was_open:
            self.resize(0, 0)       # it can be lower than it was the last time
            self._fit()
            self.show()
            self.raise_()
        if at_the_run or not was_open:
            self._list.start(OF_THE_RUN if at_the_run else "")
        if take_keyboard:
            self._list.setFocus()

    def event(self, event: QEvent) -> bool:
        # During a run Escape is the key of Stop. While the list has the keyboard, it closes the list
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, watched, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move) and self.isVisible():
            self._fit()
        return super().eventFilter(watched, event)

    def _fit(self) -> None:
        over   = self._over.geometry()
        width  = min(_WIDTH, over.width() - 2 * _MARGIN)
        most   = min(max(round(_SHARE * over.height()), _LEAST), over.height() - 2 * _MARGIN)
        self._list.set_width(width - 2)
        needed = _HEAD + 2 + self._list.height_of_rows(most)
        height = min(most, max(needed, self.height()))
        self.setGeometry(over.left() + _MARGIN, over.bottom() + 1 - _MARGIN - height, width, height)
