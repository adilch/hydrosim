"""The statistics of the series of a chart, as a table: the third view of a results tab."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableView, QVBoxLayout, QWidget,
)

from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import (
    APP_BG, BORDER_SUBTLE, PANEL_BG, SURFACE_ACTIVE, SURFACE_QUIET, TEXT_PRIMARY, TEXT_SECONDARY,
)

# What the columns are, by the names that summarise() gives
_HELP = {
    "Lowest":       "The lowest value of all steps.",
    "Highest":      "The highest value of all steps.",
    "Mean":         "The mean of the values of all steps.",
    "Last":         "The value of the last step.",
    "Total":        "All values times the days in a step, added up: the rain in mm from mm/day, "
                    "or the volume in m3 from m3/day. Only for outputs with units that end in /day or /d, "
                    "and not for those of a Peak.",
    "Days above 0": "The days with a value above 0, for days of overflow, shortage or pumping. "
                    "What is only a rounding error does not count. With very large flows rounding can count "
                    "all the same, and “Highest” then shows how small it is.",
}

# A cell shows so many digits, or more where the runs would look the same with these
DIGITS_OF_ONE    = 6
_DIGITS_OF_MANY  = 4
# and so many of a number that is too small for the decimals of the others
_DIGITS_OF_SMALL = 2

# How high a row is, by the lines in a cell: one for one run, and two for many
_ROW_HEIGHTS = {1: 26, 2: 42}

# The names of the series take at most so many pixels, so that some columns fit beside them
_WIDEST_NAME  = 200
_NAME_PADDING = 8       # at each side


def is_per_day(units: str) -> bool:
    """Whether to add up the days makes sense: not for a level, a volume or a flow in m3/s."""
    return units.replace(" ", "").lower().endswith(("/day", "/d"))


@dataclass
class SeriesStatistics:
    name:   str
    units:  str
    values: dict[str, tuple[float, float | None, float | None]]     # as summarise() gives them
    adds_up: bool = True    # False if a sum of the values means nothing, whatever the units are

    @property
    def has_total(self) -> bool:
        return self.adds_up and is_per_day(self.units)


@dataclass
class Statistics:
    """What the view shows."""
    steps:  str     # which steps it is about, in a sentence
    runs:   int = 1
    series: list[SeriesStatistics] = field(default_factory=list)


def number_texts(values: list[float], digits: int) -> list[str]:
    """
    Numbers that belong together, all with the same decimals: enough for `digits` digits of the
    largest, and to tell the lowest from the highest. Zeros that all have at the end are left out.
    A number below 1 has decimals of its own if these are too few for it: 0.25 beside 1,000.
    So only 0 reads as 0.
    """
    finite   = [value for value in values if math.isfinite(value)]
    size     = max(map(abs, finite), default=0.0)
    distance = max(finite, default=0.0) - min(finite, default=0.0)
    if size and not 1e-6 <= size < 1e15:
        texts, decimals = [f"{value:.{digits}g}" for value in values], math.inf
    else:
        decimals = digits - 1 - _power(size) if size else 0
        if distance > 1e-9 * size:      # else they differ by rounding only
            decimals = max(decimals, 1 - _power(distance))
        texts = [f"{value:,.{max(0, decimals)}f}" for value in values]
        while all(text[-1:] == "0" and "." in text for text, value in zip(texts, values)
                  if math.isfinite(value)) and finite:
            texts = [text[:-1].rstrip(".") if math.isfinite(value) else text
                     for text, value in zip(texts, values)]
    for n, value in enumerate(values):
        if math.isnan(value):
            texts[n] = "no number"
        elif math.isinf(value):
            texts[n] = "infinite" if value > 0 else "-infinite"
        elif value == 0:
            texts[n] = texts[n].lstrip("-")
        elif abs(value) < 1 and decimals < _DIGITS_OF_SMALL - 1 - _power(abs(value)):
            texts[n] = number_texts([value], _DIGITS_OF_SMALL)[0]
    return texts


def _power(value: float) -> int:
    """Of 10, such as 2 for all from 100 to 999."""
    return math.floor(math.log10(value))


class _StatisticsModel(QAbstractTableModel):
    """A row for each series, a column for each statistic."""

    _FG    = QColor(TEXT_PRIMARY)
    _RIGHT = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    _LEFT  = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def __init__(self, shown: Statistics, shorten: Callable[[str], str], parent=None):
        """shorten: makes the name of a series fit its place. The tooltip has it in full."""
        super().__init__(parent)
        self._shown   = shown
        self._shorten = shorten
        self._names   = list(_HELP)

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._shown.series)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self._names)

    def headerData(self, section: int, orientation, role=Qt.ItemDataRole.DisplayRole):
        across = orientation == Qt.Orientation.Horizontal
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return self._RIGHT if across else self._LEFT
        if across and role == Qt.ItemDataRole.DisplayRole:
            return self._names[section].replace(" ", "\n", 1)    # "Days above 0" in two lines
        if across and role == Qt.ItemDataRole.ToolTipRole:
            return _HELP[self._names[section]]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._shorten(self._shown.series[section].name)
        if role == Qt.ItemDataRole.ToolTipRole:
            series = self._shown.series[section]
            return series.name + (f", in {series.units}" if series.units not in ("", "-") else "")
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        series, name = self._shown.series[index.row()], self._names[index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(self._values(series, name))
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return self._RIGHT
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._FG
        if role == Qt.ItemDataRole.ToolTipRole and name == "Total":
            if series.has_total:
                return f"In {series.units[:series.units.rindex('/')].strip()}"
            if not series.adds_up:
                return "To add up the highest or lowest value so far day by day means nothing."
            return ("Only for values per day, with units that end in /day or /d, such as mm/day or ML/d. "
                    "To add up a level, a volume or a flow in m3/s day by day means nothing.")
        return None

    def copied(self) -> str:
        """The whole table for a spreadsheet, with one number in each cell."""
        many  = self._shown.runs > 1
        lines = [["Series", *(name + end for name in self._names
                              for end in (("", "_p5", "_p95") if many else ("",)))]]    # as in the export
        for series in self._shown.series:
            cells = [series.name]
            for name in self._names:
                values = self._values(series, name) or [None] * (3 if many else 1)
                cells += ["" if value is None else f"{value:.15g}" if math.isfinite(value)
                          else number_texts([value], 1)[0] for value in values]
            lines.append(cells)
        return "\n".join("\t".join(cells) for cells in lines)

    @staticmethod
    def _values(series: SeriesStatistics, name: str) -> list[float]:
        """The value of one run, or the median and the ends of the range. Nothing if it makes no sense."""
        if name == "Total" and not series.has_total:
            return []
        return [value for value in series.values[name] if value is not None]

    @staticmethod
    def _text(values: list[float]) -> str:
        texts = number_texts(values, DIGITS_OF_ONE if len(values) == 1 else _DIGITS_OF_MANY)
        if len(texts) < 3 or all(map(math.isnan, values)):
            return texts[0] if texts else ""
        return "{}\n({} to {})".format(*texts)      # in two lines, so that all columns are in sight


class StatisticsWidget(QWidget):
    """
    work_out: gives what to show. It is asked when the view is looked at and not before, because it
              can take a while for many runs.
    """

    def __init__(self, work_out: Callable[[], Statistics], parent=None):
        super().__init__(parent)
        self._work_out    = work_out
        self._out_of_date = True
        self.setStyleSheet(f"background: {PANEL_BG};")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header bar, like that of the data table
        head = QWidget()
        head.setFixedHeight(34)
        head.setStyleSheet(f"background: {APP_BG}; border-bottom: 1px solid {BORDER_SUBTLE};")
        in_head = QHBoxLayout(head)
        in_head.setContentsMargins(12, 0, 10, 0)
        in_head.setSpacing(8)
        icon = QLabel("Σ")
        icon.setFont(theme.font(17))
        icon.setStyleSheet(f"color: {TEXT_SECONDARY}; background: transparent;")
        in_head.addWidget(icon)
        title = QLabel("Statistics")
        title.setFont(theme.font(15))
        title.setStyleSheet(f"color: {TEXT_PRIMARY}; font-weight: 700; background: transparent;")
        in_head.addWidget(title)
        in_head.addStretch()
        self._copy_btn = QPushButton("Copy")
        self._copy_btn.setProperty("compact", True)
        self._copy_btn.setToolTip("Copy the statistics to the clipboard, with one number in each cell")
        self._copy_btn.setStyleSheet(
            f"QPushButton {{ border: 1px solid {BORDER_SUBTLE}; border-radius: 5px; "
            f"background: {PANEL_BG}; color: {TEXT_PRIMARY}; }}"
            f"QPushButton:hover {{ background: {SURFACE_ACTIVE}; }}"
        )
        self._copy_btn.clicked.connect(self._copy_to_clipboard)
        in_head.addWidget(self._copy_btn)
        root.addWidget(head)

        self._says = QLabel()
        self._says.setWordWrap(True)
        self._says.setFont(theme.font(13))
        self._says.setContentsMargins(12, 6, 12, 6)
        self._says.setStyleSheet(f"color: {TEXT_SECONDARY}; background: {PANEL_BG};")
        root.addWidget(self._says)

        self._view = QTableView()
        self._view.setAlternatingRowColors(True)
        self._view.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self._view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self._view.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self._view.setHorizontalScrollMode(QTableView.ScrollMode.ScrollPerPixel)
        across, down = self._view.horizontalHeader(), self._view.verticalHeader()
        across.setMinimumSectionSize(72)
        across.setHighlightSections(False)
        down.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        down.setHighlightSections(False)
        down.setMaximumWidth(_WIDEST_NAME)
        self._view.setStyleSheet(
            f"QTableView {{ border: none; border-top: 1px solid {BORDER_SUBTLE}; background: {PANEL_BG}; "
            f"color: {TEXT_PRIMARY}; alternate-background-color: {SURFACE_QUIET}; gridline-color: {BORDER_SUBTLE}; }}"
            f"QTableView::item {{ color: {TEXT_PRIMARY}; padding: 0px 4px; }}"
            f"QHeaderView {{ background: {APP_BG}; }}"
            f"QHeaderView::section {{ background: {APP_BG}; color: {TEXT_PRIMARY}; "
            f"font-weight: 600; border: none; "
            f"border-bottom: 1px solid {BORDER_SUBTLE}; padding: 4px {_NAME_PADDING}px; }}"
            f"QTableCornerButton::section {{ background: {APP_BG}; border: none; "
            f"border-bottom: 1px solid {BORDER_SUBTLE}; }}"
        )
        root.addWidget(self._view, stretch=1)

    def refresh(self) -> None:
        """To call when it would show something else than before."""
        self._out_of_date = True
        if self.isVisible():
            self._show_new()

    def showEvent(self, event) -> None:
        if self._out_of_date:
            self._show_new()
        super().showEvent(event)

    def _show_new(self) -> None:
        self._out_of_date = False
        shown = self._work_out()
        says  = [shown.steps]
        if shown.series and shown.runs > 1:
            says.append(f"Worked out for each of the {shown.runs:,} runs: the median of the runs and, in "
                        f"brackets, the 5th to the 95th percentile, between which 9 of 10 runs are.")
        if any(math.isnan(value) for series in shown.series for values in series.values.values()
               for value in values if value is not None):
            says.append("“no number”: the value in some step could not be told, so there is none for the run."
                        if shown.runs == 1 else
                        "“no number”: the value in some step of a run could not be told, so there is none "
                        "for the runs.")
        self._says.setText(" ".join(says))
        old = self._view.model()
        self._view.setModel(_StatisticsModel(shown, self._shorten, self._view))
        if old is not None:
            old.deleteLater()
        self._view.verticalHeader().setDefaultSectionSize(_ROW_HEIGHTS[1 if shown.runs == 1 else 2])
        self._view.resizeColumnsToContents()

    def _shorten(self, name: str) -> str:
        """In the middle: the outputs of one element differ only at the end. Qt would cut that off."""
        font = self._view.verticalHeader().font()
        font.setWeight(QFont.Weight.DemiBold)
        return QFontMetrics(font).elidedText(
            name, Qt.TextElideMode.ElideMiddle, _WIDEST_NAME - 2 * _NAME_PADDING - 2)

    def _copy_to_clipboard(self) -> None:
        """The whole table as tab-separated text."""
        QApplication.clipboard().setText(self._view.model().copied())
