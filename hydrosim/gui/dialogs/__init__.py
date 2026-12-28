"""
What the details panel and the windows have in common: the box for a number, the buttons and the red reason.
"""
from __future__ import annotations

import re

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QDoubleSpinBox, QLabel, QPushButton, QToolButton

from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import (
    ERR_DARK, ON_ACCENT, SEL_BLUE, SEL_BLUE_HOVER, SEL_BLUE_OFF, SEL_TINT,
)

COMMON_UNITS = ["-", "m3", "m3/s", "mm", "mm/day", "m", "km2",
                "ML", "ML/day", "m2", "s/m^(1/3)", "°C", "kPa"]


def number_text(value) -> str:
    """
    A number as text, with all its digits: 80 for 80.0 as well as for 80, because
    an undo turns the one into the other.
    """
    return str(value).removesuffix(".0")


class NumberBox(QDoubleSpinBox):
    """
    A box for a number of the model. It shows the number rounded to its decimals and
    limited to its range, but gives back exactly the old one until the user changes it.

    Use number(), not value(), for every check of the input and to store it. It is the
    old number, untouched, as long as the user has not changed the box, and what the
    box shows as soon as the user did, also if they entered what it showed already.
    valueChanged comes with every change of number().
    """

    def __init__(self, number: float, decimals: int, lowest: float, highest: float):
        super().__init__()
        self.setDecimals(decimals)
        self.setRange(lowest, highest)
        self.setValue(number)
        self._old_number: float | None = number   # None once the box was changed
        self.valueChanged.connect(self._forget_old_number)
        self.lineEdit().textEdited.connect(self._on_typed)

    def number(self) -> float:
        return self.value() if self._old_number is None else self._old_number

    def keyPressEvent(self, event) -> None:
        # With keyboard tracking, Qt sends valueChanged for every Enter, also if nothing
        # was changed. Without it, only if there is a change to tell.
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        self.setKeyboardTracking(not is_enter)
        super().keyPressEvent(event)
        self.setKeyboardTracking(True)

    def _forget_old_number(self) -> None:
        self._old_number = None

    def _on_typed(self) -> None:
        # Qt sends no valueChanged if the text that was typed has the value shown before
        if self._old_number is not None:
            self.valueChanged.emit(self.value())


def ok_and_cancel() -> tuple[QPushButton, QPushButton]:
    """The two buttons at the bottom of a dialog."""
    cancel = QPushButton("Cancel")
    cancel.setFixedSize(80, 34)
    ok = QPushButton("OK")
    ok.setFixedSize(80, 34)
    ok.setStyleSheet(
        f"QPushButton {{ background: {SEL_BLUE}; border: 1px solid {SEL_BLUE}; "
        f"border-radius: 6px; color: {ON_ACCENT}; font-weight: 600; font-size: 13px; }}"
        f"QPushButton:hover {{ background: {SEL_BLUE_HOVER}; border-color: {SEL_BLUE_HOVER}; }}"
        f"QPushButton:disabled {{ background: {SEL_TINT}; border-color: {SEL_TINT}; color: {SEL_BLUE_OFF}; }}"
    )
    return ok, cancel


class PanelButton(QToolButton):
    """
    A command as a button of the details panel. A click leaves the keyboard where it is, and the Tab
    key gives it.
    """

    def __init__(self, command: QAction):
        super().__init__()
        self.setFont(theme.font(13))
        self.setIconSize(QSize(16, 16))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setDefaultAction(command)


class RedReason(QLabel):
    """Why a value cannot be set, in as many lines as that needs."""

    def __init__(self):
        super().__init__()
        self.setFont(theme.font(12))
        self.setStyleSheet(f"color: {ERR_DARK};")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def show_reason(self, reason: str) -> None:
        self.setText(self.breakable(reason))

    @staticmethod
    def breakable(text: str) -> str:
        """For a label, which breaks a line only between words. A name can be longer than a line."""
        return re.sub(r"(\S{16})(?=\S)", "\\1\u200b", text)
