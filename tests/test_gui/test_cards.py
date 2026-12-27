"""The cards on the canvas, their two dots, and the links that a drop of one on another makes."""
import random
import re

import pytest
from PyQt6.QtCore import QBuffer, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtSvg import QSvgGenerator
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QStyleOptionGraphicsItem

from hydrosim.gui import catalogue
from hydrosim.gui.canvas.connection_item import TempConnectionItem
from hydrosim.gui.canvas.element_item import ElementItem, card_size, second_line, shortened
from hydrosim.gui.dialogs.expression_dialog import ExpressionDialog
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.base import PortType
from hydrosim.model.elements import (
    ELEMENT_TYPES, Constant, Expression, Lag, Pool, Reservoir, Selector, Sum, TimeHistoryResult, TimeSeries,
    WaterStore,
)
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import words_of_a_programmer
from tests.test_gui.conftest import (
    LEFT, assert_in_step, choose_link, contrast, drag, draw_link, drop_on, edit, element, in_dialog, item,
    open_example, place, press, state,
)
from tests.test_gui.test_undo import HAWKESBURY, run, undo
from tests.test_model.test_examples import EXAMPLES

IN, OUT = PortType.INPUT, PortType.OUTPUT


def show(window, *elements):
    """Add these to the model, each to the right of the one before, and look at all of them."""
    for n, new in enumerate(elements):
        new.position = (240.0 * n, 0.0)
        editing.add(window._graph, new)
    window._after_edit()
    window._canvas.zoom_to_fit()


def drawn_texts(card):
    """The texts on a card as they are drawn, from the top."""
    buffer, picture = QBuffer(), QSvgGenerator()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    picture.setOutputDevice(buffer)
    painter = QPainter(picture)
    card.paint(painter, QStyleOptionGraphicsItem())
    painter.end()
    return [text.strip() for text in re.findall(r"<text[^>]*>([^<]*)</text>", bytes(buffer.data()).decode("utf-8"))]


