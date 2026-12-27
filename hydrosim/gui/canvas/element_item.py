"""
ElementItem — the visual card representing one element on the canvas.
Subclass of QGraphicsItem; draws entirely via QPainter.
"""
from __future__ import annotations

import re
import textwrap
from collections.abc import Callable, Iterable, Sequence

from PyQt6.QtCore import QPointF, QRectF, QSizeF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QApplication, QGraphicsItem, QGraphicsSceneMouseEvent, QStyleOptionGraphicsItem,
)

from hydrosim.gui import catalogue
from hydrosim.gui.canvas.port_item import PortItem
from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import (
    BORDER_SUBTLE, GRID_SPACING,
    CARD_BAR_H, CARD_BAR_W, CARD_BORDER_W, CARD_CORNER_R, CARD_HEIGHT, CARD_ICON,
    CARD_LINE_GAP, CARD_LINE_H, CARD_LINE_SIZE, CARD_LINE_Y,
    CARD_MARK_INSET, CARD_MARK_R, CARD_MARK_RING_W,
    CARD_NAME_H, CARD_NAME_SIZE, CARD_NAME_Y, CARD_PADDING_H, CARD_RESULTS_R, CARD_SELECTED_W,
    CARD_SHADOW, CARD_SHADOW_DROP, CARD_SHADOW_LAYERS, CARD_TILE, CARD_TILE_R, CARD_WIDTHS,
    CAT_STOCK, DIALOG_ICON_BG, ERR_RED,
    OK_GREEN, PANEL_BG,
    PORT_DIAMETER,
    SEL_BLUE, SURFACE_ACTIVE, TEXT_PRIMARY, TEXT_SECONDARY, WARN_AMBER,
)
from hydrosim.model.base import ElementBase, Port, PortType
from hydrosim.model.elements import Constant, Expression, Reservoir, TimeHistoryResult, TimeSeries, WaterStore
from hydrosim.model.fields import number_text
from hydrosim.model.problems import Level

# Around a card, for its shadow and for its dots, which are half outside
CARD_MARGIN = PORT_DIAMETER
# Where the name and the second line begin
_TEXT_X = CARD_PADDING_H + CARD_TILE + CARD_PADDING_H
# What the bar of a store takes from the second line
_BESIDE_BAR = CARD_BAR_W + CARD_LINE_GAP
# From the middle of the mark to the outside of its ring
_MARK_REACH = CARD_MARK_R + CARD_MARK_RING_W

# A line of the tooltip has so many letters, and one text in it so many lines
_TIP_LETTERS = 90
_TIP_LINES   = 5

# With its separators, decimal point, sign and exponent
_NUMBER = r"[+-]?\.?\d+(?:[.,]\d+)*\.?(?:[eE][+-]?\d+)?"


# ── What a card says ──────────────────────────────────────────────────────────

def card_size(element: ElementBase) -> QSizeF:
    """
    How large the card of an element is, without its margin: as wide as its name and its second line
    need. A formula does not count, and a chart is as wide as without series, however many it has.
    """
    needed = QFontMetrics(_name_font()).horizontalAdvance(element.name)
    if not _shows_formula(element):
        line = QFontMetrics(_line_font()).horizontalAdvance(second_line(element))
        needed = max(needed, line if _fullness(element) is None else _BESIDE_BAR + line)
    width = next((width for width in CARD_WIDTHS if needed <= _text_width(width)), CARD_WIDTHS[-1])
    return QSizeF(width, CARD_HEIGHT)


def second_line(element: ElementBase, series: int = 0) -> str:
    """
    What a card says below the name: the value of an element that has one, or what it is set to.
    `series` is how many inputs of a chart have a link, which the element does not know.
    """
    if isinstance(element, Constant):
        return _amount(element.value, element.units)
    if isinstance(element, TimeSeries):
        return _count(len(element.data), "row", "rows")
    if isinstance(element, WaterStore):
        return _amount(element.initial_storage, element.units)
    if isinstance(element, Reservoir):
        return _amount(element.initial_volume, element.volume_units)
    if isinstance(element, Expression):
        return _units(element.output_units) or " ".join(element.formula.split())
    if isinstance(element, TimeHistoryResult):
        return _count(series, "series", "series") if series else "No series"
    return element.summary() or _kind(element)


