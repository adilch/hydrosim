"""Model snapshots and the undo history."""
import pytest

from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant, Expression, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.history import History
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_model.test_examples import EXAMPLES


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_round_trip(path):
    graph, settings, _ = ModelSerialiser.load(path)
    state = snapshot.take(graph, settings)
    assert snapshot.take(*snapshot.restore(state)) == state


def _linked_model():
    """Rain → Runoff → Chart, and an unused constant Area."""
    graph, settings = ModelGraph(), SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
    for element in (Constant("Rain", 2.0), Constant("Area", 5.0),
                    Expression("Runoff", "Rain * 2"), TimeHistoryResult("Chart")):
        editing.add(graph, element)
    runoff, chart = (graph.get_element_by_name(n) for n in ("Runoff", "Chart"))
    editing.link(graph, runoff.id, "value", chart.id, "series_1")
    return graph, settings


def _move(graph, settings):
    editing.move(graph, {graph.get_element_by_name("Rain").id: (40.0, 50.0)})


def _describe(graph, settings):
    graph.get_element_by_name("Rain").description = "Daily rain"


def _retitle_chart(graph, settings):
    graph.get_element_by_name("Chart").title = "Flows"


def _add_chart(graph, settings):
    editing.add(graph, TimeHistoryResult("Other"))


def _change_constant(graph, settings):
    graph.get_element_by_name("Rain").value = 3.0


def _change_link(graph, settings):
    area, chart = (graph.get_element_by_name(n) for n in ("Area", "Chart"))
    editing.link(graph, area.id, "value", chart.id, "series_2")


def _change_name(graph, settings):
    editing.rename(graph, graph.get_element_by_name("Area").id, "Catchment")


def _change_end_time(graph, settings):
    settings.end_time += 1


@pytest.mark.parametrize("change, counts", [
    (_move, False), (_describe, False), (_retitle_chart, False), (_add_chart, False),
    (_change_constant, True), (_change_link, True), (_change_name, True),
    (_change_end_time, True),
], ids=lambda v: getattr(v, "__name__", ""))
def test_numbers(change, counts):
    graph, settings = _linked_model()
    before = snapshot.take(graph, settings)
    change(graph, settings)
    after = snapshot.take(graph, settings)
    assert after != before
    assert (snapshot.numbers(after) != snapshot.numbers(before)) is counts


def test_history():
    history = History("a")
    assert not history.can_undo and not history.can_redo
    assert history.record("b") and history.record("c")
    assert history.undo() == "b"
    assert history.undo() == "a"
    assert history.current == "a"
    assert not history.can_undo
    assert history.redo() == "b"
    assert history.record("b") is False
    assert history.can_redo
    assert history.record("d")
    assert not history.can_redo
    assert history.undo() == "b"


def test_history_keeps_100_steps():
    history = History("0")
    for n in range(1, 151):
        history.record(str(n))
    undone = 0
    while history.can_undo:
        history.undo()
        undone += 1
    assert undone == 100
    assert history.current == "50"


def test_round_trip_with_whole_number_settings():
    state = snapshot.take(ModelGraph(), SimulationSettings(0, 365, 1, "elapsed", None))
    assert snapshot.take(*snapshot.restore(state)) == state


def _store_model(initial, lower, upper):
    graph = ModelGraph()
    graph.add_element(WaterStore("Soil", initial, lower, upper, element_id="soil"))
    return graph, SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)


def test_equal_numbers_give_equal_states():
    whole = snapshot.take(*_store_model(80, 0, 150))
    decimal = snapshot.take(*_store_model(80.0, 0.0, 150.0))
    assert whole == decimal
    assert snapshot.numbers(whole) == snapshot.numbers(decimal)


def test_saved_file_keeps_whole_numbers(tmp_path):
    graph, settings = _store_model(80, 0, 150)
    snapshot.take(graph, settings)
    path = tmp_path / "model.hydrosim"
    ModelSerialiser.save(graph, settings, path)
    text = path.read_text(encoding="utf-8")
    for line in ('"initial_storage": 80,', '"lower_bound": 0,', '"upper_bound": 150,'):
        assert line in text
