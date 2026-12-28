"""
ModelValidator — validates a ModelGraph before simulation.
All checks are read-only. Zero PyQt6 dependencies.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from numbers import Integral

from hydrosim.model.base import (
    BREAK_A_LOOP,
    ERR_CIRCULAR_DEPENDENCY,
    ERR_INVALID_PARAMETER,
    ERR_MISSING_REQUIRED_INPUT,
    ERR_NO_ELEMENTS,
    ERR_TOO_MANY_VALUES,
    ERR_UNKNOWN_REFERENCE,
    HIGHEST_SEED,
    MOST_RUNS,
    POINT_TOLERANCE,
    WARN_FEEDBACK_DELAY,
    WARN_MISSING_DESCRIPTION,
    WARN_NAME,
    WARN_NOTHING_TO_SHOW,
    WARN_RUN_ONCE,
    WARN_UNITS_MISMATCH,
    WARN_TIMESERIES_SHORT,
    ElementBase,
    InterpolationType,
    SimulationSettings,
    ValidationError,
    ValidationWarning,
)
from hydrosim.model.fields import is_finite, number_text, runs_text, sentences

WARN_ISOLATED_ELEMENT = "ISOLATED_ELEMENT"

# What all runs together can keep: 400 MB
MOST_VALUES = 50_000_000

# A loop of more elements is shown without its middle
_MOST_SHOWN = 5

# Times that were typed with four decimals add up to so many days too much at the most
_ROUNDED = 1e-4


@dataclass
class LeftOutWarning(ValidationWarning):
    """That an element is not linked. `faults` are the errors that it would give if it was, which its message names."""
    faults: tuple[ValidationError, ...] = ()


@dataclass(frozen=True)
class _Name:
    """A name in the formulas of an element, which is one of its inputs."""
    user:      ElementBase
    reference: str                      # as it is written: "Dam" or "Dam.overflow"
    is_linked: bool
    means:     ElementBase | None       # None if there is no such element
    output:    str | None               # None if that has no such output

    @property
    def lacks_a_link(self) -> bool:
        """True if there is what it names, and only the link from it is missing."""
        return self.output is not None and not self.is_linked


class ModelValidator:
    """
    Validates a ModelGraph before simulation.
    Call validate_all() to collect every blocking error.
    Call get_warnings() for non-blocking issues that are logged before the run.
    What is found is told once: one cause is one error or one warning. problems_of() in
    problems.py puts all of it in one list.
    """

    def __init__(self, graph: "ModelGraph"):  # type: ignore[name-defined]
        self.graph = graph

    # ── Public API ────────────────────────────────────────────────────────────

    def validate_all(
        self, settings: SimulationSettings | None = None
    ) -> list[ValidationError]:
        """
        Run all checks. Returns combined list of errors.
        Simulation must not proceed if this list is non-empty.
        With settings, the elements also check whether a run with them can work.
        """
        errors: list[ValidationError] = []
        of_the_runs = [] if settings is None else self._check_runs(settings)
        errors.extend(self._check_model_not_empty())
        # An element need not look at a run that is too long
        errors.extend(self._check_element_parameters(None if of_the_runs else settings))
        errors.extend(self._check_inputs_and_loops(settings))
        return errors + of_the_runs

    def check_steps(self, settings: SimulationSettings) -> list[ValidationError]:
        """
        The run must have a step. Not a part of validate_all(), because the runner can make a
        run without any, which has no results. For people that is of no use.
        """
        if settings.n_steps >= 1:
            return []
        return [ValidationError(
            code=ERR_INVALID_PARAMETER,
            element_id=None,
            message="The run settings give no timestep",
            suggestion="Enter a later end time or a smaller timestep in Run > Settings",
        )]

    def validate_element(self, element_id: str) -> list[ValidationError]:
        """Validate a single element's own parameters. Used by GUI for live feedback."""
        el = self.graph.get_element(element_id)
        return el.validate()

    def get_warnings(
        self,
        settings: "SimulationSettings | None" = None,  # type: ignore[name-defined]
    ) -> list[ValidationWarning]:
        """Non-blocking issues. Simulation proceeds but these are written to the log."""
        warnings: list[ValidationWarning] = []
        warnings.extend(self._warn_isolated_elements(settings))
        warnings.extend(self._warn_feedback_delay(settings))
        warnings.extend(self._warn_units_mismatch())
        warnings.extend(self._warn_timeseries_too_short(settings))
        warnings.extend(self._warn_nothing_to_show())
        warnings.extend(self._warn_run_once(settings))
        warnings.extend(self._warn_names())
        warnings.extend(self._warn_missing_descriptions())
        return warnings

    def number_of_runs(self, settings: SimulationSettings) -> int:
        """
        How many runs are made: as many as the settings ask for, if a random element takes
        part. Without one all of them would be the same, and one is enough.
        """
        if settings.runs == 1:
            return 1
        isolated = self.get_isolated_element_ids()
        is_random = any(el.USES_RANDOM and el.id not in isolated for el in self.graph.elements.values())
        return settings.runs if is_random else 1

    def get_isolated_element_ids(self) -> set[str]:
        """
        Return IDs of elements that have no connections whatsoever
        (neither incoming nor outgoing).  These are safe to skip.
        """
        connected: set[str] = set()
        for conn in self.graph.connections.values():
            connected.add(conn.from_element_id)
            connected.add(conn.to_element_id)
        return {eid for eid in self.graph.elements if eid not in connected}

    # ── Blocking checks ───────────────────────────────────────────────────────

    def _check_model_not_empty(self) -> list[ValidationError]:
        if self.graph.element_count == 0:
            return [ValidationError(
                code=ERR_NO_ELEMENTS,
                element_id=None,
                message="The model is empty",
                suggestion="Add elements to it first",
            )]
        return []

    def _check_element_parameters(
        self, settings: SimulationSettings | None
    ) -> list[ValidationError]:
        """
        Call validate() on every element that takes part in the run, and check_run() on
        those that passed. What is wrong with the others is in _warn_isolated_elements().
        """
        isolated = self.get_isolated_element_ids()
        errors: list[ValidationError] = []
        for el in self.graph.elements.values():
            if el.id in isolated:
                continue
            found = el.validate()
            if not found and settings is not None:
                found = el.check_run(settings)
            errors.extend(found)
        return errors

    def _check_runs(self, settings: SimulationSettings) -> list[ValidationError]:
        """The number of runs and the seed must be allowed, and the results not too large."""
        errors = [
            ValidationError(ERR_INVALID_PARAMETER, None, f"{what} must be a whole number from {low} to {high:,}",
                            "Change it in Run > Settings")
            for what, value, low, high in (
                ("The number of runs", settings.runs, 1, MOST_RUNS),
                ("The random seed", settings.seed, 0, HIGHEST_SEED))
            if not (isinstance(value, Integral) and low <= value <= high)]
        if errors:
            return errors

        runs, steps = self.number_of_runs(settings), settings.n_steps
        series = len(self.graph.get_charted_outputs())
        charts = f"{series:,} charted output{'' if series == 1 else 's'}"
        # Without a chart, a run still has its times
        most_steps = MOST_VALUES // max(series, 1)
        if steps > most_steps:      # by far, perhaps: the number itself can have 300 digits
            return [ValidationError(
                code=ERR_TOO_MANY_VALUES,
                element_id=None,
                message=(
                    f"The run settings give too many steps. {f'With {charts} at' if series else 'At'} "
                    f"most {most_steps:,} are possible"),
                # A run without charts keeps as many steps as with a single one
                suggestion=("Enter an earlier end time or a longer timestep"
                            + (", or put fewer outputs in charts" if series > 1 else "")),
            )]
        if runs * steps * series <= MOST_VALUES:
            return []
        fitting = MOST_VALUES // (steps * series)
        fewer   = f"Make at most {fitting:,} runs" if fitting > 1 else "Make a single run"
        return [ValidationError(
            code=ERR_TOO_MANY_VALUES,
            element_id=None,
            message=(
                f"{runs_text(runs, steps)} with {charts} "
                f"give {runs * steps * series:,} values, and at most {MOST_VALUES:,} can be kept"),
            suggestion=f"{fewer}, or use a longer timestep or fewer outputs in charts",
        )]

    def _check_inputs_and_loops(self, settings: SimulationSettings | None) -> list[ValidationError]:
        """
        Every input that is needed must have a link, and no elements may wait for each other.
        Elements without any link are left out of a run, see _warn_isolated_elements().

        The inputs of formulas are the names in them. If a name is wrong, that is told, and not
        also that it has no link. If links are missing that would only make a loop, the loop is told.
        """
        isolated = self.get_isolated_element_ids()
        linked   = {(c.to_element_id, c.to_port_name) for c in self.graph.connections.values()}
        names    = self._names_in_formulas()
        loops    = self.graph.loops(
            (name.means.id, name.user.id) for its_names in names.values() for name in its_names if name.lacks_a_link)

        errors: list[ValidationError] = []
        for el in self.graph.elements.values():
            if el.id in isolated:
                continue
            if not el.formulas():
                errors.extend(
                    ValidationError(
                        code=ERR_MISSING_REQUIRED_INPUT,
                        element_id=el.id,
                        message=f"'{el.name}' has nothing linked to its input '{port_name}'",
                        suggestion="Link an output to this input",
                    )
                    for port_name, port in el.input_ports.items()
                    if port.required and (el.id, port_name) not in linked)
                continue
            errors.extend(self._wrong_names(names[el.id]))
            errors.extend(
                ValidationError(
                    code=ERR_MISSING_REQUIRED_INPUT,
                    element_id=el.id,
                    message=f"'{el.name}': {_formula(el)} uses '{name.reference}', but the link is missing",
                    suggestion=(f"Draw a link from the output '{name.output}' of '{name.means.name}' "
                                f"to the input '{name.reference}' of '{el.name}'"),
                )
                for name in names[el.id]
                if name.lacks_a_link and not any({el.id, name.means.id} <= group for group in loops))

        # A loop among elements that are left out stops no run
        errors.extend(self._loop_error(loop, settings) for group, loop in loops.items() if not group <= isolated)
        return errors

    def _names_in_formulas(self) -> dict[str, list[_Name]]:
        """
        The names in the formulas of each element that has some, by its id. If a formula uses one
        as a function, such as "Rain(3)", the element itself says so, and the name is left out.
        """
        from hydrosim.model.editing import output_named
        elements: dict[str, ElementBase] = {}
        for el in self.graph.elements.values():
            elements.setdefault(el.name.lower(), el)
        linked = {(c.to_element_id, c.to_port_name) for c in self.graph.connections.values()}

        names: dict[str, list[_Name]] = {}
        for el in self.graph.elements.values():
            formulas = el.formulas()
            if not formulas:
                continue
            names[el.id] = []
            for reference in el.input_ports:
                element_name, _, output = reference.partition(".")
                means     = elements.get(element_name.lower())
                is_linked = (el.id, reference) in linked
                if not (means and is_linked) and _is_called(reference, formulas) and el.validate():
                    continue
                names[el.id].append(_Name(el, reference, is_linked, means, means and output_named(means, output)))
        return names

    def _wrong_names(self, names: list[_Name]) -> list[ValidationError]:
        """What is wrong with the names in the formulas of one element, apart from missing links."""
        errors:  list[ValidationError] = []
        unknown: set[str] = set()
        for name in names:
            element_name, _, output = name.reference.partition(".")
            if name.means is None:
                if element_name.lower() in unknown:
                    continue
                unknown.add(element_name.lower())
                code, problem = ERR_UNKNOWN_REFERENCE, f"'{element_name}', but no element has that name"
                similar = self._similar_name(element_name, name.user)
                # A name can be similar by chance, if the element that was meant is deleted
                advice  = (f"Did you mean '{similar}'? If not, add an element with the name '{element_name}'" if similar
                           else "Correct the name, or add an element with this name")
            elif name.output is None and not name.is_linked:
                code, outputs = ERR_MISSING_REQUIRED_INPUT, name.means.output_ports
                problem = f"'{name.reference}', but '{name.means.name}' has no output"
                if output:
                    problem += f" '{output}'"
                advice = (f"Use one of the outputs of '{name.means.name}': {_quoted(outputs)}" if outputs
                          else "Use an element that has an output")
            else:
                continue
            errors.append(ValidationError(
                code, name.user.id, f"'{name.user.name}': {_formula(name.user)} uses {problem}", advice))
        return errors

    def _similar_name(self, name: str, user: ElementBase) -> str | None:
        """The element that a formula of `user` may mean by a name that does not exist."""
        from hydrosim.engine.parser import ExpressionParser, spelling_problem
        return ExpressionParser.suggest_correction(name, [
            el.name for el in self.graph.elements.values()
            if el is not user and el.output_ports and not spelling_problem(el.name)])

    def _loop_error(self, loop: list[str], settings: SimulationSettings | None) -> ValidationError:
        """One that waits for itself is a loop as well."""
        first, *others = (self.graph.get_element(element_id) for element_id in loop)
        if not others:
            message    = f"'{first.name}': {_formula(first)} uses '{first.name}' itself"
            suggestion = (f"For its value in the step before, link it to a Lag with a delay of {_one_step(settings)} "
                          "and use the Lag in the formula")
        else:
            shown = [f"'{el.name}'" for el in (first, *others, first)]
            many  = f" of {len(loop):,} elements" if len(loop) > _MOST_SHOWN else ""
            if many:
                shown[3:-2] = ["…"]
            message    = f"{' → '.join(shown)} is a loop{many}, so none of them can be calculated first"
            suggestion = BREAK_A_LOOP
        return ValidationError(ERR_CIRCULAR_DEPENDENCY, first.id, message, suggestion)

    # ── Warning checks ────────────────────────────────────────────────────────

    def _warn_isolated_elements(self, settings: SimulationSettings | None) -> list[ValidationWarning]:
        """
        Warn for every element that has no connections at all.
        These elements exist on the canvas but play no role in the simulation.
        What is wrong with one does not stop a run, and is named here. If only the link to a formula
        is missing that needs it, the error of that formula tells it.
        """
        isolated = self.get_isolated_element_ids()
        names    = self._names_in_formulas()
        needed   = {name.means.id for user_id, its_names in names.items() if user_id not in isolated
                    for name in its_names if name.lacks_a_link}
        warnings = []
        for el in self.graph.elements.values():
            if el.id not in isolated:
                continue
            its_names = names.get(el.id, [])
            errors    = el.validate() + self._wrong_names(its_names)
            if any(name.lacks_a_link and name.means is el for name in its_names):
                errors.append(self._loop_error([el.id], settings))
            if not errors and el.id in needed:
                continue
            message = f"'{el.name}' is not linked and is left out"
            if errors:
                message += f". It also needs attention: {'; '.join(without_name(e.message, el.name) for e in errors)}"
            advice = [error.suggestion for error in errors if error.suggestion]
            link   = f"Link {_quoted([el.name]) if advice else 'it'}, or delete it if it is not needed"
            warnings.append(LeftOutWarning(
                WARN_ISOLATED_ELEMENT, el.id, message, sentences(*advice, link).removesuffix("."), tuple(errors)))
        return warnings

    def _warn_nothing_to_show(self) -> list[ValidationWarning]:
        """A run keeps only what is linked to a chart."""
        if self.graph.get_charted_outputs():
            return []
        return [ValidationWarning(
            code=WARN_NOTHING_TO_SHOW,
            element_id=None,
            message="No output is linked to a Time History, so there will be nothing to show",
            suggestion="Link the outputs that you want to see to one",
        )]

    def _warn_run_once(self, settings: SimulationSettings | None) -> list[ValidationWarning]:
        """Why there is one run where the settings ask for several. A number that is not possible is an error."""
        if (settings is None or not isinstance(settings.runs, Integral)
                or not self.number_of_runs(settings) < settings.runs <= MOST_RUNS):
            return []
        if any(el.USES_RANDOM for el in self.graph.elements.values()):     # none is linked, or there were several runs
            why, advice = "nothing random is linked, so the model", "Link the random elements"
        else:
            why, advice = "nothing in the model is random, so it", "Add a Random Value or a Rain Generator"
        return [ValidationWarning(
            code=WARN_RUN_ONCE,
            element_id=None,
            message=f"{settings.runs:,} runs are asked for, but {why} is run once",
            suggestion=f"{advice}, or set the number of runs to 1 in Run > Settings",
        )]

    def _warn_names(self) -> list[ValidationWarning]:
        """
        Names that two elements have, or that a formula cannot use. The window accepts none of
        them, but a file that was made by hand or by an earlier version can have them, and runs.
        """
        from hydrosim.engine.parser import spelling_problem
        same: dict[str, list[ElementBase]] = {}     # in formulas, "Rain" and "rain" are the same
        for el in self.graph.elements.values():
            same.setdefault(el.name.strip().lower(), []).append(el)

        warnings: list[ValidationWarning] = []
        for first, *others in same.values():
            count = 1 + len(others)
            if not first.name.strip():
                warnings.append(ValidationWarning(
                    WARN_NAME, first.id, f"{'An element has' if count == 1 else f'{count} elements have'} no name",
                    f"Give {'it' if count == 1 else 'each'} one, so that formulas and results can name it"))
                continue
            if others:      # the first one had the name before
                warnings.append(ValidationWarning(
                    WARN_NAME, others[0].id, f"{count} elements have the name '{first.name}'",
                    "Give each a name of its own, so that formulas and results can tell them apart"))
            problem = spelling_problem(first.name)
            if problem:
                its_own = f"Name '{first.name}' "
                message = problem.removeprefix("Name ") if problem.startswith(its_own) else f"'{first.name}': {problem}"
                warnings.append(ValidationWarning(WARN_NAME, first.id, message, "Give it another name"))
        return warnings

    def _warn_feedback_delay(self, settings: SimulationSettings | None) -> list[ValidationWarning]:
        """
        Warn for each stock flow that a loop forces to arrive one step late. With the Lag of the
        advice in the same place the results are the same, but the user has said that it is right.
        """
        # Two links from the same output to the same element are told once
        flows = dict.fromkeys((conn.from_element_id, conn.from_port_name, conn.to_element_id)
                              for conn in self.graph.get_feedback_connections())
        warnings: list[ValidationWarning] = []
        for from_id, output, to_id in flows:
            source, receiver = self.graph.get_element(from_id), self.graph.get_element(to_id)
            start = _starting_flow(source)
            lag   = f"a delay of {_one_step(settings)}" + (f" and a starting value of {start}" if start else "")
            if receiver.formulas():     # with the Lag beside it, the flow itself would still arrive late
                lag += f"{',' if start else ''} and use it in the formula"
            warnings.append(ValidationWarning(
                code=WARN_FEEDBACK_DELAY,
                element_id=to_id,
                message=(f"'{source.name}.{output}' → '{receiver.name}' is part of a loop, "
                         "so it arrives one timestep late"),
                suggestion=(f"If the delay is right, put a Lag there with {lag}. "
                            "If not, use a shorter timestep to make it smaller"),
            ))
        return warnings

    def _warn_units_mismatch(self) -> list[ValidationWarning]:
        """
        For each connection, warn if the source and destination port units differ
        and neither is '-' (dimensionless).
        """
        warnings: list[ValidationWarning] = []
        for conn in self.graph.connections.values():
            from_el = self.graph.get_element(conn.from_element_id)
            to_el   = self.graph.get_element(conn.to_element_id)
            from_port = from_el.output_ports.get(conn.from_port_name)
            to_port   = to_el.input_ports.get(conn.to_port_name)
            if from_port is None or to_port is None:
                continue
            if (
                from_port.units != to_port.units
                and from_port.units != "-"
                and to_port.units  != "-"
            ):
                warnings.append(ValidationWarning(
                    code=WARN_UNITS_MISMATCH,
                    element_id=conn.to_element_id,
                    message=(
                        f"Units do not match: '{from_el.name}.{conn.from_port_name}' {_has_units(from_port.units)}, "
                        f"and '{to_el.name}.{conn.to_port_name}' {_has_units(to_port.units)}"
                    ),
                    suggestion="Check the numbers and the units, as nothing is converted",
                ))
        return warnings

    def _warn_timeseries_too_short(
        self, settings: "SimulationSettings | None"
    ) -> list[ValidationWarning]:
        """
        Warn if the data of a TimeSeries end too early for the last step. When that begins, a value
        is read for the last time. With Linear the rows have to go so far. With Step the last row
        holds on, see _last_row_needed(), unless there is only this one.
        """
        if settings is None or settings.n_steps < 1:
            return []

        from hydrosim.model.elements.timeseries import TimeSeries
        isolated  = self.get_isolated_element_ids()
        last_step = settings.exact_start + (settings.n_steps - 1) * settings.dt
        warnings: list[ValidationWarning] = []

        for el in self.graph.elements.values():
            if not isinstance(el, TimeSeries) or not el.data or el.id in isolated:
                continue
            data_end = el.data[-1][0]
            if not is_finite(data_end) or settings.exact_point(data_end) >= last_step - POINT_TOLERANCE:
                continue
            if el.validate():       # rows in a wrong order are told already
                continue
            needed: float | None = last_step
            if el.interpolation == InterpolationType.STEP and len(el.data) > 1:
                needed = _last_row_needed([settings.exact_point(row[0]) for row in el.data[-5:]], last_step)
            if needed is None:
                continue
            warnings.append(ValidationWarning(
                code=WARN_TIMESERIES_SHORT,
                element_id=el.id,
                message=(
                    f"The data of '{el.name}' end on day {number_text(data_end)}, and the run goes on "
                    f"to day {number_text(settings.runs_to)} with the last value"
                ),
                suggestion=(f"Add rows up to day {number_text(needed)}, or enter an earlier end time "
                            "in Run > Settings"),
            ))
        return warnings

    def _warn_missing_descriptions(self) -> list[ValidationWarning]:
        """Warn for elements with empty description fields."""
        warnings: list[ValidationWarning] = []
        for el in self.graph.elements.values():
            if not (isinstance(el.description, str) and el.description.strip()):    # a file can have null
                warnings.append(ValidationWarning(
                    code=WARN_MISSING_DESCRIPTION,
                    element_id=el.id,
                    message=f"'{el.name}' has no description",
                    suggestion="Write what it stands for, for others who read the model",
                ))
        return warnings


