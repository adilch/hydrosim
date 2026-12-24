"""
The tables of numbers in the property dialogs. No row gets lost silently on its way
from the cells or from a CSV file into the model.
"""
from __future__ import annotations

import math
from collections.abc import Callable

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
    columns:  int,
    required: int,
    show:     Callable[[list[list[float]]], None],
) -> None:
    """
    Ask for a CSV file and call show() with the rows in its first `columns` columns.
    Tells the user how many rows were left out because they cannot be read. If none
    can be, or the user cancels, show() is not called.
    """
    path, _ = QFileDialog.getOpenFileName(
        parent, title, "", "CSV files (*.csv);;All files (*)"
    )
    if not path:
        return
    try:
        rows, left_out = _read_csv(path, columns, required)
        show(rows)
    except Exception as exc:
        QMessageBox.warning(parent, "Import Error", str(exc))
        return
    if left_out:
        what = ("1 row was left out, because a number in it" if left_out == 1
                else f"{left_out} rows were left out, because a number in them")
        QMessageBox.warning(
            parent, "Rows Left Out", f"{what} is missing or cannot be read.")


def _read_csv(path, columns: int, required: int) -> tuple[list[list[float]], int]:
    """
    The rows that can be read, and how many cannot. A first row without any number is
    the header, and is no more counted than an empty row.
    """
    import pandas as pd
    data = pd.read_csv(path, header=None, dtype=str).fillna("")
    if data.shape[1] < required:
        raise ValueError(f"Expected at least {required} columns, got {data.shape[1]}.")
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
    if not rows:
        raise ValueError("No row of the file has the numbers that are needed.")
    return rows, left_out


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
