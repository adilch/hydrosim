"""
HydroScene — QGraphicsScene that owns all ElementItems and ConnectionItems.
Shows the ModelGraph and reports what the user does; the window edits the model.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from itertools import product
from math import ceil, floor

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSizeF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QGraphicsScene, QToolTip

from hydrosim.gui.canvas.connection_item import ConnectionItem
from hydrosim.gui.canvas.element_item import CARD_MARGIN, ElementItem
from hydrosim.gui.canvas.port_item import PortItem
from hydrosim.gui.styles.theme import (
    APP_BG, CONN_GAP, GRID_DOT, GRID_DOT_SIZE, GRID_FAR_BELOW, GRID_SPACING, GRID_SPACING_FAR,
)
from hydrosim.model.base import Connection, ElementBase, PortType
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level


def grid_step(zoom: float) -> int:
    """How far apart the dots of the grid are drawn, in the measures of the canvas."""
    return GRID_SPACING if zoom >= GRID_FAR_BELOW else GRID_SPACING_FAR


class HydroScene(QGraphicsScene):
    """
    The infinite canvas.  sync() draws the model on it.

    Signals
    -------
    element_moved(element_id, x, y)       at every step of a drag; not an edit yet
    moves_finished({element_id: (x, y)})  once, when the mouse is released after it
    element_double_clicked(element_id)
    link_dropped(from_id, to_id, place)   a drag from one card ended on another, at this place of the screen
    delete_requested(element_ids, connection_ids)
    synced()                              sync() has drawn the model
    """

    element_moved          = pyqtSignal(str, float, float)
    moves_finished         = pyqtSignal(object)
    element_double_clicked = pyqtSignal(str)
    link_dropped           = pyqtSignal(str, str, QPoint)
    delete_requested       = pyqtSignal(list, list)
    synced                 = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSceneRect(-2000, -1500, 4000, 3000)
        self.setBackgroundBrush(QBrush(QColor(APP_BG)))

        # element_id → ElementItem
        self.element_items:    dict[str, ElementItem]      = {}
        # connection_id → ConnectionItem
        self.connection_items: dict[str, "ConnectionItem"] = {}  # type: ignore

        self._hovered_link: ConnectionItem | None = None

        # Connection-drag state
        self._dragging:        bool              = False
        self._drag_from_port:  PortItem | None   = None
        self._temp_line:       "TempConnectionItem | None" = None  # type: ignore

        self._syncing = False
        self.selectionChanged.connect(self._on_selection_changed)

    # ── Background dot grid ───────────────────────────────────────────────────

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)

        step = grid_step(painter.worldTransform().m11())
        columns = range(floor(rect.left() / step), ceil(rect.right() / step) + 1)
        rows    = range(floor(rect.top() / step), ceil(rect.bottom() / step) + 1)
        pen = QPen(QColor(GRID_DOT), 2 * GRID_DOT_SIZE * painter.deviceTransform().m11(),
                   cap=Qt.PenCapStyle.RoundCap)
        pen.setCosmetic(True)       # its width is in pixels: Qt draws enlarged round points far more slowly
        painter.setPen(pen)
        painter.drawPoints(QPolygonF(QPointF(x * step, y * step) for x, y in product(columns, rows)))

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
        self._syncing = True
        try:
            self._show(graph)
        finally:
            self._syncing = False
        self._fade_links()
        self.synced.emit()

    def _show(self, graph: ModelGraph) -> None:
        self.end_drag()

        for link_item in self.connection_items.values():
            self.removeItem(link_item)
        self.connection_items.clear()
        self._hovered_link = None

        elements = graph.elements
        for element_id in self.element_items.keys() - elements.keys():
            self.remove_element(element_id)
        for element_id, element in elements.items():
            if element_id in self.element_items:
                self.element_items[element_id].set_element(element)
            else:
                self.add_element(element)

        drawn = [connection for connection in graph.connections.values() if self._has_both_ends(connection)]
        aside = self._side_by_side(drawn)
        for connection in drawn:
            self._draw_link(connection, *aside[connection.id])
        into   = Counter(connection.to_element_id for connection in drawn)
        out_of = Counter(connection.from_element_id for connection in drawn)
        for element_id, element_item in self.element_items.items():
            element_item.set_links(into[element_id], out_of[element_id])

    def _has_both_ends(self, connection: Connection) -> bool:
        """False while an end has lost the output or input that the link names. Such a link is not drawn."""
        source = self.element_items[connection.from_element_id].element
        target = self.element_items[connection.to_element_id].element
        return connection.from_port_name in source.output_ports and connection.to_port_name in target.input_ports

    def _side_by_side(self, connections: Iterable[Connection]) -> dict[str, tuple[float, float]]:
        """
        How far below the middle of the dots each link ends, and how far the outermost beside it
        does, by its id. Those from one element to the same other one lie around the middle, in the
        order of the outputs, then of the inputs.
        """
        together = defaultdict(list)
        for connection in connections:
            together[connection.from_element_id, connection.to_element_id].append(connection)
        aside = {}
        for (from_id, to_id), group in together.items():
            outputs = list(self.element_items[from_id].element.output_ports)
            inputs  = list(self.element_items[to_id].element.input_ports)
            group.sort(key=lambda link: (outputs.index(link.from_port_name), inputs.index(link.to_port_name)))
            reach = (len(group) - 1) / 2 * CONN_GAP
            for n, connection in enumerate(group):
                aside[connection.id] = n * CONN_GAP - reach, reach
        return aside

    def _draw_link(self, connection: Connection, aside: float, reach: float) -> None:
        from_item = self.element_items[connection.from_element_id]
        to_item   = self.element_items[connection.to_element_id]
        link_item = ConnectionItem(
            connection, from_item.dot(PortType.OUTPUT), to_item.dot(PortType.INPUT),
            from_item.element.category.value, aside, reach)
        self.connection_items[connection.id] = link_item
        self.addItem(link_item)

    def _on_selection_changed(self) -> None:
        if not self._syncing:       # else each selected link that is taken off would count as a change
            self._fade_links()

    def _fade_links(self) -> None:
        """While cards are selected, fade the links that neither belong to one of them nor are selected."""
        cards = {shown.element.id for shown in self.selectedItems() if isinstance(shown, ElementItem)}
        for link_item in self.connection_items.values():
            link = link_item.connection
            link_item.set_faded(bool(cards) and not link_item.isSelected()
                                and link.from_element_id not in cards and link.to_element_id not in cards)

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
        return item

    def place_of_cards(self) -> QRectF:
        """The box around all cards with their shadows, empty if there are none."""
        whole = QRectF()
        for card in self.element_items.values():
            whole = whole.united(card.sceneBoundingRect())
        return whole

    def free_place(self, near: QPointF, size: QSizeF) -> QPointF:
        """
        Where to put a new card of this size so that `near` is in its middle: the nearest place on
        the grid where it touches no other card, nor their dots and shadows. A card always lies
        within the canvas. If that is full, it is the nearest place of all, on top of other cards.
        """
        grid = GRID_SPACING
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

    # ── Connection management ─────────────────────────────────────────────────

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

    # ── The link at the pointer ───────────────────────────────────────────────

    def box_is_drawn(self) -> bool:
        """Whether the user is drawing a selection box."""
        return any(not view.rubberBandRect().isNull() for view in self.views())

    def nearest_link(self, place: QPointF) -> ConnectionItem | None:
        """
        Of the links that can be clicked at this place, the one whose line is nearest. Qt itself
        takes the one drawn last, for the click as for the pointer and the tooltip.
        """
        here = [shown for shown in self.items(place) if isinstance(shown, ConnectionItem)]
        return min(here, key=lambda link: link.distance_to(place), default=None)

    def hover_link(self, link: ConnectionItem | None) -> None:
        """Show that the pointer is at this link, and at no other."""
        if link is self._hovered_link:
            return
        if self._hovered_link is not None:
            self._hovered_link.set_hovered(False)
        self._hovered_link = link
        if link is not None:
            link.set_hovered(True)

    def helpEvent(self, event) -> None:
        """Show the tooltip of what is at the pointer: of several links the nearest."""
        in_front = next(iter(self.items(event.scenePos())), None)
        if isinstance(in_front, ConnectionItem):
            link = self.nearest_link(event.scenePos())
            QToolTip.showText(event.screenPos(), link.toolTip(), event.widget())
            event.accept()
            return
        super().helpEvent(event)

    # ── Ending a drag ─────────────────────────────────────────────────────────

    def end_drag(self) -> None:
        """
        End any drag of cards or of a link, without a result: the cards go back to
        their stored positions. No item holds the mouse afterwards, and if the
        button is released later, that changes nothing.
        """
        self._cancel_drag()
        if self.mouseGrabberItem() is None:
            return
        for item in self.element_items.values():
            item.setPos(*item.element.position)
        # ungrabMouse() is not enough. Qt keeps the places where the cards were taken
        # until a release, and would use them again in the next drag, of any card.
        for view in self.views():
            view.let_go()

    # ── Connection drag ───────────────────────────────────────────────────────

    def start_connection_drag(self, from_port_item: PortItem) -> None:
        """Called by PortItem when the user begins to drag a link from it."""
        from hydrosim.gui.canvas.connection_item import TempConnectionItem

        self._dragging     = True
        self._drag_from_port = from_port_item
        self._temp_line = TempConnectionItem(
            from_port_item.scene_connection_point(), from_port_item.category)
        self.addItem(self._temp_line)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging and self._temp_line:
            self._temp_line.update_end(event.scenePos())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            source = self._drag_from_port.parentItem()
            target = self._card_at(event)
            self._cancel_drag()
            if target is not None and target is not source:
                self.link_dropped.emit(source.element.id, target.element.id, event.screenPos())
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
        # A key that is still held after it removed a link in the details panel must not delete the element too
        if (event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and not event.isAutoRepeat()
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
        self._drag_from_port = None
        self._dragging = False

    def _card_at(self, event) -> ElementItem | None:
        """
        The card in front where the mouse is, also if that is on one of its dots. None where the
        canvas cannot be seen: outside the view, and behind what lies over it.
        """
        window = event.widget().window()
        if window.childAt(window.mapFromGlobal(event.screenPos())) is not event.widget():
            return None
        for item in self.items(event.scenePos()):
            if isinstance(item, PortItem):
                return item.parentItem()
            if isinstance(item, ElementItem) and item.covers(event.scenePos()):
                return item
        return None

    # ── Marks on the cards ────────────────────────────────────────────────────

    def mark_results_available(self, element_ids: list[str]) -> None:
        """Put the green dot on these cards, and on no others."""
        for eid, item in self.element_items.items():
            item.set_has_results(eid in element_ids)

    def mark_problems(self, marks: Mapping[str, tuple[Level, Sequence[str]]]) -> None:
        """Mark these cards, each with the worst level of its problems and their texts, and no others."""
        for element_id, item in self.element_items.items():
            item.set_mark(*marks.get(element_id, (None, ())))
