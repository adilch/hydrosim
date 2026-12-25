"""
The dialog of the elements that list their values as fields. The form draws whatever
fields there are; the dialog puts it in a window, below the name and the description.
"""
from __future__ import annotations

import copy
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace

from PyQt6.QtCore import QEvent, QRect, QSignalBlocker, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QCompleter, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from hydrosim.gui.dialogs import COMMON_UNITS, BaseElementDialog, NumberBox, number_text
from hydrosim.gui.dialogs.formula_text import FormulaLine, FormulaWords, formula_tooltip, paint_formula
from hydrosim.gui.dialogs.number_table import import_csv
from hydrosim.gui.styles.theme import (
    FONT_UI, FORM_FIELD_GAP, FORM_LABEL_GAP, FORM_TABLE_ROW_H, FORM_TABLE_ROWS, PANEL_BG,
    TEXT_SECONDARY,
)
from hydrosim.model import editing
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field
from hydrosim.model.graph import ModelGraph

Store = Callable[[object], None]    # takes the new value of a field


# ── The form ──────────────────────────────────────────────────────────────────

class FieldForm(QWidget):
    """
    The fields of an element, one below the other, for any width from 300 pixels. It
    does not change the element: values() has the present values, problem() says what
    is wrong with them, and `changed` is sent whenever the user changed one.

    A value stays exactly as it is until the user changes it, also one that its box
    shows rounded or cannot show at all, as a damaged file can hold.

    With the model that the element is in, formulas get the names of the other elements
    offered while they are typed, and are checked for unknown ones and for loops.
    """

    changed = pyqtSignal()

    def __init__(self, element: FieldElement, graph: ModelGraph | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._element = element
        self._graph   = graph
        self._words   = FormulaWords(graph, element)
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
        self._show_present_fields()

    def values(self) -> dict:
        """The value of every field, also of those that do not apply and are hidden."""
        return dict(self._values)

    def problem(self) -> str:
        """The first reason why the element cannot be used with these values, or ""."""
        if self._graph is not None:
            return (editing.parameters_problem(self._graph, self._element.id, self._values)
                    or self._formula_problem(of_new=True, check=editing.unknown_names))
        element = self._changed_element()
        errors = element.validate()
        return errors[0].message.removeprefix(f"'{element.name}': ") if errors else ""

    def old_problem(self) -> str:
        """
        What is wrong with a formula that the user has left alone, or "". It can name what
        was deleted since. That is no reason to refuse the other values.
        """
        def check(graph: ModelGraph, formula: str) -> str:
            return (editing.formula_problem(graph, self._element.id, formula)
                    or editing.unknown_names(graph, formula))

        return self._formula_problem(of_new=False, check=check) if self._graph is not None else ""

    def outlet_rows(self) -> list[int | None] | None:
        """
        For each row of the table of outlets the number of the row of the element that it
        was, or None for one that the user added, as editing.set_parameters() takes them.
        None for an element without outlets.
        """
        outlets = self._editors.get(self._element.OUTLETS)
        return outlets.old_rows() if outlets else None

    def was_applied(self) -> None:
        """To call if the form stays open after the element got its values."""
        outlets = self._editors.get(self._element.OUTLETS)
        if outlets:
            outlets.forget_old_rows()

    # ── Private helpers ───────────────────────────────────────────────────────

    def _formula_problem(self, of_new: bool, check: Callable[[ModelGraph, str], str]) -> str:
        """
        The first problem that check() finds, with its place, in the formulas that the
        element does not have yet, or else in those that it has already.
        """
        present = self._element.formulas()
        for place, formula in self._changed_element().formulas_by_place():
            problem = check(self._graph, formula) if (formula not in present) == of_new else ""
            if problem:
                return f"{place}: {problem}"
        return ""

    def _changed_element(self) -> FieldElement:
        element = copy.deepcopy(self._element)
        element.set_parameters(self._values)
        return element

    def _show_present_fields(self) -> None:
        """Those that apply, and tables with the headings that they have now."""
        element = self._changed_element()
        for field in element.present_fields():
            self._rows[field.key].setVisible(element.applies(field))
            if field.kind == "table":
                self._editors[field.key].show_headings(field.columns)

    def _make_editor(self, field: Field) -> QWidget:
        value = self._values[field.key]

        def store(new_value: object) -> None:
            self._values[field.key] = field.stored(new_value)
            self._show_present_fields()
            self.changed.emit()

        if field.kind == "table":
            return _TableEditor(field, value, store, self._words)
        if field.kind == "yes_no":
            box = QCheckBox(field.label)
            box.setChecked(value is True)
            box.toggled.connect(store)
            return box
        if field.kind == "choice":
            box = _choice_box(field)
            # The first one is there to begin with once the user wants one
            box.setCurrentIndex(0 if value is None and field.optional
                                else box.findText(_as_text(field, value)))
            stored = {label: option for option, label in field.options}
            read = lambda: stored.get(box.currentText(), "")
            box.currentIndexChanged.connect(lambda: store(read()))
        elif field.kind in ("number", "integer"):
            box = _FieldNumberBox(field, value)
            read = box.number
            box.valueChanged.connect(lambda: store(read()))
        else:
            return _text_line(field, value, store, self._words)
        box.setProperty("compact", True)
        box.setMinimumWidth(80)      # not that of the longest number or choice
        box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.installEventFilter(self)
        return _with_no_limit(box, value, read, store) if field.optional else box

    def eventFilter(self, box: QWidget, event: QEvent) -> bool:
        """The wheel scrolls the form, and changes a box only once it was clicked."""
        if event.type() == QEvent.Type.Wheel and not box.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(box, event)


# ── The dialog ────────────────────────────────────────────────────────────────

class FieldDialog(BaseElementDialog):
    """
    The form of an element in a window, with its name and description. The window is as
    high as the fields, also when a choice shows others. It is never lower than the user
    made it, nor higher than the screen, where the fields scroll if there is no room.
    """

    def __init__(self, element: FieldElement, graph, parent: QWidget | None = None):
        self._name        = element.name
        self._description = element.description
        # Beside each other, two formulas need more room than two numbers
        is_wide = any(column.kind == "formula" for field in element.FIELDS for column in field.columns)
        super().__init__(element, graph, parent, min_width=640 if is_wide else 480)
        self._name_field.setFocus()

    def _build_body(self) -> QWidget:
        body = QWidget()
        body.setObjectName("field_dialog_body")
        body.setStyleSheet(f"#field_dialog_body {{ background: {PANEL_BG}; }}")
        layout = _column(body, FORM_FIELD_GAP)
        layout.setContentsMargins(20, 12, 20, 12)

        self._name_field = _line(self._name, self._on_name)
        self._desc_field = _line(self._description, self._on_description)
        self._form = FieldForm(self.element, self.graph)
        self._form.changed.connect(self._run_validation)
        self._form.changed.connect(self._follow_fields)
        layout.addWidget(_labelled("Name", self._name_field))
        layout.addWidget(_labelled("Description", self._desc_field))
        layout.addWidget(self._form)
        layout.addStretch()
        return body

    def sizeHint(self) -> QSize:
        """As high as the fields, also if the screen has no room for that."""
        width = max(super().sizeHint().width(), self.minimumWidth())
        return QSize(width, self._height_of_all(width))

    def setVisible(self, visible: bool) -> None:
        """
        Open as high as needed, because Qt would give a new window at most two thirds of
        the screen.
        """
        if not visible or self.isVisible():
            super().setVisible(visible)
            return
        hint = self.sizeHint()
        with self._without_scroll_bar():
            self.resize(hint.width(), min(hint.height(), self._room()))
            super().setVisible(True)
        self._fields_height, self._own_height = hint.height(), self.height()
        self._least_height = 0      # none that the user chose

    def _follow_fields(self) -> None:
        """To call after every change. If the fields need another height, so does the window."""
        if not self.isVisible():
            return
        # Now, and not after the window was drawn, the layouts notice which fields there are
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        needed = self.sizeHint().height()
        if needed == self._fields_height:
            return
        if self.height() != self._own_height:
            self._least_height = self.height()
        height = max(self._height_of_all(self.width()), self._least_height)
        with self._without_scroll_bar():
            self.resize(self.width(), min(height, self._room()))
        self._fields_height, self._own_height = needed, self.height()

        screen = self.screen().availableGeometry()
        below  = self.frameGeometry().bottom() - screen.bottom()
        if below > 0:
            self.move(self.x(), max(screen.top(), self.y() - below))

    def _height_of_all(self, width: int) -> int:
        """The height of a window of this width in which nothing has to scroll."""
        around_the_body = super().sizeHint().height() - self.findChild(QScrollArea).sizeHint().height()
        return around_the_body + self._body_widget.heightForWidth(width)

    def _room(self) -> int:
        """The most height that the screen has for the window. Its frame is known once it is shown."""
        title = self.style().pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight)
        frame = self.frameGeometry().height() - self.height()
        return self.screen().availableGeometry().height() - max(title, frame)

    @contextmanager
    def _without_scroll_bar(self) -> Iterator[None]:
        """
        For the time in which the window gets its size. Else the bar can stay though
        everything fits, if beside it the texts need one more line.
        """
        scroll = self.findChild(QScrollArea)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        yield
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def _on_name(self, text: str) -> None:
        self._name = text.strip()
        self._run_validation()

    def _on_description(self, text: str) -> None:
        self._description = text.strip()

    def _validate(self) -> list[str]:
        problems = [self._validate_name(self._name), self._form.problem()]
        old_problem = self._form.old_problem()
        if old_problem:
            self._shown_errors.append(old_problem)
        return [problem for problem in problems if problem]

    def apply_changes(self) -> None:
        # The name first, so that links that are removed are named with the new one. But
        # formulas before it, because they were checked under the old one, and something that
        # waits for the new one could make a loop with them. OK changes everything or nothing.
        steps = [self._apply_name, self._apply_values]
        if self.element.formulas():
            steps.reverse()
        for step in steps:
            step()
        editing.describe(self.graph, self.element.id, self._description)

    def _apply_name(self) -> None:
        self.removed_links += editing.rename(self.graph, self.element.id, self._name)

    def _apply_values(self) -> None:
        self.removed_links += editing.set_parameters(
            self.graph, self.element.id, self._form.values(), self._form.outlet_rows())


