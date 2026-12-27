"""The box that adds an element at a place of the canvas: a field to type in, and the elements under it."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QPoint, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from hydrosim.gui import catalogue
from hydrosim.gui.keyboard import LeavesKeyboard
from hydrosim.gui.styles.theme import ADD_BOX_GAP, ADD_BOX_H, ADD_BOX_ICON, ADD_BOX_W

_PRESSES = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick}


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
    Lies over the window until an element is `chosen`, or until the user presses Escape, clicks
    elsewhere or takes the keyboard away. The field has the keyboard all the time.
    """

    chosen = pyqtSignal(str)        # the type of the element, as the catalogue names it

    def __init__(self, parent: QWidget):
        super().__init__(parent)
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
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.itemClicked.connect(self._choose)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(ADD_BOX_GAP, ADD_BOX_GAP, ADD_BOX_GAP, ADD_BOX_GAP)
        layout.setSpacing(ADD_BOX_GAP)
        layout.addWidget(self._field)
        layout.addWidget(self._list, stretch=1)
        self.hide()

    def open_at(self, place: QPoint) -> None:
        """Open with the upper left corner at this place of the parent or, near its edges, as close as there is room."""
        self._place = place
        self._field.clear()
        self._show_matching("")
        self._fit()
        self.show()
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
        room = self.parentWidget().rect()
        self.resize(min(ADD_BOX_W, room.width()), min(ADD_BOX_H, room.height()))
        self.move(max(0, min(self._place.x(), room.width() - self.width())),
                  max(0, min(self._place.y(), room.height() - self.height())))

    def _show_matching(self, text: str) -> None:
        self._list.clear()
        for entry in matching(text):
            row = QListWidgetItem(QIcon(entry.pixmap(ADD_BOX_ICON)), entry.label, self._list)
            row.setData(Qt.ItemDataRole.UserRole, entry.type_name)
        self._list.setCurrentRow(0)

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
            if kind == QEvent.Type.FocusOut:
                self.close_box()
        elif watched is self.parentWidget() and kind == QEvent.Type.Resize:
            self._fit()
        if (kind in _PRESSES and isinstance(watched, QWidget)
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
