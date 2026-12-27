"""
PortItem — a small round dot at the edge of an element card, for all links on that side.
Child of ElementItem.
"""
from __future__ import annotations

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QBrush, QColor, QPen
from PyQt6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem

from hydrosim.gui.styles.theme import (
    CAT_COLOURS, PANEL_BG,
    PORT_DIAMETER, PORT_HOVER_D, PORT_OPEN_OPACITY, PORT_RING_W,
)
from hydrosim.model.base import PortType


class PortItem(QGraphicsEllipseItem):
    """
    A 10px circle on the left (inputs) or right (outputs) edge of an ElementItem.
    Grows to 14px on hover. The drag of a new link begins at the right one, which
    says so in its tooltip; at the left one the tooltip of the card is shown.
    """

    def __init__(
        self,
        side:          PortType,
        category:      str,          # "input" | "stock" | "expression" | "result"
        parent:        QGraphicsItem,
    ):
        r = PORT_DIAMETER / 2
        super().__init__(-r, -r, PORT_DIAMETER, PORT_DIAMETER, parent=parent)

        self.side          = side
        self.category      = category
        self._connected    = False
        self._cat_colour   = QColor(CAT_COLOURS[category])

        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        if side is PortType.OUTPUT:
            self.setToolTip("Drag this dot onto another element to link them")
        self._apply_style()

    # ── Style ─────────────────────────────────────────────────────────────────

    def set_connected(self, connected: bool) -> None:
        self._connected = connected
        self._apply_style()

    def _apply_style(self) -> None:
        col = self._cat_colour
        if self.side is PortType.OUTPUT:
            filled = QColor(col)
            if not self._connected:
                filled.setAlphaF(PORT_OPEN_OPACITY)
            self.setBrush(QBrush(filled))
            self.setPen(QPen(Qt.PenStyle.NoPen))
        else:   # INPUT
            if self._connected:
                self.setBrush(QBrush(col))
                self.setPen(QPen(Qt.PenStyle.NoPen))
            else:
                self.setBrush(QBrush(QColor(PANEL_BG)))
                pen = QPen(col, PORT_RING_W)
                self.setPen(pen)

    # ── Hover ─────────────────────────────────────────────────────────────────

    def hoverEnterEvent(self, event) -> None:
        r = PORT_HOVER_D / 2
        self.setRect(-r, -r, PORT_HOVER_D, PORT_HOVER_D)
        self.setZValue(10)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        r = PORT_DIAMETER / 2
        self.setRect(-r, -r, PORT_DIAMETER, PORT_DIAMETER)
        self.setZValue(0)
        super().hoverLeaveEvent(event)

    # ── Mouse — initiate link from the right dot ─────────────────────────

    def mousePressEvent(self, event) -> None:
        if (event.button() == Qt.MouseButton.LeftButton
                and self.side is PortType.OUTPUT):
            scene = self.scene()
            if scene and hasattr(scene, "start_connection_drag"):
                scene.start_connection_drag(self)
                event.accept()
                return
        super().mousePressEvent(event)

    # ── Geometry helpers ──────────────────────────────────────────────────────

    def scene_connection_point(self) -> QPointF:
        """
        Outer edge of this port dot — the point where a connection wire
        should start or end so it visually touches the dot without being
        hidden under the element card.

        Right edge of the card: 5px to the right of the centre of the dot.
        Left edge:              5px to the left of it.
        """
        r = PORT_DIAMETER / 2
        if self.side is PortType.OUTPUT:
            return self.mapToScene(QPointF(r, 0))
        else:
            return self.mapToScene(QPointF(-r, 0))