# ── Time series ───────────────────────────────────────────────────────────────

def _last_row_needed(times: list[float], last_step: float) -> float | None:
    """
    The day up to which a series needs rows, if each row holds until the next one, or None if
    its rows are enough. `times` are those of its last five rows.

    The last row holds for as long as the longest distance between these. So daily data are
    complete with the last day, and monthly data with the last month. Five rows, because months
    and years are not equally long: of four years in a row, one is a leap year.
    """
    distances = [later - time for time, later in zip(times, times[1:])]
    longest   = max(distances)
    if last_step <= times[-1] + longest - _ROUNDED:
        return None
    if longest - min(distances) > 1e-9 or longest <= _ROUNDED:
        return last_step        # nobody knows on which days the next rows would be
    return times[-1] + (last_step - times[-1] + _ROUNDED) // longest * longest


# ── Parts of the texts ────────────────────────────────────────────────────────

def without_name(text: str, name: str) -> str:
    """What is wrong with an element, for a place that names it already."""
    return text.removeprefix(f"'{name}': ")


def _formula(element: ElementBase) -> str:
    return "The formula" if len(element.formulas()) == 1 else "A formula"


def _one_step(settings: SimulationSettings | None) -> str:
    """
    The delay of a Lag that gives a value one timestep late, to type in its settings: "0.25 days".
    A new Lag has a delay of a day. The number is the one that the run settings show.
    """
    if settings is None or settings.dt < 1e-10 or not is_finite(settings.dt):
        return "one timestep"       # for the last two, its settings have no number
    # Of a shorter one, which only a file can have, six decimals can be two timesteps
    days = round(settings.dt, 6) if settings.dt >= 1e-6 else settings.dt
    return f"{_as_typed(days)} {'day' if days == 1 else 'days'}"


def _starting_flow(source: ElementBase) -> str:
    """What a flow of this element is before the first step, to type in its settings, or "" for 0, as in a new Lag."""
    from hydrosim.model.elements.routing import Routing
    flow = source.starting_flow if isinstance(source, Routing) else 0
    return _as_typed(flow) if is_finite(flow) and round(flow, 10) else ""


def _as_typed(number: float) -> str:
    """As the box of the setting takes it, which has ten decimals and no exponent: 5e-05 as "0.00005"."""
    return f"{number:.10f}".rstrip("0").rstrip(".")


def _is_called(name: str, formulas: list[str]) -> bool:
    """True if one of the formulas uses the name as a function, with a bracket after it."""
    called = re.compile(rf"(?<![\w.]){re.escape(name)}\s*\(")
    return any(map(called.search, formulas))


def _quoted(names: Iterable[str]) -> str:
    return ", ".join(f"'{name}'" for name in names)


def _has_units(units: str) -> str:
    return f"is in {units}" if units.strip() else "has no units"
