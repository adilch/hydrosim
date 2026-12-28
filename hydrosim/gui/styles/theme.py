"""
HydroSim design system: all colours, fonts and sizes. Never write a colour or a font
name anywhere else. The style sheet takes its colours from here too, see stylesheet().
"""
from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtGui import QFont

from hydrosim.model import layout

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
TEXT_SECONDARY_ACTIVE = "#565E6C"   # the same on SURFACE_ACTIVE, on which that is too pale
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

# Behind the icon, on a card and in the details panel
ICON_BG = {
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
OK_DARK     = "#2F7D33"      # text on white, and behind the white text of Run
OK_DARK_HOVER   = "#286B2C"
OK_DARK_PRESSED = "#215A25"
ERR_RED     = "#E53935"
ERR_DARK    = "#B3261E"      # text on ERR_TINT
ERR_TINT    = "#FEF2F2"
ERR_TINT_HOVER = "#FBE0DF"
ERR_BORDER  = "#F0C6C5"
WARN_AMBER  = "#FB8C00"
WARN_DARK   = "#A35200"      # letters and signs in amber, for which WARN_AMBER is too pale
WARN_TINT   = "#FFF8E1"
WARN_BORDER = "#FFE082"
WARN_TEXT   = "#795500"      # on WARN_TINT

# ── Formulas ───────────────────────────────────────────────────────────────────
SYNTAX_ELEM = "#4CAF82"
SYNTAX_OP   = "#8A93A0"
SYNTAX_NUM  = "#7B68C8"
SYNTAX_FN   = "#00897B"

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
GRID_SPACING  = layout.GRID     # on which the cards lie, and Tidy up puts them
GRID_SPACING_FAR = 40    # below the zoom GRID_FAR_BELOW, where the dots would be too close
GRID_FAR_BELOW   = 0.7

# ── Fonts ──────────────────────────────────────────────────────────────────────
# The first one that there is. The others are for macOS and Linux
FONT_UI   = ["Segoe UI", "Helvetica Neue", "Noto Sans", "DejaVu Sans"]
FONT_MONO = ["Cascadia Mono", "Consolas", "Menlo", "Noto Sans Mono", "DejaVu Sans Mono"]

# ── Application frame ──────────────────────────────────────────────────────────
APP_MIN_WIDTH    = 1024
APP_MIN_HEIGHT   = 700

# ── Zone heights ───────────────────────────────────────────────────────────────
STATUSBAR_HEIGHT = 28
TABS_HEIGHT      = 32   # the names of the tabs, the logo and Run
TAB_ROW_HEIGHT   = 56   # the buttons of a tab

# ── Element cards ──────────────────────────────────────────────────────────────
CARD_HEIGHT        = layout.CARD_HEIGHT
CARD_WIDTHS        = (120, 140, 160, 180)   # the first in which the name and the second line have room
CARD_CORNER_R      = 8
CARD_BORDER_W      = 1
CARD_SELECTED_W    = 2
CARD_PADDING_H     = 7    # left of the tile, between it and the texts, and right of them
CARD_TILE          = 24   # the square with the icon
CARD_TILE_R        = 6
CARD_ICON          = 16
CARD_NAME_SIZE     = 13   # of the letters
CARD_NAME_Y        = 4
CARD_NAME_H        = 17
CARD_LINE_SIZE     = 11   # of the letters of the second line
CARD_LINE_Y        = 21
CARD_LINE_H        = 15
CARD_LINE_GAP      = 5    # between the second line and what stands beside it
CARD_BAR_W         = 30   # how full a store is
CARD_BAR_H         = 5
CARD_RESULTS_R     = 4    # the green dot of a chart with results
CARD_MARK_R        = 5    # the mark of an element with a problem
CARD_MARK_INSET    = 2    # how far its middle is from the top and from the right edge
CARD_MARK_RING_W   = 1.5  # around it, in the colour of the card
# The soft shadow: rounded rectangles on top of each other, each this much larger
# than the card on every side, in this colour with this opacity (of 255)
CARD_SHADOW        = "#000000"
CARD_SHADOW_LAYERS = {6: 2, 5: 1, 4: 1, 3: 2, 2: 3, 1: 4, 0: 4, -1: 3, -2: 2, -3: 2}
CARD_SHADOW_DROP   = 4    # how far the shadow lies below the card

# ── The dots at the sides of a card ────────────────────────────────────────────
PORT_DIAMETER     = 10
PORT_HOVER_D      = 14
PORT_RING_W       = 1.5   # of a dot on the left without a link
PORT_OPEN_OPACITY = 0.5   # of a dot on the right without a link

# ── Connections ────────────────────────────────────────────────────────────────
CONN_STROKE_W      = 2.2
CONN_STROKE_OPACITY = 0.92
CONN_HOVER_W       = 2.7
CONN_SELECTED_W    = 3.2
CONN_FADED_OPACITY = 0.25  # of a link that does not belong to a selected card
CONN_GAP           = 6     # between links side by side
CONN_GROUP_BEND    = 4     # how wide they bend, times the square root of the height between their ends
CONN_GROUP_LEAN    = 2     # how far aside they are in the bend, times how far aside they end
CONN_GROUP_LEAN_MOST = 0.7  # how far aside the outermost is in the bend at most, times how wide it bends
CONN_GROUP_ROOM    = 80    # between the dots sideways: nearer, they bend and lean less
# Unless the dots are far apart upright. The height from which that counts, times how far aside the
# outermost link ends, and the further height that gives them their full bend: so many times that, and more
CONN_GROUP_HEIGHT      = 3
CONN_GROUP_HEIGHT_FULL = (2, 30)
CONN_CLICK_REACH   = 4     # a click this far beside a link still selects it
ARROW_SIZE         = 10
CONN_ENDPOINT_R    = 3.5   # radius of the small filled circle drawn at the source end

# ── Message at the pointer ─────────────────────────────────────────────────────
POINTER_MESSAGE_W   = 360   # at most, a longer text wraps
POINTER_MESSAGE_GAP = 14    # below and beside the pointer

# ── The box that adds an element ───────────────────────────────────────────────
ADD_BOX_W    = 240
ADD_BOX_H    = 340  # at most, a longer list scrolls
ADD_BOX_ICON = 18   # in every PickBox, like the gap
ADD_BOX_GAP  = 6    # around the field and the list, and between them

# ── The search ─────────────────────────────────────────────────────────────────
SEARCH_W     = 480
SEARCH_ROWS  = 10   # at most, a longer list scrolls
SEARCH_ROW_H = 28
SEARCH_PAD   = 8    # at both ends of a row, and between its icon, its text and its note
SEARCH_TOP   = 6    # between the tabs and the box

# ── The page at the start ──────────────────────────────────────────────────────
START_W            = 968   # of what is on it, at most
START_NARROW       = 760   # below this width of the page, one column stands below the other
START_MARGIN       = 28    # around all of it
START_COLUMN_GAP   = 24
START_PART_GAP     = 20    # between two parts of a column
START_ROW_PAD_H    = 10    # between the edge of a row and what is in it
START_ROW_PAD_V    = 6
START_ROW_GAP      = 10    # between the icon, the texts and the keys
START_LEAST        = 48    # the least width of a text that is shortened
START_ICON         = 20
START_LOGO         = 44
START_TITLE_SIZE   = 24    # of the letters
START_HEADING_SIZE = 14
START_NAME_SIZE    = 13
START_LINE_SIZE    = 12    # below a name

# ── The panel at the right of the canvas ───────────────────────────────────────
DETAILS_W         = 280  # at first
DETAILS_W_MIN     = 260
DETAILS_W_MAX     = 420
DETAILS_MARGIN    = 14   # around what it shows
DETAILS_GAP       = 12   # between two parts of it
DETAILS_LABEL_GAP = 3    # between a value and its label
DETAILS_TILE      = 30   # the square with the icon of an element
DETAILS_TILE_R    = 7
DETAILS_ICON      = 18
DETAILS_LINK_H    = 22   # a row with a link, and its button
DETAILS_LINK_ICON = 14
DETAILS_LINK_GAP  = 6    # between two parts of the row
DETAILS_SIGN      = 16   # of an error or a warning
DETAILS_SIGN_GAP  = 8    # between it and its sentence
DETAILS_PROBLEM_GAP = 8  # between two problems
DETAILS_TEXT_ROWS = 4    # of the description of the model, at most. A longer one scrolls

# ── Zoom ───────────────────────────────────────────────────────────────────────
ZOOM_MIN         = 0.4
ZOOM_MAX         = 2.0
ZOOM_STEP        = 0.1
FIT_MARGIN       = 40    # around all cards, when they are fitted and where the view stops

# ── Forms drawn from the fields of an element ──────────────────────────────────
FORM_FIELD_GAP   = 10   # between two fields
FORM_LABEL_GAP   = 3    # between a value and its label or help
FORM_TABLE_ROW_H = 24
FORM_TABLE_ROWS  = 12   # a longer table scrolls
FORMULA_ROWS     = (2, 6)       # of the box of a formula, at least and at most. A longer one scrolls
FORMULA_WINDOW   = (640, 360)   # the window with the same box
BOX_W_MIN        = 80   # of a number, a choice or a table, however long what it shows is
TABLE_WINDOW_W      = 480   # the window of a table, at first
TABLE_WINDOW_W_WIDE = 640   # if it has formulas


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
