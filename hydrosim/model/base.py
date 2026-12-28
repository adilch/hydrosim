"""
Core data structures, enums, error types, and the ElementBase abstract class.
Zero PyQt6 dependencies — pure Python throughout.
"""
from __future__ import annotations

import math
import uuid
import zlib
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import Enum, auto
from typing import TYPE_CHECKING

import numpy as np

from hydrosim.model.troubles import Troubles

if TYPE_CHECKING:
    pass


# ── Enums ──────────────────────────────────────────────────────────────────────

class PortType(Enum):
    INPUT  = auto()
    OUTPUT = auto()


class ElementCategory(Enum):
    INPUT      = "input"
    STOCK      = "stock"
    EXPRESSION = "expression"
    RESULT     = "result"


class TimeSeriesType(Enum):
    INSTANTANEOUS  = "instantaneous"
    PERIOD_TOTAL   = "period_total"
    PERIOD_AVERAGE = "period_average"


class InterpolationType(Enum):
    LINEAR = "linear"
    STEP   = "step"


# ── Core dataclasses ───────────────────────────────────────────────────────────

@dataclass
class Port:
    name:        str
    port_type:   PortType
    units:       str
    description: str
    required:    bool

    # Runtime value — not persisted, not compared
    _current_value: float = field(default=0.0, repr=False, compare=False)


@dataclass
class Connection:
    id:              str
    from_element_id: str
    from_port_name:  str
    to_element_id:   str
    to_port_name:    str

    def __post_init__(self):
        if not self.id:
            self.id = str(uuid.uuid4())


# A step that begins with a point of data can be so many days before it: by a hair, as steps
# are rounded, or by half of the sixth decimal, the last one that exported results have
POINT_TOLERANCE = 1e-6


def exact_time(days: float) -> float:
    """
    The time that a rounded one stands for. No decimals say an hour or a seventh of a day:
    0.041666 and 0.0417 are 1/24, and 0.142857 and 0.1429 are 1/7. With six decimals it is a
    whole number of minutes, or one of up to 24 equal parts of a day. With four or five it is
    a whole number of half hours, or such a part. A time with fewer decimals is never as near
    to one of these, unless it is one.

    For every time that is compared with the steps of a run. An element and the settings keep
    a time as it was typed, and take the exact one only to calculate.
    """
    size = abs(days)        # the first day of a Schedule can be before the start
    if not math.isfinite(size * 1440.0):
        return days
    # The nearest of the equal parts. Those below 1/24 are so close together that ordinary
    # time steps would be taken for them
    part = 1 / max(1, round(1 / max(size, 1 / 24)))
    for a_day, near in ((1440, 1e-6), (48, 5e-5)):
        for exact in (round(size * a_day) / a_day, part):
            # Rounded, as 1.000001 - 1 is a hair less than 1e-6, and 2.000001 - 2 a hair more
            if exact and round(abs(exact - size), 9) <= near:
                return math.copysign(exact, days)
    return days


MOST_RUNS    = 1000
HIGHEST_SEED = 999_999_999


