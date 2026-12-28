"""What the user can do in the window: each command with its word, its icon, its keys and its tooltip."""
from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import QObject
from PyQt6.QtGui import QAction, QKeySequence

from hydrosim.gui import icons


class Command(QAction):
    """
    An action with an icon whose tooltip says what it does or, while it is off, why it is off.

    `key` stands in the tooltip for a key that is no shortcut, because another part of the window
    takes it, such as the canvas. Otherwise the first shortcut stands there.
    """

    def __init__(self, parent: QObject | None, text: str, icon: str, tip: str,
                 shortcuts: Sequence[str] = (), key: str = ""):
        super().__init__(icons.icon(icon), text, parent)
        self.tip = tip          # what it does, also while the tooltip says why it is off
        self.why_off = ""       # the reason given to set_available(), empty while the command is on
        self._key = key or next(iter(shortcuts), "")
        self.setShortcuts([QKeySequence(shortcut) for shortcut in shortcuts])
        self.set_available(True)

    def set_available(self, on: bool, reason: str = "") -> None:
        """Switch the command on, or off for this reason, a sentence that the user can read."""
        self.setEnabled(on)
        self.why_off = "" if on else reason
        heading = f"{self.text()} ({self._key})" if self._key else self.text()
        self.setToolTip(f"{heading}\n{self.why_off or self.tip}")
