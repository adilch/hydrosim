"""Where Tidy up puts the elements of a model, without a window."""
import random
import time
from itertools import combinations

import pytest

from hydrosim.model import editing, snapshot
from hydrosim.model.base import Connection
from hydrosim.model.elements import Constant, Expression, Lag, Sum, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.layout import all_in_one_place, tidy
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import set_formula
from tests.test_model.test_examples import EXAMPLES

HAWKESBURY = next(path for path in EXAMPLES if path.stem == "Hawkesbury_Water_Balance_2020")


def model(names, links="", at=None):
    """
    A model with an element for each letter, which is a chart if it is a capital one. `links` are
    pairs such as "ab bc". They are put in without the checks of the graph, so any loop is
    possible, as the places depend on nothing but which elements a link joins. `at` has the places,
    else they stand below each other in their order.
    """
    graph = ModelGraph()
    for n, name in enumerate(names):
        kind = TimeHistoryResult if name.isupper() else Sum
        graph.add_element(kind(name, position=(at or {}).get(name, (0.0, 100.0 * n))))
    ids = {one.name: one.id for one in graph.elements.values()}
    for source, target in links.split():
        link = Connection("", ids[source], "total", ids[target], "in_1")
        graph._connections[link.id] = link
    return graph


def same_sizes(graph, width=160.0, height=40.0):
    return dict.fromkeys(graph.elements, (width, height))


def tidied(graph, sizes=None):
    """The place of each element by its name."""
    places = tidy(graph, sizes or same_sizes(graph))
    assert places.keys() == graph.elements.keys()
    return {graph.get_element(element_id).name: place for element_id, place in places.items()}


def columns(graph, sizes=None):
    """The names in each column from top to bottom, the columns from left to right."""
    places = tidied(graph, sizes)
    return [sorted((name for name in places if places[name][0] == x), key=lambda name: places[name][1])
            for x in sorted({x for x, _ in places.values()})]


def letters(graph):
    return " ".join("".join(column) for column in columns(graph))


def random_model(seed, count=30):
    """With loops, links to itself, links side by side, charts, and elements without links, at places off the grid."""
    chance = random.Random(seed)
    graph  = ModelGraph()
    for n in range(count):
        kind = chance.choice([Sum, Sum, WaterStore, Constant, TimeHistoryResult])
        graph.add_element(kind(f"E{n}", position=(chance.uniform(-900, 900), chance.uniform(-900, 900))))
    ids     = list(graph.elements)
    sources = [id_ for id_, one in graph.elements.items() if not isinstance(one, TimeHistoryResult)]
    for _ in range(chance.randint(0, 2 * count)):
        link = Connection("", chance.choice(sources), "value", chance.choice(ids), "in_1")
        graph._connections[link.id] = link
    sizes = {id_: (float(chance.choice([120, 140, 160, 180])), 40.0) for id_ in ids}
    return graph, sizes


def assert_no_two_touch(places, sizes):
    for one, other in combinations(places, 2):
        (x, y), (width, height) = places[one], sizes[one]
        (u, v), (wide, high)    = places[other], sizes[other]
        assert x + width < u or u + wide < x or y + height < v or v + high < y


def corner(places):
    return min(x for x, _ in places.values()), min(y for _, y in places.values())


# ── Columns ───────────────────────────────────────────────────────────────────

def test_the_hawkesbury_model():
    graph, _, _ = ModelSerialiser.load(HAWKESBURY)
    assert tidied(graph) == {
        "Daily_Rainfall": (60, 200), "RunoffCoeff": (60, 260), "PET": (60, 320), "GW_Baseflow": (60, 380),
        "RunoffRate": (300, 260), "ActualET": (300, 320),
        "NetSoilInflow": (540, 300),
        "SoilMoisture": (780, 300),
        "ShallowGroundwater": (1020, 360),
        "SoilMoisture_Plot": (1260, 260), "Groundwater_Plot": (1260, 320),
    }


