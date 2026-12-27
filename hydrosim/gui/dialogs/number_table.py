"""
The tables of numbers in the property dialogs. No row gets lost silently on its way
from the cells or from a CSV file into the model.
"""
from __future__ import annotations

import io
import math
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from PyQt6.QtWidgets import QFileDialog, QMessageBox, QTableWidget, QWidget


def read_table(table: QTableWidget, required: int) -> tuple[dict[int, list[float]], str]:
    """
    The rows of a table as {row number that the user sees: its numbers}, and what is
    wrong with the first row that cannot be read, or "". Such rows and empty ones are
    not among the rows.

    required: that many cells of a row are needed; those after them may be empty, and
              are then left out of its numbers
    """
    rows, problem = {}, ""
    for r in range(table.rowCount()):
        items = [table.item(r, c) for c in range(table.columnCount())]
        cells = [item.text().strip() if item else "" for item in items]
        if not any(cells):
            continue
        try:
            rows[r + 1] = _numbers(cells, required)
        except ValueError as exc:
            problem = problem or f"Row {r + 1}: {exc}"
    return rows, problem


def import_csv(
    parent:   QWidget,
    title:    str,
    headings: Sequence[str],
    required: int,
    show:     Callable[[list[list[float]]], None],
) -> None:
    """
    Ask for a CSV file and call show() with the rows in its first columns, as many as there
    are headings, of which the first `required` cannot be empty. Tells the user how many rows
    were left out because they cannot be read. If none can be, it says what the file has to
    look like. Then, or if the user cancels, show() is not called.
    """
    path, _ = QFileDialog.getOpenFileName(
        parent, title, "", "CSV files (*.csv);;All files (*)"
    )
    if not path:
        return
    try:
        content = Path(path).read_bytes()
    except OSError as exc:
        QMessageBox.warning(parent, "Import Error", f"The file could not be opened: {exc.strerror}")
        return
    rows, left_out = _read_csv(content, len(headings), required)
    if not rows:
        QMessageBox.warning(parent, "Import Error", (
            f"{_what_is_wrong(content)}\n\n{_what_is_needed(headings, required)}"))
        return
    show(rows)
    if left_out:
        what = ("1 row was left out, because a number in it" if left_out == 1
                else f"{left_out} rows were left out, because a number in them")
        QMessageBox.warning(
            parent, "Rows Left Out", f"{what} is missing or cannot be read.")


def _text_of(content: bytes) -> str:
    """Letters that are not in UTF-8, as Excel writes them, can only be in the headings."""
    return content.decode("utf-8-sig", errors="replace")


def _read_csv(content: bytes, columns: int, required: int) -> tuple[list[list[float]], int]:
    """
    The rows that can be read, and how many cannot. A first row without any number is
    the header, and is no more counted than an empty row.
    """
    import pandas as pd
    try:
        data = pd.read_csv(io.StringIO(_text_of(content)), header=None, dtype=str, keep_default_na=False)
    except ValueError:      # it is empty, or a row has more columns than the first one
        return [], 0
    if data.shape[1] < required:
        return [], 0
    data = data.fillna("")      # where a row has fewer columns than the first one
    rows, left_out = [], 0
    for n, row in enumerate(data.iloc[:, :columns].to_numpy().tolist()):
        cells = [text.strip() for text in row]
        if not any(cells):
            continue
        try:
            rows.append(_numbers(cells, required))
        except ValueError:
            is_header = n == 0 and all(_number(text) is None for text in cells)
            left_out += not is_header
    return rows, left_out


# With what an .xlsx and an .xls file begin
_EXCEL = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0")
_DATE  = re.compile(r"\s*\"?(\d{1,4}([-/.])\d{1,2}\2\d{1,4}([ T]\d{1,2}:[\d:]+)?)")


def _what_is_wrong(content: bytes) -> str:
    """Why no row of a file can be read, as far as it can be known."""
    if content.startswith(_EXCEL):
        return "This is an Excel file. Save its sheet as a CSV file first."
    lines = [line for line in _text_of(content).splitlines() if line.strip()]
    if 2 * sum(";" in line for line in lines) > len(lines):
        return "The file has semicolons between its columns."
    for found in filter(None, map(_DATE.match, lines[:2])):     # the first one can be the headings
        return (f"The file has dates, such as {found[1]}, where a number is needed. "
                "Write a time as the number of days since the start date.")
    return "No row of the file has the numbers that are needed."


def _what_is_needed(headings: Sequence[str], required: int) -> str:
    """What a CSV file for a table with these columns has to look like."""
    *others, last = [name if n < required else f"{name} (optional)" for n, name in enumerate(headings)]
    columns = (f"the columns {', '.join(others)} and {last}, in this order, with commas between them"
               if others else f"one column, {last}")
    return (f"A CSV file for this table has {columns}. "
            "Decimals have a point, and there is at most one line of headings above the numbers.")


def _numbers(cells: list[str], required: int) -> list[float]:
    """The numbers in a row. Raises ValueError with the reason if one cannot be read."""
    if not all(cells[:required]):
        raise ValueError("a number is missing")
    for text in cells:
        if text and _number(text) is None:
            raise ValueError(f"'{text}' is not a number")
    return [_number(text) for text in cells if text]


def _number(text: str) -> float | None:
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None
