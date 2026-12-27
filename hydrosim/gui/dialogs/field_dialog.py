"""
The form of the values of an element, which draws whatever fields there are, and a dialog
that puts it in a window, below the name and the description. The details panel has the
same form.
"""
from __future__ import annotations

import copy
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from functools import partial

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QRect, QSignalBlocker, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QCompleter, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from hydrosim.gui.commands import Command
from hydrosim.gui.dialogs import COMMON_UNITS, BaseElementDialog, NumberBox, number_text
from hydrosim.gui.dialogs.formula_text import FormulaLine, FormulaWords, formula_tooltip, paint_formula
from hydrosim.gui.dialogs.number_table import import_csv
from hydrosim.gui.keyboard import is_key_of_field, is_undo_of_window
from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import (
    ERR_DARK, FORM_FIELD_GAP, FORM_LABEL_GAP, FORM_TABLE_ROW_H, FORM_TABLE_ROWS, PANEL_BG,
    TEXT_SECONDARY,
)
from hydrosim.model import editing
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.elements.plain_element import PlainElement
from hydrosim.model.fields import Field, count_text
from hydrosim.model.graph import ModelGraph

Store = Callable[[object], None]    # takes the new value of a field


# ── The form ──────────────────────────────────────────────────────────────────

class FieldForm(QWidget):
    """
    The fields of an element of any kind, one below the other, for any width from 236 pixels.
    It does not change the element: values() has the present values, problem() says what is
    wrong with them, `changed` is sent whenever the user changed one, and `committed` when the
    user has finished one.

    A value stays exactly as it is until the user changes it, also one that its box
    shows rounded or cannot show at all, as a damaged file can hold.

    With the model that the element is in, formulas get the names of the other elements
    offered while they are typed, and are checked for unknown ones and for loops.

    In the details panel each value is set in the model by itself. There show_element() shows
    what the model has then, which fields apply follows the element and not what is typed, and
    a table is a line with its number of rows and a button, which asks for a window to change it in.
    """

    changed         = pyqtSignal()
    committed       = pyqtSignal(str)   # the key of a value: after Enter, on leaving a box to type in, else at once
    table_requested = pyqtSignal(str)   # the key of a table: its button was clicked

    def __init__(self, element: FieldElement | PlainElement, graph: ModelGraph | None = None,
                 parent: QWidget | None = None, in_panel: bool = False):
        super().__init__(parent)
        self._element    = element
        self._graph      = graph
        self._in_panel   = in_panel
        self._words      = FormulaWords(graph, element)
        self._given      = self._values_of(element)     # what the element has
        self._values     = dict(self._given)
        self._is_showing = False                    # a change of a box is not one by the user then
        self._editors: dict[str, QWidget] = {}
        self._rows:    dict[str, LabelledBox] = {}
        self._show:    dict[str, Callable[[object], None]] = {}     # puts a value into its box
        self._typed_in: dict[QWidget, str] = {}     # the boxes to type in, each with its key
        self._texts:   dict[str, list[str]] = {}    # what stood in them for the given values
        self._refused: set[str] = set()     # what is typed there was not allowed, and may be by now

        layout = _column(self, FORM_FIELD_GAP)
        for field in element.FIELDS:
            editor = self._make_editor(field)
            # The label of a check box is beside it
            label = "" if field.kind == "yes_no" else field.label
            self._editors[field.key] = editor
            self._rows[field.key]    = LabelledBox(label, editor, field.help, bold=not in_panel)
            self._texts[field.key]   = _typed_texts(editor)
            layout.addWidget(self._rows[field.key])
        self._show_present_fields()

    def values(self) -> dict:
        """The value of every field, also of those that do not apply and are hidden."""
        return dict(self._values)

    def value(self, key: str) -> object:
        """The present value of one field."""
        return self._values[key]

    def key_of(self, box: QWidget) -> str:
        """The key of the value that this box or check box is for."""
        return next(key for key, editor in self._editors.items() if editor is box or editor.isAncestorOf(box))

    def button_of(self, key: str) -> PanelButton:
        """The button that opens a table, in the panel."""
        return self._editors[key].button

    def is_new(self, key: str) -> bool:
        """
        Whether the user has made another value of the one that the element has. A text that is
        again what it was at first stands for the old value, of which it may show only a part.
        """
        field = next(field for field in self._element.FIELDS if field.key == key)
        given, value = self._given[key], self._values[key]
        if _is_same(given, value):
            return False
        turned = field.optional and (given is None) != (value is None)
        return turned or field.kind in ("choice", "yes_no") or _typed_texts(self._editors[key]) != self._texts[key]

    def show_element(self, element: FieldElement | PlainElement, graph: ModelGraph, drop_typed: bool = False) -> None:
        """
        Show the values that the element has now, in the same boxes. What is typed or refused
        stays where the element has the same value as before, unless it is to be dropped. Whether
        what was refused still is not allowed, and why, can have changed with the model.
        """
        self._element, self._graph = element, graph
        before, self._given = self._given, self._values_of(element)
        self._words = FormulaWords(graph, element)
        for field in element.FIELDS:
            editor = self._editors[field.key]
            if isinstance(editor, FormulaLine):
                editor.set_words(self._words)
            # (To count the rows of a table takes no time, and to compare them a long one)
            if drop_typed or field.kind == "table" or repr(self._given[field.key]) != repr(before[field.key]):
                self.put_back(field.key)
        for key in self._refused:
            self._rows[key].show_reason(editing.parameters_problem(graph, element.id, {key: self._values[key]}))
        self._show_present_fields()

    def put_back(self, key: str) -> None:
        """Show the value that the element has, in place of what is typed or refused."""
        self._is_showing = True
        try:
            self._show[key](self._given[key])
        finally:
            self._is_showing = False
        self._values[key] = self._given[key]
        self._texts[key]  = _typed_texts(self._editors[key])
        self._rows[key].show_reason("")
        self._refused.discard(key)

    def show_reason(self, key: str, reason: str) -> None:
        """Say below its box why a value cannot be set. It stays there as typed."""
        self._refused.add(key)
        self._rows[key].show_reason(reason)

    def problem(self) -> str:
        """The first reason why the element cannot be used with these values, or ""."""
        if self._graph is not None:
            return editing.parameters_problem(self._graph, self._element.id, self._values)
        element = self._changed_element()
        errors = element.validate()
        return errors[0].message.removeprefix(f"'{element.name}': ") if errors else ""

    def old_problem(self) -> str:
        """
        What is wrong with a formula that the user has left alone, or "". It can name what
        was deleted since. That is no reason to refuse the other values.
        """
        if self._graph is None:
            return ""
        present = self._element.formulas()
        for place, formula in self._changed_element().formulas_by_place():
            problem = formula in present and (
                editing.formula_problem(self._graph, self._element.id, formula)
                or editing.unknown_names(self._graph, formula))
            if problem:
                return f"{place}: {problem}"
        return ""

    def outlet_rows(self) -> list[int | None] | None:
        """
        For each row of the table of outlets the number of the row of the element that it
        was, or None for one that the user added, as editing.set_parameters() takes them.
        None for an element without outlets, and in the panel, where the table is not changed.
        """
        outlets = self._editors.get(self._element.OUTLETS)
        return outlets.old_rows() if isinstance(outlets, TableEditor) else None

    # ── Private helpers ───────────────────────────────────────────────────────

    def _values_of(self, element: FieldElement | PlainElement) -> dict:
        """
        The values of an element by key. In the panel a table is that of the element itself and no
        copy, as it is only counted: a long one takes too long to copy at every change of the model.
        """
        if not self._in_panel:
            return element.parameters()
        return {field.key: getattr(element, field.key) if field.kind == "table" else element.parameter(field)
                for field in element.FIELDS}

    def _changed_element(self) -> FieldElement:
        element = copy.deepcopy(self._element)
        element.set_parameters(self._values)
        return element

    def _show_present_fields(self) -> None:
        """Those that apply, and tables with the headings that they have now."""
        element = self._element if self._in_panel else self._changed_element()
        for field in element.present_fields():
            self._rows[field.key].setVisible(element.applies(field))
            if field.kind == "table" and not self._in_panel:
                self._editors[field.key].show_headings(field.columns)

    def _store(self, field: Field, value: object, is_finished: bool = False) -> None:
        """The user has changed a value, and finished it unless it is typed."""
        if self._is_showing:
            return
        self._values[field.key] = field.stored(value)
        if not self._in_panel:
            self._show_present_fields()
        self.changed.emit()
        if is_finished:
            self.committed.emit(field.key)

    def _make_editor(self, field: Field) -> QWidget:
        value = self._values[field.key]
        store = partial(self._store, field)
        if field.kind == "table":
            if not self._in_panel:
                return TableEditor(field, value, store, self._words)
            editor = _TableLine(value)
            editor.button.clicked.connect(lambda: self.table_requested.emit(field.key))
            self._show[field.key] = editor.show_value
            return editor
        if field.kind == "yes_no":
            box = QCheckBox(field.label)
            box.setChecked(value is True)
            box.toggled.connect(partial(store, is_finished=True))
            self._show[field.key] = lambda shown: box.setChecked(shown is True)
            return box
        if field.kind == "choice":
            box = _FieldChoiceBox(field, value)
            box.currentIndexChanged.connect(lambda: store(box.choice(), is_finished=True))
            read = box.choice
        elif field.kind in ("number", "integer"):
            box = _FieldNumberBox(field, value)
            box.valueChanged.connect(lambda: store(box.number()))
            read = box.number
        else:
            box = _text_line(field, value, store, self._words)
            self._show[field.key] = partial(_show_text, box)
            if isinstance(box, _UnitsLine):
                box.chosen.connect(lambda: self.committed.emit(field.key))
        if field.kind != "choice":
            self._typed_in[box] = field.key
        box.installEventFilter(self)
        if isinstance(box, QLineEdit):
            return box
        self._show[field.key] = box.show_value
        box.setProperty("compact", True)
        box.setMinimumWidth(80)      # not that of the longest number or choice
        box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if not field.optional:
            return box
        both = _WithNoValue(field, box, value, read, store)
        self._show[field.key] = both.show_value
        self._typed_in[both.none] = field.key       # it belongs to the number
        both.none.installEventFilter(self)
        return both

    def eventFilter(self, box: QWidget, event: QEvent) -> bool:
        """
        The wheel scrolls the form, and changes a box only once it was clicked. Enter and
        leaving a box finish what is typed in it. Ctrl+Z is about that, as long as there is any.
        """
        line = box.lineEdit() if isinstance(box, NumberBox) else box
        if isinstance(line, QLineEdit) and is_undo_of_window(event, line):
            event.ignore()
            return True
        if event.type() == QEvent.Type.Wheel and not box.hasFocus():
            event.ignore()
            return True
        is_typed_in = box in self._typed_in and not self._is_showing     # a box that goes off loses the keyboard
        if is_typed_in and ends_typing(event) and not self._still_waits(box, event):
            self.committed.emit(self._typed_in[box])
        return super().eventFilter(box, event)

    def _still_waits(self, box: QWidget, event: QEvent) -> bool:
        """
        Whether a number is not finished though its box or its check box for no value is left. That
        is so on the way between the two: the user can tick again what was unticked, as if nothing
        was. But the Tab key finishes a number that was typed.
        """
        key = self._typed_in[box]
        is_check_box = isinstance(box, QCheckBox)
        goes_to = QApplication.focusWidget() if event.type() == QEvent.Type.FocusOut else None
        if goes_to is not None and self._editors[key].isAncestorOf(goes_to):
            is_typed = _typed_texts(self._editors[key]) != self._texts[key]
            return is_check_box or self._given[key] is None and (
                not is_typed or event.reason() == Qt.FocusReason.MouseFocusReason)
        return is_check_box and not self.is_new(key)


