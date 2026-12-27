"""A short message at the pointer, such as why two elements cannot be linked."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from hydrosim.gui.styles.theme import POINTER_MESSAGE_GAP, POINTER_MESSAGE_W

_SHOWN_FOR = 4000       # in ms

# A key that is a shortcut only comes as the last of these
_PRESSES = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.KeyPress,
            QEvent.Type.ShortcutOverride}


class PointerMessage(QLabel):
    """
    Lies over a part of the window, such as the canvas, and looks like a tooltip. It goes by itself
    after a few seconds, or as soon as the user presses a key or a button of the mouse, which does
    what it always does.
    """

    def __init__(self, window: QWidget, over: QWidget):
        super().__init__(window)
        self._over = over
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._clock = QTimer(self)
        self._clock.setSingleShot(True)
        self._clock.setInterval(_SHOWN_FOR)
        self._clock.timeout.connect(self.vanish)
        self.hide()

    def show_at(self, place: QPoint, text: str) -> None:
        """Say this beside a place of the screen, and all of it within the part that it lies over."""
        self.setText(text)
        self.ensurePolished()
        self.setWordWrap(False)
        width = min(self.sizeHint().width(), POINTER_MESSAGE_W)
        self.setWordWrap(True)
        self.resize(width, self.heightForWidth(width))

        window = self.parentWidget()
        room, point = QRect(self._over.mapTo(window, QPoint()), self._over.size()), window.mapFromGlobal(place)
        x, y = point.x() + POINTER_MESSAGE_GAP, point.y() + POINTER_MESSAGE_GAP
        if y + self.height() > room.bottom() + 1:       # above the pointer
            y = point.y() - POINTER_MESSAGE_GAP - self.height()
        self.move(max(room.left(), min(x, room.right() + 1 - self.width())),
                  max(room.top(), min(y, room.bottom() + 1 - self.height())))
        self.raise_()
        self.show()
        self._clock.start()
        QApplication.instance().installEventFilter(self)

    def vanish(self) -> None:
        self._clock.stop()
        QApplication.instance().removeEventFilter(self)
        self.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in _PRESSES:
            self.vanish()
        return False
