"""The box that finds elements and commands: it shows what was found, and says what the user chose."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from math import ceil

from PyQt6 import sip
from PyQt6.QtCore import QModelIndex, QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QIcon, QKeySequence, QPainter
from PyQt6.QtWidgets import QListWidgetItem, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget

from hydrosim.gui import catalogue, icons
from hydrosim.gui.pick_box import PickBox
from hydrosim.gui.search import Found
from hydrosim.gui.styles import theme

_FOUND = Qt.ItemDataRole.UserRole


class SearchBox(PickBox):
    """
    Lies in the middle of the window, below the tabs. What is `chosen` is a Found. If nothing is,
    the keyboard goes back to where it was.
    """

    def __init__(self, parent: QWidget, below: QWidget, keys: Sequence[QKeySequence]):
        """`below` are the tabs, and `keys` those that open the box: they work while it is open too."""
        super().__init__(parent, parent, "Find an element or a command", "Element or command to find",
                         "What was found", "Nothing matches '{}'.", keys)
        self._below = below
        self._find: Callable[[str], list[Found]] = lambda text: []
        self._before: QWidget | None = None     # what had the keyboard
        self._list.setItemDelegate(_Row(self._list))
        self._list.setUniformItemSizes(True)

    def open_with(self, find: Callable[[str], list[Found]]) -> None:
        """Open with what find(text) gives for each text. If the box is open, select what is typed."""
        self._find = find
        if self.isVisible():
            self._field.selectAll()
            return
        self._before = self.window().focusWidget()
        self._open()

    def find_again(self) -> None:
        """
        Show what is so now: a command can have come on or gone off. The current row stays the
        current one if it is still there, and the list does not scroll. Nothing happens if the box is closed.
        """
        if self.isHidden():
            return
        row, bar = self._list.currentItem(), self._list.verticalScrollBar()
        before, place = row and row.data(_FOUND), bar.value()
        self._show_matching(self._field.text())
        for n in range(self._list.count()):
            now = self._list.item(n).data(_FOUND)
            if before and (now.kind, now.target) == (before.kind, before.target):
                self._list.setCurrentRow(n)
        bar.setValue(place)

    def _add_rows(self, text: str) -> None:
        for found in self._find(text):
            row = QListWidgetItem(_icon(found), found.text, self._list)
            row.setData(_FOUND, found)
            row.setToolTip(_tip(found))

    def _can_be_chosen(self, row: QListWidgetItem) -> bool:
        return not row.data(_FOUND).off

    def _give_keyboard_back(self) -> None:
        before = self._before
        if before is None or sip.isdeleted(before) or not (before.isVisible() and before.isEnabled()):
            super()._give_keyboard_back()
        else:
            before.setFocus()

    def _room(self) -> QRect:
        room = self.parentWidget().rect()
        room.setTop(self._below.mapTo(self.parentWidget(), QPoint(0, self._below.height())).y() + theme.SEARCH_TOP)
        return room

    def _largest(self) -> QSize:
        rows = theme.SEARCH_ROWS * theme.SEARCH_ROW_H
        return QSize(theme.SEARCH_W, self._height_with(rows + 2 * self._list.frameWidth()))

    def _place_in(self, room: QRect, most: QSize) -> QPoint:
        return QPoint(room.left() + (room.width() - most.width()) // 2, room.top())


def _icon(found: Found) -> QIcon:
    if found.kind == "command":
        return found.target.icon()
    if found.kind == "element":
        return QIcon(catalogue.entry(found.type_name).pixmap(theme.ADD_BOX_ICON))
    if found.kind == "add":
        return QIcon(catalogue.entry(found.target).pixmap(theme.ADD_BOX_ICON))
    return icons.icon({"example": "examples", "recent": "recent"}[found.kind])


def _tip(found: Found) -> str:
    """The path of a file, what a command does, and the whole name of an element, for which there may be no room."""
    if found.kind == "command":
        return found.target.toolTip()
    return {"recent": str(found.target), "element": found.text}.get(found.kind, "")


def _width_of(words: str, font: QFont) -> int:
    """The whole pixels that the words need. On a scaled screen QFontMetrics can say one less, and they would be cut."""
    return ceil(QFontMetricsF(font).horizontalAdvance(words))


class _Row(QStyledItemDelegate):
    """Draws a row: the icon, the text, and at the right the note or why the row cannot be chosen."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(0, theme.SEARCH_ROW_H)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        found: Found = index.data(_FOUND)
        whole = QStyleOptionViewItem(option)
        self.initStyleOption(whole, index)
        icon = QIcon(whole.icon)        # of its own, as the next line empties that of the option
        whole.icon, whole.text = QIcon(), ""
        whole.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, whole, painter, whole.widget)

        room = option.rect.adjusted(theme.SEARCH_PAD, 0, -theme.SEARCH_PAD, 0)
        size = theme.ADD_BOX_ICON
        sign = QRect(room.left(), room.top() + (room.height() - size) // 2, size, size)
        icon.paint(painter, sign, mode=QIcon.Mode.Disabled if found.off else QIcon.Mode.Normal)
        room.setLeft(sign.right() + 1 + theme.SEARCH_PAD)

        # The current row and the one under the mouse have a darker background
        marked = option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        quiet  = theme.TEXT_SECONDARY_ACTIVE if marked else theme.TEXT_SECONDARY
        text_font, note_font = theme.font(13), theme.font(12)
        note   = found.off or found.note
        needed = _width_of(found.text, text_font)
        # A long note takes what a short text leaves, and a long text what the note leaves
        most   = room.width() - theme.SEARCH_PAD - min(needed, room.width() // 2)
        beside = min(_width_of(note, note_font), most)

        painter.save()
        for words, font, colour, part, side in (
                (found.text, text_font, quiet if found.off else theme.TEXT_PRIMARY,
                 room.adjusted(0, 0, -beside - theme.SEARCH_PAD, 0), Qt.AlignmentFlag.AlignLeft),
                (note, note_font, quiet, room.adjusted(room.width() - beside, 0, 0, 0), Qt.AlignmentFlag.AlignRight)):
            painter.setFont(font)
            painter.setPen(QColor(colour))
            painter.drawText(part, side | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine,
                             QFontMetrics(font).elidedText(words, Qt.TextElideMode.ElideRight, part.width()))
        painter.restore()
