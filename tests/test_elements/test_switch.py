"""Switch: on at one level and off at another."""
import pytest

from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant, Expression, RunningTotal, Switch, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.validator import ModelValidator
from tests.helpers import compute_steps, run_element, run_graph, run_settings

NAN = float("nan")


def test_switch_above():
    out = run_element(Switch("P", on_at=80, off_at=40), {"level": [50, 80, 60, 40, 39, 85]})
    assert out == {"on": [0, 1, 1, 1, 0, 1], "starts": [0, 1, 1, 1, 1, 2],
                   "days_on": [0, 1, 2, 3, 3, 4], "first_on": [-1, 1, 1, 1, 1, 1]}


def test_switch_below():
    """A filling pump."""
    pump = Switch("P", turns_on="below", on_at=20, off_at=60)
    assert run_element(pump, {"level": [50, 20, 40, 60, 61]})["on"] == [0, 1, 1, 1, 0]


@pytest.mark.parametrize("turns_on, on_at, off_at", [("above", 80, 40), ("below", 40, 80)])
def test_on_at_the_start(turns_on, on_at, off_at):
    switch = Switch("P", turns_on=turns_on, on_at=on_at, off_at=off_at, on_at_start=True)
    assert run_element(switch, {"level": [60, 60]}) == {
        "on": [1, 1], "starts": [0, 0], "days_on": [1, 2], "first_on": [0, 0]}


@pytest.mark.parametrize("turns_on, level", [("above", 10), ("below", 90)])
def test_on_at_the_start_but_the_level_turns_it_off(turns_on, level):
    on_at, off_at = (80, 40) if turns_on == "above" else (40, 80)
    switch = Switch("P", turns_on=turns_on, on_at=on_at, off_at=off_at, on_at_start=True)
    assert run_element(switch, {"level": [level, on_at]}) == {
        "on": [0, 1], "starts": [0, 1], "days_on": [0, 1], "first_on": [-1, 1]}


@pytest.mark.parametrize("on_at_start, starts", [(True, [0, 0]), (False, [1, 1])])
def test_a_level_that_is_already_there_at_the_start(on_at_start, starts):
    """It is on in both cases, but a pump that ran before the run did not start in it."""
    switch = Switch("P", on_at=80, off_at=40, on_at_start=on_at_start)
    assert run_element(switch, {"level": [90, 60]}) == {
        "on": [1, 1], "starts": starts, "days_on": [1, 2], "first_on": [0, 0]}


@pytest.mark.parametrize("turns_on, expected", [("above", [0, 1, 1, 0]), ("below", [1, 1, 0, 1])])
def test_equal_levels(turns_on, expected):
    switch = Switch("P", turns_on=turns_on, on_at=50, off_at=50)
    assert switch.validate() == []
    assert run_element(switch, {"level": [49, 50, 51, 49]})["on"] == expected


@pytest.mark.parametrize("turns_on, on_at, off_at, message", [
    ("above", 40, 80.5, "'P': Off at (80.5) must not be higher than On at (40)"),
    ("below", 60, 20, "'P': Off at (20) must not be lower than On at (60)"),
])
def test_levels_in_the_wrong_order(turns_on, on_at, off_at, message):
    switch = Switch("P", turns_on=turns_on, on_at=on_at, off_at=off_at)
    assert [error.message for error in switch.validate()] == [message]
    graph, other = ModelGraph(), Switch("P")
    editing.add(graph, other)
    with pytest.raises(editing.EditError) as caught:
        editing.set_parameters(graph, other.id, dict(turns_on=turns_on, on_at=on_at, off_at=off_at))
    assert str(caught.value) == message and other.on_at == 1


@pytest.mark.parametrize("dt", [0.25, 1 / 24, 0.041667, 2])
def test_days_on_go_by_the_length_of_the_steps(dt):
    levels = [0, *[90] * 48, 0]
    out = run_element(Switch("P", on_at=80, off_at=40), {"level": levels}, dt)
    exact = run_settings(1, dt).dt
    assert out["days_on"][-1] == 48 * exact and out["days_on"][24] == 24 * exact
    assert out["first_on"][-1] == pytest.approx(exact, rel=1e-12)


def test_first_on_counts_as_the_run_settings():
    """A run can start at another time than 0."""
    graph = ModelGraph()
    level, switch = Expression("Level", "t"), Switch("P", on_at=12, off_at=0)
    for element in (level, switch):
        editing.add(graph, element)
    editing.link(graph, level.id, "value", switch.id, "level")
    settings = SimulationSettings(10.0, 14.0, 1.0, "elapsed", None)
    assert run_graph(graph, settings, [(switch, "first_on")]) == [[-1, -1, 12, 12]]


def test_a_level_that_is_not_a_number_changes_nothing():
    switch = Switch("P", on_at=80, off_at=40)
    assert compute_steps(switch, {"level": [NAN, 90, NAN, 30, NAN]})["on"] == [0, 1, 1, 0, 0]


def fill(first, last, steps, **levels):
    """The step in which the Switch goes over, for a store that gets to `last` in equal steps."""
    store, switch = WaterStore("S", initial_storage=first), Switch("P", **levels)
    graph, flow = ModelGraph(), Constant("Q", abs(last - first) / steps)
    for element in (store, switch, flow):
        editing.add(graph, element)
    editing.link(graph, flow.id, "value", store.id, "inflow" if last > first else "outflow")
    editing.link(graph, store.id, "storage", switch.id, "level")
    (on,) = run_graph(graph, run_settings(steps + 3), [(switch, "on")])
    return [step for step in range(1, len(on)) if on[step] != on[step - 1]]


