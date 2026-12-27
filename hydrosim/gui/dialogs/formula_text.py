"""
Formulas in the property dialogs: the colours of their parts, and a line to type one in
that offers the names of the other elements.
"""
from __future__ import annotations

import html
import re
from collections.abc import Iterator

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QPointF, QRect, QRegularExpression, Qt
from PyQt6.QtGui import (
    QColor, QFontInfo, QFontMetrics, QInputMethodEvent, QPainter, QPalette, QTextCharFormat, QTextFormat,
    QTextLayout, QTextLine,
)
from PyQt6.QtWidgets import QCompleter, QLineEdit, QStyleOptionViewItem, QWidget

from hydrosim.engine.parser import MOST_CHARACTERS, SAFE_FUNCTIONS
from hydrosim.gui.keyboard import is_key_of_field
from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import SYNTAX_ELEM, SYNTAX_FN, SYNTAX_NUM, SYNTAX_OP
from hydrosim.model.base import ElementBase
from hydrosim.model.graph import ModelGraph


class FormulaWords:
    """
    The names that a formula of an element can use, and the colours of its parts. Without
    a model there are no names.
    """

    def __init__(self, graph: ModelGraph | None, element: ElementBase):
        others = [el for el in graph.elements.values() if el.id != element.id] if graph else []
        # As a formula names them: "Rain", but "Weir.Town" if there are several outputs
        self.references = [
            f"{el.name}.{port}" if len(el.output_ports) > 1 else el.name
            for el in others for port in el.output_ports]

        self._rules = [
            (QRegularExpression(r"\b\d+\.?\d*([eE][+-]?\d+)?\b"), _format(SYNTAX_NUM, bold=True)),
            (QRegularExpression(rf"\b({'|'.join(SAFE_FUNCTIONS)})\b"), _format(SYNTAX_FN, bold=True)),
            (QRegularExpression(r"[\+\-\*\/\>\<\=\!\^\(\)]"), _format(SYNTAX_OP)),
        ]
        if others:
            names = QRegularExpression(
                rf"\b({'|'.join(re.escape(el.name) for el in others)})\b",
                QRegularExpression.PatternOption.CaseInsensitiveOption)
            self._rules.append((names, _format(SYNTAX_ELEM, bold=True)))

    def coloured_parts(self, text: str) -> Iterator[tuple[int, int, QTextCharFormat]]:
        """
        The start, the length and the look of each part with a colour. Of two for the same
        letters the later one counts. A formula that is too long has none, because a box
        would need seconds for each key to lay them out.
        """
        if len(text) > MOST_CHARACTERS:
            return
        for regex, look in self._rules:
            matches = regex.globalMatch(text)
            while matches.hasNext():
                match = matches.next()
                yield match.capturedStart(), match.capturedLength(), look


def _format(colour: str, bold: bool = False) -> QTextCharFormat:
    look = QTextCharFormat()
    look.setForeground(QColor(colour))
    if bold:
        look.setFontWeight(700)
    return look


def formula_tooltip(text: str) -> str:
    """All of a formula, for a box or a cell that has no room for it. "" if there is none."""
    if not text.strip():
        return ""
    return f"<p style='white-space: pre-wrap'>{html.escape(text[:MOST_CHARACTERS])}</p>"


# ── A line to type in ─────────────────────────────────────────────────────────

