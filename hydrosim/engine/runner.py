"""
SimulationRunner — orchestrates a complete simulation run.
Reads from ModelGraph + SimulationSettings; writes to ResultsStore.
Zero PyQt6 dependencies (progress callback is a plain callable).
"""
from __future__ import annotations

import logging
import math
import time
from typing import Callable

import numpy as np

from hydrosim.model.base import (
    RunInfo,
    SimState,
    SimulationAborted,
    SimulationError,
    SimulationSettings,
)

log = logging.getLogger(__name__)


class SimulationRunner:
    """
    Orchestrates a complete simulation run.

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
          4. initialise_state()
          5. initialise the elements
          6. build_results_store()
          7. timestep_loop()
          8. return ResultsStore

        Raises SimulationError if the model is invalid.
        Raises SimulationAborted if stop() was called during the run.
        """
        self._stop_requested = False
        t_start = time.perf_counter()

        self._validate()
        execution_order = self._build_execution_order()

        log.info(
            "Starting simulation: %d elements, %d steps (dt=%.4f)",
            self.graph.element_count,
            self.settings.n_steps,
            self.settings.dt,
        )
        log.info(
            "Execution order: %s",
            [el.name for el in execution_order],
        )

        run = RunInfo(self.settings, self.graph.build_name_to_id_map())
        for element in execution_order:
            element.prepare_run(run)
        state = self._initialise_state(run)
        for element in execution_order:
            element.initialise(state)
        results = self._build_results_store(execution_order)
        results.balances = self._open_balances(execution_order, state)

        self._timestep_loop(
            execution_order, state, results,
            progress_callback, debug_callback, debug_interval
        )

        results.run_duration_s = time.perf_counter() - t_start
        self._log_completion(results)
        return results

    def stop(self) -> None:
        """
        Signal the runner to stop after the current timestep completes.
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

    # ── Step 4: State initialisation ─────────────────────────────────────────

    def _initialise_state(self, run: RunInfo) -> SimState:
        return SimState(
            t=self.settings.exact_start,
            dt=self.settings.dt,
            step=0,
            values={},
            storage={},
            run=run,
        )

    # ── Step 6: Results store ─────────────────────────────────────────────────

    def _build_results_store(self, execution_order: list) -> "ResultsStore":  # type: ignore
        from hydrosim.engine.results import ResultsStore
        from hydrosim.model.elements.timehistory import TimeHistoryResult

        # Collect only ports that feed into a TimeHistoryResult
        tracked: list[tuple[str, str]] = []
        seen:    set[tuple[str, str]]  = set()

        for el in self.graph.elements.values():
            if isinstance(el, TimeHistoryResult):
                for conn in self.graph.get_connections_to(el.id):
                    key = (conn.from_element_id, conn.from_port_name)
                    if key not in seen:
                        tracked.append(key)
                        seen.add(key)

        return ResultsStore(
            timesteps=self.settings.timesteps,
            tracked=tracked,
            element_names={
                el.id: el.name for el in self.graph.elements.values()
            },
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

    # ── Step 7: Timestep loop ─────────────────────────────────────────────────

    def _timestep_loop(
        self,
        execution_order: list,
        state:           SimState,
        results:         "ResultsStore",   # type: ignore
        progress_cb:     Callable[[float], None] | None,
        debug_cb:        Callable[["SimState", list, int], None] | None = None,
        debug_interval:  int = 10,
    ) -> None:
        from hydrosim.engine.solver import TimeStepSolver
        solver    = TimeStepSolver(self.graph)
        ready     = [el for el in execution_order if el.READY_AT_START]
        n         = self.settings.n_steps
        dbg_every = max(1, n // debug_interval) if debug_interval > 0 else n + 1

        for i, t in enumerate(self.settings.timesteps):
            if self._stop_requested:
                results.was_stopped = True
                raise SimulationAborted(step=i, t=t)

            state.t    = t
            state.step = i
            state.begin_step()

            for element in ready:
                element.start_step(state)

            for element in execution_order:
                connections_in = solver.resolve_inputs(element, state)
                element.compute(state, connections_in)
                if element.id in results.balances:
                    results.balances[element.id].add_step(
                        {**connections_in, **state.values[element.id]}, state.dt)

            results.record(i, state)

            if debug_cb is not None and (i % dbg_every == 0 or i == n - 1):
                debug_cb(state, execution_order, i)

            if progress_cb is not None:
                progress_cb((i + 1) / n)

    # ── Step 8: Completion logging ────────────────────────────────────────────

    def _log_completion(self, results: "ResultsStore") -> None:  # type: ignore
        log.info(
            "Simulation complete: %d steps in %.3fs",
            results.completed_steps,
            results.run_duration_s,
        )

        for element_id, balance in results.balances.items():
            name = self.graph.get_element(element_id).name
            if not math.isfinite(balance.error):
                log.warning("The water balance of '%s' is unknown, since a flow was not a number", name)
            elif not balance.closes:
                log.warning("The water balance of '%s' does not close: error %g", name, balance.error)
