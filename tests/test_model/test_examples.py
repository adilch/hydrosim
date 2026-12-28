"""Pins the results of the example models, so later changes cannot alter them unnoticed."""
from itertools import combinations

import pytest

from hydrosim.engine.runner import SimulationRunner
from hydrosim.gui import examples
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import series_of

EXAMPLES = {   # (element, output): (sum over the run, last value). Of several runs it is the median
    examples.FOLDER / "Hawkesbury_Water_Balance_2020.hydrosim": {
        ("SoilMoisture", "storage"): (70834.925, 200.0),
        ("SoilMoisture", "overflow"): (443.9, 0.29),
        ("ShallowGroundwater", "storage"): (37490.255, 63.24),
        ("Daily_Rainfall", "value"): (998.0, 5.8),
    },
    examples.FOLDER / "BlueMountains_Reservoir_2020.hydrosim": {
        ("BlueReservoir", "volume"): (17537882811.710571, 49969190.0),
        ("BlueReservoir", "overflow"): (68215447.156035, 0.0),
        ("BlueReservoir", "level"): (78288.319303, 214.991197),
        ("Daily_Rainfall", "value"): (1562.1, 0.0),
    },
    examples.FOLDER / "simple_water_balance.hydrosim": {
        ("SoilMoisture", "storage"): (52885.8, 150.0),
    },
    examples.FOLDER / "water_supply_system.hydrosim": {
        ("Dam", "storage"): (952376.6447317355, 2957.410679899519),
    },
}
# From before the elements for water supply and several runs, and saved as they always were
OLD_EXAMPLES = [path for path in EXAMPLES if path.stem != "water_supply_system"]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_results_are_unchanged(path):
    graph, settings, _ = ModelSerialiser.load(path)
    results = SimulationRunner(graph, settings).run()
    for (name, port), (total, last) in EXAMPLES[path].items():
        series = series_of(results, name, port)
        assert series.sum() == pytest.approx(total, rel=1e-8)
        assert series[-1] == pytest.approx(last, rel=1e-6, abs=1e-9)


def test_every_file_of_the_folder_is_an_example():
    """All of them are in the menu, and the results of all are pinned here."""
    files = set(examples.FOLDER.iterdir())
    assert files == set(examples.EXAMPLES.values()) and files == set(EXAMPLES)


def test_every_example_has_its_file_and_its_sentence():
    assert list(examples.ABOUT) == list(examples.EXAMPLES)
    for name, path in examples.EXAMPLES.items():
        assert path.is_file(), name
        sentence = examples.ABOUT[name]
        assert 0 < len(sentence) <= 90 and not sentence.endswith("."), name


def test_first_example_is_laid_out():
    """No card covers another."""
    path = next(path for path in EXAMPLES if path.stem == "simple_water_balance")
    graph, _, _ = ModelSerialiser.load(path)
    for one, other in combinations(graph.elements.values(), 2):
        dx, dy = (a - b for a, b in zip(one.position, other.position))
        assert abs(dx) >= 200 or abs(dy) >= 140, (one.name, other.name)
