"""What the run log says about the water in the stores."""
from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model import editing
from hydrosim.model.elements import Pool, Sum, WaterStore
from tests.helpers import run_settings
from tests.test_engine.test_water_balance import Tank, dam, model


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


def test_the_log_says_that_a_balance_does_not_close(qapp, monkeypatch):
    monkeypatch.setattr(Tank, "LOST", 0.5)
    lines = balance_lines(run_log(model(Tank("Tank"), filling=3), run_settings(4)))
    assert lines[1:] == ["[DEBUG]   This does not add up: 2 L are missing"]


def test_the_log_of_a_flow_that_is_no_number(qapp):
    """Two flows near the largest number there is add up to infinity."""
    graph = model(Pool("Dam"), inflow_1=1e308, inflow_2=1e308)
    assert balance_lines(run_log(graph, run_settings(2))) == [
        "[DEBUG] Water balance of 'Dam': unknown, since a flow was not a number"]


def test_the_short_log_has_no_balance(qapp):
    assert balance_lines(run_log(model(dam(), inflow_1=20), run_settings(2), debug=False)) == []
