"""
Results Dashboard — GoldSim-style result viewer using Matplotlib.

Architecture:
  ResultsDashboard   QMainWindow — single window, always-on-top of canvas
    QTabWidget       one tab per TimeHistoryResult element
      ResultTab      series manager (left) | chart, table or statistics (right)
        SeriesManagerPanel   checkbox / axis / colour per series
        PlotCanvas           Matplotlib FigureCanvas + MATLAB-style toolbar
        DataTableWidget      scrollable table, rows = visible time range (Option A)
        StatisticsWidget     one row per series, also of the visible time range
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import matplotlib as mpl
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.backends.backend_qtagg import (
    FigureCanvasQTAgg,
    NavigationToolbar2QT,
)

from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QValidator
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QMainWindow, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QStatusBar,
    QTabWidget, QTableView,
    QVBoxLayout, QWidget,
)

from hydrosim.engine.statistics import summarise
from hydrosim.gui import icons
from hydrosim.gui.results.file_names import file_names
from hydrosim.gui.results.range_band import RangeBand
from hydrosim.gui.results.statistics_view import (
    DIGITS_OF_ONE, SeriesStatistics, Statistics, StatisticsWidget, number_texts,
)
from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import (
    APP_BG, BORDER_STRONG, BORDER_SUBTLE, CHART_FRAME, CHART_MEDIAN,
    ON_ACCENT, PANEL_BG, SEL_BLUE, SEL_BLUE_HOVER, SEL_TINT, SERIES_COLOURS,
    SURFACE_ACTIVE, SURFACE_QUIET, TEXT_PRIMARY, TEXT_SECONDARY, WARN_TEXT,
)
from hydrosim.model.elements.peak import Peak
from hydrosim.model.elements.timehistory import TimeHistoryResult
from hydrosim.model.fields import number_text, runs_text, step_text, steps_text

if TYPE_CHECKING:
    from hydrosim.engine.results import ResultsStore
    from hydrosim.model.graph import ModelGraph

# ── Matplotlib global style (MATLAB-like) ─────────────────────────────────────

mpl.rcParams.update({
    "axes.facecolor":      PANEL_BG,
    "figure.facecolor":    PANEL_BG,
    "axes.edgecolor":      CHART_FRAME,
    "axes.labelcolor":     TEXT_PRIMARY,
    "axes.labelsize":      11,
    "axes.labelweight":    "bold",
    "axes.titlesize":      12,
    "axes.titleweight":    "bold",
    "axes.titlelocation":  "left",
    "axes.grid":           True,
    "grid.color":          BORDER_SUBTLE,
    "grid.linewidth":      0.8,
    "xtick.color":         TEXT_PRIMARY,
    "ytick.color":         TEXT_PRIMARY,
    "xtick.labelsize":     10,
    "ytick.labelsize":     10,
    "lines.linewidth":     1.5,
    "lines.antialiased":   True,
    "font.family":         "sans-serif",
    "font.size":           10,
    "legend.fontsize":     9,
    "legend.framealpha":   0.85,
    "legend.edgecolor":    BORDER_STRONG,
    "savefig.dpi":         150,
    "savefig.bbox":        "tight",
})


# ── SeriesConfig ──────────────────────────────────────────────────────────────

@dataclass
class SeriesConfig:
    """
    Configuration for one plotted series.
    unc_low / unc_high are the ends of the band of several runs, None for a single one.
    """
    element_id: str
    port_name:  str
    label:      str            # "ElementName.port_name"
    axis:       str = "left"   # "left" | "right"
    colour:     str = ""       # hex, auto-assigned when empty
    visible:    bool = True
    units:      str = "-"
    adds_up:    bool = True    # False for the highest value so far, whose sum means nothing

    unc_low:  np.ndarray | None = None
    unc_high: np.ndarray | None = None


# ── SeriesRow ─────────────────────────────────────────────────────────────────

class _SeriesRow(QWidget):
    """One row in the series manager: [✓] label  [Left▼]  [■ colour]"""

    changed = pyqtSignal()

    def __init__(self, config: SeriesConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self.setFixedHeight(38)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 8, 0)
        lay.setSpacing(7)

        # Colour swatch (left, prominent)
        self._colour_btn = QPushButton()
        self._colour_btn.setFixedSize(16, 16)
        self._colour_btn.setStyleSheet(
            f"background: {config.colour}; border: none; border-radius: 3px;"
        )
        self._colour_btn.setToolTip("Click to change colour")
        self._colour_btn.clicked.connect(self._pick_colour)
        lay.addWidget(self._colour_btn)

        # Visibility checkbox
        self._cb = QCheckBox()
        self._cb.setChecked(config.visible)
        self._cb.setFixedWidth(16)
        self._cb.toggled.connect(self._on_toggle)
        lay.addWidget(self._cb)

        # Series label — elided with tooltip for long names
        short = config.label if len(config.label) <= 22 else config.label[:20] + "…"
        lbl = QLabel(short)
        lbl.setFont(theme.font(13))
        lbl.setStyleSheet(f"color: {TEXT_PRIMARY};")
        lbl.setToolTip(config.label)
        lay.addWidget(lbl, stretch=1)

        # Axis assignment: compact "L" / "R" with tooltip
        self._axis_combo = QComboBox()
        self._axis_combo.addItem("L", "left")
        self._axis_combo.addItem("R", "right")
        self._axis_combo.setCurrentIndex(0 if config.axis == "left" else 1)
        self._axis_combo.setProperty("compact", True)
        self._axis_combo.setToolTip("Left axis / Right axis")
        self._axis_combo.currentIndexChanged.connect(self._on_axis_change)
        lay.addWidget(self._axis_combo)

    def _on_toggle(self, checked: bool) -> None:
        self.config.visible = checked
        self.changed.emit()

    def _on_axis_change(self, index: int) -> None:
        self.config.axis = "left" if index == 0 else "right"
        self.changed.emit()

    def _pick_colour(self) -> None:
        col = QColorDialog.getColor(QColor(self.config.colour), self)
        if col.isValid():
            self.config.colour = col.name()
            self._colour_btn.setStyleSheet(
                f"background: {self.config.colour}; "
                f"border: 1px solid {BORDER_STRONG}; border-radius: 3px;"
            )
            self.changed.emit()


# ── SeriesManagerPanel ────────────────────────────────────────────────────────

class SeriesManagerPanel(QWidget):
    """Left sidebar: one _SeriesRow per connected series."""

    series_changed = pyqtSignal()

    def __init__(self, configs: list[SeriesConfig], parent=None):
        super().__init__(parent)
        self.setMinimumWidth(180)
        self.setMaximumWidth(500)
        self.setStyleSheet(
            f"background: {PANEL_BG}; border-right: 1px solid {BORDER_SUBTLE};"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header with series count badge
        hdr = QWidget()
        hdr.setFixedHeight(36)
        hdr.setStyleSheet(
            f"background: {APP_BG}; border-bottom: 1px solid {BORDER_SUBTLE};"
        )
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(12, 0, 10, 0)
        hdr_lbl = QLabel("Series")
        hdr_lbl.setFont(theme.font(15))
        hdr_lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-weight: 700; background: transparent;")
        hdr_lay.addWidget(hdr_lbl)
        hdr_lay.addStretch()
        badge = QLabel(str(len(configs)))
        badge.setFont(theme.font(12))
        badge.setStyleSheet(
            f"background: {SEL_TINT}; color: {SEL_BLUE}; border-radius: 8px; "
            f"padding: 1px 7px; font-weight: 600;"
        )
        hdr_lay.addWidget(badge)
        root.addWidget(hdr)

        # Column labels
        sub = QWidget()
        sub.setFixedHeight(22)
        sub_lay = QHBoxLayout(sub)
        sub_lay.setContentsMargins(10, 0, 8, 0)
        sub_lay.setSpacing(7)
        for text, width in [("", 16), ("", 16), ("Name", 0), ("Axis", 40)]:
            l = QLabel(text)
            l.setFont(theme.font(12))
            l.setStyleSheet(f"color: {TEXT_SECONDARY}; background: transparent;")
            if width:
                l.setFixedWidth(width)
            else:
                l.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            sub_lay.addWidget(l)
        sub.setStyleSheet(f"background: {SURFACE_QUIET}; border-bottom: 1px solid {BORDER_SUBTLE};")
        root.addWidget(sub)

        # Rows
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        content.setStyleSheet(f"background: {PANEL_BG};")
        self._rows_layout = QVBoxLayout(content)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(0)

        for cfg in configs:
            row = _SeriesRow(cfg)
            row.changed.connect(self.series_changed)
            self._rows_layout.addWidget(row)

        self._rows_layout.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)


# ── PlotCanvas ────────────────────────────────────────────────────────────────

class PlotCanvas(QWidget):
    """
    Matplotlib FigureCanvas + MATLAB-style NavigationToolbar2QT.
    Supports dual Y-axis (left + right).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {PANEL_BG};")

        self.fig = Figure(facecolor=PANEL_BG)

        self.ax1 = self.fig.add_subplot(111)   # left Y-axis
        self.ax2 = self.ax1.twinx()            # right Y-axis
        self.ax2.set_visible(False)
        self._auto_y: tuple[float | None, float | None] = (None, None)      # see set_y_range()

        self.canvas  = FigureCanvasQTAgg(self.fig)
        self.canvas.setStyleSheet(f"background: {PANEL_BG};")
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        self.toolbar.setStyleSheet(
            f"background: {APP_BG}; border-bottom: 1px solid {BORDER_SUBTLE};"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.toolbar)
        lay.addWidget(self.canvas, stretch=1)

    def redraw(
        self,
        time_arr:       np.ndarray,
        configs:        list[SeriesConfig],
        results_store:  "ResultsStore",
        result_element: "TimeHistoryResult",
        legend_loc:     str = "best",
    ) -> None:
        """Clear and redraw all visible series."""
        self.ax1.cla()
        self.ax2.cla()
        self.ax2.set_visible(False)

        has_right = any(c.axis == "right" and c.visible for c in configs)
        if has_right:
            self.ax2.set_visible(True)

        lines_for_legend = []
        has_band = False

        for cfg in configs:
            if not cfg.visible:
                continue
            try:
                arr = results_store.get_series(cfg.element_id, cfg.port_name)
            except KeyError:
                continue

            n   = results_store.completed_steps
            t   = time_arr[:n]
            y   = arr[:n]
            ax  = self.ax1 if cfg.axis == "left" else self.ax2
            col = cfg.colour or SERIES_COLOURS[0]

            ln, = ax.plot(t, y, color=col, linewidth=1.5,
                          label=cfg.label, zorder=3)
            lines_for_legend.append(ln)

            if cfg.unc_low is not None and cfg.unc_high is not None:
                RangeBand(
                    t, cfg.unc_low[:n], cfg.unc_high[:n],
                    alpha=0.18, facecolor=col, zorder=2,
                ).add_to(self.ax1, scale=ax)
                has_band = True

        if has_band:        # in grey, for all the series
            lines_for_legend += [
                Line2D([], [], color=CHART_MEDIAN, linewidth=1.5,
                       label=f"median of {results_store.runs:,} runs"),
                Patch(facecolor=CHART_MEDIAN, alpha=0.3, linewidth=0, label="5% to 95% of the runs"),
            ]

        # Axis labels
        y_label = result_element.y_axis_label or ""
        y_units = result_element.y_axis_units or ""
        if y_units and y_units != "-":
            y_label = f"{y_label} ({y_units})" if y_label else y_units
        # Truncate very long axis labels so they don't crowd the axes
        y_label = (y_label[:32] + "…") if len(y_label or "") > 32 else (y_label or "Value")
        self.ax1.set_ylabel(y_label)
        self.ax1.set_xlabel("Time (days)")

        if has_right:
            self.ax2.set_ylabel("Right axis")

        # Title — left-aligned, slightly above the axes
        title = result_element.title or result_element.name
        title = (title[:50] + "…") if len(title) > 50 else title
        self.ax1.set_title(title, pad=10)

        self._auto_y = (result_element.y_min, result_element.y_max)
        self._set_y_limits(*self._auto_y)

        # Legend — position controlled by caller
        # Remove any existing legend from both axes first
        for ax in (self.ax1, self.ax2):
            if ax.get_legend():
                ax.get_legend().remove()

        if lines_for_legend and legend_loc != "none":
            if legend_loc == "outside right":
                # Place legend to the right of the plot area
                self.fig.subplots_adjust(left=0.10, right=0.76, top=0.91, bottom=0.11)
                self.ax1.legend(
                    handles=lines_for_legend,
                    loc="upper left",
                    bbox_to_anchor=(1.01, 1),
                    borderaxespad=0,
                    framealpha=0.9,
                    edgecolor=BORDER_STRONG,
                )
            else:
                self.fig.subplots_adjust(left=0.10, right=0.93, top=0.91, bottom=0.11)
                self.ax1.legend(
                    handles=lines_for_legend,
                    loc=legend_loc,
                    framealpha=0.85,
                    edgecolor=BORDER_STRONG,
                )
        else:
            # "none" or no series — restore normal margins
            self.fig.subplots_adjust(left=0.09, right=0.91, top=0.93, bottom=0.10)

        for ax in (self.ax1, self.ax2):     # after cla() both have one, see rcParams
            ax.grid(bool(result_element.show_grid))
        self.ax1.set_axisbelow(True)

        # Spine styling
        for spine in self.ax1.spines.values():
            spine.set_color(CHART_FRAME)
        if has_right:
            for spine in self.ax2.spines.values():
                spine.set_color(CHART_FRAME)

        self.canvas.draw_idle()

    def _set_y_limits(self, low: float | None, high: float | None) -> None:
        """Of the left axis. An end that is None stays as it is, which is automatic at first."""
        if low is not None:
            self.ax1.set_ylim(bottom=low)
        if high is not None:
            self.ax1.set_ylim(top=high)

    def set_y_range(self, low: float | None, high: float | None) -> None:
        """
        The left axis from low to high. None is Auto: as redraw() or show_all() left that end,
        whatever it is now.
        """
        auto_low, auto_high = self._auto_y
        self.ax1.yaxis.set_inverted(False)      # as after a range from 60 to 40, which autoscale() keeps
        self.ax1.autoscale(axis="y")
        self._set_y_limits(auto_low if low is None else low, auto_high if high is None else high)

    def show_all(self) -> None:
        """All steps and all values, also those beyond the limits in the settings of the chart."""
        self.ax1.xaxis.set_inverted(False)
        self.ax1.autoscale(axis="x")
        self._auto_y = (None, None)
        self.set_y_range(None, None)
        self.ax2.autoscale(axis="y")


