"""
SimulationRunner — orchestrates a complete simulation run.
Reads from ModelGraph + SimulationSettings; writes to ResultsStore.
Zero PyQt6 dependencies (progress callback is a plain callable).
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import replace
from typing import Callable

import numpy as np

from hydrosim.model.base import (
    RunFailed,
    RunInfo,
    SimState,
    SimulationAborted,
    SimulationError,
    SimulationSettings,
)
from hydrosim.model.fields import runs_text, steps_text

log = logging.getLogger(__name__)

# What the log says instead of making several runs that would all be the same
RUN_ONCE = ("The model is run once and not {:,} times, since every run would be the same: "
            "no Random Value or Rain Generator takes part")


class SimulationRunner:
    """
    Orchestrates a complete simulation run, or several of a model with random elements.

    Typical usage (synchronous, for tests and CLI):
        runner  = SimulationRunner(graph, settings)
        results = runner.run()

    For the GUI, call run() from a QThread and pass progress_callback
    to update a progress bar without blocking the UI thread.
    """

    def __init__(
        self,
        graph:    "ModelGraph",   # type: ignore[name-defined]
        settings: SimulationSettings,
    ):
        self.graph    = graph
        self.settings = settings
        self._stop_requested = False

    # ── Public API ────────────────────────────────────────────────────────────

    def run(
        self,
        progress_callback: Callable[[float], None] | None = None,
        debug_callback:    Callable[["SimState", list, int], None] | None = None,
        debug_interval:    int = 10,
    ) -> "ResultsStore":  # type: ignore[name-defined]
        """
        Execute the full simulation synchronously.

        Steps:
          1. validate()
          2. build_execution_order()
          3. prepare the elements
          4. build_results_store()
          5. for each run: a new state, initialise the elements, timestep_loop()
          6. work out the median and the range of several runs
          7. return ResultsStore

        progress_callback gets the part of all steps that is done, each time that another half
        per cent of them is. debug_callback gets steps of the first run only.

        Raises SimulationError if the model is invalid.
        Raises SimulationAborted if stop() was called before the end, also before the start.
        Raises RunFailed if something unexpected comes up in one of several runs.
        """
        try:
            return self._run(progress_callback, debug_callback, debug_interval)
        finally:
            self._stop_requested = False

    def _run(self, progress_callback, debug_callback, debug_interval) -> "ResultsStore":  # type: ignore
        from hydrosim.engine.solver import TimeStepSolver
        t_start = time.perf_counter()

        self._validate()
        execution_order = self._build_execution_order()
        runs, n         = self._number_of_runs(), self.settings.n_steps

        log.info(
            "Starting simulation: %d elements, %s (dt=%.4f)",
            self.graph.element_count,
            steps_text(n) if runs == 1 else runs_text(runs, n),
            self.settings.dt,
        )
        if runs < self.settings.runs:
            log.info(RUN_ONCE.format(self.settings.runs))
        log.info(
            "Execution order: %s",
            [el.name for el in execution_order],
        )

        info = RunInfo(self.settings, self.graph.build_name_to_id_map(), self.settings.seed)
        for element in execution_order:
            element.prepare_run(info)
        solver   = TimeStepSolver(self.graph)
        results  = self._build_results_store(runs)
        progress = _Progress(progress_callback, runs * n) if progress_callback else None
        troubles = _Troubles()

        for number in range(runs):
            results.begin_run(number)
            state = self._initialise_state(replace(info, run=number))
            if runs > 1:
                state.failures = {}
            try:
                for element in execution_order:
                    element.initialise(state)
                balances = self._open_balances(execution_order, state)
                self._timestep_loop(
                    execution_order, solver, state, results, balances, progress,
                    debug_callback if number == 0 else None, debug_interval
                )
            except SimulationAborted:
                raise
            except Exception as exc:
                if runs == 1:
                    raise
                raise RunFailed(number, runs, exc) from exc
            if runs == 1:
                results.balances = balances
                results.warnings = [
                    f"{place}: a division by 0 in {count:,} of {steps_text(n)}. "
                    "The whole formula was taken as 0 there."
                    for place, count in state.divisions_by_0.items()]
            else:
                troubles.add(state, {
                    self.graph.get_element(eid).name: balance for eid, balance in balances.items()})

        if runs > 1:
            results.warnings = troubles.told(runs)
        results.work_out_ranges(lambda: self._check_stop(results, n, self.settings.runs_to, runs - 1))
        results.run_duration_s = time.perf_counter() - t_start
        self._log_completion(results)
        return results

    def stop(self) -> None:
        """
        Signal the runner to stop after the current timestep completes, or as soon as it begins.
        Thread-safe — can be called from any thread (bool write is atomic in CPython).
        """
        self._stop_requested = True

    # ── Step 1: Validation ────────────────────────────────────────────────────

    def _validate(self) -> None:
        from hydrosim.model.validator import ModelValidator
        validator = ModelValidator(self.graph)
        errors    = validator.validate_all(self.settings)
        if errors:
            raise SimulationError(errors)

    # ── Step 2: Execution order ───────────────────────────────────────────────

    def _build_execution_order(self) -> list:
        """Return topologically sorted elements, excluding isolated ones."""
        from hydrosim.model.validator import ModelValidator
        isolated = ModelValidator(self.graph).get_isolated_element_ids()
        return [el for el in self.graph.get_execution_order()
                if el.id not in isolated]

    def _number_of_runs(self) -> int:
        from hydrosim.model.validator import ModelValidator
        return ModelValidator(self.graph).number_of_runs(self.settings)

    # ── The state at the beginning of a run ──────────────────────────────────

    def _initialise_state(self, run: RunInfo) -> SimState:
        return SimState(
            t=self.settings.exact_start,
            dt=self.settings.dt,
            step=0,
            values={},
            storage={},
            run=run,
        )

    # ── Results store ─────────────────────────────────────────────────────────

    def _build_results_store(self, runs: int) -> "ResultsStore":  # type: ignore
        from hydrosim.engine.results import ResultsStore
        return ResultsStore(
            timesteps=self.settings.timesteps,
            tracked=self.graph.get_charted_outputs(),
            element_names={
                el.id: el.name for el in self.graph.elements.values()
            },
            runs=runs,
            dt=self.settings.dt,
        )

    def _open_balances(self, execution_order: list, state: SimState) -> dict[str, "WaterBalance"]:  # type: ignore
        """A water balance for each element that stores water, by element id."""
        from hydrosim.engine.results import WaterBalance
        balances = {}
        for element in execution_order:
            ports = element.balance_ports()
            if ports:
                stored, flows = ports
                balances[element.id] = WaterBalance(stored, flows, state.get(element.id, stored))
        return balances

    # ── Timestep loop ─────────────────────────────────────────────────────────

    def _timestep_loop(
        self,
        execution_order: list,
        solver:          "TimeStepSolver",              # type: ignore
        state:           SimState,
        results:         "ResultsStore",                # type: ignore
        balances:        dict[str, "WaterBalance"],     # type: ignore
        progress:        "_Progress | None",
        debug_cb:        Callable[["SimState", list, int], None] | None,
        debug_interval:  int,
    ) -> None:
        ready     = [el for el in execution_order if el.READY_AT_START]
        n         = self.settings.n_steps
        dbg_every = max(1, n // debug_interval) if debug_interval > 0 else n + 1

        for i, t in enumerate(self.settings.timesteps):
            self._check_stop(results, i, t, state.run.run)

            state.t    = float(t)       # a plain number: see ExpressionParser.work_out()
            state.step = i
            state.begin_step()

            for element in ready:
                element.start_step(state)

            for element in execution_order:
                connections_in = solver.resolve_inputs(element, state)
                element.compute(state, connections_in)
                if element.id in balances:
                    balances[element.id].add_step(
                        {**connections_in, **state.values[element.id]}, state.dt)

            results.record(i, state)

            if debug_cb is not None and (i % dbg_every == 0 or i == n - 1):
                debug_cb(state, execution_order, i)

            if progress is not None:
                progress.add_step()

    def _check_stop(self, results: "ResultsStore", step: int, t: float, run: int) -> None:  # type: ignore
        if self._stop_requested:
            results.was_stopped = True
            raise SimulationAborted(step, t, run)

    # ── Completion logging ────────────────────────────────────────────────────

    def _log_completion(self, results: "ResultsStore") -> None:  # type: ignore
        steps = results.completed_steps
        log.info(
            "Simulation complete: %s in %.3fs",
            steps_text(steps) if results.runs == 1 else runs_text(results.runs, steps),
            results.run_duration_s,
        )
        for line in results.warnings:
            log.warning(line)

        for element_id, balance in results.balances.items():
            name = self.graph.get_element(element_id).name
            if not math.isfinite(balance.error):
                log.warning("The water balance of '%s' is unknown, since a flow was not a number", name)
            elif not balance.closes:
                log.warning("The water balance of '%s' does not close: error %g", name, balance.error)


class _Progress:
    """Tells which part of all steps is done, each time that another half per cent of them is."""

    PARTS = 200

    def __init__(self, tell: Callable[[float], None], steps: int):
        self._tell  = tell
        self._steps = steps
        self._done  = 0
        self._told  = 0

    def add_step(self) -> None:
        self._done += 1
        parts = self._done * self.PARTS // self._steps
        if parts > self._told:
            self._told = parts
            self._tell(self._done / self._steps)


class _Troubles:
    """What went wrong in some of several runs, to be told once for all of them."""

    def __init__(self):
        self._runs: dict[str, int] = {}     # in how many
        self._more: dict[str, str] = {}     # and what there is to say after that

    def add(self, state: SimState, balances: dict[str, "WaterBalance"]) -> None:  # type: ignore
        """Those of one run, from its state at the end, and the balance of each store by its name."""
        for place in state.divisions_by_0:
            self._add(f"{place}: a division by 0", ". The whole formula was taken as 0 in those steps.")
        for place, reason in state.failures.items():
            self._add(f"{place} could not be worked out", f", and was 0 in those steps: {reason}")
        for name, balance in balances.items():
            if balance.steps.get("overflow"):
                self._add(f"'{name}' overflowed")
            if not math.isfinite(balance.error):
                self._add(f"The water balance of '{name}' is unknown", ", since a flow was not a number")
            elif not balance.closes:
                self._add(f"The water balance of '{name}' does not close")

    def _add(self, what: str, more: str = "") -> None:
        self._runs[what] = self._runs.get(what, 0) + 1
        self._more.setdefault(what, more)

    def told(self, runs: int) -> list[str]:
        return [f"{what} in {count:,} of {runs:,} runs{self._more[what]}" for what, count in self._runs.items()]