def drawn(card, scale=4):
    """A card alone, enlarged, without its dots."""
    size  = card_size(card.element)
    image = QImage(int(size.width() * scale), int(size.height() * scale), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.scale(scale, scale)
    card.paint(painter, QStyleOptionGraphicsItem())
    painter.end()
    return image


def places_of(image, colour, scale=4):
    """The smallest rectangle around all that has this colour, in the measures of the card."""
    found = [(x, y) for x in range(image.width()) for y in range(image.height())
             if image.pixelColor(x, y).name() == colour.lower()]
    if not found:
        return None
    xs, ys = zip(*found)
    return QRectF(min(xs) / scale, min(ys) / scale,
                  (max(xs) - min(xs) + 1) / scale, (max(ys) - min(ys) + 1) / scale)


def bar_of(card):
    """Where the filled part of the bar of a store is, or None. The icon has the same colour."""
    beside_the_tile = drawn(card).copy(QRect(37 * 4, 22 * 4, 34 * 4, 14 * 4))      # and below the name
    return places_of(beside_the_tile, theme.CAT_STOCK)


def is_filled(dot):
    return dot.brush().color().name() == dot._cat_colour.name() and dot.brush().color().alpha() == 255


def message(window):
    """What is said at the pointer, or None."""
    shown = window._pointer_message
    return shown.text() if shown.isVisible() else None


def mouse_is_free(window, qtbot, name):
    """A click on this card selects it, and does not go on with anything."""
    assert window._scene.mouseGrabberItem() is None
    assert not any(isinstance(shown, TempConnectionItem) for shown in window._scene.items())
    window._scene.clearSelection()
    qtbot.mouseClick(window._canvas.viewport(), LEFT, pos=place(window, item(window, name), 60, 20))
    return window._scene.selectedItems() == [item(window, name)]


# ── The size of a card ────────────────────────────────────────────────────────

def test_the_sizes_are_those_of_the_design():
    assert theme.CARD_HEIGHT == 40 and theme.CARD_WIDTHS == (120, 140, 160, 180)


@pytest.mark.parametrize("scale", [1, 1.5])
def test_a_card_is_as_wide_as_its_name_needs(real_font, monkeypatch, scale):
    font = theme.font
    monkeypatch.setattr(theme, "font", lambda pixels, *args, **kinds: font(round(pixels * scale), *args, **kinds))
    names = ["PET", "Daily_Rainfall", "ShallowGroundwater", "L" + "o" * 58 + "g"]
    assert [len(name) for name in names] == [3, 14, 18, 60]
    cards = [ElementItem(Constant(name)) for name in names]
    sizes = [card_size(card.element) for card in cards]
    assert {size.height() for size in sizes} == {40}
    widths = [size.width() for size in sizes]
    assert widths == ([120, 140, 180, 180] if scale == 1 else [120, 180, 180, 180])

    long = cards[-1]
    name = drawn_texts(long)[0]
    assert name.endswith("…") and names[-1].startswith(name[:-1]) and len(name) > 5
    assert names[-1] in long.toolTip()
    assert drawn_texts(cards[0])[0] == "PET" and (drawn_texts(cards[1])[0] == names[1]) == (scale == 1)


def test_the_names_of_the_examples_are_not_shortened(real_font):
    for path in EXAMPLES:
        graph, _, _ = ModelSerialiser.load(path)
        cards = [ElementItem(one) for one in graph.elements.values()]
        assert [drawn_texts(card)[0] for card in cards] == [card.element.name for card in cards]
        if path.stem == HAWKESBURY:
            sizes = [card_size(card.element) for card in cards]
            assert sum(size.width() * size.height() for size in sizes) <= 65_350


def test_the_outline_does_not_depend_on_the_inputs(window):
    show(window, *(Constant(f"C{n}") for n in range(8)), Sum("Total"), TimeHistoryResult("Chart"))
    sizes = {name: card_size(element(window, name)) for name in ("Total", "Chart")}
    for name in sizes:
        for n in range(8):
            window._link(element(window, f"C{n}").id, "value", element(window, name).id,
                         ("in_" if name == "Total" else "series_") + str(n + 1))
    assert len(element(window, "Total").input_ports) == 9
    for name, size in sizes.items():
        assert card_size(element(window, name)) == size
        assert item(window, name)._card_rect().size() == size
    assert_in_step(window)


def test_a_card_is_as_wide_as_its_second_line_needs(real_font):
    """With the bar of a store. All that is needed can be read, and no wider card is taken."""
    path = next(path for path in EXAMPLES if "water_supply" in path.stem.lower())
    dam = ModelSerialiser.load(path)[0].get_element_by_name("Dam")
    for shown, line in ((dam, "starts at 2000 of 4000"),
                        (Reservoir("Dam", 50_000.0, max_volume=100_000.0, volume_units="ML"), "50,000 ML"),
                        (WaterStore("Lake", 1_500.0, 0.0, 3_000.0, "mm"), "1,500 mm")):
        card = ElementItem(shown)
        assert drawn_texts(card) == [shown.name, line]
        assert card_size(shown).width() > 120
        assert (bar_of(card) is not None) == (shown is not dam)
    assert card_size(Constant("C", 1.0, "mm")).width() == 120


def test_a_formula_does_not_widen_the_card(real_font):
    assert card_size(Expression("E", "Rain * 0.25 + Snow * 0.75 + Hail")).width() == 120
    assert card_size(Expression("E", "Rain", "thousand cubic metres")).width() > 120       # its units do


def test_the_width_of_a_chart_does_not_depend_on_its_series(window, qtbot, real_font):
    show(window, Constant("Rain"), TimeHistoryResult("Chart"))
    widths = [item(window, "Chart")._card_rect().width()]
    for n in range(1, 9):
        draw_link(window, qtbot, "Rain", "value", "Chart", f"series_{n}")
        widths.append(item(window, "Chart")._card_rect().width())
    assert widths == [120] * 9


def test_a_longer_second_line_widens_the_card(window, real_font):
    show(window, Constant("Rain", 1.0, "mm/day"), WaterStore("Lake", 1.0, units="mm"), TimeHistoryResult("Chart"))
    for source, output, target, name in (("Rain", "value", "Lake", "inflow"), ("Lake", "storage", "Chart", "series_1")):
        window._link(element(window, source).id, output, element(window, target).id, name)
    assert card_size(element(window, "Lake")).width() == 120
    edit(window, "Lake", lambda dialog: dialog._initial_spin.setValue(1_500_000))
    assert item(window, "Lake")._card_rect().width() > 120
    assert drawn_texts(item(window, "Lake")) == ["Lake", "1,500,000 mm"]
    assert_in_step(window)


# ── What stands on it ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("shown, text", [
    (Constant("C", 0.25, "-"), "0.25"),
    (Constant("C", 0.25, ""), "0.25"),
    (Constant("C", 1.2, "mm/day"), "1.2 mm/day"),
    (Constant("C", 50_000_000.0, "m3"), "50,000,000 m3"),
    (Constant("C", -3.0, "-"), "-3"),
    (TimeSeries("T", data=[[float(n), 1.0] for n in range(365)]), "365 rows"),
    (TimeSeries("T", data=[[0.0, 1.0]]), "1 row"),
    (WaterStore("S", 110.0, 0.0, 200.0, "mm"), "110 mm"),
    (WaterStore("S", 110.0, units="-"), "110"),
    (Reservoir("R", 50_000.0, max_volume=60_000.0, volume_units="ML"), "50,000 ML"),
    (Expression("E", "2 * 3", "mm/day"), "mm/day"),
    (Expression("E", "2 * 3"), "2 * 3"),
    (Expression("E", "2 * 3", ""), "2 * 3"),
    (Expression("E"), "Expression"),
    (Expression("E", " \n"), "Expression"),
    (TimeHistoryResult("H"), "No series"),
    (Lag("L", days=2.0), "2 days"),
    (Pool("P"), "starts at 0"),
], ids=lambda value: value if isinstance(value, str) else type(value).__name__)
def test_the_second_line(qapp, shown, text):
    assert second_line(shown) == text


