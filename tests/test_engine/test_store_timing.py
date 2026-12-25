"""
Timing of values that leave a stock element (WaterStore, Reservoir).

  - Flows (overflow, deficit) reach the next element in the SAME step.
  - Levels (storage, volume, level, area) are read at their START-OF-STEP value.
  - Flows that form a loop cannot be same-step; they arrive one step late.

None of this may depend on the order elements were added, or on other wiring.
"""
import itertools

import pytest

from hydrosim.engine.runner  import SimulationRunner
from hydrosim.model.base     import Connection, SimulationSettings
from hydrosim.model.elements import Constant, Expression, TimeHistoryResult, WaterStore
from hydrosim.model.elements.reservoir import Reservoir
from hydrosim.model.graph     import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import series_of


def _connect(g, a, ap, b, bp):
    conn = Connection("", a.id, ap, b.id, bp)
    g.add_connection(conn)
    return conn


def _run(g, steps=5):
    return SimulationRunner(
        g, SimulationSettings(0.0, float(steps), 1.0, "elapsed", None)
    ).run()


def _series(results, name, port):
    return [float(v) for v in series_of(results, name, port)]


def _store(kind, name, initial, cap):
    """A WaterStore or Reservoir, plus the name of its stored-amount port."""
    if kind == "WaterStore":
        return WaterStore(name=name, initial_storage=initial, upper_bound=cap), "storage"
    return Reservoir(name=name, initial_volume=initial, max_volume=cap), "volume"


def _force_late(g, target, port):
    """
    Feed `port` with zero through an extra Constant → Expression chain. This has no
    physical effect; it only pushes `target` later in the execution order.
    """
    zero = Constant(name="Zero", value=0.0)
    late = Expression(name="Late", formula="Zero * 1")
    g.add_element(zero)
    g.add_element(late)
    _connect(g, zero, "value", late, "Zero")
    _connect(g, late, "value", target, port)


# ── Flows: same step ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("extra_wiring", [False, True])
@pytest.mark.parametrize("kind", ["WaterStore", "Reservoir"])
def test_overflow_reaches_next_store_in_same_step(kind, extra_wiring):
    """10/day into a store capped at 20: spills 10/day from step 2 onwards."""
    g = ModelGraph()
    q = Constant(name="Q", value=10.0)
    up, amount = _store(kind, "Up", 0.0, 20.0)
    down, _    = _store(kind, "Down", 0.0, None)
    plot = TimeHistoryResult(name="Plot")
    for el in (q, up, down, plot):
        g.add_element(el)
    _connect(g, q, "value", up, "inflow")
    _connect(g, up, "overflow", down, "inflow")
    if extra_wiring:
        _force_late(g, down, "outflow")
    _connect(g, up, amount, plot, "series_1")
    _connect(g, down, amount, plot, "series_2")

    results = _run(g)

    assert _series(results, "Up",   amount) == [10.0, 20.0, 20.0, 20.0, 20.0]
    assert _series(results, "Down", amount) == [0.0, 0.0, 10.0, 20.0, 30.0]


def test_deficit_reaches_expression_in_same_step():
    """Demand of 10 on a store holding 15: 5 is unmet in step 1, then 10 a step."""
    g = ModelGraph()
    demand = Constant(name="Demand", value=10.0)
    store  = WaterStore(name="Store", initial_storage=15.0)
    unmet  = Expression(name="Unmet", formula="Store.deficit * 1")
    plot   = TimeHistoryResult(name="Plot")
    for el in (demand, store, unmet, plot):
        g.add_element(el)
    _connect(g, demand, "value", store, "outflow")
    _connect(g, store, "deficit", unmet, "Store.deficit")
    _connect(g, unmet, "value", plot, "series_1")

    assert _series(_run(g, 4), "Unmet", "value") == [0.0, 5.0, 10.0, 10.0]


def test_cascade_conserves_water_for_every_build_order():
    """Three stores in series give one answer, with nothing lost, however built."""
    outcomes = set()
    for order in itertools.permutations(["q", "a", "b", "c", "plot"]):
        els = {
            "q":    Constant(name="Q", value=10.0),
            "a":    WaterStore(name="A", upper_bound=15.0),
            "b":    WaterStore(name="B", upper_bound=12.0),
            "c":    WaterStore(name="C"),
            "plot": TimeHistoryResult(name="Plot"),
        }
        g = ModelGraph()
        for key in order:
            g.add_element(els[key])
        _connect(g, els["q"], "value", els["a"], "inflow")
        _connect(g, els["a"], "overflow", els["b"], "inflow")
        _connect(g, els["b"], "overflow", els["c"], "inflow")
        for i, key in enumerate("abc", start=1):
            _connect(g, els[key], "storage", els["plot"], f"series_{i}")
        results = _run(g, 6)
        outcomes.add(tuple(_series(results, n, "storage")[-1] for n in "ABC"))

    assert outcomes == {(15.0, 12.0, 33.0)}   # 60 in, 60 stored


# ── Levels: start of step ─────────────────────────────────────────────────────

