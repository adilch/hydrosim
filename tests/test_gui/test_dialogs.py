"""The box for a number, and the run settings: what OK takes over, and what it refuses."""
from datetime import date

import pytest
from PyQt6.QtCore import Qt

from hydrosim.gui.dialogs import NumberBox
from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
from hydrosim.model.base import InterpolationType, SimulationSettings
from hydrosim.model.elements import LookupTable, TimeSeries
from hydrosim.model.graph import ModelGraph
from tests.helpers import run_graph
from tests.test_gui.conftest import WITHOUT_A_CHANGE


@pytest.fixture
def settings_dialog(qtbot):
    def make(*values):
        dialog = SimulationSettingsDialog(SimulationSettings(*values))
        qtbot.addWidget(dialog)
        dialog.show()
        return dialog
    return make


def type_into(qtbot, box, text):
    """Replace the text of a box with the keyboard."""
    box.selectAll()
    qtbot.keyClicks(box, text)


# ── Numbers ───────────────────────────────────────────────────────────────────

def test_settings_keep_the_numbers_that_were_not_changed(settings_dialog, qtbot):
    dialog = settings_dialog(1 / 3, 2e6, 1 / 24, "elapsed", None)
    assert dialog.get_settings() == SimulationSettings(1 / 3, 2e6, 1 / 24, "elapsed", None)
    type_into(qtbot, dialog._end_spin, "10")
    assert dialog.get_settings() == SimulationSettings(1 / 3, 10.0, 1 / 24, "elapsed", None)
    dialog._calendar_rb.setChecked(True)
    assert dialog.get_settings().start_time == 0.0


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
def test_keys_keep_the_settings_that_were_not_changed(settings_dialog, qtbot, key):
    for box in ("_start_spin", "_end_spin", "_dt_spin"):
        dialog = settings_dialog(1 / 3, 2e6, 1 / 24, "elapsed", None)
        WITHOUT_A_CHANGE[key](qtbot, getattr(dialog, box))
        assert dialog.isVisible() == (key not in ("Return", "Enter"))
        assert dialog.get_settings() == SimulationSettings(1 / 3, 2e6, 1 / 24, "elapsed", None)


def test_calendar_settings_keep_their_start_time(settings_dialog):
    dialog = settings_dialog(10.0, 20.0, 1.0, "calendar", date(2020, 5, 1))
    assert dialog.get_settings() == SimulationSettings(
        10.0, 20.0, 1.0, "calendar", date(2020, 5, 1))
    assert "10 timesteps" in dialog._computed_lbl.text()


@pytest.fixture
def number_box(qtbot):
    def make(number):
        box = NumberBox(number, decimals=2, lowest=0, highest=100)
        qtbot.addWidget(box)
        box.show()
        seen = []
        box.valueChanged.connect(lambda _: seen.append(box.number()))
        return box, seen
    return make


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
def test_number_box_keeps_the_number_until_it_is_changed(number_box, qtbot, key):
    for number, shown in ((0.001, 0.0), (500, 100.0), (-3.5, 0.0), (1 / 3, 0.33), (7, 7.0)):
        box, seen = number_box(number)
        box.setFocus()
        WITHOUT_A_CHANGE[key](qtbot, box)
        assert box.value() == shown and box.number() == number
        assert seen == []


@pytest.mark.parametrize("key", WITHOUT_A_CHANGE)
def test_number_box_tells_a_change_once(number_box, qtbot, key):
    box, seen = number_box(1 / 3)
    type_into(qtbot, box, "5")
    before = list(seen)
    WITHOUT_A_CHANGE[key](qtbot, box)
    assert box.number() == 5 and seen == before


def test_enter_in_a_box_that_was_emptied(number_box, qtbot):
    """The box shows again what counts."""
    box, _ = number_box(1 / 3)
    type_into(qtbot, box, "5")
    box.selectAll()
    qtbot.keyClick(box, Qt.Key.Key_Delete)
    qtbot.keyClick(box, Qt.Key.Key_Return)
    assert box.text() == "5.00" and box.number() == 5


@pytest.mark.parametrize("number, change, result", [
    (0.001, lambda box, bot: type_into(bot, box, "0"), 0.0),       # what it shows already
    (0.001, lambda box, bot: type_into(bot, box, "0.5"), 0.5),
    (500, lambda box, bot: type_into(bot, box, "100"), 100.0),
    (1 / 3, lambda box, bot: type_into(bot, box, "0.33"), 0.33),
    (1 / 3, lambda box, bot: box.stepUp(), 1.33),
    (1 / 3, lambda box, bot: [bot.keyClick(box, key) for key in (Qt.Key.Key_Up, Qt.Key.Key_Down)],
     0.33),
    (1 / 3, lambda box, bot: box.setValue(2), 2.0),
])
def test_number_box_takes_what_the_user_enters(number_box, qtbot, number, change, result):
    box, seen = number_box(number)
    change(box, qtbot)
    assert box.number() == result
    qtbot.keyClick(box, Qt.Key.Key_Return)
    assert box.number() == result
    assert seen[-1] == result   # a slot of valueChanged gets the new number