# ── Virtual table model ───────────────────────────────────────────────────────

# In a file, and in what is copied. A time that is read again needs the six decimals, on day
# 36,500 too: see the guide, "Times and dates"
_EXPORTED_TIME  = ".6f"
_EXPORTED_VALUE = ".12g"


class _ResultTableModel(QAbstractTableModel):
    """
    Read-only virtual table model backed by numpy arrays.
    Rows are rendered on-demand — O(1) to load regardless of dataset size.
    No QTableWidgetItem objects are ever created.
    """

    _FG = QColor(TEXT_PRIMARY)
    _ALIGN_RIGHT = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __init__(
        self,
        time_arr: np.ndarray,
        series:   list[tuple[str, np.ndarray]],  # [(label, array), ...]
        indices:  np.ndarray,                     # row indices into time_arr
        parent=None,
    ):
        super().__init__(parent)
        self._time_arr = time_arr
        self._series   = series    # [(label, data_array), ...]
        self._indices  = indices   # filtered row indices

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._indices)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 1 + len(self._series)

    def headerData(self, section: int, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            if section == 0:
                return "Time (days)"
            if 1 <= section <= len(self._series):
                return self._series[section - 1][0]
        elif orientation == Qt.Orientation.Vertical:
            return str(self._indices[section] + 1)  # 1-based row number
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        src_idx  = int(self._indices[row])

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return f"{self._time_arr[src_idx]:.2f}"
            arr = self._series[col - 1][1]
            if src_idx < len(arr):
                return number_texts([arr[src_idx]], DIGITS_OF_ONE)[0]
            return ""

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col > 0:
                return self._ALIGN_RIGHT

        if role == Qt.ItemDataRole.ForegroundRole:
            return self._FG

        return None

    def copied(self) -> str:
        """The whole table for a spreadsheet, with the numbers as in an exported file."""
        lines = ["\t".join(self.headerData(c, Qt.Orientation.Horizontal) for c in range(self.columnCount()))]
        for n in self._indices:
            lines.append("\t".join((
                format(self._time_arr[n], _EXPORTED_TIME),
                *(format(arr[n], _EXPORTED_VALUE) if n < len(arr) else "" for _, arr in self._series))))
        return "\n".join(lines)


# ── DataTableWidget ───────────────────────────────────────────────────────────

class DataTableWidget(QWidget):
    """
    Virtual data table — instantaneous regardless of row count.
    Uses QTableView + QAbstractTableModel so only visible rows are rendered.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {PANEL_BG};")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header bar
        hdr = QWidget()
        hdr.setFixedHeight(34)
        hdr.setStyleSheet(
            f"background: {APP_BG}; border-bottom: 1px solid {BORDER_SUBTLE};"
        )
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(12, 0, 10, 0)
        hdr_lay.setSpacing(8)

        icon_lbl = QLabel("≡")
        icon_lbl.setFont(theme.font(17))
        icon_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; background: transparent;")
        hdr_lay.addWidget(icon_lbl)

        title_lbl = QLabel("Data Table")
        title_lbl.setFont(theme.font(15))
        title_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-weight: 700; background: transparent;"
        )
        hdr_lay.addWidget(title_lbl)
        hdr_lay.addStretch()

        self._row_count_lbl = QLabel()
        self._row_count_lbl.setFont(theme.font(13))
        self._row_count_lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; background: transparent;"
        )
        hdr_lay.addWidget(self._row_count_lbl)

        # Copy to clipboard button
        copy_btn = QPushButton("Copy")
        copy_btn.setProperty("compact", True)
        copy_btn.setToolTip("Copy visible data to clipboard")
        copy_btn.setStyleSheet(
            f"QPushButton {{ border: 1px solid {BORDER_SUBTLE}; border-radius: 5px; "
            f"background: {PANEL_BG}; color: {TEXT_PRIMARY}; }}"
            f"QPushButton:hover {{ background: {SURFACE_ACTIVE}; }}"
        )
        copy_btn.clicked.connect(self._copy_to_clipboard)
        hdr_lay.addWidget(copy_btn)
        root.addWidget(hdr)

        # QTableView (virtual — no items created upfront)
        self._view = QTableView()
        self._view.setAlternatingRowColors(True)
        self._view.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self._view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self._view.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self._view.verticalHeader().setDefaultSectionSize(26)
        self._view.verticalHeader().setVisible(False)
        self._view.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self._view.horizontalHeader().setMinimumSectionSize(80)
        self._view.horizontalHeader().setStretchLastSection(True)
        self._view.setStyleSheet(
            f"QTableView {{ border: none; background: {PANEL_BG}; color: {TEXT_PRIMARY}; "
            f"alternate-background-color: {SURFACE_QUIET}; gridline-color: {BORDER_SUBTLE}; }}"
            f"QTableView::item {{ color: {TEXT_PRIMARY}; padding: 0px 6px; }}"
            f"QHeaderView::section {{ background: {APP_BG}; color: {TEXT_PRIMARY}; "
            f"font-weight: 600; border: none; "
            f"border-bottom: 1px solid {BORDER_SUBTLE}; padding: 4px 8px; }}"
        )
        self._model: _ResultTableModel | None = None
        root.addWidget(self._view, stretch=1)

    def set_data(
        self,
        time_arr:      np.ndarray,
        configs:       list[SeriesConfig],
        results_store: "ResultsStore",
        steps:         slice = slice(None),
        days:          str = "",
    ) -> None:
        """
        Swap in a new virtual model — O(1) regardless of row count.
        Only the rows visible in the viewport are ever rendered.
        `days` says which `steps` these are, if not all.
        """
        if time_arr is None or results_store is None:
            return

        n     = results_store.completed_steps
        t_all = time_arr[:n]

        indices = np.arange(n)[steps]

        # Build series list (only visible series, only completed rows)
        series: list[tuple[str, np.ndarray]] = []
        for cfg in configs:
            if not cfg.visible:
                continue
            try:
                arr = results_store.get_series(cfg.element_id, cfg.port_name)
                series.append((cfg.label, arr))
            except KeyError:
                continue

        # Swap model — this is the only work done on the main thread
        self._model = _ResultTableModel(t_all, series, indices)
        self._view.setModel(self._model)

        rows = f"{len(indices):,} rows"
        self._row_count_lbl.setText(f"{days}  ({rows})" if days else rows)

    def _copy_to_clipboard(self) -> None:
        """Copy visible table data as tab-separated text to the clipboard."""
        if self._model is None:
            return
        from PyQt6.QtWidgets import QApplication
        QApplication.clipboard().setText(self._model.copied())


# ── Boxes for the Y axis ──────────────────────────────────────────────────────

class _AutoBox(QDoubleSpinBox):
    """
    A box for a number, or "Auto". Qt shows such a text only for the smallest number of a box, so
    that is what stands for it, also in a box for an upper limit.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(-1e12, 1e12)
        self.setSpecialValueText("Auto")
        self.set_auto()

    def set_auto(self) -> None:
        self.setValue(self.minimum())

    def number(self) -> float | None:
        """None for Auto."""
        return None if self.value() == self.minimum() else self.value()

    def validate(self, text: str, pos: int) -> tuple[QValidator.State, str, int]:
        """What is typed into the word takes its place, wherever in it the cursor is."""
        word = self.specialValueText()
        if text == word:
            return QValidator.State.Acceptable, text, pos
        if any(letter in word for letter in text):
            text = "".join(letter for letter in text if letter not in word)
            pos  = len(text)
        return super().validate(text, pos)

    def valueFromText(self, text: str) -> float:
        return self.minimum() if text == self.specialValueText() else super().valueFromText(text)

    def fixup(self, text: str) -> str:
        """An empty box is Auto again."""
        return super().fixup(text) if text.strip() else self.specialValueText()

    def stepEnabled(self) -> QDoubleSpinBox.StepEnabledFlag:
        """There is nothing below Auto."""
        return QDoubleSpinBox.StepEnabledFlag.StepUpEnabled if self.number() is None else super().stepEnabled()

    def stepBy(self, steps: int) -> None:
        if self.number() is not None:
            super().stepBy(steps)
        elif steps > 0:
            self.setValue(0.0)


# ── ResultTab ─────────────────────────────────────────────────────────────────

class ResultTab(QWidget):
    """
    One tab's content: SeriesManagerPanel | PlotCanvas / DataTableWidget / StatisticsWidget.
    """

    def __init__(
        self,
        result_element: "TimeHistoryResult",
        results_store:  "ResultsStore",
        graph:          "ModelGraph",
        parent=None,
    ):
        super().__init__(parent)
        self._result_element = result_element
        self._results_store  = results_store
        self._graph          = graph
        self._configs:       list[SeriesConfig] = []
        self._drawn_look:    tuple = ()
        self._summaries:     dict[tuple, dict] = {}     # what summarise() gave for these results

        self._build_configs()

        # ── Layout ────────────────────────────────────────────────────────
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Horizontal splitter: series panel | right content
        from PyQt6.QtWidgets import QSplitter as _HSplit
        self._h_splitter = _HSplit(Qt.Orientation.Horizontal)
        self._h_splitter.setHandleWidth(4)
        self._h_splitter.setChildrenCollapsible(False)
        self._h_splitter.setStyleSheet(
            f"QSplitter::handle:horizontal {{ background: {BORDER_SUBTLE}; "
            f"border-left: 1px solid {BORDER_STRONG}; }}"
            f"QSplitter::handle:horizontal:hover {{ background: {BORDER_STRONG}; }}"
        )
        root.addWidget(self._h_splitter)

        # Left: series manager
        self._series_panel = SeriesManagerPanel(self._configs)
        self._series_panel.series_changed.connect(self._on_series_changed)
        self._h_splitter.addWidget(self._series_panel)

        # Right container: toggle bar + stacked widget
        right_w = QWidget()
        right_col = QVBoxLayout(right_w)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)
        self._h_splitter.addWidget(right_w)
        self._h_splitter.setSizes([250, 9999])
        self._h_splitter.setStretchFactor(0, 0)
        self._h_splitter.setStretchFactor(1, 1)

        # ── Row 1: View toggle (left) + Legend position (right) ────────
        bar1 = QWidget()
        bar1.setFixedHeight(40)
        bar1.setStyleSheet(
            f"background: {APP_BG}; border-bottom: 1px solid {BORDER_SUBTLE};"
        )
        b1_lay = QHBoxLayout(bar1)
        b1_lay.setContentsMargins(12, 0, 12, 0)
        b1_lay.setSpacing(6)

        self._btn_style_active = (
            f"QPushButton {{ background: {SEL_BLUE}; color: {ON_ACCENT}; border: none; "
            f"border-radius: 6px; padding: 0 16px; font-weight: 600; font-size: 12px; }}"
        )
        self._btn_style_inactive = (
            f"QPushButton {{ background: transparent; color: {TEXT_SECONDARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 6px; "
            f"padding: 0 16px; font-size: 12px; }}"
            f"QPushButton:hover {{ background: {SURFACE_ACTIVE}; color: {TEXT_PRIMARY}; }}"
        )

        self._btn_chart = QPushButton("Chart")
        self._btn_table = QPushButton("Data Table")
        self._btn_statistics = QPushButton("Statistics")
        self._view_buttons = (self._btn_chart, self._btn_table, self._btn_statistics)
        for index, b in enumerate(self._view_buttons):
            b.setFixedHeight(28)
            b.setStyleSheet(self._btn_style_inactive if index else self._btn_style_active)
            b.clicked.connect(lambda _checked, index=index: self._switch_view(index))
            b1_lay.addWidget(b)
        b1_lay.addStretch()

        # Legend position — right side of row 1
        leg_lbl = QLabel("Legend:")
        leg_lbl.setFont(theme.font(15))
        leg_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; background: transparent;")
        b1_lay.addWidget(leg_lbl)

        self._legend_combo = QComboBox()
        self._legend_combo.setProperty("compact", True)
        self._legend_combo.setMinimumWidth(140)
        for display, loc in [
            ("Best (auto)",   "best"),
            ("Upper right",   "upper right"),
            ("Upper left",    "upper left"),
            ("Lower right",   "lower right"),
            ("Lower left",    "lower left"),
            ("Upper centre",  "upper center"),
            ("Lower centre",  "lower center"),
            ("Centre right",  "center right"),
            ("Outside right", "outside right"),
            ("Hidden",        "none"),
        ]:
            self._legend_combo.addItem(display, loc)
        self._legend_combo.setCurrentIndex(0)
        self._legend_combo.currentIndexChanged.connect(self._on_legend_changed)
        b1_lay.addWidget(self._legend_combo)

        right_col.addWidget(bar1)

        # ── Row 2: Axis range controls ──────────────────────────────────
        from PyQt6.QtWidgets import QDoubleSpinBox as _DSB
        bar2 = QWidget()
        bar2.setFixedHeight(44)
        bar2.setStyleSheet(
            f"background: {PANEL_BG}; border-bottom: 1px solid {BORDER_SUBTLE};"
        )
        b2_lay = QHBoxLayout(bar2)
        b2_lay.setContentsMargins(12, 0, 12, 0)
        b2_lay.setSpacing(6)

        def _axis_lbl(text):
            l = QLabel(text)
            l.setFont(theme.font(15))
            l.setStyleSheet(f"color: {TEXT_PRIMARY}; font-weight: 600; background: transparent;")
            return l

        def _range_lbl(text):
            l = QLabel(text)
            l.setFont(theme.font(13))
            l.setStyleSheet(f"color: {TEXT_SECONDARY}; background: transparent;")
            return l

        def _spin(lo, hi, val, dec=1):
            s = _DSB()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setValue(val)
            s.setFixedSize(88, 28)
            s.setSpecialValueText("Auto")
            return s

        # Compute data range
        _t0 = float(self._results_store.get_completed_timesteps()[0])
        _t1 = float(self._results_store.get_completed_timesteps()[-1])

        b2_lay.addWidget(_axis_lbl("X Axis:"))
        self._x_lo = _spin(_t0 - 1, _t1 + 1, _t0)
        self._x_hi = _spin(_t0 - 1, _t1 + 1, _t1)
        self._x_untouched = (self._x_lo.value(), self._x_hi.value())    # see _x_range()
        b2_lay.addWidget(self._x_lo)
        b2_lay.addWidget(_range_lbl("to"))
        b2_lay.addWidget(self._x_hi)

        # Vertical separator
        sep = QWidget(); sep.setFixedSize(1, 24)
        sep.setStyleSheet(f"background: {BORDER_STRONG};")
        b2_lay.addSpacing(6)
        b2_lay.addWidget(sep)
        b2_lay.addSpacing(6)

        b2_lay.addWidget(_axis_lbl("Y Axis:"))
        self._y_lo, self._y_hi = _AutoBox(), _AutoBox()
        for box in (self._y_lo, self._y_hi):
            box.setFixedSize(88, 28)
        b2_lay.addWidget(self._y_lo)
        b2_lay.addWidget(_range_lbl("to"))
        b2_lay.addWidget(self._y_hi)

        b2_lay.addStretch()

        self._apply_btn = apply_btn = QPushButton("Apply")
        apply_btn.setProperty("compact", True)
        apply_btn.setStyleSheet(
            f"QPushButton {{ background: {SEL_BLUE}; color: {ON_ACCENT}; border: none; "
            f"border-radius: 6px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {SEL_BLUE_HOVER}; }}"
        )
        apply_btn.clicked.connect(self._apply_range)

        self._reset_btn = reset_btn = QPushButton("Reset")
        reset_btn.setProperty("compact", True)
        reset_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {TEXT_SECONDARY}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 6px; }}"
            f"QPushButton:hover {{ background: {SURFACE_ACTIVE}; color: {TEXT_PRIMARY}; }}"
        )
        reset_btn.clicked.connect(self._reset_range)

        b2_lay.addWidget(apply_btn)
        b2_lay.addWidget(reset_btn)
        right_col.addWidget(bar2)

        # Store refs for reset
        self._t0 = _t0
        self._t1 = _t1

        # ── Stacked widget ─────────────────────────────────────────────
        self._stack = QStackedWidget()

        self._plot  = PlotCanvas()
        self._table = DataTableWidget()
        self._statistics = StatisticsWidget(self._work_out_statistics)
        self._stack.addWidget(self._plot)        # index 0 = chart
        self._stack.addWidget(self._table)       # index 1 = table
        self._stack.addWidget(self._statistics)  # index 2 = statistics
        self._stack.setCurrentIndex(0)           # chart by default

        right_col.addWidget(self._stack, stretch=1)

        # Initial draw
        self._draw()

    def _on_legend_changed(self, _idx: int = 0) -> None:
        """User selected a new legend position — redraw the chart."""
        self._draw()

    def _get_legend_loc(self) -> str:
        """Return the matplotlib loc string for the current dropdown selection."""
        return self._legend_combo.currentData()

    def _switch_view(self, index: int) -> None:
        """Show the chart (0), the data table (1) or the statistics (2)."""
        self._stack.setCurrentIndex(index)
        for i, button in enumerate(self._view_buttons):
            button.setStyleSheet(self._btn_style_active if i == index else self._btn_style_inactive)
        self._refresh_numbers()

    def _x_range(self) -> tuple[float, float]:
        """
        From which day to which day to show. The boxes have one decimal, so the first and the last
        step can be beyond what they say, as 0.6667 is before 0.7. An end is that of the run
        until something else is typed there.
        """
        low, high = self._x_lo.value(), self._x_hi.value()
        return (self._t0 if low == self._x_untouched[0] else low,
                self._t1 if high == self._x_untouched[1] else high)

    def _show_whole_run(self) -> None:
        """In the boxes of the X axis."""
        self._x_lo.setValue(self._t0)
        self._x_hi.setValue(self._t1)
        self._x_untouched = (self._x_lo.value(), self._x_hi.value())

    def _steps_in_range(self) -> slice:
        """
        Both ends are included. A step is on one if it is less than a thousandth of a step away:
        with steps of 0.1 day the one at day 0.3 is at 0.30000000000000004. Of long steps that
        would be more than the one decimal of the boxes can mean.
        """
        times = self._results_store.get_completed_timesteps()
        low, high = self._x_range()
        near  = min(self._results_store.dt / 1000, 0.05)
        first = int(np.searchsorted(times, low - near))
        return slice(first, max(first, int(np.searchsorted(times, high + near, side="right"))))

    def _apply_range(self) -> None:
        """Apply the X range to all three views, and the Y range to the chart."""
        self._plot.ax1.set_xlim(*self._x_range())
        self._plot.set_y_range(self._y_lo.number(), self._y_hi.number())
        self._plot.canvas.draw_idle()
        self._refresh_numbers()

    def _reset_range(self) -> None:
        """Show the whole run, and all values of the chart."""
        self._show_whole_run()
        self._y_lo.set_auto()
        self._y_hi.set_auto()
        self._plot.show_all()
        self._plot.canvas.draw_idle()
        self._refresh_numbers()

    def _refresh_numbers(self) -> None:
        """Those of the table or the statistics, if one of them is in front."""
        if self._stack.currentWidget() is self._table:
            times, steps = self._results_store.get_completed_timesteps(), self._steps_in_range()
            is_whole = steps == slice(0, len(times))
            self._table.set_data(times, self._configs, self._results_store, steps,
                                 "" if is_whole else "Day {} – {}".format(*self._days(*self._x_range())))
        elif self._stack.currentWidget() is self._statistics:
            self._statistics.refresh()

    @staticmethod
    def _days(*times: float) -> list[str]:
        return [number_text(round(time, 2)) for time in times]

    def _work_out_statistics(self) -> Statistics:
        """
        Those of the shown series, for the steps of the X range, like the rows of the table. So
        the first days, in which a model settles, can be left out.
        """
        store, steps = self._results_store, self._steps_in_range()
        times = store.get_completed_timesteps()
        low, high = self._days(*self._x_range())
        boxes = "as in the boxes of the X axis. Reset shows the whole run."
        if steps.start == steps.stop:
            return Statistics(f"The run has no step from day {low} to {high}, {boxes}")
        shown = Statistics(f"Only of day {low} to {high}, {boxes}", store.runs)
        if steps == slice(0, len(times)):
            shown.steps = "Of the whole run, day {} to {}.".format(*self._days(times[0], times[-1]))
        for cfg in self._configs:
            if not cfg.visible:
                continue
            key = (cfg.element_id, cfg.port_name, steps.start, steps.stop)
            if key not in self._summaries:
                try:
                    runs = store.get_runs(cfg.element_id, cfg.port_name)
                except KeyError:
                    continue
                self._summaries[key] = summarise(runs[:, steps], store.dt)
            shown.series.append(SeriesStatistics(cfg.label, cfg.units, self._summaries[key], cfg.adds_up))
        return shown

    def _build_configs(self) -> None:
        """Create a SeriesConfig for each connection feeding this result element."""
        conns = self._graph.get_connections_to(self._result_element.id)
        for i, conn in enumerate(conns):
            try:
                src = self._graph.get_element(conn.from_element_id)
            except KeyError:
                continue
            label = f"{src.name}.{conn.from_port_name}"
            cfg = SeriesConfig(
                element_id=conn.from_element_id,
                port_name=conn.from_port_name,
                label=label,
                colour=SERIES_COLOURS[i % len(SERIES_COLOURS)],
                units=src.output_ports[conn.from_port_name].units,
                adds_up=not isinstance(src, Peak),
            )
            self._configs.append(cfg)

    def _draw(self) -> None:
        time_arr   = self._results_store.get_completed_timesteps()
        legend_loc = self._get_legend_loc()
        for cfg in self._configs:
            try:
                band = self._results_store.get_band(cfg.element_id, cfg.port_name)
            except KeyError:
                band = None
            cfg.unc_low, cfg.unc_high = band or (None, None)
        self._plot.redraw(time_arr, self._configs, self._results_store,
                          self._result_element, legend_loc=legend_loc)
        self._drawn_look = self._look()
        # Table and statistics are populated lazily when user switches to them

    def _on_series_changed(self) -> None:
        self._draw()
        self._refresh_numbers()

    @property
    def title(self) -> str:
        return self._result_element.title or self._result_element.name

    @property
    def view(self) -> int:
        """What is in front, by the number that _switch_view() takes."""
        return self._stack.currentIndex()

    def _look(self) -> tuple:
        """What the drawing takes from the chart's settings."""
        chart = self._result_element
        return (self.title, chart.y_axis_label, chart.y_axis_units,
                chart.y_min, chart.y_max, chart.show_grid)

    def rebind(self, result_element: "TimeHistoryResult") -> None:
        """
        Take the settings from this element, which has the id of the old one. Draws
        again only if they look different, because that undoes the user's zoom.
        """
        self._result_element = result_element
        if self._look() != self._drawn_look:
            self._draw()

    def refresh(self, results_store: "ResultsStore") -> None:
        self._results_store = results_store
        self._summaries.clear()
        t = results_store.get_completed_timesteps()
        if len(t):
            self._t0 = float(t[0])
            self._t1 = float(t[-1])
            self._x_lo.setRange(self._t0 - 1, self._t1 + 1)
            self._x_hi.setRange(self._t0 - 1, self._t1 + 1)
            self._show_whole_run()
        self._draw()
        self._refresh_numbers()

    def close_for_good(self) -> None:
        """Results of many runs can take 400 MB, so they are let go of at once."""
        self._results_store = None
        self.deleteLater()

    def write_csv(self, filepath: str) -> None:
        """
        The time and the series of this chart, in its order and each once, also those that are
        hidden. A chart without series gives the time alone. Raises an error if that fails.
        """
        store  = self._results_store
        series = dict.fromkeys((cfg.element_id, cfg.port_name) for cfg in self._configs)
        df = store.export_dataframe([key for key in series if key in store.tracked_ports])
        df["time_days"] = [format(t, _EXPORTED_TIME) for t in df["time_days"]]
        df.to_csv(filepath, index=False, float_format=f"%{_EXPORTED_VALUE}")

    def export_csv(self, filepath: str) -> None:
        try:
            self.write_csv(filepath)
        except Exception as exc:
            QMessageBox.warning(self, "Export Error", str(exc))


