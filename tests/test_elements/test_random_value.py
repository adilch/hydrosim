"""Random Value: a number drawn from a distribution, once per run or in every step."""
import math
import re

import numpy as np
import pytest
from scipy import stats

from hydrosim.model import editing
from hydrosim.model.base import RunInfo, SimState
from hydrosim.model.elements import ELEMENT_TYPES, Constant, RandomValue
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import run_element, run_graph, run_settings

ROWS = [[1, 1], [5, 3]]
DISTRIBUTIONS = {
    "uniform": dict(low=2, high=6), "triangular": dict(low=0, likely=3, high=9), "normal": dict(mean=10, sd=4),
    "lognormal": dict(mean=10, sd=4), "exponential": dict(mean=10), "gamma": dict(mean=10, sd=4),
    "gumbel": dict(mean=10, sd=4), "pearson3": dict(mean=10, sd=4, skew=1.2), "yes_no": dict(chance=0.3),
    "table": dict(values=ROWS),
}
EVERY = pytest.mark.parametrize("distribution", DISTRIBUTIONS)


def drawn(steps, *, seed=1, run=0, element_id="r", **parameters):
    """The values of each step in a run of its own, without a chart."""
    element = RandomValue("R", element_id=element_id, **{"drawn": "step"} | parameters)
    assert element.validate() == []
    state = SimState(0.0, 1.0, 0, {}, {}, run=RunInfo(run_settings(steps), {}, seed, run))
    element.initialise(state)
    values = []
    for state.step in range(steps):
        element.compute(state, {})
        values.append(state.get(element_id, "value"))
    return values


def messages(**parameters):
    return [e.message.removeprefix("'R': ") for e in RandomValue("R", **parameters).validate()]


# ── The distributions ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw, mean, sd", [
    (dict(distribution="uniform", low=2, high=6), 4, 1.154701), (dict(distribution="triangular", low=0, likely=3, high=9), 4, 1.870829),
    (dict(distribution="normal", mean=10, sd=4), 10, 4), (dict(distribution="lognormal", mean=10, sd=4), 10, 4),
    (dict(distribution="exponential", mean=10), 10, 10), (dict(distribution="gamma", mean=10, sd=4), 10, 4),
    (dict(distribution="gumbel", mean=10, sd=4), 10, 4), (dict(distribution="pearson3", mean=10, sd=4, skew=1.2), 10, 4),
    (dict(distribution="pearson3", mean=10, sd=4, skew=-1.2), 10, 4),
    (dict(distribution="yes_no", chance=0.3), 0.3, 0.458258), (dict(distribution="table", values=[[1, 1], [5, 3]]), 4, 1.732051),
])
def test_mean_and_spread(kw, mean, sd):
    values = drawn(100_000, **kw)
    assert np.mean(values) == pytest.approx(mean, abs=0.02 * sd)
    assert np.std(values) == pytest.approx(sd, rel=0.03)


@pytest.mark.parametrize("skew", [1.2, 0, -0.4, -1.2, -2])
def test_pearson3_has_the_skew_that_it_is_given(skew):
    values = drawn(100_000, distribution="pearson3", mean=10, sd=4, skew=skew)
    assert stats.skew(values) == pytest.approx(skew, abs=0.03 + 0.05 * abs(skew))
    if skew < 0:
        assert max(values) <= 10 + 2 * 4 / -skew


def test_yes_or_no_is_1_or_0():
    assert set(drawn(1000, distribution="yes_no", chance=0.3)) == {0, 1}
    assert set(drawn(1000, distribution="yes_no", chance=0)) == {0}
    assert set(drawn(1000, distribution="yes_no", chance=1)) == {1}


@pytest.mark.parametrize("rows, expected", [
    ([[7, 0], [1, 1], [8, 0], [5, 3], [9, 0]], {1: 0.25, 5: 0.75}), ([[-2, 1e308], [3, 1e308]], {-2: 0.5, 3: 0.5}),
    ([[4, 1e-300]], {4: 1}), ([[4, 1], [4, 1], [6, 2]], {4: 0.5, 6: 0.5}),
])
def test_a_table_gives_each_value_as_often_as_its_weight_says(rows, expected):
    """One with a weight of 0 never, also if it is the first or the last."""
    values = drawn(20_000, distribution="table", values=rows)
    assert {value: values.count(value) / 20_000 for value in set(values)} == pytest.approx(expected, abs=0.02)


