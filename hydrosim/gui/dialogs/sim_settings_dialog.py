"""Simulation Settings dialog."""
from __future__ import annotations

from datetime import date

from PyQt6.QtWidgets import (
    QDateEdit, QDialog, QDialogButtonBox,
    QHBoxLayout, QLabel, QRadioButton,
    QVBoxLayout,
)

from hydrosim.gui.dialogs import NumberBox
from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import PANEL_BG, TEXT_SECONDARY, WARN_AMBER
from hydrosim.model.base import HIGHEST_SEED, MOST_RUNS, SimulationSettings
from hydrosim.model.fields import count_text, number_text


class SimulationSettingsDialog(QDialog):
    """
    Dialog for start time, end time, timestep, time mode, number of runs, and random seed.
    Computes n_steps live; warns if > 100 000 steps, and refuses a run without any.
    """

    def __init__(self, settings: SimulationSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Simulation Settings")
        self.setModal(True)
        self.setMinimumWidth(380)
        self.setStyleSheet(f"QDialog {{ background: {PANEL_BG}; }}")
        self._settings = settings
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 14)
        root.setSpacing(14)

        # Time Mode
        root.addWidget(self._label("Time Mode"))
        mode_row = QHBoxLayout()
        self._elapsed_rb  = QRadioButton("Elapsed Days")
        self._calendar_rb = QRadioButton("Calendar")
        if self._settings.time_mode == "elapsed":
            self._elapsed_rb.setChecked(True)
        else:
            self._calendar_rb.setChecked(True)
        mode_row.addWidget(self._elapsed_rb)
        mode_row.addWidget(self._calendar_rb)
        mode_row.addStretch()
        root.addLayout(mode_row)

        # Start Date (calendar mode only)
        self._start_date_lbl = self._label("Start Date")
        root.addWidget(self._start_date_lbl)
        self._start_date_edit = QDateEdit()
        self._start_date_edit.setCalendarPopup(True)
        self._start_date_edit.setFont(theme.font(16))
        if self._settings.start_date:
            from PyQt6.QtCore import QDate
            self._start_date_edit.setDate(
                QDate(self._settings.start_date.year,
                      self._settings.start_date.month,
                      self._settings.start_date.day)
            )
        else:
            from PyQt6.QtCore import QDate
            self._start_date_edit.setDate(QDate(2020, 1, 1))
        root.addWidget(self._start_date_edit)

        # Time / End Time row
        te_row = QHBoxLayout(); te_row.setSpacing(14)

        start_col = QVBoxLayout()
        start_col.addWidget(self._label("Start Time (days)"))
        self._start_spin = self._make_spin(self._settings.start_time, 0, 1e6)
        start_col.addWidget(self._start_spin)
        te_row.addLayout(start_col)

        end_col = QVBoxLayout()
        end_col.addWidget(self._label("End Time (days)"))
        self._end_spin = self._make_spin(self._settings.end_time, 0.001, 1e6)
        end_col.addWidget(self._end_spin)
        te_row.addLayout(end_col)
        root.addLayout(te_row)

        # Timestep
        root.addWidget(self._label("Timestep (days)"))
        self._dt_spin = self._make_spin(self._settings.dt, 1e-6, 365)
        root.addWidget(self._dt_spin)

        # Computed info
        self._computed_lbl = QLabel()
        self._computed_lbl.setFont(theme.font(15))
        self._computed_lbl.setStyleSheet(f"color: {TEXT_SECONDARY};")
        self._computed_lbl.setWordWrap(True)
        root.addWidget(self._computed_lbl)

        self._warn_lbl = QLabel()
        self._warn_lbl.setFont(theme.font(15))
        self._warn_lbl.setStyleSheet(f"color: {WARN_AMBER};")
        self._warn_lbl.setWordWrap(True)
        self._warn_lbl.setVisible(False)
        root.addWidget(self._warn_lbl)

        # Several runs
        several_row = QHBoxLayout(); several_row.setSpacing(14)
        self._runs_box = self._make_spin(self._settings.runs, 1, MOST_RUNS, decimals=0)
        self._seed_box = self._make_spin(self._settings.seed, 0, HIGHEST_SEED, decimals=0)
        for title, box, help_text in (
            ("Number of runs", self._runs_box, "More runs give a smoother range, but take longer."),
            ("Random seed", self._seed_box, "The same seed gives the same numbers, another one gives others."),
        ):
            column = QVBoxLayout()
            column.addWidget(self._label(title))
            column.addWidget(box)
            column.addWidget(self._help(help_text))
            column.addStretch()
            several_row.addLayout(column, 1)
        root.addLayout(several_row)
        root.addWidget(self._help("Only used when the model has a Random Value or Rain Generator."))

        # Buttons
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel |
            QDialogButtonBox.StandardButton.Ok
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        self._ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
        root.addWidget(btns)

        # Wiring
        self._elapsed_rb.toggled.connect(self._on_mode_change)
        self._calendar_rb.toggled.connect(self._on_mode_change)
        self._start_spin.valueChanged.connect(self._update_computed)
        self._end_spin.valueChanged.connect(self._update_computed)
        self._dt_spin.valueChanged.connect(self._update_computed)
        self._on_mode_change()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._make_room()

    def _make_room(self) -> None:
        """Not lower than all notes need at this width. Qt leaves that out for those that stand side by side."""
        self.setMinimumHeight(self.layout().totalHeightForWidth(self.width()))

    def _on_mode_change(self) -> None:
        calendar = self._calendar_rb.isChecked()
        self._start_date_lbl.setVisible(calendar)
        self._start_date_edit.setVisible(calendar)
        self._start_spin.setEnabled(not calendar)
        self._update_computed()   # a calendar run starts at 0

    def _update_computed(self) -> None:
        settings = self.get_settings()
        n = max(0, settings.n_steps)
        text = f"Computed: {count_text(n)} timesteps"
        last_day = number_text(settings.runs_to)
        if n and last_day != number_text(settings.exact_end):
            text += f", up to day {last_day}"
        self._computed_lbl.setText(text)
        self._ok_btn.setEnabled(n > 0)
        warning = ""
        if n == 0:
            warning = ("A run needs at least 1 timestep. "
                       "Enter a later end time or a smaller timestep.")
        elif n > 100_000:
            warning = f"⚠ {count_text(n)} timesteps may be slow. Consider a larger Δt."
        self._warn_lbl.setText(warning)
        self._warn_lbl.setVisible(bool(warning))
        self._make_room()

    @staticmethod
    def _label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(theme.font(15))
        lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-weight: 600;")
        return lbl

    @staticmethod
    def _help(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(theme.font(15))
        lbl.setStyleSheet(f"color: {TEXT_SECONDARY};")
        lbl.setWordWrap(True)
        return lbl

    @staticmethod
    def _make_spin(value: float, lo: float, hi: float, decimals: int = 6) -> NumberBox:
        # A time needs six, such as 0.010417 for a quarter hour: see the guide, "Times and dates"
        return NumberBox(value, decimals, lo, hi)

    def get_settings(self) -> SimulationSettings:
        """Return a new SimulationSettings from dialog values."""
        time_mode  = "elapsed" if self._elapsed_rb.isChecked() else "calendar"
        start_date = None
        if time_mode == "calendar":
            qd = self._start_date_edit.date()
            start_date = date(qd.year(), qd.month(), qd.day())
            # One in the file is kept, because the box cannot be changed here
            was_calendar = self._settings.time_mode == "calendar"
            start_time = self._settings.start_time if was_calendar else 0.0
        else:
            start_time = self._start_spin.number()

        return SimulationSettings(
            start_time=start_time,
            end_time=self._end_spin.number(),
            dt=self._dt_spin.number(),
            time_mode=time_mode,
            start_date=start_date,
            runs=int(self._runs_box.number()),
            seed=int(self._seed_box.number()),
        )
