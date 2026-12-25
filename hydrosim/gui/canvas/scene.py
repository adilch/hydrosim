"""
HydroScene — QGraphicsScene that owns all ElementItems and ConnectionItems.
Shows the ModelGraph and reports what the user does; the window edits the model.
"""
from __future__ import annotations

from itertools import product
from math import ceil, floor

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSizeF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QMouseEvent, QPainter
from PyQt6.QtWidgets import QGraphicsScene, QGraphicsView

from hydrosim.gui.canvas.connection_item import ConnectionItem
from hydrosim.gui.canvas.element_item import CARD_MARGIN, ElementItem
from hydrosim.gui.styles.theme import (
    APP_BG, GRID_DOT, GRID_DOT_SIZE, GRID_SPACING,
)
from hydrosim.model.base import Connection, ElementBase, PortType
from hydrosim.model.graph import ModelGraph


class HydroScene(QGraphicsScene):
    """
    The infinite canvas.  sync() draws the model on it.

    Signals
    -------
    element_added(element_id)
    element_removed(element_id)
    element_moved(element_id, x, y)       at every step of a drag; not an edit yet
    moves_finished({element_id: (x, y)})  once, when the mouse is released after it
    element_double_clicked(element_id)
    connection_requested(from_id, from_port, to_id, to_port)
    delete_requested(element_ids, connection_ids)
    """

    element_added          = pyqtSignal(str)
    element_removed        = pyqtSignal(str)
    element_moved          = pyqtSignal(str, float, float)
    moves_finished         = pyqtSignal(object)
    element_double_clicked = pyqtSignal(str)
    connection_requested   = pyqtSignal(str, str, str, str)
    delete_requested       = pyqtSignal(list, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSceneRect(-2000, -1500, 4000, 3000)
        self.setBackgroundBrush(QBrush(QColor(APP_BG)))

        # element_id → ElementItem
        self.element_items:    dict[str, ElementItem]      = {}
        # connection_id → ConnectionItem
        self.connection_items: dict[str, "ConnectionItem"] = {}  # type: ignore

        self._grid_spacing  = GRID_SPACING
        self._grid_dot_size = GRID_DOT_SIZE

        # Connection-drag state
        self._dragging:        bool              = False
        self._drag_from_port:  "PortItem | None" = None   # type: ignore
        self._temp_line:       "TempConnectionItem | None" = None  # type: ignore

    # ── Background dot grid ───────────────────────────────────────────────────

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(GRID_DOT)))

        spacing = self._grid_spacing
        dot     = self._grid_dot_size

        left = int(rect.left())  - (int(rect.left())  % spacing)
        top  = int(rect.top())   - (int(rect.top())   % spacing)

        x = left
        while x <= rect.right() + spacing:
            y = top
            while y <= rect.bottom() + spacing:
                painter.drawEllipse(QPointF(x, y), dot, dot)
                y += spacing
            x += spacing

    # ── Drawing the model ─────────────────────────────────────────────────────

    def sync(self, graph: ModelGraph) -> None:
        """
        Bring the canvas in line with the model: afterwards it shows exactly the
        elements, dots and links of `graph`, each element at its stored position.
        The model itself is not changed.

        An element whose id is still there keeps its ElementItem, and so stays
        selected, also when graph and elements are new objects, as after an undo.
        All links are redrawn. A drag in progress is ended, see end_drag().
        """
        self.end_drag()

        for link_item in self.connection_items.values():
            self.removeItem(link_item)
        self.connection_items.clear()

        elements = graph.elements
        for element_id in self.element_items.keys() - elements.keys():
            self.remove_element(element_id)
        for element_id, element in elements.items():
            if element_id in self.element_items:
                self.element_items[element_id].set_element(element)
            else:
                self.add_element(element)

        for element_item in self.element_items.values():
            for port_item in element_item._port_items.values():
                port_item.set_connected(False)
        for connection in graph.connections.values():
            self._draw_link(connection)

    def _draw_link(self, connection: Connection) -> None:
        """Draw one link; not possible while an end has lost its port."""
        from_item = self.element_items[connection.from_element_id]
        to_item   = self.element_items[connection.to_element_id]
        from_port = from_item.get_port_item(connection.from_port_name, PortType.OUTPUT)
        to_port   = to_item.get_port_item(connection.to_port_name, PortType.INPUT)
        if from_port is None or to_port is None:
            return
        category = from_item.element.category.value
        self.add_connection_item(
            connection, ConnectionItem(connection, from_port, to_port, category)
        )

    # ── Element management ────────────────────────────────────────────────────

    def add_element(
        self, element: ElementBase, position: QPointF | None = None
    ) -> ElementItem:
        """Create and add an ElementItem for the given element."""
        if position is not None:
            element.position = (position.x(), position.y())

        item = ElementItem(element)
        self.addItem(item)
        self.element_items[element.id] = item
        self.element_added.emit(element.id)
        return item

    def free_place(self, near: QPointF, size: QSizeF) -> QPointF:
        """
        Where to put a new card of this size so that `near` is in its middle: the nearest place on
        the grid where it touches no other card, nor their dots and shadows. A card always lies
        within the canvas. If that is full, it is the nearest place of all, on top of other cards.
        """
        grid = self._grid_spacing
        width, height = size.width() + CARD_MARGIN, size.height() + CARD_MARGIN     # with one margin
        canvas = self.sceneRect()
        places = product(
            range(ceil((canvas.left() + CARD_MARGIN) / grid), floor((canvas.right() - width) / grid) + 1),
            range(ceil((canvas.top() + CARD_MARGIN) / grid), floor((canvas.bottom() - height) / grid) + 1))

        taken = set()
        for item in self.element_items.values():
            card = item.sceneBoundingRect()
            taken.update(product(
                range(floor((card.left() - width) / grid) + 1, ceil((card.right() + CARD_MARGIN) / grid)),
                range(floor((card.top() - height) / grid) + 1, ceil((card.bottom() + CARD_MARGIN) / grid))))

        wanted = near - QPointF(size.width(), size.height()) / 2

        def order(place: tuple[int, int]) -> tuple[bool, float, int, int]:
            """Of two that are equally far, the one on the right or below comes first."""
            x, y = place
            far = (x * grid - wanted.x()) ** 2 + (y * grid - wanted.y()) ** 2
            return place in taken, far, -x, -y

        x, y = min(places, key=order)
        return QPointF(x * grid, y * grid)

    def remove_element(self, element_id: str) -> None:
        """Remove the ElementItem and any attached ConnectionItems from the scene."""
        item = self.element_items.pop(element_id, None)
        if item is None:
            return

        to_remove = [
            cid for cid, ci in self.connection_items.items()
            if (hasattr(ci, "connection") and (
                ci.connection.from_element_id == element_id
                or ci.connection.to_element_id == element_id
            ))
        ]
        for cid in to_remove:
            ci = self.connection_items.pop(cid)
            self.removeItem(ci)

        self.removeItem(item)
        self.element_removed.emit(element_id)

    # ── Connection management ─────────────────────────────────────────────────

    def add_connection_item(
        self,
        connection: "Connection",      # type: ignore
        conn_item:  "ConnectionItem",  # type: ignore
    ) -> None:
        self.connection_items[connection.id] = conn_item
        self.addItem(conn_item)
        # Mark ports as connected
        from_item = self.element_items.get(connection.from_element_id)
        to_item   = self.element_items.get(connection.to_element_id)
        if from_item:
            pi = from_item.get_port_item(connection.from_port_name, PortType.OUTPUT)
            if pi:
                pi.set_connected(True)
        if to_item:
            pi = to_item.get_port_item(connection.to_port_name, PortType.INPUT)
            if pi:
                pi.set_connected(True)

    def _update_connections_for(self, element_id: str) -> None:
        """Refresh all ConnectionItems attached to the given element (on move)."""
        for ci in self.connection_items.values():
            conn = getattr(ci, "connection", None)
            if conn and (
                conn.from_element_id == element_id
                or conn.to_element_id == element_id
            ):
                if hasattr(ci, "update_path"):
                    ci.update_path()

    # ── Ending a drag ─────────────────────────────────────────────────────────

    def end_drag(self) -> None:
        """
        End any drag of cards or of a link, without a result: the cards go back to
        their stored positions. No item holds the mouse afterwards, and if the
        button is released later, that changes nothing.
        """
        self._cancel_drag()
        self._drag_from_port = None   # its dot may be about to go
        if self.mouseGrabberItem() is None:
            return
        for item in self.element_items.values():
            item.setPos(*item.element.position)
        # ungrabMouse() is not enough. Qt keeps the places where the cards were taken
        # until a release, and would use them again in the next drag, of any card.
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease, QPointF(-1, -1), QPointF(-1, -1),
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier)
        for view in self.views():
            QGraphicsView.mouseReleaseEvent(view, release)

    # ── Connection drag ───────────────────────────────────────────────────────

    def start_connection_drag(self, from_port_item: "PortItem") -> None:  # type: ignore
        """Called by PortItem when user begins dragging from an output port."""
        from hydrosim.gui.canvas.connection_item import TempConnectionItem

        self._dragging     = True
        self._drag_from_port = from_port_item
        start = from_port_item.scene_connection_point()
        category = from_port_item.category

        self._temp_line = TempConnectionItem(start, category)
        self.addItem(self._temp_line)

        # Highlight all input ports (green = compatible, red = already taken)
        self._highlight_target_ports(from_port_item)

    def _highlight_target_ports(self, from_port: "PortItem") -> None:  # type: ignore
        """Show glow on all input ports during drag."""
        from_elem_id = from_port.parentItem().element.id  # type: ignore
        for elem_item in self.element_items.values():
            for pname, pi in elem_item._port_items.items():
                if pi.port.port_type != PortType.INPUT:
                    continue
                if elem_item.element.id == from_elem_id:
                    pi.set_drag_highlight("incompatible")  # no self-loops
                elif pi._connected:
                    pi.set_drag_highlight("incompatible")  # already taken
                else:
                    pi.set_drag_highlight("compatible")

    def _clear_port_highlights(self) -> None:
        for elem_item in self.element_items.values():
            for pi in elem_item._port_items.values():
                pi.set_drag_highlight("none")

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self._temp_line:
            self._temp_line.update_end(event.scenePos())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            target = self._find_input_port_at(event.scenePos())
            self._cancel_drag()
            if target is not None:
                from_port = self._drag_from_port  # saved before cancel clears it
                if from_port:
                    from_elem = from_port.parentItem().element   # type: ignore
                    to_elem   = target.parentItem().element       # type: ignore
                    self.connection_requested.emit(
                        from_elem.id,
                        from_port.port.name,
                        to_elem.id,
                        target.port.name,
                    )
            return
        super().mouseReleaseEvent(event)
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self._report_moves()

    def _report_moves(self) -> None:
        """Tell where cards were dragged to. The model still has their old places."""
        places = {eid: (item.x(), item.y()) for eid, item in self.element_items.items()}
        moves  = {eid: place for eid, place in places.items()
                  if place != tuple(self.element_items[eid].element.position)}
        if moves:
            self.moves_finished.emit(moves)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self._dragging:
            self._cancel_drag()
            event.accept()
            return
        if (event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
                and self.delete_selected()):
            event.accept()
            return
        super().keyPressEvent(event)

    def delete_selected(self) -> bool:
        """Ask for the selected cards and links to be deleted. False if there are none."""
        selected = self.selectedItems()
        elements = [i.element.id for i in selected if isinstance(i, ElementItem)]
        links    = [i.connection.id for i in selected if isinstance(i, ConnectionItem)]
        if not elements and not links:
            return False
        self.delete_requested.emit(elements, links)
        return True

    def _cancel_drag(self) -> None:
        if self._temp_line:
            self.removeItem(self._temp_line)
            self._temp_line = None
        # The dot took the mouse when it was pressed. Without a normal release it
        # would keep it, and the next click anywhere would draw from it again.
        if self._dragging and self.mouseGrabberItem() is self._drag_from_port:
            self._drag_from_port.ungrabMouse()
        # Keep _drag_from_port so the caller can use it; reset after use
        self._dragging = False
        self._clear_port_highlights()

    def _find_input_port_at(self, scene_pos: QPointF) -> "PortItem | None":  # type: ignore
        """Find an input PortItem near scene_pos (within ~12px)."""
        from hydrosim.gui.canvas.port_item import PortItem
        for item in self.items(scene_pos):
            if isinstance(item, PortItem) and item.port.port_type == PortType.INPUT:
                return item
        # Wider search if nothing directly under cursor
        from PyQt6.QtCore import QRectF
        search = QRectF(scene_pos.x() - 12, scene_pos.y() - 12, 24, 24)
        for item in self.items(search):
            if isinstance(item, PortItem) and item.port.port_type == PortType.INPUT:
                return item
        return None

    # ── Results highlighting ──────────────────────────────────────────────────

    def mark_results_available(self, element_ids: list[str]) -> None:
        """Put the green dot on these cards, and on no others."""
        for eid, item in self.element_items.items():
            item.set_has_results(eid in element_ids)
