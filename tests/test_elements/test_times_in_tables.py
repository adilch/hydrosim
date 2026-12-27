"""
The times in the rows of a table that is read step by step: a Time Series with Step, and a
Lookup Table with the days since the start and the previous value. They count like all other
typed times, so that a row at 0.0417 is the one of 1:00.
"""
import pytest

from hydrosim.model import editing
from hydrosim.model.base import InterpolationType, SimulationSettings
from hydrosim.model.elements import LookupTable, TimeSeries
from hydrosim.model.graph import ModelGraph
from tests.helpers import run_graph

DAY = 24 * 3600     # seconds


def time_series(rows):
    return TimeSeries("Table", data=[list(row) for row in rows])


def lookup_table(rows):
    """Its rows can be in any order."""
    return LookupTable("Table", read_with="elapsed", between="previous", points=[list(row) for row in rows[::-1]])


BOTH = pytest.mark.parametrize("table", [time_series, lookup_table])


def read(element, steps, dt, start=0.0, end=None):
    """What the table gives in each step."""
    graph = ModelGraph()
    graph.add_element(element)
    settings = SimulationSettings(start, start + steps * dt if end is None else end, dt, "elapsed", None)
    assert settings.n_steps == steps
    (values,) = run_graph(graph, settings, [(element, "value")])
    return values


def rows(times, decimals):
    return [[round(time, decimals), number] for number, time in enumerate(times)]


# ── Rounded times are taken as meant ──────────────────────────────────────────

@BOTH
@pytest.mark.parametrize("a_day", [1, 2, 3, 4, 6, 8, 12, 24, 48])
@pytest.mark.parametrize("decimals", [4, 5, 6, 9])
def test_every_row_is_read_in_its_step(table, a_day, decimals):
    """Hours, half hours, and what is made up of them. In 1:00 and 4:00 the typed time is the later one."""
    steps = 40 * a_day
    data  = rows((step / a_day for step in range(steps)), decimals)
    assert read(table(data), steps, 1 / a_day) == list(range(steps))


@BOTH
def test_a_time_step_typed_like_the_rows(table):
    assert read(table([[0, 1], [0.0417, 2], [0.0833, 3], [0.125, 4], [0.1667, 5]]), 5, 0.0417, end=0.2083) == [1, 2, 3, 4, 5]


@BOTH
@pytest.mark.parametrize("parts", range(1, 25))
def test_an_equal_part_of_a_day(table, parts):
    assert read(table([[0, 1], [round(1 / parts, 4), 2]]), 3, 1 / parts) == [1, 2, 2]


@BOTH
@pytest.mark.parametrize("start, end", [
    (0.0417, 2.0417), (0.3333, 2.3333), (0.6667, 2.6667), (10.7083, 12.7083), (1.5, 3.5), (3, 5), (0.041667, 2.041667)])
def test_a_run_that_starts_later(table, start, end):
    """Rows before the start are over, but the last of them holds until the next one."""
    hours = range(320)
    first = round(start * 24)
    assert read(table(rows((hour / 24 for hour in hours), 4)), 48, 1 / 24, start, end) == list(range(first, first + 48))
    every_third = [row for row in rows((hour / 24 for hour in hours), 4) if row[1] % 3 == 0]
    assert read(table(every_third), 48, 1 / 24, start, end) == [hour - hour % 3 for hour in range(first, first + 48)]


