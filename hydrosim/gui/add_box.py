"""The box that adds an element at a place of the canvas: a field to type in, and the elements under it."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from hydrosim.gui import catalogue
from hydrosim.gui.keyboard import LeavesKeyboard
from hydrosim.gui.styles.theme import ADD_BOX_GAP, ADD_BOX_H, ADD_BOX_ICON, ADD_BOX_W

_CLOSING = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel}     # outside the box


def matching(text: str) -> list[catalogue.Entry]:
    """
    The elements whose label, group or description has this text, in any case: first the labels
    that begin with it, then those that have it further on, then the groups, then the descriptions.
    """
    wanted = text.strip().casefold()

    def rank(entry: catalogue.Entry) -> int | None:
        label = entry.label.casefold()
        if label.startswith(wanted):
            return 0
        places = label, entry.group.casefold(), entry.description.casefold()
        return next((n for n, words in enumerate(places, start=1) if wanted in words), None)

    ranks = {entry: rank(entry) for entry in catalogue.ENTRIES}
    return sorted((entry for entry in catalogue.ENTRIES if ranks[entry] is not None), key=ranks.get)


class AddBox(LeavesKeyboard):
    """
    Lies over a part of the window, such as the canvas, until an element is `chosen`, or until the
    user presses Escape, clicks or turns the wheel elsewhere, or takes the keyboard away. The field
    has the keyboard all the time.
    """

    chosen = pyqtSignal(str)        # the type of the element, as the catalogue names it

    def __init__(self, parent: QWidget, over: QWidget):
        super().__init__(parent)
        self._over = over
        self._place = QPoint()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)     # else a click on its edge is one outside
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)

        self._field = QLineEdit()
        self._field.setPlaceholderText("Type a name or a kind")
        self._field.setAccessibleName("Element to add")
        self._field.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)   # it would take the keyboard
        self._field.textChanged.connect(self._show_matching)

        self._list = QListWidget()
        self._list.setAccessibleName("Elements")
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

    def open_at(self, place: QPoint) -> None:
        """
        Open with the upper left corner at this place of the parent or, near the edges of the part
        that it lies over, as close as there is room for the box at its full height.
        """
        self._place = place
        self.show()         # first, as the rows have their height only then
        self._field.clear()
        self._show_matching("")
        self.raise_()
        self._field.setFocus()
        QApplication.instance().installEventFilter(self)

    def close_box(self) -> None:
        """Close without adding anything. Nothing happens if it is closed."""
        if self.isHidden():
            return
        QApplication.instance().removeEventFilter(self)
        self.hide()
        # Qt does not ask for another widget while another program has the keyboard
        if self.window().focusWidget() is self._field:
            self.keyboard_left.emit()

    def _fit(self) -> None:
        """As high as the rows need. The corner is where the full height has room, so it stays while the user types."""
        room  = QRect(self._over.mapTo(self.parentWidget(), QPoint()), self._over.size())
        most  = QSize(ADD_BOX_W, ADD_BOX_H).boundedTo(room.size())
        rows  = sum(self._list.sizeHintForRow(n) for n in range(self._list.count()))
        below = rows + 2 * self._list.frameWidth() if rows else self._nothing.sizeHint().height()
        needed = self._field.sizeHint().height() + below + 3 * ADD_BOX_GAP
        self.setGeometry(max(room.left(), min(self._place.x(), room.right() + 1 - most.width())),
                         max(room.top(), min(self._place.y(), room.bottom() + 1 - most.height())),
                         most.width(), min(needed, most.height()))

    def _show_matching(self, text: str) -> None:
        self._list.clear()
        for entry in matching(text):
            row = QListWidgetItem(QIcon(entry.pixmap(ADD_BOX_ICON)), entry.label, self._list)
            row.setData(Qt.ItemDataRole.UserRole, entry.type_name)
        self._list.setCurrentRow(0)
        found = self._list.count() > 0
        self._list.setVisible(found)
        self._nothing.setVisible(not found)
        self._fit()
        self._say_nothing_matches(text)

    def _say_nothing_matches(self, text: str) -> None:
        """The sentence with this text, or with as much of it as there is room for."""
        sentence = "No element matches '{}'."
        self._nothing.setText(sentence.format(""))
        room = self.width() - 2 * ADD_BOX_GAP - self._nothing.sizeHint().width()
        shown = self._nothing.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, room)
        self._nothing.setText(sentence.format(shown))

    def _choose(self, row: QListWidgetItem | None) -> None:
        if row is None:
            return
        type_name = row.data(Qt.ItemDataRole.UserRole)
        self.close_box()
        self.chosen.emit(type_name)

    # ── What happens around it ────────────────────────────────────────────────

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Hears of all events of the app, but only as long as the box is open."""
        kind = event.type()
        if watched is self._field:
            if kind == QEvent.Type.ShortcutOverride:
                event.accept()      # every key is for the field, and none a shortcut of the window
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
