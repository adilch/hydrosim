"""
MainWindow — the top-level application window.
Contains menu bar, toolbar, palette + canvas body, and status bar.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PyQt6.QtCore import QDateTime, QEvent, QLocale, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction, QColor, QFont, QIcon, QPainter, QPainterPath,
    QKeySequence, QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication, QDockWidget, QFileDialog, QHBoxLayout, QLabel,
    QMainWindow, QMenuBar, QMessageBox, QPushButton,
    QSizePolicy, QStatusBar, QTextEdit, QToolBar,
    QVBoxLayout, QWidget,
)

from hydrosim.engine.parser import MOST_CHARACTERS
from hydrosim.engine.runner import steps_between_snapshots
from hydrosim.gui import catalogue, examples
from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import ELEMENT_TYPES
from hydrosim.model.fields import runs_text, step_text, steps_text
from hydrosim.model.graph import ModelGraph
from hydrosim.model.history import History
from hydrosim.model.validator import ModelValidator

from hydrosim.gui.styles.theme import (
    APP_BG, BORDER_SUBTLE, CAT_INPUT, CAT_STOCK, CAT_EXPR, CAT_RESULT,
    ERR_RED, OK_GREEN, PANEL_BG, SEL_BLUE,
    TEXT_PRIMARY, TEXT_SECONDARY, TEXT_FAINT,
    FONT_UI, FONT_MONO,
    MENUBAR_HEIGHT, TOOLBAR_HEIGHT, STATUSBAR_HEIGHT, PALETTE_WIDTH,
    APP_MIN_WIDTH,
)

# What the banner can say about the results that are shown
_OUT_OF_DATE   = "⚠  Model changed since last run — results may be out of date."
# They wait for the dialogs of the results window. If one of the main window is opened just when
# the last of these is closed, they wait for that one as well
_NEW_ONES_WAIT = "New results are ready. They are shown when you close the open dialog."


# ── Water-drop logo painter ───────────────────────────────────────────────────

def _make_logo_pixmap(size: int, colour: str = SEL_BLUE) -> QPixmap:
    """Paint the HydroSim water-drop logo at the given pixel size."""
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p  = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    s    = size / 16.0
    path.moveTo(8*s, 1.5*s)
    path.cubicTo(8*s, 1.5*s, 13*s, 7*s, 13*s, 10.4*s)
    path.arcTo(3*s, 5.4*s, 10*s, 10*s, 0, -180)
    path.cubicTo(3*s, 7*s, 8*s, 1.5*s, 8*s, 1.5*s)
    path.closeSubpath()
    p.fillPath(path, QColor(colour))
    p.end()
    return px


# ── Toolbar ───────────────────────────────────────────────────────────────────

class _Toolbar(QWidget):
    """48px toolbar: file buttons | divider | Run | Stop | spacer | meta text."""

    run_clicked         = pyqtSignal()
    stop_clicked        = pyqtSignal()
    new_clicked         = pyqtSignal()
    open_clicked        = pyqtSignal()
    save_clicked        = pyqtSignal()
    zoom_extent_clicked = pyqtSignal()
    results_clicked     = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(TOOLBAR_HEIGHT)
        self.setObjectName("toolbar")
        self.setStyleSheet(
            f"#toolbar {{ background: {PANEL_BG}; "
            f"border-bottom: 1px solid {BORDER_SUBTLE}; }}"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(6)

        # File buttons
        self._btn_new  = self._file_btn("New",  "Ctrl+N")
        self._btn_open = self._file_btn("Open", "Ctrl+O")
        self._btn_save = self._file_btn("Save", "Ctrl+S")
        for btn in (self._btn_new, self._btn_open, self._btn_save):
            layout.addWidget(btn)

        layout.addWidget(self._divider())

        # Run / Stop
        self._btn_run  = self._run_btn()
        self._btn_stop = self._stop_btn()
        layout.addWidget(self._btn_run)
        layout.addWidget(self._btn_stop)

        layout.addWidget(self._divider())

        # Zoom Extent
        self._btn_zoom_extent = self._icon_btn("Zoom Extent", "Fit all elements in view  (Ctrl+Shift+F)")
        layout.addWidget(self._btn_zoom_extent)

        layout.addWidget(self._divider())

        # Results — disabled until simulation has been run successfully
        self._btn_results = self._results_btn()
        layout.addWidget(self._btn_results)

        # Spacer
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(spacer)

        # Meta text (right side)
        self._meta_label = QLabel("Δt = 1 day · 365 steps")
        self._meta_label.setFont(QFont(FONT_MONO, 12))
        self._meta_label.setStyleSheet(f"color: {TEXT_SECONDARY};")
        layout.addWidget(self._meta_label)

        # Progress bar (2px strip at bottom, hidden initially)
        self._progress_bar = QWidget(self)
        self._progress_bar.setFixedHeight(2)
        self._progress_bar.setStyleSheet(f"background: {SEL_BLUE};")
        self._progress_bar.hide()
        self._progress_pct: float = 0.0

        self._btn_new.clicked.connect(self.new_clicked)
        self._btn_open.clicked.connect(self.open_clicked)
        self._btn_save.clicked.connect(self.save_clicked)
        self._btn_run.clicked.connect(self.run_clicked)
        self._btn_stop.clicked.connect(self.stop_clicked)
        self._btn_zoom_extent.clicked.connect(self.zoom_extent_clicked)
        self._btn_results.clicked.connect(self.results_clicked)

    def _file_btn(self, label: str, shortcut: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setFixedHeight(32)
        btn.setFont(QFont(FONT_UI, 13))
        btn.setStyleSheet(
            f"QPushButton {{ border: 1px solid #E2E5EB; border-radius: 7px; "
            f"background: {PANEL_BG}; color: {TEXT_PRIMARY}; "
            f"font-weight: 500; padding: 0 12px; }}"
            f"QPushButton:hover {{ background: #F4F6F9; border-color: #D5D9E0; }}"
        )
        return btn

    def _run_btn(self) -> QPushButton:
        btn = QPushButton("▶  Run")
        btn.setFixedHeight(32)
        btn.setFont(QFont(FONT_UI, 13))
        btn.setStyleSheet(
            f"QPushButton {{ background: {OK_GREEN}; border: 1px solid {OK_GREEN}; "
            f"border-radius: 7px; color: white; font-weight: 600; padding: 0 16px; }}"
            f"QPushButton:hover {{ background: #3d9242; }}"
            f"QPushButton:disabled {{ background: #C8E6C9; border-color: #C8E6C9; color: #4CAF50; }}"
        )
        return btn

    def _stop_btn(self) -> QPushButton:
        btn = QPushButton("■  Stop")
        btn.setFixedHeight(32)
        btn.setEnabled(False)
        btn.setFont(QFont(FONT_UI, 13))
        btn.setStyleSheet(
            f"QPushButton {{ color: {ERR_RED}; border: 1px solid #F0C6C5; "
            f"background: #FFF6F6; border-radius: 7px; font-weight: 600; padding: 0 16px; }}"
            f"QPushButton:hover {{ background: #FDECEC; }}"
            f"QPushButton:disabled {{ color: #C9B6B6; border-color: #ECEEF2; background: #FAFBFC; }}"
        )
        return btn

    def _icon_btn(self, label: str, tooltip: str) -> QPushButton:
        """Standard toolbar icon button (same style as file buttons)."""
        btn = QPushButton(label)
        btn.setFixedHeight(32)
        btn.setFont(QFont(FONT_UI, 13))
        btn.setToolTip(tooltip)
        btn.setStyleSheet(
            f"QPushButton {{ border: 1px solid #E2E5EB; border-radius: 7px; "
            f"background: {PANEL_BG}; color: {TEXT_PRIMARY}; "
            f"font-weight: 500; padding: 0 12px; }}"
            f"QPushButton:hover {{ background: #F4F6F9; border-color: #D5D9E0; }}"
            f"QPushButton:disabled {{ color: #C9B6B6; border-color: #ECEEF2; background: #FAFBFC; }}"
        )
        return btn

    def _results_btn(self) -> QPushButton:
        btn = QPushButton("Results")
        btn.setFixedHeight(32)
        btn.setEnabled(False)   # disabled until a successful run
        btn.setFont(QFont(FONT_UI, 13))
        btn.setToolTip(
            "Open Results Dashboard\n"
            "(available after a successful simulation run;\n"
            " disabled again when the model is edited)"
        )
        btn.setStyleSheet(
            f"QPushButton {{ border: 1px solid #E2E5EB; border-radius: 7px; "
            f"background: {PANEL_BG}; color: {TEXT_PRIMARY}; "
            f"font-weight: 600; padding: 0 14px; }}"
            f"QPushButton:hover {{ background: #EEF4FB; border-color: #2E86C1; color: #2E86C1; }}"
            f"QPushButton:enabled {{ border-color: #2E86C1; }}"
            f"QPushButton:disabled {{ color: #C9B6B6; border-color: #ECEEF2; background: #FAFBFC; }}"
        )
        return btn

    def set_results_available(self, available: bool) -> None:
        """Enable or disable the Results button."""
        self._btn_results.setEnabled(available)

    def _divider(self) -> QWidget:
        d = QWidget()
        d.setFixedSize(1, 24)
        d.setStyleSheet("background: #E3E6EC;")
        return d

    def set_simulation_state(self, state: str, step: int = 0, total: int = 365) -> None:
        """state: 'idle' | 'running' | 'complete' | 'stopped'"""
        if state == "running":
            self._btn_run.setEnabled(False)
            self._btn_run.setText("Running…")
            self._btn_stop.setEnabled(True)
            self.set_progress(0.0)      # it is still where the run before ended
            self._progress_bar.show()
        else:
            self._btn_run.setEnabled(True)
            self._btn_run.setText("▶  Run")
            self._btn_stop.setEnabled(False)
            self._progress_bar.hide()

    def set_progress(self, fraction: float) -> None:
        self._progress_pct = max(0.0, min(1.0, fraction))
        w = int(self.width() * self._progress_pct)
        self._progress_bar.setGeometry(0, self.height() - 2, w, 2)

    def update_meta(self, dt: float, n_steps: int, runs: int) -> None:
        amount = steps_text(n_steps) if runs == 1 else f"{steps_text(n_steps)} · {runs:,} runs"
        self._meta_label.setText(f"Δt = {step_text(dt)} · {amount}")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.set_progress(self._progress_pct)


# ── Status bar ────────────────────────────────────────────────────────────────

class _StatusBar(QWidget):
    """28px status bar: [logo+name+count] [status pill] [zoom control]."""

    zoom_in_clicked  = pyqtSignal()
    zoom_out_clicked = pyqtSignal()
    zoom_reset_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(STATUSBAR_HEIGHT)
        self.setObjectName("statusbar")
        self.setStyleSheet(
            f"#statusbar {{ background: {PANEL_BG}; "
            f"border-top: 1px solid {BORDER_SUBTLE}; }}"
        )

        outer = QHBoxLayout(self)
        outer.setContentsMargins(14, 0, 14, 0)
        outer.setSpacing(0)

        # ── Left: logo + model name + element count ────────────────────────
        left = QWidget()
        left_layout = QHBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(7)

        self._logo_lbl = QLabel()
        self._logo_lbl.setPixmap(_make_logo_pixmap(13, SEL_BLUE))
        left_layout.addWidget(self._logo_lbl)

        self._model_name_lbl = QLabel("Untitled")
        self._model_name_lbl.setFont(QFont(FONT_UI, 11))
        self._model_name_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-weight: 600;"
        )
        left_layout.addWidget(self._model_name_lbl)

        dot = QLabel("·")
        dot.setStyleSheet(f"color: {TEXT_FAINT};")
        left_layout.addWidget(dot)

        self._element_count_lbl = QLabel("0 elements")
        self._element_count_lbl.setFont(QFont(FONT_MONO, 11))
        self._element_count_lbl.setStyleSheet(f"color: {TEXT_SECONDARY};")
        left_layout.addWidget(self._element_count_lbl)

        outer.addWidget(left)

        # ── Centre: status pill (absolute position) ────────────────────────
        outer.addStretch(1)
        self._pill = QLabel("Ready")
        self._pill.setFont(QFont(FONT_UI, 11))
        self._pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._pill.setMinimumWidth(160)
        self._pill.setStyleSheet(
            "padding: 2px 14px; border-radius: 10px; font-weight: 600; "
            f"background: #F0F1F5; color: {TEXT_SECONDARY};"
        )
        outer.addWidget(self._pill)
        outer.addStretch(1)

        # ── Right: zoom control ────────────────────────────────────────────
        right = QWidget()
        right_layout = QHBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(2)

        self._zoom_out_btn = self._zoom_btn("−")
        self._zoom_pct_lbl  = QLabel("100%")
        self._zoom_pct_lbl.setFixedWidth(40)
        self._zoom_pct_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_pct_lbl.setFont(QFont(FONT_MONO, 11))
        self._zoom_pct_lbl.setStyleSheet(f"color: {TEXT_SECONDARY};")
        self._zoom_in_btn  = self._zoom_btn("+")

        self._zoom_out_btn.clicked.connect(self.zoom_out_clicked)
        self._zoom_in_btn.clicked.connect(self.zoom_in_clicked)
        self._zoom_pct_lbl.mousePressEvent = lambda _: self.zoom_reset_clicked.emit()

        for w in (self._zoom_out_btn, self._zoom_pct_lbl, self._zoom_in_btn):
            right_layout.addWidget(w)
        outer.addWidget(right)

    def _zoom_btn(self, label: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setFixedSize(22, 22)
        btn.setFont(QFont(FONT_UI, 11))
        btn.setStyleSheet(
            f"QPushButton {{ border: none; background: transparent; "
            f"color: {TEXT_SECONDARY}; border-radius: 4px; }}"
            f"QPushButton:hover {{ background: #EEF0F4; color: {TEXT_PRIMARY}; }}"
        )
        return btn

    def set_model_name(self, name: str) -> None:
        self._model_name_lbl.setText(name)

    def set_element_count(self, n: int) -> None:
        self._element_count_lbl.setText(f"{n} element{'s' if n != 1 else ''}")

    def set_zoom(self, pct: int) -> None:
        self._zoom_pct_lbl.setText(f"{pct}%")

    def set_sim_state(self, state: str, detail: str = "") -> None:
        styles = {
            "idle":     (f"background:#F0F1F5; color:{TEXT_SECONDARY};", "Ready"),
            "running":  (f"background:#E3F0FA; color:{SEL_BLUE};",       "Running…"),
            "complete": (f"background:#E8F5E9; color:{OK_GREEN};",        "Complete"),
            "stopped":  (f"background:#F0F1F5; color:{TEXT_SECONDARY};",  "Stopped"),
            "error":    (f"background:#FEF2F2; color:{ERR_RED};",          "Error"),
        }
        style, default_text = styles.get(state, styles["idle"])
        text = detail if detail else default_text
        self._pill.setStyleSheet(
            f"padding: 2px 11px; border-radius: 10px; font-weight: 600; {style}"
        )
        self._pill.setText(text)


# ── Simulation log dock ───────────────────────────────────────────────────────

class _SimLogDock(QDockWidget):
    """Dockable simulation log panel (bottom, hidden by default)."""

    def __init__(self, parent: QMainWindow):
        super().__init__("Simulation Log", parent)
        self.setObjectName("sim_log_dock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.BottomDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
        )
        # Keep all features (move, float, close) so the title bar is shown
        # and the splitter handle between the canvas and dock is visible
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
        )
        self._text = QTextEdit()
        self._text.setReadOnly(True)
        self._text.setFont(QFont(FONT_MONO, 11))
        self._text.setStyleSheet(
            f"background: {PANEL_BG}; color: {TEXT_PRIMARY}; "
            f"border: none; padding: 8px;"
        )
        self.setWidget(self._text)
        self.setMinimumHeight(80)
        self.setMaximumHeight(600)

    def append(self, message: str) -> None:
        from datetime import datetime
        ts = datetime.now().strftime("%H:%M:%S")
        self._text.append(f"[{ts}] {message}")

    def clear_log(self) -> None:
        self._text.clear()


# ── MainWindow ────────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    """
    Top-level application window.

    Layout (top to bottom):
      MenuBar   (32px, managed by QMainWindow)
      _Toolbar  (48px)
      Body      (flex: palette 200px | canvas)
      _StatusBar (28px)
    """

    def __init__(self):
        super().__init__()
        self.setWindowTitle("HydroSim — Untitled")
        self.setMinimumSize(APP_MIN_WIDTH, 768)

        # Model state
        self._model_path:   Path | None = None
        self._metadata:     dict        = {}     # as in the file, empty for a new model
        self._autosave_file: Path | None = None  # of this model, if there is one
        self._results_store = None
        self._run_numbers:  str | None  = None   # snapshot.numbers of what gave the results
        self._sim_thread:   SimulationThread | None = None   # only during a run
        self._run_count     = 0
        self._telling_fault = False
        self._run_summary   = ""                 # what the bottom line says about the results

        # Debug mode — off by default
        self._debug_mode:     bool = False
        self._debug_interval: int  = 10   # log snapshot every 10% of steps, or with 0 every step

        from hydrosim.gui.results.hydrograph_widget import ResultWindowManager
        self._result_mgr = ResultWindowManager()

        self._setup_ui()
        self._setup_menus()
        self._connect_signals()
        self._start_model(ModelGraph(), self._default_settings(), saved=True)

    # ── UI construction ───────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        # Central widget
        central = QWidget()
        central.setObjectName("central_widget")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Toolbar
        self._toolbar = _Toolbar()
        root.addWidget(self._toolbar)

        # Stale-results banner (hidden by default)
        self._stale_banner = QWidget()
        self._stale_banner.setFixedHeight(28)
        self._stale_banner.setStyleSheet(
            "background: #FFF8E1; border-bottom: 1px solid #FFE082;"
        )
        sb_lay = QHBoxLayout(self._stale_banner)
        sb_lay.setContentsMargins(12, 0, 12, 0)
        self._banner_text = QLabel(_OUT_OF_DATE)
        self._banner_text.setFont(QFont(FONT_UI, 11))
        self._banner_text.setStyleSheet("color: #795500; background: transparent;")
        sb_lay.addWidget(self._banner_text)
        sb_lay.addStretch()
        self._run_now_btn = QPushButton("Run Now")
        self._run_now_btn.setProperty("compact", True)
        self._run_now_btn.clicked.connect(self._on_run)
        sb_lay.addWidget(self._run_now_btn)
        self._stale_banner.setVisible(False)
        root.addWidget(self._stale_banner)

        # Body: palette + canvas in a horizontal splitter so the divider is draggable
        from PyQt6.QtWidgets import QSplitter as _Splitter
        body_split = _Splitter(Qt.Orientation.Horizontal)
        body_split.setHandleWidth(4)
        body_split.setChildrenCollapsible(False)
        body_split.setStyleSheet(
            "QSplitter::handle:horizontal {"
            "  background: #E7E9EE;"
            "  border-left: 1px solid #D5D9E0;"
            "}"
            "QSplitter::handle:horizontal:hover {"
            "  background: #D0D5DE;"
            "}"
        )

        self._palette_panel = self._build_palette_placeholder()
        self._canvas_panel  = self._build_canvas_placeholder()
        body_split.addWidget(self._palette_panel)
        body_split.addWidget(self._canvas_panel)
        body_split.setSizes([200, 9999])       # palette starts at 200px, canvas takes rest
        body_split.setStretchFactor(0, 0)      # palette: don't stretch
        body_split.setStretchFactor(1, 1)      # canvas: takes all extra space

        root.addWidget(body_split, stretch=1)

        # Status bar
        self._statusbar = _StatusBar()
        root.addWidget(self._statusbar)

        # Simulation log dock
        self._log_dock = _SimLogDock(self)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._log_dock)
        self._log_dock.hide()

    def _build_palette_placeholder(self) -> QWidget:
        """Real palette panel (Phase 7)."""
        from hydrosim.gui.palette.palette_panel import PalettePanel
        self._palette = PalettePanel()
        self._palette.element_requested.connect(self._on_element_double_clicked_palette)
        return self._palette

    def _build_canvas_placeholder(self) -> QWidget:
        """Real canvas (Phase 7)."""
        from hydrosim.gui.canvas.scene import HydroScene
        from hydrosim.gui.canvas.view  import HydroView

        self._scene  = HydroScene()
        self._canvas = HydroView(self._scene)

        self._scene.moves_finished.connect(self._on_moves_finished)
        self._scene.element_double_clicked.connect(self._on_element_double_clicked)
        self._scene.connection_requested.connect(self._on_connection_requested)
        self._scene.delete_requested.connect(self._on_delete_requested)
        self._canvas.element_dropped.connect(self._on_element_dropped)
        self._canvas.zoom_changed.connect(self.set_zoom_pct)
        return self._canvas

    # ── Menu bar ──────────────────────────────────────────────────────────────

    def _setup_menus(self) -> None:
        mb = self.menuBar()

        # ── File ──────────────────────────────────────────────────────────
        file_menu = mb.addMenu("File")

        self._act_new  = QAction("New Model",         self, shortcut="Ctrl+N")
        self._act_open = QAction("Open Model…",       self, shortcut="Ctrl+O")
        self._act_save = QAction("Save Model",        self, shortcut="Ctrl+S")
        self._act_save_as = QAction("Save Model As…", self, shortcut="Ctrl+Shift+S")
        self._recent_menu = file_menu.addMenu("Recent Models")
        self._act_exit = QAction("Exit",              self, shortcut="Ctrl+Q")

        file_menu.addAction(self._act_new)
        file_menu.addAction(self._act_open)
        self._example_menu = file_menu.addMenu("Open Example")
        for name in examples.EXAMPLES:
            act = self._example_menu.addAction(name)
            act.triggered.connect(lambda checked, name=name: self._on_open_example(name))
        file_menu.addAction(self._act_save)
        file_menu.addAction(self._act_save_as)
        file_menu.addSeparator()
        file_menu.addMenu(self._recent_menu)
        file_menu.addSeparator()
        file_menu.addAction(self._act_exit)

        # ── Edit ──────────────────────────────────────────────────────────
        edit_menu = mb.addMenu("Edit")

        self._act_undo   = QAction("Undo",   self, shortcut="Ctrl+Z")
        self._act_redo   = QAction("Redo",   self)
        self._act_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        # The canvas handles the key: as a shortcut it would not reach the text fields
        self._act_delete = QAction("Delete\tDel", self)
        self._act_delete.setEnabled(False)

        edit_menu.addAction(self._act_undo)
        edit_menu.addAction(self._act_redo)
        edit_menu.addSeparator()
        edit_menu.addAction(self._act_delete)

        # ── Simulation ────────────────────────────────────────────────────
        sim_menu = mb.addMenu("Simulation")

        self._act_sim_settings = QAction("Simulation Settings…", self, shortcut="Ctrl+T")
        self._act_run   = QAction("Run Simulation",  self, shortcut="F5")
        self._act_stop  = QAction("Stop Simulation", self, shortcut="Escape")
        self._act_stop.setEnabled(False)
        self._act_clear = QAction("Clear Results",   self)

        sim_menu.addAction(self._act_sim_settings)
        sim_menu.addSeparator()
        sim_menu.addAction(self._act_run)
        sim_menu.addAction(self._act_stop)
        sim_menu.addSeparator()
        sim_menu.addAction(self._act_clear)
        sim_menu.addSeparator()

        # ── Debug mode ────────────────────────────────────────────────────
        self._act_debug = QAction("Debug Mode", self, shortcut="Ctrl+D")
        self._act_debug.setCheckable(True)
        self._act_debug.setChecked(False)
        self._act_debug.setToolTip(
            "Log detailed element values, connection data-flow, "
            "and water balance info to the Simulation Log.\n"
            "Warnings and errors are also written to the log instead of pop-ups."
        )
        sim_menu.addAction(self._act_debug)

        # Debug verbosity sub-menu
        verb_menu = sim_menu.addMenu("Debug Verbosity")
        self._verb_actions = {}
        for label, interval in [
            ("Every step  (verbose)",  0),
            ("Every 5%  (detailed)",   5),
            ("Every 10%  (summary)",  10),
            ("Every 25%  (sparse)",   25),
        ]:
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(interval == 10)
            act.setData(interval)
            act.triggered.connect(self._on_debug_verbosity)
            verb_menu.addAction(act)
            self._verb_actions[interval] = act

        # ── View ──────────────────────────────────────────────────────────
        view_menu = mb.addMenu("View")

        self._act_zoom_in  = QAction("Zoom In",    self, shortcut="Ctrl+=")
        self._act_zoom_out = QAction("Zoom Out",   self, shortcut="Ctrl+-")
        self._act_zoom_fit = QAction("Zoom to Fit",self, shortcut="Ctrl+Shift+F")
        self._act_zoom_reset = QAction("Reset Zoom", self, shortcut="Ctrl+0")
        self._act_toggle_log = QAction("Show Simulation Log", self, shortcut="Ctrl+L")
        self._act_toggle_log.setCheckable(True)

        view_menu.addAction(self._act_zoom_in)
        view_menu.addAction(self._act_zoom_out)
        view_menu.addAction(self._act_zoom_fit)
        view_menu.addAction(self._act_zoom_reset)
        view_menu.addSeparator()
        view_menu.addAction(self._act_toggle_log)

        # ── Help ──────────────────────────────────────────────────────────
        help_menu = mb.addMenu("Help")
        self._act_docs  = QAction("Documentation", self)
        self._act_about = QAction("About HydroSim", self)
        help_menu.addAction(self._act_docs)
        help_menu.addAction(self._act_about)

    # ── Signal wiring ─────────────────────────────────────────────────────────

    def _connect_signals(self) -> None:
        # Toolbar buttons → menu actions (single source of truth)
        self._toolbar.new_clicked.connect(self._on_new)
        self._toolbar.open_clicked.connect(self._on_open)
        self._toolbar.save_clicked.connect(self._on_save)
        self._toolbar.run_clicked.connect(self._on_run)
        self._toolbar.stop_clicked.connect(self._on_stop)
        self._toolbar.zoom_extent_clicked.connect(self._canvas.zoom_to_fit)
        self._toolbar.results_clicked.connect(self._on_show_results)

        self._act_new.triggered.connect(self._on_new)
        self._act_open.triggered.connect(self._on_open)
        self._act_save.triggered.connect(self._on_save)
        self._act_save_as.triggered.connect(self._on_save_as)
        self._act_exit.triggered.connect(self.close)

        self._act_undo.triggered.connect(self._on_undo)
        self._act_redo.triggered.connect(self._on_redo)
        self._act_delete.triggered.connect(self._scene.delete_selected)
        # Not a lambda: the scene still sends this while it is deleted with the window
        self._scene.selectionChanged.connect(self._on_selection_changed)

        self._act_run.triggered.connect(self._on_run)
        self._act_stop.triggered.connect(self._on_stop)
        self._act_sim_settings.triggered.connect(self._on_sim_settings)
        self._act_clear.triggered.connect(self._on_clear_results)
        self._act_debug.toggled.connect(self._on_debug_toggled)

        self._act_zoom_in.triggered.connect(self._statusbar.zoom_in_clicked)
        self._act_zoom_out.triggered.connect(self._statusbar.zoom_out_clicked)
        self._act_zoom_reset.triggered.connect(self._statusbar.zoom_reset_clicked)
        self._act_zoom_fit.triggered.connect(self._canvas.zoom_to_fit)
        self._act_toggle_log.toggled.connect(self._on_toggle_log)

        self._act_about.triggered.connect(self._on_about)

        self._statusbar.zoom_in_clicked.connect(self._canvas.zoom_in)
        self._statusbar.zoom_out_clicked.connect(self._canvas.zoom_out)
        self._statusbar.zoom_reset_clicked.connect(self._canvas.zoom_reset)

        # AutoSave every 5 minutes when there are unsaved changes
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(5 * 60 * 1000)   # 5 minutes
        self._autosave_timer.timeout.connect(self._autosave)
        self._autosave_timer.start()

        # Rebuild recent-files menu from preferences
        self._rebuild_recent_menu()

    # ── Debug mode ────────────────────────────────────────────────────────────

    def _on_debug_toggled(self, checked: bool) -> None:
        self._debug_mode = checked
        state_str = "ON" if checked else "OFF"
        self.log(
            f"Debug Mode {state_str}  "
            + (f"(logging {self._snapshots()})" if checked else "")
        )
        if checked:
            self.log(
                "  Warnings and errors will be written here instead of pop-up dialogs.\n"
                "  Element values and water balance logged at each snapshot interval.\n"
                "  Use Simulation → Debug Verbosity to change snapshot frequency."
            )
        # Keep log panel visible when debug is on
        if checked and not self._log_dock.isVisible():
            self._log_dock.show()
            self._act_toggle_log.setChecked(True)

    def _on_debug_verbosity(self) -> None:
        act      = self.sender()
        interval = act.data()
        self._debug_interval = interval
        # Un-check all others
        for i, a in self._verb_actions.items():
            a.setChecked(i == interval)
        self.log(f"Debug verbosity: logging {self._snapshots()}")

    def _snapshots(self) -> str:
        return f"every {self._debug_interval}% of steps" if self._debug_interval else "every step"

    # ── Centralised warn / error (respect debug mode) ─────────────────────────

    def _warn(self, title: str, message: str, also_dialog: bool = True) -> None:
        """
        Show a warning. In debug mode: always log; suppress pop-up.
        In normal mode: show pop-up only.
        """
        self.log(f"WARNING — {title}: {message}")
        if not self._debug_mode and also_dialog:
            QMessageBox.warning(self, title, message)

    def _error(self, title: str, message: str) -> None:
        """
        Show an error. Always logged; always pops a dialog (even in debug mode).
        """
        self.log(f"ERROR — {title}: {message}")
        QMessageBox.critical(self, title, message)

    def report_fault(self, error: str, trace: str) -> None:
        """
        Tell the user about an error that nothing foresaw, after a backup of the model.
        See hydrosim.gui.faults. While the message is open, others only go to the log.
        """
        saved = self._autosave()
        self.log(f"ERROR — {trace}")
        if self._telling_fault:
            return
        backup = {
            True:  "A backup of your model was saved. If HydroSim stops working, it offers "
                   "the backup at the next start.",
            False: "A backup of your model could not be saved.",
            None:  "Your model has no changes that need a backup.",
        }[saved]
        self._telling_fault = True
        try:
            QMessageBox.critical(self, "Unexpected Error", (
                f"Something went wrong in HydroSim: {error}\n\n{backup}\n\n"
                "You can go on, but it is safer to save your model and start HydroSim again."))
        finally:
            self._telling_fault = False

    # ── The model and its history ─────────────────────────────────────────────

    @staticmethod
    def _default_settings() -> SimulationSettings:
        """The run settings of a new model."""
        return SimulationSettings(0.0, 365.0, 1.0, "elapsed", None)

    @property
    def _modified(self) -> bool:
        """Whether the model differs from its file."""
        return self._history.current != self._saved_state

    def _start_model(
        self,
        graph:         ModelGraph,
        settings:      SimulationSettings,
        saved:         bool,
        path:          Path | None = None,
        metadata:      dict | None = None,
        autosave_file: Path | None = None,
        name:          str = "Untitled",
    ) -> None:
        """
        Show another model, with a new history and without results. The one shown
        before is given up, and its autosave with it.

        saved:         False if it was never saved in this form, so it stays marked as
                       unsaved until it is
        path:          its file, if it has one
        metadata:      that of its file
        autosave_file: the autosave that it was restored from
        name:          what it is called as long as it has no file
        """
        self._end_run()
        self.set_simulation_running(False)
        if self._autosave_file != autosave_file:
            self._remove_autosave()
        self._model_path    = path
        self._name          = name
        self._metadata      = metadata or {}
        self._autosave_file = autosave_file
        self._graph         = graph
        self._sim_settings  = settings
        self._history       = History(snapshot.take(graph, settings))
        self._saved_state: str | None = self._history.current if saved else None
        # Empty first: this model can have the ids of the one that was open, and its
        # cards would keep their selection and result marks
        self._scene.sync(ModelGraph())
        self._scene.sync(graph)
        self._on_clear_results()

    def _on_undo(self) -> None:
        self._go_to(self._history.undo())

    def _on_redo(self) -> None:
        self._go_to(self._history.redo())

    def _go_to(self, state: str) -> None:
        """Show another state of the same model. Selection, view and results stay."""
        self._graph, self._sim_settings = snapshot.restore(state)
        self._scene.sync(self._graph)
        self._result_mgr.rebind(self._graph)
        self._show_model_state()

    def _show_model_state(self) -> None:
        """All that the window shows about the model outside the canvas."""
        name = self._get_model_name()
        self.setWindowTitle(f"HydroSim — {name}{'*' if self._modified else ''}")
        self._statusbar.set_model_name(name)
        self._statusbar.set_element_count(self._graph.element_count)
        self._act_undo.setEnabled(self._history.can_undo)
        self._act_redo.setEnabled(self._history.can_redo)
        settings = self._sim_settings
        self._toolbar.update_meta(
            settings.dt, settings.n_steps, ModelValidator(self._graph).number_of_runs(settings))

        has_results = self._results_store is not None
        current = (has_results
                   and self._run_numbers == snapshot.numbers(self._history.current))
        # What is shown are the results before, as long as the new ones wait for a dialog
        new_ones_wait = self._result_mgr.waits
        self._toolbar.set_results_available(current)
        self._banner_text.setText(_NEW_ONES_WAIT if new_ones_wait else _OUT_OF_DATE)
        self._run_now_btn.setVisible(not new_ones_wait)
        self._stale_banner.setVisible(new_ones_wait or (has_results and not current))
        self._scene.mark_results_available(
            [eid for eid in self._graph.elements if self._result_mgr.has(eid)])

        if self._sim_thread is not None:
            self._statusbar.set_sim_state("running")
        elif new_ones_wait:
            self._statusbar.set_sim_state("complete", "New results are ready")
        elif current:
            self._statusbar.set_sim_state("complete", self._run_summary)
        else:
            self._statusbar.set_sim_state("idle")

    def _show_file_state(self, text: str) -> None:
        """Say in the bottom line what was done with the file, until the next edit."""
        if self._sim_thread is None:
            self._statusbar.set_sim_state("idle", text)

    # ── File operations ───────────────────────────────────────────────────────

    def _on_new(self) -> None:
        if not self._confirm_discard_changes():
            return
        self._start_model(ModelGraph(), self._default_settings(), saved=True)

    def _on_open(self) -> None:
        if not self._confirm_discard_changes():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Model", "", "HydroSim files (*.hydrosim);;All files (*)"
        )
        if path:
            self._load_file(Path(path))

    def _on_open_recent(self, path: Path) -> None:
        if self._confirm_discard_changes():
            self._load_file(path)

    def _on_open_example(self, name: str) -> None:
        if self._confirm_discard_changes():
            self._load_file(examples.EXAMPLES[name])

    def _on_save(self) -> bool:
        """Returns False if the model was not saved: cancelled or failed."""
        if self._model_path is None:
            return self._on_save_as()
        if examples.is_among_the_examples(self._model_path):    # by an earlier version
            self._refuse_the_examples()
            return self._on_save_as()
        return self._save_to(self._model_path)

    def _on_save_as(self) -> bool:
        """Returns False if the model was not saved: cancelled or failed."""
        proposed = self._model_path
        if proposed is None or examples.is_among_the_examples(proposed):
            proposed = f"{self._get_model_name()}.hydrosim"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save Model As",
            str(proposed),
            "HydroSim files (*.hydrosim);;All files (*)"
        )
        if not chosen:
            return False
        path = Path(chosen)
        if self._is_in_autosave_folder(path):
            self._error("Cannot Save Here", (
                "HydroSim keeps its automatic backups in this folder and deletes them "
                "when they are no longer needed. Choose another folder."))
            return False
        if examples.is_among_the_examples(path):
            self._refuse_the_examples()
            return False
        if not chosen.endswith(".hydrosim"):
            path = Path(chosen + ".hydrosim")
            # The file dialog has only asked about the name as it was typed
            if path.exists() and not self._confirm_replace(path):
                return False
        return self._save_to(path)

    def _refuse_the_examples(self) -> None:
        self._error("Cannot Save Here", (
            "This folder belongs to HydroSim and holds its examples. Choose another folder."))

    def _confirm_replace(self, path: Path) -> bool:
        reply = QMessageBox.question(
            self,
            "Replace File",
            f"{path.name} already exists.\nDo you want to replace it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _save_to(self, path: Path) -> bool:
        """Returns False, after a message, if it failed. Then nothing has changed."""
        from hydrosim.model.serialiser import ModelSerialiser
        metadata = {
            "name":    path.stem,
            "created": datetime.now(timezone.utc).isoformat(),
            **self._metadata,
        }
        try:
            ModelSerialiser.save(self._graph, self._sim_settings, path, metadata)
        except Exception as exc:
            reason = getattr(exc, "strerror", None) or exc
            self._error("Save Error", f"{path.name} could not be saved: {reason}")
            return False

        self._model_path  = path
        self._metadata    = metadata
        self._saved_state = self._history.current
        self._remove_autosave()
        self._add_recent_file(path)
        self._show_model_state()
        self._show_file_state("Saved")
        return True

    def _load_file(self, path: Path) -> None:
        """
        Open a model file in place of the present model, which stays if that fails.
        An autosave opens as a model without a file, so that Save asks where to put it. So
        does an example that comes with HydroSim, as a new model, however it was chosen.
        """
        from hydrosim.model.serialiser import ModelSerialiser
        repairs: list[str] = []
        try:
            graph, settings, metadata = ModelSerialiser.load(path, repairs)
        except FileNotFoundError:
            self._error("File Not Found", f"Could not find:\n{path}")
            return
        except Exception as exc:
            self._error("Could Not Open", str(exc))
            return

        example = examples.example_name(path)
        if self._is_autosave(path):
            path = path.resolve()   # as in _autosave_file
            if metadata.get("name") == path.name:
                metadata = {}   # of a model that was never saved, see _autosave
            self._start_model(
                graph, settings, saved=False, metadata=metadata, autosave_file=path,
                name=self._name_in_autosave(path))
        elif example:
            self._start_model(graph, settings, saved=not repairs, name=example)
        else:
            self._start_model(
                graph, settings, saved=not repairs, path=path, metadata=metadata)
            self._add_recent_file(path)
        self._show_file_state("Model loaded")
        self.log(f"Loaded: {path.name}  ({graph.element_count} elements, {len(graph.connections)} connections)")
        if repairs:
            self._warn("Check This Model", "\n".join((
                *repairs, "The file is unchanged until you save.")))

    # ── Simulation ────────────────────────────────────────────────────────────

    def _on_run(self) -> None:
        if self._sim_thread is not None:
            return
        if self._graph.element_count == 0:
            self._warn("Cannot Run", "Add elements to the model first.")
            return
        if self._sim_settings.n_steps < 1:
            self._warn("Cannot Run", (
                "The run settings give no timestep. Enter a later end time or a smaller "
                "timestep in Simulation > Simulation Settings."))
            return

        # The run gets a model of its own, so that this one can be edited meanwhile
        graph, settings = snapshot.restore(self._history.current)
        numbers = snapshot.numbers(self._history.current)

        # Validate before threading
        validator = ModelValidator(graph)
        errors    = validator.validate_all(settings)
        if errors:
            msgs = "\n".join(f"  • {e.message}" + (f"\n     {e.suggestion}" if e.suggestion else "")
                             for e in errors[:8])
            if self._debug_mode:
                # In debug mode: log each error with full detail, no popup
                self.log(f"Model validation failed — {len(errors)} error(s):")
                for e in errors:
                    self.log(f"  ✗  {e.message}"
                             + (f"  → {e.suggestion}" if e.suggestion else ""))
            else:
                QMessageBox.warning(self, f"Model has {len(errors)} error(s)", msgs)
            return

        # The results of the run before stay until there are new ones
        self.set_simulation_running(True)
        if self._debug_mode:
            self.log(
                f"[DEBUG] Run started — debug mode ON (snapshots {self._snapshots()},  "
                f"{steps_between_snapshots(settings.n_steps, self._debug_interval)} step interval)"
            )
        runs   = validator.number_of_runs(settings)
        amount = steps_text(settings.n_steps) if runs == 1 else runs_text(runs, settings.n_steps)
        self.log(f"Run: {amount}, Δt = {step_text(settings.dt)}")

        self._run_count += 1
        self._sim_thread = SimulationThread(
            graph, settings,
            debug_mode=self._debug_mode,
            debug_interval=self._debug_interval,
        )
        self._listen(self._sim_thread.progress, self._on_sim_progress)
        self._listen(self._sim_thread.log_msg, self.log)
        self._listen(self._sim_thread.finished,
                     lambda results: self._on_sim_finished(results, graph, numbers))
        self._listen(self._sim_thread.stopped, self._on_sim_stopped)
        self._listen(self._sim_thread.error, self._on_sim_error)
        self._sim_thread.start()

    def _listen(self, signal, handler) -> None:
        """
        Connect a signal of the present run. It is ignored once the run is ended: one
        that is on its way at that moment still arrives.
        """
        run = self._run_count

        def receive(*args) -> None:
            if self._sim_thread is not None and self._run_count == run:
                handler(*args)

        signal.connect(receive)

    def _end_run(self) -> None:
        """
        Stop the run, if there is one, and wait for its thread. To call as well when it
        has reported its end: that is just before the thread ends.
        """
        thread, self._sim_thread = self._sim_thread, None
        if thread is not None:
            thread.request_stop()
            thread.wait()

    def _on_stop(self) -> None:
        if self._sim_thread is not None:
            self._sim_thread.request_stop()

    def _on_sim_progress(self, fraction: float) -> None:
        self._toolbar.set_progress(fraction)

    def _on_sim_finished(self, results, graph: ModelGraph, numbers: str) -> None:
        """graph is the model that ran, and numbers its snapshot.numbers."""
        self._end_run()
        self.set_simulation_running(False)
        self._result_mgr.when_free(lambda: self._show_new_results(results, graph, numbers))
        if self._result_mgr.waits:
            self.log(_NEW_ONES_WAIT)
            self._show_model_state()
        if self._debug_mode:
            self.log(
                "[DEBUG] Run complete. Check log above for element snapshots "
                "and water balance."
            )

    def _show_new_results(self, results, graph: ModelGraph, numbers: str) -> None:
        """
        They take the place of the old ones, without opening the window. If they had to
        wait for a dialog of it, the next run may be under way.
        """
        self.set_simulation_complete(results)
        self._run_numbers = numbers
        self._result_mgr.replace_all(results, graph, parent=self)
        self._result_mgr.rebind(self._graph)
        self._show_model_state()

    def _on_show_results(self) -> None:
        """Results toolbar button clicked — show the dashboard."""
        if self._result_mgr._dashboard:
            self._result_mgr._dashboard.show()
            self._result_mgr._dashboard.raise_()
            self._result_mgr._dashboard.activateWindow()

    def _on_sim_stopped(self, results) -> None:
        self._end_run()
        self.set_simulation_running(False)
        self._statusbar.set_sim_state("stopped")

    def _on_sim_error(self, msg: str) -> None:
        self._end_run()
        self.set_simulation_running(False)
        self._statusbar.set_sim_state("error", "Error")
        self._error("Simulation Error", msg)

    # ── Simulation Settings dialog ────────────────────────────────────────────

    def _on_sim_settings(self) -> None:
        from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
        dlg = SimulationSettingsDialog(self._sim_settings, parent=self)
        if dlg.exec():
            self._sim_settings = dlg.get_settings()
            self._after_edit()

    def _on_clear_results(self) -> None:
        self._results_store = None
        self._run_numbers   = None
        self._result_mgr.close_all()
        self._show_model_state()

    # ── Recent files ──────────────────────────────────────────────────────────

    def _add_recent_file(self, path: Path) -> None:
        prefs = self._load_prefs()
        recent = self._recent_files(prefs)
        s = str(path)
        if s in recent:
            recent.remove(s)
        recent.insert(0, s)
        prefs["recent_files"] = recent[:5]
        self._save_prefs(prefs)
        self._rebuild_recent_menu()

    @staticmethod
    def _recent_files(prefs: dict) -> list[str]:
        """Only what can be one: somebody may have changed the file."""
        recent = prefs.get("recent_files")
        return [path for path in recent if isinstance(path, str)] if isinstance(recent, list) else []

    def _rebuild_recent_menu(self) -> None:
        self._recent_menu.clear()
        recent = self._recent_files(self._load_prefs())
        for p in recent:
            act = QAction(Path(p).name, self)
            act.setData(p)
            act.triggered.connect(lambda checked, path=p: self._on_open_recent(Path(path)))
            self._recent_menu.addAction(act)
        if not recent:
            empty = QAction("(empty)", self)
            empty.setEnabled(False)
            self._recent_menu.addAction(empty)

    # ── Preferences ───────────────────────────────────────────────────────────

    @staticmethod
    def _prefs_path() -> Path:
        return Path.home() / ".hydrosim" / "preferences.json"

    def _load_prefs(self) -> dict:
        """What is stored, or {} if that is damaged."""
        import json
        try:
            prefs = json.loads(self._prefs_path().read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        return prefs if isinstance(prefs, dict) else {}

    def _save_prefs(self, prefs: dict) -> None:
        import json
        p = self._prefs_path()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(prefs, indent=2), encoding="utf-8")
        except OSError as exc:
            self.log(f"The preferences could not be saved: {exc}")

    def _on_zoom_in(self)    -> None:
        if hasattr(self, "_canvas"): self._canvas.zoom_in()
    def _on_zoom_out(self)   -> None:
        if hasattr(self, "_canvas"): self._canvas.zoom_out()
    def _on_zoom_reset(self) -> None:
        if hasattr(self, "_canvas"): self._canvas.zoom_reset()

    # ── Edits ─────────────────────────────────────────────────────────────────

    def _after_edit(self) -> None:
        """
        The one call after every change to the model or its run settings: make it a
        step that can be undone, and show it. One that changed nothing is no step.
        """
        self._history.record(snapshot.take(self._graph, self._sim_settings))
        self._scene.sync(self._graph)
        self._result_mgr.rebind(self._graph)
        self._show_model_state()

    def _on_element_dropped(self, type_name: str, scene_pos) -> None:
        """User dropped a palette item: add the element there and open its dialog."""
        element = self._create_element_of_type(type_name, (scene_pos.x(), scene_pos.y()))
        if element is None:
            return
        editing.add(self._graph, element)
        self._after_edit()
        self._open_property_dialog(element)

    def _on_element_double_clicked_palette(self, type_name: str) -> None:
        """User double-clicked a palette item: add it at the centre of the view."""
        centre = self._canvas.viewport().rect().center()
        self._on_element_dropped(type_name, self._canvas.mapToScene(centre))

    def _create_element_of_type(self, type_name: str, position: tuple) -> "ElementBase | None":  # type: ignore
        """Instantiate a default element of the given type name, with a free name."""
        klass = ELEMENT_TYPES.get(type_name)
        if klass is None:
            return None
        base = "Result" if type_name == "TimeHistoryResult" else type_name
        return klass(name=editing.free_name(self._graph, base), position=position)

    def _open_property_dialog(self, element: "ElementBase") -> None:  # type: ignore
        """Open the appropriate property dialog for an element."""
        klass = catalogue.entry(type(element).__name__).dialog
        dlg = klass(element, self._graph, parent=self)
        old_name = element.name
        if dlg.exec():
            # Changes already applied inside dialog._on_ok → apply_changes()
            self._after_edit()
            parts = []
            if dlg.removed_links:
                parts.append("\n".join((
                    "These links used inputs or outputs that no longer exist:",
                    *dlg.removed_links,
                    "Undo brings them back.",
                )))
            if element.name.lower() != old_name.lower():
                left_alone = editing.formulas_left_alone(self._graph, old_name)
                if left_alone:
                    parts.append("\n".join((
                        f"The formulas of these elements still say \"{old_name}\":",
                        *left_alone,
                        f"They cannot be read, or would have more than {MOST_CHARACTERS} "
                        "characters with the new name. Change them by hand.",
                    )))
            if parts:
                self._warn("Links removed" if dlg.removed_links else "Formulas left alone",
                           "\n\n".join(parts))

    def _on_element_double_clicked(self, element_id: str) -> None:
        """Canvas double-click → open result viewer or property dialog."""
        element = self._graph.elements.get(element_id)
        if element is None:
            return
        if self._result_mgr.has(element_id):
            self._scene.end_drag()   # its window may get the release of the button
            self._result_mgr.show_result(
                element, self._results_store, self._graph, parent=self
            )
        else:
            self._open_property_dialog(element)

    def _on_selection_changed(self) -> None:
        self._act_delete.setEnabled(bool(self._scene.selectedItems()))

    def _on_moves_finished(self, moves: dict[str, tuple[float, float]]) -> None:
        """User let go of the cards that were dragged."""
        editing.move(self._graph, moves)
        self._after_edit()

    def _on_connection_requested(
        self, from_id: str, from_port: str, to_id: str, to_port: str
    ) -> None:
        """User completed a drag-connect."""
        try:
            editing.link(self._graph, from_id, from_port, to_id, to_port)
        except editing.EditError as exc:
            self._warn("Cannot Connect", str(exc))
            return
        self._after_edit()

    def _on_delete_requested(self, element_ids: list[str], connection_ids: list[str]) -> None:
        """User pressed Delete or Backspace."""
        editing.delete(self._graph, element_ids, connection_ids)
        self._after_edit()

    def _get_model_name(self) -> str:
        """The name of its file, or the one that it was given in _start_model()."""
        return self._model_path.stem if self._model_path else self._name

    def _on_toggle_log(self, checked: bool) -> None:
        if checked:
            self._log_dock.show()
        else:
            self._log_dock.hide()

    def _on_about(self) -> None:
        QMessageBox.about(
            self,
            "About HydroSim",
            "<b>HydroSim v0.1.0</b><br><br>"
            "Open-source hydrological simulation platform.<br><br>"
            "Built with PyQt6 · Python · NumPy · NetworkX",
        )

    # ── Public API (called by canvas/simulation in later phases) ──────────────

    def set_zoom_pct(self, pct: int) -> None:
        self._statusbar.set_zoom(pct)

    def set_simulation_running(self, running: bool) -> None:
        state = "running" if running else "idle"
        self._toolbar.set_simulation_state(state)
        self._act_run.setEnabled(not running)
        self._act_stop.setEnabled(running)
        self._act_clear.setEnabled(not running)
        self._run_now_btn.setEnabled(not running)
        self._statusbar.set_sim_state(state)

    def set_simulation_complete(self, results_store: "ResultsStore") -> None:  # type: ignore
        runs, steps, elapsed_s = (
            results_store.runs, results_store.completed_steps, results_store.run_duration_s)
        if runs == 1:
            elapsed_str = f"{elapsed_s*1000:.0f}ms" if elapsed_s < 1 else f"{elapsed_s:.2f}s"
            self._run_summary = f"Complete — {steps_text(steps)} in {elapsed_str}"
        else:
            elapsed_str = f"{elapsed_s*1000:.0f} ms" if elapsed_s < 1 else f"{elapsed_s:.1f} s"
            self._run_summary = f"Complete — {runs_text(runs, steps)} in {elapsed_str}"
        self._statusbar.set_sim_state("complete", self._run_summary)
        self._results_store = results_store

    def log(self, message: str) -> None:
        self._log_dock.append(message)
        if not self._log_dock.isVisible():
            self._log_dock.show()
            self._act_toggle_log.setChecked(True)

    # ── AutoSave ──────────────────────────────────────────────────────────────

    def _autosave(self) -> bool | None:
        """
        Save a backup, every 5 minutes, when the model has unsaved changes. It is the
        last complete step, also if an edit has failed halfway since.
        Returns None if there is nothing to save, and False if saving failed.
        """
        if not self._modified or self._graph.element_count == 0:
            return None
        from hydrosim.model.serialiser import ModelSerialiser
        path = self._autosave_file or self._new_autosave_file()
        # A model that was never saved gets its name and time of creation when it is.
        # Until then it has the name of the autosave, by which _load_file knows it.
        metadata = self._metadata or {"name": path.name}
        try:
            ModelSerialiser.save(*snapshot.restore(self._history.current), path, metadata)
        except Exception:
            return False   # without a message, as it is tried again in 5 minutes
        self._autosave_file = path
        return True

    @staticmethod
    def _autosave_folder() -> Path:
        return (Path.home() / ".hydrosim" / "autosave").resolve()

    def _is_in_autosave_folder(self, path: Path) -> bool:
        return path.resolve().parent == self._autosave_folder()

    def _new_autosave_file(self) -> Path:
        """
        A file for the autosaves of this model alone: another of the same name can be
        open in another window, or have an autosave left from a crash.
        """
        unique = uuid.uuid4().hex[:8]
        return self._autosave_folder() / f"{self._get_model_name()}_autosave_{unique}.hydrosim"

    @staticmethod
    def _name_in_autosave(path: Path) -> str:
        """The name of the model that an autosave file was made for."""
        # Files of earlier versions end in _autosave
        return re.sub(r"_autosave(_[0-9a-f]{8})?$", "", path.stem)

    def _is_autosave(self, path: Path) -> bool:
        path = path.resolve()
        return (self._is_in_autosave_folder(path)
                and self._name_in_autosave(path) != path.stem)

    def _remove_autosave(self) -> None:
        """The model on screen was saved or is given up, so its autosave has no use."""
        if self._autosave_file is not None:
            self._delete_autosave(self._autosave_file)
            self._autosave_file = None

    @staticmethod
    def _delete_autosave(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass   # in use by another program: it is offered again at the next start

    def check_autosave_recovery(self) -> bool:
        """
        Called at startup. Offers to restore the newest autosave, and deletes it if
        the user does not want it. Returns False if there is none.
        Cancel, which is also Escape and closing the question, leaves it for the next
        start. Without that button Escape would be No.
        """
        saves = [path for path in self._autosave_folder().glob("*.hydrosim")
                 if self._is_autosave(path)]
        if not saves:
            return False
        path = max(saves, key=lambda save: save.stat().st_mtime)
        when = self._time_of_saving(path)

        reply = QMessageBox.question(
            self,
            "Auto-save Found",
            f"HydroSim found an auto-saved version of '{self._name_in_autosave(path)}'"
            + (f"\nfrom {when}" if when else "") + ".\n\nRestore it?\n"
            "If you choose No, the auto-saved version is deleted.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._load_file(path)
        elif reply == QMessageBox.StandardButton.No:
            self._delete_autosave(path)
        return True

    @staticmethod
    def _time_of_saving(path: Path) -> str:
        """As '24 December 2026, 04:41' in local time, or '' if the file does not tell."""
        import json
        try:
            text = json.loads(path.read_text(encoding="utf-8"))["metadata"]["modified"]
            time = QDateTime.fromString(text, Qt.DateFormat.ISODateWithMs).toLocalTime()
        except Exception:
            return ""
        return QLocale.c().toString(time, "d MMMM yyyy, HH:mm")   # in English

    def _confirm_discard_changes(self, before: str = "continuing") -> bool:
        """
        Returns True if it's OK to proceed: nothing to save, saved now, or discarded.
        The autosave stays until the model is really given up, which can still fail.
        """
        if not self._modified:
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved Changes",
            f"You have unsaved changes.\nDo you want to save before {before}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Save:
            return self._on_save()
        return reply == QMessageBox.StandardButton.Discard

    # ── Window events ──────────────────────────────────────────────────────────

    def event(self, event) -> bool:
        # Any dialog, also one opened with a key while a card is dragged: the canvas
        # does not hear of the mouse until it is closed
        if event.type() == QEvent.Type.WindowBlocked:
            self._scene.end_drag()
        return super().event(event)

    def closeEvent(self, event) -> None:
        if not self._confirm_discard_changes(before="closing"):
            event.ignore()
            return
        self._end_run()
        self._remove_autosave()
        event.accept()
