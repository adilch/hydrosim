"""
HydroSim design system: all colours, fonts and sizes. Never write a colour or a font
name anywhere else. The style sheet takes its colours from here too, see stylesheet().
"""
from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtGui import QFont

_STYLESHEET = Path(__file__).parent / "stylesheet.qss"

# ── Surfaces and lines ─────────────────────────────────────────────────────────
APP_BG         = "#F5F6FA"   # the window, bars, headings of tables, a button under the mouse
PANEL_BG       = "#FFFFFF"   # panels, dialogs, cards, boxes to type in
SURFACE_QUIET  = "#F9FAFB"   # every other row of a table, a box that cannot be changed
SURFACE_ACTIVE = "#EEF0F4"   # what is selected or pressed, an entry under the mouse, an empty track
BORDER_SUBTLE  = "#E5E7EB"
BORDER_STRONG  = "#D5D9E0"   # a border under the mouse, and what can be dragged
TOOLTIP_BG     = "#1A1A2E"

# ── Text ───────────────────────────────────────────────────────────────────────
TEXT_PRIMARY   = "#1A1A2E"
TEXT_SECONDARY = "#6B7280"
TEXT_TERTIARY  = "#9CA3AF"   # of something that is off
TEXT_FAINT     = "#C2C7D0"   # an icon of something that is off
ON_ACCENT      = "#FFFFFF"   # on blue, green or the dark of a tooltip

# ── Element category colours ───────────────────────────────────────────────────
CAT_INPUT  = "#4CAF82"   # green   Constant, Time Series …
CAT_STOCK  = "#2E86C1"   # blue    Water Store, Reservoir …
CAT_EXPR   = "#7650BE"   # violet  Expression, Sum …
CAT_RESULT = "#E8633A"   # orange  Time History

CAT_COLOURS = {
    "input":      CAT_INPUT,
    "stock":      CAT_STOCK,
    "expression": CAT_EXPR,
    "result":     CAT_RESULT,
}

# Behind the icon in a dialog
DIALOG_ICON_BG = {
    "input":      "#E8F5EE",
    "stock":      "#E3F0FA",
    "expression": "#EFEAF8",
    "result":     "#FBE9E4",
}

# ── What is chosen, and the main button ────────────────────────────────────────
SEL_BLUE         = "#2E86C1"
SEL_BLUE_HOVER   = "#2877AD"
SEL_BLUE_PRESSED = "#21699E"
SEL_BLUE_OFF     = "#7AAFD4"   # text on SEL_TINT, of a main button that is off
SEL_TINT         = "#E3F0FA"
SEL_TEXT         = "#21699E"   # blue letters, for which SEL_BLUE is too pale
TEXT_SELECTION   = "#BFD9ED"   # behind selected letters

# ── Good, wrong, and to be careful with ────────────────────────────────────────
OK_GREEN    = "#43A047"
OK_DARK     = "#2F7D33"      # text on OK_TINT, and behind the white text of Run
OK_DARK_HOVER   = "#286B2C"
OK_DARK_PRESSED = "#215A25"
OK_TINT     = "#E8F5E9"
ERR_RED     = "#E53935"
ERR_DARK    = "#B3261E"      # text on ERR_TINT
ERR_TINT    = "#FEF2F2"
ERR_TINT_HOVER = "#FBE0DF"
ERR_BORDER  = "#F0C6C5"
WARN_AMBER  = "#FB8C00"
WARN_TINT   = "#FFF8E1"
WARN_BORDER = "#FFE082"
WARN_TEXT   = "#795500"      # on WARN_TINT

# ── Formulas ───────────────────────────────────────────────────────────────────
SYNTAX_ELEM = "#4CAF82"
SYNTAX_OP   = "#8A93A0"
SYNTAX_NUM  = "#7B68C8"
SYNTAX_FN   = "#00897B"
CHIP_BG     = "#F2F8F4"      # a name that can be put into a formula
CHIP_BORDER = "#D9EBE0"

# ── Charts ─────────────────────────────────────────────────────────────────────
SERIES_COLOURS = (
    "#2E86C1", "#E8633A", "#4CAF82", "#7B68C8",
    "#E8A020", "#00897B", "#E53935", "#795548",
)
CHART_FRAME  = "#AAAAAA"
CHART_MEDIAN = "#808080"     # in the legend, where it stands for all the series

# ── Canvas ─────────────────────────────────────────────────────────────────────
GRID_DOT      = "#DEE2E8"
GRID_DOT_SIZE = 1.6
GRID_SPACING  = 20

# ── Fonts ──────────────────────────────────────────────────────────────────────
# The first one that there is. The others are for macOS and Linux
FONT_UI   = ["Segoe UI", "Helvetica Neue", "Noto Sans", "DejaVu Sans"]
FONT_MONO = ["Cascadia Mono", "Consolas", "Menlo", "Noto Sans Mono", "DejaVu Sans Mono"]

# ── Application frame ──────────────────────────────────────────────────────────
APP_MIN_WIDTH    = 1280

# ── Zone heights ───────────────────────────────────────────────────────────────
MENUBAR_HEIGHT   = 32
TOOLBAR_HEIGHT   = 48
PALETTE_WIDTH    = 200
STATUSBAR_HEIGHT = 28
TABS_HEIGHT      = 32   # the names of the tabs, the logo and Run
TAB_ROW_HEIGHT   = 56   # the buttons of a tab

