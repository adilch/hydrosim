"""
ConnectionItem — bezier curve arrow from the right dot of one card to the left dot of another.
"""
from __future__ import annotations

import math
from itertools import pairwise

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF,
    QTransform,
)
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsPathItem

from hydrosim.gui.styles.theme import (
    CAT_COLOURS,
    CONN_CLICK_REACH, CONN_FADED_OPACITY, CONN_GROUP_BEND, CONN_GROUP_HEIGHT,
    CONN_GROUP_HEIGHT_FULL, CONN_GROUP_LEAN, CONN_GROUP_LEAN_MOST, CONN_GROUP_ROOM, CONN_HOVER_W,
    CONN_STROKE_OPACITY, CONN_STROKE_W,
    CONN_SELECTED_W, CONN_ENDPOINT_R, SEL_BLUE, ARROW_SIZE,
)
from hydrosim.model.base import Connection


def _adaptive_offset(start: QPointF, end: QPointF) -> float:
    """
    Scale the bezier control-point offset with the horizontal distance so that:
    - Short connections have a tighter, more compact curve
    - Long connections have a gentler, more readable S-curve
    Clamped to [50, 200] px.
    """
    dx = abs(end.x() - start.x())
    return max(50.0, min(dx * 0.45, 200.0))


def _bezier_path(start: QPointF, end: QPointF, aside: float = 0, reach: float = 0) -> tuple:
    """
    Cubic bezier departing rightward from start, arriving leftward at end.
    P0 = start,  P1 = start + (offset, 0),
    P2 = end - (offset, 0),  P3 = end.

    For links side by side, `aside` is how far below the middle of the dots this one ends, and
    `reach` how far the outermost does. Where they run steeply they would nearly touch if they were
    only one below the other, so P1 and P2 move sideways too. The bends are wider then, or the
    links would come together there. Links that turn back to the left are only one below the other.
    """
    offset, lean = _adaptive_offset(start, end), 0.0
    right, down = end.x() - start.x(), end.y() - start.y()
    if reach and right >= 0:
        offset  = reach + max(offset, CONN_GROUP_BEND * math.sqrt(abs(down)), CONN_GROUP_LEAN * reach)
        offset *= _room_to_bend(right, abs(down), reach)
        lean    = -aside * min(CONN_GROUP_LEAN, CONN_GROUP_LEAN_MOST * offset / reach) * ((down > 0) - (down < 0))
    ctrl1 = QPointF(start.x() + offset + lean, start.y())
    ctrl2 = QPointF(end.x()   - offset + lean, end.y())
    path  = QPainterPath()
    path.moveTo(start)
    path.cubicTo(ctrl1, ctrl2, end)
    return path, ctrl2


def _room_to_bend(right: float, height: float, reach: float) -> float:
    """
    How much of its full bend a group of links gets, from 0 to 1, by how far apart the dots are.
    With little room sideways the bends of the links would go through each other, unless the
    links are much higher than the group. The numbers were found by trying: with them no links
    cross, though with one dot straight below the other they can lie on each other.
    """
    sideways = (right / CONN_GROUP_ROOM) ** 2
    times, more = CONN_GROUP_HEIGHT_FULL
    upright  = max(0.0, (height - CONN_GROUP_HEIGHT * reach) / (times * reach + more))
    return min(1.0, sideways + upright)


def _arrowhead(end: QPointF, ctrl2: QPointF) -> QPolygonF:
    """
    Filled triangle at `end` pointing in the arrival direction (ctrl2 → end).
    """
    angle = math.atan2(end.y() - ctrl2.y(), end.x() - ctrl2.x())
    tip   = end
    bl    = QPointF(
        end.x() - ARROW_SIZE * math.cos(angle - 0.42),
        end.y() - ARROW_SIZE * math.sin(angle - 0.42),
    )
    br    = QPointF(
        end.x() - ARROW_SIZE * math.cos(angle + 0.42),
        end.y() - ARROW_SIZE * math.sin(angle + 0.42),
    )
    return QPolygonF([tip, bl, br])


