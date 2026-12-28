"""
The formula of an Expression in a box of several lines, with buttons that help to write it, and the
same box in a window of its own.
"""
from __future__ import annotations

import re
from itertools import pairwise

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut, QSyntaxHighlighter, QTextCursor, QTextDocument
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLayout, QLayoutItem, QVBoxLayout, QWidget

from hydrosim.engine.parser import MOST_CHARACTERS, ExpressionParser
from hydrosim.gui.commands import Command
from hydrosim.gui.dialogs import PanelButton, RedReason, ok_and_cancel
from hydrosim.gui.dialogs.formula_text import FormulaWords, OffersNames
from hydrosim.gui.dialogs.growing_box import GrowingBox, make_room
from hydrosim.gui.keyboard import ends_typing
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.elements import Expression
from hydrosim.model.graph import ModelGraph

_ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)
_CTRL  = Qt.KeyboardModifier.ControlModifier


def tested(formula: str, units: str, words: FormulaWords) -> tuple[str, bool]:
    """
    The value of a formula at t = 0 with 0 for every element, or why there is none, and whether it is a
    value. One that Enter refuses has none, such as one with a name that the model does not have.
    """
    try:
        inputs = {name: 0.0 for name in ExpressionParser.extract_references(formula)}
        parser = ExpressionParser(formula.strip(), {name.lower(): name for name in inputs})
        refused = words.why_refused("formula", formula)
        if refused:
            return refused, False
        return f"= {parser.evaluate(inputs, t=0.0, dt=1.0):.6g}  {units}", True
    except Exception as exc:
        return f"Error: {exc}", False


class FormulaHighlighter(QSyntaxHighlighter):
    """The colours of a formula of any number of lines. One that is too long has none."""

    def __init__(self, doc: QTextDocument, words: FormulaWords):
        super().__init__(doc)
        self._words = words
        self._has_colours = not self._is_too_long()
        doc.contentsChanged.connect(self._follow_length)

    def set_words(self, words: FormulaWords) -> None:
        """Take the names of the model as it is now."""
        self._words = words
        self.rehighlight()

    def _is_too_long(self) -> bool:
        return self.document().characterCount() - 1 > MOST_CHARACTERS   # it counts the end too

    def _follow_length(self) -> None:
        """At the limit all lines get or lose their colours, and not only the one that was edited."""
        if self._has_colours == self._is_too_long():
            self._has_colours = not self._has_colours
            self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        if self._is_too_long():
            return
        for start, length, look in self._words.coloured_parts(text):
            self.setFormat(start, length, look)


# ── The box ───────────────────────────────────────────────────────────────────