@pytest.mark.parametrize("extra_wiring", [False, True])
@pytest.mark.parametrize("kind", ["WaterStore", "Reservoir"])
def test_formula_reads_stored_amount_at_start_of_step(kind, extra_wiring):
    g = ModelGraph()
    q = Constant(name="Q", value=10.0)
    store, amount = _store(kind, "Store", 100.0, None)
    formula = f"Store.{amount} + Late" if extra_wiring else f"Store.{amount} + 0"
    reader  = Expression(name="Reader", formula=formula)
    plot    = TimeHistoryResult(name="Plot")
    for el in (q, store, reader, plot):
        g.add_element(el)
    _connect(g, q, "value", store, "inflow")
    if extra_wiring:
        _force_late(g, reader, "Late")
    _connect(g, store, amount, reader, f"Store.{amount}")
    _connect(g, reader, "value", plot, "series_1")
    _connect(g, store, amount, plot, "series_2")

    results = _run(g, 3)

    assert _series(results, "Reader", "value") == [100.0, 110.0, 120.0]
    # The plotted store itself still shows end-of-step values
    assert _series(results, "Store", amount) == [110.0, 120.0, 130.0]


@pytest.mark.parametrize("port, expected", [
    ("level", [5.0, 6.0, 7.0]),
    ("area",  [50.0, 60.0, 70.0]),
])
def test_formula_reads_reservoir_level_and_area_at_start_of_step(port, expected):
    g = ModelGraph()
    q   = Constant(name="Q", value=10.0)
    res = Reservoir(name="Res", initial_volume=50.0,
                    bathymetry=[[0.0, 0.0, 0.0], [10.0, 100.0, 100.0]])
    reader = Expression(name="Reader", formula=f"Res.{port} + Late")
    plot   = TimeHistoryResult(name="Plot")
    for el in (q, res, reader, plot):
        g.add_element(el)
    _connect(g, q, "value", res, "inflow")
    _force_late(g, reader, "Late")
    _connect(g, res, port, reader, f"Res.{port}")
    _connect(g, reader, "value", plot, "series_1")

    assert _series(_run(g, 3), "Reader", "value") == pytest.approx(expected)


# ── Loops: one step late, consistently, with a warning ────────────────────────

def _spill_loop(order):
    """Q + B's spill → A;  A's spill → B."""
    els = {
        "q":    Constant(name="Q", value=10.0),
        "mix":  Expression(name="Mix", formula="Q + B.overflow"),
        "a":    WaterStore(name="A", upper_bound=10.0),
        "b":    WaterStore(name="B", upper_bound=10.0),
        "plot": TimeHistoryResult(name="Plot"),
    }
    g = ModelGraph()
    for key in order:
        g.add_element(els[key])
    _connect(g, els["q"], "value", els["mix"], "Q")
    _connect(g, els["mix"], "value", els["a"], "inflow")
    _connect(g, els["a"], "overflow", els["b"], "inflow")
    _connect(g, els["b"], "overflow", els["mix"], "B.overflow")
    _connect(g, els["a"], "overflow", els["plot"], "series_1")
    _connect(g, els["b"], "overflow", els["plot"], "series_2")
    return g


def test_spill_loop_runs_one_step_late_for_every_build_order():
    for order in itertools.permutations(["q", "mix", "a", "b", "plot"]):
        results = _run(_spill_loop(order))
        assert _series(results, "A", "overflow") == [0.0, 10.0, 10.0, 10.0, 20.0]
        assert _series(results, "B", "overflow") == [0.0, 0.0, 0.0, 10.0, 10.0]


def test_spill_loop_is_reported_as_a_warning():
    g = _spill_loop(["q", "mix", "a", "b", "plot"])
    messages = [w.message for w in ModelValidator(g).get_warnings()
                if w.code == "FEEDBACK_DELAY"]
    assert len(messages) == 2
    assert any("A.overflow" in m and "'B'" in m for m in messages)
    assert any("B.overflow" in m and "'Mix'" in m for m in messages)


def test_ordinary_cascade_and_storage_feedback_give_no_loop_warning():
    g = ModelGraph()
    up   = WaterStore(name="Up", initial_storage=50.0, upper_bound=60.0)
    loss = Expression(name="Loss", formula="Up.storage * 0.1")
    down = WaterStore(name="Down")
    for el in (up, loss, down):
        g.add_element(el)
    _connect(g, up, "storage", loss, "Up.storage")
    _connect(g, loss, "value", up, "outflow")
    _connect(g, up, "overflow", down, "inflow")

    codes = [w.code for w in ModelValidator(g).get_warnings()]
    assert "FEEDBACK_DELAY" not in codes


# ── Ordering after edits ──────────────────────────────────────────────────────

def test_removing_one_of_two_links_keeps_the_pair_in_order():
    """An element linked twice to the same store must still run before it."""
    g = ModelGraph()
    store = WaterStore(name="Store")
    rate  = Expression(name="Rate", formula="10 + 0")
    plot  = TimeHistoryResult(name="Plot")
    for el in (store, rate, plot):      # store first: only the link orders them
        g.add_element(el)
    _connect(g, rate, "value", store, "inflow")
    extra = _connect(g, rate, "value", store, "outflow")
    _connect(g, store, "storage", plot, "series_1")

    g.remove_connection(extra.id)

    assert _series(_run(g, 3), "Store", "storage") == [10.0, 20.0, 30.0]


def test_upstream_elements_follow_flows_but_not_levels():
    g = ModelGraph()
    up     = WaterStore(name="Up", upper_bound=20.0)
    down   = WaterStore(name="Down")
    reader = Expression(name="Reader", formula="Up.storage * 1")
    for el in (up, down, reader):
        g.add_element(el)
    _connect(g, up, "overflow", down, "inflow")
    _connect(g, up, "storage", reader, "Up.storage")

    assert [e.name for e in g.get_upstream_elements(down.id)] == ["Up"]
    assert g.get_upstream_elements(reader.id) == []