def test_the_second_line_of_every_kind(qapp, monkeypatch):
    for entry in catalogue.ENTRIES:
        assert second_line(ELEMENT_TYPES[entry.type_name]("New"))
    monkeypatch.setattr(Lag, "summary", lambda lag: "")
    assert second_line(Lag("L")) == "Lag"


def test_a_chart_counts_its_series(window, qtbot, real_font):
    show(window, Constant("Rain"), TimeHistoryResult("Chart"))
    texts = [drawn_texts(item(window, "Chart"))]
    for n in range(1, 9):
        draw_link(window, qtbot, "Rain", "value", "Chart", f"series_{n}")
        texts.append(drawn_texts(item(window, "Chart")))
    assert texts == [["Chart", line] for line in (
        "No series", "1 series", *(f"{n} series" for n in range(2, 9)))]


def test_only_the_name_and_one_line_are_on_a_card(qapp, real_font):
    """No id, and no names of inputs and outputs."""
    for kind, made in ELEMENT_TYPES.items():
        card = ElementItem(made("New"))
        assert len(drawn_texts(card)) <= 2 and drawn_texts(card)[0] == "New", kind


@pytest.mark.parametrize("store, share", [
    (WaterStore("S", 50.0, 0.0, 200.0), 0.25),
    (WaterStore("S", 150.0, 100.0, 200.0), 0.5),
    (WaterStore("S", 300.0, 0.0, 200.0), 1),
    (WaterStore("S", 50.0, 100.0, 200.0), 0),
    (WaterStore("S", 50.0), 0),
    (WaterStore("S", 50.0, 50.0, 50.0), 0),
    (Reservoir("R", 75.0, 50.0, 100.0), 0.5),
    (Reservoir("R", 75.0), 0),
])
def test_the_bar_shows_how_full_a_store_is(qapp, store, share):
    filled = bar_of(ElementItem(store))
    assert (0 if filled is None else filled.width()) == pytest.approx(share * theme.CARD_BAR_W, abs=1)


def test_a_store_loses_its_bar_before_a_letter(real_font):
    def shown(units):
        card = ElementItem(WaterStore("Lake", 1_234_567_890.0, 0.0, 2_000_000_000.0, units))
        assert card_size(card.element).width() == 180
        return drawn_texts(card)[1], bar_of(card) is not None

    assert shown("m") == ("1,234,567,890 m", True)
    assert shown("ML in all") == ("1,234,567,890 ML in all", False)
    assert shown("cubic metres of water") == ("1,234,567,890 cubic…", False)


NUMBER = r"-?\d+(?:,\d+)*(?:\.\d+)?(?:e[+-]\d+)?"


def random_line(rng):
    def amount():
        value = rng.choice([1, -1]) * 10 ** rng.uniform(-8, 14)
        return f"{value:,.{rng.randint(1, 12)}g}"
    return rng.choice([
        "{0} ML", "starts at {0} of {1}", "on at {0}, off at {1}", "{0}", "{0} m3 per day", "{0}, 3 reservoirs",
    ]).format(amount(), amount())


def assert_no_number_is_cut(text, cut):
    """`cut` is all of `text`, or ends in "…" right after one of its pieces."""
    if cut == text:
        return
    assert cut.endswith("…")
    kept = cut[:-1]
    assert text.startswith(kept)
    assert not any(number.start() < len(kept) < number.end() for number in re.finditer(NUMBER, text)), (text, cut)


@pytest.mark.parametrize("seed", range(5))
def test_a_line_is_shortened_between_its_pieces(seed):
    """At a space. A formula can have none, and is also shortened within a word."""
    rng = random.Random(seed)
    for _ in range(200):
        text, room = random_line(rng), rng.randint(1, 40)
        cut = shortened(text, room, len)
        assert_no_number_is_cut(text, cut)
        assert (cut == text) == (len(text) <= room)
        assert len(cut) <= room
        assert cut in (text, "…") or re.match(r",? ", text[len(cut) - 1:]), (text, cut)

        formula = text.replace(" ", "*")
        cut = shortened(formula, room, len, in_words=True)
        assert_no_number_is_cut(formula, cut)
        assert (cut == formula) == (len(formula) <= room) and len(cut) <= room


@pytest.mark.parametrize("text, room, cut", [
    ("starts at 2000 of 4000", 22, "starts at 2000 of 4000"),
    ("starts at 2000 of 4000", 21, "starts at 2000 of…"),
    ("starts at 2000 of 4000", 14, "starts at…"),
    ("on at 5, off at 10", 9, "on at 5…"),
    ("50,000 ML", 6, "…"),
    ("1.5e+12 ML", 8, "1.5e+12…"),
    ("", 0, ""),
])
def test_where_a_line_is_shortened(text, room, cut):
    assert shortened(text, room, len) == cut