def shortened(text: str, room: float, width_of: Callable[[str], float], in_words: bool = False) -> str:
    """
    The text, or as many of its pieces as have room with "…" after them. It is cut at a space and,
    with `in_words`, also between two letters, but never within a number: 2000 must not look like 200.
    """
    if width_of(text) <= room:
        return text
    kept, short = "", "…"
    for piece in re.findall(rf"{_NUMBER}|." if in_words else r"\s*\S+", text):
        kept += piece
        longer = kept.rstrip(" ,") + "…"
        if width_of(longer) > room:
            break
        short = longer
    return short


def _shows_formula(element: ElementBase) -> bool:
    """Whether the second line is a formula, as there are no units."""
    return isinstance(element, Expression) and not _units(element.output_units)


def _fullness(element: ElementBase) -> float | None:
    """How full a store is at the start, from 0 to 1, or None for an element that is none."""
    if isinstance(element, WaterStore):
        lowest, highest, start = element.lower_bound, element.upper_bound, element.initial_storage
    elif isinstance(element, Reservoir):
        lowest, highest, start = element.min_volume, element.max_volume, element.initial_volume
    else:
        return None
    if highest is None or not highest > lowest:
        return 0.0
    return max(0.0, min(1.0, (start - lowest) / (highest - lowest)))


def _tooltip(element: ElementBase, series: int, wrong: Iterable[str]) -> str:
    """
    All of the name, the kind, the second line, the description, the formulas, the inputs and
    outputs with their units, and what is wrong with the element.
    """
    formulas = [formula for formula in element.formulas() if formula.strip()]
    texts = [
        element.description,
        _listed("Formula", "Formulas", formulas, "; "),
        _listed("Input", "Inputs", map(_with_units, element.input_ports.values()), ", "),
        _listed("Output", "Outputs", map(_with_units, element.output_ports.values()), ", "),
        *wrong,
    ]
    lines = [element.name, _kind(element)]
    line = second_line(element, series)
    if _fullness(element) is not None:
        lines.append(f"Starts at {line}")
    elif not isinstance(element, Expression) and line != _kind(element):    # its units and formula follow
        lines.append(line)
    for text in texts:
        lines += textwrap.wrap(text, _TIP_LETTERS, max_lines=_TIP_LINES, placeholder=" …")
    return "\n".join(lines)


def _listed(one: str, several: str, texts: Iterable[str], between: str) -> str:
    texts = list(texts)
    return f"{one if len(texts) == 1 else several}: {between.join(texts)}" if texts else ""


def _with_units(port: Port) -> str:
    units = _units(port.units)
    return f"{port.name} ({units})" if units else port.name


def _kind(element: ElementBase) -> str:
    return catalogue.entry(type(element).__name__).label


def on_grid(place: QPointF) -> QPointF:
    """The place of the grid that is nearest to this one."""
    return QPointF(round(place.x() / GRID_SPACING) * GRID_SPACING, round(place.y() / GRID_SPACING) * GRID_SPACING)


def _units(units: str) -> str:
    """"" for an element without units, which the model writes as "-"."""
    return "" if units == "-" else units


def _amount(value: float, units: str) -> str:
    """A number in full, "50,000,000 m3"."""
    text = number_text(value)
    if text != "?":
        text = f"{value:,.10g}"
    return f"{text} {_units(units)}".rstrip()


def _count(count: int, one: str, several: str) -> str:
    return f"{count:,} {one if count == 1 else several}"


def _name_font() -> QFont:
    return theme.font(CARD_NAME_SIZE, bold=True)


def _line_font() -> QFont:
    return theme.font(CARD_LINE_SIZE)


