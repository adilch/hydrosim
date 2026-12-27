"""RandomValue element — a number drawn from a distribution, once per run or in every step."""
from __future__ import annotations

import numpy as np

from hydrosim.model import distributions
from hydrosim.model.base import ElementCategory, SimState
from hydrosim.model.distributions import Distribution
from hydrosim.model.elements.field_element import FieldElement
from hydrosim.model.fields import Field, number_text

_BETWEEN  = ("uniform", "triangular")                       # from Low to High
_BY_MEAN  = ("normal", "lognormal", "exponential", "gamma", "gumbel", "pearson3")
_CAN_CUT  = ("distribution", _BETWEEN + _BY_MEAN)
_ABOVE_0  = {"lognormal": "a log-normal", "exponential": "an exponential", "gamma": "a gamma"}


class RandomValue(FieldElement):
    """
    A value that is not known, or that changes by chance. The same model gives the same
    numbers in every run with the same seed, whatever other elements it has.
    """

    CATEGORY    = ElementCategory.INPUT
    USES_RANDOM = True
    FIELDS = (
        Field("distribution", "Distribution", "choice", "uniform", options=(
            ("uniform", "Uniform"), ("triangular", "Triangular"), ("normal", "Normal"),
            ("lognormal", "Log-normal"), ("exponential", "Exponential"), ("gamma", "Gamma"),
            ("gumbel", "Gumbel"), ("pearson3", "Pearson III"), ("yes_no", "Yes or no"),
            ("table", "Table of values")), help=(
                "Uniform, Triangular: an estimate by its limits.\n"
                "Normal: errors of measurement, and yearly rain or runoff.\n"
                "Log-normal: soil values, such as the permeability.\n"
                "Exponential: days between storms. Gamma: rain on wet days.\n"
                "Gumbel, Pearson III: the largest flood of a year.\n"
                "Yes or no: a failure, as 1 or 0. Table of values: a few measured ones.")),
        Field("low", "Low", "number", 0, when=("distribution", _BETWEEN)),
        Field("likely", "Most likely", "number", 0.5, when=("distribution", ("triangular",))),
        Field("high", "High", "number", 1, when=("distribution", _BETWEEN)),
        Field("mean", "Mean", "number", 1, when=("distribution", _BY_MEAN)),
        Field("sd", "Standard deviation", "number", 0.5, low=0, help=(
            "Of the value itself, as the mean is. With 0 it is always the mean."),
            when=("distribution", tuple(name for name in _BY_MEAN if name != "exponential"))),
        Field("skew", "Skew", "number", 1, when=("distribution", ("pearson3",)), help=(
            "0 is a normal distribution. Above 0 the high values are further from the mean. "
            "Below 0 the low ones are.")),
        Field("chance", "Chance of yes", "number", 0.5, low=0, high=1, when=("distribution", ("yes_no",)),
              help="From 0 to 1. The value is 1 for yes, and 0 for no."),
        Field("values", "Values", "table", (), columns=(
            Field("value", "Value", "number", 0), Field("weight", "Weight", "number", 1, low=0)),
            when=("distribution", ("table",)), help=(
                "A value with twice the weight is drawn twice as often. The weights need not add up to 1.")),
        Field("drawn", "Drawn", "choice", "once",
              options=(("once", "Once per run"), ("step", "Every step")), help=(
                  "Every step: a number holds for the whole step, so the length of the step matters.")),
        Field("lowest", "Lowest allowed", "number", None, optional=True, when=_CAN_CUT),
        Field("highest", "Highest allowed", "number", None, optional=True, when=_CAN_CUT, help=(
            "What lies beyond a limit is cut off, not moved to it. The mean and the standard "
            "deviation above are those before the cut.")),
        Field("units", "Units", "text", "-"),
    )

    def _define_ports(self) -> None:
        self._add_output_port("value", self.units, "The number that was drawn")

    def check(self) -> list[str]:
        kind = self.distribution
        if kind == "yes_no":
            return []
        if kind == "table":
            if not self.values:
                return ["Values must have at least one row"]
            if not any(weight > 0 for _, weight in self.values):
                return ["Values: At least one weight must be above 0"]
            return []
        if kind in _BETWEEN and self.low > self.high:
            return ["Low must not be above High"]
        if kind == "triangular" and not self.low <= self.likely <= self.high:
            return ["Most likely must be from Low to High"]
        if kind in _ABOVE_0 and self.mean <= 0:
            return [f"Mean must be above 0 for {_ABOVE_0[kind]} distribution"]
        return self._limit_problems()

    def summary(self) -> str:
        labels = dict(self.FIELDS[0].options)
        kind   = self.distribution if isinstance(self.distribution, str) else ""
        label  = labels.get(kind, "")
        if kind == "table":
            count = len(self.values) if isinstance(self.values, list) else 0
            return f"{count} {'value' if count == 1 else 'values'}"
        if kind == "yes_no":
            return f"yes or no, {number_text(self.chance)}"
        if kind in _BETWEEN:
            return f"{label.lower()}, {number_text(self.low)} to {number_text(self.high)}"
        if kind not in ("gumbel", "pearson3"):      # which are names of people
            label = label.lower()
        return f"{label}, mean {number_text(self.mean)}" if label else ""

    def initialise(self, state: SimState) -> None:
        count   = state.run.n_steps if self.drawn == "step" else 1
        chances = distributions.chances(state.run.random(self.id), count)
        state.memory[self.id] = self._values(chances).tolist()

    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        values = state.memory[self.id]
        state.set(self.id, "value", values[state.step if self.drawn == "step" else 0])

    # ── Private helpers ───────────────────────────────────────────────────────

    def _values(self, chances: np.ndarray) -> np.ndarray:
        """One value for each of these numbers between 0 and 1."""
        if self.distribution == "yes_no":
            return (chances < self.chance).astype(float)
        if self.distribution == "table":
            values, weights = np.array(self.values, dtype=float).T
            up_to = np.cumsum(weights / weights.max())      # or large ones add up to infinity
            return values[np.searchsorted(up_to / up_to[-1], chances, side="right")]
        return self._distribution().values(chances, self.lowest, self.highest)

    def _distribution(self) -> Distribution:
        """One that can be cut. It is a constant if it has no spread."""
        kind, low, high, mean, sd = self.distribution, self.low, self.high, self.mean, self.sd
        if kind in _BETWEEN:
            if low == high:
                return distributions.constant(low)
            if kind == "uniform":
                return distributions.uniform(low, high)
            return distributions.triangular(low, self.likely, high)
        if kind == "exponential":
            return distributions.exponential(mean)
        if sd == 0:
            return distributions.constant(mean)
        if kind == "gamma":
            return distributions.gamma(mean, (mean / sd) * (mean / sd))
        if kind == "pearson3":
            return distributions.pearson3(mean, sd, self.skew)
        return {"normal": distributions.normal, "lognormal": distributions.log_normal,
                "gumbel": distributions.gumbel}[kind](mean, sd)

    def _limit_problems(self) -> list[str]:
        """The limits must be in order and leave something. And a run must get only numbers."""
        lowest, highest = self.lowest, self.highest
        if lowest is not None and highest is not None and lowest >= highest:
            return ["Lowest allowed must be below Highest allowed"]
        distribution = self._distribution()
        if not distribution.has_values(lowest, highest):
            low, high = f"Lowest allowed ({number_text(lowest)})", f"Highest allowed ({number_text(highest)})"
            where = f"above {low}" if highest is None else f"below {high}" if lowest is None else f"from {low} to {high}"
            return [f"The distribution has no values {where}"]
        ends = self._values(np.array([2.0 ** -54, 0.5, 1 - 2.0 ** -53]))
        return [] if np.isfinite(ends).all() else ["The values would be too large to calculate with"]