def test_a_chain():
    assert letters(model("abcde", "ab bc cd de")) == "a b c d e"
    assert letters(model("edcba", "ab bc cd de")) == "a b c d e"


def test_an_element_stands_right_of_the_later_of_its_sources():
    assert letters(model("abcd", "ab bc ad cd")) == "a b c d"


def test_two_stores_that_feed_each_other():
    """The link back to the one that was added first does not count."""
    for first, second in ("Upper", "Lower"), ("Lower", "Upper"):
        graph = ModelGraph()
        one, other = WaterStore(first), WaterStore(second)
        editing.add(graph, one)
        editing.add(graph, other)
        editing.link(graph, one.id, "overflow", other.id, "inflow")
        editing.link(graph, other.id, "overflow", one.id, "inflow")
        assert columns(graph) == [[first], [second]]


def test_a_loop_of_three_formulas_through_a_lag():
    graph = ModelGraph()
    for new in (Expression("A", "1"), Expression("B", "A + 1"), Expression("C", "B + 1"), Lag("Before")):
        editing.add(graph, new)
    ids = {one.name: one.id for one in graph.elements.values()}
    editing.link(graph, ids["C"], "value", ids["Before"], next(iter(graph.get_element(ids["Before"]).input_ports)))
    set_formula(graph, ids["A"], "Before + 1")
    assert len(graph.connections) == 4
    assert columns(graph) == [["A"], ["B"], ["C"], ["Before"]]


def test_each_of_several_loops_loses_one_link():
    """Two loops through the same element, and one within another."""
    assert letters(model("abcde", "ab bc ca ad de ea")) == "a bd ce"
    assert letters(model("abcd", "ab bc cd da cb")) == "a b c d"


def test_a_loop_is_walked_from_the_element_that_was_added_first():
    assert letters(model("abcd", "da ab bc ca")) == "d a b c"
    assert letters(model("cabd", "ab bc cd ca")) == "c ad b"


def test_charts_stand_in_one_last_column():
    """
    Also X, which shows an element of the first column, and Z, which has no link. The lane of a
    runs below b and c, so X stands below Y.
    """
    assert letters(model("aXbcYZ", "ab bc aX cY")) == "a b c YXZ"
    assert letters(model("XY")) == "XY"
    assert letters(model("aX")) == "a X"


def test_elements_without_links_stand_at_the_bottom_of_the_first_column():
    """From top to bottom as they are now. One that is linked to a chart alone is none of them."""
    at = {"p": (0, 0), "q": (500, -100), "a": (0, 300), "b": (0, 200), "c": (0, 100), "X": (0, 0)}
    assert letters(model("pqabcX", "ab cX", at)) == "caqp b X"


def test_several_links_between_two_elements_count_once():
    """Also for the order: b and c have the same sources, so they stay as they are."""
    assert letters(model("stbc", "sb tb sc tc")) == "st bc"
    assert letters(model("stbc", "sb tb tb tb sc tc")) == "st bc"
    assert letters(model("stbc", "sb tb sc sc sc tc")) == "st bc"


def test_a_link_from_an_element_to_itself_does_not_count():
    assert letters(model("ab", "aa ab bb")) == "a b"
    assert letters(model("abc", "aa bc")) == "ba c"     # a has no other link


def test_one_element_and_none():
    assert tidied(model("a", at={"a": (33.0, -47.0)})) == {"a": (40, -40)}
    assert tidy(ModelGraph(), {}) == {}


# ── Rows ──────────────────────────────────────────────────────────────────────

def test_a_column_is_in_the_order_of_the_middle_of_the_sources():
    assert letters(model("abcxyz", "az by cx")) == "abc zyx"
    # x between a and c, y at b, which is the same height: as they stand now
    assert letters(model("abcxy", "ax cx by")) == "abc xy"
    assert letters(model("abcyx", "ax cx by")) == "abc yx"
    # The middle of a, b and d is above that of c
    assert letters(model("abcdxy", "cx ay by dy")) == "abcd yx"


