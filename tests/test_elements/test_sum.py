"""Sum: everything that is linked to it, added up."""
import random

import pytest

from hydrosim.model import editing, snapshot
from hydrosim.model.elements import Constant, Sum
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator
from tests.helpers import run_graph, run_settings


def model(values):
    """A Sum, with a Constant linked to it for each value."""
    graph, total = ModelGraph(), Sum("Total")
    graph.add_element(total)
    for n, value in enumerate(values, 1):
        constant = Constant(f"C{n}", value)
        graph.add_element(constant)
        editing.link(graph, constant.id, "value", total.id, f"in_{n}")
    return graph, total


def sources(graph, total):
    return {c.to_port_name: graph.get_element(c.from_element_id).name
            for c in graph.get_connections_to(total.id)}


@pytest.mark.parametrize("values", [[5], [1, 2.5, 4], [10, -30, 2]])
def test_sum(values):
    graph, total = model(values)
    assert run_graph(graph, run_settings(2), [(total, "total")]) == [[sum(values)] * 2]


def test_ports():
    total = Sum("Total", units="m³/d")
    assert {p.name: (p.units, p.required) for p in total.input_ports.values()} == {"in_1": ("m³/d", True)}
    assert {p.name: p.units for p in total.output_ports.values()} == {"total": "m³/d"}


def test_a_sum_of_nothing_is_reported():
    graph, total = model([])
    other = Sum("Other")
    graph.add_element(other)
    editing.link(graph, total.id, "total", other.id, "in_1")
    assert [e.message for e in ModelValidator(graph).validate_all()] == [
        "'Total' has unconnected required input port 'in_1'"]


def test_always_one_free_input():
    for count in range(4):
        graph, total = model([1] * count)
        assert list(total.input_ports) == [f"in_{n}" for n in range(1, count + 2)]
    assert [p.required for p in total.input_ports.values()] == [True, False, False, False]


def test_stops_at_20():
    graph, total = model(range(20))
    assert list(total.input_ports) == [f"in_{n}" for n in range(1, 21)]
    assert run_graph(graph, run_settings(1), [(total, "total")]) == [[190]]
    extra = Constant("Extra", 1)
    graph.add_element(extra)
    with pytest.raises(editing.EditError):
        editing.link(graph, extra.id, "value", total.id, "in_21")


def test_removing_the_first_link_closes_the_gap():
    graph, total = model([1, 2, 3])
    editing.delete(graph, [graph.get_element_by_name("C1").id])
    assert sources(graph, total) == {"in_1": "C2", "in_2": "C3"}
    assert list(total.input_ports) == ["in_1", "in_2", "in_3"]


def test_other_units_keep_the_links():
    graph, total = model([1, 2, 3])
    before = sources(graph, total)
    assert editing.set_parameters(graph, total.id, {"units": "ML/d"}) == []
    assert sources(graph, total) == before
    assert {name: port.units for name, port in total.input_ports.items()} == {
        f"in_{n}": "ML/d" for n in range(1, 5)}


@pytest.mark.parametrize("seed", range(5))
def test_links_open_in_any_order(seed):
    graph, total = model([1, 2, 3, 4, 5])
    data = ModelSerialiser.to_dict(graph, run_settings(1))
    random.Random(seed).shuffle(data["connections"])
    opened, settings, _ = ModelSerialiser.from_dict(data)
    again = opened.get_element(total.id)
    assert sources(opened, again) == sources(graph, total)
    assert list(again.input_ports) == list(total.input_ports)
    state = snapshot.take(opened, settings)
    assert snapshot.take(*snapshot.restore(state)) == state


def test_file_with_a_gap_and_a_number_too_high():
    graph, total = model([1, 2, 3])
    data = ModelSerialiser.to_dict(graph, run_settings(1))
    for link, port in zip(data["connections"], ("in_9", "in_21", "in_2")):
        link["to_port_name"] = port
    repairs = []
    opened, _, _ = ModelSerialiser.from_dict(data, repairs)
    assert repairs == ["The link C2.value → Total.in_21 is left out, since one of its ends does not exist."]
    assert sources(opened, total) == {"in_1": "C3", "in_2": "C1"}
    assert list(opened.get_element(total.id).input_ports) == ["in_1", "in_2", "in_3"]