# ── The same numbers again ────────────────────────────────────────────────────

@EVERY
def test_once_is_one_value_for_the_whole_run(distribution):
    values = [drawn(50, drawn="once", run=run, distribution=distribution, **DISTRIBUTIONS[distribution])
              for run in range(20)]
    assert all(len(set(of_run)) == 1 for of_run in values)
    assert len({of_run[0] for of_run in values}) == (2 if distribution in ("yes_no", "table") else 20)


@EVERY
def test_the_seed_and_the_run_make_the_numbers(distribution):
    kw = DISTRIBUTIONS[distribution] | {"distribution": distribution}
    first = drawn(40, **kw)
    assert drawn(40, **kw) == first
    for other in (dict(seed=2), dict(run=1), dict(element_id="other")):
        assert drawn(40, **other, **kw) != first
    # A longer run begins with the numbers of a shorter one
    assert drawn(100, **kw)[:40] == first
    assert all(type(value) is float for value in first)


def test_other_elements_and_names_change_nothing():
    def values(graph):
        return run_graph(graph, run_settings(20), [(graph.elements["r"], "value")])[0]

    def model():
        graph = ModelGraph()
        editing.add(graph, RandomValue("R", element_id="r", drawn="step"))
        return graph

    alone = values(model())
    assert len(set(alone)) == 20

    graph = model()
    editing.rename(graph, "r", "Another")
    editing.add(graph, RandomValue("Second", drawn="step"))
    editing.add(graph, Constant("C"))
    assert values(graph) == alone

    saved = ModelSerialiser.to_dict(model(), run_settings(20))
    assert values(ModelSerialiser.from_dict(saved)[0]) == alone


# ── The cut ───────────────────────────────────────────────────────────────────

def test_cut_normal():
    values = drawn(100_000, distribution="normal", mean=10, sd=4, lowest=5, highest=12)
    assert 5 <= min(values) and max(values) <= 12
    assert sum(value < 5.001 or value > 11.999 for value in values) < 100
    assert np.mean(values) == pytest.approx(stats.truncnorm(-1.25, 0.5, 10, 4).mean(), rel=0.01)


@pytest.mark.parametrize("limits", [dict(lowest=5), dict(highest=5), dict(lowest=4.5, highest=5.5)])
@pytest.mark.parametrize("distribution", list(DISTRIBUTIONS)[:-2])
def test_every_distribution_can_be_cut(distribution, limits):
    values = drawn(2000, distribution=distribution, **DISTRIBUTIONS[distribution], **limits)
    assert min(values) >= limits.get("lowest", -math.inf) and max(values) <= limits.get("highest", math.inf)
    assert len(set(values)) == 2000


@pytest.mark.parametrize("limits", [dict(lowest=5), dict(highest=5), dict(lowest=12, highest=16), dict(highest=-20)])
def test_a_negative_skew_can_be_cut_on_each_side(limits):
    """Its values end at 16.67."""
    values = drawn(2000, distribution="pearson3", mean=10, sd=4, skew=-1.2, **limits)
    assert min(values) >= limits.get("lowest", -math.inf) and max(values) <= limits.get("highest", 16.67)
    assert len(set(values)) == 2000


@pytest.mark.parametrize("distribution, value", [("yes_no", {1}), ("table", {1, 5})])
def test_no_cut_where_it_does_not_apply(distribution, value):
    """Limits that were typed for another distribution."""
    kw = DISTRIBUTIONS[distribution] | dict(chance=1, lowest=7, highest=-7)
    assert set(drawn(100, distribution=distribution, **kw)) == value


# ── A spread of 0 ─────────────────────────────────────────────────────────────