def test_no_number_is_cut_on_a_card(real_font):
    rng = random.Random(1)
    n_cut = 0
    for _ in range(300):
        units = rng.choice(["mm", "ML", "m3 per day", "thousand cubic metres", "-"])
        value = round(10 ** rng.uniform(0, 12), rng.randint(0, 3))
        store = rng.choice([
            WaterStore("S", value, 0.0, value * 2, units), Constant("C", -value, units), Pool("P", initial=value),
            Expression("E", f"Rain*{value}+Snow*{value}")])
        text, (_, painted) = second_line(store), drawn_texts(ElementItem(store))
        assert_no_number_is_cut(text, painted)
        n_cut += painted != text
    assert 0 < n_cut < 300


def test_the_tile_has_the_tint_of_its_kind(qapp):
    for kind, made in ELEMENT_TYPES.items():
        card = ElementItem(made("New"))
        assert places_of(drawn(card, 1), theme.DIALOG_ICON_BG[card.element.category.value], 1).width() >= 22, kind


def test_the_border_of_a_selected_card_is_blue(qapp):
    card = ElementItem(Constant("C"))
    assert drawn(card).pixelColor(240, 0).name() == theme.BORDER_SUBTLE.lower()
    card.setSelected(True)
    assert drawn(card).pixelColor(240, 0).name() == theme.SEL_BLUE.lower()


def test_the_texts_can_be_read():
    for colour in (theme.TEXT_PRIMARY, theme.TEXT_SECONDARY):
        assert contrast(colour, theme.PANEL_BG) >= 4.5
    assert min(theme.CARD_NAME_SIZE, theme.CARD_LINE_SIZE) >= 11


# ── Its tooltip ───────────────────────────────────────────────────────────────

def test_the_tooltip_of_a_card(window):
    show(window, WaterStore("Soil", 1.0, units="mm", description="Root zone"),
         Expression("Loss", "Soil * 0.1 + Soil.overflow", "mm/day"), TimeHistoryResult("Chart"))
    assert item(window, "Soil").toolTip().split("\n") == [
        "Soil", "Water Store", "Starts at 1 mm", "Root zone",
        "Inputs: inflow (mm/day), outflow (mm/day)",
        "Outputs: storage (mm), overflow (mm/day), deficit (mm/day)"]
    assert item(window, "Loss").toolTip().split("\n") == [
        "Loss", "Expression", "Formula: Soil * 0.1 + Soil.overflow",
        "Inputs: Soil, Soil.overflow", "Output: value (mm/day)"]
    assert item(window, "Chart").toolTip().split("\n") == [
        "Chart", "Time History", "No series", "Input: series_1"]


def test_the_tooltip_has_the_whole_second_line(qapp):
    for kind, made in ELEMENT_TYPES.items():
        if kind == "Expression":
            continue        # its units and its formula are there already
        shown = made("New")
        line = second_line(shown)
        second, third = ElementItem(shown).toolTip().split("\n")[1:3]
        if line == second:
            continue        # it is the kind
        assert third == (f"Starts at {line}" if kind in ("WaterStore", "Reservoir") else line), kind
    for shown in (Expression("E", "2 * 3", "mm/day"), Expression("E", "2 * 3")):
        assert second_line(shown) in ElementItem(shown).toolTip()
    lines = ElementItem(Reservoir("Dam", 1_234_567_890.0, volume_units="cubic metres of water")).toolTip().split("\n")
    assert lines[1:3] == ["Reservoir", "Starts at 1,234,567,890 cubic metres of water"]


def test_the_tooltip_says_the_kind_once(qapp, monkeypatch):
    monkeypatch.setattr(Lag, "summary", lambda lag: "")
    assert ElementItem(Lag("L")).toolTip().split("\n").count("Lag") == 1


def test_the_tooltip_of_a_chart_counts_its_series(window, qtbot):
    show(window, Constant("Rain"), TimeHistoryResult("Chart"))
    draw_link(window, qtbot, "Rain", "value", "Chart", "series_1")
    assert item(window, "Chart").toolTip().split("\n")[2] == "1 series"
    undo(window, qtbot)
    assert item(window, "Chart").toolTip().split("\n")[2] == "No series"


def test_the_tooltip_has_all_formulas(qapp):
    chosen = Selector("Pick", cases=[["Dam > 5", "1"], ["Rain > 2", "Creek"]], otherwise="0")
    assert "Formulas: Dam > 5; 1; Rain > 2; Creek; 0" in ElementItem(chosen).toolTip().split("\n")
    assert "Formula" not in ElementItem(Expression("E")).toolTip()


def test_the_tooltip_shows_signs_as_they_were_typed(qapp):
    """Qt could read "<b>" as an order to write in bold."""
    tip = ElementItem(Constant("C", description="<b>low</b> & wide")).toolTip()
    assert "<b>low</b> & wide" in tip.split("\n") and not Qt.mightBeRichText(tip)


