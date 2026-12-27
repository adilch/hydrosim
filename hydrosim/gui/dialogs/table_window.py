"""
A table of an element in a window of its own, with OK and Cancel, and the curves that the table of a
reservoir gives.
"""
from __future__ import annotations

from itertools import pairwise

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from hydrosim.gui.dialogs import ok_and_cancel
from hydrosim.gui.dialogs.field_dialog import CellDelegate, FieldTable, RedReason, TableEditor
from hydrosim.gui.dialogs.formula_text import FormulaLine, FormulaWords
from hydrosim.gui.dialogs.number_table import import_csv
from hydrosim.gui.styles.theme import (
    BORDER_SUBTLE, CAT_INPUT, CAT_STOCK, CHART_FRAME, FORM_TABLE_ROW_H, FORM_TABLE_ROWS, PANEL_BG,
)
from hydrosim.model import editing
from hydrosim.model.elements import Reservoir, TimeSeries
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.elements.plain_element import PlainElement
from hydrosim.model.fields import Field
from hydrosim.model.graph import ModelGraph

_ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)
_TAB   = (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
_CTRL  = Qt.KeyboardModifier.ControlModifier

_CHECK_AFTER = 300      # ms after the last letter: to check a long table takes longer than to type one


def _goes_on(event) -> bool:
    """Whether a Tab key goes to what comes next, and not back."""
    return event.key() == Qt.Key.Key_Tab and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier


class TableWindow(QDialog):
    """
    A table of an element, to change its rows. The element stays as it is until OK, which sets the
    table in one step. A table that is not allowed says why, and OK is off for as long, also if it
    was so before. While a cell is being typed in, the table is checked a moment after the last
    letter. Until then OK stays as it was, and makes that check before it sets anything.

    After OK, `is_changed` says whether the element has another table now, and `removed_links` names
    the links that went with it, as "Weir.Town → Chart".
    """

    def __init__(self, element: FieldElement | PlainElement, field: Field, graph: ModelGraph,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.is_changed = False
        self.removed_links: list[str] = []
        self._element, self._graph = element, graph
        # Its headings can go by another value of the element
        self._field = next(present for present in element.present_fields() if present.key == field.key)
        self._given = element.parameter(self._field)
        self.setWindowTitle(f"{element.name} — {self._field.label}")
        self.setModal(True)
        self.setStyleSheet(f"QDialog {{ background: {PANEL_BG}; }}")

        self._reason = RedReason()
        self._ok, cancel = ok_and_cancel()
        self._ok.setDefault(True)
        self._ok.setToolTip("OK (Ctrl+Enter)\nSet the table and close the window")
        self._ok.clicked.connect(self._on_ok)
        cancel.clicked.connect(self.reject)
        # A shortcut, as Enter alone or with Ctrl presses the button that has the keyboard
        ok_key = QShortcut(self)
        ok_key.setKeys([QKeySequence("Ctrl+Return"), QKeySequence("Ctrl+Enter")])
        ok_key.setAutoRepeat(False)
        ok_key.activated.connect(self._on_ok_key)

        self._check_later = QTimer(self)        # active as long as a check is owed
        self._check_later.setSingleShot(True)
        self._check_later.setInterval(_CHECK_AFTER)
        self._check_later.timeout.connect(self._check)
        self._editor = _WholeTable(self._field, self._given, self._on_change, element, graph)
        self._editor.cell_left.connect(self._check_if_owed)

        ends = QHBoxLayout()
        ends.setSpacing(10)
        ends.addWidget(self._reason, stretch=1)
        ends.addWidget(cancel)
        ends.addWidget(self._ok)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)
        layout.addWidget(self._editor, stretch=1)
        layout.addLayout(ends)

        in_order = [*self._editor.controls(), cancel, self._ok]
        for control, following in pairwise(in_order):
            self.setTabOrder(control, following)

        # Beside each other, two formulas need more room than two numbers
        is_wide = any(column.kind == "formula" for column in self._field.columns)
        self.resize(640 if is_wide else 480, self.sizeHint().height())
        self._is_fitted = False
        self._editor.take_keyboard()
        self._check()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._is_fitted:
            # Only now the table has its width, which says how many lines its headings need
            self._is_fitted = True
            self.layout().invalidate()
            self.resize(self.width(), self.sizeHint().height())

    def done(self, result: int) -> None:
        self._check_later.stop()
        super().done(result)

    def _on_change(self, *_) -> None:
        if self._editor.is_typing:
            self._check_later.start()
        else:
            self._check()

    def _check_if_owed(self) -> None:
        if self._check_later.isActive():
            self._check()

    def _check(self) -> None:
        self._check_later.stop()
        problem = editing.table_problem(self._graph, self._element.id, self._field.key, self._editor.rows())
        self._reason.show_reason(problem)
        self._ok.setEnabled(not problem)

    def _on_ok_key(self) -> None:
        self._editor.leave_cell()
        self._on_ok()

    def _on_ok(self) -> None:
        self._check_if_owed()
        if not self._ok.isEnabled():
            return
        rows      = self._editor.rows()
        old_rows  = self._editor.old_rows() if self._field.key == self._element.OUTLETS else None
        is_other  = old_rows is not None and old_rows != list(range(len(self._given)))
        if is_other or not _is_same_table(rows, self._given):
            self.removed_links = editing.set_parameters(
                self._graph, self._element.id, {self._field.key: rows}, rows=old_rows)
            self.is_changed = True
        self.accept()


def _is_same_table(first: list[list], second: list[list]) -> bool:
    """2.0 is the number 2, but True is not the number 1."""
    def yes_or_no(table: list[list]) -> list[list[bool]]:
        return [[isinstance(cell, bool) for cell in row] for row in table]

    return first == second and yes_or_no(first) == yes_or_no(second)


class _WholeTable(TableEditor):
    """The table with its buttons, as high as the window has room for."""

    ADD, REMOVE, IMPORT = "Add row", "Remove row", "Import CSV"

    cell_left = pyqtSignal()    # a cell is no longer open

    def __init__(self, field: Field, value: object, store, element: FieldElement | PlainElement, graph: ModelGraph):
        self.is_typing = False      # while a change is told that comes from a letter in an open cell
        self._element  = element
        self._buttons: list[QPushButton] = []
        self._clear_button: QPushButton | None = None
        super().__init__(field, value, store, FormulaWords(graph, element))
        self.layout().setAlignment(self._table, Qt.AlignmentFlag(0))       # or it would not grow
        self.layout().setSpacing(8)

    def take_keyboard(self) -> None:
        """Begin in the first cell."""
        self._table.setFocus()
        if self.rows():
            self._table.setCurrentCell(0, 0)

    def controls(self) -> list[QWidget]:
        """In the order of the Tab key."""
        return [self._table, *self._buttons]

    def leave_cell(self) -> None:
        """Take the text of the cell that is open, if there is one."""
        self._table.itemDelegate().leave_cell()

    def _on_cell_typed(self, row: int, column: int, text: str) -> None:
        self.is_typing = True
        super()._on_cell_typed(row, column, text)
        self.is_typing = False

    def _on_cell_closed(self) -> None:
        super()._on_cell_closed()
        self.cell_left.emit()

    def _make_table(self, columns: tuple[Field, ...]) -> FieldTable:
        return _LargeTable(columns)

    def _make_delegate(self, columns: tuple[Field, ...], words: FormulaWords, table: FieldTable) -> CellDelegate:
        return _KeysOfTable(columns, words, table)

    def _make_buttons(self) -> list[QPushButton]:
        buttons = super()._make_buttons()
        self._clear_button = self._button("Clear all", self._clear_all)
        buttons.insert(2, self._clear_button)
        if isinstance(self._element, Reservoir):
            buttons.append(self._button("Preview", self._preview, "Show the curves of the table as it is now"))
        self._buttons = buttons
        return buttons

    def _enable_buttons(self, *_) -> None:
        super()._enable_buttons()
        if self._clear_button is not None:
            self._clear_button.setEnabled(bool(self.rows()))

    def _clear_all(self) -> None:
        self._replace_rows([])

    def _import_csv(self) -> None:
        columns  = self._field.columns
        required = [column for column in columns if not column.optional]        # which come first
        import_csv(self, "Import CSV", [column.label for column in columns], len(required), self._take_rows)

    def _take_rows(self, rows: list[list[float]]) -> None:
        """The rows of a file. Those of a series can stand in any order there, but not in its table."""
        self._replace_rows(sorted(rows, key=lambda row: row[0]) if isinstance(self._element, TimeSeries) else rows)

    def _preview(self) -> None:
        problem = self._field.problem(self.rows())
        if problem:
            QMessageBox.information(self, "No Preview", problem)
        elif len(self.rows()) < 2:
            QMessageBox.information(
                self, "No Data", "Enter at least 2 rows with Elevation and Volume values first.")
        else:
            CurvePreviewDialog(self.rows(), self._element.volume_units, parent=self).exec()


class _LargeTable(FieldTable):
    """
    As high as there is room, with FORM_TABLE_ROWS rows at first. Enter goes to the cell below. Tab
    goes to the next cell and, after the last one, out of the table. With Ctrl it goes out at once.
    """

    _FEWEST = 3     # rows, in the lowest window

    def __init__(self, columns: tuple[Field, ...]):
        super().__init__(columns)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def go_down(self) -> None:
        if self.currentRow() + 1 < self.rowCount():
            self.setCurrentCell(self.currentRow() + 1, self.currentColumn())

    def keyPressEvent(self, event) -> None:
        if event.key() in _ENTER:       # which would press OK
            self.go_down()
        elif event.key() in _TAB and event.modifiers() & _CTRL:
            self.go_out(_goes_on(event))
        else:
            super().keyPressEvent(event)

    def is_at_end(self, forward: bool) -> bool:
        """Whether no cell comes after the current one, or before it."""
        end = (self.rowCount() - 1, self.columnCount() - 1) if forward else (0, 0)
        return self.currentRow() < 0 or (self.currentRow(), self.currentColumn()) == end

    def go_out(self, forward: bool) -> None:
        """Give the keyboard to the control after the table, or to the one before it."""
        self.setTabKeyNavigation(False)
        super().focusNextPrevChild(forward)
        self.setTabKeyNavigation(True)

    def focusNextPrevChild(self, forward: bool) -> bool:
        if not self.is_at_end(forward):
            return super().focusNextPrevChild(forward)
        self.go_out(forward)
        return True

    def fit(self) -> None:
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:
        return False

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self._height_of(FORM_TABLE_ROWS))

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), self._height_of(self._FEWEST))

    def _height_of(self, rows: int) -> int:
        return self._headings_height(self.width()) + FORM_TABLE_ROW_H * rows + 2 * self.frameWidth()


