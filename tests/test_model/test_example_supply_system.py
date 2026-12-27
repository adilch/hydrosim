"""The example of a water supply system: how it opens, its water balance, and what its runs show."""
import json
from datetime import date
from itertools import combinations
from pathlib import Path

import numpy as np
import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.model import editing
from hydrosim.model.elements import (
    LookupTable, Pool, RainGenerator, Routing, RunningTotal, Selector, Splitter, Sum, Switch,
    TimeHistoryResult,
)
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator

PATH = Path(__file__).resolve().parents[2] / "hydrosim/resources/examples/water_supply_system.hydrosim"

INTO_THE_SYSTEM = [("Runoff", "value"), ("Spring", "value"), ("Borehole", "value")]
OUT_OF_IT = [("Network", "Houses"), ("Network", "Industry"), ("Network", "remainder"),
             ("Dam", "River"), ("Dam", "Farm"), ("Dam", "overflow")]
WATER_IN_IT = [("Dam", "storage"), ("Creek", "in_transit")]
AT_THE_START = 2000.0       # ML, all of it in the dam
OTHERS = [("Rain", "value"), ("Shortage", "total"), ("Pump", "on"), ("Farm_need", "value")]


@pytest.fixture(scope="module")
def runs():
    """What every run gives, a row for each of them, by element and output."""
    graph, settings, _ = ModelSerialiser.load(PATH)
    wanted = [*INTO_THE_SYSTEM, *OUT_OF_IT, *WATER_IN_IT, *OTHERS]
    for n, (name, output) in enumerate(wanted):
        if n % 8 == 0:      # only what a chart shows is recorded, and it takes 8 series
            chart = TimeHistoryResult(f"More_{n}")
            editing.add(graph, chart)
        editing.link(graph, graph.get_element_by_name(name).id, output, chart.id, f"series_{n % 8 + 1}")
    results = SimulationRunner(graph, settings).run()
    assert results.is_complete
    return {(name, output): results.get_runs(graph.get_element_by_name(name).id, output)
            for name, output in wanted}


def test_it_opens_without_a_complaint():
    repairs = []
    graph, settings, _ = ModelSerialiser.load(PATH, repairs)
    assert repairs == []
    assert (settings.start_date, settings.n_steps, settings.dt) == (date(2020, 7, 1), 365, 1.0)
    assert (settings.runs, settings.seed) == (100, 1)
    assert ModelValidator(graph).validate_all(settings) == []
    assert ModelValidator(graph).get_warnings(settings) == []       # none about a loop either
    assert {RainGenerator, Routing, Sum, Pool, LookupTable, Selector, Switch, Splitter, RunningTotal} <= {
        type(element) for element in graph.elements.values()}


def test_it_is_laid_out_in_columns_and_rows():
    graph, _, _ = ModelSerialiser.load(PATH)
    places = [element.position for element in graph.elements.values()]
    assert len(set(places)) == len(places)
    for lines, apart in zip(zip(*places), (260, 200)):
        assert min(abs(a - b) for a, b in combinations(set(lines), 2)) >= apart


def test_saving_it_changes_nothing(tmp_path):
    ModelSerialiser.save(*ModelSerialiser.load(PATH)[:2], tmp_path / "saved.hydrosim")
    before, after = (json.loads(path.read_text(encoding="utf-8")) for path in (PATH, tmp_path / "saved.hydrosim"))
    assert before.pop("metadata") and after.pop("metadata")
    assert before == after


def test_no_water_is_created_or_lost(runs):
    """In every step what goes into the system leaves it, or is in the dam or the creek after it."""
    going_in, leaving, held = (
        sum(runs[key] for key in keys) for keys in (INTO_THE_SYSTEM, OUT_OF_IT, WATER_IN_IT))
    assert going_in.shape == (100, 365)
    held   = np.insert(held, 0, AT_THE_START, axis=1)
    missed = going_in - leaving - np.diff(held)     # a step is a day
    wrong  = np.argwhere(~(np.abs(missed) <= 1e-9 * np.maximum(going_in, leaving)))
    assert not len(wrong), "Run {}, step {}: {} ML of {} ML are missing".format(
        *wrong[0], missed[tuple(wrong[0])], going_in[tuple(wrong[0])])


def test_the_numbers_are_unchanged(runs):
    stored, short = (runs[key][:, -1] for key in (("Dam", "storage"), ("Shortage", "total")))
    assert np.median(stored) == pytest.approx(2957.410679899519, rel=1e-9)
    assert np.median(short) == 0
    assert short.max() == pytest.approx(682.7528906988904, rel=1e-9)    # the largest of all runs


def test_only_dry_years_run_short(runs):
    """
    That is what the example is there to show: in a usual year everybody gets what they ask for.
    In a dry one the farm is cut, then the borehole starts, and still some water is missing.
    """
    short     = runs["Shortage", "total"][:, -1] > 0
    pump_days = runs["Pump", "on"].sum(axis=1)
    cut_days  = (runs["Farm_need", "value"] < runs["Farm_need", "value"].max()).sum(axis=1)
    rain      = runs["Rain", "value"].sum(axis=1)
    usual     = np.argsort(np.abs(rain - np.median(rain)))[:20]
    assert not short[usual].any() and np.median(cut_days[usual]) <= 2
    assert 8 <= short.sum() <= 15
    assert (pump_days[short] > 0).all() and (cut_days >= pump_days).all()
    assert np.median(rain[short]) < np.median(rain)
