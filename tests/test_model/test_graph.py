"""Tests for ModelGraph (Phase 3) — includes Phase 1 data-structure tests."""
import math
from fractions import Fraction

import numpy as np
import pytest

from hydrosim.model.base import (
    Connection,
    SimState,
    SimulationSettings,
    Port,
    PortType,
    ValidationError,
    CircularDependencyError,
    ERR_INVALID_PARAMETER,
    exact_time,
)
from hydrosim.model.graph import ModelGraph
from hydrosim.model.elements.constant    import Constant
from hydrosim.model.elements.timeseries  import TimeSeries
from hydrosim.model.elements.waterstore  import WaterStore
from hydrosim.model.elements.expression  import Expression
from hydrosim.model.elements.timehistory import TimeHistoryResult
from tests.test_elements.test_field_element import Dam


# ── Helpers ───────────────────────────────────────────────────────────────────

def _conn(from_el, from_port, to_el, to_port):
    return Connection("", from_el.id, from_port, to_el.id, to_port)


def _simple_graph():
    """Constant → WaterStore → TimeHistoryResult"""
    g  = ModelGraph()
    c  = Constant(name="Rain", value=5.0)
    ws = WaterStore(name="Store", initial_storage=80, upper_bound=150)
    th = TimeHistoryResult(name="Plot")
    for el in [c, ws, th]:
        g.add_element(el)
    g.add_connection(_conn(c,  "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))
    return g, c, ws, th


# ── Phase 1 data-structure tests (kept here) ─────────────────────────────────

def test_simulation_settings_n_steps():
    s = SimulationSettings(0, 365, 1.0, "elapsed", None)
    assert s.n_steps == 365
    assert len(s.timesteps) == 365


@pytest.mark.parametrize("start, end, dt", [
    (0, 365, 1), (0, 36.5, 0.1), (0, 3650, 0.1), (0, 60, 0.25), (0, 1, 1 / 24), (0, 365, 1 / 24),
    (100, 465, 1), (10, 46.5, 0.1), (7.3, 372.3, 1 / 24), (1e6 - 36.5, 1e6, 0.1),
    (0, 0.3, 0.1), (0, 9.2, 0.01), (5.5, 30, 0.7),      # start + i * dt has other last digits
])
def test_the_times_of_a_whole_number_of_steps(start, end, dt):
    """To the last bit as they always were: a hair can be the difference between two points of data."""
    settings = SimulationSettings(start, end, dt, "elapsed", None)
    before   = np.linspace(start, end, round((end - start) / dt), endpoint=False)
    assert settings.timesteps.dtype == float and settings.timesteps.tobytes() == before.tobytes()
    assert settings.timesteps == pytest.approx([start + i * dt for i in range(len(before))], rel=0, abs=1e-9)
    assert settings.runs_to == end


@pytest.mark.parametrize("start, end, dt, count, runs_to", [
    (0, 365, 7, 52, 364), (0, 365, 30, 12, 360), (0, 11, 4, 3, 12), (100, 465, 30, 12, 460),
    (0, 10, 0.3, 33, 9.9), (0, 11, 0.5001, 22, 11.0022), (0, 365, 0.285714, 1278, 365.142492),
])
def test_steps_are_one_time_step_apart(start, end, dt, count, runs_to):
    """Also if the end time is no whole number of steps away. The run then ends before or after it."""
    settings = SimulationSettings(start, end, dt, "elapsed", None)
    assert settings.timesteps == pytest.approx([start + i * dt for i in range(count)], rel=0, abs=1e-9)
    assert settings.n_steps == count and settings.runs_to == pytest.approx(runs_to, rel=0, abs=1e-9)


@pytest.mark.parametrize("typed, minutes", [
    (0.041666, 60), (0.041667, 60), (0.04166666667, 60), (0.333333, 480), (0.083333, 120),
    (0.020833, 30), (0.166667, 240), (0.666667, 960), (0.010417, 15), (0.208333, 300), (0.000694, 1),
    (0.999999, 1440), (1.000001, 1440), (1.999999, 2880), (2.000001, 2880),
    (0.3333, 480), (0.33333, 480), (0.0417, 60), (0.04167, 60), (0.0833, 120), (0.0208, 30), (1.0417, 1500),
])
def test_a_rounded_time_step_is_a_whole_number_of_minutes(typed, minutes):
    """The box takes six decimals, and none of them say 1/24. Many people type only four."""
    settings = SimulationSettings(0.0, 3650.0, typed, "elapsed", None)
    assert settings.dt == minutes / 1440
    assert settings.n_steps == round(3650 * 1440 / minutes)     # 87,600 hours, and not 87,601
    assert SimulationSettings(0.0, 3650.0, settings.dt, "elapsed", None) == settings


def test_a_rounded_part_of_a_day_is_that_part():
    for n in range(1, 25):
        for typed in (round(1 / n, 4), round(1 / n, 5), round(1 / n, 6), math.floor(1e6 / n) / 1e6, 1 / n):
            settings = SimulationSettings(0.0, 365.0, typed, "elapsed", None)
            assert (settings.dt, settings.n_steps, settings.runs_to) == (1 / n, 365 * n, 365), (n, typed)


def test_every_other_time_step_is_kept():
    """No number with up to three decimals is as near to half an hour or a part of a day, unless it is one."""
    typed = [n / 10 ** places for places in range(4) for n in range(1, 30 * 10 ** places + 1)]
    typed += [365, 0.0125, 0.0416, 0.0418, 1 / 25, 0.034483, 0.285714, 0.2857, 0.000347, 0.00004, 1e-6,
              1e-320, 1e300, 1e308, float("inf")]
    assert [SimulationSettings(0.0, 1.0, dt, "elapsed", None).dt for dt in typed] == typed


def test_time_steps_with_four_decimals():
    """Only what half an hour or a part of a day is rounded to stands for that."""
    exact  = {Fraction(n, 48) for n in range(1, 30 * 48 + 1)} | {Fraction(1, n) for n in range(1, 25)}
    stands = {round(float(time), 4): float(time) for time in exact}
    for typed in (n / 10_000 for n in range(1, 300_001)):
        assert exact_time(typed) == stands.get(typed, typed), typed


@pytest.mark.parametrize("typed, exact", [
    (5.208333, Fraction(125, 24)), (5.2083, Fraction(125, 24)), (365.0417, 365 + Fraction(1, 24)),
    (-0.208333, Fraction(-5, 24)), (-0.1429, Fraction(-1, 7)), (0, 0), (2.37, Fraction(237, 100)),
    (-2.37, Fraction(-237, 100)), (10 ** 306, 10 ** 306),
])
def test_other_times_are_taken_for_exact_ones_too(typed, exact):
    """Such as the first day of a Schedule, which can be 0 or before the start."""
    assert float(exact_time(typed)) == float(exact)


@pytest.mark.parametrize("start, end, dt, count, first, runs_to", [
    (0.2083, 3.2083, 0.25, 12, 5 / 24, 77 / 24), (0.6667, 365.6667, 1, 365, 2 / 3, 365 + 2 / 3),
    (10.7083, 20, 1, 9, 257 / 24, 257 / 24 + 9), (0, 0.7083, 1 / 24, 17, 0, 17 / 24),
    (0.1429, 1, 1 / 7, 6, 1 / 7, 1), (0.3333, 0.6667, 0.0001, 3333, 1 / 3, 1 / 3 + 0.3333), (100.25, 101.25, 0.25, 4, 100.25, 101.25), (2.37, 5.37, 1, 3, 2.37, 5.37),
])
def test_the_start_and_the_end_of_a_run_are_exact(start, end, dt, count, first, runs_to):
    """The numbers that were typed stay, for the dialog and the file."""
    settings = SimulationSettings(start, end, dt, "elapsed", None)
    assert (settings.n_steps, settings.timesteps[0]) == (count, first)
    assert settings.runs_to == pytest.approx(runs_to, rel=0, abs=1e-12)
    assert (settings.start_time, settings.end_time) == (start, end)


def test_connection_auto_id():
    c = Connection("", "a", "value", "b", "inflow")
    assert len(c.id) == 36


def test_simstate_get_missing():
    st = SimState(t=0, dt=1, step=0, values={}, storage={})
    assert st.get("nope", "x") == 0.0


def test_simstate_set_get():
    st = SimState(t=0, dt=1, step=0, values={}, storage={})
    st.set("el", "storage", 42.5)
    assert st.get("el", "storage") == pytest.approx(42.5)


# ── Element CRUD ──────────────────────────────────────────────────────────────

def test_add_and_get_element():
    g = ModelGraph()
    c = Constant(name="C", value=1.0)
    g.add_element(c)
    assert g.get_element(c.id) is c
    assert g.element_count == 1


def test_add_duplicate_id_raises():
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)
    g.add_element(c)
    with pytest.raises(ValueError, match="already exists"):
        g.add_element(c)


def test_remove_element():
    g = ModelGraph()
    c = Constant(name="C", value=1.0)
    g.add_element(c)
    g.remove_element(c.id)
    assert g.element_count == 0


def test_remove_nonexistent_element_raises():
    g = ModelGraph()
    with pytest.raises(KeyError):
        g.remove_element("nonexistent-id")


def test_remove_element_removes_its_connections():
    g, c, ws, th = _simple_graph()
    assert len(g.connections) == 2
    # Removing c deletes only the c→ws connection; ws→th remains
    g.remove_element(c.id)
    assert len(g.connections) == 1
    remaining = list(g.connections.values())[0]
    assert remaining.from_element_id == ws.id


def test_get_element_by_name_case_insensitive():
    g = ModelGraph()
    c = Constant(name="DailyRainfall", value=5.0)
    g.add_element(c)
    assert g.get_element_by_name("dailyrainfall") is c
    assert g.get_element_by_name("DAILYRAINFALL") is c


def test_get_element_by_name_not_found():
    g = ModelGraph()
    assert g.get_element_by_name("nope") is None


def test_elements_property_returns_copy():
    g = ModelGraph()
    c = Constant(name="C", value=1.0)
    g.add_element(c)
    copy = g.elements
    copy["fake"] = None
    assert "fake" not in g.elements  # original unaffected


# ── Connection validation ─────────────────────────────────────────────────────

def test_add_valid_connection():
    g, c, ws, th = _simple_graph()
    assert len(g.connections) == 2


def test_connect_nonexistent_source_raises():
    g  = ModelGraph()
    ws = WaterStore(name="WS")
    g.add_element(ws)
    conn = Connection("", "nonexistent", "value", ws.id, "inflow")
    with pytest.raises(ValueError, match="Source element"):
        g.add_connection(conn)


def test_connect_nonexistent_dest_raises():
    g = ModelGraph()
    c = Constant(name="C", value=1.0)
    g.add_element(c)
    conn = Connection("", c.id, "value", "nonexistent", "inflow")
    with pytest.raises(ValueError, match="Destination element"):
        g.add_connection(conn)


def test_connect_wrong_output_port_raises():
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)
    ws = WaterStore(name="WS")
    g.add_element(c); g.add_element(ws)
    conn = Connection("", c.id, "nonexistent_port", ws.id, "inflow")
    with pytest.raises(ValueError, match="no output port"):
        g.add_connection(conn)