# ── Run settings ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("table", [
    lambda rows: TimeSeries("Table", data=rows, interpolation=InterpolationType.STEP),
    lambda rows: LookupTable("Table", read_with="elapsed", between="previous", points=rows),
], ids=["TimeSeries", "LookupTable"])
def test_a_run_from_a_quarter_hour(settings_dialog, qtbot, table):
    """The boxes for the start and the end take 0:15 as exactly as the rows are typed."""
    dialog = settings_dialog(0.0, 365.0, 1.0, "elapsed", None)
    for box, text in ((dialog._start_spin, "0.010417"), (dialog._end_spin, "3.010417"), (dialog._dt_spin, "0.010417")):
        type_into(qtbot, box, text)
    settings = dialog.get_settings()
    assert (settings.start_time, settings.end_time, settings.n_steps) == (0.010417, 3.010417, 288)

    graph, gauge = ModelGraph(), table([[round(n / 96, 6), n] for n in range(300)])
    graph.add_element(gauge)
    assert run_graph(graph, settings, [(gauge, "value")]) == [list(range(1, 289))]


def test_settings_without_a_step_are_refused(settings_dialog, qtbot):
    dialog = settings_dialog(0.0, 365.0, 1.0, "elapsed", None)
    assert dialog._computed_lbl.text() == "Computed: 365 timesteps"

    for box, text, count in ((dialog._end_spin, "0.001", "0"), (dialog._end_spin, "1", "1"),
                             (dialog._start_spin, "5", "0"), (dialog._end_spin, "7", "2"),
                             (dialog._dt_spin, "9", "0"), (dialog._dt_spin, "0.5", "4")):
        type_into(qtbot, box, text)
        assert dialog._computed_lbl.text() == f"Computed: {count} timesteps"
        assert dialog._ok_btn.isEnabled() == (count != "0")
        assert dialog._warn_lbl.isVisible() == (count == "0")
    assert dialog.get_settings().n_steps == 4


@pytest.mark.parametrize("start, end, dt, text", [
    (0.0, 365.0, 7.0, "52 timesteps, up to day 364"), (0.0, 11.0, 4.0, "3 timesteps, up to day 12"),
    (100.0, 465.0, 30.0, "12 timesteps, up to day 460"), (0.0, 10.0, 0.3, "33 timesteps, up to day 9.9"),
    (0.0, 0.35, 0.1, "3 timesteps, up to day 0.3"),     # and not 0.30000000000000004
    (0.0, 36.5, 0.1, "365 timesteps"), (0.0, 365.0, 1 / 24, "8,760 timesteps"),
    (0.0, 365.0, 0.04166666667, "8,760 timesteps"), (0.0, 365.0, 0.041667, "8,760 timesteps"),
    (999999.0, 1000000.0, 0.33334, "3 timesteps"),      # up to day 1000000.00002
    (0.0, 5.0, 30.0, "0 timesteps"),
    (0.2083, 3.2083, 0.25, "12 timesteps"), (0.0, 0.7083, 1 / 24, "17 timesteps"),      # rounded, as typed
    (0.2083, 3.5, 0.25, "13 timesteps, up to day 3.458333333"),
])
def test_settings_say_up_to_when_the_run_goes(settings_dialog, start, end, dt, text):
    """If that is not the end time."""
    assert settings_dialog(start, end, dt, "elapsed", None)._computed_lbl.text() == f"Computed: {text}"


@pytest.mark.parametrize("typed, dt, count", [
    ("0.0416666667", 1 / 24, "87,600"), ("0.041667", 1 / 24, "87,600"), ("0.333333333", 1 / 3, "10,950"),
    ("0.0006944", 1 / 1440, "5,256,000"), ("0.1428571", 1 / 7, "25,550"),
    ("0.285714", 0.285714, "12,775 timesteps, up to day 3649.99635"),
])
def test_a_typed_time_step_is_the_exact_one(settings_dialog, qtbot, typed, dt, count):
    """The box takes no more than six decimals, and cuts off the others."""
    dialog = settings_dialog(0.0, 3650.0, 1.0, "elapsed", None)
    type_into(qtbot, dialog._dt_spin, typed)
    assert dialog.get_settings().dt == dt
    assert dialog._computed_lbl.text() == f"Computed: {count}{'' if 'day' in count else ' timesteps'}"


def test_a_rounded_start_stays_as_it_was_typed(settings_dialog, qtbot):
    dialog = settings_dialog(0.0, 3650.0, 1.0, "elapsed", None)
    type_into(qtbot, dialog._start_spin, "0.2083")
    type_into(qtbot, dialog._end_spin, "3.2083")
    settings = dialog.get_settings()
    assert (settings.start_time, settings.end_time, settings.n_steps) == (0.2083, 3.2083, 3)
    assert settings_dialog(0.2083, 3.2083, 1.0, "elapsed", None)._start_spin.number() == 0.2083


def test_settings_say_up_to_when_a_run_with_dates_goes(settings_dialog, qtbot):
    """In days, like the end time."""
    dialog = settings_dialog(0.0, 365.0, 1.0, "calendar", date(2023, 1, 1))
    assert dialog._computed_lbl.text() == "Computed: 365 timesteps"
    type_into(qtbot, dialog._dt_spin, "7")
    assert dialog._computed_lbl.text() == "Computed: 52 timesteps, up to day 364"


def test_settings_count_follows_the_time_mode(settings_dialog):
    """A calendar run starts at 0, whatever the start time is."""
    dialog = settings_dialog(300.0, 365.0, 1.0, "elapsed", None)
    dialog._calendar_rb.setChecked(True)
    assert dialog._computed_lbl.text() == "Computed: 365 timesteps"
