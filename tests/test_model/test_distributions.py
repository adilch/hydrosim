"""The distributions of a Random Value, against those of scipy.stats, which are calculated on their own."""
import math

import numpy as np
import pytest
from scipy import stats

from hydrosim.model.distributions import (
    chances, exponential, gamma, gumbel, log_normal, normal, pearson3, triangular, uniform,
)


def of_scipy_log_normal(mean, sd):
    spread = math.sqrt(math.log(1 + sd ** 2 / mean ** 2))
    return stats.lognorm(spread, scale=mean * math.exp(-spread ** 2 / 2))


def of_scipy_gumbel(mean, sd):
    scale = sd * math.sqrt(6) / math.pi
    return stats.gumbel_r(mean - np.euler_gamma * scale, scale)


PAIRS = {
    "uniform":           (uniform(2, 6), stats.uniform(2, 4)),
    "triangular":        (triangular(0, 3, 9), stats.triang(1 / 3, 0, 9)),
    "peak at low":       (triangular(1, 1, 5), stats.triang(0, 1, 4)),
    "peak at high":      (triangular(1, 5, 5), stats.triang(1, 1, 4)),
    "normal":            (normal(10, 4), stats.norm(10, 4)),
    "log-normal":        (log_normal(10, 4), of_scipy_log_normal(10, 4)),
    "wide log-normal":   (log_normal(1e-6, 1e-4), of_scipy_log_normal(1e-6, 1e-4)),
    "exponential":       (exponential(10), stats.expon(scale=10)),
    "gamma":             (gamma(10, 6.25), stats.gamma(6.25, scale=1.6)),
    "gamma of rain":     (gamma(8, 0.75), stats.gamma(0.75, scale=8 / 0.75)),
    "gumbel":            (gumbel(10, 4), of_scipy_gumbel(10, 4)),
    "pearson3":          (pearson3(10, 4, 1.2), stats.pearson3(1.2, 10, 4)),
    "pearson3, skewed":  (pearson3(-5, 2, 1.9), stats.pearson3(1.9, -5, 2)),
    "pearson3, no skew": (pearson3(10, 4, 0), stats.norm(10, 4)),
    "pearson3, -0.2":    (pearson3(10, 4, -0.2), stats.pearson3(-0.2, 10, 4)),
    "pearson3, -1.2":    (pearson3(10, 4, -1.2), stats.pearson3(-1.2, 10, 4)),
    "pearson3, -1.9":    (pearson3(-5, 2, -1.9), stats.pearson3(-1.9, -5, 2)),
}
EVERY = pytest.mark.parametrize("ours, scipys", PAIRS.values(), ids=PAIRS)


@EVERY
def test_values_and_chances(ours, scipys):
    p = np.array([1e-12, 1e-5, 0.01, 0.2, 1 / 3, 0.5, 0.7, 0.99, 1 - 1e-5])
    x = scipys.ppf(p)
    # For pearson3, scipy takes 1 - p here with a negative skew and there with a positive one, which
    # is less exact far out. See the round trips below
    is_less_exact = scipys.dist.name == "pearson3" and scipys.args[0] < 0
    assert ours.at_below(p) == pytest.approx(x, rel=2e-6 if is_less_exact else 1e-9, abs=1e-12)
    assert ours.at_above(p) == pytest.approx(scipys.isf(p), rel=2e-6, abs=1e-12)
    assert ours.below(x) == pytest.approx(scipys.cdf(x), rel=1e-9)
    assert ours.above(x) == pytest.approx(scipys.sf(x), rel=1e-9)


@EVERY
def test_far_beyond_its_ends(ours, scipys):
    for x, below in ((-1e300, 0), (1e300, 1)):
        assert (ours.below(x), ours.above(x)) == (below, 1 - below)


@pytest.mark.parametrize("name", ["normal", "log-normal", "exponential", "gamma", "gumbel", "pearson3"])
def test_the_upper_end_is_as_exact_as_the_lower_one(name):
    """There the chance below rounds to 1 for every value, and only the one above tells them apart."""
    ours, _ = PAIRS[name]
    for chance in (1e-17, 1e-100, 1e-290):
        assert ours.above(ours.at_above(chance)) == pytest.approx(chance, rel=1e-9)
        assert ours.below(ours.at_above(chance)) == 1


