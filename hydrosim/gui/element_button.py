"""The buttons of the Build tab: each adds an element of its type to the model."""
from __future__ import annotations

from PyQt6.QtCore import QMimeData, QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QCursor, QDrag, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget

from hydrosim.gui import catalogue, icons
from hydrosim.gui.canvas.view import ELEMENT_MIME
from hydrosim.gui.ribbon import RibbonButton
from hydrosim.gui.styles import theme


class ElementButton(RibbonButton):
    """
    An element of the catalogue. A click, the space bar and the entry of the button in a menu ask
    for a new one with `add_requested`. The mouse can also drag it to the canvas: HydroView says
    where it was dropped.
    """

    add_requested = pyqtSignal(str)     # the type, as the catalogue names it

    def __init__(self, entry: catalogue.Entry):
        super().__init__(QAction(icons.icon(entry.icon, entry.colour), entry.label))
        self.entry = entry
        self._held_at: QPoint | None = None     # where the mouse was pressed, until that is a drag
        self.action.setParent(self)
        self.action.setToolTip(entry.description)
        self.action.triggered.connect(lambda: self.add_requested.emit(entry.type_name))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._held_at = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        """The second click of a double click adds nothing. For Qt it is a press like any other."""
        self._held_at = None

    def mouseMoveEvent(self, event) -> None:
        if not event.buttons() & Qt.MouseButton.LeftButton:
            super().mouseMoveEvent(event)
        elif self._held_at is not None:     # else a drag is over, and Qt would take the button as pressed again
            way = event.position().toPoint() - self._held_at
            if way.manhattanLength() < QApplication.startDragDistance():
                super().mouseMoveEvent(event)
            else:
                self._drag()

    def _drag(self) -> None:
        """Until the mouse lets go or Escape is pressed. The button looks as if nothing was done with it."""
        held_at, self._held_at = self._held_at, None
        self.setDown(False)         # and so letting go is no click
        self.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
        self.update()

        data = QMimeData()
        data.setData(ELEMENT_MIME, self.entry.type_name.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(data)
        drag.setPixmap(self._picture())
        drag.setHotSpot(held_at)
        drag.exec(Qt.DropAction.CopyAction)

        # Nobody has told the button where the mouse went meanwhile
        is_here = self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        self.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, is_here)
        self.update()

    def _picture(self) -> QPixmap:
        """The button, half transparent."""
        scale  = self.devicePixelRatioF()
        button = QPixmap(self.size() * scale)
        button.setDevicePixelRatio(scale)
        button.fill(QColor(theme.PANEL_BG))
        self.render(button, flags=QWidget.RenderFlag.DrawChildren)
        picture = QPixmap(button.size())
        picture.setDevicePixelRatio(scale)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setOpacity(0.5)
        painter.drawPixmap(0, 0, button)
        painter.end()
        return picture