@dataclass
class SimulationSettings:
    start_time: float        # as typed. A run begins at exact_start
    end_time:   float        # as typed, see exact_end and runs_to
    dt:         float        # see exact_time
    time_mode:  str          # "elapsed" | "calendar"
    start_date: date | None  # only used when time_mode == "calendar"
    # Only used if something random takes part, see ModelValidator.number_of_runs()
    runs:       int = 1      # up to MOST_RUNS, each with random numbers of its own
    seed:       int = 1      # up to HIGHEST_SEED. The same one gives the same random numbers

    def __post_init__(self) -> None:
        self.dt = exact_time(self.dt)

    @property
    def exact_start(self) -> float:
        return exact_time(self.start_time)

    @property
    def exact_end(self) -> float:
        return exact_time(self.end_time)

    @property
    def typed_late(self) -> float:
        """
        How long after the exact start the typed one is, or 0. The times of data that were
        typed like the start, such as 0.6667 and 1.6667, are as late, and belong to the steps
        that begin at 2/3 and 1 2/3.
        """
        return max(0.0, self.start_time - self.exact_start)

    def exact_point(self, t: float) -> float:
        """
        The exact time of a point in time, such as the first day of a Schedule. One that was
        typed a whole number of steps away from the start stays so, also if exact_time() does
        not know it: with the start at 0.0556, which is 1/18, the time 1.0556 is a day later.
        """
        if self.exact_start != self.start_time and math.isfinite(t):
            days = t - self.start_time
            miss = math.remainder(days, self.dt)
            if abs(miss) < 1e-9:
                return self.exact_start + (days - miss)
        return exact_time(t)

    def exact_points(self, times: Sequence[float]) -> list[float]:
        """
        The exact times of the rows of a table, given from the first to the last. They stay in
        this order. If two become the same time, the later one holds.

        A row is only ever moved to an earlier time. One that was rounded down is read on time as
        it is. If it were moved to a later time, it could miss its step: in a run from 0.0104 on
        in steps of a quarter hour, 0.0208 belongs to the step at 0.020817, which is before 1/48.

        A row with six decimals or more stays as it was typed. The steps read it on time anyway,
        see POINT_TOLERANCE, and data by seconds have rows beside each hour that exact_time()
        would take for it. By chance some of those have five decimals: 3602 seconds are 0.04169
        days. So a row is moved by half of its last decimal at the most, which is all that
        rounding can have added: 1/24 with five decimals is 0.04167.
        """
        # The start is looked at once, since a table can have many rows
        exact_one = exact_time if self.exact_start == self.start_time else self.exact_point
        exact: list[float] = []
        after = math.inf
        for t in reversed(times):
            if round(t, 5) == t:
                earlier = min(t, exact_one(t))
                if t - earlier <= (5e-5 if round(t, 4) == t else 5e-6):
                    t = earlier
            after = min(t, after)
            exact.append(after)
        return exact[::-1]

    @property
    def n_steps(self) -> int:
        return int(round((self.exact_end - self.exact_start) / self.dt))

    @property
    def runs_to(self) -> float:
        """
        The end of the last step. It is the end time, unless that is no whole number of
        steps away: a run to day 365 in steps of 7 days ends on day 364.
        """
        end = self.exact_start + self.n_steps * self.dt
        is_whole = math.isclose(end, self.exact_end, rel_tol=1e-15, abs_tol=1e-9)
        return self.exact_end if is_whole else end

    @property
    def timesteps(self) -> np.ndarray:
        """
        Array of time values at the start of each step. They are dt apart. (start + i * dt
        has other last digits, with which a step can miss the point of data that it is on.)
        """
        return np.linspace(self.exact_start, self.runs_to, self.n_steps, endpoint=False)


@dataclass(frozen=True)
class RunInfo:
    """What the elements are told about a run."""
    settings:   SimulationSettings
    name_to_id: dict[str, str]    # {lowercase_element_name: element_id}
    seed:       int = 1
    run:        int = 0           # which of several runs with the same settings

    @property
    def dt(self) -> float:
        return self.settings.dt

    @property
    def n_steps(self) -> int:
        return self.settings.n_steps

    def date_at(self, t: float) -> date:
        """
        The date at t days. Day 0 is the start date; without a calendar it is
        1 January of a year with 365 days, which is repeated.
        """
        # Steps that add up to a whole day can end a hair below it
        days = math.floor(t + 1e-9)
        if self.settings.time_mode == "calendar" and self.settings.start_date is not None:
            return self.settings.start_date + timedelta(days=days)
        return date(2001, 1, 1) + timedelta(days=days % 365)

    def random(self, element_id: str) -> np.random.Generator:
        """
        The random numbers of one element in this run: always the same ones, and
        not affected by what other elements there are.
        """
        return np.random.default_rng([self.seed, self.run, zlib.crc32(element_id.encode())])