@BOTH
@pytest.mark.parametrize("start, dt", [(0.0556, 1), (0.0556, 1 / 24), (0.1111, 0.5), (0.0556, 0.25)])
def test_rows_that_are_typed_like_the_start(table, start, dt):
    """0.0556 is 1/18, and 1.0556 a day after it."""
    data = [[round(start + day, 4), day] for day in range(20)]
    a_day = round(1 / dt)
    assert read(table(data), 10 * a_day, dt, start, start + 10) == [step // a_day for step in range(10 * a_day)]


@BOTH
def test_a_start_that_stands_for_nothing(table):
    """
    0.0104 is 0:15, but exact_time() does not know it. So all steps begin a little too early, and
    a row that was rounded down is only on time if it stays where it was typed. The rows of 1:00,
    1:15 and 1:30 are late, as they were typed too late.
    """
    data = rows(((quarter + 1) / 96 for quarter in range(8)), 4)
    assert [time for time, _ in data] == [0.0104, 0.0208, 0.0312, 0.0417, 0.0521, 0.0625, 0.0729, 0.0833]
    assert read(table(data), 8, 1 / 96, 0.0104) == [0, 1, 2, 2, 3, 4, 6, 7]
    # Six decimals are too exact for these steps
    data = rows(((quarter + 1) / 96 for quarter in range(8)), 6)
    assert read(table(data), 8, 1 / 96, 0.0104) == [0, 0, 1, 2, 3, 4, 5, 6]


@BOTH
@pytest.mark.parametrize("minutes", [0, 1, 7, 15, 45, 60, 90, 100, 160, 725, 1425, 1439])
def test_rows_that_are_whole_days_after_the_start(table, minutes):
    """Typed like the start, they are always on time, also if nobody knows what it stands for."""
    start = round(minutes / 1440, 4)
    data  = [[round(minutes / 1440 + day, 4), day] for day in range(20)]
    for a_day in (1, 4, 24, 96):
        given = read(table(data), 20 * a_day, 1 / a_day, start)
        assert given == [step // a_day for step in range(20 * a_day)], (start, a_day)


@BOTH
def test_steps_that_are_not_part_of_a_day(table):
    """A row on each step of 0.0001 days. 0.0833 stays its own step, and does not become 1/12."""
    assert read(table(rows((step / 10_000 for step in range(10_000)), 4)), 10_000, 0.0001) == list(range(10_000))


@BOTH
def test_data_every_5_seconds_with_five_decimals(table):
    """0.05885 is 5085 seconds, and not 1/17: that would be 0.05882 with five decimals."""
    data = rows(((3600 + 5 * step) / 86_400 for step in range(17_280)), 5)
    assert read(table(data), 17_280, 5 / 86_400, 0.0417) == list(range(17_280))


def test_a_row_that_is_as_far_from_a_step_as_it_looks_ahead():
    """
    Data every 3 seconds from 1:00 on, and a start that was typed as 0.0417, 2.9 seconds later.
    Then the last digit of the sum of time, tolerance and start decides for many rows. In
    another order 94 more steps would read the row after their own.
    """
    data  = rows(((3600 + 3 * step) / DAY for step in range(28_801)), 6)
    given = read(time_series(data), 28_800, 3 / DAY, 0.0417, 1.0417)
    assert {value - step for step, value in enumerate(given)} == {0, 1}
    assert sum(value != step for step, value in enumerate(given)) == 3693


def test_a_row_is_moved_by_half_of_its_last_decimal_at_the_most():
    settings = SimulationSettings(0, 1, 1 / 24, "elapsed", None)
    assert settings.exact_points([0.04169, 0.05885, 0.14286]) == [0.04169, 0.05885, 1 / 7]
    assert settings.exact_points([0.0417, 0.1429, 0.7083]) == [1 / 24, 1 / 7, 0.7083]


@pytest.mark.parametrize("start", [0, 0.0104, 0.0417, 0.0556, 0.1111, 0.5, 0.9583, 10.0833])
def test_no_row_comes_later_than_it_was_typed(start):
    settings = SimulationSettings(start, start + 10, 1 / 96, "elapsed", None)
    for decimals, a_day in (4, 10_000), (5, 20_000), (4, 1440), (5, 1440), (6, 1440):
        typed = [round(n / a_day, decimals) for n in range(-a_day, 3 * a_day)]
        exact = settings.exact_points(typed)
        assert exact == sorted(exact) and all(a <= b for a, b in zip(exact, typed, strict=True))


@BOTH
def test_times_before_day_0(table):
    data = [[-0.0833, 1], [-0.0417, 2], [0, 3], [0.0417, 4]]
    assert read(table(data), 4, 1 / 24, -0.0833, 0.0833) == [1, 2, 3, 4]
    assert read(table([[-5, 1], [-0.0417, 2], [0.5, 3]]), 4, 0.25) == [2, 2, 3, 3]


@BOTH
def test_two_rows_of_the_same_time(table):
    """The later one holds, as it does with every other row that comes between two steps."""
    for first, second in ((0.04167, 0.0417), (0.041667, 0.0417), (0.041666, 0.0417), (0.0416, 0.0417)):
        assert read(table([[0, 1], [first, 9], [second, 3], [0.0833, 4]]), 4, 1 / 24) == [1, 3, 4, 4]
    assert read(table([[0.04167, 9], [0.0417, 3]]), 3, 1 / 24)[1:] == [3, 3]


# ── Times that are exact enough stay ──────────────────────────────────────────

@BOTH
@pytest.mark.parametrize("dt", [1, 2, 7, 31, 60, 300])
def test_data_by_seconds_and_minutes_with_six_decimals(table, dt):
    """
    Three seconds after 1:00 is as near to it as 0.0417. Some times have fewer decimals by
    chance: 3602 seconds are 0.04169, 6169 are 0.0714 beside 1/14, and 9599 are 0.1111 beside 1/9.
    """
    steps = 15_000 // dt
    data  = rows((step * dt / DAY for step in range(steps)), 6)
    by_chance = {0.04169, 0.0714, 0.1111} if dt == 1 else {0.0714} if dt == 31 else set()
    assert by_chance <= {time for time, _ in data}
    assert read(table(data), steps, dt / DAY) == list(range(steps))


@BOTH
def test_a_time_that_is_near_to_nothing_stays(table):
    """The first step from that time on reads it."""
    data = [[0, 1], [0.3, 2], [0.37, 3], [0.7499, 4], [0.7501, 5]]
    assert read(table(data), 100, 0.01) == [
        1 if step < 30 else 2 if step < 37 else 3 if step < 75 else 4 if step < 76 else 5 for step in range(100)]


@BOTH
def test_quarter_hours_need_six_decimals(table):
    """0.0313 is later than 0:45, and could also be meant."""
    assert read(table(rows((step / 96 for step in range(960)), 6)), 960, 1 / 96) == list(range(960))
    typed = [0, 0.0104, 0.0208, 0.0313, 0.0417, 0.0521, 0.0625, 0.0729, 0.0833, 0.0938, 0.1042, 0.1146]
    assert read(table(rows(typed, 4)), 12, 1 / 96) == [0, 1, 2, 2, 4, 4, 6, 7, 8, 8, 10, 10]


def test_a_straight_line_is_read_at_the_typed_times():
    typed = rows((hour / 24 for hour in range(30)), 4)
    line  = TimeSeries("Table", data=typed, interpolation=InterpolationType.LINEAR)
    curve = LookupTable("Table", read_with="elapsed", between="line", points=typed)
    for element in (line, curve):
        assert read(element, 5, 0.1) == pytest.approx([0, 2.4, 4.8, 7.2, 9.6], abs=2e-3)
        assert read(element, 2, 0.0417, end=0.0833)[1] == pytest.approx((1 / 24) / 0.0417, rel=1e-12) != 1


def test_a_table_for_a_linked_value_is_read_at_the_typed_points():
    """There 0.0417 is a level or a flow, and no time."""
    graph, level = ModelGraph(), TimeSeries("Level", data=[[0, 0.0416], [1, 0.04168], [2, 0.0417]])
    table = LookupTable("Table", points=[[0, 1], [0.0417, 2]], between="previous")
    for element in (level, table):
        graph.add_element(element)
    editing.link(graph, level.id, "value", table.id, "input")
    assert run_graph(graph, SimulationSettings(0, 3, 1, "elapsed", None), [(table, "value")]) == [[1, 1, 2]]


@BOTH
def test_the_typed_times_stay_in_the_table(table):
    """For the dialog and the file."""
    element = table([[0, 1], [0.0417, 2], [0.0833, 3]])
    before  = element.to_dict()
    read(element, 3, 1 / 24)
    assert element.to_dict() == before