# ── ResultsDashboard ──────────────────────────────────────────────────────────

class OldResultsNote(QWidget):
    """A line above the charts, shown while they are not those of the model as it is now."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        sign = QLabel()
        sign.setPixmap(icons.pixmap("warning", 16, WARN_TEXT))
        self._text = QLabel("The model has changed since this run")
        self._text.setFont(theme.font(13))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 5, 12, 6)
        layout.setSpacing(7)
        layout.addWidget(sign)
        layout.addWidget(self._text, stretch=1)
        self.hide()


class ResultsDashboard(QMainWindow):
    """
    Single persistent window — one tab per TimeHistoryResult.
    Stays open when new results arrive, and shows them instead.

    Its choosers and other dialogs work with the tab that opened them, and the code that
    opened them goes on with it afterwards. A run can end meanwhile, so whatever deletes
    tabs must go through when_free(). Qt deletes a message box together with its tab, and
    if the box is open then, the app crashes.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("HydroSim — Results")
        self.resize(1140, 700)
        self.setMinimumSize(760, 520)
        self.setStyleSheet(f"QMainWindow {{ background: {PANEL_BG}; }}")

        self._tabs:  dict[str, ResultTab] = {}  # element_id → ResultTab
        self._graph: "ModelGraph | None"  = None
        self._shown: "ResultsStore | None" = None     # None while there are no tabs

        # See when_free()
        self._waiting: Callable[[], None] | None = None
        self._free_timer = QTimer(self)
        self._free_timer.setInterval(100)
        self._free_timer.timeout.connect(self._look_again)

        # Tab widget
        self._tab_widget = QTabWidget()
        self._tab_widget.setTabsClosable(False)
        self._tab_widget.setDocumentMode(True)
        self._tab_widget.setStyleSheet(
            f"QTabWidget::pane {{ border: none; background: {PANEL_BG}; }}"
            f"QTabBar {{ background: {APP_BG}; border-bottom: 2px solid {BORDER_SUBTLE}; }}"
            f"QTabBar::tab {{ background: transparent; color: {TEXT_SECONDARY}; "
            f"  font-size: 12px; "
            f"  padding: 8px 20px; min-width: 160px; border: none; "
            f"  border-bottom: 3px solid transparent; margin-bottom: -2px; }}"
            f"QTabBar::tab:selected {{ color: {SEL_BLUE}; font-weight: 700; "
            f"  border-bottom: 3px solid {SEL_BLUE}; background: {PANEL_BG}; }}"
            f"QTabBar::tab:hover:!selected {{ background: {SURFACE_ACTIVE}; color: {TEXT_PRIMARY}; }}"
        )
        self._old = OldResultsNote()
        central   = QWidget()
        layout    = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._old)
        layout.addWidget(self._tab_widget, stretch=1)
        self.setCentralWidget(central)

        # Status bar
        self._status = QStatusBar()
        self._status.setStyleSheet(
            f"QStatusBar {{ background: {APP_BG}; "
            f"border-top: 1px solid {BORDER_SUBTLE}; font-size: 11px; }}"
        )
        self.setStatusBar(self._status)
        self._tab_widget.currentChanged.connect(self._update_status)

        # Menu
        self._build_menu()

    def _build_menu(self) -> None:
        mb = self.menuBar()
        mb.setStyleSheet(f"background: {PANEL_BG};")

        file_menu = mb.addMenu("File")
        file_menu.addAction("Export Current Tab CSV…", self.export_current)
        file_menu.addAction("Export All Tabs CSV…",   self.export_all)
        file_menu.addSeparator()
        file_menu.addAction("Close", self.close)

        view_menu = mb.addMenu("View")
        view_menu.addAction("Zoom to Fit All", self._zoom_fit_all)

    # ── Public API ─────────────────────────────────────────────────────────────

    def set_out_of_date(self, on: bool) -> None:
        """Whether the model has changed since the run that gave what is shown."""
        self._old.setVisible(on)

    def bring_to_front(self) -> None:
        """Open the window, or show it again if it is minimised or behind another one."""
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def show_result(
        self,
        result_element: "TimeHistoryResult",
        results_store:  "ResultsStore",
        graph:          "ModelGraph",
    ) -> None:
        self._graph = graph
        eid = result_element.id

        if eid in self._tabs:
            self._tabs[eid].refresh(results_store)
            self._select_tab(eid)
        else:
            tab = ResultTab(result_element, results_store, graph)
            self._tabs[eid] = tab
            self._tab_widget.addTab(tab, self._tab_text(tab))
            canvas = tab._plot.canvas       # the save button proposes this name
            canvas.get_default_filename = lambda: f"{self._file_names()[tab]}.{canvas.get_default_filetype()}"
            self._select_tab(eid)

        n_tabs = len(self._tabs)
        suffix = f"  ({n_tabs} result{'s' if n_tabs != 1 else ''})"
        self.setWindowTitle(f"Results{suffix}")
        self._shown = results_store
        self._update_status()

    def replace_all(
        self,
        charts:        list[TimeHistoryResult],
        results_store: "ResultsStore",
        graph:         "ModelGraph",
    ) -> None:
        """
        Show new results of these charts in place of all that is shown. A chart that was
        shown before is still in front, and each still as a table or statistics if it was.
        """
        in_front  = next((eid for eid, tab in self._tabs.items() if tab is self._current_tab()), None)
        views     = {eid: tab.view for eid, tab in self._tabs.items()}
        self.setUpdatesEnabled(False)
        try:
            self.close_all_tabs()
            for chart in charts:
                self.show_result(chart, results_store, graph)
            self._select_tab(in_front)
            for element_id, view in views.items():
                if element_id in self._tabs:
                    self._tabs[element_id]._switch_view(view)
        finally:
            self.setUpdatesEnabled(True)

    def rebind(self, graph: "ModelGraph") -> None:
        self._graph = graph
        for element_id, tab in self._tabs.items():
            element = graph.elements.get(element_id)
            if element is not None:
                tab.rebind(element)
                self._tab_widget.setTabText(
                    self._tab_widget.indexOf(tab), self._tab_text(tab))

    def close_all_tabs(self) -> None:
        self._shown = None
        self._tab_widget.clear()    # which leaves the tabs themselves to this window
        for tab in self._tabs.values():
            tab.close_for_good()
        self._tabs.clear()

    # ── Its dialogs ────────────────────────────────────────────────────────────

    def open_dialogs(self) -> list[QWidget]:
        """
        The dialogs, choosers, message boxes, menus and lists of this window that are open,
        also those of the chart toolbar, which Matplotlib makes. Any other is found as well
        if its parent is this window or something in it.
        """
        def is_of_this_window(widget: QWidget) -> bool:
            parent = widget.parentWidget()
            while parent is not None and parent is not self:
                parent = parent.parentWidget()
            return parent is self

        return [widget for widget in QApplication.topLevelWidgets()
                if widget.isVisible() and widget.windowType() != Qt.WindowType.ToolTip
                and is_of_this_window(widget)]

    def when_free(self, action: Callable[[], None]) -> None:
        """
        Call action when no dialog of this window is open: now, or soon after the last one
        is closed and what opened it is done with the answer. Only one action can wait, a
        later one takes its place.
        """
        self._waiting = action
        # One that was just answered is hidden, and is there until exec() returns. The others
        # that Matplotlib makes stay hidden, but nothing waits for their answer.
        with_an_answer = (QMessageBox, QFileDialog, QColorDialog, QInputDialog)
        if self.open_dialogs() or self.findChildren(with_an_answer):
            self._free_timer.start()
        elif not self._free_timer.isActive():
            self._go_on()

    @property
    def waits(self) -> bool:
        """Whether an action waits for a dialog."""
        return self._waiting is not None

    def _look_again(self) -> None:
        # A dialog that something else than the user closed, as New does, is hidden before
        # its exec() returns. Only the main loop is sure to come after that.
        if not self.open_dialogs() and QThread.currentThread().loopLevel() <= 1:
            self._go_on()

    def _go_on(self) -> None:
        self._free_timer.stop()
        action, self._waiting = self._waiting, None
        if action is not None:
            action()

    def closeEvent(self, event) -> None:
        """The dialogs close too, as with Cancel. Some would stay open on their own."""
        dialogs = self.open_dialogs()
        for dialog in dialogs:
            dialog.close()
        if dialogs:
            self._free_timer.start()    # what opened them has yet to go on
        super().closeEvent(event)

    def close_for_good(self) -> None:
        self.close()
        self.when_free(self._delete)

    def _delete(self) -> None:
        self.close_all_tabs()
        self.deleteLater()      # its parent would keep it until the app ends

    # ── Internal helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _tab_text(tab: ResultTab) -> str:
        return tab.title.replace("&", "&&")   # Qt leaves a single one out

    def _select_tab(self, element_id: str) -> None:
        tab = self._tabs.get(element_id)
        if tab:
            idx = self._tab_widget.indexOf(tab)
            if idx >= 0:
                self._tab_widget.setCurrentIndex(idx)

    def _update_status(self) -> None:
        """Which tab is in front, and what kind of run gave the results."""
        results_store = self._shown
        if results_store:
            n   = results_store.completed_steps
            ms  = results_store.run_duration_s * 1000
            tab_n = self._tab_widget.count()
            amount = (steps_text(n) if results_store.runs == 1
                      else f"{runs_text(results_store.runs, n)}, of which the median is shown")
            self._status.showMessage(
                f"  Tab {self._tab_widget.currentIndex()+1} of {tab_n}  "
                f"•  {amount}  "
                f"•  Δt = {step_text(results_store.dt)}  "
                f"•  {ms:.0f} ms"
            )

    def _current_tab(self) -> ResultTab | None:
        w = self._tab_widget.currentWidget()
        return w if isinstance(w, ResultTab) else None

    def _file_names(self) -> dict[ResultTab, str]:
        """What a file of each tab is called, without the ending."""
        tabs = list(self._tabs.values())
        return dict(zip(tabs, file_names([tab.title for tab in tabs])))

    def export_current(self) -> None:
        """Ask for a file, and save the values of the chart in front as CSV."""
        tab = self._current_tab()
        if not tab:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export CSV", f"{self._file_names()[tab]}.csv", "CSV (*.csv)"
        )
        if path:
            tab.export_csv(path)

    def export_all(self) -> None:
        """Ask for a folder, and save the values of every chart as CSV."""
        from pathlib import Path
        dir_path = QFileDialog.getExistingDirectory(self, "Choose export folder")
        if not dir_path:
            return
        files   = self._file_names()
        failed  = []
        for tab, name in files.items():
            try:
                tab.write_csv(str(Path(dir_path) / f"{name}.csv"))
            except Exception as exc:
                failed.append(f"{name}.csv: {getattr(exc, 'strerror', None) or exc}")
        if failed:
            QMessageBox.warning(self, "Export Incomplete", "\n".join((
                f"{len(files) - len(failed)} of {len(files)} files were written to:",
                dir_path, "", "Not written:", *failed)))
        else:
            QMessageBox.information(self, "Export Complete",
                                    f"Exported {len(files)} file(s) to:\n{dir_path}")

    def _zoom_fit_all(self) -> None:
        tab = self._current_tab()
        if tab:
            tab._plot.show_all()
            tab._plot.canvas.draw_idle()