class _KeysOfTable(CellDelegate):
    """The keys do the same in an open cell as in the table, and take its text first."""

    def __init__(self, columns: tuple[Field, ...], words: FormulaWords, parent: _LargeTable):
        super().__init__(columns, words, parent)
        self._open: QWidget | None = None

    def createEditor(self, parent, option, index) -> QWidget:
        self._open = super().createEditor(parent, option, index)
        return self._open

    def destroyEditor(self, editor, index) -> None:
        self._open = None
        super().destroyEditor(editor, index)

    def leave_cell(self) -> None:
        if self._open is not None:
            editor = self._open
            if isinstance(editor, FormulaLine):
                editor.close_list()
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, self.EndEditHint.NoHint)

    def eventFilter(self, editor: QWidget, event: QEvent) -> bool:
        table = self.parent()
        if event.type() != QEvent.Type.KeyPress:
            return super().eventFilter(editor, event)
        if event.key() in _ENTER:       # with Ctrl it is the shortcut of OK and does not come here
            self.leave_cell()
            table.go_down()
            return True
        if event.key() in _TAB and (event.modifiers() & _CTRL or table.is_at_end(_goes_on(event))):
            self.leave_cell()
            table.go_out(_goes_on(event))
            return True
        return super().eventFilter(editor, event)