def ends_typing(event: QEvent) -> bool:
    """Whether the user presses Enter in a box, or leaves it for another part of the window."""
    if event.type() == QEvent.Type.KeyPress:
        return event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
    # Another program or the menu of the box itself gives the keyboard back
    return event.type() == QEvent.Type.FocusOut and event.reason() not in (
        Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)


def _typed_texts(editor: QWidget) -> list[str]:
    """What stands in the boxes to type in."""
    lines = [editor] if isinstance(editor, QLineEdit) else editor.findChildren(QLineEdit)
    return [line.text() for line in lines]


def _is_same(first: object, second: object) -> bool:
    """Compared as text, or True would pass for 1. But 2.0 is the number 2."""
    are_numbers = all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in (first, second))
    return repr(first) == repr(second) or are_numbers and first == second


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
        layout.addWidget(LabelledBox("Name", self._name_field))
        layout.addWidget(LabelledBox("Description", self._desc_field))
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
        self._start = field.low or 0        # what is there to begin with once the user wants a number
        self._field = field
        super().__init__(self._start, 0 if field.kind == "integer" else 10, -sys.float_info.max, sys.float_info.max)
        self.show_value(value)

    def show_value(self, value: object) -> None:
        """Show another number of the element, which number() gives back exactly."""
        if value is None and self._field.optional:
            value = self._start
        is_number = not replace(self._field, low=None, high=None, optional=False).problem(value)
        number    = value if is_number else self._start
        self.setValue(number)
        self._old_number = number
        if not is_number:
            self._is_empty = True
            self.clear()
        # Qt leaves a text that is right already alone, and could take back later how it was typed
        line = self.lineEdit()
        at   = line.cursorPosition()
        line.setText(line.text())
        line.setCursorPosition(at)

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