def test_connect_wrong_input_port_raises():
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)
    ws = WaterStore(name="WS")
    g.add_element(c); g.add_element(ws)
    conn = Connection("", c.id, "value", ws.id, "nonexistent_port")
    with pytest.raises(ValueError, match="no input port"):
        g.add_connection(conn)


def test_connect_self_loop_raises():
    g  = ModelGraph()
    ws = WaterStore(name="WS")
    g.add_element(ws)
    conn = Connection("", ws.id, "storage", ws.id, "inflow")
    with pytest.raises(ValueError, match="itself"):
        g.add_connection(conn)


def test_input_port_accepts_only_one_connection():
    g  = ModelGraph()
    c1 = Constant(name="C1", value=1.0)
    c2 = Constant(name="C2", value=2.0)
    ws = WaterStore(name="WS")
    g.add_element(c1); g.add_element(c2); g.add_element(ws)
    g.add_connection(_conn(c1, "value", ws, "inflow"))
    with pytest.raises(ValueError, match="already connected"):
        g.add_connection(_conn(c2, "value", ws, "inflow"))


def test_output_port_allows_multiple_connections():
    """Fan-out: one output → multiple inputs."""
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)
    w1 = WaterStore(name="W1")
    w2 = WaterStore(name="W2")
    g.add_element(c); g.add_element(w1); g.add_element(w2)
    g.add_connection(_conn(c, "value", w1, "inflow"))
    g.add_connection(_conn(c, "value", w2, "inflow"))
    assert len(g.connections) == 2