class _FormulaText(OffersNames, GrowingBox):
    """
    The text of a formula. Enter makes no new line in it. Line breaks that it is given stay as long as
    it is not changed, and one with a change has a space for each.
    """

    changed = pyqtSignal()      # the text, and not only its colours
    entered = pyqtSignal()      # Enter was pressed
    left    = pyqtSignal()      # for another part of the window

    def __init__(self, words: FormulaWords, rows: tuple[int, int] | None):
        super().__init__(rows)
        self._given = ""            # what it was given, and the same as the box writes it
        self._shown = self._last = ""
        self._was_entered = False   # it has had the keyboard, so that its cursor has a meaning
        self._asked_at: int | None = None       # where the list with all names was opened
        self.setObjectName("box")
        self.setAccessibleName("Formula")
        self.setFont(theme.font(13, mono=True))
        self._colours = FormulaHighlighter(self.document(), words)
        self.offer_names_of(words)
        self.textChanged.connect(self._on_text)

    def text(self) -> str:
        text = self.toPlainText()
        return self._given if text == self._shown else text.replace("\n", " ")

    def show_text(self, text: str) -> None:
        """Show another text. The cursor stays where it is, as far as that is possible."""
        at = self.textCursor().position()
        self._given = text
        if text != self.toPlainText():
            self.setPlainText(text)
            cursor = self.textCursor()
            cursor.setPosition(min(at, self.document().characterCount() - 1))
            if self._was_entered:
                self.setTextCursor(cursor)
        self._shown = self.toPlainText()
        self.document().clearUndoRedoStacks()       # from now on a change is a step of the model

    def set_words(self, words: FormulaWords) -> None:
        self.offer_names_of(words)
        self._colours.set_words(words)

    def insert(self, name: str) -> None:
        """
        Put a name in where the cursor is, or was last, in place of what is selected. If the box never
        had the keyboard, that is the end. Spaces set it apart from what is beside it.
        """
        self._begin_at_end()
        cursor, document = self.textCursor(), self.document()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        before = document.characterAt(start - 1) if start else " "
        after  = document.characterAt(end)          # at the end of a line it is a kind of space too
        cursor.beginEditBlock()
        cursor.insertText(name if before.isspace() or before in "([{" else f" {name}")
        behind_name = cursor.position()
        if not (after.isspace() or after in ")]}"):
            cursor.insertText(" ")
        cursor.endEditBlock()
        cursor.setPosition(behind_name)
        self.setTextCursor(cursor)

    def offer_all(self) -> None:
        """Open the list with all names at the cursor. What is typed then narrows it, and is no part of the text."""
        self.setFocus()
        self._asked_at = self.textCursor().selectionStart()
        self.offer_names(is_asked=True)

    def eventFilter(self, popup: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.key() in _ENTER and event.modifiers() & _CTRL:
            self.close_list()
            self.entered.emit()
            return True
        return super().eventFilter(popup, event)

    def keyPressEvent(self, event) -> None:
        if event.key() in _ENTER:
            if not event.isAutoRepeat():
                self.entered.emit()
            return
        before, at = self.toPlainText(), self.textCursor().position()
        super().keyPressEvent(event)
        if self.toPlainText() != before:
            self._offer_what_fits()
        elif self.textCursor().position() != at:
            self.hide_list()

    def inputMethodEvent(self, event) -> None:
        super().inputMethodEvent(event)
        if event.commitString():
            self._offer_what_fits()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if event.reason() != Qt.FocusReason.MouseFocusReason:       # a click says where
            self._begin_at_end()
        self._was_entered = True

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if ends_typing(event):
            self.left.emit()

    def insertFromMimeData(self, source: QMimeData) -> None:
        """What is pasted has no line breaks."""
        plain = QMimeData()
        plain.setText(re.sub(r"[\r\n\t\v\f\x85\u2028\u2029]+", " ", source.text().strip("\r\n")))
        super().insertFromMimeData(plain)

    def _on_text(self) -> None:
        text = self.toPlainText()
        if text != self._last:
            self._last = text
            self.changed.emit()

    def _begin_at_end(self) -> None:
        if not self._was_entered:
            self._was_entered = True
            self.moveCursor(QTextCursor.MoveOperation.End)

    def _offer_what_fits(self) -> None:
        """After a letter. The list with all names is over once it is closed, or left to the left."""
        if not self.is_list_open() or self.textCursor().position() < (self._asked_at or 0):
            self._asked_at = None
        self.offer_names(is_asked=self._asked_at is not None)

    # ── For the list ──────────────────────────────────────────────────────────

    def _word(self) -> str:
        if self._asked_at is None:
            return super()._word()
        cursor = self.textCursor()
        return "" if cursor.hasSelection() else self._between(self._asked_at, cursor.position())

    def _between(self, start: int, end: int) -> str:
        cursor = self.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        return cursor.selectedText()

    def _around_cursor(self) -> tuple[str, str]:
        at, block = self.textCursor().position(), self.textCursor().block()
        return self._between(block.position(), at), self._between(at, block.position() + block.length() - 1)

    def _place_of_cursor(self) -> QRect:
        return self.cursorRect().translated(self.viewport().pos())

    def _put_in(self, name: str) -> None:
        cursor, word = self.textCursor(), self._word()
        if word:
            cursor.setPosition(cursor.position() - len(word), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
        if self._asked_at is None:
            cursor.insertText(name)
        else:
            self._asked_at = None
            self.insert(name)


class FormulaBox(QWidget):
    """
    A formula with its colours, and below it the buttons "Insert name", "Test" and "Larger". A large
    one, in a window, has no "Larger" and is as high as there is room.
    """

    changed          = pyqtSignal()
    entered          = pyqtSignal()     # Enter was pressed
    committed        = pyqtSignal()     # the same, or the box was left
    larger_requested = pyqtSignal()

    def __init__(self, text: str, words: FormulaWords, units: str = "", is_large: bool = False):
        super().__init__()
        self._units, self._words = units, words
        self._text  = _FormulaText(words, None if is_large else theme.FORMULA_ROWS)
        self._text.show_text(text)
        self.setFocusProxy(self._text)
        self._insert = Command(self, "Insert name", "insert_name", "Choose the name of another element from a list")
        self._insert.triggered.connect(self._text.offer_all)
        test = Command(self, "Test", "test_formula",
                       "See what the formula gives at the start, with 0 for every element")
        test.triggered.connect(self._test)
        commands = [self._insert, test]
        if not is_large:
            commands.append(Command(self, "Larger", "larger", "Write the formula in a window with more room"))
            commands[-1].triggered.connect(self.larger_requested)
        self._answer = QLabel()
        self._answer.setObjectName("answer")
        self._answer.setFont(theme.font(12, bold=True))
        self._answer.setTextFormat(Qt.TextFormat.PlainText)
        self._answer.setWordWrap(True)
        self._answer.hide()

        self.buttons = [PanelButton(command) for command in commands]
        helps = _Rows(6)
        for button in self.buttons:
            helps.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._text, stretch=1)
        layout.addLayout(helps)
        layout.addWidget(self._answer)

        self._text.changed.connect(self._on_change)
        self._text.entered.connect(self.entered)
        self._text.entered.connect(self.committed)
        self._text.left.connect(self.committed)
        self._enable(words)

    def text(self) -> str:
        """The formula as it stands there."""
        return self._text.text()

    def show_text(self, text: str) -> None:
        """Show another formula, in place of what is typed. An answer that is shown is about that one then."""
        is_answered = not self._answer.isHidden()
        self._text.show_text(text)
        if is_answered:
            self._test()

    def insert(self, names: str) -> None:
        """Put a name in where the cursor was last, or else at the end."""
        self._text.insert(names)

    def close_list(self) -> None:
        """Close the list of names, if it is open, and put in the name that is chosen."""
        self._text.close_list()

    def set_words(self, words: FormulaWords) -> None:
        """Take the names and colours of the model as it is now. An answer that is shown follows it."""
        self._words = words
        self._text.set_words(words)
        self._enable(words)
        self._test_again()

    def set_units(self, units: str) -> None:
        """Those of what the formula gives."""
        if units != self._units:
            self._units = units
            self._test_again()

    def _enable(self, words: FormulaWords) -> None:
        self._insert.set_available(bool(words.references), "Add another element that gives a value first")

    def _on_change(self) -> None:
        self._answer.hide()
        make_room(self)
        self.changed.emit()

    def _test_again(self) -> None:
        if not self._answer.isHidden():
            self._test()

    def _test(self) -> None:
        said, is_value = tested(self.text(), self._units, self._words)
        self._answer.setStyleSheet(f"color: {theme.OK_DARK if is_value else theme.ERR_DARK};")
        self._answer.setText(RedReason.breakable(said))
        self._answer.show()
        make_room(self)


class _Rows(QLayout):
    """Buttons beside each other, in as many rows as they need."""

    def __init__(self, gap: int):
        super().__init__()
        self._gap = gap
        self._items: list[QLayoutItem] = []

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return max((place.bottom() + 1 for place in self._places(width)), default=0)

    def minimumSize(self) -> QSize:
        return QSize(max(item.sizeHint().width() for item in self._items), self._items[0].sizeHint().height())

    def sizeHint(self) -> QSize:
        width = sum(item.sizeHint().width() + self._gap for item in self._items) - self._gap
        return QSize(width, self._items[0].sizeHint().height())

    def setGeometry(self, room: QRect) -> None:
        super().setGeometry(room)
        for item, place in zip(self._items, self._places(room.width())):
            item.setGeometry(place.translated(room.topLeft()))

    def _places(self, width: int) -> list[QRect]:
        places, x, y = [], 0, 0
        for item in self._items:
            size = item.sizeHint()
            if x and x + size.width() > width:
                x, y = 0, y + size.height() + self._gap
            places.append(QRect(QPoint(x, y), size))
            x += size.width() + self._gap
        return places


# ── The window ────────────────────────────────────────────────────────────────

class FormulaWindow(QDialog):
    """
    The formula of an Expression in a large box. It begins with what is `typed` elsewhere, if that is
    given. The element stays as it is until OK, which sets the formula in one step and is off as long
    as it is not allowed.

    After OK, `is_changed` says whether the element has another formula now, and `removed_links` names
    the links that went with it, as "Weir.Town → Chart".
    """

    def __init__(self, element: Expression, graph: ModelGraph, parent: QWidget | None = None,
                 typed: str | None = None):
        super().__init__(parent)
        self.is_changed = False
        self.removed_links: list[str] = []
        self._element, self._graph = element, graph
        self._field = next(field for field in element.FIELDS if field.box)
        self._given = getattr(element, self._field.key)
        self.setWindowTitle(f"{element.name} — {self._field.label}")
        self.setModal(True)
        self.setStyleSheet(f"QDialog {{ background: {theme.PANEL_BG}; }}")

        self._box = FormulaBox(self._given if typed is None else typed, FormulaWords(graph, element),
                               element.output_units, is_large=True)
        self._box.changed.connect(self._check)
        self._box.entered.connect(self._on_ok)
        self._reason = RedReason()
        self._ok, cancel = ok_and_cancel()
        self._ok.setDefault(True)
        self._ok.setToolTip("OK (Ctrl+Enter)\nSet the formula and close the window")
        self._ok.clicked.connect(self._on_ok)
        cancel.clicked.connect(self.reject)
        ok_key = QShortcut(self)
        ok_key.setKeys([QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter")])
        ok_key.setAutoRepeat(False)
        ok_key.activated.connect(self._on_ok_key)

        ends = QHBoxLayout()
        ends.setSpacing(10)
        ends.addWidget(self._reason, stretch=1)
        ends.addWidget(cancel)
        ends.addWidget(self._ok)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)
        layout.addWidget(self._box, stretch=1)
        layout.addLayout(ends)
        for control, following in pairwise([self._box, *self._box.buttons, cancel, self._ok]):
            self.setTabOrder(control, following)
        self.resize(*theme.FORMULA_WINDOW)
        self._box.setFocus()
        self._check()

    def keyPressEvent(self, event) -> None:
        """Enter presses the button that has the keyboard, and not OK."""
        button = self.focusWidget()
        if event.key() in _ENTER and isinstance(button, PanelButton):
            button.click()
            return
        super().keyPressEvent(event)

    def _check(self) -> None:
        problem = editing.parameters_problem(self._graph, self._element.id, {self._field.key: self._box.text()})
        self._reason.show_reason(problem)
        self._ok.setEnabled(not problem)

    def _on_ok_key(self) -> None:
        self._box.close_list()
        self._on_ok()

    def _on_ok(self) -> None:
        if not self._ok.isEnabled():
            return
        formula = self._box.text()
        if formula != self._given:
            self.removed_links = editing.set_parameters(self._graph, self._element.id, {self._field.key: formula})
            self.is_changed = True
        self.accept()