@pytest.mark.parametrize("shape", [9.9e5, 1.1e6, 1e9, 1e15, 1e30])
def test_gamma_that_is_nearly_normal(shape):
    """scipy loses its digits for such shapes, so another formula takes over at 1e6."""
    z  = np.array([-7, -5, -2, 0, 2, 5, 7])
    p  = stats.norm.cdf(z)
    sd = 10 / math.sqrt(shape)
    expected = 10 + sd * (z + (z ** 2 - 1) / 3 / math.sqrt(shape))      # Cornish and Fisher
    ours = gamma(10, shape)
    assert ours.at_below(p) == pytest.approx(expected, abs=2e-4 * sd + 1e-14)
    assert ours.at_above(p) == pytest.approx(expected[::-1], abs=2e-4 * sd + 1e-14)      # as z is symmetric
    if shape < 1e10:
        assert ours.below(expected) == pytest.approx(p, rel=2e-3)


@pytest.mark.parametrize("skew", [1e-12, 0.9e-6, 1.1e-6, 1e-4, 1.9e-3, 2.1e-3])
@pytest.mark.parametrize("side", [1, -1])
def test_pearson3_with_little_skew(skew, side):
    """No jump where other formulas take over, on either side of 0."""
    skew *= side
    z = np.array([-7, -3, 0, 1, 7])
    values = pearson3(10, 4, skew).at_below(stats.norm.cdf(z))
    assert values == pytest.approx(10 + 4 * (z + (z ** 2 - 1) * skew / 6), abs=2e-4)


# ── Pearson III with a negative skew ──────────────────────────────────────────

NEGATIVE = pytest.mark.parametrize("skew", [-1e-3, -0.2, -1.2, -1.9, -3, -8])


@NEGATIVE
def test_a_negative_skew_is_the_mirror_image(skew):
    p = np.array([1e-290, 1e-100, 1e-12, 0.01, 0.3, 0.5, 0.8, 0.99, 1 - 1e-12])
    ours, mirror = pearson3(10, 4, skew), pearson3(10, 4, -skew)
    assert ours.at_below(p) - 10 == pytest.approx(10 - mirror.at_above(p), rel=1e-12, abs=1e-12)
    assert ours.at_above(p) - 10 == pytest.approx(10 - mirror.at_below(p), rel=1e-12, abs=1e-12)
    x = np.array([-300, -20, 3, 9.9, 10, 10.4, 12, 16, 300])
    assert ours.below(x) == pytest.approx(mirror.above(20 - x), rel=1e-9)
    assert ours.above(x) == pytest.approx(mirror.below(20 - x), rel=1e-9)
    assert ours.below(x) + ours.above(x) == pytest.approx(np.ones(len(x)))


@NEGATIVE
def test_a_negative_skew_has_an_upper_end_and_no_lower_one(skew):
    ours, end = pearson3(10, 4, skew), 10 + 8 / abs(skew)
    assert (ours.below(end * (1 + 1e-12)), ours.above(end * (1 + 1e-12))) == (1, 0)
    assert ours.at_above(1e-300) <= end * (1 + 1e-12)
    values = ours.at_below(np.array([1e-290, 1e-100, 1e-12, 0.01, 0.3, 0.5, 0.8, 0.99, 1 - 1e-12]))
    assert (np.diff(values) >= 0).all() and values[0] < values[5] < values[-1]      # the greater the higher
    assert ours.below(values[:3]) == pytest.approx([1e-290, 1e-100, 1e-12], rel=1e-9)


# ── The cut ───────────────────────────────────────────────────────────────────

U = chances(np.random.default_rng(5), 20_000)
CUTS = [(0.2, None), (None, 0.7), (0.1, 0.4), (0.6, 0.65), (0.99, None), (0.999, 0.9999), (None, 1e-4), (0.4, 0.6)]


