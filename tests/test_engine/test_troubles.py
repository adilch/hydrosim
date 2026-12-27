"""What goes wrong while a model runs is counted, and told once: of one run the steps, of many the runs."""
import pytest

from hydrosim.model.elements import (
    Allocator, Constant, Expression, Pool, RandomValue, Reservoir, Selector, TimeSeries, WaterStore,
)
from hydrosim.model.troubles import THERE, Troubles
from tests.helpers import run_settings
from tests.test_engine.test_many_runs import feed, many, model, of, run, runs_of, warnings
from tests.test_engine.test_water_balance import Tank


def series(name, values):
    return TimeSeries(name, data=[[float(day), float(value)] for day, value in enumerate(values)])


def test_how_troubles_are_counted_and_told():
    run_1, run_2, several = Troubles(), Troubles(), Troubles()
    for reason in ("first", "second"):
        run_1.add("'A' failed", f", and was 0 {THERE}: {reason} {{0}}")
    run_1.add_whole("'B' is unknown", ", which is bad")
    run_2.add_whole("'B' is unknown", ", which is good")
    run_1.add_counted("'C' was full", 3)
    assert run_1.told("5 steps", "there") == [
        "'A' failed in 2 of 5 steps, and was 0 there: first {0}", "'B' is unknown, which is bad",
        "'C' was full in 3 of 5 steps"]
    several.add_run(run_1)
    several.add_run(run_2)
    assert several.told("7 runs", "in those steps") == [
        "'A' failed in 1 of 7 runs, and was 0 in those steps: first {0}", "'B' is unknown in 2 of 7 runs, which is bad",
        "'C' was full in 1 of 7 runs"]
    assert Troubles().told("5 steps", "there") == []


# ── A formula that fails ──────────────────────────────────────────────────────

def test_a_formula_that_fails_in_a_single_run(caplog):
    """One line with the steps and the first reason, and none for each step."""
    results = run(model(Expression("Root", "sqrt(t - 1000)"), charts=["Root.value"]), run_settings(365))
    assert list(results.get_series(*of(results, "Root.value"))) == [0] * 365
    (line,) = results.warnings
    assert line == ("Expression 'Root' could not be worked out in 365 of 365 steps, and was 0 there: "
                    "sqrt() needs a number of 0 or more, and got -1000")
    assert warnings(caplog) == [line]


def test_the_steps_in_which_a_formula_fails():
    pick = Selector("Pick", cases=[["log(x) > 0", "1"], ["x < 1", "sqrt(x - 1)"]], otherwise="1 / (x - 1)")
    graph = model(series("x", [0, 2, 0, 1, 2]), pick, charts=["Pick.value"])
    results = run(graph, run_settings(5))
    assert list(results.get_series(*of(results, "Pick.value"))) == [0, 1, 0, 0, 1]
    assert [line.partition(" there")[0] for line in results.warnings] == [
        "Selector 'Pick', Cases, row 1, If could not be worked out in 2 of 5 steps, and was 0",
        "Selector 'Pick', Cases, row 2, Then could not be worked out in 2 of 5 steps, and was 0",
        "Selector 'Pick', Otherwise: a division by 0 in 1 of 5 steps. The whole formula was taken as 0"]


ROUND = "round() needs a typed whole number of decimals, as in round(Rain, 2)"


@pytest.mark.parametrize("formula, reason", [
    ("x * 1e308 * 10", "The result is too large"), ("exp(x * 10000)", "The result is too large"),
    ("x * 1e308 * 10 - x * 1e308 * 10", "The result is not a number"),
    ("floor(x * 1e308 * 10 - x * 1e308 * 10)", "The result is not a number"),
    ("sqrt(x - 1.5)", "sqrt() needs a number of 0 or more, and got -0.5"),
    ("sqrt(0 - x * 1e308 * 10)", "sqrt() needs a number of 0 or more, and got -infinite"),
    ("log(x - 1)", "log() needs a number above 0, and got 0"), ("log((x - 1) * -1)", "log() needs a number above 0, and got 0"),
    ("log(x - 3, 10)", "log() needs a number above 0, and got -2"), ("log(8, x - 3)", "log() needs a base above 0, and got -2"),
    ("log(x - 1, x - 3)", "log() needs a number above 0, and got 0"),
    ("log10(x - 3)", "log10() needs a number above 0, and got -2"),
    ("sin(x * 1e308 * 10)", "sin() needs a number that is not infinite, and got infinite"),
    ("cos(x * -1e308 * 10)", "cos() needs a number that is not infinite, and got -infinite"),
    ("tan(x * 1e308 * 10)", "tan() needs a number that is not infinite, and got infinite"),
    ("round(x, 0.5)", ROUND), ("round(x, x)", ROUND),
    ("(x - 9) ** 0.5", "A number below 0 needs a whole power, and this is (-8) ** 0.5"),
    ("sqrt((x - 9) ** (x / 2))", "A number below 0 needs a whole power, and this is (-8) ** 0.5"),
    # The power does no harm here, since abs() takes what it gives
    ("abs((x - 9) ** 0.5) + sqrt(0 - x)", "sqrt() needs a number of 0 or more, and got -1"),
    ("abs((x - 9) ** 0.5) + round(x, 0.5)", ROUND),
    ("abs((x - 9) ** 0.5) + floor(x * 1e308 * 10 - x * 1e308 * 10)", "The result is not a number"),
])
def test_the_reason_is_in_plain_words(formula, reason):
    """And the same on every Python: 3.11 says "math domain error" for most of them."""
    graph = model(series("x", [1]), Expression("Loss", formula), charts=["Loss.value"])
    assert run(graph, run_settings(1)).warnings == [
        f"Expression 'Loss' could not be worked out in 1 of 1 step, and was 0 there: {reason}"]