# ── The curves of a reservoir ─────────────────────────────────────────────────

class CurvePreviewDialog(QDialog):
    """Non-modal Matplotlib preview of the E-V (and E-A) bathymetry curves."""

    def __init__(self, bathymetry: list[list], volume_units: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bathymetry Curve Preview")
        self.setMinimumSize(620, 380)
        self.setStyleSheet(f"QDialog {{ background: {PANEL_BG}; }}")

        from matplotlib.figure import Figure
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        # Parse data
        ev_rows = sorted(
            [(float(r[0]), float(r[1])) for r in bathymetry
             if len(r) >= 2 and r[0] is not None and r[1] is not None],
            key=lambda x: x[0]
        )
        ea_rows = sorted(
            [(float(r[0]), float(r[2])) for r in bathymetry
             if len(r) >= 3 and r[2] is not None and r[0] is not None],
            key=lambda x: x[0]
        )

        has_area = len(ea_rows) >= 2
        ncols    = 2 if has_area else 1

        fig = Figure(facecolor=PANEL_BG, figsize=(ncols * 4, 3.5), tight_layout=True)
        import matplotlib as mpl
        mpl.rcParams.update({"axes.edgecolor": CHART_FRAME, "axes.labelsize": 10})

        if ev_rows:
            vols  = [r[1] for r in ev_rows]
            elevs = [r[0] for r in ev_rows]
            ax1   = fig.add_subplot(1, ncols, 1)
            ax1.plot(vols, elevs, "o-", color=CAT_STOCK, linewidth=1.8, markersize=5)
            ax1.set_xlabel(f"Volume ({volume_units})")
            ax1.set_ylabel("Elevation (m)")
            ax1.set_title("E-V Curve")
            ax1.grid(True, color=BORDER_SUBTLE, linewidth=0.7)
            ax1.set_axisbelow(True)

        if has_area:
            a_elevs = [r[0] for r in ea_rows]
            areas   = [r[1] for r in ea_rows]
            ax2     = fig.add_subplot(1, 2, 2)
            ax2.plot(areas, a_elevs, "o-", color=CAT_INPUT, linewidth=1.8, markersize=5)
            ax2.set_xlabel("Area (m²)")
            ax2.set_ylabel("Elevation (m)")
            ax2.set_title("E-A Curve")
            ax2.grid(True, color=BORDER_SUBTLE, linewidth=0.7)
            ax2.set_axisbelow(True)

        canvas = FigureCanvasQTAgg(fig)
        root.addWidget(canvas)

        close_btn = QPushButton("Close")
        close_btn.setFixedWidth(80)
        close_btn.clicked.connect(self.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)
