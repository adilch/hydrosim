"""Property dialog for Expression elements — with syntax highlighting."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QSyntaxHighlighter, QTextCursor, QTextDocument
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QPushButton, QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from hydrosim.gui.dialogs import BaseElementDialog
from hydrosim.gui.dialogs.formula_text import FormulaWords
from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import (
    APP_BG, BORDER_SUBTLE, CHIP_BG, CHIP_BORDER, ERR_RED, ERR_TINT, OK_DARK, OK_TINT, SURFACE_QUIET,
    TEXT_PRIMARY, TEXT_SECONDARY,
)
from hydrosim.model import editing
from hydrosim.model.elements.expression import Expression
from hydrosim.engine.parser import MOST_CHARACTERS, ExpressionParser

_RESULT_SHAPE = "border-radius: 12px; padding: 4px 12px; "

# ── Syntax highlighter ────────────────────────────────────────────────────────

class _FormulaHighlighter(QSyntaxHighlighter):
    """The colours of a formula of any number of lines. One that is too long has none."""

    def __init__(self, doc: QTextDocument, words: FormulaWords):
        super().__init__(doc)
        self._words = words
        self._has_colours = not self._is_too_long()
        doc.contentsChanged.connect(self._follow_length)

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


# ── Expression Dialog ─────────────────────────────────────────────────────────

class ExpressionDialog(BaseElementDialog):
    """`insert` is a name to begin with at the end of the formula, as if the user had just chosen it."""

    def __init__(self, element: Expression, graph, parent=None, insert: str = ""):
        self._name_field  = None
        self._name_err    = None
        self._formula_edit = None
        self._words = FormulaWords(graph, element)
        super().__init__(element, graph, parent, min_width=580)
        self.resize(580, 520)
        if insert:
            self._formula_edit.moveCursor(QTextCursor.MoveOperation.End)
            self._insert_ref(f" {insert}" if self._formula() else insert)

    def _build_body(self) -> QWidget:
        w, lay = self._body_layout()

        # Name + Output Units (2-col)
        row = QHBoxLayout(); row.setSpacing(12)
        nc = QVBoxLayout(); nc.addWidget(self._field_label("Name"))
        self._name_field = QLineEdit(self.element.name)
        nc.addWidget(self._name_field); row.addLayout(nc)
        uc = QVBoxLayout(); uc.addWidget(self._field_label("Output Units"))
        self._units_field = QLineEdit(self.element.output_units)
        uc.addWidget(self._units_field); row.addLayout(uc)
        lay.addLayout(row)
        self._name_err = self._error_label()
        lay.addWidget(self._name_err)

        # Description
        lay.addWidget(self._field_label("Description"))
        self._desc_field = QLineEdit(self.element.description)
        lay.addWidget(self._desc_field)

        # Formula editor
        lay.addWidget(self._field_label("Formula"))
        editor_wrap = QWidget()
        editor_wrap.setStyleSheet(
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 8px; background: {SURFACE_QUIET};"
        )
        ewl = QVBoxLayout(editor_wrap); ewl.setContentsMargins(0,0,0,0); ewl.setSpacing(0)
        ewl.setSizeConstraint(QLayout.SizeConstraint.SetMaximumSize)    # no higher than what is in it

        # Gutter bar
        gutter = QLabel("ƒ(x)  ·  expression")
        gutter.setFont(theme.font(13))
        gutter.setStyleSheet(
            f"color: {TEXT_SECONDARY}; background: {APP_BG}; "
            f"border-bottom: 1px solid {BORDER_SUBTLE}; padding: 6px 12px; border-radius: 8px 8px 0 0;"
        )
        gutter.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        ewl.addWidget(gutter)

        self._formula_edit = QTextEdit()
        self._formula_edit.setPlainText(self.element.formula)
        self._old_formula = self._formula()
        self._formula_edit.setFont(theme.font(13, mono=True))
        self._formula_edit.setMinimumHeight(90)
        self._formula_edit.setMaximumHeight(150)
        # It takes the room that is left, but asks for no more than its minimum. Or it would
        # grow, and push the rest down, as soon as a label below it has text that wraps.
        self._formula_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self._formula_edit.setStyleSheet(
            f"border: none; background: {SURFACE_QUIET}; padding: 10px 14px; border-radius: 0 0 8px 8px;"
        )
        ewl.addWidget(self._formula_edit)
        lay.addWidget(editor_wrap, 1)

        # Apply syntax highlighting
        self._highlighter = _FormulaHighlighter(
            self._formula_edit.document(), self._words
        )

        # Validation error label
        self._formula_err = self._error_label()
        lay.addWidget(self._formula_err)

        # Available elements chips
        lay.addWidget(self._field_label("Available Elements  (click to insert)"))
        chips_w = QWidget()
        self._chips_layout = _FlowLayout(chips_w)
        self._chips_layout.setSpacing(6)
        self._build_chips()
        lay.addWidget(chips_w)

        # Test button + result
        test_row = QHBoxLayout(); test_row.setSpacing(10)
        self._test_btn = QPushButton("Test at t=0")
        self._test_btn.setProperty("compact", True)
        self._test_btn.clicked.connect(self._run_test)
        test_row.addWidget(self._test_btn, 0, Qt.AlignmentFlag.AlignTop)
        self._test_result = QLabel()
        self._test_result.setFont(theme.font(15))
        self._test_result.setMinimumWidth(1)    # or a long reason would push the form sideways
        test_row.addWidget(self._test_result, 1, Qt.AlignmentFlag.AlignTop)
        test_row.addStretch()
        # The button is as high as the first line. There is room for two lines from the
        # start, so that a result moves nothing. Some of it is taken from the margin, so
        # that both lines can be seen in the lowest window too.
        self._test_result.setStyleSheet(_RESULT_SHAPE)
        self._test_result.setText("1")
        self._test_btn.setMinimumHeight(self._test_result.sizeHint().height())
        self._test_result.setText("1\n2")
        test_row.addStrut(self._test_result.sizeHint().height())
        self._test_result.clear()
        left, top, right, bottom = lay.getContentsMargins()
        lay.setContentsMargins(left, top, right, bottom // 4)
        lay.addLayout(test_row)
        lay.addStretch()

        # Wiring
        self._name_field.textChanged.connect(self._run_validation)
        self._formula_edit.textChanged.connect(self._run_validation)
        return w

    def _build_chips(self) -> None:
        for ref in self._words.references:
            self._add_chip(ref)

    def _add_chip(self, ref: str) -> None:
        btn = QPushButton(ref)
        btn.setStyleSheet(
            f"QPushButton {{ background: {CHIP_BG}; border: 1px solid {CHIP_BORDER}; "
            f"border-radius: 12px; padding: 4px 10px; color: {TEXT_PRIMARY}; }}"
            f"QPushButton:hover {{ background: {CHIP_BORDER}; }}"
        )
        btn.clicked.connect(lambda _, r=ref: self._insert_ref(r))
        self._chips_layout.addWidget(btn)

    def _insert_ref(self, ref: str) -> None:
        cursor = self._formula_edit.textCursor()
        cursor.insertText(ref)
        self._formula_edit.setFocus()

    def _formula(self) -> str:
        return self._formula_edit.toPlainText().strip()

    def _run_test(self) -> None:
        formula = self._formula()
        if not formula:
            return
        try:
            # Simple evaluation with 0 for all inputs
            inputs = {ref: 0.0 for ref in ExpressionParser.extract_references(formula)}
            parser = ExpressionParser(formula, {k.lower(): k for k in inputs})
            val = parser.evaluate(inputs, t=0.0, dt=1.0)
            self._show_result(f"= {val:.6g}  {self._units_field.text()}",
                              f"background: {OK_TINT}; color: {OK_DARK}; font-weight: 600;")
        except Exception as exc:
            self._show_result(f"Error: {exc}", f"background: {ERR_TINT}; color: {ERR_RED};")

    def _show_result(self, text: str, look: str) -> None:
        """In one line if there is room for it, and else in as many as it needs."""
        result = self._test_result
        result.setStyleSheet(_RESULT_SHAPE + look)
        result.setText(text)
        result.setWordWrap(False)
        result.setMaximumWidth(result.sizeHint().width())   # that of one line
        result.setWordWrap(True)
        # It gets its place, and the form its height, before the form can scroll to it
        self._body_widget.layout().activate()
        QApplication.sendPostedEvents(self._scroll.viewport(), QEvent.Type.LayoutRequest)
        self._scroll.ensureWidgetVisible(result, 0, 0)

    def _validate(self) -> list[str]:
        errors = []
        if self._name_field is None:
            return errors
        e = self._validate_name(self._name_field.text().strip())
        if e:
            errors.append(e); self._show_error(self._name_err, e)
        else:
            self._show_error(self._name_err, "")

        formula = self._formula()
        problem = (editing.formula_problem(self.graph, self.element.id, formula)
                   or editing.unknown_names(self.graph, formula))
        self._show_error(self._formula_err, problem)
        # A formula that is left alone is no reason to refuse the other changes
        if problem and formula != self._old_formula:
            errors.append(problem)
        return errors

    def apply_changes(self) -> None:
        # The formula first, because _validate() checked it under the old name.
        # Neither can be refused any more, so OK changes everything or nothing.
        if self._formula() != self._old_formula:
            editing.set_formula(self.graph, self.element.id, self._formula())
        self.removed_links += editing.rename(self.graph, self.element.id, self._name_field.text().strip())
        self.element.description  = self._desc_field.text().strip()
        self.element.output_units = self._units_field.text().strip() or "-"
        self.element._define_ports()   # ports repeat the units


# ── Minimal flow layout (no Qt5Compat dependency) ─────────────────────────────

class _FlowLayout:
    """Wraps widgets in a flow — simple implementation using QHBoxLayout rows."""

    ROW_WIDTH = 520   # what the dialog has room for at its default size

    def __init__(self, parent: QWidget):
        self._parent = parent
        self._outer  = QVBoxLayout(parent)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(4)
        self._current_row: QHBoxLayout | None = None
        self._row_width = 0

    def setSpacing(self, s: int) -> None:
        self._outer.setSpacing(s)

    def addWidget(self, w: QWidget) -> None:
        w.setMaximumWidth(self.ROW_WIDTH)   # one with a very long text is cut
        width = min(w.sizeHint().width(), self.ROW_WIDTH) + 6
        if self._current_row is None or self._row_width + width > self.ROW_WIDTH + 6:
            self._current_row = QHBoxLayout()
            self._current_row.setSpacing(6)
            self._current_row.setContentsMargins(0,0,0,0)
            self._outer.addLayout(self._current_row)
            self._row_width = 0
        self._current_row.addWidget(w)
        self._row_width += width