def test_remove_connection():
    g, c, ws, th = _simple_graph()
    conn_id = list(g.connections.keys())[0]
    g.remove_connection(conn_id)
    assert len(g.connections) == 1


def test_remove_nonexistent_connection_raises():
    g = ModelGraph()
    with pytest.raises(KeyError):
        g.remove_connection("nonexistent")


# ── Connection query helpers ──────────────────────────────────────────────────

def test_get_connections_from():
    g, c, ws, th = _simple_graph()
    assert len(g.get_connections_from(c.id)) == 1
    assert len(g.get_connections_from(ws.id)) == 1
    assert len(g.get_connections_from(th.id)) == 0


def test_get_connections_to():
    g, c, ws, th = _simple_graph()
    assert len(g.get_connections_to(ws.id)) == 1
    assert len(g.get_connections_to(th.id)) == 1
    assert len(g.get_connections_to(c.id))  == 0


def test_get_connections_to_port():
    g, c, ws, th = _simple_graph()
    conns = g.get_connections_to_port(ws.id, "inflow")
    assert len(conns) == 1
    assert conns[0].from_element_id == c.id


# ── Topological sort ──────────────────────────────────────────────────────────

def test_execution_order_simple_chain():
    """
    Constant → Expression → WaterStore → TimeHistoryResult.
    Hard ordering requirements (from nx edges):
      Rain < Rate  (Constant feeds Expression)
      Rate < Store (Expression feeds WaterStore inflow)
    TH has no nx edge from WS (stock output), so its position is not constrained —
    only check that all four elements are present.
    """
    g  = ModelGraph()
    c  = Constant(name="Rain", value=5.0)
    ex = Expression(name="Rate", formula="Rain * 0.3")
    ws = WaterStore(name="Store")
    th = TimeHistoryResult(name="Plot")
    for el in [c, ex, ws, th]:
        g.add_element(el)
    g.add_connection(_conn(c,  "value",   ex, "Rain"))
    g.add_connection(_conn(ex, "value",   ws, "inflow"))
    g.add_connection(_conn(ws, "storage", th, "series_1"))

    order = g.get_execution_order()
    names = [el.name for el in order]

    # Hard dependencies enforced by nx edges
    assert names.index("Rain") < names.index("Rate")
    assert names.index("Rate") < names.index("Store")
    # All elements present
    assert set(names) == {"Rain", "Rate", "Store", "Plot"}


