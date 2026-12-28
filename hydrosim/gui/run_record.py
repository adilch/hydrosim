"""
What the last check and the last runs said, and what follows from it for the bottom line, the list
of problems and the marks on the cards. It has no widget, and knows nothing of the window.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from hydrosim.gui.bottom_line import RunState
from hydrosim.model.fields import runs_text, steps_text
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level, Problem, element_named_in

if TYPE_CHECKING:
    from hydrosim.engine.results import ResultsStore

# New results wait for the dialogs of the results window. If one of the main window is opened just
# when the last of these is closed, they wait for that one as well
NEW_ONES_ARE_READY = "New results are ready"
NEW_ONES_WAIT      = "They are shown when you close the open dialog."


class RunRecord:
    """
    The problems of the last check, the results of the last runs, and what was said about them.

    Results and failures are kept with the snapshot.numbers of the model that ran. The questions
    below that compare these with the model as it is now take `numbers`, a function that gives them.
    They take a while with a long series, so it is called only if there is something to compare.
    """

    def __init__(self):
        self.problems:    list[Problem] = []            # of the last check
        self.results:     ResultsStore | None = None    # those that are shown
        self.run_numbers: str | None = None             # snapshot.numbers of what gave these
        self._waiting:    tuple[ResultsStore, str] | None = None   # results that cannot be shown yet, and their numbers
        self._run_lines:  list[Problem] = []            # what the run said that gave the newest results
        self._failure:    tuple[Problem, str] | None = None        # why the last run failed, if it did, and its numbers
        self._said:       tuple[RunState, str] | None = None       # what was done last, until the next edit

    # ── What happens ──────────────────────────────────────────────────────────

    def begin_run(self) -> None:
        """The results of the run before stay until there are new ones, and so does what it said."""
        self._said    = None
        self._failure = None

    def take_lines(self, results: ResultsStore, graph: ModelGraph) -> None:
        """Keep what a run said that gave these results. graph is the model that ran."""
        self._run_lines = [
            *(self._line_of_a_run(Level.WARNING, line, graph) for line in results.warnings),
            *(self._line_of_a_run(Level.NOTE, line, graph) for line in results.notes)]

    def let_wait(self, results: ResultsStore, numbers: str) -> None:
        """Keep new results that cannot be shown yet."""
        self._waiting = results, numbers

    def take_results(self, results: ResultsStore, numbers: str) -> None:
        """These results are shown from now on, in place of the old ones."""
        self._waiting    = None
        self.results     = results
        self.run_numbers = numbers

    def fail(self, msg: str, graph: ModelGraph, numbers: str) -> None:
        """Keep why a run failed. graph is the model that ran."""
        self._failure = self._line_of_a_run(Level.ERROR, f"The run failed: {msg}", graph), numbers

    def say(self, text: str, state: RunState = RunState.READY) -> None:
        """What was done last. The bottom line says it until say_no_more()."""
        self._said = state, text

    def say_no_more(self) -> None:
        self._said = None

    def clear(self) -> None:
        """Forget the runs and what was said. The problems of the last check stay."""
        self.results     = None
        self.run_numbers = None
        self._waiting    = None
        self._run_lines  = []
        self._failure    = None
        self._said       = None

    @staticmethod
    def _line_of_a_run(level: Level, line: str, graph: ModelGraph) -> Problem:
        """
        A line that a run wrote, with the element that it names in the model that ran. From then on
        the id tells which one it is: the element can get another name, and another one can get this.
        """
        return Problem(level, line, element_id=element_named_in(graph, line))

    # ── What follows from it ──────────────────────────────────────────────────

    @property
    def has_failed(self) -> bool:
        """Whether the last run failed."""
        return self._failure is not None

    def out_of_date(self, numbers: Callable[[], str]) -> bool:
        """Whether the results that are shown are those of another model than the present one."""
        return self.results is not None and self.run_numbers != numbers()

    @property
    def _newest(self) -> tuple[ResultsStore, str] | None:
        """The results of the last run that gave any, and its numbers. Those that are shown can be older."""
        shown = None if self.results is None else (self.results, self.run_numbers)
        return self._waiting or shown

    def run_state(self, numbers: Callable[[], str]) -> tuple[RunState, str, bool, str]:
        """
        What the bottom line says about the results, if no run is going on: the state, the text,
        whether a run would give other results, and the tooltip. The first of these that is true.
        """
        results, their_numbers = self._newest or (None, None)
        old = results is not None and their_numbers != numbers()    # else a run would give the same again
        tip = ""
        if self._waiting is not None:
            state, text, tip = RunState.WAITING, NEW_ONES_ARE_READY, NEW_ONES_WAIT
        elif self._said is not None:
            state, text = self._said
            if old:
                text += ", results out of date"
                state = RunState.OUT_OF_DATE if state is RunState.READY else state
        elif old:
            state, text = RunState.OUT_OF_DATE, "Results out of date"
        elif results is not None:
            runs, steps = results.runs, results.completed_steps
            state, text = RunState.FINISHED, f"Finished, {steps_text(steps) if runs == 1 else runs_text(runs, steps)}"
        else:
            state, text = RunState.READY, "Ready"
        return state, text, old, tip

    def told(self, graph: ModelGraph, numbers: Callable[[], str]) -> tuple[list[Problem], list[Problem]]:
        """
        The problems that count now, and what the list shows of the runs. Those of the last check
        count, and what a run said if the model is the one that ran. If there is no such run, the
        last one stays in the list without being counted. graph is the model as it is now.
        """
        def still_there(lines: list[Problem]) -> list[Problem]:
            """The same lines, without the elements that are no longer in the model."""
            return [line if line.element_id in graph.elements else replace(line, element_id=None)
                    for line in lines]

        told = []       # what each run said, and its numbers. A failure is newer than the results
        if self._failure is not None:
            reason, its_numbers = self._failure
            told.append((still_there([reason]), its_numbers))
        if self._newest is not None:
            _, its_numbers = self._newest
            told.append((still_there(self._run_lines), its_numbers))
        newest  = told[0][0] if told else []
        counted = next((lines for lines, its_numbers in told if its_numbers == numbers()), None)
        shown   = newest if counted is None else counted
        if self._said is not None and self._said[0] is RunState.FAILED and shown is not newest:
            shown = newest + shown      # the bottom line says that the run failed, so the list says why
        return self.problems + (counted or []), shown

    @staticmethod
    def marks(problems: list[Problem]) -> dict[str, tuple[Level, list[str]]]:
        """The elements that these are about, each with the worst level and all texts. A note gives no mark."""
        marks: dict[str, tuple[Level, list[str]]] = {}
        for problem in problems:
            if problem.level > Level.NOTE and problem.element_id is not None:
                worst, texts = marks.get(problem.element_id, (problem.level, []))
                marks[problem.element_id] = max(worst, problem.level), [*texts, problem.text]
        return marks