# ── One value ─────────────────────────────────────────────────────────────────

class _FieldNumberBox(NumberBox):
    """
    A number of a field. The box takes any number, because the check of the element
    says better than a box what is allowed. It is empty if the value is no number, and
    stays empty if the user leaves it so.
    """

    _is_empty = False       # also if there is only a "-" so far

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
            self._is_empty = True
            self.clear()

    def number(self) -> object:
        """As in NumberBox, but "" for an empty box, so that the check refuses it."""
        return "" if self._is_empty else super().number()

    def setValue(self, number: float) -> None:
        self._is_empty = False
        super().setValue(number)

    def stepBy(self, steps: int) -> None:
        self._is_empty = False
        super().stepBy(steps)

    def _on_typed(self) -> None:
        # Qt keeps the last number while the text is none, and would show it again later
        if self._is_empty == self.hasAcceptableInput():
            self._is_empty = not self._is_empty
            self.valueChanged.emit(self.value())
        else:
            super()._on_typed()

    def textFromValue(self, value: float) -> str:
        """2.5 and not 2.5000000000"""
        if self._is_empty:
            return ""
        text, point = super().textFromValue(value), self.locale().decimalPoint()
        return text.rstrip("0").rstrip(point) if point in text else text


def _with_no_limit(box: QWidget, value: object, read: Callable[[], object], store: Store) -> QWidget:
    """A box with a check box for having no value there. read() gives the value of the box."""
    no_limit = QCheckBox("No limit")
    no_limit.setChecked(value is None)
    box.setObjectName("box")
    box.setEnabled(value is not None)

    def on_toggled(checked: bool) -> None:
        box.setEnabled(not checked)
        store(None if checked else read())

    no_limit.toggled.connect(on_toggled)
    both = QWidget()
    layout = QHBoxLayout(both)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.addWidget(box, stretch=1)
    layout.addWidget(no_limit)
    return both


