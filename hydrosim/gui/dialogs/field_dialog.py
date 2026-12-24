"""
The dialog of the elements that list their values as fields. The form draws whatever
fields there are; the dialog puts it in a window, below the name and the description.
"""
from __future__ import annotations

import copy
import sys
from collections.abc import Callable
from dataclasses import replace

from PyQt6.QtCore import QEvent, QSignalBlocker, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSizePolicy, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from hydrosim.gui.dialogs import COMMON_UNITS, BaseElementDialog, NumberBox, number_text
from hydrosim.gui.styles.theme import (
    FONT_MONO, FONT_UI, FORM_FIELD_GAP, FORM_LABEL_GAP, FORM_TABLE_ROW_H, FORM_TABLE_ROWS,
    PANEL_BG, TEXT_SECONDARY,
)
from hydrosim.model import editing
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field

Store = Callable[[object], None]    # takes the new value of a field


# ── The form ──────────────────────────────────────────────────────────────────

class FieldForm(QWidget):
    """
    The fields of an element, one below the other, for any width from 300 pixels. It
    does not change the element: values() has the present values, problem() says what
    is wrong with them, and `changed` is sent whenever the user changed one.

    A value stays exactly as it is until the user changes it, also one that its box
    shows rounded or cannot show at all, as a damaged file can hold.
    """

    changed = pyqtSignal()

    def __init__(self, element: FieldElement, parent: QWidget | None = None):
        super().__init__(parent)
        self._element = element
        self._values  = element.parameters()
        self._editors: dict[str, QWidget] = {}
        self._rows:    dict[str, QWidget] = {}    # each with its label and help

        layout = _column(self, FORM_FIELD_GAP)
        for field in element.FIELDS:
            editor = self._make_editor(field)
            # The label of a check box is beside it
            label = "" if field.kind == "yes_no" else field.label
            self._editors[field.key] = editor
            self._rows[field.key]    = _labelled(label, editor, field.help)
            layout.addWidget(self._rows[field.key])
        self._show_those_that_apply()

    def values(self) -> dict:
        """The value of every field, also of those that do not apply and are hidden."""
        return dict(self._values)

    def problem(self) -> str:
        """The first reason why the element cannot be used with these values, or ""."""
        element = self._changed_element()
        errors = element.validate()
        return errors[0].message.removeprefix(f"'{element.name}': ") if errors else ""

    # ── Private helpers ───────────────────────────────────────────────────────

    def _changed_element(self) -> FieldElement:
        element = copy.deepcopy(self._element)
        element.set_parameters(self._values)
        return element

    def _show_those_that_apply(self) -> None:
        element = self._changed_element()
        for field in element.FIELDS:
            self._rows[field.key].setVisible(element.applies(field))

    def _make_editor(self, field: Field) -> QWidget:
        value = self._values[field.key]

        def store(new_value: object) -> None:
            self._values[field.key] = field.stored(new_value)
            self._show_those_that_apply()
            self.changed.emit()

        if field.kind == "table":
            return _TableEditor(field, value, store)
        if field.kind == "yes_no":
            box = QCheckBox(field.label)
            box.setChecked(value is True)
            box.toggled.connect(store)
            return box
        if field.kind == "choice":
            box = _choice_box(field)
            box.setCurrentIndex(box.findText(_as_text(field, value)))
            box.currentIndexChanged.connect(lambda index: store(field.options[index][0]))
        elif field.kind in ("number", "integer"):
            box = _FieldNumberBox(field, value)
            box.valueChanged.connect(lambda: store(box.number()))
        else:
            return _text_line(field, value, store)
        box.setProperty("compact", True)
        box.setMinimumWidth(80)      # not that of the longest number or choice
        box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.installEventFilter(self)
        return _with_no_limit(box, value, store) if field.optional else box

    def eventFilter(self, box: QWidget, event: QEvent) -> bool:
        """The wheel scrolls the form, and changes a box only once it was clicked."""
        if event.type() == QEvent.Type.Wheel and not box.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(box, event)


# ── The dialog ────────────────────────────────────────────────────────────────