def test_a_long_formula_does_not_make_a_huge_tooltip(qapp):
    tip = ElementItem(Expression("E", " + ".join(["Rain * 2"] * 200))).toolTip()
    lines = tip.split("\n")
    assert len(lines) < 15 and max(map(len, lines)) <= 90 and "…" in tip


def test_the_tooltips_are_in_plain_words(qapp):
    """The names of inputs and outputs are those that the user finds in the menus and the guide."""
    for made in ELEMENT_TYPES.values():
        card = ElementItem(made("New"))
        assert not words_of_a_programmer(re.sub(r"(put|puts): .*", "", card.toolTip()))
        if card.dot(OUT):
            assert not words_of_a_programmer(card.dot(OUT).toolTip())
            assert "onto another element" in card.dot(OUT).toolTip()
        if card.dot(IN):
            assert card.dot(IN).toolTip() == ""     # so that the one of the card is shown


def test_the_tooltip_of_a_link(window):
    open_example(window, HAWKESBURY)

    def tips():
        return {link.toolTip() for link in window._scene.connection_items.values()}

    assert "SoilMoisture.overflow → ShallowGroundwater.inflow" in tips()
    edit(window, "SoilMoisture", lambda dialog: dialog._name_field.setText("Soil"))
    assert "Soil.overflow → ShallowGroundwater.inflow" in tips()
    assert not any("SoilMoisture." in tip for tip in tips())


# ── The dots ──────────────────────────────────────────────────────────────────

def test_a_card_has_one_dot_on_each_side_at_most(qapp):
    for kind, made in ELEMENT_TYPES.items():
        card = ElementItem(made("New"))
        dots = [one for one in card.childItems()]
        assert dots == [one for one in (card.dot(IN), card.dot(OUT)) if one is not None], kind
        assert (card.dot(OUT) is None) == (kind == "TimeHistoryResult"), kind
        assert (card.dot(IN) is None) == (kind in (
            "Constant", "TimeSeries", "Schedule", "RandomValue", "RainGenerator", "LookupTable")
            and not card.element.input_ports), kind
    assert ElementItem(Constant("C")).dot(IN) is None
    assert ElementItem(Expression("E")).dot(IN) is not None


def test_dots_are_filled_when_a_link_uses_them(window, qtbot):
    show(window, Constant("Rain"), WaterStore("Lake"), TimeHistoryResult("Chart"))

    def filled():
        return [is_filled(dot) for name in ("Rain", "Lake", "Chart") for side in (IN, OUT)
                if (dot := item(window, name).dot(side)) is not None]

    assert filled() == [False] * 4
    draw_link(window, qtbot, "Rain", "value", "Lake", "outflow")
    assert filled() == [True, True, False, False]
    draw_link(window, qtbot, "Lake", "overflow", "Chart", "series_1")
    assert filled() == [True] * 4
    undo(window, qtbot)
    undo(window, qtbot)
    assert filled() == [False] * 4


def test_links_end_at_the_dots(window, qtbot):
    open_example(window, HAWKESBURY)
    window._canvas.zoom_to_fit()
    assert_in_step(window)
    drag(window, qtbot, item(window, "SoilMoisture"), 40)
    assert_in_step(window)
    edit(window, "SoilMoisture", lambda dialog: dialog._name_field.setText("S"))       # a narrower card
    assert_in_step(window)
    undo(window, qtbot)
    undo(window, qtbot)
    assert_in_step(window)


# ── A drop that makes a link ──────────────────────────────────────────────────

def test_a_drop_on_a_chart_links_it(window, qtbot):
    open_example(window, HAWKESBURY)
    editing.add(window._graph, TimeHistoryResult("New", position=(100.0, -200.0)))
    window._after_edit()
    window._canvas.zoom_to_fit()
    before = state(window)
    drop_on(window, qtbot, "Daily_Rainfall", "New")
    (link,) = window._graph.get_connections_to(element(window, "New").id)
    assert (link.from_element_id, link.to_port_name) == (element(window, "Daily_Rainfall").id, "series_1")
    assert message(window) is None
    assert_in_step(window)
    assert mouse_is_free(window, qtbot, "New")
    undo(window, qtbot)
    assert state(window) == before
    assert_in_step(window)


@pytest.mark.parametrize("x, y", [(2, 2), (118, 38), (0, 20), (-4, 20), (123, 20)])
def test_a_drop_anywhere_on_a_card_counts(window, qtbot, real_font, x, y):
    """In its corners, and on its dots, which are half outside."""
    show(window, Constant("Rain"), total := ELEMENT_TYPES["RunningTotal"]("Sum"))
    assert card_size(total).width() == 120
    window._canvas.zoom_reset()
    viewport = window._canvas.viewport()
    end = place(window, item(window, "Sum"), x, y)
    with choose_link("value → rate"):
        qtbot.mousePress(viewport, LEFT, pos=place(window, item(window, "Rain").dot(OUT), 0, 0))
        qtbot.mouseMove(viewport, end)
        qtbot.mouseRelease(viewport, LEFT, pos=end)
    assert len(window._graph.connections) == 1