# ── The water balance ─────────────────────────────────────────────────────────

def test_a_balance_that_does_not_close_in_a_single_run(caplog, monkeypatch):
    graph = model(Constant("Feed", 3), Tank("Tank"), links=["Feed.value > Tank.filling"])
    for lost, gap in ((0.5, "2 L are missing"), (-0.25, "1 L came from nowhere")):
        monkeypatch.setattr(Tank, "LOST", lost)
        caplog.clear()
        assert run(graph, run_settings(4)).warnings == warnings(caplog) == [
            f"The water balance of 'Tank' does not close: {gap}"]


def test_a_balance_that_is_unknown_in_a_single_run(caplog):
    graph = model(Constant("Feed", 1e308), Constant("Same", 1e308), Pool("Dam"),
                  links=["Feed.value > Dam.inflow_1", "Same.value > Dam.inflow_2"])
    assert run(graph, run_settings(2)).warnings == warnings(caplog) == [
        "The water balance of 'Dam' is unknown, since a flow was not a number"]


# ── An overflow, which is no mistake ──────────────────────────────────────────

def lakes(*limits, names="ABC"):
    """Stores of these sizes, which all get 3 a day."""
    return model(Constant("Feed", 3), *(WaterStore(name, upper_bound=limit) for name, limit in zip(names, limits)),
                 links=[f"Feed.value > {name}.inflow" for name in names[:len(limits)]])


def test_an_overflow_in_a_single_run_is_a_note(caplog):
    caplog.set_level("INFO")
    results = run(lakes(4, 1000, 7), run_settings(4))
    assert results.notes == ["'A' overflowed in 3 of 4 steps", "'C' overflowed in 2 of 4 steps"]
    assert [balance.steps["overflow"] for balance in results.balances.values()] == [3, 0, 2]
    assert results.warnings == warnings(caplog) == []
    assert [line for line in caplog.messages if "overflowed" in line] == results.notes


def test_no_overflow_gives_no_note():
    assert run(lakes(12), run_settings(4)).notes == []


def test_an_overflow_beside_something_wrong():
    graph = model(Constant("Feed", 3), WaterStore("Lake", upper_bound=4), Expression("Ratio", "1 / (t - 1)"),
                  links=["Feed.value > Lake.inflow"], charts=["Ratio.value"])
    results = run(graph, run_settings(4))
    assert results.notes == ["'Lake' overflowed in 3 of 4 steps"]
    assert results.warnings == ["Expression 'Ratio': a division by 0 in 1 of 4 steps. The whole formula was taken as 0 there."]


def test_two_stores_of_one_name_do_not_overflow_in_more_steps_than_there_are():
    graph = lakes(4, 7)
    graph.get_element_by_name("B").name = "A"
    assert run(graph, run_settings(4)).notes == ["'A' overflowed in 3 of 4 steps"]


# ── A supply below 0 ──────────────────────────────────────────────────────────

def shared(supply, demand=5):
    weir = Allocator("Weir", demands=[["Town", 1, demand], ["Farm", 2, 0]])
    return model(supply, weir, links=[f"{supply.name}.value > Weir.supply"], charts=["Weir.Town"])


def test_a_supply_below_0(caplog):
    results = run(shared(series("River", [3, -2, 0, -0.001, 9])), run_settings(5))
    assert list(results.get_series(*of(results, "Weir.Town"))) == [3, 0, 0, 0, 5]
    assert results.warnings == warnings(caplog) == [
        "'Weir': the supply was below 0 in 2 of 5 steps, and was taken as 0 there."]