class ConnectionItem(QGraphicsPathItem):
    """
    Visual representation of one Connection between two elements.
    Renders as a cubic bezier with a filled arrowhead at the destination.
    `aside` is how far below the middle of the two dots it begins and ends, for
    links side by side, and `reach` how far the outermost of them does.
    """

    def __init__(
        self,
        connection:      Connection,
        from_port_item:  "PortItem",   # type: ignore
        to_port_item:    "PortItem",   # type: ignore
        category:        str,          # source element category
        aside:           float = 0,
        reach:           float = 0,
    ):
        super().__init__()
        self.connection     = connection
        self.from_port_item = from_port_item
        self.to_port_item   = to_port_item
        self._category      = category
        self._aside         = aside
        self._reach         = reach
        self._hovered       = False

        # Cached geometry — updated by update_path(), read by paint()
        # so paint() never calls mapToScene() independently (avoids drag glitch)
        self._start = QPointF()
        self._end   = QPointF()
        self._ctrl2 = QPointF()

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setZValue(-1)   # render behind element cards

        self.setToolTip(
            f"{from_port_item.parentItem().element.name}.{connection.from_port_name} → "
            f"{to_port_item.parentItem().element.name}.{connection.to_port_name}"
        )
        self._update_style()
        self.update_path()

    # ── Geometry ──────────────────────────────────────────────────────────────

    def update_path(self) -> None:
        """
        Recalculate bezier from current port outer-edge positions.
        Uses scene_connection_point() so the wire visually starts/ends
        at the outer edge of the port dot, not its hidden centre.
        Called whenever either connected element moves.
        """
        beside = QPointF(0, self._aside)
        self._start = self.from_port_item.scene_connection_point() + beside
        self._end   = self.to_port_item.scene_connection_point() + beside
        path, self._ctrl2 = _bezier_path(self._start, self._end, self._aside, self._reach)
        self.setPath(path)
        self.update()

    def shape(self) -> QPainterPath:
        """Where a click selects the link: on its line and close beside it."""
        around = QPainterPathStroker()
        around.setWidth(2 * CONN_CLICK_REACH)
        return around.createStroke(self.path())

    def collidesWithPath(self, path: QPainterPath, mode=Qt.ItemSelectionMode.IntersectsItemShape) -> bool:
        """A selection box takes cards only: Delete would remove a link that just passes through it."""
        return not self.scene().box_is_drawn() and super().collidesWithPath(path, mode)

    def distance_to(self, place: QPointF) -> float:
        """How far a place of the scene is from the line."""
        finer = 8       # Qt makes straight pieces of the curve, which are shorter if it is enlarged
        line, = self.path().toSubpathPolygons(QTransform.fromScale(finer, finer))
        x, y  = place.x() * finer, place.y() * finer
        nearest = math.inf
        for a, b in pairwise(line):
            dx, dy = b.x() - a.x(), b.y() - a.y()
            length = dx * dx + dy * dy
            along  = max(0, min(1, ((x - a.x()) * dx + (y - a.y()) * dy) / length)) if length else 0
            nearest = min(nearest, math.hypot(a.x() + along * dx - x, a.y() + along * dy - y))
        return nearest / finer

    # ── Style ─────────────────────────────────────────────────────────────────

    def set_faded(self, faded: bool) -> None:
        """Draw all of the link weakly, so that others stand out."""
        self.setOpacity(CONN_FADED_OPACITY if faded else 1)

    def set_hovered(self, hovered: bool) -> None:
        """Whether this is the link that the pointer is at, see HydroScene.hover_link."""
        self._hovered = hovered
        self._update_style()

    def _update_style(self) -> None:
        col   = QColor(CAT_COLOURS[self._category])
        width = CONN_STROKE_W
        if self.isSelected():
            col   = QColor(SEL_BLUE)
            width = CONN_SELECTED_W
        elif self._hovered:
            width = CONN_HOVER_W
        else:
            col.setAlphaF(CONN_STROKE_OPACITY)
        self.setPen(QPen(col, width, Qt.PenStyle.SolidLine,
                         Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

    # ── Paint ─────────────────────────────────────────────────────────────────

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        base_col = QColor(SEL_BLUE if self.isSelected() else CAT_COLOURS[self._category])

        # ── Wire ────────────────────────────────────────────────────────
        painter.setPen(self.pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self.path())

        # ── Filled circle at source end ──────────────────────────────────
        # Marks exactly where the wire leaves the output port dot.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(base_col))
        painter.drawEllipse(self._start, CONN_ENDPOINT_R, CONN_ENDPOINT_R)

        # ── Arrowhead at destination ─────────────────────────────────────
        arrow = _arrowhead(self._end, self._ctrl2)
        painter.drawPolygon(arrow)

    # ── Mouse ─────────────────────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        """Leave the click to another link under the pointer whose line is nearer."""
        if self.scene().nearest_link(event.scenePos()) not in (self, None):
            event.ignore()      # Qt then asks the next one under the pointer
            return
        super().mousePressEvent(event)

    # ── Hover ─────────────────────────────────────────────────────────────────

    def hoverEnterEvent(self, event) -> None:
        self.scene().hover_link(self.scene().nearest_link(event.scenePos()))
        super().hoverEnterEvent(event)

    def hoverMoveEvent(self, event) -> None:
        self.scene().hover_link(self.scene().nearest_link(event.scenePos()))
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self.scene().hover_link(None)
        super().hoverLeaveEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._update_style()
            self.update()
        return super().itemChange(change, value)


# ── Temporary rubber-band line used during drag ───────────────────────────────

class TempConnectionItem(QGraphicsPathItem):
    """
    Dashed bezier drawn while the user is dragging a connection.
    Destroyed when the drag ends.
    """

    def __init__(self, start: QPointF, category: str):
        super().__init__()
        self._start    = start
        self._category = category
        self.setZValue(100)   # above everything

        col = QColor(CAT_COLOURS[category])
        col.setAlphaF(0.7)
        pen = QPen(col, CONN_STROKE_W)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self.setPen(pen)

    def update_end(self, end: QPointF) -> None:
        path, _ = _bezier_path(self._start, end)
        self.setPath(path)
