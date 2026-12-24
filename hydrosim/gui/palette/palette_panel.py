"""
PalettePanel — left sidebar listing all available element types.
Items are draggable onto the canvas. Double-click creates at viewport centre.
"""
from __future__ import annotations

from PyQt6.QtCore import QByteArray, QMimeData, Qt, pyqtSignal
from PyQt6.QtGui import QDrag, QFont, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from hydrosim.gui import catalogue
from hydrosim.gui.canvas.view import PALETTE_MIME
from hydrosim.gui.styles.theme import (
    APP_BG, BORDER_SUBTLE, CAT_COLOURS, CAT_HEADER_H, FONT_UI,
    PAL_ICON_SIZE, PAL_ROW_H, PANEL_BG,
    TEXT_PRIMARY, TEXT_SECONDARY,
)
from hydrosim.model.elements import ELEMENT_TYPES


# ── Palette Item widget ───────────────────────────────────────────────────────

class _PaletteItem(QWidget):
    """One draggable element type row: its icon and label, with the description as tooltip."""

    double_clicked = pyqtSignal(str)   # emits type_name

    def __init__(self, entry: catalogue.Entry, parent=None):
        super().__init__(parent)
        self._type_name = entry.type_name
        self._searched  = f"{entry.label} {entry.type_name} {entry.description}".lower()
        self.setFixedHeight(PAL_ROW_H)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 8, 0)
        layout.setSpacing(8)

        # Only an element knows its category, which gives the colour it has on the canvas
        category = ELEMENT_TYPES[entry.type_name](entry.label).category.value
        icon_lbl = QLabel()
        icon_lbl.setPixmap(entry.pixmap(PAL_ICON_SIZE, CAT_COLOURS[category]))
        layout.addWidget(icon_lbl)

        name_lbl = QLabel(entry.label)
        name_lbl.setFont(QFont(FONT_UI, 10))
        name_lbl.setStyleSheet(f"color: {TEXT_PRIMARY};")
        layout.addWidget(name_lbl)
        layout.addStretch()

        self.setToolTip(f"<b>{entry.label}</b><br>{entry.description}<br>"
                        f"<small>Drag to canvas or double-click</small>")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._normal_style = ""
        self._hover_style  = f"_PaletteItem {{ background: {APP_BG}; }}"
        self._drag_start = None

    def enterEvent(self, event) -> None:
        self.setStyleSheet(self._hover_style)

    def leaveEvent(self, event) -> None:
        self.setStyleSheet(self._normal_style)

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit(self._type_name)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (self._drag_start is not None
                and event.buttons() & Qt.MouseButton.LeftButton):
            if ((event.position().toPoint() - self._drag_start).manhattanLength() > 6):
                self._start_drag()
        super().mouseMoveEvent(event)

    def matches(self, query: str) -> bool:
        """Whether the label or the description contains this text."""
        return query.lower().strip() in self._searched

    def _start_drag(self) -> None:
        mime = QMimeData()
        mime.setData(PALETTE_MIME,
                     QByteArray(self._type_name.encode("utf-8")))

        drag = QDrag(self)
        drag.setMimeData(mime)

        # Drag pixmap: 50% opacity copy of the widget
        px = QPixmap(self.size())
        px.fill(Qt.GlobalColor.transparent)
        p  = QPainter(px)
        p.setOpacity(0.5)
        self.render(p)
        p.end()
        drag.setPixmap(px)
        drag.setHotSpot(self._drag_start)
        self.setStyleSheet(self._normal_style)
        drag.exec(Qt.DropAction.CopyAction)
        self._drag_start = None


# ── Group section ─────────────────────────────────────────────────────────────

class _GroupSection(QWidget):
    """Collapsible section header + items for one group of the catalogue."""

    item_double_clicked = pyqtSignal(str)

    def __init__(self, group: str, parent=None):
        super().__init__(parent)
        self._group    = group
        self._expanded = True
        self._items: list[_PaletteItem] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        self._header = QPushButton()
        self._header.setFlat(True)
        self._header.setFixedHeight(CAT_HEADER_H)
        self._header.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; "
            f"text-align: left; padding: 0 8px; color: {TEXT_SECONDARY}; "
            f"font-family: {FONT_UI}; font-size: 11px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: {APP_BG}; }}"
        )
        self._update_header()
        self._header.clicked.connect(self._toggle)
        layout.addWidget(self._header)

        # Items container
        self._items_widget = QWidget()
        self._items_layout = QVBoxLayout(self._items_widget)
        self._items_layout.setContentsMargins(0, 0, 0, 4)
        self._items_layout.setSpacing(0)
        layout.addWidget(self._items_widget)

    def _update_header(self) -> None:
        arrow = "▼" if self._expanded else "▶"
        self._header.setText(f"{arrow}  {self._group}")

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self._items_widget.setVisible(self._expanded)
        self._update_header()

    def add_item(self, item: _PaletteItem) -> None:
        self._items.append(item)
        self._items_layout.addWidget(item)
        item.double_clicked.connect(self.item_double_clicked)

    def filter(self, query: str) -> bool:
        """Show/hide items matching query. Returns True if any visible."""
        found = [item.matches(query) for item in self._items]
        for item, visible in zip(self._items, found):
            item.setVisible(visible)
        self.setVisible(any(found))
        return any(found)


# ── PalettePanel ──────────────────────────────────────────────────────────────

class PalettePanel(QWidget):
    """
    200px fixed-width left sidebar.
    Search bar → collapsible groups → draggable element items.
    """

    element_requested = pyqtSignal(str)  # type_name — double-click or enter in search

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(140)
        self.setMaximumWidth(480)
        self.setObjectName("palette_panel")
        self.setStyleSheet(
            f"#palette_panel {{ background: {PANEL_BG}; "
            f"border-right: 1px solid {BORDER_SUBTLE}; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Search bar ─────────────────────────────────────────────────────
        search_wrap = QWidget()
        search_wrap.setFixedHeight(48)
        search_wrap.setStyleSheet(
            f"background: {PANEL_BG}; border-bottom: 1px solid #EEF0F4;"
        )
        sw_layout = QHBoxLayout(search_wrap)
        sw_layout.setContentsMargins(10, 8, 10, 8)

        self._search = QLineEdit()
        self._search.setPlaceholderText("🔍  Search elements…")
        self._search.setFont(QFont(FONT_UI, 12))
        self._search.setStyleSheet(
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 7px; "
            f"padding: 4px 8px; background: {APP_BG}; color: {TEXT_PRIMARY};"
        )
        self._search.textChanged.connect(self._filter)
        sw_layout.addWidget(self._search)
        root.addWidget(search_wrap)

        # ── Scroll area for groups ─────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setObjectName("palette_content")
        content.setStyleSheet(f"#palette_content {{ background: {PANEL_BG}; }}")
        self._content_layout = QVBoxLayout(content)
        self._content_layout.setContentsMargins(0, 4, 0, 4)
        self._content_layout.setSpacing(0)

        self._sections: list[_GroupSection] = []
        self._build_sections()
        self._content_layout.addStretch()

        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)

    def _build_sections(self) -> None:
        for group in catalogue.GROUPS:
            section = _GroupSection(group)
            for entry in catalogue.ENTRIES:
                if entry.group == group:
                    section.add_item(_PaletteItem(entry))
            section.item_double_clicked.connect(self.element_requested)
            self._content_layout.addWidget(section)
            self._sections.append(section)

    def _filter(self, query: str) -> None:
        for section in self._sections:
            section.filter(query)