# ── Element cards ──────────────────────────────────────────────────────────────
CARD_WIDTH         = 200
CARD_CORNER_R      = 10
CARD_TOP_BAR_H     = 4
CARD_PADDING_H     = 12
CARD_PADDING_V     = 10
CARD_DIVIDER_H     = 1
CARD_HEAD_HEIGHT   = 50   # icon + name + id area
CARD_MIN_HEIGHT    = 80
# The soft shadow: rounded rectangles on top of each other, each this much larger
# than the card on every side, in this colour with this opacity (of 255)
CARD_SHADOW        = "#000000"
CARD_SHADOW_LAYERS = {6: 2, 5: 1, 4: 1, 3: 2, 2: 3, 1: 4, 0: 4, -1: 3, -2: 2, -3: 2}
CARD_SHADOW_DROP   = 4    # how far the shadow lies below the card

# ── Ports ──────────────────────────────────────────────────────────────────────
PORT_DIAMETER    = 10
PORT_HOVER_D     = 14
PORT_ROW_HEIGHT  = 20
PORT_OFFSET_X    = 6

# ── Connections ────────────────────────────────────────────────────────────────
CONN_STROKE_W      = 2.2
CONN_STROKE_OPACITY = 0.92
CONN_SELECTED_W    = 3.2
CONN_CTRL_OFFSET   = 80    # base value; actual offset is adaptive (see connection_item.py)
ARROW_SIZE         = 10
CONN_ENDPOINT_R    = 3.5   # radius of the small filled circle drawn at the source end

# ── Canvas limits ──────────────────────────────────────────────────────────────
CANVAS_LOGICAL_W = 4000
CANVAS_LOGICAL_H = 3000
ZOOM_MIN         = 0.4
ZOOM_MAX         = 2.0
ZOOM_STEP        = 0.1

# ── Palette ────────────────────────────────────────────────────────────────────
PAL_ITEM_MARGIN   = 3
PAL_ITEM_PADDING_H = 9
PAL_ITEM_PADDING_V = 8
PAL_ITEM_RADIUS   = 8
PAL_ICON_SIZE     = 18
PAL_ROW_H         = 28
CAT_HEADER_H      = 24
CAT_SWATCH_SIZE   = 9
CAT_SWATCH_R      = 3

# ── Dialogs ────────────────────────────────────────────────────────────────────
DIALOG_RADIUS    = 14
DIALOG_HEAD_PAD  = 18
DIALOG_BODY_PAD  = 20
DIALOG_FOOT_PAD_V = 14
DIALOG_ICON_SIZE = 34
DIALOG_ICON_R    = 9
FIELD_GRID_COLS  = 2
FIELD_GRID_GAP   = 14
FIELD_ROW_GAP    = 16

# ── Buttons ────────────────────────────────────────────────────────────────────
BTN_RADIUS      = 6
BTN_PAD_V       = 8
BTN_PAD_H       = 16

# ── Form fields ────────────────────────────────────────────────────────────────
FIELD_RADIUS    = 6
FIELD_PAD_V     = 9
FIELD_PAD_H     = 11

# ── Forms drawn from the fields of an element ──────────────────────────────────
FORM_FIELD_GAP   = 10   # between two fields
FORM_LABEL_GAP   = 3    # between a value and its label or help
FORM_TABLE_ROW_H = 24
FORM_TABLE_ROWS  = 12   # a longer table scrolls

# ── Toolbar buttons ────────────────────────────────────────────────────────────
TBTN_HEIGHT  = 32
TBTN_RADIUS  = 7
TBTN_PAD_H   = 12

# ── Chips (Available Elements in Expression dialog) ────────────────────────────
CHIP_RADIUS  = 20
CHIP_PAD_V   = 6
CHIP_PAD_H   = 11
CHIP_DOT_SIZE = 8

# ── Result viewer window ───────────────────────────────────────────────────────
WIN_WIDTH    = 800
WIN_HEIGHT   = 500
WIN_RADIUS   = 12

# ── Animations ─────────────────────────────────────────────────────────────────
TRANSITION_FAST = 120
TRANSITION_MED  = 160
OVERLAY_FADE    = 140
DIALOG_ENTER_DUR = 160
PULSE_DUR       = 1000
PROGRESS_TRANSITION = 100

# ── Status pills ───────────────────────────────────────────────────────────────
PILL_RADIUS    = 20
PILL_DOT_SIZE  = 7

# ── Storage indicator (WaterStore dialog) ──────────────────────────────────────
STORAGE_TRACK_HEIGHT = 30
STORAGE_TRACK_RADIUS = 8
STORAGE_FILL_TOP     = "#4AA3DA"   # the light end of the fill, which goes on to CAT_STOCK


def font(pixels: int, bold: bool = False, mono: bool = False) -> QFont:
    """
    The font for a text of this height, which is at least 11 pixels. Formulas are `mono`, where
    all letters have the same width. A size in the style sheet counts more than the one of a font.
    """
    made = QFont(FONT_MONO if mono else FONT_UI)
    made.setStyleHint(QFont.StyleHint.Monospace if mono else QFont.StyleHint.SansSerif)
    made.setPixelSize(pixels)
    if bold:
        made.setWeight(QFont.Weight.DemiBold)
    return made


def stylesheet() -> str:
    """The style sheet of the app: @PANEL_BG@ in stylesheet.qss stands for PANEL_BG of this file."""
    constants = {name: value for name, value in globals().items() if name.isupper()}
    return re.sub(r"@(\w+)@", lambda name: str(constants[name[1]]), _STYLESHEET.read_text(encoding="utf-8"))
