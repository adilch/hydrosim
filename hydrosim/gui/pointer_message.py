"""A short message at the pointer, such as why two elements cannot be linked."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from hydrosim.gui.styles.theme import POINTER_MESSAGE_GAP, POINTER_MESSAGE_W

_SHOWN_FOR = 4000       # in ms

# A key that is a shortcut only comes as the last of these
_PRESSES = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.KeyPress,
            QEvent.Type.ShortcutOverride}


class PointerMessage(QLabel):
    """
    Lies over the window and looks like a tooltip. It goes by itself after a few seconds, or as soon
    as the user presses a key or a button of the mouse, which does what it always does.
    """

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._clock = QTimer(self)
        self._clock.setSingleShot(True)
        self._clock.setInterval(_SHOWN_FOR)
        self._clock.timeout.connect(self.vanish)
        self.hide()

    def show_at(self, place: QPoint, text: str) -> None:
        """Say this beside a place of the screen, and all of it within the window."""
        self.setText(text)
        self.ensurePolished()
        self.setWordWrap(False)
        width = min(self.sizeHint().width(), POINTER_MESSAGE_W)
        self.setWordWrap(True)
        self.resize(width, self.heightForWidth(width))

        room, point = self.parentWidget().rect(), self.parentWidget().mapFromGlobal(place)
        x, y = point.x() + POINTER_MESSAGE_GAP, point.y() + POINTER_MESSAGE_GAP
        if y + self.height() > room.height():       # above the pointer
            y = point.y() - POINTER_MESSAGE_GAP - self.height()
        self.move(max(0, min(x, room.width() - self.width())), max(0, y))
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