class FormulaLine(QLineEdit):
    """
    One line with a formula in its colours. While a name is typed, a list offers those that
    begin like it. Down and Up choose one, and Enter, Tab or a click put it in. As long as
    nothing is chosen, Enter and Tab do the same as without the list. Escape closes it.
    """

    _WORD = re.compile(r"(?<![\w.])[A-Za-z_]\w*(\.\w*)?$")

    def __init__(self, words: FormulaWords, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setFont(theme.font(13, mono=True))
        self._words = words
        self._offer = QCompleter(words.references, self)
        self._offer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        # Not setCompleter(), which would replace the whole formula
        self._offer.setWidget(self)
        self._offer.activated[str].connect(self._put_in)
        self._offer.popup().installEventFilter(self)
        self.textChanged.connect(self._on_text)
        self.textEdited.connect(self._offer_names)
        self.setText(text)
        self._on_text(text)

    def set_words(self, words: FormulaWords) -> None:
        """Take the names and colours of the model as it is now."""
        if words.references != self._words.references:
            self._offer.model().setStringList(words.references)
        self._words = words
        self._on_text(self.text())

    def eventFilter(self, popup: QObject, event: QEvent) -> bool:
        """The keys while the list is open, which gets them all."""
        if is_key_of_field(event, self, popup):
            return True
        if event.type() != QEvent.Type.KeyPress or event.key() not in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Escape):
            return super().eventFilter(popup, event)
        chosen = popup.currentIndex()
        popup.hide()
        if event.key() == Qt.Key.Key_Escape:
            pass
        elif chosen.isValid():
            self._put_in(chosen.data())
        else:
            QCoreApplication.sendEvent(self, event)
        return True

    def close_list(self) -> None:
        """Close the list, if it is open, and put in the name that is chosen."""
        popup = self._offer.popup()
        if popup.isVisible():
            chosen = popup.currentIndex()
            popup.hide()
            if chosen.isValid():
                self._put_in(chosen.data())

    def _word(self) -> str:
        """The part of a name on the left of the cursor, unless the cursor is within a word."""
        before, after = self.text()[:self.cursorPosition()], self.text()[self.cursorPosition():]
        word = self._WORD.search(before)
        return word[0] if word and not re.match(r"[\w.]", after) else ""

    def _offer_names(self) -> None:
        word, offer = self._word(), self._offer
        offer.setCompletionPrefix(word)
        count = offer.completionCount() if word else 0
        if not count or (count == 1 and offer.currentCompletion().lower() == word.lower()):
            offer.popup().hide()
            return
        popup = offer.popup()
        popup.setCurrentIndex(offer.completionModel().index(-1, 0))      # nothing is chosen
        below = self.cursorRect()
        below.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 8)
        offer.complete(below)

    def _put_in(self, name: str) -> None:
        length = len(self._word())
        self.setSelection(self.cursorPosition() - length, length)
        self.insert(name)

    def _on_text(self, text: str) -> None:
        """
        A line takes colours only from an input method, which is what a keyboard for Chinese
        uses to mark letters. So this sends what such a one would, without any letters. It
        ignores a look that is not wrapped as a plain QTextFormat.
        """
        self.setToolTip(formula_tooltip(text))
        start  = self.cursorPosition()
        colour = QInputMethodEvent.AttributeType.TextFormat
        QCoreApplication.sendEvent(self, QInputMethodEvent("", [
            QInputMethodEvent.Attribute(colour, at - start, length, QTextFormat(look))
            for at, length, look in self._words.coloured_parts(text)]))


# ── A cell of a table ─────────────────────────────────────────────────────────

def paint_formula(
    painter: QPainter, cell: QStyleOptionViewItem, room: QRect, words: FormulaWords
) -> None:
    """Draw the text of a cell in its colours, on one line. Dots stand for what has no room."""
    font = theme.font(QFontInfo(cell.font).pixelSize(), mono=True)

    def laid_out(text: str) -> tuple[QTextLayout, QTextLine]:
        layout, parts = QTextLayout(text, font), []
        for start, length, look in words.coloured_parts(text):
            part = QTextLayout.FormatRange()
            part.start, part.length, part.format = start, length, look
            parts.append(part)
        layout.setFormats(parts)
        layout.beginLayout()
        line = layout.createLine()
        layout.endLayout()
        return layout, line

    # Longer than any cell is wide, but not so long that it takes time
    text = " ".join(cell.text[:500].split("\n"))
    layout, line = laid_out(text)
    if line.naturalTextWidth() > room.width():
        dots = "…"
        end  = line.xToCursor(room.width() - QFontMetrics(font).horizontalAdvance(dots),
                              QTextLine.CursorPosition.CursorOnCharacter)
        layout, line = laid_out(text[:end] + dots)
    painter.setPen(cell.palette.color(QPalette.ColorRole.Text))
    layout.draw(painter, QPointF(room.x(), room.y() + (room.height() - line.height()) / 2))