@dataclass
class SimState:
    t:       float
    dt:      float
    step:    int
    values:  dict[str, dict[str, float]]  # values[element_id][port_name]
    storage: dict[str, float]             # storage[element_id] for stock elements
    # All outputs as they stood when the current step began (see begin_step)
    step_start: dict[str, dict[str, float]] = field(default_factory=dict)
    run:     RunInfo | None = None
    # memory[element_id]: whatever an element has to remember during a run
    memory:  dict[str, object] = field(default_factory=dict)
    # What went wrong in the steps of this run, such as a formula that failed. An element adds to
    # it, and the log tells it after the run, so that a 0 there is not taken for a real result
    troubles: Troubles = field(default_factory=Troubles)

    def begin_step(self) -> None:
        """
        Remember the outputs before any element computes this step. Those of all
        elements, because a level can be kept in storage or in memory.
        """
        self.step_start = {eid: dict(ports) for eid, ports in self.values.items()}

    def get_step_start(self, element_id: str, port_name: str) -> float:
        """Value at the start of this step; the current value if none was remembered."""
        if element_id in self.step_start:
            return self.step_start[element_id].get(port_name, 0.0)
        return self.get(element_id, port_name)

    def get(self, element_id: str, port_name: str) -> float:
        """Safe read — returns 0.0 if the key is not yet present."""
        return self.values.get(element_id, {}).get(port_name, 0.0)

    def set(self, element_id: str, port_name: str, value: float) -> None:
        if element_id not in self.values:
            self.values[element_id] = {}
        self.values[element_id][port_name] = value


# ── Validation result types (data objects, NOT exceptions) ────────────────────

# People read the message, what is wrong, and the suggestion, what to do. Both are in the words of
# the window, and have no full stop at the end.

@dataclass
class ValidationError:
    code:       str
    element_id: str | None
    message:    str
    suggestion: str = ""


@dataclass
class ValidationWarning:
    code:       str
    element_id: str | None
    message:    str
    suggestion: str = ""


# Error code constants
ERR_NO_ELEMENTS            = "NO_ELEMENTS"
ERR_MISSING_REQUIRED_INPUT = "MISSING_REQUIRED_INPUT"
ERR_CIRCULAR_DEPENDENCY    = "CIRCULAR_DEPENDENCY"
ERR_INVALID_FORMULA        = "INVALID_FORMULA"
ERR_UNKNOWN_REFERENCE      = "UNKNOWN_REFERENCE"
ERR_INVALID_PARAMETER      = "INVALID_PARAMETER"
ERR_EMPTY_TIMESERIES       = "EMPTY_TIMESERIES"
ERR_BOUNDS_VIOLATION       = "BOUNDS_VIOLATION"
ERR_TOO_MANY_VALUES        = "TOO_MANY_VALUES"

# Warning code constants
WARN_UNITS_MISMATCH      = "UNITS_MISMATCH"
WARN_TIMESERIES_SHORT    = "TIMESERIES_SHORT"
WARN_MISSING_DESCRIPTION = "MISSING_DESCRIPTION"
WARN_WATER_BALANCE_ERROR = "WATER_BALANCE_ERROR"
WARN_FEEDBACK_DELAY      = "FEEDBACK_DELAY"
WARN_NOTHING_TO_SHOW     = "NOTHING_TO_SHOW"
WARN_RUN_ONCE            = "RUN_ONCE"
WARN_NAME                = "NAME"

# What to do about a loop. Every message about one ends with it. A Lag alone does not help if the
# formula after it still has the name of the element before it
BREAK_A_LOOP = ("Put a Lag between them to break the loop. If the element after the Lag has a formula, "
                "use the Lag in the formula")


# ── Exception hierarchy ────────────────────────────────────────────────────────

class HydroSimError(Exception):
    """Base for all HydroSim exceptions."""


class SimulationError(HydroSimError):
    """Raised when model validation fails before simulation starts. Its text says what is wrong, for people."""
    def __init__(self, errors: list[ValidationError]):
        from hydrosim.model.fields import sentences     # which needs this module
        self.errors = errors
        super().__init__(sentences(*(text for error in errors for text in (error.message, error.suggestion))))


class SimulationAborted(HydroSimError):
    """Raised when stop() is called during a run."""
    def __init__(self, step: int, t: float, run: int = 0):
        self.step = step
        self.t    = t
        self.run  = run     # which of several runs, from 0 on
        super().__init__(f"Simulation aborted at step {step} (t={t:.2f})")


