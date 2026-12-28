"""
Descriptions of the values that an element is set up with. The newer elements list
theirs once; checking, saving and the details panel all work from that list.
Zero PyQt6 dependencies.
"""
from __future__ import annotations

import copy
import math
from collections.abc import Callable
from dataclasses import dataclass

from hydrosim.engine.parser import ExpressionParser
from hydrosim.model.base import ERR_BOUNDS_VIOLATION, ERR_INVALID_PARAMETER, ElementBase, ValidationError

_KINDS = {   # kind: what a value of it is called in a message
    "number":  "a number",
    "integer": "a whole number",
    "text":    "text",
    "choice":  "one of",
    "yes_no":  "yes or no",
    "formula": "a formula",
    "table":   "a table",
}

# Types whose values are their own copies. A long table has nothing else, and is soon gone through
_OWN_COPIES = frozenset({float, int, str, bool, type(None)})
_NUMBERS    = frozenset({float, int})


@dataclass(frozen=True)
class Field:
    """One value of an element, or one column of a table."""
    key: str
    label: str
    kind: str                       # "number" | "integer" | "text" | "choice" | "yes_no" | "formula" | "table"
    default: object = None
    low: float | None = None        # allowed range, limits included
    high: float | None = None
    optional: bool = False          # None is allowed
    options: tuple[tuple[str, str], ...] = ()      # choice: (stored value, label)
    columns: tuple["Field", ...] = ()              # table: rows are lists in this order
    row_labels: tuple[str, ...] = ()               # table with fixed rows, such as the months
    when: tuple[str, tuple] | None = None          # applies only when that field has one of these values
    help: str = ""
    empty: str = "No limit"         # what None is called in a form
    box: bool = False               # formula: a form has a box of several lines for it, with buttons that help
    counts_on: bool = False         # column of numbers: a new row has the number of the last row + 1

    def stored(self, value: object) -> object:
        """
        The value as an element keeps it: a copy, with whole numbers as such, because
        an undo state holds every number as a decimal. A bad value stays as it is.
        """
        if self.kind == "integer" and isinstance(value, float) and value.is_integer():
            return int(value)
        if self.kind == "table" and isinstance(value, (list, tuple)):
            has_integers = any(column.kind == "integer" for column in self.columns)
            return [self._stored_row(row, has_integers) for row in value]
        return copy.deepcopy(value)

    def new_row(self, rows: list[list]) -> list:
        """A row to add below these rows of the table: the defaults, or the next number in a column that counts on."""
        row = [column.stored(column.default) for column in self.columns]
        for c, column in enumerate(self.columns):
            if column.counts_on and rows and isinstance(rows[-1][c], (int, float)) and is_finite(rows[-1][c]):
                row[c] = rows[-1][c] + 1
        return row

    def row_name(self, n: int) -> str:
        """The row of a table with the number n, counted from 0: "Cases, row 1"."""
        has_name = n < len(self.row_labels)
        return f"{self.label}, {self.row_labels[n] if has_name else f'row {n + 1}'}"

    def wrong_kind(self, value: object) -> str:
        """
        "Delay (days) must be a number" if the value is of another kind, else "".
        A value of the right kind that cannot be used, such as 2.5 where a whole
        number is needed, is left to problem().
        """
        if value is None and self.optional:
            return ""
        if self.kind == "table":
            return self._table_problem(value, Field.wrong_kind)
        if self.kind in ("number", "integer"):
            if isinstance(value, str) and not value.strip():
                return f"{self.label} needs a number"      # left empty
            right = isinstance(value, (int, float)) and not isinstance(value, bool)
        elif self.kind == "yes_no":
            right = isinstance(value, bool)
        else:
            right = isinstance(value, str)
        return "" if right else self._must_be()

    def problem(self, value: object) -> str:
        """Why the value cannot be used, in words that begin with the label, or "" if it can."""
        if value is None and self.optional:
            return ""
        if self.kind == "table":
            return self._table_problem(value, Field.problem)
        wrong_kind = self.wrong_kind(value)
        if wrong_kind:
            return wrong_kind
        if self.kind in ("number", "integer"):
            if not is_finite(value) or (self.kind == "integer" and value != int(value)):
                return self._must_be()
            return self._range_problem(value)
        if self.kind == "choice" and value not in (stored for stored, _ in self.options):
            return self._must_be()
        if self.kind == "formula":
            problems = ExpressionParser.validate_syntax(value)
            return f"{self.label}: {problems[0]}" if problems else ""
        return ""

    # ── Private helpers ───────────────────────────────────────────────────────

    def _must_be(self) -> str:
        text = f"{self.label} must be {_KINDS[self.kind]}"
        if self.kind == "choice":
            text += ": " + ", ".join(label for _, label in self.options)
        return text

    def _range_problem(self, value: float) -> str:
        too_low  = self.low is not None and value < self.low
        too_high = self.high is not None and value > self.high
        if not (too_low or too_high):
            return ""
        if self.high is None:
            allowed = f"{number_text(self.low)} or more"
        elif self.low is None:
            allowed = f"{number_text(self.high)} or less"
        else:
            allowed = f"from {number_text(self.low)} to {number_text(self.high)}"
        return f"{self.label} must be {allowed}"

    def _stored_row(self, row: object, has_integers: bool) -> object:
        if not isinstance(row, (list, tuple)) or len(row) != len(self.columns):
            return copy.deepcopy(row)
        if not has_integers and _OWN_COPIES.issuperset(map(type, row)):
            return list(row)
        return [column.stored(cell) for column, cell in zip(self.columns, row)]

    def _table_problem(self, table: object, check: Callable[["Field", object], str]) -> str:
        """The first thing wrong with the shape of a table, or that check() finds in a cell."""
        if not isinstance(table, (list, tuple)):
            return self._must_be()
        if self.row_labels and len(table) != len(self.row_labels):
            return f"{self.label} must have {len(self.row_labels)} rows"
        any_number = all(c.kind == "number" and c.low is None and c.high is None for c in self.columns)
        for n, row in enumerate(table):
            if (any_number and isinstance(row, list) and len(row) == len(self.columns)
                    and _NUMBERS.issuperset(map(type, row)) and all(map(is_finite, row))):
                continue        # it takes the most time to look at each cell by itself
            place = self.row_name(n)
            if not isinstance(row, (list, tuple)) or len(row) != len(self.columns):
                count = len(self.columns)
                return f"{place} must have {count} value{'' if count == 1 else 's'}"
            for column, cell in zip(self.columns, row):
                problem = check(column, cell)
                if problem.startswith(f"{column.label}: "):     # "Cases, row 1, If: …"
                    return f"{place}, {problem}"
                if problem:
                    return f"{place}: {problem}"
        return ""


