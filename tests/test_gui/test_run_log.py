"""What the run log says about the water in the stores."""
import pytest

from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import (
    Constant, Expression, Pool, Reservoir, Sum, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import run_settings
from tests.test_engine.test_water_balance import EQUAL_STEPS, EVERY_STORE, Tank, dam, make_store, model
from tests.test_gui.conftest import in_dialog, listed
from tests.test_gui.test_many_runs import log
from tests.test_gui.test_undo import run as run_the_model


def run_log(graph, settings, debug=True):
    thread, lines = SimulationThread(graph, settings, debug_mode=debug), []
    thread.log_msg.connect(lines.append)
    thread.run()
    return lines


def balance_lines(lines):
    return [line for line in lines if any(word in line for word in ("Water balance", "Overflow", "add up"))]


def test_the_log_reports_every_store(qapp):
    graph = model(dam(), inflow_1=20, inflow_2=200)
    lake, tank, total = WaterStore("Lake", initial_storage=5), Tank("Tank"), Sum("Total")
    for element in (lake, tank, total):
        editing.add(graph, element)
    source = graph.get_element_by_name("to_inflow_1")
    for target, port in ((lake, "outflow"), (tank, "filling"), (total, "in_1")):
        editing.link(graph, source.id, "value", target.id, port)
    assert balance_lines(run_log(graph, run_settings(2, 0.5))) == [
        "[DEBUG] Water balance of 'Lake' in m3: 5.000 at the start, -20.000 outflow, +0.000 overflow, "
        "+15.000 deficit, 0.000 at the end",
        "[DEBUG] Water balance of 'Tank' in L: 5.000 at the start, +20.000 filling, -2.000 leak, 23.000 at the end",
        "[DEBUG] Water balance of 'Dam' in ML: 50.000 at the start, +20.000 inflow_1, +200.000 inflow_2, "
        "-40.000 Town, -50.000 Farm, +0.000 River, -120.000 overflow, 60.000 at the end",
        "[DEBUG]   Overflow in 2 of 2 steps (100.0%)",
    ]


def test_the_log_reports_a_reservoir(qapp):
    lake = Reservoir("Lake", initial_volume=50, max_volume=60, volume_units="ML", flow_units="ML/day")
    assert balance_lines(run_log(model(lake, inflow=20, outflow=5), run_settings(2))) == [
        "[DEBUG] Water balance of 'Lake' in ML: 50.000 at the start, +40.000 inflow, -10.000 outflow, "
        "-20.000 overflow, +0.000 deficit, 60.000 at the end",
        "[DEBUG]   Overflow in 2 of 2 steps (100.0%)",
    ]


def test_the_log_counts_many_steps(qapp):
    lines = balance_lines(run_log(model(WaterStore("Lake", upper_bound=1), inflow=2), run_settings(1500)))
    assert lines[1] == "[DEBUG]   Overflow in 1,500 of 1,500 steps (100.0%)"


def test_the_log_counts_no_overflow_of_rounding_size(qapp):
    """0.1 + 0.2 is a hair more than 0.3."""
    for lake in (WaterStore("Lake", 0.1, upper_bound=0.3), Reservoir("Lake", 0.1, max_volume=0.3)):
        lines = balance_lines(run_log(model(lake, inflow=0.2), run_settings(1)))
        assert len(lines) == 1 and "0.000 overflow" in lines[0]


@EVERY_STORE
@EQUAL_STEPS
@pytest.mark.parametrize("limit, half", [(100, 50), (0.3, 0.15), (1234.5, 617.25), (7.7, 0.77), (0.1, 0.09)])
def test_the_log_of_a_store_that_starts_half_full(qapp, kind, steps, limit, half):
    """Filled or emptied in equal steps, and just full or empty after the last one."""
    store, inflow, *_ = make_store(kind, half, 0, limit)
    (line,) = balance_lines(run_log(model(store, **{inflow: (limit - half) / steps}), run_settings(steps)))
    assert " +0.000 overflow, " in line and line.endswith(f" {limit:.3f} at the end")
    assert "-0.000" not in line

    store, inflow, asked, *_ = make_store(kind, half, 0, limit)
    (line,) = balance_lines(run_log(model(store, **{asked: half / steps}), run_settings(steps)))
    assert line.endswith(" 0.000 at the end") and "-0.000" not in line


@EVERY_STORE
def test_the_log_of_a_store_that_rests_after_a_large_flow(qapp, kind):
    """It is just full after the first step, and nothing happens after that."""
    store, inflow, asked, *_ = make_store(kind, 3.9, 0, 6.1)
    graph = model(store, **{inflow: [7805.6, 0.0, 0.0], asked: [7803.4, 0.0, 0.0]})
    (line,) = balance_lines(run_log(graph, run_settings(3)))
    assert " +0.000 overflow, " in line and line.endswith(" 6.100 at the end")


@pytest.mark.parametrize("kind", [WaterStore, Reservoir])
def test_the_log_of_a_step_shows_what_the_store_shows(qapp, kind):
    """And not the hair beyond a limit that it keeps."""
    for tenths in range(1, 40):
        store, _, asked, *_ = make_store(kind, tenths / 10, 0, None)
        lines = run_log(model(store, **{asked: tenths / 10 / 24}), run_settings(24))
        stock = [line for line in lines if "[STOCK]" in line]
        assert stock and not any("= -" in line for line in stock)


def test_the_log_of_a_small_loss_has_no_minus_zero(qapp):
    """Real water, but less than the log shows: from a Pool, and below its lower limit."""
    dam = Pool("Dam", outlets=[["Town", 1, 1e-5]])
    (line,) = balance_lines(run_log(model(dam, inflow_1=[1e-5, -1e-5]), run_settings(2)))
    assert line == ("[DEBUG] Water balance of 'Dam' in m3: 0.000 at the start, +0.000 inflow_1, +0.000 Town, "
                    "+0.000 overflow, 0.000 at the end")


def test_the_log_says_that_a_balance_does_not_close(qapp, monkeypatch):
    monkeypatch.setattr(Tank, "LOST", 0.5)
    lines = balance_lines(run_log(model(Tank("Tank"), filling=3), run_settings(4)))
    assert lines[1:] == ["[DEBUG]   This does not add up: 2 L are missing"]


def test_the_log_of_a_flow_that_is_no_number(qapp):
    """Two flows near the largest number there is add up to infinity."""
    graph = model(Pool("Dam"), inflow_1=1e308, inflow_2=1e308)
    assert balance_lines(run_log(graph, run_settings(2))) == [
        "[DEBUG] Water balance of 'Dam': unknown, since a flow was not a number"]


def test_the_log_of_a_store_without_a_balance(qapp, monkeypatch):
    monkeypatch.setattr(WaterStore, "balance_ports", lambda self: None)
    lines = run_log(model(WaterStore("Lake", 5), inflow=3), run_settings(4))
    assert balance_lines(lines) == [] and not any("[STOCK]" in line for line in lines)
    assert any("Lake" in line and "storage=8" in line for line in lines)


@pytest.mark.parametrize("dt, shown", [(1, "1 day"), (0.5, "0.5 days"), (0.041666, "0.041667 days")])
def test_the_log_says_how_long_a_step_is(qapp, dt, shown):
    lines = run_log(model(dam()), run_settings(3, dt))
    assert lines[0].endswith(f"elements, 3 steps  (Δt = {shown})")
    assert any(line.endswith(f"  Δt = {shown}  (3 steps)") for line in lines)


def test_the_short_log_has_no_balance(qapp):
    assert balance_lines(run_log(model(dam(), inflow_1=20), run_settings(2), debug=False)) == []


@pytest.mark.parametrize("debug", [True, False])
def test_the_log_names_a_division_by_0(qapp, debug):
    graph = model(WaterStore("Lake", 5), inflow=3)
    editing.add(graph, Expression("Depth", "Lake.storage / (Lake.storage - 11)"))
    lines = run_log(graph, run_settings(4), debug=debug)
    said  = "  ⚠  Expression 'Depth': a division by 0 in 1 of 4 steps. The whole formula was taken as 0 there."
    assert lines.count(said) == 1 and sum("division" in line for line in lines) == 1


@pytest.mark.parametrize("debug", [True, False])
def test_the_log_names_an_overflow_without_a_warning_sign(qapp, debug):
    """It is no mistake. What went wrong is said before it."""
    graph = model(WaterStore("Lake", 5, upper_bound=9), inflow=3)
    editing.add(graph, Expression("Depth", "Lake.storage / (Lake.storage - 8)"))
    lines = run_log(graph, run_settings(4), debug=debug)
    said  = lines.index("  'Lake' overflowed in 3 of 4 steps")
    assert lines[said - 1].startswith("  ⚠  Expression 'Depth': a division by 0 in 1 of 4 steps.")
    assert lines[said + 1].startswith("Simulation complete: 4 steps in ")


# ── What the log says before a run ────────────────────────────────────────────

def with_a_chart(graph, output):
    chart = TimeHistoryResult("Chart")
    editing.add(graph, chart)
    name, port = output.split(".")
    editing.link(graph, graph.get_element_by_name(name).id, port, chart.id, "series_1")
    return graph


def test_the_log_of_a_run_without_trouble_says_no_more_than_this(qapp):
    graph = with_a_chart(model(WaterStore("Lake", 5), inflow=3), "Lake.storage")
    *lines, end = run_log(graph, run_settings(4), debug=False)
    assert lines == ["Starting simulation: 3 elements, 4 steps  (Δt = 1 day)", "Execution order: to_inflow  ►  Chart  ►  Lake"]
    assert end.startswith("Simulation complete: 4 steps in ")


def test_the_log_names_what_is_left_out_and_what_there_is_to_look_at(qapp):
    """In plain words: no codes, no class names, and nothing about descriptions."""
    flow, lake, graph = Constant("Flow", 3, units="m3/day"), WaterStore("Lake", 5, units="ML"), ModelGraph()
    for element in (flow, lake):
        editing.add(graph, element)
    editing.link(graph, flow.id, "value", lake.id, "inflow")
    for spare in (TimeSeries("Rain"), WaterStore("Tank"), Constant("LAKE", 1)):
        graph.add_element(spare)
    lines = run_log(graph, run_settings(4), debug=False)
    assert lines[1:-1] == [
        "Execution order: Flow  ►  Lake",
        "Unused elements (3):",
        "  Time Series 'Rain' is not linked and is left out. It also needs attention: Time series must have at least one row. "
        "Link it, or delete it if it is not needed.",
        "  Water Store 'Tank' is not linked and is left out. Link it, or delete it if it is not needed.",
        "  Constant 'LAKE' is not linked and is left out. Link it, or delete it if it is not needed.",
        "Warnings (3):",
        "  ⚠  Units do not match: 'Flow.value' is in m3/day, and 'Lake.inflow' is in ML/day. "
        "Check the numbers and the units, as nothing is converted.",
        "  ⚠  No output is linked to a Time History, so there will be nothing to show. "
        "Link the outputs that you want to see to one.",
        "  ⚠  2 elements have the name 'Lake'. Give each a name of its own, so that formulas and results can tell them apart."]


def test_missing_descriptions_are_for_the_debug_log(qapp):
    graph = with_a_chart(model(WaterStore("Lake", 5, description="Behind the weir"), inflow=3), "Lake.storage")
    lines = run_log(graph, run_settings(4))
    assert [line for line in lines if "description" in line] == [
        f"[DEBUG] '{name}' has no description. Write what it stands for, for others who read the model."
        for name in ("to_inflow", "Chart")]
    assert not any(line.startswith("Warnings") for line in lines)


def test_the_log_tells_what_went_wrong_in_a_single_run(qapp, monkeypatch):
    monkeypatch.setattr(Tank, "LOST", 0.5)
    graph = model(Tank("Tank"), filling=3)
    editing.add(graph, Expression("Root", "sqrt(Tank.content - 1000)"))
    lines = run_log(graph, run_settings(4), debug=False)
    said = [line for line in lines if "Root" in line or "balance" in line][1:]      # after the order
    assert len(said) == 2 and all(line.startswith("  ⚠  ") for line in said)
    assert said[0].startswith("  ⚠  Expression 'Root' could not be worked out in 4 of 4 steps, and was 0 there: ")
    assert said[1] == "  ⚠  The water balance of 'Tank' does not close: 2 L are missing"


# ── In the window ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("label, said, count", [
    ("Every step  (verbose)", "every step,  1 step interval", 40), ("Every 5%  (detailed)", "every 5% of steps,  2 step interval", 21),
    ("Every 10%  (summary)", "every 10% of steps,  4 step interval", 11), ("Every 25%  (sparse)", "every 25% of steps,  10 step interval", 5)])
