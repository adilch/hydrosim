"""The box that adds an element at a place of the canvas: a field to type in, and the elements under it."""
from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QIcon, QKeySequence
from PyQt6.QtWidgets import QListWidgetItem, QWidget

from hydrosim.gui import catalogue
from hydrosim.gui.pick_box import PickBox
from hydrosim.gui.styles.theme import ADD_BOX_H, ADD_BOX_ICON, ADD_BOX_W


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


class AddBox(PickBox):
    """
    Opens at a place of a part of the window, such as the canvas, with all the elements. What is
    `chosen` is the type of the element, as the catalogue names it.
    """

    def __init__(self, parent: QWidget, over: QWidget, keys: Sequence[QKeySequence]):
        """`keys` are those of the search, which opens from here too."""
        super().__init__(parent, over, "Type a name or a kind", "Element to add", "Elements",
                         "No element matches '{}'.", keys)
        self._place = QPoint()

    def open_at(self, place: QPoint) -> None:
        """
        Open with the upper left corner at this place of the parent or, near the edges of the part
        that it lies over, as close as there is room for the box at its full height.
        """
        self._place = place
        self._open()

    def _add_rows(self, text: str) -> None:
        for entry in matching(text):
            row = QListWidgetItem(QIcon(entry.pixmap(ADD_BOX_ICON)), entry.label, self._list)
            row.setData(Qt.ItemDataRole.UserRole, entry.type_name)

    def _largest(self) -> QSize:
        return QSize(ADD_BOX_W, ADD_BOX_H)

    def _place_in(self, room: QRect, most: QSize) -> QPoint:
        return QPoint(max(room.left(), min(self._place.x(), room.right() + 1 - most.width())),
                      max(room.top(), min(self._place.y(), room.bottom() + 1 - most.height())))