class FieldDialog(BaseElementDialog):
    """The form of an element in a window, with its name and description."""

    def __init__(self, element: FieldElement, graph, parent: QWidget | None = None):
        self._name        = element.name
        self._description = element.description
        super().__init__(element, graph, parent, min_width=420)
        self._name_field.setFocus()

    def _build_body(self) -> QWidget:
        body = QWidget()
        body.setObjectName("field_dialog_body")
        body.setStyleSheet(f"#field_dialog_body {{ background: {PANEL_BG}; }}")
        layout = _column(body, FORM_FIELD_GAP)
        layout.setContentsMargins(20, 12, 20, 12)

        self._name_field = _line(self._name, self._on_name)
        self._desc_field = _line(self._description, self._on_description)
        self._form = FieldForm(self.element)
        self._form.changed.connect(self._run_validation)
        layout.addWidget(_labelled("Name", self._name_field))
        layout.addWidget(_labelled("Description", self._desc_field))
        layout.addWidget(self._form)
        layout.addStretch()
        return body

    def sizeHint(self) -> QSize:
        """As high as the fields. If the screen has no room for that, they scroll."""
        hint, scroll = super().sizeHint(), self.findChild(QScrollArea)
        width = max(hint.width(), self.minimumWidth())
        around_the_body = hint.height() - scroll.sizeHint().height()
        return QSize(width, around_the_body + self._body_widget.heightForWidth(width))

    def _on_name(self, text: str) -> None:
        self._name = text.strip()
        self._run_validation()

    def _on_description(self, text: str) -> None:
        self._description = text.strip()

    def _validate(self) -> list[str]:
        problems = [self._validate_name(self._name), self._form.problem()]
        return [problem for problem in problems if problem]

    def apply_changes(self) -> None:
        editing.rename(self.graph, self.element.id, self._name)
        editing.describe(self.graph, self.element.id, self._description)
        self.removed_links = editing.set_parameters(
            self.graph, self.element.id, self._form.values())


# ── One value ─────────────────────────────────────────────────────────────────

class _FieldNumberBox(NumberBox):
    """
    A number of a field. The box takes any number, because the check of the element
    says better than a box what is allowed. It is empty if the value is no number.
    """

    def __init__(self, field: Field, value: object):
        whole = field.kind == "integer"
        start = field.low or 0
        if value is None and field.optional:
            value = start            # to begin with once the user wants a limit
        any_number = replace(field, low=None, high=None, optional=False)
        is_number  = not any_number.problem(value)
        super().__init__(value if is_number else start, 0 if whole else 10,
                         -sys.float_info.max, sys.float_info.max)
        if not is_number:
            self.clear()

    def textFromValue(self, value: float) -> str:
        """2.5 and not 2.5000000000"""
        text, point = super().textFromValue(value), self.locale().decimalPoint()
        return text.rstrip("0").rstrip(point) if point in text else text


def _with_no_limit(box: NumberBox, value: object, store: Store) -> QWidget:
    """A number box with a check box for having no number there."""
    no_limit = QCheckBox("No limit")
    no_limit.setChecked(value is None)
    box.setObjectName("box")
    box.setEnabled(value is not None)

    def on_toggled(checked: bool) -> None:
        box.setEnabled(not checked)
        store(None if checked else box.number())

    no_limit.toggled.connect(on_toggled)
    both = QWidget()
    layout = QHBoxLayout(both)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.addWidget(box, stretch=1)
    layout.addWidget(no_limit)
    return both


def _line(text: str, on_change: Callable[[str], None]) -> QLineEdit:
    line = QLineEdit(text)
    line.setCursorPosition(0)
    line.setProperty("compact", True)
    line.textChanged.connect(on_change)
    return line


def _text_line(field: Field, value: object, store: Store) -> QLineEdit:
    is_units = field.key == "units"
    line = _line(value if isinstance(value, str) else "",
                 lambda text: store(text.strip() or ("-" if is_units else "")))
    if is_units:
        line.setPlaceholderText("-")
        completer = QCompleter(COMMON_UNITS, line)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        line.setCompleter(completer)
    if field.kind == "formula":
        line.setFont(QFont(FONT_MONO, 9))
    return line


def _choice_box(field: Field, parent: QWidget | None = None) -> QComboBox:
    box = QComboBox(parent)
    box.addItems([label for _, label in _options(field)])
    return box


def _options(field: Field) -> tuple[tuple[object, str], ...]:
    """The values that can be chosen, with their labels. Empty for a kind that is typed."""
    return ((False, "No"), (True, "Yes")) if field.kind == "yes_no" else field.options


def _as_text(field: Field, value: object) -> str:
    """A value as a cell or a list shows it."""
    for option, label in _options(field):
        if type(option) is type(value) and option == value:
            return label
    if value is None:
        return ""
    return value if isinstance(value, str) else number_text(value)


def _from_text(field: Field, text: str) -> object:
    """
    What a cell stands for. A text that cannot be read is given back as it is: the
    check then refuses it, and names the row.
    """
    text = text.strip()
    for option, label in _options(field):
        if text == label:
            return option
    if not text and field.optional:
        return None
    if field.kind in ("number", "integer"):
        try:
            return float(text)
        except ValueError:
            pass
    return text


# ── Tables ────────────────────────────────────────────────────────────────────