class _FieldChoiceBox(QComboBox):
    """
    A choice of a field. A value that is not among the options, as a file can bring it, is one
    more at the end, until another one is chosen.
    """

    def __init__(self, field: Field, value: object):
        super().__init__()
        self._field  = field
        self._stored = [option for option, _ in field.options]
        self.addItems([label for _, label in field.options])
        self.show_value(value)

    def show_value(self, value: object) -> None:
        count = len(self._field.options)
        # The first one is there to begin with once the user wants one
        shown = self._stored[0] if value is None and self._field.optional else value
        index = next((n for n, option in enumerate(self._stored[:count]) if _is_same(option, shown)), -1)
        text  = _as_text(self._field, shown)
        if index < 0 and text:
            index = count
        if index == count < self.count():
            self.setItemText(count, text)
            self._stored[count] = shown
        elif index == count:
            self._stored.append(shown)
            self.addItem(text)
        self.setCurrentIndex(index)
        if index != count and self.count() > count:
            self.removeItem(count)
            del self._stored[count]

    def choice(self) -> object:
        """The value that is chosen, or "" for none."""
        return self._stored[self.currentIndex()] if self.currentIndex() >= 0 else ""


class _WithNoValue(QWidget):
    """
    A box with a check box for having no value there. read() gives the value of the box. A tick is
    finished at once. After it is taken away, a number waits to be typed, with the keyboard in its box.
    """

    def __init__(self, field: Field, box: QWidget, value: object, read: Callable[[], object],
                 store: Callable[..., None]):
        super().__init__()
        self._box = box
        self._is_typed = isinstance(box, NumberBox)
        box.setObjectName("box")
        self.none = QCheckBox(field.empty)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(box, stretch=1)
        layout.addWidget(self.none)
        self.show_value(value)
        self.none.toggled.connect(box.setDisabled)
        self.none.toggled.connect(lambda is_none: store(
            None if is_none else read(), is_finished=is_none or not self._is_typed))
        self.none.clicked.connect(self._on_clicked)

    def _on_clicked(self, is_none: bool) -> None:
        if self._is_typed and not is_none:
            self._box.setFocus()
            self._box.selectAll()

    def show_value(self, value: object) -> None:
        self.none.setChecked(value is None)
        self._box.setEnabled(value is not None)
        self._box.show_value(value)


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