def test_a_menu_asks_which_link_is_meant(window, qtbot):
    show(window, Constant("Rain"), WaterStore("Lake"))
    before = state(window)
    with choose_link(None) as labels:
        drop_on(window, qtbot, "Rain", "Lake")
    assert labels == ["value → inflow", "value → outflow"]
    assert state(window) == before
    undo(window, qtbot)     # of the elements, as the menu left no step
    assert window._graph.element_count == 0
    window._act_redo.trigger()
    assert mouse_is_free(window, qtbot, "Lake")

    with choose_link("value → outflow"):
        drop_on(window, qtbot, "Rain", "Lake")
    (link,) = window._graph.connections.values()
    assert link.to_port_name == "outflow"
    assert_in_step(window)
    assert mouse_is_free(window, qtbot, "Lake")
    undo(window, qtbot)
    assert state(window) == before


def test_the_menu_opens_at_the_pointer(window, qtbot, monkeypatch):
    show(window, Constant("Rain"), WaterStore("Lake"))
    places = []
    monkeypatch.setattr(QMenu, "exec", lambda menu, place: places.append(place))
    drop_on(window, qtbot, "Rain", "Lake")
    size = card_size(element(window, "Lake"))
    middle = place(window, item(window, "Lake"), size.width() / 2, size.height() / 2)
    assert places == [window._canvas.viewport().mapToGlobal(middle)]
    assert not window._graph.connections


# ── The helper that other tests draw links with ───────────────────────────────

def test_draw_link_fails_if_it_makes_another_link(window, qtbot):
    show(window, Constant("Rain"), WaterStore("Lake"), TimeHistoryResult("Chart"), Expression("Loss", "Rain * 2"))
    with pytest.raises(AssertionError, match="series_2"):
        draw_link(window, qtbot, "Rain", "value", "Chart", "series_2")      # there is only series_1 yet
    draw_link(window, qtbot, "Rain", "value", "Lake", "inflow")
    with pytest.raises(AssertionError, match="Lake.inflow"):
        draw_link(window, qtbot, "Rain", "value", "Lake", "inflow")         # only outflow is left


def test_draw_link_fails_if_the_drop_is_refused(window, qtbot):
    show(window, Constant("Rain"), Constant("Snow"), WaterStore("Lake"))
    with pytest.raises(AssertionError, match="Snow.value"):
        draw_link(window, qtbot, "Rain", "value", "Snow", "value")
    for name in ("inflow", "outflow"):
        draw_link(window, qtbot, "Rain", "value", "Lake", name)
    with pytest.raises(AssertionError, match="Lake.inflow"):
        draw_link(window, qtbot, "Rain", "value", "Lake", "inflow")         # it was there before


def test_draw_link_to_an_input_that_a_formula_names(window, qtbot):
    show(window, Constant("Rain"), Expression("Loss", "Rain * 2"))
    (link,) = window._graph.connections
    editing.delete(window._graph, [], [link])
    window._after_edit()
    draw_link(window, qtbot, "Rain", "value", "Loss", "Rain")


# ── A drop that makes none ────────────────────────────────────────────────────

def test_the_reason_is_told_at_the_pointer(window, qtbot, real_font):
    show(window, Constant("Rain"), WaterStore("Lake"))
    for name in ("inflow", "outflow"):
        draw_link(window, qtbot, "Rain", "value", "Lake", name)
    before = state(window)
    drop_on(window, qtbot, "Rain", "Lake")
    assert message(window) == "Every input of 'Lake' has a link already."
    assert state(window) == before and not window._act_redo.isEnabled()
    shown = window._pointer_message
    pointer = place(window, item(window, "Lake"), card_size(element(window, "Lake")).width() / 2, 20)
    beside = shown.mapTo(window, QPoint()) - window._canvas.viewport().mapTo(window, pointer)
    assert 0 < beside.x() <= 20 and 0 < beside.y() <= 20
    assert_in_step(window)
    assert mouse_is_free(window, qtbot, "Lake")


@pytest.fixture
def told(window, qtbot):
    """A window that has just said why there is no link."""
    show(window, Constant("Rain"), Constant("Snow"))
    drop_on(window, qtbot, "Rain", "Snow")
    assert message(window) == "'Snow' takes no input."
    return window


def test_the_message_goes_by_itself(told):
    clock = told._pointer_message._clock
    assert clock.isActive() and clock.isSingleShot() and clock.interval() == 4000
    clock.timeout.emit()
    assert message(told) is None


@pytest.mark.parametrize("act", [
    lambda window: QTest.mouseClick(window._canvas.viewport(), LEFT, pos=QPoint(5, 5)),
    lambda window: QTest.mouseClick(window._bottom_line, Qt.MouseButton.RightButton),
    lambda window: QTest.keyClick(window._canvas, Qt.Key.Key_A),
    lambda window: QTest.keyClick(window._canvas, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier),
    lambda window: window._after_edit(),
    lambda window: window._on_undo(),
    lambda window: window._on_new(),
], ids=["click", "click elsewhere", "key", "shortcut", "edit", "undo", "new model"])
def test_the_message_goes_with_the_next_thing_done(told, boxes, act):
    boxes.replies = [QMessageBox.StandardButton.Discard]
    act(told)
    assert message(told) is None and not told._pointer_message._clock.isActive()