def _text_width(card_width: float) -> int:
    """The room for the name, and for the second line, on a card of this width."""
    return int(card_width) - _TEXT_X - CARD_PADDING_H


# ── The card ──────────────────────────────────────────────────────────────────

class ElementItem(QGraphicsItem):
    """
    Visual card for one HydroSim element: its icon on a tile, its name and one more line.
    At the middle of the left edge is a dot for all its inputs, and at the right one for all
    its outputs, if it has any.
    """

    def __init__(self, element: ElementBase, parent: QGraphicsItem | None = None):
        super().__init__(parent)
        self.element    = element
        self._entry     = catalogue.entry(type(element).__name__)
        self._colour    = QColor(self._entry.colour)
        self._dots: dict[PortType, PortItem] = {}
        self._size        = card_size(element)
        self._series      = 0
        self._has_results = False
        self._mark: Level | None  = None    # of the worst problem of the element
        self._wrong: tuple[str, ...] = ()   # the texts of those that give the mark
        self._dragged     = False       # since the mouse was pressed on this card
        self._snaps       = False       # while the mouse moves this card, alone or with others

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setPos(element.position[0], element.position[1])
        self.setZValue(1)
        self.refresh()

    # ── Geometry ──────────────────────────────────────────────────────────────

    def boundingRect(self) -> QRectF:
        return self._card_rect().adjusted(-CARD_MARGIN, -CARD_MARGIN, CARD_MARGIN, CARD_MARGIN)

    def _card_rect(self) -> QRectF:
        return QRectF(QPointF(), self._size)

    def shape(self) -> QPainterPath:
        """Where the card takes the mouse, and what a selection box has to touch: not the shadow around it."""
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)       # else there is a hole where a dot lies on the card
        path.addRect(self._card_rect())
        for dot in self._dots.values():
            path.addPath(dot.mapToParent(dot.shape()))
        if self._mark is not None:
            path.addEllipse(self._mark_middle(), _MARK_REACH, _MARK_REACH)
        return path

    def _mark_middle(self) -> QPointF:
        return QPointF(self._size.width() - CARD_MARK_INSET, CARD_MARK_INSET)

    def covers(self, scene_pos: QPointF) -> bool:
        """Whether this place is on the card itself, and not on the shadow around it."""
        return self._card_rect().contains(self.mapFromScene(scene_pos))

    # ── Dots ──────────────────────────────────────────────────────────────────

    def dot(self, side: PortType) -> PortItem | None:
        """The dot for the inputs, on the left, or the one for the outputs. None if the element has none."""
        return self._dots.get(side)

    def set_links(self, inputs: int, outputs: int) -> None:
        """How many links come in and go out. A dot with a link is filled, and a chart shows how many it has."""
        if inputs != self._series:
            self._series = inputs
            self._write_tooltip()
        for side, count in ((PortType.INPUT, inputs), (PortType.OUTPUT, outputs)):
            if side in self._dots:
                self._dots[side].set_connected(count > 0)
        self.update()

    def _place_dots(self) -> None:
        """Make the dots that the element needs now, take away those that it does not, and put them in place."""
        element = self.element
        # One that reads its inputs from formulas gets them as soon as a formula names something
        needed = {PortType.INPUT:  bool(element.input_ports or element.formulas()),
                  PortType.OUTPUT: bool(element.output_ports)}
        for side, is_needed in needed.items():
            if is_needed and side not in self._dots:
                self._dots[side] = PortItem(side, element.category.value, parent=self)
            elif not is_needed and side in self._dots:
                dot = self._dots.pop(side)
                dot.setParentItem(None)     # this alone leaves it on the scene
                if self.scene() is not None:
                    self.scene().removeItem(dot)
        for side, dot in self._dots.items():
            dot.setPos(0 if side is PortType.INPUT else self._size.width(), self._size.height() / 2)

    # ── Paint ─────────────────────────────────────────────────────────────────

    def paint(
        self,
        painter:  QPainter,
        option:   QStyleOptionGraphicsItem,
        widget=None,
    ) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._card_rect()

        self._paint_shadow(painter, r)
        self._paint_background(painter, r)
        self._paint_icon(painter)
        self._paint_name(painter)
        self._paint_second_line(painter)
        self._paint_mark(painter)

    def _paint_shadow(self, painter: QPainter, r: QRectF) -> None:
        """
        A soft shadow, within boundingRect(). It must not become a
        QGraphicsDropShadowEffect again: the scene then files the card and its dots
        by an outline that includes the shadow, which changes with the zoom and when
        the card is taken off the scene. So a deleted card could be left behind in
        the scene, which aborts the app as soon as that part is drawn.
        """
        colour = QColor(CARD_SHADOW)
        for larger_by, opacity in CARD_SHADOW_LAYERS.items():
            layer = r.adjusted(-larger_by, -larger_by, larger_by, larger_by)
            path  = QPainterPath()
            path.addRoundedRect(layer.translated(0, CARD_SHADOW_DROP),
                                CARD_CORNER_R + larger_by, CARD_CORNER_R + larger_by)
            colour.setAlpha(opacity)
            painter.fillPath(path, colour)

    def _paint_background(self, painter: QPainter, r: QRectF) -> None:
        path = QPainterPath()
        path.addRoundedRect(r, CARD_CORNER_R, CARD_CORNER_R)

        painter.fillPath(path, QColor(PANEL_BG))

        if self.isSelected():
            pen = QPen(QColor(SEL_BLUE), CARD_SELECTED_W)
        else:
            pen = QPen(QColor(BORDER_SUBTLE), CARD_BORDER_W)
        painter.strokePath(path, pen)

    def _paint_icon(self, painter: QPainter) -> None:
        """The icon on a small tile in a tint of its colour."""
        top  = (CARD_HEIGHT - CARD_TILE) / 2
        tile = QPainterPath()
        tile.addRoundedRect(QRectF(CARD_PADDING_H, top, CARD_TILE, CARD_TILE), CARD_TILE_R, CARD_TILE_R)
        painter.fillPath(tile, QColor(DIALOG_ICON_BG[self.element.category.value]))
        inside = (CARD_TILE - CARD_ICON) / 2
        painter.drawPixmap(QPointF(CARD_PADDING_H + inside, top + inside), self._entry.pixmap(CARD_ICON))

    def _paint_name(self, painter: QPainter) -> None:
        room = QRectF(_TEXT_X, CARD_NAME_Y, _text_width(self._size.width()), CARD_NAME_H)
        font = _name_font()
        name = QFontMetrics(font).elidedText(self.element.name, Qt.TextElideMode.ElideRight, int(room.width()))
        self._paint_text(painter, room, name, font, TEXT_PRIMARY)

    def _paint_second_line(self, painter: QPainter) -> None:
        """
        With a small bar before it for a store, if both have room, and a green dot at its end for
        a chart with results.
        """
        room = QRectF(_TEXT_X, CARD_LINE_Y, _text_width(self._size.width()), CARD_LINE_H)
        text, font = second_line(self.element, self._series), _line_font()
        width_of   = QFontMetrics(font).horizontalAdvance
        full       = _fullness(self.element)
        if full is not None and _BESIDE_BAR + width_of(text) <= room.width():
            bar = QRectF(room.left(), room.center().y() - CARD_BAR_H / 2, CARD_BAR_W, CARD_BAR_H)
            self._paint_bar(painter, bar, full)
            room.setLeft(room.left() + _BESIDE_BAR)
        if self._has_results:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(OK_GREEN))
            painter.drawEllipse(QPointF(room.right() - CARD_RESULTS_R, room.center().y()),
                                CARD_RESULTS_R, CARD_RESULTS_R)
            room.setRight(room.right() - 2 * CARD_RESULTS_R - CARD_LINE_GAP)
        text = shortened(text, room.width(), width_of, in_words=_shows_formula(self.element))
        self._paint_text(painter, room, text, font, TEXT_SECONDARY)

    def _paint_mark(self, painter: QPainter) -> None:
        """Red if a problem of the element stops the run, else amber."""
        if self._mark is None:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        for colour, radius in ((PANEL_BG, _MARK_REACH),
                               (ERR_RED if self._mark is Level.ERROR else WARN_AMBER, CARD_MARK_R)):
            painter.setBrush(QColor(colour))
            painter.drawEllipse(self._mark_middle(), radius, radius)

    @staticmethod
    def _paint_bar(painter: QPainter, bar: QRectF, full: float) -> None:
        track, filled = QPainterPath(), QPainterPath()
        track.addRoundedRect(bar, CARD_BAR_H / 2, CARD_BAR_H / 2)
        filled.addRect(QRectF(bar.left(), bar.top(), bar.width() * full, bar.height()))
        painter.fillPath(track, QColor(SURFACE_ACTIVE))
        painter.fillPath(track.intersected(filled), QColor(CAT_STOCK))

    @staticmethod
    def _paint_text(painter: QPainter, room: QRectF, text: str, font: QFont, colour: str) -> None:
        painter.setFont(font)
        painter.setPen(QColor(colour))
        painter.drawText(room, Qt.TextFlag.TextSingleLine | Qt.AlignmentFlag.AlignVCenter, text)

    # ── State setters ─────────────────────────────────────────────────────────

    def set_element(self, element: ElementBase) -> None:
        """
        Show this element, at its stored position. It can be the same one after a
        change, or a new object with the same id after an undo. A dot stays as long as
        the element needs it. Links are left to HydroScene.sync, which redraws them all.
        """
        self.element = element

        # Without this flag the move is not reported, or it would be stored as an edit
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, False)
        self.setPos(*element.position)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.refresh()

    def set_has_results(self, v: bool) -> None:
        self._has_results = v
        self.update()

    def set_mark(self, level: Level | None, texts: Sequence[str] = ()) -> None:
        """
        Mark the card for problems of which this is the worst level, and put their texts at the end
        of the tooltip. With None there is no mark.
        """
        if (level, tuple(texts)) == (self._mark, self._wrong):
            return
        self._mark, self._wrong = level, tuple(texts)
        self._write_tooltip()
        self.update()

    def _write_tooltip(self) -> None:
        self.setToolTip(_tooltip(self.element, self._series, self._wrong))

    def refresh(self) -> None:
        """
        Redraw after element data changes. The size is kept between calls: Qt must
        be told before it changes, or a deleted card can crash the app.
        """
        self.prepareGeometryChange()
        self._size = card_size(self.element)
        self._place_dots()
        self._write_tooltip()
        self.update()

    # ── Interaction ───────────────────────────────────────────────────────────

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        """
        Move this card, and the others that are selected, each along the grid or, with Alt, freely.
        A hand that shakes during a click moves nothing: a card off the grid would jump to it.
        """
        free = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        way  = event.screenPos() - event.buttonDownScreenPos(Qt.MouseButton.LeftButton)
        self._dragged = self._dragged or free or way.manhattanLength() >= QApplication.startDragDistance()
        if not self._dragged:
            return
        cards = [self, *(shown for shown in self.scene().selectedItems() if isinstance(shown, ElementItem))]
        for card in cards:
            card._snaps = not free
        try:
            super().mouseMoveEvent(event)
        finally:
            for card in cards:
                card._snaps = False

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        scene = self.scene()
        if scene and hasattr(scene, "element_double_clicked"):
            scene.element_double_clicked.emit(self.element.id)
        super().mouseDoubleClickEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self._snaps:
            return on_grid(value)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            scene = self.scene()
            if scene and hasattr(scene, "element_moved"):
                scene.element_moved.emit(
                    self.element.id,
                    float(self.pos().x()),
                    float(self.pos().y()),
                )
            # The links follow the card
            if scene and hasattr(scene, "_update_connections_for"):
                scene._update_connections_for(self.element.id)
        return super().itemChange(change, value)