def test_the_debug_log_shows_as_many_steps_as_the_menu_says(window, qtbot, label, said, count):
    """The last step is always one of them."""
    window._start_model(with_a_chart(model(WaterStore("Lake", 5), inflow=3), "Lake.storage"), run_settings(40), saved=True)
    window._act_debug.setChecked(True)
    next(action for action in window._verb_actions.values() if action.text() == label).trigger()
    run_the_model(window, qtbot)
    lines = log(window)
    assert f"[DEBUG] Run started — debug mode ON (snapshots {said})" in lines
    assert sum("── Step " in line for line in lines) == count


def test_the_debug_log_names_errors_without_codes(window, qtbot):
    graph = with_a_chart(model(WaterStore("Lake", 5), inflow=3), "Lake.storage")
    graph.get_element_by_name("Lake").upper_bound = 1.0
    window._start_model(graph, run_settings(4), saved=True)
    window._act_debug.setChecked(True)
    window._act_run.trigger()
    (error,) = [line for line in log(window) if "✗" in line]
    assert error.startswith("  ✗  'Lake': Initial storage (5")


@pytest.mark.parametrize("end", [1e300, 60_000_000.0])
def test_a_run_with_far_too_many_steps(window, boxes, home, end, monkeypatch):
    """Opening the file, the settings and the check make nothing of the steps."""
    def refuse(_):
        raise AssertionError("steps were made")

    monkeypatch.setattr(SimulationSettings, "timesteps", property(refuse))
    path = home / "long.hydrosim"
    graph = with_a_chart(model(WaterStore("Lake", 5), inflow=3), "Lake.storage")
    ModelSerialiser.save(graph, SimulationSettings(0.0, end, 1.0, "elapsed", None), path)
    window._load_file(path)
    width = window.width()
    widths = []
    in_dialog(window._act_sim_settings.trigger, lambda dialog: (widths.append(dialog.sizeHint().width()), dialog.reject()))
    assert widths[0] < 800
    window._act_run.trigger()
    assert listed(window)[0] == ("error", (
        "The run settings give too many steps. With 1 charted output at most 50,000,000 are possible. "
        "Enter an earlier end time or a longer timestep."))
    assert boxes.shown == []
    assert window.width() == width and window.minimumSizeHint().width() < 2000    # and not 7,700