def test_the_message_stays_while_the_mouse_moves(told, qtbot):
    qtbot.mouseMove(told._canvas.viewport(), QPoint(30, 30))
    assert message(told) is not None


@pytest.mark.parametrize("corner", ["bottomRight", "topRight", "bottomLeft"])
def test_a_long_message_stays_in_the_window(look, window, corner):
    at = getattr(window.rect(), corner)()
    shown = window._pointer_message
    text = "'A' cannot be linked to 'B', because " + "'A' is itself calculated from 'B'. " * 5
    shown.show_at(window.mapToGlobal(at), text)
    assert window.rect().contains(shown.geometry())
    assert shown.width() <= theme.POINTER_MESSAGE_W and shown.height() >= shown.heightForWidth(shown.width())
    assert not shown.geometry().contains(at)


def test_the_message_looks_like_a_tooltip(look, window):
    shown = window._pointer_message
    shown.show_at(window.mapToGlobal(QPoint(300, 300)), "No.")
    drawn = window.grab(shown.geometry()).toImage()
    assert drawn.pixelColor(drawn.width() // 2, 2).name() == theme.TOOLTIP_BG.lower()


@pytest.mark.parametrize("where", ["empty canvas", "beside a card", "the source", "outside", "the list of problems"])
def test_a_drop_elsewhere_does_nothing(window, qtbot, where):
    show(window, Constant("Rain"), TimeHistoryResult("Chart"))
    window._canvas.zoom_reset()
    window._canvas.centerOn(item(window, "Rain"))
    before, viewport = state(window), window._canvas.viewport()
    if where == "empty canvas":
        end = place(window, item(window, "Chart"), 60, 150)
    elif where == "beside a card":      # where its shadow is
        end = place(window, item(window, "Chart"), 60, 47)
    elif where == "the source":
        end = place(window, item(window, "Rain"), 60, 20)
    else:
        end = QPoint(viewport.width() // 2, -20) if where == "outside" else QPoint(20, viewport.height() - 20)
        if where == "the list of problems":
            window._on_problems_clicked()
            end = viewport.mapFromGlobal(window._problem_list.mapToGlobal(window._problem_list.rect().center()))
        spot = window._canvas.mapToScene(end) - QPointF(60, 20)
        element(window, "Chart").position = (spot.x(), spot.y())
        window._after_edit()
        before = state(window)
        window._canvas.centerOn(item(window, "Rain"))
        assert item(window, "Chart") in window._scene.items(window._canvas.mapToScene(end))
    qtbot.mousePress(viewport, LEFT, pos=place(window, item(window, "Rain").dot(OUT), 0, 0))
    qtbot.mouseMove(viewport, end)
    qtbot.mouseRelease(viewport, LEFT, pos=end)
    assert state(window) == before and message(window) is None
    assert mouse_is_free(window, qtbot, "Rain")


@pytest.mark.parametrize("how", ["Escape", "Ctrl+Z"])
def test_a_key_ends_the_drag(window, qtbot, how):
    show(window, Constant("Rain"), TimeHistoryResult("Chart"))
    drag(window, qtbot, item(window, "Chart"), 30)
    viewport, end = window._canvas.viewport(), place(window, item(window, "Chart"), 60, 20)
    qtbot.mousePress(viewport, LEFT, pos=place(window, item(window, "Rain").dot(OUT), 0, 0))
    qtbot.mouseMove(viewport, end)
    if how == "Escape":
        press(window, qtbot, Qt.Key.Key_Escape)
    else:
        undo(window, qtbot)
    assert window._scene.mouseGrabberItem() is None
    qtbot.mouseRelease(viewport, LEFT, pos=end)
    assert not window._graph.connections and message(window) is None
    assert window._act_redo.isEnabled() == (how == "Ctrl+Z")
    assert mouse_is_free(window, qtbot, "Chart")
    assert_in_step(window)


def test_the_dots_keep_their_colours_during_a_drag(window, qtbot):
    show(window, Constant("Rain"), WaterStore("Lake"), TimeHistoryResult("Chart"))
    looks = lambda: [(dot.pen(), dot.brush()) for name in ("Lake", "Chart")     # noqa: E731
                     for dot in item(window, name).childItems()]
    before, viewport = looks(), window._canvas.viewport()
    qtbot.mousePress(viewport, LEFT, pos=place(window, item(window, "Rain").dot(OUT), 0, 0))
    qtbot.mouseMove(viewport, QPoint(40, 40))
    assert looks() == before
    window._scene.end_drag()


# ── A drop on a formula ───────────────────────────────────────────────────────

@pytest.mark.parametrize("formula, ok, after", [("", True, "Rain"), ("2 *", True, "2 * Rain"), ("", False, "Rain")])
def test_a_drop_on_a_formula_that_does_not_use_the_element(window, qtbot, formula, ok, after):
    show(window, Constant("Rain"), Expression("Loss", formula))
    before, texts = state(window), []

    def act(dialog):
        assert isinstance(dialog, ExpressionDialog)
        texts.append(dialog._formula_edit.toPlainText())
        assert dialog._ok_btn.isEnabled()
        (dialog._ok_btn.click if ok else dialog.reject)()

    in_dialog(lambda: drop_on(window, qtbot, "Rain", "Loss"), act)
    assert texts == [after]
    if ok:
        assert element(window, "Loss").formula == after
        (link,) = window._graph.connections.values()
        assert (link.from_port_name, link.to_port_name) == ("value", "Rain")
    assert (state(window) == before) == (not ok)
    assert_in_step(window)
    assert mouse_is_free(window, qtbot, "Loss")
    if ok:
        undo(window, qtbot)
        assert state(window) == before


def test_the_menu_for_a_formula(window, qtbot):
    show(window, WaterStore("Lake"), Expression("Loss", "3 +"))
    texts = []

    def act(dialog):
        texts.append(dialog._formula_edit.toPlainText())
        dialog._ok_btn.click()

    def drop():
        with choose_link("overflow → formula") as labels:
            drop_on(window, qtbot, "Lake", "Loss")
        texts.extend(labels)

    in_dialog(drop, act)
    assert texts == ["3 + Lake.overflow", "storage → formula", "overflow → formula", "deficit → formula"]
    assert [link.from_port_name for link in window._graph.connections.values()] == ["overflow"]


def test_a_formula_that_uses_the_element_is_linked_at_once(window, qtbot):
    show(window, Constant("Rain"), Expression("Loss", "Rain * 2"))
    (link,) = window._graph.connections
    editing.delete(window._graph, [], [link])
    window._after_edit()
    drop_on(window, qtbot, "Rain", "Loss")
    assert len(window._graph.connections) == 1 and message(window) is None
    assert_in_step(window)


# ── Every kind on every kind ──────────────────────────────────────────────────

def test_a_drop_of_every_kind_on_every_kind(window, qtbot):
    """It gives a link, a menu, a dialog or a reason."""
    for n, (kind, made) in enumerate(ELEMENT_TYPES.items()):
        editing.add(window._graph, made(f"The_{kind}", position=(220.0 * (n % 5), 90.0 * (n // 5))))
    window._after_edit()
    window._canvas.zoom_to_fit()
    before, opened = state(window), []

    def close_what_opens():
        shown = QApplication.activePopupWidget() or QApplication.activeModalWidget()
        if isinstance(shown, QMenu):
            opened.append("menu")
            QTest.keyClick(shown, Qt.Key.Key_Escape)
        elif isinstance(shown, QDialog):
            opened.append("dialog")
            shown.reject()

    timer = QTimer()
    timer.timeout.connect(close_what_opens)
    timer.start(0)
    outcomes = {}
    for source in ELEMENT_TYPES:
        if source == "TimeHistoryResult":       # it has no dot to drag from
            continue
        for target in ELEMENT_TYPES:
            opened.clear()
            drop_on(window, qtbot, f"The_{source}", f"The_{target}")
            given = list(opened)
            if message(window):
                assert message(window).endswith(".")
                given.append("reason")
            if state(window) != before:
                given.append("link")
                window._on_undo()
                assert state(window) == before
            assert len(given) == (source != target), (source, target, given)
            window._pointer_message.vanish()
            outcomes[source, target] = given
    timer.stop()
    assert {one for given in outcomes.values() for one in given} == {"menu", "dialog", "reason", "link"}
    assert_in_step(window)


# ── Results ───────────────────────────────────────────────────────────────────

def test_a_chart_with_results_has_a_green_dot(window, qtbot, real_font):
    show(window, Constant("Rain"), TimeHistoryResult("A_chart_with_a_long_name_that_is_cut"))
    chart = "A_chart_with_a_long_name_that_is_cut"
    draw_link(window, qtbot, "Rain", "value", chart, "series_1")
    assert places_of(drawn(item(window, chart)), theme.OK_GREEN) is None
    run(window, qtbot)
    green, card = places_of(drawn(item(window, chart)), theme.OK_GREEN), item(window, chart)._card_rect()
    assert green.width() == pytest.approx(2 * theme.CARD_RESULTS_R, abs=1)
    assert green.top() > theme.CARD_NAME_Y + theme.CARD_NAME_H
    assert green.left() > card.width() - 20
    assert card.adjusted(0, 0, -3, -3).contains(green)
    assert places_of(drawn(item(window, "Rain")), theme.OK_GREEN) is None
    window._act_clear.trigger()
    assert places_of(drawn(item(window, chart)), theme.OK_GREEN) is None
