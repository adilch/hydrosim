"""
MainWindow — the top-level application window.
Contains the tabs with the commands and the elements, the canvas, the log and the bottom line.
"""
from __future__ import annotations

import re
import traceback
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QDateTime, QEvent, QLocale, QObject, QPoint, QPointF, QRect, Qt, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence
from PyQt6.QtWidgets import (
    QDockWidget, QFileDialog, QMainWindow, QMenu, QMessageBox, QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

from hydrosim.engine.parser import MOST_CHARACTERS
from hydrosim.engine.runner import steps_between_snapshots
from hydrosim.gui import catalogue, examples
from hydrosim.gui.add_box import AddBox
from hydrosim.gui.bottom_line import BottomLine, RunState, time_text
from hydrosim.gui.canvas.element_item import card_size, on_grid
from hydrosim.gui.commands import Command
from hydrosim.gui.details_panel import DetailsPanel
from hydrosim.gui.element_button import ElementButton
from hydrosim.gui.pointer_message import PointerMessage
from hydrosim.gui.problem_list import ProblemList
from hydrosim.gui.ribbon import Group, Ribbon
from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model import editing, layout, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import ELEMENT_TYPES
from hydrosim.model.fields import runs_text, sentences, step_text, steps_text
from hydrosim.model.graph import ModelGraph
from hydrosim.model.history import History
from hydrosim.model.problems import Level, Problem, element_named_in, problems_of
from hydrosim.model.validator import ModelValidator

from hydrosim.gui.styles.theme import (
    APP_MIN_HEIGHT, APP_MIN_WIDTH, DETAILS_W, DETAILS_W_MAX, DETAILS_W_MIN, GRID_SPACING, PANEL_BG, TEXT_PRIMARY,
)

if TYPE_CHECKING:
    from hydrosim.engine.results import ResultsStore

# The model is checked when nothing was changed for so long, in ms
_CHECK_AFTER = 300

# New results wait for the dialogs of the results window. If one of the main window is opened just
# when the last of these is closed, they wait for that one as well
_NEW_ONES_ARE_READY = "New results are ready"
_NEW_ONES_WAIT      = "They are shown when you close the open dialog."

# In the preferences: whether the buttons of a tab and the details panel are shown, and how wide that is
_ROW_SHOWN     = "tab_row_shown"
_DETAILS_SHOWN = "details_shown"
_DETAILS_WIDTH = "details_width"


def _percent(fraction: float) -> int:
    """How much of a run is done. It is 100 only when all is, and 29 for 0.29, of which Python makes 28.999…"""
    return int(100 * fraction + 1e-9)


def _description_in(metadata: dict) -> str:
    """The description of a model in its file, where somebody may have put something else."""
    description = metadata.get("description")
    return description if isinstance(description, str) else ""


# ── Simulation log dock ───────────────────────────────────────────────────────

class _LogText(QTextEdit):
    """The text of the log. Ctrl+C copies what is marked in it, and not the selected elements."""

    def event(self, event: QEvent) -> bool:
        # A text that can only be read leaves this key to the window, unlike a field to type in
        if event.type() == QEvent.Type.ShortcutOverride and event.matches(QKeySequence.StandardKey.Copy):
            event.accept()
            return True
        return super().event(event)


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
        self._text = _LogText()
        self._text.setReadOnly(True)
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

    def show_end(self) -> None:
        """Show the last line. Qt does it by itself only if the user has not scrolled up."""
        place = self._text.verticalScrollBar()
        place.setValue(place.maximum())


# ── MainWindow ────────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    """
    Top-level application window.

    Layout (top to bottom):
      Ribbon      (88px: the tabs, and the buttons of the current one, which can be hidden)
      Canvas      (flex), and over it the ProblemList, while the user wants to see it, and the AddBox.
                  At its right the DetailsPanel (280px, which the user can change or hide)
      BottomLine  (28px)
      _SimLogDock (only when the user opens it, or switches debug mode on)

    There is no menu bar. All that the user can do is a Command in _setup_commands(), and
    _show_commands() is the one place that switches them on and off.
    """

    def __init__(self):
        super().__init__()
        self.setWindowTitle("HydroSim — Untitled")
        self.setMinimumSize(APP_MIN_WIDTH, APP_MIN_HEIGHT)
        self.resize(1280, 768)

        # Model state
        self._model_path:   Path | None = None
        self._metadata:     dict        = {}     # as in the file, empty for a new model
        self._description   = ""                 # of the model, in the history and not in _metadata
        self._autosave_file: Path | None = None  # of this model, if there is one
        self._results_store = None
        self._run_numbers:  str | None  = None   # snapshot.numbers of what gave the results
        self._known_numbers: tuple[str | None, str] = (None, "")   # a state of the model, and its numbers
        self._sim_thread:   SimulationThread | None = None   # only during a run
        self._run_count     = 0
        self._percent_done  = 0                  # of the present run
        self._telling_fault = False
        self._closing       = False              # while the user is asked about unsaved changes before that
        self._told_of_prefs = False              # that they cannot be saved
        self._to_be_fitted  = False              # the model, as soon as the window is shown
        self._add_place     = QPointF()          # on the canvas, for what is chosen in the add box
        self._copied        = ""                 # what was copied last, for any model that is open then
        self._pastes        = 0                  # how often that was pasted into this model

        # What the bottom line and the list of problems say
        self._problems: list[Problem] = []       # of the last check
        self._waiting:  tuple[ResultsStore, str] | None = None   # results that cannot be shown yet, and their numbers
        self._run_lines: list[Problem] = []      # what the run said that gave the newest results
        self._failure:  tuple[Problem, str] | None = None        # why the last run failed, if it did, and its numbers
        self._said:     tuple[RunState, str] | None = None       # what was done last, until the next edit

        # Debug mode — off by default
        self._debug_mode:     bool = False
        self._debug_interval: int  = 10   # log snapshot every 10% of steps, or with 0 every step

        from hydrosim.gui.results.hydrograph_widget import ResultWindowManager
        self._result_mgr = ResultWindowManager()

        self._setup_commands()
        self._setup_ui()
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

        # Tabs
        self._ribbon = self._build_ribbon()
        root.addWidget(self._ribbon)

        # Canvas, and the details panel beside it
        self._canvas_panel = self._build_canvas_placeholder()
        # The Tab key goes from one to the next in the order in which they are made
        self._problem_list = ProblemList(self._canvas)
        self._details = DetailsPanel(self._act_copy, self._act_delete, self._act_sim_settings)
        self._middle  = self._build_middle()
        root.addWidget(self._middle, stretch=1)

        self._bottom_line = BottomLine()
        root.addWidget(self._bottom_line)

        # Simulation log dock
        self._log_dock = _SimLogDock(self)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._log_dock)
        self._log_dock.hide()

        self._pointer_message = PointerMessage(self, self._canvas)
        self._add_box = AddBox(self, self._canvas)

    def _build_middle(self) -> QSplitter:
        """The canvas and the details panel, with an edge between them that can be dragged."""
        prefs = self._load_prefs()
        width = prefs.get(_DETAILS_WIDTH)
        self._details_width = min(max(width, DETAILS_W_MIN), DETAILS_W_MAX) if type(width) is int else DETAILS_W
        middle = QSplitter(Qt.Orientation.Horizontal)
        middle.addWidget(self._canvas_panel)
        middle.addWidget(self._details)
        middle.setChildrenCollapsible(False)
        middle.setHandleWidth(0)        # the panel draws the line, and a few pixels beside it take the mouse
        middle.setStretchFactor(0, 1)
        middle.setStretchFactor(1, 0)
        middle.setSizes([APP_MIN_WIDTH, self._details_width])
        middle.handle(1).installEventFilter(self)
        shown = prefs.get(_DETAILS_SHOWN) is not False
        self._details.setVisible(shown)
        self._act_details.setChecked(shown)
        return middle

    def _build_ribbon(self) -> Ribbon:
        """The tabs with the commands, in the order in which a model is made, run and looked at."""
        tabs = {
            "Home": (
                Group("File", (self._act_new, self._act_open, self._act_recent, self._act_examples,
                               self._act_save, self._act_save_as)),
                Group("Edit", (self._act_undo, self._act_redo, self._act_delete, self._act_copy, self._act_paste)),
                Group("HydroSim", (self._act_about, self._act_exit)),
            ),
            "Build": (*self._groups_of_elements(), Group("Arrange", (self._act_tidy,))),
            "Run": (
                Group("Settings", (self._act_sim_settings,)),
                Group("Run", (self._act_check, self._act_run, self._act_stop, self._act_clear)),
                Group("Debug", (self._act_debug,)),
            ),
            "Results": (
                Group("Charts", (self._act_results, self._act_export_chart, self._act_export_all)),
            ),
            "View": (
                Group("Zoom", (self._act_zoom_fit, self._act_zoom_in, self._act_zoom_out, self._act_zoom_reset)),
                Group("Details", (self._act_details,)),
                Group("Log", (self._act_toggle_log,)),
            ),
        }
        always = (self._act_save, self._act_undo, self._act_redo)
        ribbon = Ribbon(tabs, always, self._act_run, self._act_stop)
        ribbon.show_tab("Build")
        ribbon.set_row_shown(self._load_prefs().get(_ROW_SHOWN) is not False)
        ribbon.row_toggled.connect(self._on_row_toggled)
        return ribbon

    def _groups_of_elements(self) -> list[Group]:
        """A button for every element of the catalogue."""
        groups = []
        for name in catalogue.GROUPS:
            entries = [entry for entry in catalogue.ENTRIES if entry.group == name]
            buttons = tuple(ElementButton(entry) for entry in entries)
            for button in buttons:
                button.add_requested.connect(self._set_what_is_typed)
                button.add_requested.connect(self._on_add_requested)
            groups.append(Group(name, buttons, entries[0].icon, entries[0].colour))
        return groups

    def _build_canvas_placeholder(self) -> QWidget:
        """The cards and links, and the view on them, which tell the window what the user does there."""
        from hydrosim.gui.canvas.scene import HydroScene
        from hydrosim.gui.canvas.view  import HydroView

        self._scene  = HydroScene()
        self._canvas = HydroView(self._scene)

        self._scene.moves_finished.connect(self._on_moves_finished)
        self._scene.element_double_clicked.connect(self._on_element_double_clicked)
        self._scene.link_dropped.connect(self._on_link_dropped)
        self._scene.delete_requested.connect(self._on_delete_requested)
        self._canvas.element_dropped.connect(self._on_element_dropped)
        self._canvas.empty_double_clicked.connect(self._on_empty_double_clicked)
        self._canvas.zoom_changed.connect(self.set_zoom_pct)

        holder = QWidget()      # of the canvas and what lies over it: in the splitter, that would be a part beside it
        in_holder = QVBoxLayout(holder)
        in_holder.setContentsMargins(0, 0, 0, 0)
        in_holder.addWidget(self._canvas)
        return holder

    # ── Commands ──────────────────────────────────────────────────────────────

    def _setup_commands(self) -> None:
        """All that the user can do, with its word, icon, tooltip and keys."""
        self._act_new = self._command("New", "new", "Start with an empty model", "Ctrl+N")
        self._act_open = self._command("Open", "open", "Open a model from a file", "Ctrl+O")
        self._act_recent = self._command("Recent", "recent", "Open one of the models that you had open last")
        self._act_examples = self._command("Examples", "examples", "Open one of the models that come with HydroSim")
        self._act_save = self._command("Save", "save", "Save the model in its file", "Ctrl+S")
        self._act_save_as = self._command("Save as", "save_as", "Save the model in another file", "Ctrl+Shift+S")

        self._act_undo = self._command(
            "Undo", "undo", "Take back the last change of the model", "Ctrl+Z", drops_typed=True)
        self._act_redo = self._command(
            "Redo", "redo", "Make the change again that you took back last", "Ctrl+Y", "Ctrl+Shift+Z",
            drops_typed=True)
        # The canvas handles the key: as a shortcut it would not reach the text fields
        self._act_delete = self._command("Delete", "delete", "Remove the selected elements and links", key="Del")
        self._act_copy = self._command(
            "Copy", "copy", "Keep a copy of the selected elements and the links between them", "Ctrl+C")
        self._act_paste = self._command(
            "Paste", "paste", "Add the elements that you copied last, also to another model", "Ctrl+V")

        self._act_tidy = self._command(
            "Tidy up", "tidy", "Put all elements into columns by the direction of their links")

        self._act_about = self._command("About", "about", "See which version of HydroSim this is")
        self._act_exit = self._command("Exit", "exit", "Close HydroSim", "Ctrl+Q")

        self._act_sim_settings = self._command(
            "Settings", "settings", "Set the start, the end, the timestep and the number of runs", "Ctrl+T")
        self._act_check = self._command("Check", "check", "List what is wrong with the model")
        self._act_run = self._command("Run", "run", "Run the model from its start time to its end time", "F5")
        self._act_stop = self._command("Stop", "stop", "End the run now, without new results", "Escape")
        # A key that is held repeats. The Escape that closes a list or a dialog must not stop the run
        # as well, and one F5 is one run
        for command in (self._act_run, self._act_stop):
            command.setAutoRepeat(False)
        self._act_clear = self._command(
            "Clear results", "clear_results", "Remove the results of the last run, and what it said")
        self._act_debug = self._command(
            "Debug", "debug",
            "Open the log, and write the values of all elements to it during a run, and warnings as well", "Ctrl+D")
        self._act_debug.setCheckable(True)

        self._act_results = self._command("Charts", "charts", "Show the results as charts, tables and statistics")
        self._act_export_chart = self._command(
            "Export chart", "export_chart", "Save the values of the chart in front as a CSV file")
        self._act_export_all = self._command(
            "Export all", "export_all", "Save the values of every chart, each as a CSV file")

        self._act_zoom_fit = self._command("Fit", "fit", "Show the whole model", "Ctrl+Shift+F")
        self._act_zoom_in = self._command("Zoom in", "zoom_in", "Show the model larger", "Ctrl+=")
        self._act_zoom_out = self._command("Zoom out", "zoom_out", "Show the model smaller", "Ctrl+-")
        self._act_zoom_reset = self._command("100 %", "zoom_100", "Show the model in its normal size", "Ctrl+0")
        self._act_details = self._command(
            "Details", "details", "Show or hide the values of what is selected", "F4")
        self._act_details.setCheckable(True)
        self._act_toggle_log = self._command(
            "Log", "log", "Show or hide the messages about the model and its runs", "Ctrl+L")
        self._act_toggle_log.setCheckable(True)

        # Their menus
        self._recent_menu = QMenu(self)
        self._recent_menu.setToolTipsVisible(True)      # with the folder of each file
        self._act_recent.setMenu(self._recent_menu)
        self._rebuild_recent_menu()

        self._example_menu = QMenu(self)
        for name in examples.EXAMPLES:
            act = self._example_menu.addAction(name)
            act.triggered.connect(lambda checked, name=name: self._on_open_example(name))
        self._act_examples.setMenu(self._example_menu)

        verb_menu = QMenu(self)
        levels = QActionGroup(self)     # one of them is always chosen
        self._verb_actions = {}
        for label, interval in [
            ("Every step  (verbose)",  0),
            ("Every 5%  (detailed)",   5),
            ("Every 10%  (summary)",  10),
            ("Every 25%  (sparse)",   25),
        ]:
            act = levels.addAction(label)
            act.setCheckable(True)
            act.setChecked(interval == self._debug_interval)
            act.setData(interval)
            verb_menu.addAction(act)
            self._verb_actions[interval] = act
        levels.triggered.connect(self._on_debug_verbosity)
        self._act_debug.setMenu(verb_menu)

    def _command(self, text: str, icon: str, tip: str, *shortcuts: str, key: str = "",
                 drops_typed: bool = False) -> Command:
        """
        Every command first sets what is typed in the details panel, so that it works with the model that
        the user sees. Only Undo and Redo drop it instead.
        """
        command = Command(self, text, icon, tip, shortcuts, key)
        if not drops_typed:
            command.triggered.connect(self._set_what_is_typed)      # before anything else hears of it
        self.addAction(command)     # its keys work wherever the keyboard is in the window
        return command

    def _show_commands(self) -> None:
        """
        Switch every command on or off, with the reason for the user, as the window is now. To
        call after anything that one of them depends on. Save is always on: the file can be gone
        without the window knowing, and to look for it can take long on a network drive.
        """
        running = "A run is going on" if self._sim_thread is not None else ""
        failed     = self._failure is not None
        no_results = "" if self._results_store is not None else running or (
            "The last run failed, so there are no results" if failed else "Run the model first")
        no_charts = no_results or ("" if self._result_mgr.has_charts else (
            "The last run had no chart: add a Time History and run again"))
        for command, why_not in (
            (self._act_recent, "You have not opened a model yet" if self._recent_menu.isEmpty() else ""),
            (self._act_undo, "" if self._history.can_undo else "There is nothing to undo"),
            (self._act_redo, "" if self._history.can_redo else "There is nothing to redo"),
            (self._act_delete, "" if self._scene.selectedItems() else "Select an element or a link first"),
            (self._act_copy, "" if self._selected_elements() else "Select an element first"),
            (self._act_paste, "" if self._copied else "Copy an element first"),
            (self._act_tidy, "" if self._graph.element_count >= 2 else "Add at least two elements first"),
            (self._act_run, running or ("" if self._graph.element_count else "Add elements first")),
            (self._act_stop, "" if running else "No run is going on"),
            (self._act_clear, running or ("" if failed else no_results)),
            (self._act_results, no_charts),
            (self._act_export_chart, no_charts),
            (self._act_export_all, no_charts),
        ):
            command.set_available(not why_not, why_not)
        self._bottom_line.set_run_available(self._act_run.isEnabled(), self._act_run.toolTip())

    # ── Signal wiring ─────────────────────────────────────────────────────────

    def _connect_signals(self) -> None:
        self._act_new.triggered.connect(self._on_new)
        self._act_open.triggered.connect(self._on_open)
        self._act_save.triggered.connect(self._on_save)
        self._act_save_as.triggered.connect(self._on_save_as)
        self._act_exit.triggered.connect(self.close)

        self._act_undo.triggered.connect(self._on_undo)
        self._act_redo.triggered.connect(self._on_redo)
        self._act_delete.triggered.connect(self._scene.delete_selected)
        self._act_copy.triggered.connect(self._on_copy)
        self._act_paste.triggered.connect(self._on_paste)
        self._act_tidy.triggered.connect(self._on_tidy)
        self._scene.selectionChanged.connect(self._on_selection_changed)

        self._act_check.triggered.connect(self._on_check)
        self._act_run.triggered.connect(self._on_run)
        self._act_stop.triggered.connect(self._on_stop)
        self._act_sim_settings.triggered.connect(self._on_sim_settings)
        self._act_clear.triggered.connect(self._on_clear_results)
        self._act_debug.toggled.connect(self._on_debug_toggled)

        self._act_results.triggered.connect(self._result_mgr.show)
        self._act_export_chart.triggered.connect(self._result_mgr.export_current)
        self._act_export_all.triggered.connect(self._result_mgr.export_all)

        self._act_zoom_in.triggered.connect(self._canvas.zoom_in)
        self._act_zoom_out.triggered.connect(self._canvas.zoom_out)
        self._act_zoom_reset.triggered.connect(self._canvas.zoom_reset)
        self._act_zoom_fit.triggered.connect(lambda: self._canvas.zoom_to_fit())
        self._act_details.triggered.connect(self._on_details_toggled)
        self._details.edited.connect(self._on_element_edited)
        self._details.description_edited.connect(self._on_description_edited)
        self._details.element_requested.connect(self._on_element_requested)
        self._details.link_removal_requested.connect(self._on_link_removal_requested)
        self._act_toggle_log.triggered.connect(self._log_dock.setVisible)
        self._log_dock.visibilityChanged.connect(self._on_log_visibility_changed)
        for part in (self._ribbon, self._problem_list, self._details, self._bottom_line, self._add_box):
            part.keyboard_left.connect(self._canvas.setFocus)
        self._add_box.chosen.connect(lambda type_name: self._add_at(type_name, self._add_place))

        self._act_about.triggered.connect(self._on_about)

        self._bottom_line.problems_clicked.connect(self._on_problems_clicked)
        self._bottom_line.run_clicked.connect(self._act_run.trigger)
        self._bottom_line.zoom_in_clicked.connect(self._act_zoom_in.trigger)
        self._bottom_line.zoom_out_clicked.connect(self._act_zoom_out.trigger)
        self._bottom_line.zoom_reset_clicked.connect(self._act_zoom_reset.trigger)
        self._problem_list.element_clicked.connect(self._on_problem_clicked)
        self._problem_list.delete_pressed.connect(self._on_delete_in_the_list)

        # After an edit, the model is checked when the user pauses
        self._check_timer = QTimer(self)
        self._check_timer.setSingleShot(True)
        self._check_timer.setInterval(_CHECK_AFTER)
        self._check_timer.timeout.connect(self._check)

        # AutoSave every 5 minutes when there are unsaved changes
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(5 * 60 * 1000)   # 5 minutes
        self._autosave_timer.timeout.connect(self._autosave)
        self._autosave_timer.start()

    # ── Debug mode ────────────────────────────────────────────────────────────

    def _on_debug_toggled(self, checked: bool) -> None:
        self._debug_mode = checked
        if checked:
            self._log_dock.show()
        state_str = "ON" if checked else "OFF"
        self.log(
            f"Debug Mode {state_str}  "
            + (f"(logging {self._snapshots()})" if checked else "")
        )
        if checked:
            self.log(
                "  Warnings will be written here instead of pop-up dialogs, as long as the log is open.\n"
                "  Element values and water balance logged at each snapshot interval.\n"
                "  Choose how often at the arrow of Run > Debug."
            )

    def _on_debug_verbosity(self, level: QAction) -> None:
        self._debug_interval = level.data()
        self.log(f"Debug verbosity: logging {self._snapshots()}")

    def _snapshots(self) -> str:
        return f"every {self._debug_interval}% of steps" if self._debug_interval else "every step"

    # ── Centralised warn / error (respect debug mode) ─────────────────────────

    def _warn(self, title: str, message: str, also_dialog: bool = True) -> None:
        """
        Show a warning. It is always logged, and in debug mode that is enough, as long as the log
        is open: then its end comes into view.
        """
        self.log(f"WARNING — {title}: {message}")
        if self._debug_mode and self._log_dock.isVisible():
            self._log_dock.show_end()
        elif also_dialog:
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
        try:
            self._show_commands()       # what has failed may not have come to this
        except Exception:
            self.log(f"ERROR — {traceback.format_exc()}")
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
        description:   str = "",
    ) -> None:
        """
        Show another model, all of it, with a new history and without results. The one
        shown before is given up, and its autosave with it. A model with all elements in
        one place is tidied first, which is no change of it that the user has to save.

        saved:         False if it was never saved in this form, so it stays marked as
                       unsaved until it is
        path:          its file, if it has one
        metadata:      that of its file
        autosave_file: the autosave that it was restored from
        name:          what it is called as long as it has no file
        description:   what its file says about it
        """
        self._end_run()
        self._pointer_message.vanish()
        self._add_box.close_box()
        if self._autosave_file != autosave_file:
            self._remove_autosave()
        self._model_path    = path
        self._name          = name
        self._metadata      = metadata or {}
        self._description   = description
        self._autosave_file = autosave_file
        self._graph         = graph
        self._sim_settings  = settings
        self._pastes        = 0
        if layout.all_in_one_place(graph):
            self._put_into_columns()
        self._history       = History(snapshot.take(graph, settings, description))
        self._saved_state: str | None = self._history.current if saved else None
        self._problems      = []        # those of the other model
        # Empty first: this model can have the ids of the one that was open, and its
        # cards would keep their selection and result marks
        self._scene.sync(ModelGraph())
        self._scene.sync(graph)
        self._to_be_fitted = not self.isVisible()       # until then the canvas does not have its size
        if not self._to_be_fitted:
            self._canvas.show_model()
        self.set_simulation_running(False)
        self._on_clear_results()
        self._check()
        self._canvas.setFocus()     # so that its keys work at once, such as Delete

    def _on_undo(self) -> None:
        self._go_to(self._history.undo())

    def _on_redo(self) -> None:
        self._go_to(self._history.redo())

    def _go_to(self, state: str) -> None:
        """Show another state of the same model. Selection, view and results stay."""
        self._graph, self._sim_settings = snapshot.restore(state)
        self._description = snapshot.description(state)
        self._said = None
        self._pointer_message.vanish()
        self._show_commands()       # at once, as the drawing could fail
        self._scene.sync(self._graph)
        self._result_mgr.rebind(self._graph)
        self._show_model_state()
        self._check()

    def _show_model_state(self) -> None:
        """All that the window shows about the model outside the canvas."""
        name = self._get_model_name()
        self.setWindowTitle(f"HydroSim — {name}{'*' if self._modified else ''}")
        self._bottom_line.set_model(name)
        settings = self._sim_settings
        self._bottom_line.set_step(time_text(
            settings.dt, settings.n_steps, ModelValidator(self._graph).number_of_runs(settings)))
        self._show_details()

        self._result_mgr.set_out_of_date(self._results_store is not None and self._run_numbers != self._numbers)
        self._scene.mark_results_available(
            [eid for eid in self._graph.elements if self._result_mgr.has(eid)])
        self._show_commands()
        self._show_run_state()

    def _show_details(self) -> None:
        """Tell the panel what is selected. While the canvas is drawn anew, some of it can be gone from the model."""
        elements = [element_id for element_id in self._selected_elements() if element_id in self._graph.elements]
        links = [link_id for link_id, link in self._scene.connection_items.items()
                 if link.isSelected() and link_id in self._graph.connections]
        self._details.show_model(
            self._graph, self._sim_settings, self._get_model_name(), self._description, elements, links)

    @property
    def _numbers(self) -> str:
        """
        snapshot.numbers of the model as it is now. They take a while with a long series, so ask for
        them only if there is something to compare them with.
        """
        state = self._history.current
        if self._known_numbers[0] is not state:
            self._known_numbers = state, snapshot.numbers(state)
        return self._known_numbers[1]

    @property
    def _newest(self) -> tuple[ResultsStore, str] | None:
        """The results of the last run that gave any, and its numbers. Those that are shown can be older."""
        shown = None if self._results_store is None else (self._results_store, self._run_numbers)
        return self._waiting or shown

    def _show_run_state(self) -> None:
        """What the bottom line says about the run and the results. The first of these that is true."""
        if self._sim_thread is not None:
            self._bottom_line.set_run(RunState.RUNNING, f"Running, {self._percent_done} %")
            return
        results, numbers = self._newest or (None, None)
        old = results is not None and numbers != self._numbers      # else a run would give the same again
        tip = ""
        if self._result_mgr.waits:
            state, text, tip = RunState.WAITING, _NEW_ONES_ARE_READY, _NEW_ONES_WAIT
        elif self._said is not None:
            state, text = self._said
            if old:
                text += ", results out of date"
                state = RunState.OUT_OF_DATE if state is RunState.READY else state
        elif old:
            state, text = RunState.OUT_OF_DATE, "Results out of date"
        elif results is not None:
            runs, steps = results.runs, results.completed_steps
            state, text = RunState.FINISHED, f"Finished, {steps_text(steps) if runs == 1 else runs_text(runs, steps)}"
        else:
            state, text = RunState.READY, "Ready"
        self._bottom_line.set_run(state, text, run_again=old, tip=tip)

    def _say(self, text: str, state: RunState = RunState.READY) -> None:
        """Say in the bottom line what was done, until the next edit. During a run, that goes before."""
        if self._sim_thread is None:
            self._said = state, text
            self._show_run_state()

    # ── Problems ──────────────────────────────────────────────────────────────

    def _check(self) -> bool:
        """Look for problems now, and show them. False if that failed, which stands in the list then."""
        self._check_timer.stop()
        try:
            self._problems, worked = problems_of(self._graph, self._sim_settings), True
        except Exception:       # a mistake in HydroSim. The user can go on
            self.log(f"ERROR — {traceback.format_exc()}")
            self._problems = [Problem(Level.WARNING, "The model could not be checked", "The log says why")]
            worked = False
        self._show_problems()
        return worked

    def _show_problems(self) -> None:
        """
        Those of the last check, and what a run said. That counts if the model is the one that ran.
        If there is no such run, the last one stays in the list without being counted.
        """
        def still_there(lines: list[Problem]) -> list[Problem]:
            """The same lines, without the elements that are no longer in the model."""
            return [line if line.element_id in self._graph.elements else replace(line, element_id=None)
                    for line in lines]

        told = []       # what each run said, and its numbers. A failure is newer than the results
        if self._failure is not None:
            reason, numbers = self._failure
            told.append((still_there([reason]), numbers))
        if self._newest is not None:
            _, numbers = self._newest
            told.append((still_there(self._run_lines), numbers))
        newest  = told[0][0] if told else []
        counted = next((lines for lines, numbers in told if numbers == self._numbers), None)
        shown   = newest if counted is None else counted
        if self._said is not None and self._said[0] is RunState.FAILED and shown is not newest:
            shown = newest + shown      # the bottom line says that the run failed, so the list says why
        present = self._problems + (counted or [])
        self._bottom_line.set_problems(present)
        self._mark_cards(present)
        self._problem_list.show_problems(self._problems, shown)

    def _mark_cards(self, problems: list[Problem]) -> None:
        """Mark the elements that these are about. A note gives no mark."""
        marks: dict[str, tuple[Level, list[str]]] = {}
        for problem in problems:
            if problem.level > Level.NOTE and problem.element_id is not None:
                worst, texts = marks.get(problem.element_id, (problem.level, []))
                marks[problem.element_id] = max(worst, problem.level), [*texts, problem.text]
        self._scene.mark_problems(marks)

    def _on_check(self) -> None:
        """Open the list, also if there is nothing wrong."""
        self._check()
        self._problem_list.open()

    def _on_problems_clicked(self) -> None:
        if self._problem_list.isVisible():
            self._problem_list.hide()
        else:
            self._act_check.trigger()

    def _on_problem_clicked(self, element_id: str) -> None:
        """Show the element. If it is gone, the list is older than the model."""
        if not self._canvas.show_element(element_id, self._behind_the_list()):
            self._check()

    def _on_delete_in_the_list(self, element_id: str) -> None:
        """
        Delete this element if it alone is selected. After the arrow keys, the selection can be the
        element of another row, which nobody means then.
        """
        card = self._scene.element_items.get(element_id)
        if card is not None and self._scene.selectedItems() == [card]:
            self._act_delete.trigger()

    def _behind_the_list(self) -> QRect:
        """The part of the canvas that cannot be seen, empty if the list is closed."""
        if not self._problem_list.isVisible():
            return QRect()
        place = self._canvas.viewport().mapFrom(self._canvas_panel, self._problem_list.pos())
        return QRect(place, self._problem_list.size())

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
            "description": self._description,
        }
        try:
            ModelSerialiser.save(self._graph, self._sim_settings, path, metadata)
        except Exception as exc:
            if isinstance(exc, OSError) and not path.parent.is_dir():
                self._error("Save Error", (
                    f"{path.name} could not be saved, because its folder cannot be found:\n{path.parent}\n\n"
                    "Choose another folder with Home > Save as."))
                return False
            reason = getattr(exc, "strerror", None) or exc
            self._error("Save Error", f"{path.name} could not be saved: {reason}")
            return False

        self._model_path  = path
        self._metadata    = metadata
        self._saved_state = self._history.current
        self._remove_autosave()
        self._show_model_state()
        self._say("Saved")
        self._add_recent_file(path)     # last, as it can have to tell something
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

        example, description = examples.example_name(path), _description_in(metadata)
        if self._is_autosave(path):
            path = path.resolve()   # as in _autosave_file
            if metadata.get("name") == path.name:
                metadata = {}   # of a model that was never saved, see _autosave
            self._start_model(
                graph, settings, saved=False, metadata=metadata, autosave_file=path,
                name=self._name_in_autosave(path), description=description)
        elif example:
            self._start_model(graph, settings, saved=not repairs, name=example, description=description)
        else:
            self._start_model(
                graph, settings, saved=not repairs, path=path, metadata=metadata, description=description)
        self._say("Model loaded")
        self.log(f"Loaded: {path.name}  ({graph.element_count} elements, {len(graph.connections)} connections)")
        if self._model_path is not None:    # not for an autosave or an example
            self._add_recent_file(path)     # after that, as it can have to tell something
        if repairs:
            self._warn("Check This Model", "\n".join((
                *repairs, "The file is unchanged until you save.")))

    # ── Simulation ────────────────────────────────────────────────────────────

    def _on_run(self) -> None:
        if self._sim_thread is not None or self._graph.element_count == 0:
            return      # its command is off, and says why
        checked = self._check()
        errors  = [problem for problem in self._problems if problem.level is Level.ERROR]
        if errors or not checked:
            if errors and self._debug_mode:
                self.log(f"Model validation failed — {len(errors)} error(s):")
                for error in errors:
                    self.log(f"  ✗  {error.text}" + (f"  → {error.advice}" if error.advice else ""))
            self._problem_list.open()
            return

        # The run gets a model of its own, so that this one can be edited meanwhile
        graph, settings = snapshot.restore(self._history.current)
        numbers = self._numbers

        # The results of the run before stay until there are new ones, and so does what it said
        self._said    = None
        self._failure = None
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
        self._listen(self._sim_thread.error, lambda msg: self._on_sim_error(msg, graph, numbers))

        self.set_simulation_running(True)
        self._show_problems()       # without the reason why the run before failed
        if self._debug_mode:
            self.log(
                f"[DEBUG] Run started — debug mode ON (snapshots {self._snapshots()},  "
                f"{steps_between_snapshots(settings.n_steps, self._debug_interval)} step interval)"
            )
        runs   = ModelValidator(graph).number_of_runs(settings)
        amount = steps_text(settings.n_steps) if runs == 1 else runs_text(runs, settings.n_steps)
        self.log(f"Run: {amount}, Δt = {step_text(settings.dt)}")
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
        self._ribbon.set_progress(fraction)
        self._percent_done = _percent(fraction)
        self._show_run_state()

    def _on_sim_finished(self, results, graph: ModelGraph, numbers: str) -> None:
        """graph is the model that ran, and numbers its snapshot.numbers."""
        self._end_run()
        self._run_lines = [
            *(self._line_of_a_run(Level.WARNING, line, graph) for line in results.warnings),
            *(self._line_of_a_run(Level.NOTE, line, graph) for line in results.notes)]
        self.set_simulation_running(False)
        self._result_mgr.when_free(lambda: self._show_new_results(results, graph, numbers))
        if self._result_mgr.waits:
            self._waiting = results, numbers
            self.log(f"{_NEW_ONES_ARE_READY}. {_NEW_ONES_WAIT}")
            self._show_model_state()
        self._show_problems()
        if self._debug_mode:
            self.log(
                "[DEBUG] Run complete. Check log above for element snapshots "
                "and water balance."
            )

    @staticmethod
    def _line_of_a_run(level: Level, line: str, graph: ModelGraph) -> Problem:
        """
        A line that a run wrote, with the element that it names in the model that ran. From then on
        the id tells which one it is: the element can get another name, and another one can get this.
        """
        return Problem(level, line, element_id=element_named_in(graph, line))

    def _show_new_results(self, results, graph: ModelGraph, numbers: str) -> None:
        """
        They take the place of the old ones, without opening the window. If they had to
        wait for a dialog of it, the next run may be under way.
        """
        self._waiting       = None
        self._results_store = results
        self._run_numbers   = numbers
        self._result_mgr.replace_all(results, graph, parent=self)
        self._result_mgr.rebind(self._graph)
        self._show_model_state()

    def _on_sim_stopped(self, results) -> None:
        self._end_run()
        self.set_simulation_running(False)
        self._say("Stopped")

    def _on_sim_error(self, msg: str, graph: ModelGraph, numbers: str) -> None:
        """
        graph is the model that ran, and numbers its snapshot.numbers. The list opens, and leaves
        the keyboard where it is.
        """
        self._end_run()
        self.log(f"ERROR — Simulation Error: {msg}")
        self._failure = self._line_of_a_run(Level.ERROR, f"The run failed: {msg}", graph), numbers
        self.set_simulation_running(False)
        self._say("The run failed", RunState.FAILED)
        self._show_problems()
        self._problem_list.open(take_keyboard=False, at_the_run=True)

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
        self._waiting       = None
        self._run_lines     = []
        self._failure       = None
        self._said          = None
        self._result_mgr.close_all()
        self._show_model_state()
        self._show_problems()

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
        self._show_commands()

    @staticmethod
    def _recent_files(prefs: dict) -> list[str]:
        """Only what can be one: somebody may have changed the file."""
        recent = prefs.get("recent_files")
        return [path for path in recent if isinstance(path, str)] if isinstance(recent, list) else []

    def _rebuild_recent_menu(self) -> None:
        self._recent_menu.clear()
        for p in self._recent_files(self._load_prefs()):
            act = QAction(Path(p).name.replace("&", "&&"), self)    # Qt leaves a single one out
            act.setData(p)
            act.setToolTip(p)
            act.triggered.connect(lambda checked, path=p: self._on_open_recent(Path(path)))
            self._recent_menu.addAction(act)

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
            # Once is enough, and a window that closes does not wait for an answer
            tell = not (self._closing or self._told_of_prefs)
            self._told_of_prefs = True
            self._warn("Preferences Not Saved", (
                f"HydroSim could not save its preferences in {p}: {exc.strerror or exc}\n\n"
                "At the next start it will not know which files you opened last, nor whether you have "
                "hidden the buttons of the tabs. Your models are not affected."), also_dialog=tell)

    def _on_row_toggled(self, shown: bool) -> None:
        """User hid the buttons of the tabs, or shows them again. It holds for the next start too."""
        self._save_prefs({**self._load_prefs(), _ROW_SHOWN: shown})

    # ── The details panel ─────────────────────────────────────────────────────

    def _on_details_toggled(self, shown: bool) -> None:
        """User hid the panel, or shows it again as wide as it was. It holds for the next start too."""
        self._details.setVisible(shown)
        if shown:
            self._middle.setSizes([self._middle.width() - self._details_width, self._details_width])
        self._save_prefs({**self._load_prefs(), _DETAILS_SHOWN: shown})

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """User let go of the edge of the panel: keep its width for the next start."""
        if event.type() == QEvent.Type.MouseButtonRelease and self._details.width() != self._details_width:
            self._details_width = self._details.width()
            self._save_prefs({**self._load_prefs(), _DETAILS_WIDTH: self._details_width})
        return super().eventFilter(watched, event)

    def _set_what_is_typed(self) -> None:
        """To call before anything that works with the model, or that puts another one in its place."""
        self._details.apply_pending()

    def _on_description_edited(self, description: str) -> None:
        self._description = description
        self._after_edit()

    def _on_element_requested(self, element_id: str) -> None:
        """User clicked the name of an element in the panel: show it."""
        self._canvas.show_element(element_id, self._behind_the_list())

    def _on_link_removal_requested(self, link_id: str) -> None:
        """User clicked the button of a link in the panel. It is a command like Delete, for this link alone."""
        self._set_what_is_typed()
        self._on_delete_requested([], [link_id])

    # ── Edits ─────────────────────────────────────────────────────────────────

    def _after_edit(self) -> None:
        """
        The one call after every change to the model or its run settings: make it a
        step that can be undone, and show it. One that changed nothing is no step.
        """
        if self._history.record(snapshot.take(self._graph, self._sim_settings, self._description)):
            self._said = None
            self._check_timer.start()
        self._pointer_message.vanish()
        self._show_commands()       # at once, as the drawing could fail
        self._scene.sync(self._graph)
        self._result_mgr.rebind(self._graph)
        self._show_model_state()

    def _on_element_dropped(self, type_name: str, scene_pos) -> None:
        """User dropped an element on the canvas: add it there."""
        self._set_what_is_typed()
        self._add_at(type_name, scene_pos)

    def _on_empty_double_clicked(self, scene_pos: QPointF) -> None:
        """User double-clicked where nothing is: ask there which element to add."""
        self._add_place = scene_pos
        self._add_box.open_at(self._canvas.viewport().mapTo(self, self._canvas.mapFromScene(scene_pos)))

    def _add_at(self, type_name: str, scene_pos: QPointF) -> None:
        """Add an element with its upper left corner at the place of the grid that is nearest."""
        place   = on_grid(scene_pos)
        element = self._create_element_of_type(type_name, (place.x(), place.y()))
        if element is not None:
            self._add_element(element)

    def _on_add_requested(self, type_name: str) -> None:
        """User clicked the button of an element: add it around the middle of the view, where there is room."""
        self._scene.end_drag()      # a card that the mouse holds goes back, and needs its place there
        element = self._create_element_of_type(type_name, (0.0, 0.0))
        if element is None:
            return
        middle  = self._canvas.mapToScene(self._canvas.viewport().rect().center())
        place   = self._scene.free_place(middle, card_size(element))
        element.position = (place.x(), place.y())
        self._add_element(element, show=True)

    def _add_element(self, element: "ElementBase", show: bool = False) -> None:  # type: ignore
        """Add a new element and select it alone. `show` moves the view if it cannot be seen."""
        editing.add(self._graph, element)
        self._after_edit()
        self._select_alone([element.id], show)

    def _select_alone(self, element_ids: list[str], show: bool) -> None:
        """Select these elements alone, such as new ones. `show` as in _add_element()."""
        cards = [self._scene.element_items[element_id] for element_id in element_ids]
        self._scene.clearSelection()
        for card in cards:
            card.setSelected(True)
        if show:
            self._canvas.bring_into_view(cards, self._behind_the_list())
        self._canvas.setFocus()     # so that Delete removes them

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
            self._on_element_edited(dlg.removed_links, old_name)

    def _on_element_edited(self, removed_links: list[str], old_name: str) -> None:
        """
        A dialog or the panel has changed an element. Tell of what went with that: links, and formulas
        that still have the old name after a rename.
        """
        self._after_edit()
        parts = []
        if removed_links:
            parts.append("\n".join((
                "These links used inputs or outputs that no longer exist:",
                *removed_links,
                "Undo brings them back.",
            )))
        # (Small and capital letters are the same in a formula)
        if old_name and self._graph.get_element_by_name(old_name) is None:
            left_alone = editing.formulas_left_alone(self._graph, old_name)
            if left_alone:
                parts.append("\n".join((
                    f"The formulas of these elements still say \"{old_name}\":",
                    *left_alone,
                    f"They cannot be read, or would have more than {MOST_CHARACTERS} "
                    "characters with the new name. Change them by hand.",
                )))
        if parts:
            self._warn("Links removed" if removed_links else "Formulas left alone", "\n\n".join(parts))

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
        self._show_commands()
        self._show_details()

    def _on_moves_finished(self, moves: dict[str, tuple[float, float]]) -> None:
        """User let go of the cards that were dragged."""
        editing.move(self._graph, moves)
        self._after_edit()

    def _on_link_dropped(self, from_id: str, to_id: str, place: QPoint) -> None:
        """User dragged from the dot of one element onto another, and let go at this place of the screen."""
        if not {from_id, to_id} <= self._graph.elements.keys():
            return
        self._set_what_is_typed()
        choices = editing.link_choices(self._graph, from_id, to_id)
        if not choices:
            self._pointer_message.show_at(place, sentences(editing.no_link_reason(self._graph, from_id, to_id)))
            return
        choice = choices[0] if len(choices) == 1 else self._ask_which_link(choices, place)
        if choice is None:
            return
        if choice.to_port:
            self._link(from_id, choice.from_port, to_id, choice.to_port)
        else:
            self._write_into_formula(to_id, choice.names)

    def _write_into_formula(self, element_id: str, names: str) -> None:
        """
        An element was dropped on an Expression that does not name it yet, and the link comes with the
        name. Alone it is a formula at once. Beside other text it is put into the box of the details
        panel, and the user completes the formula there.
        """
        typed = self._details.unset_formula(element_id)
        text  = self._graph.get_element(element_id).formula if typed is None else typed
        if not text.strip():
            try:
                removed_links = editing.set_parameters(self._graph, element_id, {"formula": names})
            except editing.EditError as exc:        # the name comes from a file that was changed by hand
                self._warn("Cannot Connect", str(exc))
            else:
                self._on_element_edited(removed_links, "")
            return
        card = self._scene.element_items[element_id]
        if self._scene.selectedItems() != [card]:       # else what is typed there would be dropped
            self._select_alone([element_id], show=False)
        if not self._act_details.isChecked():
            self._act_details.trigger()
        self._details.insert_into_formula(names)

    def _ask_which_link(self, choices: list[editing.LinkChoice], place: QPoint) -> editing.LinkChoice | None:
        """A menu with the links that a drop can mean. None if the user closes it without choosing one."""
        menu = QMenu(self)
        for choice in choices:
            menu.addAction(choice.label.replace("&", "&&")).setData(choice)     # Qt leaves a single one out
        chosen = menu.exec(place)
        menu.deleteLater()
        return chosen and chosen.data()

    def _link(self, from_id: str, from_port: str, to_id: str, to_port: str) -> None:
        """Link an output to an input, or tell why that is not possible."""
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

    def _selected_elements(self) -> list[str]:
        """The ids of the elements whose cards are selected."""
        return [element_id for element_id, card in self._scene.element_items.items() if card.isSelected()]

    def _on_copy(self) -> None:
        """Keep the selected elements in this window. The clipboard of the computer stays as it is."""
        self._copied = editing.copy(self._graph, self._selected_elements())
        self._pastes = 0
        self._show_commands()

    def _on_paste(self) -> None:
        """Add what was copied last. Each time it lies one step of the grid further from the originals."""
        away = float(GRID_SPACING * (self._pastes + 1))
        try:
            element_ids, not_kept = editing.paste(self._graph, self._copied, (away, away))
        except editing.EditError as exc:
            self._warn("Cannot Paste", str(exc))
            return
        self._pastes += 1
        self._after_edit()
        self._select_alone(element_ids, show=True)
        if not_kept:
            self._warn("Links not kept", "\n".join((
                "These links of the originals could not be kept in the copies:",
                *not_kept,
                "The formulas there read what they name instead, so their results can differ. "
                "Undo takes the copies away.",
            )))

    def _on_tidy(self) -> None:
        """Put all elements into columns, whatever is selected, and show the whole model."""
        self._scene.end_drag()      # a card that the mouse holds goes back, and needs its place there
        self._put_into_columns()
        self._after_edit()
        self._canvas.zoom_to_fit(1.0)

    def _put_into_columns(self) -> None:
        """Give the elements of the model the places of layout.tidy(), without showing them."""
        cards = {element_id: card_size(element) for element_id, element in self._graph.elements.items()}
        sizes = {element_id: (size.width(), size.height()) for element_id, size in cards.items()}
        editing.move(self._graph, layout.tidy(self._graph, sizes))

    def _get_model_name(self) -> str:
        """The name of its file, or the one that it was given in _start_model()."""
        return self._model_path.stem if self._model_path else self._name

    def _on_log_visibility_changed(self) -> None:
        """The log has a cross of its own to close it. In a minimised window it still counts as shown."""
        self._act_toggle_log.setChecked(not self._log_dock.isHidden())

    def _on_about(self) -> None:
        QMessageBox.about(
            self,
            "About HydroSim",
            "<b>HydroSim v0.1.0</b><br><br>"
            "Open-source hydrological simulation platform.<br><br>"
            "Built with PyQt6 · Python · NumPy · NetworkX",
        )

    # ── Zoom, run and log ─────────────────────────────────────────────────────

    def set_zoom_pct(self, pct: int) -> None:
        self._bottom_line.set_zoom(pct)

    def set_simulation_running(self, running: bool) -> None:
        """
        Show that a run has begun or ended, which _sim_thread already tells. Run and Stop are one
        button, and both are on while it changes: else it would lose the keyboard.
        """
        (self._act_stop if running else self._act_run).set_available(True)
        self._ribbon.set_progress(0.0 if running else None)
        self._percent_done = 0
        self._show_commands()
        self._show_run_state()

    def log(self, message: str) -> None:
        """Write a line for those who want to know more. The log stays closed if it is."""
        self._log_dock.append(message)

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
        state = self._history.current
        metadata = {**(self._metadata or {"name": path.name}), "description": snapshot.description(state)}
        try:
            ModelSerialiser.save(*snapshot.restore(state), path, metadata)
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
        self._set_what_is_typed()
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
            self._canvas.let_go()       # of a selection box, or of the view itself
        return super().event(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._to_be_fitted:
            self._to_be_fitted = False
            self._canvas.show_model()

    def closeEvent(self, event) -> None:
        self._closing = True
        try:
            closes = self._confirm_discard_changes(before="closing")
        finally:
            self._closing = False
        if not closes:
            event.ignore()
            return
        self._check_timer.stop()
        self._end_run()
        self._remove_autosave()
        # Else the scene tells that it has changed while it is deleted, when nobody can ask it any more
        self._scene.clearSelection()
        event.accept()
