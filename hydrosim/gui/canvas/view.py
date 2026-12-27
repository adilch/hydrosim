"""
HydroView — QGraphicsView wrapper for the HydroScene.
Handles zoom (scroll wheel, buttons), pan (space+drag / middle-drag),
and the elements that are dropped on it.
"""
from __future__ import annotations

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSizeF, Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QTransform, QWheelEvent
from PyQt6.QtWidgets import (
    QFrame, QGraphicsView, QSizePolicy,
)

from hydrosim.gui.canvas.element_item import ElementItem
from hydrosim.gui.canvas.scene import HydroScene
from hydrosim.gui.styles.theme import ZOOM_MIN, ZOOM_MAX, ZOOM_STEP

# What the button of an element takes along in a drag: the type of the element
ELEMENT_MIME = "application/x-hydrosim-element-type"


class HydroView(QGraphicsView):
    """
    The viewport on the infinite canvas.

    Zoom  — scroll wheel (toward cursor) or ±buttons
    Pan   — Space+drag  OR  middle-mouse drag
    Drop  — takes an element from its button and emits element_dropped(type_name, scene_pos)
    """

    zoom_changed     = pyqtSignal(int)          # emits zoom percentage 40..200
    element_dropped  = pyqtSignal(str, QPointF) # (element_type_name, scene_pos)

    def __init__(self, scene: HydroScene, parent=None):
        super().__init__(scene, parent)
        self._zoom: float = 1.0
        self._panning     = False
        self._pan_start   = QPointF()
        self._space_held  = False

        self.setRenderHint(self.renderHints().__class__.Antialiasing, True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._apply_zoom()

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

    def zoom_to_fit(self) -> None:
        items = [i for i in self.scene().items() if i.isVisible()]
        if not items:
            return
        br = items[0].sceneBoundingRect()
        for item in items[1:]:
            br = br.united(item.sceneBoundingRect())
        br = br.adjusted(-40, -40, 40, 40)
        self.fitInView(br, Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom = self.transform().m11()
        self._zoom = max(ZOOM_MIN, min(ZOOM_MAX, self._zoom))
        self.zoom_changed.emit(int(round(self._zoom * 100)))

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
        self._bring_to_middle(card, covered)
        return True

    def bring_into_view(self, card: ElementItem, covered: QRect = QRect()) -> None:
        """Move the view if the card is outside, or in the part that is `covered`."""
        self.ensureVisible(self._part_to_see(card), 0, 0)
        if self.mapFromScene(self._part_to_see(card)).boundingRect().intersects(covered):
            self._bring_to_middle(card, covered)

    def _bring_to_middle(self, card: ElementItem, covered: QRect) -> None:
        """The middle of the view or, if the card would touch what is covered there, of the part at its right."""
        seen, part = self.viewport().rect(), self._part_to_see(card)
        place = self.mapFromScene(part).boundingRect()
        place.moveCenter(seen.center())
        aside = QPoint()
        if place.intersects(covered):
            aside.setX((covered.right() + seen.right()) // 2 - seen.center().x())
        middle = part.center() - QPointF(aside) / self.transform().m11()
        needed = QRectF(QPointF(), QSizeF(seen.size()) / self.transform().m11())
        needed.moveCenter(middle)
        # Else the view would stop at the edge of the scene, before the card is there
        self.setSceneRect(self.scene().sceneRect().united(needed))
        self.centerOn(middle)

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

    def mousePressEvent(self, event) -> None:
        if (event.button() == Qt.MouseButton.MiddleButton
                or (event.button() == Qt.MouseButton.LeftButton and self._space_held)):
            self._panning   = True
            self._pan_start = event.position()
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._panning:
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
        if self._panning:
            self._panning = False
            cursor = (QCursor(Qt.CursorShape.OpenHandCursor)
                      if self._space_held
                      else QCursor(Qt.CursorShape.ArrowCursor))
            self.setCursor(cursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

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