# ── ResultWindowManager (backward-compatible wrapper) ─────────────────────────

class ResultWindowManager:
    """
    Thin wrapper used by MainWindow.
    Maintains a single ResultsDashboard and routes all calls to it.
    """

    def __init__(self):
        self._dashboard: ResultsDashboard | None = None

    def replace_all(
        self,
        results_store: "ResultsStore",
        graph:         "ModelGraph",
        parent=None,
    ) -> None:
        """
        Show the results of a new run of this model instead of those there are. The window
        stays open or hidden, and closes only if the model has no charts any more. To call
        through when_free().
        """
        charts = [el for el in graph.elements.values() if isinstance(el, TimeHistoryResult)]
        if not charts:
            self.close_all()
            return
        if self._dashboard is None:
            self._dashboard = ResultsDashboard(parent)
        self._dashboard.replace_all(charts, results_store, graph)

    def show_result(
        self,
        result_element: "TimeHistoryResult",
        results_store:  "ResultsStore",
        graph:          "ModelGraph",
        parent=None,
    ) -> ResultsDashboard:
        if self._dashboard is None:
            self._dashboard = ResultsDashboard(parent)
        self._dashboard.show_result(result_element, results_store, graph)
        self._dashboard.bring_to_front()
        return self._dashboard

    @property
    def has_charts(self) -> bool:
        """Whether there is something to show: results of a model with a chart."""
        return self._dashboard is not None

    def show(self) -> None:
        """Bring the results window to the front, if there are charts."""
        if self._dashboard:
            self._dashboard.bring_to_front()

    def export_current(self) -> None:
        """
        Save the values of the chart in front, from the results window, which opens first. New
        results wait until this is done, so what is saved is what is shown there.
        """
        if self._dashboard:
            self._dashboard.bring_to_front()
            self._dashboard.export_current()

    def export_all(self) -> None:
        """The same for all charts."""
        if self._dashboard:
            self._dashboard.bring_to_front()
            self._dashboard.export_all()

    def set_out_of_date(self, on: bool) -> None:
        """Whether the model has changed since the run that gave what is shown. The window says so."""
        if self._dashboard:
            self._dashboard.set_out_of_date(on)

    def when_free(self, action: Callable[[], None]) -> None:
        """
        Call action when the results window has no dialog open, which can be now. It is
        forgotten if a later one comes first, or close_all().
        """
        if self._dashboard:
            self._dashboard.when_free(action)
        else:
            action()

    @property
    def waits(self) -> bool:
        """Whether an action waits for a dialog of the results window."""
        return self._dashboard is not None and self._dashboard.waits

    def has(self, element_id: str) -> bool:
        """Whether there is a tab for this chart: it was part of the model that ran."""
        return self._dashboard is not None and element_id in self._dashboard._tabs

    def rebind(self, graph: "ModelGraph") -> None:
        """
        To call when the model was edited or replaced: the open tabs show the charts
        with the settings they have in `graph`. The results stay those of the run, and
        a tab whose chart is gone keeps what it shows.
        """
        if self._dashboard:
            self._dashboard.rebind(graph)

    def close_all(self) -> None:
        dashboard, self._dashboard = self._dashboard, None
        if dashboard:
            dashboard.close_for_good()
