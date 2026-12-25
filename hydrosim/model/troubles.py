"""What goes wrong while a model runs, counted to be told once. Zero PyQt6 dependencies."""
from __future__ import annotations

# Stands in the text of a trouble for the steps in which it was
THERE = "{there}"


class Troubles:
    """
    What went wrong in a run, each with the number of steps in which it did, or in several
    runs, with the number of runs. It is told after the run, in one line for each. What only
    happened and is no mistake is counted in the same way, in another one of these.
    """

    def __init__(self):
        self._count: dict[str, int] = {}
        self._more:  dict[str, str] = {}

    def add(self, what: str, more: str = "") -> None:
        """
        It went wrong in this step, or in this run. The line begins with `what`, such as
        "'Weir': the supply was below 0", and is counted by it. After the count comes `more`,
        such as a reason, as it was the first time.
        """
        self._count[what] = self._count.get(what, 0) + 1
        self._more.setdefault(what, more)

    def add_whole(self, what: str, more: str = "") -> None:
        """The same for what is wrong with a run as a whole, and not with some of its steps."""
        self._count[what] = 0
        self._more[what]  = more

    def add_counted(self, what: str, steps: int) -> None:
        """
        The same for what was counted during the run: it was so in this number of steps. If it is
        said of two elements with the same name, the larger number is told.
        """
        self._count[what] = max(steps, self._count.get(what, 0))
        self._more[what]  = ""

    def add_run(self, run: Troubles) -> None:
        """Those of one of several runs."""
        for what, more in run._more.items():
            self.add(what, more)

    def told(self, of: str, there: str) -> list[str]:
        """The lines, given what was counted, "365 steps" or "100 runs", and what THERE is then."""
        return [f"{what}{f' in {count:,} of {of}' if count else ''}{self._more[what].replace(THERE, there)}"
                for what, count in self._count.items()]