def test_chances_are_never_0_or_1():
    class Ends:
        def random(self, count):
            return np.array([0.0, 1 - 2.0 ** -53])

    low, high = chances(Ends(), 2)
    assert 0 < low < 1e-16 and high < 1
    assert chances(np.random.default_rng(5), 3).tolist() == U[:3].tolist()


@pytest.mark.parametrize("low, high", CUTS)
@EVERY
def test_a_cut_leaves_the_part_between_the_limits(ours, scipys, low, high):
    low, high = (None if p is None else float(scipys.ppf(p)) for p in (low, high))
    values = ours.values(U, low, high)
    assert ours.has_values(low, high)
    assert low is None or values.min() >= low
    assert high is None or values.max() <= high
    first = 0 if low is None else scipys.cdf(low)
    last  = 1 if high is None else scipys.cdf(high)
    assert stats.kstest((scipys.cdf(values) - first) / (last - first), "uniform").statistic < 0.012
    assert len(set(values.tolist())) > 19_000       # and nothing is piled up


def test_a_cut_far_out():
    """From 9 standard deviations on, the chance below is 1 for every value."""
    for low, high in ((9, 10), (9, None), (30, 31), (37, None)):
        for side in (1, -1):
            limits = (low, high) if side == 1 else (None if high is None else -high, -low)
            values = side * normal(0, 1).values(U, *limits)
            assert values.min() >= low and values.max() <= (high or math.inf)
            # What is left is close to an exponential distribution with the mean 1 / low
            assert values.mean() - low == pytest.approx(stats.norm.pdf(low) / stats.norm.sf(low) - low, rel=0.02)


@pytest.mark.parametrize("skew, low, high", [
    (-1.2, None, -60), (-1.2, -70, -60), (-0.2, None, -90), (-3, -200, -150),       # in the long tail
    (-1.2, 16.66, None), (-1.9, 14.2, 14.21), (-0.2, 35, None),                     # just below the end
])
def test_a_cut_far_out_with_a_negative_skew(skew, low, high):
    ours, scipys = pearson3(10, 4, skew), stats.pearson3(skew, 10, 4)
    values = ours.values(U, low, high)
    assert low is None or values.min() >= low
    assert high is None or values.max() <= high
    assert len(set(values.tolist())) > 19_000
    # The chances that scipy gives for the values are those that they were made from
    chance = scipys.sf if scipys.cdf(high if low is None else low) > 0.5 else scipys.cdf
    first, last = (0 if limit is None else chance(limit) for limit in (low, high))
    assert 0 < max(first, last) < 2e-3
    assert chance(values) == pytest.approx(first + U * (last - first), rel=1e-6)


@pytest.mark.parametrize("low, width", [(0.3, 1e-15), (0.3, 1e-12), (5, 1e-14), (30, 1e-10), (-20, 1e-12)])
def test_limits_that_are_close_together(low, width):
    """The chances of both round to about the same number. Every value between is as likely."""
    high = low + width
    values = normal(0, 1).values(U, low, high)
    assert values.min() >= low and values.max() <= high
    assert (values - low).mean() / (high - low) == pytest.approx(0.5, abs=0.01)


@pytest.mark.parametrize("distribution, low, high", [
    (normal(0, 1), 50, 60), (normal(0, 1), 50, None), (normal(0, 1), None, -50), (uniform(2, 6), 6, 10),
    (uniform(2, 6), 7, 9), (uniform(2, 6), None, 2), (triangular(0, 3, 9), 9, None), (gamma(10, 6.25), -5, 0),
    (log_normal(10, 4), None, 0), (exponential(10), -5, -1), (pearson3(10, 4, 2), 0, 5.9), (gumbel(10, 4), None, -50),
    (gamma(10, 6.25), 5000, 6000), (pearson3(10, 4, -2), 14, None), (pearson3(10, 4, -2), 14.1, 20),
])
def test_a_cut_that_leaves_nothing(distribution, low, high):
    assert not distribution.has_values(low, high)