def test_execution_order_includes_isolated_elements():
    """An element with no connections must still appear in the execution order."""
    g  = ModelGraph()
    c1 = Constant(name="A", value=1.0)
    c2 = Constant(name="B", value=2.0)  # isolated
    g.add_element(c1)
    g.add_element(c2)
    order = g.get_execution_order()
    ids   = [el.id for el in order]
    assert c1.id in ids
    assert c2.id in ids


def test_stock_output_does_not_create_cycle():
    """
    WaterStore.storage → Expression.input is a valid connection.
    Even though it looks like a cycle, the stock breaks it by providing
    its previous-timestep value.
    """
    g  = ModelGraph()
    ws = WaterStore(name="Store", initial_storage=100)
    ex = Expression(name="Evap", formula="Store.storage * 0.01")
    g.add_element(ws)
    g.add_element(ex)
    # This should NOT raise — stock outputs don't add nx edges
    g.add_connection(_conn(ws, "storage", ex, "Store.storage"))
    assert not g.has_cycle()


def test_circular_dependency_detected():
    """Two Expressions referencing each other → ValueError on second connection."""
    g  = ModelGraph()
    e1 = Expression(name="A", formula="B * 2")
    e2 = Expression(name="B", formula="A * 2")
    g.add_element(e1); g.add_element(e2)
    g.add_connection(_conn(e1, "value", e2, "A"))
    with pytest.raises(ValueError, match="circular"):
        g.add_connection(_conn(e2, "value", e1, "B"))


def test_has_cycle_false_for_valid_graph():
    g, *_ = _simple_graph()
    assert g.has_cycle() is False


# ── TimeHistoryResult auto-port ───────────────────────────────────────────────

def test_timehistory_auto_adds_series_port():
    """When series_1 is connected, series_2 is automatically added."""
    g  = ModelGraph()
    c  = Constant(name="C", value=1.0)
    th = TimeHistoryResult(name="Plot")
    g.add_element(c); g.add_element(th)
    g.add_connection(_conn(c, "value", th, "series_1"))
    assert "series_2" in th.input_ports


def test_removing_first_chart_link_closes_the_gap():
    g = ModelGraph()
    a, b, c = (Constant(name=n, value=1.0) for n in "ABC")
    h = TimeHistoryResult(name="Plot")
    for el in [a, b, c, h]:
        g.add_element(el)
    link_a = _conn(a, "value", h, "series_1")
    g.add_connection(link_a)
    g.add_connection(_conn(b, "value", h, "series_2"))
    g.add_connection(_conn(c, "value", h, "series_3"))
    g.remove_connection(link_a.id)
    assert {l.from_element_id: l.to_port_name for l in g.get_connections_to(h.id)} == {b.id: "series_1", c.id: "series_2"}
    assert list(h.input_ports) == ["series_1", "series_2", "series_3"]
    assert [p.required for p in h.input_ports.values()] == [True, False, False]


