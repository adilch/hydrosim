"""Names for the files of the charts, whatever their titles are."""
from __future__ import annotations

import re

# What Windows does not allow in a name. After a ":" it would even write the data where nobody
# sees them, without an error. The last ones are half characters, which no name can hold.
_NOT_ALLOWED = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f-\x9f\ud800-\udfff]')

# Devices, for Windows, also with something after a dot: "CON", "con.old"
_RESERVED = re.compile(r"(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(COM|LPT)[0-9¹²³]) *(\.|$)", re.IGNORECASE)

# With the folder a path can have 259 characters
_LONGEST = 80


def file_names(titles: list[str]) -> list[str]:
    """
    A name for each of these titles, to which only the ending has to be added. No two are the
    same file, also not where capitals make no difference: Lake, lake (2).
    """
    names: list[str] = []
    taken: set[str]  = set()
    for title in titles:
        first = name = _allowed(title)
        n = 1
        while name.upper() in taken:
            n += 1
            name = f"{first} ({n})"
        taken.add(name.upper())
        names.append(name)
    return names


def _allowed(title: str) -> str:
    name = _NOT_ALLOWED.sub("_", title)[:_LONGEST].rstrip(". ") or "chart"
    return f"_{name}" if _RESERVED.match(name) else name