def test_a_supply_below_0_in_many_runs():
    results = run(shared(feed(low=-1, high=1, drawn="once")), many(100, steps=3))
    count = int((runs_of(results, "Weir.Town")[:, 0] == 0).sum())
    assert 30 < count < 70 and results.warnings == [
        f"'Weir': the supply was below 0 in {count} of 100 runs, and was taken as 0 in those steps."]


@pytest.mark.parametrize("river, use, demand", [
    (0.3, "0.1 + 0.2", 5), (1e6 / 3, "1e6 / 3 + 1e-10", 5), (4e7 / 3, "4e7 / 3 + 1.9e-9", 1e6), (0, "0", 5)])
def test_a_supply_that_is_0_but_for_rounding(river, use, demand):
    supply = Expression("Rest", f"River - ({use})")
    graph = shared(supply, demand)
    from hydrosim.model import editing
    editing.add(graph, Constant("River", river))
    editing.refresh_links(graph, supply.id)
    assert run(graph, run_settings(3)).warnings == []


# ── A store below 0 ───────────────────────────────────────────────────────────

def pool(inflow, **parameters):
    dam = Pool("Dam", **parameters)
    return model(series("Loss", inflow), dam, links=["Loss.value > Dam.inflow_1"], charts=["Dam.storage"])


def test_a_pool_below_0_through_losses(caplog):
    results = run(pool([0, -4, -3, 1, 3, 0], initial=5), run_settings(6))
    assert list(results.get_series(*of(results, "Dam.storage"))) == [5, 1, -2, -1, 2, 2]
    assert results.warnings == warnings(caplog) == [
        "'Dam' was below 0 in 2 of 6 steps, since losses took more than there was."]


def test_a_pool_below_0_in_many_runs():
    graph = model(feed(low=-2, high=0, drawn="once"), Pool("Dam", initial=3), links=["Feed.value > Dam.inflow_1"],
                  charts=["Dam.storage"])
    results = run(graph, many(100, steps=3))
    count = int((runs_of(results, "Dam.storage")[:, -1] < 0).sum())
    assert 30 < count < 70 and results.warnings == [
        f"'Dam' was below 0 in {count} of 100 runs, since losses took more than there was."]


@pytest.mark.parametrize("inflow, parameters", [
    ([-1, -1, 0], dict(initial=5, lower=4)),        # below its lower limit, but above 0
    ([-1, -1, 0], dict(initial=-5, lower=-8)),      # as it was set up
    ([-1, -0.3 / 0.7, 0], dict(initial=1.3 / 0.7 - 0.3 / 0.7 + 0.3 / 0.7 - 0.3 / 0.7, lower=0)),
    ([-0.1] * 10, dict(initial=1 - 1e-15)),
    ([-0.1] * 10, dict(initial=1.2 - 1e-12, lower=0.2 - 1e-12)),
])
def test_a_pool_that_is_not_below_0(inflow, parameters):
    assert run(pool(inflow, **parameters), run_settings(len(inflow))).warnings == []


def test_a_pool_below_a_lower_limit_below_0():
    assert run(pool([-1, -1, 0], initial=-5, lower=-6), run_settings(3)).warnings == [
        "'Dam' was below 0 in 2 of 3 steps, since losses took more than there was."]


@pytest.mark.parametrize("store, output", [
    (WaterStore("Lake", initial_storage=5), "storage"), (Reservoir("Lake", initial_volume=5), "volume")])
def test_the_other_stores_never_go_below_their_lower_bound(store, output):
    """What is missing is their deficit, so there is nothing to tell."""
    graph = model(series("Loss", [-4, -4, 1]), store, links=["Loss.value > Lake.inflow"],
                  charts=[f"Lake.{output}", "Lake.deficit"])
    results = run(graph, run_settings(3))
    assert list(results.get_series(*of(results, f"Lake.{output}"))) == [1, 0, 1]
    assert list(results.get_series(*of(results, "Lake.deficit"))) == [0, 3, 0]
    assert results.warnings == []


def test_random_elements_and_one_run_count_the_steps():
    graph = model(RandomValue("Feed", element_id="feed", low=-2, high=-1, drawn="once"), Pool("Dam"),
                  links=["Feed.value > Dam.inflow_1"])
    assert run(graph, many(1, steps=4)).warnings == [
        "'Dam' was below 0 in 4 of 4 steps, since losses took more than there was."]
