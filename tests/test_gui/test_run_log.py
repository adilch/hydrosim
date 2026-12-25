"""What the run log says about the water in the stores."""
import pytest

from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model import editing
from hydrosim.model.elements import Expression, Pool, Reservoir, Sum, WaterStore
from tests.helpers import run_settings
from tests.test_engine.test_water_balance import EQUAL_STEPS, EVERY_STORE, Tank, dam, make_store, model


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