class _TableEditor(QWidget):
    """
    A table of a field, with buttons to add and remove rows unless they are fixed.
    Every row counts, also an empty one, so that messages have the row numbers that
    the user sees, and no row is left out without a word.
    """

    def __init__(self, field: Field, value: object, store: Store):
        super().__init__()
        self._field = field
        self._store = store
        rows  = value if isinstance(value, list) else []
        count = len(field.row_labels) or len(rows)
        self._rows = [self._whole(rows[r] if r < len(rows) else None) for r in range(count)]

        table = self._table = QTableWidget(0, len(field.columns))
        table.setProperty("compact", True)
        table.setFont(QFont(FONT_UI, 9))
        table.setMinimumWidth(80)
        table.setAlternatingRowColors(True)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        for c, column in enumerate(field.columns):
            heading = QTableWidgetItem(column.label)
            heading.setToolTip(column.help or column.label)
            table.setHorizontalHeaderItem(c, heading)
        table.setItemDelegate(_CellDelegate(field.columns, table))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.verticalHeader().setMinimumSectionSize(FORM_TABLE_ROW_H)
        table.verticalHeader().setDefaultSectionSize(FORM_TABLE_ROW_H)
        table.horizontalHeader().setFixedHeight(FORM_TABLE_ROW_H)
        table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        table.itemChanged.connect(self._on_cell_changed)

        layout = _column(self, FORM_LABEL_GAP)
        layout.addWidget(table)
        self._remove_button = None
        if not field.row_labels:
            buttons = QHBoxLayout()
            buttons.setSpacing(6)
            add = QPushButton("+ Add row")
            add.clicked.connect(self._add_row)
            self._remove_button = QPushButton("− Remove row")
            self._remove_button.clicked.connect(self._remove_row)
            for button in (add, self._remove_button):
                button.setProperty("compact", True)
                buttons.addWidget(button)
            buttons.addStretch()
            layout.addLayout(buttons)
            table.currentCellChanged.connect(self._enable_remove)
        self._show_rows()

    def _whole(self, row: object) -> list:
        """A row with a value for every column, None where it has none."""
        cells = row if isinstance(row, list) else []
        columns = len(self._field.columns)
        return [*cells, *[None] * columns][:columns]

    def _show_rows(self, current: int = -1) -> None:
        with QSignalBlocker(self._table):
            self._table.setRowCount(0)
            self._table.setRowCount(len(self._rows))
            if self._field.row_labels:
                self._table.setVerticalHeaderLabels(self._field.row_labels)
            for r, row in enumerate(self._rows):
                for c, (column, cell) in enumerate(zip(self._field.columns, row)):
                    self._table.setItem(r, c, QTableWidgetItem(_as_text(column, cell)))
            if current >= 0:
                self._table.setCurrentCell(current, 0)
        # The heading and as many rows as there are, within limits
        shown = 1 + min(max(1, len(self._rows)), FORM_TABLE_ROWS)
        self._table.setFixedHeight(FORM_TABLE_ROW_H * shown + 2 * self._table.frameWidth())
        self._enable_remove()

    def _enable_remove(self, *_) -> None:
        if self._remove_button is not None:
            self._remove_button.setEnabled(self._table.currentRow() >= 0)

    def _on_cell_changed(self, item: QTableWidgetItem) -> None:
        column = self._field.columns[item.column()]
        self._rows[item.row()][item.column()] = _from_text(column, item.text())
        self._store(self._rows)

    def _add_row(self) -> None:
        self._rows.append([column.stored(column.default) for column in self._field.columns])
        self._show_rows(current=len(self._rows) - 1)
        self._store(self._rows)

    def _remove_row(self) -> None:
        row = self._table.currentRow()
        del self._rows[row]
        self._show_rows(current=min(row, len(self._rows) - 1))
        self._store(self._rows)


class _CellDelegate(QStyledItemDelegate):
    """Edits a cell in all of its room, and with a list if its column has choices."""

    def __init__(self, columns: tuple[Field, ...], parent: QWidget):
        super().__init__(parent)
        self._columns = columns

    def createEditor(self, parent, option, index) -> QWidget:
        column = self._columns[index.column()]
        if _options(column):
            return _choice_box(column, parent)
        return super().createEditor(parent, option, index)

    def updateEditorGeometry(self, editor, option, index) -> None:
        editor.setGeometry(option.rect)


# ── Layout ────────────────────────────────────────────────────────────────────

def _column(widget: QWidget, spacing: int) -> QVBoxLayout:
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    return layout


def _labelled(label: str, editor: QWidget, help_text: str = "") -> QWidget:
    """An editor with its label above and its help below."""
    row = QWidget()
    layout = _column(row, FORM_LABEL_GAP)
    if label:
        layout.addWidget(_grey_text(label, bold=True))
    layout.addWidget(editor)
    if help_text:
        layout.addWidget(_grey_text(help_text))
    return row


def _grey_text(text: str, bold: bool = False) -> QLabel:
    label = QLabel(text)
    label.setFont(QFont(FONT_UI, 9))
    label.setStyleSheet(f"color: {TEXT_SECONDARY};{' font-weight: 600;' if bold else ''}")
    label.setWordWrap(True)
    return label
