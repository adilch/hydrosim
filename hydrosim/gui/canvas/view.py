"""
HydroView — QGraphicsView wrapper for the HydroScene.
Handles zoom (scroll wheel, buttons), pan (space+drag / middle-drag), the box that
selects (drag on empty canvas), and the elements that are dropped on it.
"""
from __future__ import annotations

from collections.abc import Sequence

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSizeF, Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QMouseEvent, QTransform, QWheelEvent
from PyQt6.QtWidgets import (
    QFrame, QGraphicsView, QSizePolicy,
)

from hydrosim.gui.canvas.element_item import ElementItem
from hydrosim.gui.canvas.scene import HydroScene
from hydrosim.gui.styles.theme import FIT_MARGIN, ZOOM_MIN, ZOOM_MAX, ZOOM_STEP

# What the button of an element takes along in a drag: the type of the element
ELEMENT_MIME = "application/x-hydrosim-element-type"


class HydroView(QGraphicsView):
    """
    The viewport on the infinite canvas.

    Zoom  — scroll wheel (toward cursor) or ±buttons
    Pan   — Space+drag  OR  middle-mouse drag, until the button that began it is released
    Box   — a drag with the left button on empty canvas selects the cards it touches, and with Ctrl adds them
    Drop  — takes an element from its button and emits element_dropped(type_name, scene_pos)
    """

    zoom_changed     = pyqtSignal(int)          # emits zoom percentage 40..200
    element_dropped  = pyqtSignal(str, QPointF) # (element_type_name, scene_pos)
    empty_double_clicked = pyqtSignal(QPointF)  # the place on the scene, where there is no card, dot or link

    def __init__(self, scene: HydroScene, parent=None):
        super().__init__(scene, parent)
        self._zoom: float = 1.0
        self._pan_button: Qt.MouseButton | None = None      # the one that began the pan under way
        self._pan_start   = QPointF()
        self._space_held  = False

        self.setRenderHint(self.renderHints().__class__.Antialiasing, True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRubberBandSelectionMode(Qt.ItemSelectionMode.IntersectsItemShape)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._apply_zoom()
        scene.synced.connect(self._reach_all_cards)

    # ── Zoom ──────────────────────────────────────────────────────────────────

    def _apply_zoom(self) -> None:
        t = QTransform()
        t.scale(self._zoom, self._zoom)
        self.setTransform(t)
        self.zoom_changed.emit(int(round(self._zoom * 100)))

    def _zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        new_zoom = max(ZOOM_MIN, min(ZOOM_MAX, self._zoom * factor))
        if abs(new_zoom - self._zoom) < 1e-6:
            return

        if anchor is None:
            anchor = self.mapToScene(self.viewport().rect().center())

        old_scene_pos = anchor
        self._zoom = new_zoom
        self._apply_zoom()
        new_viewport_pos = self.mapFromScene(old_scene_pos)
        delta = self.mapToScene(self.viewport().rect().center()) - \
                self.mapToScene(new_viewport_pos)
        self.centerOn(old_scene_pos.x() - delta.x(),
                      old_scene_pos.y() - delta.y())

    def zoom_in(self)    -> None: self._zoom_by(1.0 + ZOOM_STEP)
    def zoom_out(self)   -> None: self._zoom_by(1.0 / (1.0 + ZOOM_STEP))
    def zoom_reset(self) -> None:
        self._zoom = 1.0
        self._apply_zoom()

    def show_model(self) -> None:
        """How a model is shown when it is opened: all of it, at no more than 100 %."""
        if self.scene().items():
            self.zoom_to_fit(1.0)
        else:
            self.zoom_reset()
            self._centre_on(self.scene().sceneRect().center())

    def zoom_to_fit(self, most: float = ZOOM_MAX) -> None:
        """
        Show all that is on the canvas, in the middle and as large as it can be, up to the zoom `most`.
        Of what is too large for the smallest zoom it is the middle part.
        """
        items = [i for i in self.scene().items() if i.isVisible()]
        if not items:
            return
        br = items[0].sceneBoundingRect()
        for item in items[1:]:
            br = br.united(item.sceneBoundingRect())
        br = br.adjusted(-FIT_MARGIN, -FIT_MARGIN, FIT_MARGIN, FIT_MARGIN)
        room = self.viewport().size()
        self._zoom = max(ZOOM_MIN, min(most, room.width() / br.width(), room.height() / br.height()))
        self._apply_zoom()
        self._centre_on(br.center())

    # ── Where an element is ───────────────────────────────────────────────────

    def show_element(self, element_id: str, covered: QRect = QRect()) -> bool:
        """
        Select this element alone and bring it to the middle, at the same zoom. `covered` is a part
        of the view that something lies over: the element does not end up behind it. Returns False
        if there is no such element, and then nothing happens.
        """
        card = self.scene().element_items.get(element_id)
        if card is None:
            return False
        self.scene().end_drag()
        self.scene().clearSelection()
        card.setSelected(True)
        self._bring_to_middle(self._part_to_see(card), covered)
        return True

    def bring_into_view(self, cards: Sequence[ElementItem], covered: QRect = QRect()) -> None:
        """
        Move the view if one of the cards is outside, or in the part that is `covered`, at the lower
        left. If there is no room for all of them beside that, the one at the upper left is shown,
        and as many of the others as can be without a long search.
        """
        places = [self._place_of(card) for card in cards]
        if self._count_seen(places, QPoint(), covered) == len(cards):
            return
        if len(cards) == 1:
            self._show_card(cards[0], covered)
            return
        move = self._least_move(places, covered)
        if move is None:
            first = min(range(len(cards)), key=lambda n: places[n].left() + places[n].top())
            move  = self._move_without_room(places, places[first], covered)
            if move is None:        # it is larger than the free part itself
                self._show_card(cards[first], covered)
                return
        middle = QRectF(self.viewport().rect()).center() - QPointF(move)
        self._centre_on(self.viewportTransform().inverted()[0].map(middle))

    def _show_card(self, card: ElementItem, covered: QRect) -> None:
        self.ensureVisible(self._part_to_see(card), 0, 0)
        # It can be behind what is covered, of which ensureVisible() knows nothing
        if not self._count_seen([self._place_of(card)], QPoint(), covered):
            self._bring_to_middle(self._part_to_see(card), covered)

    def _place_of(self, card: ElementItem) -> QRect:
        """Where the card is in the view, in pixels."""
        return self.mapFromScene(self._part_to_see(card)).boundingRect()

    def _count_seen(self, places: Sequence[QRect], move: QPoint, covered: QRect) -> int:
        """How many of these places are wholly in the view, and not behind what is covered, after this move."""
        view  = self.viewport().rect().adjusted(-2, -2, 2, 2)       # rounding can put an edge outside
        moved = (place.translated(move) for place in places)
        return sum(view.contains(place) and not place.intersects(covered) for place in moved)

    def _least_move(self, places: Sequence[QRect], covered: QRect) -> QPoint | None:
        """
        The shortest move of the cards after which all of them are seen, or None. For each move to
        the side that takes a card past the covered part, those that are still above it go up.
        """
        view, whole = self.viewport().rect(), QRect()
        for place in places:
            whole = whole.united(place)
        if whole.width() > view.width() or whole.height() > view.height():
            return None
        left, right = view.left() - whole.left(), view.right() - whole.right()
        up, down    = view.top() - whole.top(), view.bottom() - whole.bottom()
        # Rounding can move a card by a pixel, so it does not go right up to the covered part
        beside, above = covered.right() + 3, covered.top() - 3
        aside  = {0, left, right, *(beside - place.left() for place in places)}
        moves  = []
        for x in {max(left, min(right, x)) for x in aside}:
            y = min([down, *(above - place.bottom() for place in places
                             if not covered.isEmpty() and place.left() + x < beside)])
            if y >= up:
                moves.append(QPoint(x, max(up, min(0, y))))
        return min(moves, key=lambda move: move.x() ** 2 + move.y() ** 2, default=None)

    def _move_without_room(self, places: Sequence[QRect], first: QRect, covered: QRect) -> QPoint | None:
        """
        The move of the cards that shows the first one and the most of the others: the shortest one
        for the first, or all of them into a corner of the free part. None if the first has no room.
        """
        view, whole = self.viewport().rect(), QRect()
        for place in places:
            whole = whole.united(place)
        least = self._least_move([first], covered)
        moves = [] if least is None else [least]
        moves += [view.topLeft() - whole.topLeft(), view.topRight() - whole.topRight(),
                  QPoint(covered.right() + 3, view.top()) - whole.topLeft()]
        moves = [move for move in moves if self._count_seen([first], move, covered)]
        return max(moves, key=lambda move: self._count_seen(places, move, covered), default=None)

    def _bring_to_middle(self, part: QRectF, covered: QRect) -> None:
        """The middle of the view or, if the part would touch what is covered there, of what is at its right."""
        seen  = self.viewport().rect()
        place = self.mapFromScene(part).boundingRect()
        place.moveCenter(seen.center())
        aside = QPoint()
        if place.intersects(covered):
            aside.setX((covered.right() + seen.right()) // 2 - seen.center().x())
        self._centre_on(part.center() - QPointF(aside) / self.transform().m11())

    def _centre_on(self, middle: QPointF) -> None:
        """Bring this place to the middle of the view, at the same zoom."""
        needed = QRectF(QPointF(), QSizeF(self.viewport().size()) / self.transform().m11())
        needed.moveCenter(middle)
        # Else the view would stop at the edge of the scene, before the place is there
        self.setSceneRect(self._least_range().united(needed))
        self.centerOn(middle)

    def _least_range(self) -> QRectF:
        """What the view has to scroll over at least: the canvas, and all cards with a margin around them."""
        cards = self.scene().place_of_cards()
        if not cards.isEmpty():
            cards.adjust(-FIT_MARGIN, -FIT_MARGIN, FIT_MARGIN, FIT_MARGIN)
        return self.scene().sceneRect().united(cards)

    def _reach_all_cards(self) -> None:
        """Let the view scroll as far as there are cards now. What it shows stays where it is."""
        needed = self._least_range()
        if self.sceneRect().contains(needed):
            return
        shown = self.mapToScene(self.viewport().rect()).boundingRect()
        at    = self.viewportTransform()
        self.setSceneRect(self.sceneRect().united(needed).united(shown))
        self.horizontalScrollBar().setValue(round(-at.dx()))
        self.verticalScrollBar().setValue(round(-at.dy()))

    def _part_to_see(self, card: ElementItem) -> QRectF:
        """All of the card or, if that is higher than the view, the part with its name."""
        part = card.sceneBoundingRect()
        part.setHeight(min(part.height(), self.viewport().height() / self.transform().m11()))
        return part

    # ── Wheel zoom ────────────────────────────────────────────────────────────

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
            anchor = self.mapToScene(event.position().toPoint())
            self._zoom_by(factor, anchor)
            event.accept()
        else:
            factor = 1.12 if event.angleDelta().y() > 0 else 1.0 / 1.12
            anchor = self.mapToScene(event.position().toPoint())
            self._zoom_by(factor, anchor)
            event.accept()

    # ── Pan ───────────────────────────────────────────────────────────────────

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = True
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = False
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _still_pans(self, event) -> bool:
        """
        Whether a pan is under way. It ends here if its button is up, or goes down again: then
        something else got the release, such as a menu that was opened by the keyboard.
        """
        if self._pan_button is not None and (
                event.button() == self._pan_button or not event.buttons() & self._pan_button):
            self._end_pan()
        return self._pan_button is not None

    def mousePressEvent(self, event) -> None:
        if self._still_pans(event):
            event.accept()
            return
        if (event.button() == Qt.MouseButton.MiddleButton
                or (event.button() == Qt.MouseButton.LeftButton and self._space_held)):
            event.accept()
            if event.buttons() & ~event.button() & Qt.MouseButton.LeftButton:
                return          # a box, a card or a link is being dragged
            self._pan_button = event.button()
            self._pan_start = event.position()
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            return
        if event.buttons() == event.button():       # Qt would draw a box with any button
            left = event.button() == Qt.MouseButton.LeftButton
            self.setDragMode(QGraphicsView.DragMode.RubberBandDrag if left else QGraphicsView.DragMode.NoDrag)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        """Only the left button has one. For another, or for one that moves the view, it is a press like any other."""
        if self._still_pans(event) or event.button() != Qt.MouseButton.LeftButton or self._space_held:
            self.mousePressEvent(event)
            return
        place = event.position().toPoint()
        if self.items(place):
            super().mouseDoubleClickEvent(event)
        else:
            self.empty_double_clicked.emit(self.mapToScene(place))
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._still_pans(event):
            delta = event.position() - self._pan_start
            self._pan_start = event.position()
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - int(delta.x())
            )
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - int(delta.y())
            )
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == self._pan_button:
            self._end_pan()
            event.accept()
            return
        if event.button() == Qt.MouseButton.MiddleButton:       # its press did nothing
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _end_pan(self) -> None:
        self._pan_button = None
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor if self._space_held else Qt.CursorShape.ArrowCursor))

    def let_go(self) -> None:
        """End what the mouse is dragging, the view, a card or a selection box, as if it was released far away."""
        if self._pan_button is not None:
            self._end_pan()
        super().mouseReleaseEvent(QMouseEvent(
            QEvent.Type.MouseButtonRelease, QPointF(-1, -1), QPointF(-1, -1),
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier))

    # ── Drop of an element ─────────────────────────────────────────────────────

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(ELEMENT_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(ELEMENT_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        if event.mimeData().hasFormat(ELEMENT_MIME):
            type_name  = event.mimeData().data(ELEMENT_MIME).data().decode("utf-8")
            scene_pos  = self.mapToScene(event.position().toPoint())
            self.element_dropped.emit(type_name, scene_pos)
            event.acceptProposedAction()
        else:
            event.ignore()