class _TableLine(QWidget):
    """A table in one line: "365 rows" and the button that opens it."""

    def __init__(self, table: object):
        super().__init__()
        self._count = QLabel()
        self._count.setFont(theme.font(13))
        self.button = PanelButton(Command(self, "Edit table", "table", "Open the table in a window, to change its rows"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._count, stretch=1)
        layout.addWidget(self.button)
        self.show_value(table)

    def text(self) -> str:
        return self._count.text()

    def show_value(self, table: object) -> None:
        count = len(table) if isinstance(table, list) else 0
        self._count.setText(f"{count_text(count)} row{'' if count == 1 else 's'}")


def _line(text: str, on_change: Callable[[str], None], line: QLineEdit | None = None) -> QLineEdit:
    """A line for a text, or another kind of line with this text."""
    line = line or QLineEdit()
    line.setText(text)
    line.setCursorPosition(0)
    line.setProperty("compact", True)
    line.textChanged.connect(on_change)
    return line


def _text_line(field: Field, value: object, store: Store, words: FormulaWords) -> QLineEdit:
    text = value if isinstance(value, str) else ""
    if field.kind == "formula":
        return _line(text, store, FormulaLine(words))
    if field.key == "units" or field.key.endswith("_units"):
        return _line(text, lambda typed: store(typed.strip() or "-"), _UnitsLine())
    return _line(text, lambda typed: store(typed.strip()))


def _show_text(line: QLineEdit, value: object) -> None:
    """Show another text of the element. The cursor stays where it is, as far as that is possible."""
    at = line.cursorPosition() if line.hasFocus() else 0
    line.setText(value if isinstance(value, str) else "")
    line.setCursorPosition(at)


class _UnitsLine(QLineEdit):
    """
    A line for units, which offers the common ones while they are typed. Down and Up choose one,
    and Enter, Tab or a click put it in: then it is `chosen`. As long as nothing is chosen, Enter
    and Tab do the same as without the list.
    """

    chosen = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setPlaceholderText("-")
        completer = QCompleter(COMMON_UNITS, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.activated[str].connect(self._put_in)
        completer.popup().installEventFilter(self)
        self.setCompleter(completer)

    def eventFilter(self, popup: QObject, event: QEvent) -> bool:
        """The keys while the list is open, which gets them all."""
        if is_key_of_field(event, self, popup):
            return True
        if event.type() != QEvent.Type.KeyPress or event.key() not in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            return super().eventFilter(popup, event)
        choice = popup.currentIndex()
        popup.hide()
        if choice.isValid():
            self._put_in(choice.data())
        else:
            QCoreApplication.sendEvent(self, event)
        return True

    def _put_in(self, units: str) -> None:
        self.setText(units)
        self.chosen.emit()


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

class TableEditor(QWidget):
    """
    A table of a field, with buttons to add and remove rows unless they are fixed. A
    table of numbers can also come from a CSV file.
    Every row counts, also an empty one, so that messages have the row numbers that
    the user sees, and no row is left out without a word.
    """

    # The words on the buttons
    ADD, REMOVE, IMPORT = "+ Add row", "− Remove row", "Import"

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

        table = self._table = self._make_table(field.columns)
        delegate = self._make_delegate(field.columns, words, table)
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
            for button in self._make_buttons():
                buttons.addWidget(button)
            buttons.addStretch()
            layout.addLayout(buttons)
            table.currentCellChanged.connect(self._enable_buttons)
        self._show_rows()

    def rows(self) -> list[list]:
        """The rows as they stand, which are not to be changed."""
        return self._rows

    def show_headings(self, columns: tuple[Field, ...]) -> None:
        """Put the labels of these columns above the present ones."""
        self._table.show_headings(columns)

    def old_rows(self) -> list[int | None]:
        """For each row the number that it had at first, or None if it was added."""
        return list(self._old_rows)

    def _make_table(self, columns: tuple[Field, ...]) -> FieldTable:
        return FieldTable(columns)

    def _make_delegate(self, columns: tuple[Field, ...], words: FormulaWords, table: FieldTable) -> CellDelegate:
        return CellDelegate(columns, words, table)

    def _make_buttons(self) -> list[QPushButton]:
        self._remove_button = self._button(self.REMOVE, self._remove_row)
        buttons = [self._button(self.ADD, self._add_row), self._remove_button]
        if all(column.kind in ("number", "integer") for column in self._field.columns):
            buttons.append(self._button(
                self.IMPORT, self._import_csv, "Take the rows from a CSV file, in place of those in the table"))
        return buttons

    def _button(self, word: str, on_click: Callable[[], None], tip: str = "") -> QPushButton:
        button = QPushButton(word)
        button.setToolTip(tip)
        button.setProperty("compact", True)
        button.clicked.connect(lambda: on_click())
        return button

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
        self._enable_buttons()

    def _enable_buttons(self, *_) -> None:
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
        required = [column for column in self._field.columns if not column.optional]     # which come first
        import_csv(self, f"Import {self._field.label} CSV", headings, len(required), self._replace_rows)

    def _replace_rows(self, rows: list[list[float]]) -> None:
        self._rows     = [self._whole(row) for row in rows]
        self._old_rows = [None] * len(rows)
        self._show_rows()
        self._store(self._rows)


class FieldTable(QTableWidget):
    """As high as its rows and headings. More than FORM_TABLE_ROWS rows scroll, and long headings wrap."""

    HEADING = int(Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value
                  | Qt.TextFlag.TextWordWrap.value)
    HEADING_MARGIN = 6      # left and right, as in the style sheet

    def __init__(self, columns: tuple[Field, ...]):
        super().__init__(0, len(columns))
        self.setProperty("compact", True)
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


class CellDelegate(QStyledItemDelegate):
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


class RedReason(QLabel):
    """Why a value cannot be set, in as many lines as that needs."""

    def __init__(self):
        super().__init__()
        self.setFont(theme.font(12))
        self.setStyleSheet(f"color: {ERR_DARK};")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def show_reason(self, reason: str) -> None:
        # A label breaks a line only between words, and a name can be longer than a line
        self.setText(re.sub(r"(\S{16})(?=\S)", "\\1\u200b", reason))


class LabelledBox(QWidget):
    """A box with its label above, its help below, and between them why its value cannot be set."""

    def __init__(self, label: str, box: QWidget, help_text: str = "", bold: bool = True):
        super().__init__()
        self._box = box
        self._reason = RedReason()
        self._reason.hide()
        layout = _column(self, FORM_LABEL_GAP)
        if label:
            layout.addWidget(_grey_text(label, bold=bold))
        layout.addWidget(box)
        layout.addWidget(self._reason)
        if help_text:
            layout.addWidget(_grey_text(help_text))

    def show_reason(self, reason: str) -> None:
        """In red, as is the edge of the box then. "" takes both away."""
        self._reason.show_reason(reason)
        self._reason.setVisible(bool(reason))
        box = self._box.findChild(QWidget, "box") or self._box
        if bool(box.property("wrong")) != bool(reason):
            box.setProperty("wrong", bool(reason))      # for the style sheet
            box.style().unpolish(box)
            box.style().polish(box)


def _grey_text(text: str, bold: bool = False) -> QLabel:
    label = QLabel(text)
    label.setFont(theme.font(12))
    label.setStyleSheet(f"color: {TEXT_SECONDARY};{' font-weight: 600;' if bold else ''}")
    label.setWordWrap(True)
    return label
