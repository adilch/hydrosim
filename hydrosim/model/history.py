"""
The undo history: the states a model has been in. Zero PyQt6 dependencies.
"""
from __future__ import annotations

from collections import deque


class History:
    """
    The present state and those that can be gone back or forward to.
    `limit` is the number of steps that can be undone.
    """

    def __init__(self, state: str, limit: int = 100):
        self.current = state
        self._undo: deque[str] = deque(maxlen=limit)
        self._redo: list[str] = []

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def record(self, state: str) -> bool:
        """
        Make `state` the present one, which drops what could be redone.
        False, and nothing happens, if it is the present state already.
        """
        if state == self.current:
            return False
        self._undo.append(self.current)
        self._redo.clear()
        self.current = state
        return True

    def undo(self) -> str:
        """Go one step back. Raises IndexError if there is none."""
        previous = self._undo.pop()
        self._redo.append(self.current)
        self.current = previous
        return previous

    def redo(self) -> str:
        """Go one step forward again. Raises IndexError if there is none."""
        following = self._redo.pop()
        self._undo.append(self.current)
        self.current = following
        return following
