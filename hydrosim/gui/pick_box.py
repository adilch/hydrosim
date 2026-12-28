"""A box over the window to pick something: a field to type in, and below it a list of what matches."""
from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent, QKeySequence
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from hydrosim.gui.keyboard import LeavesKeyboard
from hydrosim.gui.styles.theme import ADD_BOX_GAP, ADD_BOX_ICON

_CLOSING = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel}     # outside the box


class PickBox(LeavesKeyboard):
    """
    Lies over a part of the window until something is `chosen`, or until the user presses Escape,
    clicks or turns the wheel elsewhere, or takes the keyboard away. The field has the keyboard all
    the time.

    A box of its own kind says what is in the list with _add_rows(), and where it lies with _place_in().
    """

    chosen = pyqtSignal(object)     # what the row has as its UserRole

    def __init__(self, parent: QWidget, over: QWidget, hint: str, field_name: str, list_name: str, nothing: str,
                 keys: Sequence[QKeySequence]):
        """
        over:                  the part that the box lies over
        hint:                  what the empty field says
        field_name, list_name: what a screen reader says
        nothing:               the sentence when nothing matches, with {} for what was typed
        keys:                  the shortcuts that the window has also while the box is open
        """
        super().__init__(parent)
        self._over = over
        self._says_nothing = nothing
        self._keys = keys
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)     # else a click on its edge is one outside
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)

        self._field = QLineEdit()
        self._field.setPlaceholderText(hint)
        self._field.setAccessibleName(field_name)
        self._field.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)   # it would take the keyboard
        self._field.textChanged.connect(self._show_matching)

        self._list = QListWidget()
        self._list.setAccessibleName(list_name)
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setIconSize(QSize(ADD_BOX_ICON, ADD_BOX_ICON))
        self._list.setMinimumHeight(ADD_BOX_ICON)      # else a single row would press the field flat
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.itemClicked.connect(self._choose)

        self._nothing = QLabel()        # in place of the list, when that is empty
        self._nothing.setTextFormat(Qt.TextFormat.PlainText)
        self._nothing.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(ADD_BOX_GAP, ADD_BOX_GAP, ADD_BOX_GAP, ADD_BOX_GAP)
        layout.setSpacing(ADD_BOX_GAP)
        layout.addWidget(self._field)
        layout.addWidget(self._list, stretch=1)
        layout.addWidget(self._nothing)
        self.hide()

    def close_box(self) -> None:
        """Close without choosing anything. Nothing happens if it is closed."""
        if self.isHidden():
            return
        QApplication.instance().removeEventFilter(self)
        # Before it is hidden, as Qt would look for another widget then, and not after that, as Qt
        # does not look for one while another program has the keyboard
        if self.window().focusWidget() is self._field:
            self._give_keyboard_back()
        self.hide()

    # ── What each kind of box has of its own ──────────────────────────────────

    def _add_rows(self, text: str) -> None:
        """Put what matches this text into the list, which is empty."""
        raise NotImplementedError

    def _place_in(self, room: QRect, most: QSize) -> QPoint:
        """The upper left corner of the box, which is never larger than `most`."""
        raise NotImplementedError

    def _room(self) -> QRect:
        """Where the box may lie, as a part of the parent."""
        return QRect(self._over.mapTo(self.parentWidget(), QPoint()), self._over.size())

    def _largest(self) -> QSize:
        """The size of the box with a long list, if there is room for it."""
        raise NotImplementedError

    def _can_be_chosen(self, row: QListWidgetItem) -> bool:
        return True

    def _give_keyboard_back(self) -> None:
        self.keyboard_left.emit()

    # ── The field and the list ────────────────────────────────────────────────

    def _open(self) -> None:
        self.show()         # first, as the rows have their height only then
        self._field.clear()
        self._show_matching("")
        self.raise_()
        self._field.setFocus()
        QApplication.instance().installEventFilter(self)

    def _height_with(self, below: int) -> int:
        """That of the box, if what stands below the field is so high."""
        return self._field.sizeHint().height() + below + 3 * ADD_BOX_GAP

    def _fit(self) -> None:
        """As high as the rows need. The corner is where the full height has room, so it stays while the user types."""
        room  = self._room()
        most  = self._largest().boundedTo(room.size())
        rows  = self._list.count() * self._list.sizeHintForRow(0)       # they are all of one height
        below = rows + 2 * self._list.frameWidth() if rows else self._nothing.sizeHint().height()
        size  = QSize(most.width(), min(self._height_with(below), most.height()))
        self.setGeometry(QRect(self._place_in(room, most), size))

    def _show_matching(self, text: str) -> None:
        self._list.clear()
        self._add_rows(text)
        rows = range(self._list.count())
        self._list.setCurrentRow(next((n for n in rows if self._can_be_chosen(self._list.item(n))), -1))
        self._list.setVisible(bool(rows))
        self._nothing.setVisible(not rows)
        self._fit()
        self._say_nothing_matches(text)

    def _say_nothing_matches(self, text: str) -> None:
        """The sentence with this text, or with as much of it as there is room for."""
        self._nothing.setText(self._says_nothing.format(""))
        room = self.width() - 2 * ADD_BOX_GAP - self._nothing.sizeHint().width()
        shown = self._nothing.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, room)
        self._nothing.setText(self._says_nothing.format(shown))

    def _choose(self, row: QListWidgetItem | None) -> None:
        if row is None or not self._can_be_chosen(row):
            return
        what = row.data(Qt.ItemDataRole.UserRole)
        self.close_box()
        self.chosen.emit(what)

    def _is_for_window(self, event: QKeyEvent) -> bool:
        return QKeySequence(event.keyCombination()) in self._keys

    # ── What happens around it ────────────────────────────────────────────────

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Hears of all events of the app, but only as long as the box is open."""
        kind = event.type()
        if watched is self._field:
            if kind == QEvent.Type.ShortcutOverride:
                event.setAccepted(not self._is_for_window(event))   # one for the field is no shortcut
                return True
            if kind == QEvent.Type.KeyPress and self._take_key(event.key()):
                return True
            if kind == QEvent.Type.Wheel:
                QApplication.sendEvent(self._list.viewport(), event)
                return True
            if kind == QEvent.Type.FocusOut:
                self.close_box()
        elif watched is self._over and kind == QEvent.Type.Resize:
            self._fit()
        if (kind in _CLOSING and isinstance(watched, QWidget)
                and watched is not self and not self.isAncestorOf(watched)):
            self.close_box()
        return super().eventFilter(watched, event)

    def _take_key(self, key: int) -> bool:
        """The keys that are about the list. False for one that is about the text."""
        if key == Qt.Key.Key_Escape:
            self.close_box()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._choose(self._list.currentItem())
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self._list.count():
            row = self._list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
            self._list.setCurrentRow(max(0, min(row, self._list.count() - 1)))
        else:
            return False
        return True