def test_the_order_follows_the_new_rows_of_the_sources():
    """c and d change their order, and so do those that they lead to."""
    assert letters(model("abcdxy", "ad bc cx dy")) == "ab dc yx"


def test_only_sources_further_to_the_left_count():
    """The link back from z, which is at the bottom, does not pull a down."""
    at = {"a": (0, 0), "b": (0, 50), "y": (0, 100), "z": (0, 900)}
    assert letters(model("abyz", "az by za", at)) == "ab zy"


def test_with_the_same_height_the_one_added_first_is_above():
    at = {"b": (0, 0), "a": (300, 0), "c": (100, 0)}
    assert letters(model("bac", "", at)) == "bac"
    assert letters(model("cab", "", at)) == "cab"


# ── Lanes: room for links that pass a column ──────────────────────────────────

def test_a_link_that_passes_a_column_runs_clear_of_its_card():
    """From a to c it is a straight line, between b and the lane below b."""
    places = tidied(model("abc", "ab bc ac"))
    assert places == {"a": (0, 40), "b": (240, 0), "c": (480, 40)}
    middle, top = places["a"][1] + 20, places["b"][1]
    assert middle == places["c"][1] + 20
    assert middle <= top - 10 or middle >= top + 40 + 10


def test_a_source_has_one_lane_in_a_column_for_all_its_links():
    """With three lanes, the column of a would be the highest, and a at its top."""
    places = tidied(model("saXYZ", "sa sX sY sZ"))
    assert {name: y for name, (_, y) in places.items()} == {"s": 60, "a": 40, "X": 0, "Y": 60, "Z": 120}


def test_a_lane_makes_no_column_wider_and_has_no_place():
    graph = model("abcd", "ab bc cd ad")
    sizes = {id_: (width, 40.0) for id_, width in zip(graph.elements, (180.0, 120.0, 140.0, 160.0))}
    places = tidy(graph, sizes)
    assert list(places) == list(graph.elements)
    assert [x for x, _ in places.values()] == [0, 260, 460, 680]


def test_a_link_that_closes_a_loop_has_no_lane():
    assert tidied(model("abcd", "ab bc cd da")) == tidied(model("abcd", "ab bc cd"))


def test_a_card_is_in_the_order_of_the_lane_beside_it():
    """The lane of p runs below t, so u, from x and p, stands below v, though p itself is above t."""
    graph = model("apxyzwtuv", "ax ay az aw at xu pu zv")
    assert letters(graph) == "ap xyzwt vu"
    places = tidied(graph)
    assert places["p"][1] < places["t"][1]


def test_the_corner_stays_also_below_a_lane():
    """The lane of p is the top of the highest column."""
    places = tidied(model("paxyzu", "ax ay az xu pu"))
    assert places == {"p": (0, 0), "a": (0, 60), "x": (240, 0), "y": (240, 60), "z": (240, 120), "u": (480, 20)}


# ── Places ────────────────────────────────────────────────────────────────────

def test_the_distances():
    """80 px behind the widest card of a column, and 20 px between two cards of it."""
    graph = model("abcd", "ac bd")
    sizes = {id_: (width, 40.0) for id_, width in zip(graph.elements, (120.0, 180.0, 140.0, 120.0))}
    assert tidied(graph, sizes) == {"a": (0, 0), "b": (0, 60), "c": (260, 0), "d": (260, 60)}


def test_the_columns_are_centred_on_the_highest():
    places = tidied(model("abcdexyz", "ax bx cy dy ey xz"))
    assert [places[name][1] for name in "abcde"] == [0, 60, 120, 180, 240]
    assert [places[name][1] for name in "xy"] == [80, 140]      # 90 and 150 are not on the grid
    assert places["z"] == (480, 120)
    # The highest one need not be the first
    places = tidied(model("abcd", "ab ac ad"))
    assert places["a"][1] == 60 and [places[name][1] for name in "bcd"] == [0, 60, 120]