NO_SPREAD = [
    *(dict(distribution=name, mean=3, sd=0, skew=1) for name in ("normal", "lognormal", "gamma", "gumbel", "pearson3")),
    dict(distribution="uniform", low=3, high=3), dict(distribution="triangular", low=3, likely=3, high=3),
    dict(distribution="table", values=[[3, 1]]),
]


@pytest.mark.parametrize("kw", NO_SPREAD, ids=lambda kw: kw["distribution"])
def test_without_a_spread_it_is_a_constant(kw):
    assert drawn(5, **kw) == [3] * 5
    if kw["distribution"] != "table":
        assert drawn(5, **kw, lowest=3, highest=9) == [3] * 5
        assert messages(**kw, lowest=4) == ["The distribution has no values above Lowest allowed (4)"]


@pytest.mark.parametrize("distribution", ["normal", "lognormal", "gamma", "gumbel", "pearson3"])
@pytest.mark.parametrize("sd", [1e-300, 1e-12, 1e-6])
def test_a_tiny_spread_is_nearly_a_constant(distribution, sd):
    values = drawn(200, distribution=distribution, mean=3, sd=sd, skew=1)
    assert values == pytest.approx([3] * 200, abs=20 * sd + 1e-14)


# ── What is refused ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("parameters, message", [
    (dict(distribution="uniform", low=3, high=2), "Low must not be above High"),
    (dict(distribution="triangular", low=3, likely=3, high=2), "Low must not be above High"),
    (dict(distribution="triangular", low=0, likely=9.1, high=9), "Most likely must be from Low to High"),
    (dict(distribution="triangular", low=0, likely=-1, high=9), "Most likely must be from Low to High"),
    (dict(distribution="lognormal", mean=0), "Mean must be above 0 for a log-normal distribution"),
    (dict(distribution="exponential", mean=0), "Mean must be above 0 for an exponential distribution"),
    (dict(distribution="gamma", mean=0), "Mean must be above 0 for a gamma distribution"),
    (dict(distribution="gamma", mean=-2, sd=0), "Mean must be above 0 for a gamma distribution"),
    (dict(distribution="normal", sd=-1), "Standard deviation must be 0 or more"),
    (dict(distribution="pearson3", skew=-math.inf), "Skew must be a number"),
    (dict(distribution="pearson3", mean=10, sd=4, skew=-2, lowest=14), "The distribution has no values above Lowest allowed (14)"),
    (dict(distribution="pearson3", mean=10, sd=4, skew=-2, lowest=15, highest=20),
     "The distribution has no values from Lowest allowed (15) to Highest allowed (20)"),
    (dict(distribution="pearson3", mean=10, sd=4, skew=2, highest=6), "The distribution has no values below Highest allowed (6)"),
    (dict(distribution="yes_no", chance=1.2), "Chance of yes must be from 0 to 1"),
    (dict(distribution="table", values=[]), "Values must have at least one row"),
    (dict(distribution="table", values=[[1, 0], [2, 0]]), "Values: At least one weight must be above 0"),
    (dict(distribution="table", values=[[1, 1], [2, -1]]), "Values, row 2: Weight must be 0 or more"),
    (dict(distribution="table", values=[[1, "a"]]), "Values, row 1: Weight must be a number"),
    (dict(distribution="table", values=[[1, math.nan]]), "Values, row 1: Weight must be a number"),
    (dict(distribution="table", values=[["", 1]]), "Values, row 1: Value needs a number"),
    (dict(distribution="normal", mean=math.nan), "Mean must be a number"),
    (dict(distribution="normal", lowest=3, highest=3), "Lowest allowed must be below Highest allowed"),
    (dict(distribution="normal", lowest=4, highest=3), "Lowest allowed must be below Highest allowed"),
    (dict(distribution="normal", mean=0, sd=1, lowest=50, highest=60),
     "The distribution has no values from Lowest allowed (50) to Highest allowed (60)"),
    (dict(distribution="uniform", low=0, high=1, lowest=1), "The distribution has no values above Lowest allowed (1)"),
    (dict(distribution="gamma", mean=1, sd=1, highest=0), "The distribution has no values below Highest allowed (0)"),
    (dict(distribution="normal", mean=1e308, sd=1e308), "The values would be too large to calculate with"),
    (dict(distribution="uniform", low=-1e308, high=1e308), "The values would be too large to calculate with"),
])
def test_refused_with_a_reason(parameters, message):
    assert messages(**parameters) == [message]


