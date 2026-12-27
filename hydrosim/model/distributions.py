"""
Distributions of random numbers, for the elements that draw some. Each value comes from one
number between 0 and 1, the chance of a value below it. So the numbers that a run takes from its
stream are always as many, and a longer run begins with the values of a shorter one. They also
stay the same if numpy changes the way in which it draws from a distribution.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import NamedTuple

import numpy as np

# There are practically no values with a smaller chance, and it cannot be calculated exactly
_NO_CHANCE = 1e-300
# If the chances of two limits differ by a smaller part, rounding shows in the values between
_SAME_CHANCE = 1e-9
# From this shape on, a gamma distribution is so close to a normal one that a simple formula is
# exact, while the functions of scipy lose their digits
_NEARLY_NORMAL = 1e6
# The normal distribution differs less from one with a smaller skew than anybody can measure
_NO_SKEW = 1e-6


def chances(random: np.random.Generator, count: int) -> np.ndarray:
    """So many numbers above 0 and below 1. The stream itself can give a 0."""
    return np.maximum(random.random(count), 2.0 ** -54)


class Distribution(NamedTuple):
    """
    The chances of values, and the values that have a chance. Each is given from below and from
    above, because far out at the upper end the chance of a value below rounds to 1. The
    functions take a number or an array.
    """
    below:    Callable      # the chance of a value below x
    above:    Callable      # the chance of a value above x
    at_below: Callable      # the value with this chance below it
    at_above: Callable      # the value with this chance above it

    def values(self, chances: np.ndarray, lowest: float | None = None, highest: float | None = None) -> np.ndarray:
        """
        The values for these chances, the greater the higher. With limits it is the part of the
        distribution between them, and not the limit itself for all that lies beyond.
        """
        with np.errstate(all="ignore"):
            at, first, last = self._part(lowest, highest)
            if abs(last - first) < _SAME_CHANCE * max(first, last):
                # Between limits so close together, every value is as likely
                values = lowest + chances * (highest - lowest)
            else:
                values = at(np.minimum(first + chances * (last - first), 1 - 2.0 ** -53))
            return np.clip(values, -np.inf if lowest is None else lowest, np.inf if highest is None else highest)

    def has_values(self, lowest: float | None, highest: float | None) -> bool:
        """False if there are practically none between these limits, as 50 standard deviations away."""
        with np.errstate(all="ignore"):
            _, first, last = self._part(lowest, highest)
            return bool(max(first, last) >= _NO_CHANCE)

    def _part(self, lowest: float | None, highest: float | None) -> tuple[Callable, float, float]:
        """The chances of the two limits, from the side on which they are exact, and the function for it."""
        first = 0.0 if lowest is None else self.below(lowest)
        if first <= 0.5:
            return self.at_below, first, 1.0 if highest is None else self.below(highest)
        return self.at_above, self.above(lowest), 0.0 if highest is None else self.above(highest)


# ── Each of them ──────────────────────────────────────────────────────────────
#
# All with a spread above 0. constant() is for one without.

def constant(value: float) -> Distribution:
    """Always the same value. It is within limits also if it is one of them."""
    def always(chance):
        return np.full(np.shape(chance), float(value))

    return Distribution(lambda x: float(x >= value), lambda x: float(x <= value), always, always)


def uniform(low: float, high: float) -> Distribution:
    width = high - low
    return Distribution(
        lambda x: np.clip((x - low) / width, 0.0, 1.0),
        lambda x: np.clip((high - x) / width, 0.0, 1.0),
        lambda chance: low + width * chance,
        lambda chance: high - width * chance)


def triangular(low: float, likely: float, high: float) -> Distribution:
    """The chance rises in a straight line from low to likely, and falls to high."""
    width = high - low

    # From one end, which is `side` away from the peak. From the other end it is the same
    def chance_within(way, side):
        part = np.clip(way / width, 0.0, 1.0)
        rest = 1 - part
        return np.where(part <= side, part * part / max(side, 1e-300), 1 - rest * rest / max(1 - side, 1e-300))

    def way_with(chance, side):
        return width * np.where(chance <= side, np.sqrt(chance * side), 1 - np.sqrt((1 - chance) * (1 - side)))

    left, right = (likely - low) / width, (high - likely) / width
    return Distribution(
        lambda x: chance_within(x - low, left),
        lambda x: chance_within(high - x, right),
        lambda chance: low + way_with(chance, left),
        lambda chance: high - way_with(chance, right))


def normal(mean: float, sd: float) -> Distribution:
    from scipy.special import ndtr, ndtri

    return Distribution(
        lambda x: ndtr((x - mean) / sd),
        lambda x: ndtr((mean - x) / sd),
        lambda chance: mean + sd * ndtri(chance),
        lambda chance: mean - sd * ndtri(chance))


def log_normal(mean: float, sd: float) -> Distribution:
    """Mean and standard deviation of the value itself, not of its logarithm."""
    variance  = np.logaddexp(0.0, 2 * (math.log(sd) - math.log(mean)))      # ln(1 + sd² / mean²)
    logarithm = normal(math.log(mean) - variance / 2, math.sqrt(variance))

    def log(x):
        with np.errstate(divide="ignore"):
            return np.log(np.maximum(x, 0.0))

    return Distribution(
        lambda x: logarithm.below(log(x)),
        lambda x: logarithm.above(log(x)),
        lambda chance: np.exp(logarithm.at_below(chance)),
        lambda chance: np.exp(logarithm.at_above(chance)))


def exponential(mean: float) -> Distribution:
    return Distribution(
        lambda x: -np.expm1(-np.maximum(x, 0.0) / mean),
        lambda x: np.exp(-np.maximum(x, 0.0) / mean),
        lambda chance: -mean * np.log1p(-chance),
        lambda chance: -mean * np.log(chance))


def gumbel(mean: float, sd: float) -> Distribution:
    """For the largest of many values."""
    scale = sd * math.sqrt(6) / math.pi
    peak  = mean - np.euler_gamma * scale

    def expected_above(x):      # how many of the many
        return np.exp(np.minimum((peak - x) / scale, 700.0))

    return Distribution(
        lambda x: np.exp(-expected_above(x)),
        lambda x: -np.expm1(-expected_above(x)),
        lambda chance: peak - scale * np.log(-np.log(chance)),
        lambda chance: peak - scale * np.log(-np.log1p(-chance)))


def gamma(mean: float, shape: float, low: float = 0.0) -> Distribution:
    """`low` is the end from which it begins, and the mean is counted from there."""
    from scipy.special import cbrt, gammainc, gammaincc, gammainccinv, gammaincinv, ndtr, ndtri

    if shape > _NEARLY_NORMAL:      # the cube root is normal, by Wilson and Hilferty
        middle, root = 1 - 1 / (9 * shape), 3 * math.sqrt(shape)

        def score(x):
            return (cbrt(np.maximum(x - low, 0.0) / mean) - middle) * root

        return Distribution(
            lambda x: ndtr(score(x)),
            lambda x: ndtr(-score(x)),
            lambda chance: low + mean * (middle + ndtri(chance) / root) ** 3,
            lambda chance: low + mean * (middle - ndtri(chance) / root) ** 3)

    shape = max(shape, 1e-300)
    scale = mean / shape
    return Distribution(
        lambda x: gammainc(shape, np.maximum(x - low, 0.0) / scale),
        lambda x: gammaincc(shape, np.maximum(x - low, 0.0) / scale),
        lambda chance: low + scale * gammaincinv(shape, chance),
        lambda chance: low + scale * gammainccinv(shape, chance))


def pearson3(mean: float, sd: float, skew: float) -> Distribution:
    """A gamma distribution that begins anywhere, or with a negative skew its mirror image, which
    ends 2 standard deviations / skew above the mean."""
    if abs(skew) < _NO_SKEW:
        return normal(mean, sd)
    if skew < 0:
        mirror = pearson3(-mean, sd, -skew)
        return Distribution(lambda x: mirror.above(-x), lambda x: mirror.below(-x),
                            lambda chance: -mirror.at_above(chance), lambda chance: -mirror.at_below(chance))
    from_low = 2 * sd / skew
    return gamma(from_low, (2 / skew) * (2 / skew), mean - from_low)