def test_cards_of_any_size():
    """The places are on the grid all the same, and at least as far apart."""
    graph = model("abc", "ac")
    sizes = {id_: size for id_, size in zip(graph.elements, ((133.0, 47.0), (90.5, 40.0), (100.0, 40.0)))}
    places = tidied(graph, sizes)
    assert places == {"a": (0, 0), "b": (0, 80), "c": (220, 40)}


def assert_the_rules_hold(graph, sizes):
    """On the grid, apart, at the old corner, the same the second time, and the model is not changed by it."""
    before = [(one.id, one.position) for one in graph.elements.values()], list(graph.connections)
    places = tidy(graph, sizes)
    assert ([(one.id, one.position) for one in graph.elements.values()], list(graph.connections)) == before
    assert places.keys() == graph.elements.keys()
    assert all(x % 20 == y % 20 == 0 for x, y in places.values())
    assert_no_two_touch(places, sizes)
    was, now = corner({one.id: one.position for one in graph.elements.values()}), corner(places)
    assert abs(now[0] - was[0]) <= 10 and abs(now[1] - was[1]) <= 10
    editing.move(graph, places)
    assert tidy(graph, sizes) == places


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
@pytest.mark.parametrize("width", [120.0, 180.0])
def test_the_examples(path, width):
    graph, _, _ = ModelSerialiser.load(path)
    assert_the_rules_hold(graph, same_sizes(graph, width))


@pytest.mark.parametrize("seed", range(50))
def test_any_model(seed):
    assert_the_rules_hold(*random_model(seed))


def test_the_graph_is_not_changed():
    graph, settings, _ = ModelSerialiser.load(HAWKESBURY)
    before = snapshot.take(graph, settings)
    tidy(graph, same_sizes(graph))
    assert snapshot.take(graph, settings) == before


@pytest.mark.parametrize("seed", range(10))
def test_neither_ids_nor_the_order_of_the_links_count(seed):
    graph, sizes = random_model(seed)
    chance = random.Random(seed)
    other, new_ids = ModelGraph(), {}
    for old_id, one in graph.elements.items():
        copy = type(one)(one.name, position=one.position, element_id=f"{chance.random()}")
        new_ids[old_id] = copy.id
        other.add_element(copy)
    links = list(graph.connections.values())
    chance.shuffle(links)
    for link in links:
        same = Connection("", new_ids[link.from_element_id], "value", new_ids[link.to_element_id], "in_1")
        other._connections[same.id] = same
    places = tidy(other, {new_ids[old_id]: size for old_id, size in sizes.items()})
    assert places == {new_ids[old_id]: place for old_id, place in tidy(graph, sizes).items()}


def test_200_elements_with_loops_take_under_a_second():
    graph, sizes = random_model(1, count=200)
    start = time.perf_counter()
    tidy(graph, sizes)
    assert time.perf_counter() - start < 1


def test_a_chain_longer_than_python_can_call_functions():
    graph = ModelGraph()
    names = [f"E{n}" for n in range(1500)]
    for name in names:
        graph.add_element(Sum(name, element_id=name))
    for source, target in zip(names, [*names[1:], names[0]]):
        graph._connections[source] = Connection(source, source, "total", target, "in_1")
    assert tidy(graph, same_sizes(graph)) == {name: (240 * n, 0) for n, name in enumerate(names)}


# ── All in one place ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("places, expected", [
    ([], False),
    ([(0, 0)], False),
    ([(0, 0), (0, 0)], True),
    ([(70.5, -20), (70.5, -20), (70.5, -20)], True),
    ([(0, 0), (0.9, -0.05), (0.4, 0.9)], True),
    ([(0, 0), (1, 0)], False),
    ([(0, 0), (0, -1)], False),
    ([(0, 0), (0, 0), (300, 0)], False),
    ([(0, 0), (0.6, 0), (1.2, 0)], False),
])
def test_all_in_one_place(places, expected):
    graph = ModelGraph()
    for n, place in enumerate(places):
        graph.add_element(Constant(f"C{n}", position=place))
    assert all_in_one_place(graph) is expected
