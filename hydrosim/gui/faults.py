"""
What happens after an error that nothing in the app foresaw. PyQt ends the process on an
error in a slot, and the work since the last save is gone, unless sys.excepthook is
replaced. report_to() does that, for the app alone: the tests must see every error.
"""
from __future__ import annotations

import sys
import traceback
from collections.abc import Callable

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QApplication


class _Hook(QObject):
    """
    Takes the place of sys.excepthook, which it still calls. It can be called in any
    thread and in the middle of painting, where nothing may be shown, so the report is
    made from the event loop.
    """

    _found = pyqtSignal(str, str)

    def __init__(self, report: Callable[[str, str], None]):
        super().__init__()
        self._report    = report
        self._next_hook = sys.excepthook
        self._known: set[tuple] = set()
        self._found.connect(self._on_found, Qt.ConnectionType.QueuedConnection)

    def handle(self, kind, error, trace) -> None:
        self._next_hook(kind, error, trace)
        if not issubclass(kind, Exception):   # Ctrl+C in the console
            QApplication.exit(1)
            return
        # An error while painting comes back with every repaint, and one in the report
        # itself would never end. So each is reported once, by the line it came from.
        origin = traceback.extract_tb(trace)[-1:]
        place  = (kind, *((frame.filename, frame.lineno) for frame in origin))
        if place in self._known:
            return
        self._known.add(place)
        self._found.emit(
            traceback.format_exception_only(kind, error)[-1].strip(),
            "".join(traceback.format_exception(kind, error, trace)))

    def _on_found(self, error: str, trace: str) -> None:
        self._report(error, trace)


def report_to(report: Callable[[str, str], None]) -> None:
    """
    From now on an error that nothing foresaw does not end the app. Instead
    report(error, trace) is called in the thread of the caller, once for each place in
    the code: error is one line, trace the whole text for the log.
    """
    sys.excepthook = _Hook(report).handle