def test_full_chart_has_no_free_input_until_a_link_is_removed():
    g = ModelGraph()
    h = TimeHistoryResult(name="Plot")
    g.add_element(h)
    links = []
    for i in range(1, 9):
        c = Constant(name=f"C{i}", value=1.0)
        g.add_element(c)
        links.append(_conn(c, "value", h, f"series_{i}"))
        g.add_connection(links[-1])
    assert len(h.input_ports) == 8
    g.remove_connection(links[0].id)
    assert [l.to_port_name for l in links[1:]] == [f"series_{i}" for i in range(1, 8)]
    assert len(h.input_ports) == 8


def test_removing_an_element_closes_the_chart_gap():
    g = ModelGraph()
    a, b = Constant(name="A", value=1.0), Constant(name="B", value=2.0)
    h = TimeHistoryResult(name="Plot")
    for el in [a, b, h]:
        g.add_element(el)
    g.add_connection(_conn(a, "value", h, "series_1"))
    g.add_connection(_conn(b, "value", h, "series_2"))
    g.remove_element(a.id)
    assert [l.to_port_name for l in g.get_connections_to(h.id)] == ["series_1"]
    assert list(h.input_ports) == ["series_1", "series_2"]


# ── Growing inputs beside others ──────────────────────────────────────────────

def test_growing_inputs_beside_others():
    """A free input appears and gaps close, whether the others are linked or not."""
    g, dam = ModelGraph(), Dam("Dam")
    feeds = [Constant(name=n, value=1.0) for n in "ABCDE"]
    for el in [dam, *feeds]:
        g.add_element(el)

    def links():
        return {c.to_port_name: g.get_element(c.from_element_id).name for c in g.get_connections_to(dam.id)}

    def link(feed, port):
        g.add_connection(_conn(feed, "value", dam, port))
        return next(c.id for c in g.get_connections_to_port(dam.id, port))

    link(feeds[4], "Town_demand")
    assert dam.growing_inputs() == ["inflow_1"]
    ids = [link(feeds[n], f"inflow_{n + 1}") for n in range(3)]
    assert dam.growing_inputs() == ["inflow_1", "inflow_2", "inflow_3", "inflow_4"]
    g.remove_connection(ids[0])
    assert links() == {"inflow_1": "B", "inflow_2": "C", "Town_demand": "E"}
    assert list(dam.input_ports) == [
        "rain", "inflow_1", "inflow_2", "inflow_3", "Town_demand", "Farm_demand"]

    link(feeds[0], "inflow_3")
    link(feeds[3], "inflow_4")      # the last there can be
    assert len(dam.growing_inputs()) == 4 and len(links()) == 5
    g.remove_connection(g.get_connections_to_port(dam.id, "Town_demand")[0].id)
    assert links() == {"inflow_1": "B", "inflow_2": "C", "inflow_3": "A", "inflow_4": "D"}


# ── Name → ID map ─────────────────────────────────────────────────────────────

def test_build_name_to_id_map():
    g, c, ws, th = _simple_graph()
    m = g.build_name_to_id_map()
    assert m["rain"]  == c.id
    assert m["store"] == ws.id
    assert m["plot"]  == th.id


def test_build_name_to_id_map_is_lowercase():
    g = ModelGraph()
    c = Constant(name="DailyRainfall", value=1.0)
    g.add_element(c)
    m = g.build_name_to_id_map()
    assert "dailyrainfall" in m
    assert "DailyRainfall" not in m


# ── Upstream elements ─────────────────────────────────────────────────────────

def test_get_upstream_elements():
    g  = ModelGraph()
    c  = Constant(name="Rain", value=5.0)
    ex = Expression(name="Rate", formula="Rain * 0.3")
    ws = WaterStore(name="Store")
    for el in [c, ex, ws]: g.add_element(el)
    g.add_connection(_conn(c,  "value", ex, "Rain"))
    g.add_connection(_conn(ex, "value", ws, "inflow"))

    upstream_ws = {el.id for el in g.get_upstream_elements(ws.id)}
    assert c.id  in upstream_ws
    assert ex.id in upstream_ws
