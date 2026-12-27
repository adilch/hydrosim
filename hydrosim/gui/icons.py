"""
The icons in resources/icons, in any colour and size. They are drawn for HydroSim, each in a
square of 20 x 20 with `currentColor` for its colour.
"""
from __future__ import annotations

import atexit
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QIconEngine, QPainter, QPainterPath, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from hydrosim.gui.styles import theme

_FOLDER = Path(__file__).parent.parent / "resources" / "icons"

# The signs in boxes, which the style sheet draws
_SIGNS = {"arrow_up": theme.TEXT_SECONDARY, "arrow_down": theme.TEXT_SECONDARY, "tick": theme.ON_ACCENT}


def pixmap(name: str, size: int, colour: str) -> QPixmap:
    """An icon in one colour, sharp on a screen of any scale."""
    return QPixmap(_drawn(name, size, colour, QGuiApplication.instance().devicePixelRatio()))


def icon(name: str, colour: str = theme.TEXT_PRIMARY) -> QIcon:
    """An icon for a button or a menu, which is fainter while its command is off."""
    return QIcon(_Engine(name, colour))


def logo(size: int) -> QPixmap:
    """The drop of HydroSim, sharp on a screen of any scale."""
    scale = QGuiApplication.instance().devicePixelRatio()
    drawn = QPixmap(round(size * scale), round(size * scale))
    drawn.setDevicePixelRatio(scale)
    drawn.fill(Qt.GlobalColor.transparent)
    drop = QPainterPath()
    drop.moveTo(8, 1.5)
    drop.cubicTo(8, 1.5, 13, 7, 13, 10.4)
    drop.arcTo(3, 5.4, 10, 10, 0, -180)
    drop.cubicTo(3, 7, 8, 1.5, 8, 1.5)
    painter = QPainter(drawn)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 16, size / 16)
    painter.fillPath(drop, QColor(theme.SEL_BLUE))
    painter.end()
    return drawn


@lru_cache(maxsize=1)
def folder_of_signs() -> str:
    """
    The signs that the style sheet names, in their colours. It can only take files and cannot
    colour them, so they are written to a folder that is there until the app ends. Where that
    cannot be done, as on a full disk, they are taken as they are, which is black.
    """
    try:
        folder = tempfile.mkdtemp(prefix="hydrosim-")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        for name, colour in _SIGNS.items():
            Path(folder, f"{name}.svg").write_bytes(_svg(name, colour))
    except OSError:
        return str(_FOLDER)
    return folder


def _svg(name: str, colour: str) -> bytes:
    svg = (_FOLDER / f"{name}.svg").read_text(encoding="utf-8")
    return svg.replace("currentColor", colour).encode("utf-8")


@lru_cache(maxsize=None)
def _drawn(name: str, size: int, colour: str, scale: float) -> QPixmap:
    """Kept, because the canvas asks for the icon of each card at every paint. Do not change it."""
    # Before the painter begins: if it fails while one is at work, Qt can end the program
    drawing = QSvgRenderer(_svg(name, colour))
    drawn = QPixmap(round(size * scale), round(size * scale))
    drawn.setDevicePixelRatio(scale)
    drawn.fill(Qt.GlobalColor.transparent)
    painter = QPainter(drawn)
    drawing.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return drawn


class _Engine(QIconEngine):
    """Draws an icon in the size that Qt asks for, so that it is sharp after a move to another screen too."""

    def __init__(self, name: str, colour: str):
        super().__init__()
        self._name   = name
        self._colour = colour

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        """`size` counts the pixels of the screen."""
        colour = theme.TEXT_FAINT if mode == QIcon.Mode.Disabled else self._colour
        return QPixmap(_drawn(self._name, min(size.width(), size.height()), colour, 1.0))

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        drawn = self.pixmap(rect.size() * painter.device().devicePixelRatio(), mode, state)
        side  = min(rect.width(), rect.height())
        place = QRectF(0, 0, side, side)
        place.moveCenter(QRectF(rect).center())
        painter.drawPixmap(place, drawn, QRectF(drawn.rect()))

    def clone(self) -> QIconEngine:
        return _Engine(self._name, self._colour)