@pytest.mark.parametrize("size", [1e-300, 1e-150, 1e150, 1e290])
@pytest.mark.parametrize("ratio", [1e-200, 1e-9, 1, 1e9, 1e200])
def test_a_run_never_gets_a_value_that_is_no_number(size, ratio):
    """Either it is refused, or every value can be calculated with."""
    for distribution in ("normal", "lognormal", "gamma", "gumbel", "pearson3"):
        for skew in (1e-200, 1, 1e200, -1e-200, -1, -1e200):
            kw = dict(distribution=distribution, mean=size, sd=min(size * ratio, 1e308), skew=skew)
            if not messages(**kw):
                assert np.isfinite(drawn(100, **kw)).all(), kw


# ── What it is set to ─────────────────────────────────────────────────────────

SHOWN = {
    "uniform": {"low", "high"}, "triangular": {"low", "likely", "high"}, "exponential": {"mean"},
    "pearson3": {"mean", "sd", "skew"}, "yes_no": {"chance"}, "table": {"values"},
}


@EVERY
def test_each_distribution_has_only_its_own_fields(distribution):
    element = RandomValue("R", distribution=distribution)
    shown = {f.key for f in element.FIELDS if element.applies(f)}
    cut = set() if distribution in ("yes_no", "table") else {"lowest", "highest"}
    assert shown == {"distribution", "drawn", "units"} | cut | SHOWN.get(distribution, {"mean", "sd"})


def test_help_says_what_a_negative_skew_means():
    assert "Below 0" in next(f for f in RandomValue.FIELDS if f.key == "skew").help


def test_ports():
    element = RandomValue("R", units="mm")
    assert element.input_ports == {} and list(element.output_ports) == ["value"]
    assert element.output_ports["value"].units == "mm"


def test_help_explains_every_distribution():
    field = next(f for f in RandomValue.FIELDS if f.key == "distribution")
    explained = [name for part in re.findall(r"(?:^|\. )([^:.]+):", field.help, re.M) for name in part.split(", ")]
    assert explained == [label for _, label in field.options]


@pytest.mark.parametrize("kw, summary", [
    (dict(distribution="uniform", low=2, high=6), "uniform, 2 to 6"),
    (dict(distribution="triangular", low=0, high=9), "triangular, 0 to 9"),
    (dict(distribution="lognormal", mean=10, sd=4), "log-normal, mean 10"),
    (dict(distribution="pearson3", mean=2.5), "Pearson III, mean 2.5"),
    (dict(distribution="gumbel", mean=2.5), "Gumbel, mean 2.5"),
    (dict(distribution="yes_no", chance=0.3), "yes or no, 0.3"),
    (dict(distribution="table", values=ROWS), "2 values"), (dict(distribution="table", values=[[1, 1]]), "1 value"),
])
def test_summary(kw, summary):
    assert RandomValue("R", **kw).summary() == summary


@pytest.mark.parametrize("bad", [None, "x", [], [[1]], {}, 5, 10 ** 400, math.nan])
def test_a_damaged_file_is_refused_without_a_crash(bad):
    for field in RandomValue.FIELDS:
        for distribution in DISTRIBUTIONS:
            element = RandomValue("R", **{"distribution": distribution, field.key: bad})
            assert isinstance(element.summary(), str) and list(element.output_ports) == ["value"]
            element.validate()
    assert messages(distribution=bad)[0].startswith("Distribution must be one of: Uniform, ")


def test_only_two_elements_use_random_numbers():
    assert {name for name, cls in ELEMENT_TYPES.items() if cls.USES_RANDOM} == {"RandomValue", "RainGenerator"}


def test_in_a_run_of_the_app():
    values = run_element(RandomValue("R", low=3, high=4), {}, steps=30)["value"]
    assert len(set(values)) == 1 and 3 < values[0] < 4      # once per run, if nothing else is said
