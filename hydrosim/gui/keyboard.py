"""Who gets the keyboard when the part of the window that has it goes away."""
from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QWidget


class LeavesKeyboard(QWidget):
    """
    A part of the window with buttons that can go off or be hidden while they have the keyboard, or
    that is hidden itself. `keyboard_left` says that this has happened. Whoever hears it takes the
    keyboard: the next button must not get it, or a key that is pressed twice would run that
    command too.
    """

    keyboard_left = pyqtSignal()

    def focusNextPrevChild(self, forward: bool) -> bool:
        """Qt asks for the next widget after a Tab key, and also when the one with the keyboard cannot keep it."""
        holder = self.window().focusWidget()
        if holder is None or (holder.isEnabled() and holder.isVisible()):
            return super().focusNextPrevChild(forward)
        self.keyboard_left.emit()
        return self.window().focusWidget() is not holder