def _line(text: str, on_change: Callable[[str], None], words: FormulaWords | None = None) -> QLineEdit:
    """A line for a text, or for a formula with these words."""
    line = FormulaLine(words, text) if words else QLineEdit(text)
    line.setCursorPosition(0)
    line.setProperty("compact", True)
    line.textChanged.connect(on_change)
    return line


def _text_line(field: Field, value: object, store: Store, words: FormulaWords) -> QLineEdit:
    is_units = field.key == "units"
    line = _line(value if isinstance(value, str) else "",
                 lambda text: store(text.strip() or ("-" if is_units else "")),
                 words if field.kind == "formula" else None)
    if is_units:
        line.setPlaceholderText("-")
        completer = QCompleter(COMMON_UNITS, line)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        line.setCompleter(completer)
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
    A table of a field, with buttons to add and remove rows unless they are fixed. A
    table of numbers can also come from a CSV file.
    Every row counts, also an empty one, so that messages have the row numbers that
    the user sees, and no row is left out without a word.
    """

    def __init__(self, field: Field, value: object, store: Store, words: FormulaWords):
        super().__init__()
        self._field = field
        self._store = store
        rows  = value if isinstance(value, list) else []
        count = len(field.row_labels) or len(rows)
        self._rows = [self._whole(rows[r] if r < len(rows) else None) for r in range(count)]
        self._old_rows: list[int | None] = list(range(count))

        # Row, column and old value of the cell that is being typed in
        self._before: tuple[int, int, object] | None = None

        table = self._table = _Table(field.columns)
        delegate = _CellDelegate(field.columns, words, table)
        delegate.typed.connect(self._on_cell_typed)
        delegate.closed.connect(self._on_cell_closed)
        table.setItemDelegate(delegate)
        table.itemChanged.connect(self._on_cell_changed)

        layout = _column(self, FORM_LABEL_GAP)
        layout.addWidget(table, alignment=Qt.AlignmentFlag.AlignTop)
        self._remove_button = None
        if not field.row_labels:
            buttons = QHBoxLayout()
            buttons.setSpacing(6)
            add = QPushButton("+ Add row")
            add.clicked.connect(self._add_row)
            self._remove_button = QPushButton("− Remove row")
            self._remove_button.clicked.connect(self._remove_row)
            in_a_row = [add, self._remove_button]
            if all(column.kind in ("number", "integer") for column in field.columns):
                load = QPushButton("Import")
                load.setToolTip("Take the rows from a CSV file, in place of those in the table")
                load.clicked.connect(self._import_csv)
                in_a_row.append(load)
            for button in in_a_row:
                button.setProperty("compact", True)
                buttons.addWidget(button)
            buttons.addStretch()
            layout.addLayout(buttons)
            table.currentCellChanged.connect(self._enable_remove)
        self._show_rows()

    def show_headings(self, columns: tuple[Field, ...]) -> None:
        """Put the labels of these columns above the present ones."""
        self._table.show_headings(columns)

    def old_rows(self) -> list[int | None]:
        """For each row the number that it had at first, or None if it was added."""
        return list(self._old_rows)

    def forget_old_rows(self) -> None:
        """The present rows are the first ones from now on."""
        self._old_rows = list(range(len(self._rows)))

    def _whole(self, row: object) -> list:
        """A row with a value for every column, None where it has none."""
        cells = row if isinstance(row, list) else []
        columns = len(self._field.columns)
        return [*cells, *[None] * columns][:columns]

    def _show_rows(self, current: int = -1) -> None:
        self._before = None
        with QSignalBlocker(self._table):
            self._table.setRowCount(0)
            self._table.setRowCount(len(self._rows))
            if self._field.row_labels:
                self._table.setVerticalHeaderLabels(self._field.row_labels)
            for r, row in enumerate(self._rows):
                for c, (column, cell) in enumerate(zip(self._field.columns, row)):
                    kind = _FormulaItem if column.kind == "formula" else QTableWidgetItem
                    self._table.setItem(r, c, kind(_as_text(column, cell)))
        self._table.fit()
        if current >= 0:
            self._table.doItemsLayout()     # or it could not scroll to a row that is new
            self._table.setCurrentCell(current, 0)
            self._table.scrollToItem(self._table.item(current, 0))
        self._enable_remove()

    def _enable_remove(self, *_) -> None:
        if self._remove_button is not None:
            self._remove_button.setEnabled(self._table.currentRow() >= 0)

    def _set_cell(self, row: int, column: int, value: object) -> None:
        if repr(self._rows[row][column]) != repr(value):
            self._rows[row][column] = value
            self._store(self._rows)

    def _on_cell_changed(self, item: QTableWidgetItem) -> None:
        self._set_cell(item.row(), item.column(),
                       _from_text(self._field.columns[item.column()], item.text()))

    def _on_cell_typed(self, row: int, column: int, text: str) -> None:
        """The text counts at once, though the table gets it only when the cell is left."""
        if self._before is None:
            self._before = (row, column, self._rows[row][column])
        self._set_cell(row, column, _from_text(self._field.columns[column], text))

    def _on_cell_closed(self) -> None:
        """After Escape the table still has the old text, and so the cell its old value."""
        if self._before is not None:
            (row, column, value), self._before = self._before, None
            if self._table.item(row, column).text() == _as_text(self._field.columns[column], value):
                self._set_cell(row, column, value)

    def _add_row(self) -> None:
        self._rows.append([column.stored(column.default) for column in self._field.columns])
        self._old_rows.append(None)
        self._show_rows(current=len(self._rows) - 1)
        self._store(self._rows)

    def _remove_row(self) -> None:
        row = self._table.currentRow()
        del self._rows[row], self._old_rows[row]
        self._show_rows(current=min(row, len(self._rows) - 1))
        self._store(self._rows)

    def _import_csv(self) -> None:
        headings = [column.label for column in self._field.columns]
        import_csv(self, f"Import {self._field.label} CSV", headings, len(headings), self._replace_rows)

    def _replace_rows(self, rows: list[list[float]]) -> None:
        self._rows     = rows
        self._old_rows = [None] * len(rows)
        self._show_rows()
        self._store(self._rows)


class _Table(QTableWidget):
    """As high as its rows and headings. More than FORM_TABLE_ROWS rows scroll, and long headings wrap."""

    HEADING = int(Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value
                  | Qt.TextFlag.TextWordWrap.value)
    HEADING_MARGIN = 6      # left and right, as in the style sheet

    def __init__(self, columns: tuple[Field, ...]):
        super().__init__(0, len(columns))
        self.setProperty("compact", True)
        self.setFont(QFont(FONT_UI, 9))
        self.setMinimumWidth(80)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        for c in range(len(columns)):
            self.setHorizontalHeaderItem(c, QTableWidgetItem())
            self.horizontalHeaderItem(c).setTextAlignment(self.HEADING)
        self.show_headings(columns)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setMinimumSectionSize(FORM_TABLE_ROW_H)
        self.verticalHeader().setDefaultSectionSize(FORM_TABLE_ROW_H)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def show_headings(self, columns: tuple[Field, ...]) -> None:
        for c, column in enumerate(columns):
            self.horizontalHeaderItem(c).setText(column.label)
            self.horizontalHeaderItem(c).setToolTip(column.help or column.label)
        self._fit_headings()
        self.updateGeometry()

    def fit(self) -> None:
        """To call when the number of rows is another one."""
        self.setMinimumHeight(self._height(FORM_TABLE_ROW_H))
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._height(self._headings_height(width))

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self.minimumHeight())

    def resizeEvent(self, event) -> None:
        self._fit_headings()
        super().resizeEvent(event)

    def _fit_headings(self) -> None:
        self.horizontalHeader().setFixedHeight(self._headings_height(self.width()))

    def _height(self, headings: int) -> int:
        rows = min(max(1, self.rowCount()), FORM_TABLE_ROWS)
        return headings + FORM_TABLE_ROW_H * rows + 2 * self.frameWidth()

    def _headings_height(self, width: int) -> int:
        """In a table of this width, where every column gets the same."""
        width -= 2 * self.frameWidth() + self.verticalHeader().sizeHint().width()
        if self.rowCount() > FORM_TABLE_ROWS:
            width -= self.verticalScrollBar().sizeHint().width()
        room    = QRect(0, 0, width // self.columnCount() - 2 * self.HEADING_MARGIN, 10_000)
        metrics = self.horizontalHeader().fontMetrics()
        highest = max(metrics.boundingRect(room, self.HEADING, self.horizontalHeaderItem(c).text()).height()
                      for c in range(self.columnCount()))
        return max(FORM_TABLE_ROW_H, highest + 8)


class _FormulaItem(QTableWidgetItem):
    """A cell with a formula, which can be longer than the cell is wide. Its tooltip has all of it."""

    def data(self, role: int) -> object:
        return formula_tooltip(self.text()) if role == Qt.ItemDataRole.ToolTipRole else super().data(role)


class _CellDelegate(QStyledItemDelegate):
    """
    Edits a cell in all of its room, and with a list if its column has choices. A formula
    has its colours, also while it is not edited.
    """

    typed  = pyqtSignal(int, int, str)   # row, column and present text, with every letter
    closed = pyqtSignal()                # the cell is no longer open, whatever became of the text

    def __init__(self, columns: tuple[Field, ...], words: FormulaWords, parent: QWidget):
        super().__init__(parent)
        self._columns = columns
        self._words   = words

    def paint(self, painter, option, index) -> None:
        if self._columns[index.column()].kind != "formula":
            super().paint(painter, option, index)
            return
        cell, style = QStyleOptionViewItem(option), option.widget.style()
        self.initStyleOption(cell, index)
        room = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, cell, option.widget)
        text, cell.text = cell.text, ""     # the style draws the rest of the cell
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, option.widget)
        cell.text = text
        paint_formula(painter, cell, room, self._words)

    def createEditor(self, parent, option, index) -> QWidget:
        column = self._columns[index.column()]
        if _options(column):
            editor = _choice_box(column, parent)
            by_the_user = editor.textActivated
        elif column.kind == "formula":
            editor = FormulaLine(self._words, parent=parent)
            by_the_user = editor.textEdited
        else:
            editor = super().createEditor(parent, option, index)
            by_the_user = editor.textEdited
        row, col = index.row(), index.column()
        by_the_user.connect(lambda text: self.typed.emit(row, col, text))
        return editor

    def destroyEditor(self, editor, index) -> None:
        super().destroyEditor(editor, index)
        self.closed.emit()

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
