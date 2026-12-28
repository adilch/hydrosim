"""What the text of a model and its settings holds."""
import json

from hydrosim.model import editing, snapshot
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant
from hydrosim.model.graph import ModelGraph


def test_the_description_is_in_the_state_and_not_in_the_numbers():
    graph, settings = ModelGraph(), SimulationSettings(0.0, 10.0, 1.0, "elapsed", None)
    editing.add(graph, Constant("Rain", 2.0))
    text = 'The dam in the "north",\nwith 2 creeks'
    plain, told = snapshot.take(graph, settings), snapshot.take(graph, settings, text)
    assert plain != told
    assert snapshot.description(plain) == "" and snapshot.description(told) == text
    assert snapshot.numbers(plain) == snapshot.numbers(told)
    assert json.loads(told)["metadata"] == {}       # which would hold the time of saving
    assert snapshot.take(*snapshot.restore(told), snapshot.description(told)) == told
    assert snapshot.take(*snapshot.restore(told)) == plain