@pytest.mark.parametrize("steps", [24, 168, 365, 8760])
def test_a_level_reached_in_equal_steps(steps):
    """
    Sums of rounded numbers can end a hair below 80. The level counts as reached all the
    same: the pump starts in the step that begins with it, and goes on until it is passed.
    """
    assert fill(0, 80, steps, on_at=80, off_at=40) == [steps]
    assert fill(100, 20, steps, turns_on="below", on_at=20, off_at=60) == [steps]
    assert fill(0, 80, steps, turns_on="below", on_at=80, off_at=80, on_at_start=True) == [steps + 1]
    assert fill(120, 40, steps, on_at=100, off_at=40)[-1] == steps + 1


@pytest.mark.parametrize("steps", [24, 365, 1000])
@pytest.mark.parametrize("start", [1, 80, 100])
def test_a_store_that_is_emptied_in_equal_steps(start, steps):
    """With both levels at 0 they do not tell how small a hair is, but the store did before."""
    assert fill(start, 0, steps, turns_on="below", on_at=0, off_at=0) == [steps]


@pytest.mark.parametrize("first, last, turns_on", [(1000, 300, "below"), (1000, 0, "below"), (0, 1000, "above")])
def test_a_year_of_minutes(first, last, turns_on):
    """The rounding of 525,600 steps adds up to 1e-11 of the highest level."""
    steps = 365 * 24 * 60
    storage, flow, dt, levels = float(first), (last - first) / 365, 1 / (24 * 60), []
    for _ in range(steps):
        storage += flow * dt
        levels.append(storage)
    assert abs(levels[-1] - last) > 1e-9        # so there is something to forgive
    switch = Switch("P", turns_on=turns_on, on_at=last, off_at=last)
    assert compute_steps(switch, {"level": [first, *levels[-3:]]})["on"] == [0, 0, 0, 1]


def test_a_little_water_is_not_an_empty_store():
    switch = Switch("P", turns_on="below", on_at=0, off_at=0)
    out = run_element(switch, {"level": [100, 0.000001, 0, 0.000001]})
    assert out["on"] == [0, 0, 1, 0]
    assert compute_steps(switch, {"level": [float("inf"), 5.0, 0.0]})["on"] == [0, 0, 1]


@pytest.mark.parametrize("part", [1e-5, 1e-6, 1e-9, 1e-11])
@pytest.mark.parametrize("steps", [365, 1000, 8760])
def test_a_low_level_in_a_large_store(part, steps):
    """The storage is rounded to a part of what there was, and not of the level that it falls to."""
    low = 1e6 * part
    assert fill(1e6, low, steps, turns_on="below", on_at=low, off_at=2 * low) == [steps]


@pytest.mark.parametrize("levels, storage, expected", [
    (dict(turns_on="below", on_at=0.001, off_at=1e9), [5e8, 0.9, 0.01, 0.001], [0, 0, 0, 1]),
    (dict(on_at=1e6, off_at=0.001), [1e6, 10, 0.001, 0], [1, 1, 1, 0]),
    (dict(on_at=1e6, off_at=0.001), [1e9, 10, 0], [1, 1, 0]),
    (dict(on_at=50, off_at=0.001), [1e9, 0], [1, 0]),
])
def test_levels_far_apart(levels, storage, expected):
    """A tiny level is still one: an empty store is below it, and 0.9 is not at 0.001."""
    assert run_element(Switch("P", **levels), {"level": storage})["on"] == expected


def test_a_level_that_is_really_below():
    out = run_element(Switch("P", on_at=80, off_at=40), {"level": [79.9999, 80, 39.9999]})
    assert out["on"] == [0, 1, 0]


def test_a_pump_that_fills_the_store_it_watches():
    """The storage is the one at the start of the step, so this is no loop."""
    graph = ModelGraph()
    tank = WaterStore("Tank", initial_storage=30, upper_bound=100)
    pump = Switch("Pump", turns_on="below", on_at=20, off_at=60)
    flow, use = Expression("Flow", "Pump * 25"), Constant("Use", 5.0)
    for element in (flow, pump, tank, use):
        editing.add(graph, element)
    editing.link(graph, tank.id, "storage", pump.id, "level")
    editing.link(graph, flow.id, "value", tank.id, "inflow")
    editing.link(graph, use.id, "value", tank.id, "outflow")
    assert ModelValidator(graph).validate_all() == []
    assert "FEEDBACK_DELAY" not in {w.code for w in ModelValidator(graph).get_warnings()}
    storage, on = run_graph(graph, run_settings(8), [(tank, "storage"), (pump, "on")])
    assert on == [0, 0, 1, 1, 1, 0, 0, 0]
    assert storage == [25, 20, 40, 60, 80, 75, 70, 65]


def test_ports_and_summary():
    switch = Switch("P", on_at=80, off_at=40.5)
    assert {p.name: (p.units, p.required) for p in switch.input_ports.values()} == {"level": ("-", True)}
    assert {p.name: p.units for p in switch.output_ports.values()} == {
        "on": "-", "starts": "-", "days_on": "days", "first_on": "days"}
    assert switch.summary() == "on at 80, off at 40.5"
    assert Switch("P", on_at=None, off_at="x").summary() == "on at ?, off at ?"


def test_defaults():
    assert Switch("P").parameters() == dict(turns_on="above", on_at=1, off_at=0, on_at_start=False)
    assert Switch("P").validate() == []


def test_it_reads_a_total_as_a_level():
    graph = ModelGraph()
    total, switch = RunningTotal("T"), Switch("P", on_at=2, off_at=0)
    for element in (Constant("Q", 1.0), total, switch):
        editing.add(graph, element)
    editing.link(graph, graph.get_element_by_name("Q").id, "value", total.id, "rate")
    editing.link(graph, total.id, "total", switch.id, "level")
    assert run_graph(graph, run_settings(4), [(switch, "on")]) == [[0, 0, 1, 1]]
