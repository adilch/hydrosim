"""Who gets the keyboard when the part of the window that has it goes away, and who gets a key."""
from __future__ import annotations

from PyQt6.QtCore import QCoreApplication, QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QTextDocument
from PyQt6.QtWidgets import QLineEdit, QWidget


def is_undo_of_window(event: QEvent, typed_in: QLineEdit | QTextDocument) -> bool:
    """
    Whether a key in a field is the Undo or Redo of the window, as the field has nothing typed to take
    back or to bring again with it. Qt asks the field first, with an event of the type ShortcutOverride:
    if the field ignores that, the key goes to the window.
    """
    if event.type() != QEvent.Type.ShortcutOverride:
        return False
    return (event.matches(QKeySequence.StandardKey.Undo) and not typed_in.isUndoAvailable()
            or event.matches(QKeySequence.StandardKey.Redo) and not typed_in.isRedoAvailable())


def ends_typing(event: QEvent) -> bool:
    """Whether the user presses Enter in a box, or leaves it for another part of the window."""
    if event.type() == QEvent.Type.KeyPress:
        return event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
    # Another program or the menu of the box itself gives the keyboard back
    return event.type() == QEvent.Type.FocusOut and event.reason() not in (
        Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)


def is_key_of_field(event: QEvent, field: QWidget, words: QWidget) -> bool:
    """
    To ask for every event of a list of words that is open below a field. The list gets all keys, and
    no shortcut of the window works meanwhile. So it closes if the key is one, unless the field wants
    the key for itself: then this is True, and the key is no shortcut. Escape closes the list alone.
    """
    if event.type() != QEvent.Type.ShortcutOverride or event.key() == Qt.Key.Key_Escape:
        return False
    keys = QKeySequence(event.keyCombination())
    if not any(keys in command.shortcuts() for command in field.window().actions()):
        return False
    QCoreApplication.sendEvent(field, event)
    if not event.isAccepted():
        words.hide()
    return event.isAccepted()


class LeavesKeyboard(QWidget):
    """
    A part of the window with buttons that can go off or be hidden while they have the keyboard, or
    that is hidden itself. `keyboard_left` says that this has happened, or that the user is done
    there and pressed Escape. Whoever hears it takes the keyboard: the next button must not get it,
    or a key that is pressed twice would run that command too.
    """

    keyboard_left = pyqtSignal()

    def focusNextPrevChild(self, forward: bool) -> bool:
        """Qt asks for the next widget after a Tab key, and also when the one with the keyboard cannot keep it."""
        holder = self.window().focusWidget()
        if holder is None or (holder.isEnabled() and holder.isVisible()):
            return super().focusNextPrevChild(forward)
        self.keyboard_left.emit()
        return self.window().focusWidget() is not holder