class RunFailed(HydroSimError):
    """Raised when something unexpected, its __cause__, ends one of several runs."""
    def __init__(self, run: int, runs: int, cause: Exception):
        self.run = run      # from 0 on
        super().__init__(f"In run {run + 1:,} of {runs:,}: {cause}")


class CircularDependencyError(HydroSimError):
    """Raised by ModelGraph when a cycle is detected among non-stock elements."""
    def __init__(self, cycles: list[list[str]]):
        self.cycles = cycles
        super().__init__(f"Circular dependency: {cycles}")


class ExpressionEvaluationError(HydroSimError):
    """Raised by ExpressionParser when formula evaluation fails."""


class ModelFileError(HydroSimError):
    """Raised by ModelSerialiser when a file cannot be parsed."""


class VersionMismatchError(HydroSimError):
    """Raised when file_format_version > CURRENT_FORMAT_VERSION."""
    def __init__(self, file_version: str, current_version: str):
        self.file_version    = file_version
        self.current_version = current_version
        super().__init__(
            "The file was saved by a newer version of HydroSim. It has file format "
            f"{file_version}, and this version can open formats up to {current_version}."
        )


# ── ElementBase abstract class ────────────────────────────────────────────────

class ElementBase(ABC):
    """
    Abstract base class for all HydroSim elements.
    Subclass this for each element type — never instantiate directly.
    """

    # Output ports holding a stored level rather than a flow. Other elements read
    # these at their start-of-step value, so they never affect execution order.
    LEVEL_PORTS: frozenset[str] = frozenset()

    # True if start_step() sets the outputs, before any element computes. Links from
    # such an element never make a loop.
    READY_AT_START: bool = False

    # True if it takes numbers from RunInfo.random(), so that runs with other numbers differ.
    USES_RANDOM: bool = False

    # Inputs that grow in number as they are linked: ("in_", 20) for in_1 up to in_20.
    # _define_ports() adds the first. ModelGraph keeps them linked without gaps and one
    # more free, and leaves the other inputs of the element alone.
    GROWING_INPUT: tuple[str, int] | None = None

    def __init__(
        self,
        name:        str,
        description: str = "",
        element_id:  str | None = None,
        position:    tuple[float, float] = (0.0, 0.0),
    ):
        self.id:          str                 = element_id or str(uuid.uuid4())
        self.name:        str                 = name
        self.description: str                 = description
        self.position:    tuple[float, float] = position

        self._input_ports:  dict[str, Port] = {}
        self._output_ports: dict[str, Port] = {}

        # Subclass version of _define_ports() is called here via Python MRO.
        self._define_ports()

    # ── Port definition ───────────────────────────────────────────────────────

    @abstractmethod
    def _define_ports(self) -> None:
        """
        Populate ports by calling _add_input_port() / _add_output_port().
        Called during __init__, and again by elements whose ports can change.
        """

    def growing_inputs(self) -> list[str]:
        """The present inputs of the kind that GROWING_INPUT describes, in order."""
        return [name for name in self._possible_growing_inputs() if name in self._input_ports]

    def set_input_count(self, count: int) -> None:
        """
        Make the growing inputs exactly the first `count`, in the place that they have
        among the others. All are like the first, but only that one can be required.
        """
        possible = self._possible_growing_inputs()
        if not 1 <= count <= len(possible):
            raise ValueError(f"The number of inputs must be 1 to {len(possible)}, not {count}")
        ports: dict[str, Port] = {}
        for name, port in self._input_ports.items():
            if name not in possible:
                ports[name] = port
            elif name == possible[0]:
                ports[name] = port
                for further in possible[1:count]:
                    ports[further] = replace(port, name=further, required=False)
        self._input_ports = ports

    def _rebuild_ports(self) -> None:
        """Make the ports anew, for values that changed. As many inputs that grow are there as before."""
        count = len(self.growing_inputs())
        self._input_ports.clear()
        self._output_ports.clear()
        self._define_ports()
        if count:
            self.set_input_count(count)

    def _possible_growing_inputs(self) -> list[str]:
        prefix, most = self.GROWING_INPUT or ("", 0)
        return [f"{prefix}{n}" for n in range(1, most + 1)]

    def _add_input_port(
        self, name: str, units: str, description: str, required: bool = False
    ) -> None:
        self._input_ports[name] = Port(name, PortType.INPUT, units, description, required)

    def _add_output_port(self, name: str, units: str, description: str) -> None:
        self._output_ports[name] = Port(
            name, PortType.OUTPUT, units, description, required=False
        )

    # ── Formulas ──────────────────────────────────────────────────────────────

    def formulas(self) -> list[str]:
        """
        The formulas of the element, in a fixed order. If it has any, its inputs are the names
        in them, each once and in the order in which they appear, and it has no others.
        Everything that goes by names (links, renaming, loops, the model check) uses this.
        """
        return []

    def set_formulas(self, texts: list[str]) -> None:
        """Replace all formulas, in the order of formulas(), and with them the inputs."""
        if texts:
            raise ValueError(f"{type(self).__name__} has no formulas")

    # ── Port accessors ────────────────────────────────────────────────────────

    @property
    def input_ports(self) -> dict[str, Port]:
        return dict(self._input_ports)

    @property
    def output_ports(self) -> dict[str, Port]:
        return dict(self._output_ports)

    @property
    def all_ports(self) -> dict[str, Port]:
        return {**self._input_ports, **self._output_ports}

    def get_port(self, name: str) -> Port | None:
        return self.all_ports.get(name)

    # ── Abstract interface ────────────────────────────────────────────────────

    @property
    @abstractmethod
    def category(self) -> ElementCategory:
        """Return the ElementCategory for this element type."""

    @abstractmethod
    def validate(self) -> list[ValidationError]:
        """
        Validate element parameters independently of graph connections.
        Returns a list of ValidationError; empty list means valid.
        """

    @abstractmethod
    def compute(self, state: SimState, connections_in: dict[str, float]) -> None:
        """
        Compute outputs for the current timestep and write them to state.

        Args:
            state:           Current SimState. Read previous stock values from
                             state.storage; write outputs via state.set().
            connections_in:  {port_name: value} resolved by the solver.

        Must call state.set(self.id, port_name, value) for every output port,
        unless start_step() did.
        """

    @abstractmethod
    def to_dict(self) -> dict:
        """
        Serialise to a JSON-compatible dict.
        Must include: id, type (class name string), name, description,
        position, and a 'parameters' sub-dict.
        """

    @classmethod
    @abstractmethod
    def from_dict(cls, data: dict) -> "ElementBase":
        """Deserialise from a dict produced by to_dict()."""

    # ── The run ───────────────────────────────────────────────────────────────
    #
    # Called for the elements that take part in a run, which are those with a link.
    # What an element must remember during a run belongs in state.memory, never on
    # the element, so that runs cannot disturb each other.

    def check_run(self, settings: SimulationSettings) -> list[ValidationError]:
        """
        Why a run with these settings cannot work. Called before a run, and only
        when validate() found nothing.
        """
        return []

    def prepare_run(self, run: RunInfo) -> None:
        """Called once before the first run, for what is the same in every run."""

    def initialise(self, state: SimState) -> None:
        """
        Called at the start of each run, to set the outputs that are known then and
        to fill state.memory. state.run tells which run it is.
        """

    def start_step(self, state: SimState) -> None:
        """Set the outputs for this step. Called only if READY_AT_START is true."""

    def balance_ports(self) -> tuple[str, dict[str, int]] | None:
        """
        For an element that stores water: the output with the stored amount, and all
        inputs and outputs with a flow that changes it, 1 for one that adds water and -1
        for one that takes it. A run adds them up, and the run log reports them. None
        for an element without a water balance.
        """
        return None

    # ── Concrete helpers ──────────────────────────────────────────────────────

    def is_stock(self) -> bool:
        """True for stock elements (WaterStore) that carry state across timesteps."""
        return False

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(id={self.id!r}, name={self.name!r})"
