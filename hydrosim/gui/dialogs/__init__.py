"""
Base dialog class shared by all element property dialogs.
"""
from __future__ import annotations

import re

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction, QTextLayout, QTextOption
from PyQt6.QtWidgets import (
    QDialog, QDoubleSpinBox, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget, QSizePolicy,
)

from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import (
    BORDER_SUBTLE, DIALOG_ICON_BG, ERR_DARK, ERR_RED, ON_ACCENT,
    PANEL_BG, SEL_BLUE, SEL_BLUE_HOVER, SEL_BLUE_OFF, SEL_TINT, SURFACE_ACTIVE, TEXT_PRIMARY, TEXT_SECONDARY,
)
from hydrosim.model import editing
from hydrosim.model.base import ElementBase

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


class _Reason(QLabel):
    """One error in the footer, in two lines at most. If cut, the tooltip has all of it."""

    def __init__(self):
        super().__init__()
        self._message = ""
        self.setFont(theme.font(13))
        self.setStyleSheet(f"color: {ERR_RED};")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def show_message(self, message: str) -> None:
        self._message = message
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        text   = " ".join(self._message.split())
        layout = QTextLayout(text, self.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        line = layout.createLine()
        line.setLineWidth(self.width())
        layout.endLayout()

        first, rest = text[:line.textLength()], text[line.textLength():]
        second = self.fontMetrics().elidedText(
            rest, Qt.TextElideMode.ElideRight, self.width())
        self.setText(f"{first.rstrip()}\n{second}" if rest else first)
        self.setToolTip(self._message if second != rest else "")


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


class BaseElementDialog(QDialog):
    """
    Modal property dialog for any element type.

    Layout:
        Header  (icon + title + subtitle + × close)
        ─────── 1px separator ───────────────────
        Body    (subclass fills this)
        ─────── 1px separator ───────────────────
        Footer  (first error | Cancel | OK)

    Subclasses must implement:
        _build_body() -> QWidget
        apply_changes() -> None    (all of the changes: _validate() found no errors)
        _validate() -> list[str]   (return error strings; empty = valid)

    The footer shows the first error, because the text beside the field can be out
    of sight in the scrolling body. An error that _validate() only passes to
    _show_error() is shown there as well, but does not disable OK.

    After OK, removed_links names the links that the change took with it, as
    "BlueReservoir.area → EvapLoss".
    """

    def __init__(
        self,
        element:   ElementBase,
        graph:     "ModelGraph",  # type: ignore
        parent:    QWidget | None = None,
        min_width: int = 480,
    ):
        super().__init__(parent)
        self.element   = element
        self.graph     = graph
        self._errors:  list[str] = []   # they disable OK
        self._shown_errors: list[str] = []   # beside the fields
        self.removed_links: list[str] = []

        self.setModal(True)
        self.setStyleSheet(
            f"QDialog {{ background: {PANEL_BG}; border-radius: 14px; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())
        root.addWidget(self._separator())

        # Scrollable body
        self._body_widget = self._build_body()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(self._body_widget)
        self._scroll = scroll
        root.addWidget(scroll, stretch=1)

        root.addWidget(self._separator())
        foot, self._ok_btn = self._build_footer()
        root.addWidget(foot)
        self._ok_btn.setDefault(True)   # or Enter would press the first button, which is ×

        # Wide enough for all the fields, so that the body never scrolls sideways
        self.setMinimumWidth(max(min_width, (
            self._body_widget.minimumSizeHint().width()
            + scroll.verticalScrollBar().sizeHint().width())))

        self._run_validation()

    # ── Header ────────────────────────────────────────────────────────────────

    def _build_header(self) -> QWidget:
        from hydrosim.gui import catalogue   # which imports the dialogs
        entry = catalogue.entry(type(self.element).__name__)
        self.setWindowTitle(f"{entry.label} — {self.element.name}")
        w = QWidget()
        w.setFixedHeight(64)
        w.setStyleSheet(f"background: {PANEL_BG};")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(20, 0, 16, 0)
        lay.setSpacing(12)

        # Icon container
        bg   = DIALOG_ICON_BG[self.element.category.value]
        icon_w = QWidget()
        icon_w.setFixedSize(34, 34)
        icon_w.setStyleSheet(
            f"background: {bg}; border-radius: 9px;"
        )
        icon_lay = QVBoxLayout(icon_w)
        icon_lay.setContentsMargins(7, 7, 7, 7)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(entry.pixmap(20))
        icon_lay.addWidget(icon_lbl)
        lay.addWidget(icon_w)

        # Title + subtitle
        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        title = QLabel(entry.label)
        title.setFont(theme.font(20))
        title.setStyleSheet(f"font-weight: 700; color: {TEXT_PRIMARY};")
        text_col.addWidget(title)
        sub = QLabel(self.element.name)
        sub.setFont(theme.font(15))
        sub.setStyleSheet(f"color: {TEXT_SECONDARY};")
        text_col.addWidget(sub)
        lay.addLayout(text_col)

        lay.addStretch()

        # × close button
        close_btn = QPushButton("×")
        close_btn.setFixedSize(28, 28)
        close_btn.setStyleSheet(
            f"QPushButton {{ border: none; background: transparent; "
            f"color: {TEXT_SECONDARY}; border-radius: 7px; }}"
            f"QPushButton:hover {{ background: {SURFACE_ACTIVE}; color: {TEXT_PRIMARY}; }}"
        )
        close_btn.clicked.connect(self.reject)
        lay.addWidget(close_btn)
        return w

    # ── Footer ────────────────────────────────────────────────────────────────

    def _build_footer(self) -> tuple[QWidget, QPushButton]:
        w = QWidget()
        w.setFixedHeight(52)
        w.setStyleSheet(f"background: {PANEL_BG};")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(20, 0, 20, 0)
        lay.setSpacing(10)
        self._reason = _Reason()
        lay.addWidget(self._reason, stretch=1)

        ok_btn, cancel_btn = ok_and_cancel()
        cancel_btn.clicked.connect(self.reject)
        lay.addWidget(cancel_btn)
        ok_btn.clicked.connect(self._on_ok)
        lay.addWidget(ok_btn)
        return w, ok_btn

    def _separator(self) -> QWidget:
        line = QWidget()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {BORDER_SUBTLE};")
        return line

    # ── Validation ────────────────────────────────────────────────────────────

    def _run_validation(self) -> None:
        """Run all validators; update OK button, footer and any inline error labels."""
        if self._is_gone():
            return
        self._shown_errors.clear()
        self._errors = self._validate()
        self._ok_btn.setEnabled(len(self._errors) == 0)
        self._reason.show_message(next(iter(self._errors + self._shown_errors), ""))

    def _validate(self) -> list[str]:
        """Override in subclasses. Return list of error strings."""
        return []

    def _validate_name(self, name: str) -> str:
        """Return error string or '' if valid."""
        return editing.name_problem(self.graph, name, self.element.id)

    # ── OK handler ────────────────────────────────────────────────────────────

    def _is_gone(self) -> bool:
        """True if the element was deleted while the dialog was open."""
        return self.element.id not in self.graph.elements

    def _on_ok(self) -> None:
        if self._is_gone():
            self.reject()
            return
        self._run_validation()
        if self._errors:
            return
        self.apply_changes()
        self.accept()

    # ── Subclass interface ────────────────────────────────────────────────────

    def _build_body(self) -> QWidget:
        raise NotImplementedError

    def apply_changes(self) -> None:
        raise NotImplementedError

    # ── Shared field builders ─────────────────────────────────────────────────

    @staticmethod
    def _field_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(theme.font(15))
        lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-weight: 600;")
        return lbl

    @staticmethod
    def _error_label() -> QLabel:
        lbl = QLabel()
        lbl.setFont(theme.font(13))
        lbl.setStyleSheet(f"color: {ERR_RED};")
        lbl.setVisible(False)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(1)   # or a long word would widen the body
        return lbl

    def _show_error(self, lbl: QLabel, msg: str) -> None:
        lbl.setText(msg)
        lbl.setVisible(bool(msg))
        if msg:
            self._shown_errors.append(msg)

    @staticmethod
    def _body_layout() -> tuple[QWidget, QVBoxLayout]:
        """A white padded widget with a VBox layout for body content."""
        w = QWidget()
        w.setStyleSheet(f"background: {PANEL_BG};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(14)
        return w, lay
