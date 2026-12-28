"""The files in the folder of the autosaves: which there are, for which model each is, and from when."""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from PyQt6.QtCore import QDateTime, QLocale, Qt


def folder() -> Path:
    return (Path.home() / ".hydrosim" / "autosave").resolve()


def is_in_folder(path: Path) -> bool:
    return path.resolve().parent == folder()


def is_one(path: Path) -> bool:
    path = path.resolve()
    return is_in_folder(path) and name_in(path) != path.stem


def kept() -> list[Path]:
    """Those that are there, the newest first."""
    found = []
    for path in folder().glob("*.hydrosim"):
        if is_one(path):
            try:
                found.append((path.stat().st_mtime, path))
            except OSError:
                pass    # another window has removed it just now
    return [path for _, path in sorted(found, key=lambda each: each[0], reverse=True)]


def name_in(path: Path) -> str:
    """The name of the model that an autosave file was made for."""
    # Files of earlier versions end in _autosave
    return re.sub(r"_autosave(_[0-9a-f]{8})?$", "", path.stem)


def time_of(path: Path) -> str:
    """As '24 December 2026, 04:41' in local time, or '' if the file does not tell."""
    try:
        text = json.loads(path.read_text(encoding="utf-8"))["metadata"]["modified"]
        time = QDateTime.fromString(text, Qt.DateFormat.ISODateWithMs).toLocalTime()
    except Exception:
        return ""
    return QLocale.c().toString(time, "d MMMM yyyy, HH:mm")   # in English


def new_file(model_name: str) -> Path:
    """
    A file for the autosaves of this model alone: another of the same name can be
    open in another window, or have an autosave left from a crash.
    """
    unique = uuid.uuid4().hex[:8]
    return folder() / f"{model_name}_autosave_{unique}.hydrosim"


def delete(path: Path) -> bool:
    """Returns False if it is still there, as another program uses it. The next start offers it again."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False
    return True
