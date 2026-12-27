"""Sharing an amount of water among requests by priority."""
import math
import random

import pytest

from hydrosim.model.allocation import allocate

P = [(1, 75), (2, 20), (2, 10), (2, 5)]


@pytest.mark.parametrize("available, requests, proportional, expected", [
    (100, P, False, [75, 10, 10, 5]), (100, P, True, [75, 100/7, 50/7, 25/7]),       # GoldSim's own example
    (200, P, False, [75, 20, 10, 5]), (0, P, False, [0] * 4), (-5, P, True, [0] * 4),
    (10, [(1, 0), (1, 0)], True, [0, 0]), (10, [(1, -4), (1, 6)], False, [0, 6]), (10, [], False, []),
])
def test_allocate(available, requests, proportional, expected):
    assert allocate(available, requests, proportional) == pytest.approx(expected)


def test_the_order_of_the_requests_does_not_matter():
    assert allocate(100, [(2, 5), (7, 9), (2, 20), (1, 75), (2, 10)]) == [5, 0, 10, 75, 10]


def test_what_one_leaves_goes_to_the_others():
    assert allocate(30, [(1, 4), (1, 50), (1, 16)]) == [4, 13, 13]


def random_case(rng):
    """Amounts of very different size, priorities that repeat, and often just enough or none."""
    requests = [(rng.randint(1, 3), rng.choice([0, -1, rng.uniform(0, 10), 0.1, 10 ** rng.uniform(-9, 9)]))
                for _ in range(rng.randint(1, 8))]
    asked = sum(max(0, amount) for _, amount in requests)
    return rng.choice([0, asked, asked * rng.random(), asked * rng.uniform(1, 2)]), requests


@pytest.mark.parametrize("proportional", [False, True])
def test_allocate_properties(proportional):
    rng = random.Random(1)
    for _ in range(500):
        available, requests = random_case(rng)
        given = allocate(available, requests, proportional)
        asked = [max(0, amount) for _, amount in requests]
        assert len(given) == len(requests)
        assert all(0 <= got <= wanted for got, wanted in zip(given, asked))
        assert sum(given) == pytest.approx(min(available, sum(asked)), rel=1e-12, abs=0)
        if available >= sum(asked):
            assert given == asked
        for (priority, _), got in zip(requests, given):
            if got:
                assert all(other_got == wanted for (other, _), other_got, wanted
                           in zip(requests, given, asked) if other < priority)


def test_equal_shares_are_equal():
    """Whoever does not get all gets as much as anybody else of that priority."""
    rng = random.Random(1)
    for _ in range(500):
        available, requests = random_case(rng)
        given = allocate(available, requests)
        for priority in (1, 2, 3):
            group = [(got, wanted) for (p, wanted), got in zip(requests, given) if p == priority]
            short = [got for got, wanted in group if got < wanted]
            if short:
                assert max(got for got, _ in group) == pytest.approx(min(short), rel=1e-9)


@pytest.mark.parametrize("proportional", [False, True])
def test_what_is_no_number_counts_as_nothing(proportional):
    assert allocate(math.nan, P, proportional) == [0, 0, 0, 0]
    assert allocate(30, [(1, 20), (1, math.nan), (2, 40)], proportional) == [20, 0, 10]