def is_same(first: object, second: object) -> bool:
    """Whether two values are written the same. Compared as text, or True would pass for 1."""
    if first is second:
        return True
    if isinstance(first, list) and isinstance(second, list):
        # The first row that differs tells it. To write out all of a long table takes much longer
        if len(first) != len(second) or any(a != b and repr(a) != repr(b) for a, b in zip(first, second)):
            return False
    return repr(first) == repr(second)


def number_text(value: object) -> str:
    """A number for people to read, 2.0 as "2". "?" for anything that is not one."""
    if not isinstance(value, (int, float)) or not is_finite(value):
        return "?"
    return f"{value:.10g}"


def days_text(value: object) -> str:
    """"1 day" or "2.5 days"."""
    return f"{number_text(value)} {'day' if value == 1 else 'days'}"


def flow_units(units: str) -> str:
    """
    Those of the flows of a store with these units, "m3/day" for "m3". Where the store has
    none, "-", its flows have none as well.
    """
    return units if units in ("", "-") else f"{units}/day"


def step_text(dt: float) -> str:
    """A time step with the six decimals that its box takes: 1/24 as "0.041667 days"."""
    return days_text(round(dt, 6) or dt)


def count_text(count: int) -> str:
    """"3,650", or "over 1,000,000,000,000": by mistake, a run can have a number of steps with 300 digits."""
    most = 10 ** 12
    return f"{count:,}" if count <= most else f"over {most:,}"


def steps_text(steps: int) -> str:
    """"1 step" or "3,650 steps"."""
    return f"{count_text(steps)} step{'' if steps == 1 else 's'}"


def runs_text(runs: int, steps: int) -> str:
    """How much is calculated in several runs: "1,000 runs of 365 steps"."""
    return f"{runs:,} runs of {steps_text(steps)}"


def sentences(*texts: str) -> str:
    """Texts such as a problem and its advice in one line, each with a full stop if it has no end."""
    return " ".join(text if text.endswith((".", "?", "!")) else f"{text}." for text in texts if text)


def amount_errors(
    element: ElementBase, first: tuple[str, float], lowest: tuple[str, float], highest: tuple[str, float | None]
) -> list[ValidationError]:
    """
    Why a store cannot start with an amount, or cannot have these limits. Each is given with
    its label, and the highest is None if there is none. (An amount that is no number has always
    been accepted then. The results are no numbers either.)
    """
    (name, amount), (low_name, low), (high_name, high) = first, lowest, highest

    def wrong(problem: str, code: str = ERR_INVALID_PARAMETER) -> ValidationError:
        return ValidationError(code, element.id, f"'{element.name}': {problem}")

    no_numbers = [label for label, value in (lowest, highest) if value is not None and not is_finite(value)]
    if no_numbers:
        return [wrong(f"{label} must be a number") for label in no_numbers]
    if high is not None and high <= low:
        return [wrong(f"{high_name} ({number_text(high)}) must be greater than {low_name.lower()} ({number_text(low)})")]

    if high is None:
        is_outside, allowed = amount < low, f"{number_text(low)} or more"
    else:
        is_outside, allowed = not low <= amount <= high, f"from {number_text(low)} to {number_text(high)}"
    if not is_outside:
        return []
    if not is_finite(amount):
        return [wrong(f"{name} must be a number")]
    return [wrong(f"{name} ({number_text(amount)}) must be {allowed}", ERR_BOUNDS_VIOLATION)]


def is_finite(value: float) -> bool:
    """False also for a whole number that is too large to calculate with."""
    try:
        return math.isfinite(value)
    except OverflowError:   # it has hundreds of digits
        return False
