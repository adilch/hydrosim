"""
Whether colours, fonts and icons come from one place, whether texts can be read whole in
the look of the app, whether a box shows what can be done with it, and the results window.
"""
import re
import sys
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

import matplotlib
import pytest
from PyQt6.QtCore import QDir, QRect, QSize
from PyQt6.QtGui import QColor, QFontDatabase, QFontInfo, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QCheckBox, QComboBox, QDateEdit, QFileDialog, QLabel,
    QLineEdit, QMenuBar, QPlainTextEdit, QPushButton, QTabBar, QTableView, QTableWidget, QTextEdit, QToolButton, QWidget,
)

import hydrosim
from hydrosim.__main__ import apply_look
from hydrosim.gui import icons
from hydrosim.gui.details_panel import ElementValues
from hydrosim.gui.dialogs.formula_box import FormulaWindow
from hydrosim.gui.dialogs.formula_text import FormulaLine, FormulaWords
from hydrosim.gui.dialogs.sim_settings_dialog import SimulationSettingsDialog
from hydrosim.gui.dialogs.table_window import TableWindow
from hydrosim.gui.results.hydrograph_widget import ResultsDashboard
from hydrosim.gui.styles import theme
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import ELEMENT_TYPES, LookupTable, Reservoir, TimeSeries
from hydrosim.model.graph import ModelGraph
from tests.test_gui.conftest import click_command, edit, element, element_button, item, open_example, repaint
from tests.test_gui.test_undo import HAWKESBURY, results, run

GUI   = Path(hydrosim.__file__).parent / "gui"
ICONS = Path(hydrosim.__file__).parent / "resources" / "icons"
OLD_TEAL = "#00897b"

COMMANDS = """
    new open recent examples save save_as undo redo delete copy paste find about exit settings check run stop
    clear_results debug charts export_chart export_all fit zoom_in zoom_out zoom_100 log more
    error warning note no_problems""".split()


# ── Colours, fonts and icons ──────────────────────────────────────────────────

def lines_with(pattern: str) -> list[str]:
    """Where the code of the window, apart from the theme, has something like this."""
    return [f"{path.name}:{number}" for path in GUI.rglob("*.py") if path.name != "theme.py"
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(pattern, line)]


def test_colours_and_fonts_come_from_the_theme():
    assert lines_with(r"#[0-9A-Fa-f]{6}\b|QFont\(") == []
    assert lines_with(r"\b(white|black)\b[\";]|rgba?\(|QColor\(\d|font-family") == []
    sheet = (GUI / "styles" / "stylesheet.qss").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", sheet)
    assert "font-family" not in sheet
    start = Path(hydrosim.__file__).parent / "__main__.py"
    assert not re.search(r"#[0-9A-Fa-f]{6}\b", start.read_text(encoding="utf-8"))


def test_the_style_sheet_has_the_colours_of_the_theme(monkeypatch, tmp_path):
    assert not re.search(r"@\w+@", theme.stylesheet())
    assert theme.SEL_BLUE in theme.stylesheet()
    monkeypatch.setattr(theme, "_STYLESHEET", tmp_path / "wrong.qss")
    (tmp_path / "wrong.qss").write_text("QLabel { color: @TEXT_PRIMARY@; }")
    assert theme.stylesheet() == f"QLabel {{ color: {theme.TEXT_PRIMARY}; }}"
    (tmp_path / "wrong.qss").write_text("QLabel { color: @NO_SUCH_COLOUR@; }")
    with pytest.raises(KeyError):
        theme.stylesheet()


@pytest.fixture
def drawn(monkeypatch) -> list[bytes]:
    """The files that are drawn from now on, with none kept from before."""
    files, original = [], icons.QSvgRenderer

    def count(svg):
        files.append(bytes(svg))
        return original(svg)

    monkeypatch.setattr(icons, "QSvgRenderer", count)
    icons._drawn.cache_clear()
    return files


def test_an_icon_is_drawn_once(qapp, drawn):
    icons.pixmap("save", 20, "#112233")
    icons.pixmap("save", 20, "#112233")
    assert len(drawn) == 1
    for other in (("save", 16, "#112233"), ("save", 20, "#332211"), ("open", 20, "#112233")):
        icons.pixmap(*other)
        icons.pixmap(*other)
    assert len(drawn) == 4


def test_an_icon_is_drawn_again_for_a_screen_of_another_scale(qapp, drawn, monkeypatch):
    for scale in (1.0, 2.0, 1.0, 2.0):
        monkeypatch.setattr(qapp, "devicePixelRatio", lambda scale=scale: scale)
        pixmap = icons.pixmap("save", 20, "#112233")
        assert (pixmap.width(), pixmap.devicePixelRatio()) == (20 * scale, scale)
    assert len(drawn) == 2


def test_a_button_does_not_draw_its_icon_again(qtbot, drawn):
    button = QToolButton()
    qtbot.addWidget(button)
    button.setIcon(icons.icon("save"))
    button.grab()
    assert len(drawn) == 1
    button.grab()
    assert len(drawn) == 1


def test_the_canvas_does_not_draw_its_icons_again(window, drawn):
    open_example(window, HAWKESBURY)
    repaint(window)
    assert drawn
    drawn.clear()
    repaint(window)
    assert not drawn


def colours(pixmap: QPixmap) -> Counter[str]:
    """How often each colour is in it, apart from the edges of shapes, which are partly transparent."""
    image  = pixmap.toImage()
    pixels = (image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height()))
    return Counter(pixel.name() for pixel in pixels if pixel.alpha() == 255)


def colour_of(icon: QPixmap) -> str:
    """Where a shape is on top of its pale filling, Qt is off by one in a few pixels."""
    return colours(icon).most_common(1)[0][0]


def test_all_commands_have_an_icon():
    assert [name for name in COMMANDS if not (ICONS / f"{name}.svg").exists()] == []


@pytest.mark.parametrize("name", sorted(path.stem for path in ICONS.glob("*.svg")))
def test_every_icon_can_be_drawn(qapp, name):
    svg = (ICONS / f"{name}.svg").read_text(encoding="utf-8")
    assert 'width="20" height="20"' in svg and 'viewBox="0 0 20 20"' in svg
    assert set(re.findall(r'\b(?:fill|stroke|color)="([^"]*)"', svg)) <= {"none", "currentColor"}
    assert "currentColor" in svg and "style=" not in svg
    drawn = icons.pixmap(name, 40, "#112233")
    assert colour_of(drawn) == "#112233"
    # Nothing is cut off at an edge
    image, last = drawn.toImage(), drawn.width() - 1
    edge = {(x, y) for n in range(last + 1) for x, y in ((0, n), (last, n), (n, 0), (n, last))}
    assert not [place for place in edge if image.pixelColor(*place).alpha()]


@pytest.fixture
def no_signs_yet():
    icons.folder_of_signs.cache_clear()
    yield
    icons.folder_of_signs.cache_clear()


@pytest.mark.parametrize("trouble", ["no folder", "full disk"])
def test_the_app_starts_without_a_temporary_folder(look, no_signs_yet, qapp, qtbot, monkeypatch, tmp_path, trouble):
    def full(*_):
        raise OSError("No space left on device")

    if trouble == "no folder":
        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "missing"))
    else:
        monkeypatch.setattr(Path, "write_bytes", full)
    apply_look(qapp)
    # The signs are there, in black
    assert [Path(folder) for folder in QDir.searchPaths("icons")] == [ICONS]
    box = QCheckBox("Auto")
    qtbot.addWidget(box)
    box.setChecked(True)
    assert "#000000" in colours(box.grab())


def test_an_unknown_icon_is_an_error(qapp):
    with pytest.raises(FileNotFoundError):
        icons.pixmap("no_such_icon", 20, "#112233")


def test_an_icon_that_is_off_is_fainter(qapp):
    icon = icons.icon("save")
    assert colour_of(icon.pixmap(QSize(40, 40))) == theme.TEXT_PRIMARY.lower()
    assert colour_of(icon.pixmap(QSize(40, 40), QIcon.Mode.Disabled)) == theme.TEXT_FAINT.lower()
    assert colour_of(icons.icon("run", "#112233").pixmap(QSize(40, 40))) == "#112233"


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_an_icon_is_sharp_on_a_screen_of_any_scale(qapp, scale):
    """It has a pixel for each one of the screen, and none is made up from others."""
    pixmap = icons.icon("save").pixmap(QSize(20, 20), scale)
    assert pixmap.width() == round(20 * scale) and pixmap.devicePixelRatio() == scale
    pixmap.setDevicePixelRatio(1.0)
    assert pixmap.toImage() == icons.icon("save").pixmap(QSize(round(20 * scale), round(20 * scale)), 1.0).toImage()


WITH_TEXT = (QLabel, QAbstractButton, QLineEdit, QTextEdit, QComboBox, QAbstractSpinBox, QTableView,
             QTabBar, QMenuBar)


def font_sizes(parent: QWidget) -> dict[int, str]:
    """The heights of the letters in pixels, each with something that has them."""
    return {widget.font().pixelSize(): f"{type(widget).__name__} in {type(parent).__name__}"
            for widget in parent.findChildren(WITH_TEXT)}


def test_no_text_is_smaller_than_11_pixels(look, window, qtbot, monkeypatch):
    painted, original = [], theme.font

    def noted(pixels, *args, **kwargs):
        painted.append(pixels)
        return original(pixels, *args, **kwargs)

    monkeypatch.setattr(theme, "font", noted)
    open_example(window, HAWKESBURY)      # from here on, as a card keeps its fonts once it is drawn
    run(window, qtbot)
    repaint(window)
    assert painted and min(painted) >= 11
    for card in window._scene.element_items.values():       # what it is drawn with, whenever that was asked for
        texts = card._texts
        assert texts is not None and min(texts.name_font.pixelSize(), texts.line_font.pixelSize()) >= 11

    click_command(window, window._act_results)
    item(window, "RunoffRate").setSelected(True)
    assert window._details._values.isVisible()
    windows = [shown(qtbot, table_window(LookupTable)), shown(qtbot, formula_window(window, "RunoffRate"))]
    for parent in (window, *windows, window._result_mgr._dashboard):
        sizes = font_sizes(parent)
        assert min(sizes) >= 11, sizes[min(sizes)]

    # And what none of these shows
    texts = [path.read_text(encoding="utf-8") for path in (*GUI.rglob("*.py"), *GUI.rglob("*.qss"))]
    for size in re.findall(r"theme\.font\((\d+)|font-size: *([\d.]+)", "\n".join(texts)):
        assert float("".join(size)) >= 11


@pytest.fixture
def windows_fonts(look):
    """
    Segoe UI and Cascadia Mono or Consolas, which the offscreen platform does not find by itself,
    and another font, which is what it would take for any name that it does not know.
    """
    folder = Path("C:/Windows/Fonts")
    if sys.platform != "win32" or not (folder / "segoeui.ttf").exists():
        pytest.skip("Segoe UI comes with Windows")
    other = Path(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf")
    numbers = [QFontDatabase.addApplicationFont(str(path)) for path in (
        other, folder / "segoeui.ttf", folder / "CascadiaMono.ttf", folder / "consola.ttf")]
    yield
    for number in numbers:
        QFontDatabase.removeApplicationFont(number)


def test_the_text_is_segoe_ui(windows_fonts, window, qtbot):
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    click_command(window, window._act_results)
    item(window, "RunoffRate").setSelected(True)
    larger = shown(qtbot, formula_window(window, "RunoffRate"))
    for parent in (window, larger, shown(qtbot, table_window(LookupTable)), window._result_mgr._dashboard):
        others = {QFontInfo(widget.font()).family(): widget for widget in parent.findChildren(WITH_TEXT)}
        assert others.keys() == {"Segoe UI"}, others
    line = FormulaLine(FormulaWords(window._graph, element(window, "RunoffRate")))
    qtbot.addWidget(line)
    in_panel = window._details._values.form.formula_box()
    for box in (in_panel.findChild(QPlainTextEdit), larger.findChild(QPlainTextEdit), line):
        box.ensurePolished()
        assert QFontInfo(box.font()).family() in ("Cascadia Mono", "Consolas")


def test_formulas_are_violet(window, qtbot):
    violet = theme.CAT_EXPR.lower()
    assert violet == "#7650be"
    window.resize(3000, 900)    # with room for the button of an expression
    open_example(window, HAWKESBURY)
    window._canvas.zoom_reset()
    card = item(window, "RunoffRate")
    window._canvas.centerOn(card)
    place = window._canvas.mapFromScene(card.sceneBoundingRect()).boundingRect()
    on_card = colours(window._canvas.grab(place))
    link = next(shown for shown in window._scene.connection_items.values()
                if shown.connection.from_element_id == card.element.id)
    on_button = colours(element_button(window, "Expression").icon().pixmap(40, 40))
    assert link.pen().color().name() == violet
    card.setSelected(True)
    in_panel = colours(window._details.grab(QRect(0, 0, 64, 64)))

    assert violet in on_card and violet in on_button and violet in in_panel
    assert theme.ICON_BG["expression"].lower() == "#efeaf8" and "#efeaf8" in in_panel
    for shown_colours in (on_card, on_button, in_panel):
        assert OLD_TEAL not in shown_colours
    assert QColor(theme.SYNTAX_FN).name() == OLD_TEAL       # a function in a formula keeps its colour


# ── Whether it can be read ────────────────────────────────────────────────────


def cut_off(parent: QWidget, *texts: str) -> dict[str, tuple]:
    """
    The buttons and lists with these texts that are smaller than they need to be.
    Fails if there is none with one of the texts.
    """
    found = {}
    for widget in [*parent.findChildren(QPushButton), *parent.findChildren(QComboBox)]:
        text = widget.text() if isinstance(widget, QPushButton) else widget.currentText()
        if text in texts and widget.isVisible():
            found[text] = widget
    assert found.keys() == set(texts)
    return {text: (widget.size(), widget.sizeHint()) for text, widget in found.items()
            if widget.size().expandedTo(widget.sizeHint()) != widget.size()}


def shown(qtbot, widget: QWidget) -> QWidget:
    qtbot.addWidget(widget)
    widget.show()
    return widget


def table_window(kind) -> TableWindow:
    """The window for the table of a new element."""
    graph, of = ModelGraph(), kind("A")
    graph.add_element(of)
    return TableWindow(of, next(field for field in of.FIELDS if field.kind == "table"), graph)


def formula_window(window, name: str) -> FormulaWindow:
    return FormulaWindow(element(window, name), window._graph, None, typed=element(window, name).formula)


def test_run_in_the_bottom_line_can_be_read(look, window, qtbot):
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    edit(window, "RunoffCoeff", value=0.5)
    assert results(window) == "out of date"
    button = window._bottom_line._run
    assert button.isVisible() and button.size().expandedTo(button.sizeHint()) == button.size()
    assert window._bottom_line.rect().contains(button.geometry())


@pytest.mark.parametrize("made, texts", [
    (Reservoir, ["Add row", "Remove row", "Clear all", "Import CSV", "Preview"]),
    (TimeSeries, ["Add row", "Remove row", "Clear all", "Import CSV"]),
    (LookupTable, ["Add row", "Remove row", "Clear all", "Import CSV"]),
])
def test_buttons_in_the_window_of_a_table_can_be_read(look, qtbot, made, texts):
    assert not cut_off(shown(qtbot, table_window(made)), *texts)


def test_buttons_of_a_formula_can_be_read(look, window, qtbot):
    open_example(window, HAWKESBURY)
    item(window, "RunoffRate").setSelected(True)
    larger = shown(qtbot, formula_window(window, "RunoffRate"))
    for parent, texts in ((window._details._values, ["Test", "Larger"]), (larger, ["Test"])):
        buttons = {one.text(): one for one in parent.findChildren(QToolButton) if one.isVisible()}
        for text in texts:
            assert buttons[text].size().expandedTo(buttons[text].sizeHint()) == buttons[text].size(), text


def is_drawn_on(widget: QWidget, *place: int) -> bool:
    """Whether there is more than the background in this part (x, y, width, height)."""
    image = widget.grab(QRect(*place)).toImage()
    colours = {image.pixel(x, y) for x in range(image.width()) for y in range(image.height())}
    return len(colours) > 1


def without_a_sign(parent: QWidget) -> list[QWidget]:
    """The boxes that do not show what they are: with an arrow, two arrows or a tick."""
    missing = []
    for box in parent.findChildren((QComboBox, QAbstractSpinBox, QCheckBox)):
        if not box.isVisibleTo(parent) or not box.isEnabled():
            continue
        right, middle = box.width() - 16, box.height() // 2
        if isinstance(box, QCheckBox):
            box.setChecked(True)
            places = [(4, middle - 4, 9, 8)]
        elif isinstance(box, (QComboBox, QDateEdit)):
            places = [(right, middle - 6, 12, 12)]
        else:
            places = [(right, middle - 8, 12, 7), (right, middle + 2, 12, 7)]
        if not all(is_drawn_on(box, *place) for place in places):
            missing.append(box)
    return missing


@pytest.mark.parametrize("name", ["settings", *ELEMENT_TYPES])
def test_boxes_show_what_they_are(look, qtbot, tmp_path, monkeypatch, name):
    """From whatever folder the app is started."""
    monkeypatch.chdir(tmp_path)
    if name == "settings":
        dialog = SimulationSettingsDialog(SimulationSettings(0.0, 9.0, 1.0, "calendar", date(2020, 5, 5)))
        assert dialog.findChild(QDateEdit).isVisibleTo(dialog)
    else:
        graph, of = ModelGraph(), ELEMENT_TYPES[name]("A")
        graph.add_element(of)
        dialog = ElementValues(graph, of)
    assert not without_a_sign(shown(qtbot, dialog))


def test_the_corner_of_a_table_looks_like_its_headings(look, qtbot):
    """A table with row headings, such as the months, has a cell above them."""
    table = QTableWidget(2, 2)
    table.setHorizontalHeaderLabels(["Value", "Other"])
    table.setVerticalHeaderLabels(["January", "February"])
    qtbot.addWidget(table)
    table.show()
    image  = table.grab().toImage()
    corner = table.findChild(QAbstractButton).geometry()
    for y in (corner.center().y(), corner.bottom()):    # what is behind the text, and the line below
        colours = {image.pixelColor(x, y).name() for x in range(corner.left(), corner.right())}
        assert colours == {image.pixelColor(corner.right() + 4, y).name()}


def test_an_empty_check_box_has_no_tick(look, qtbot):
    box = QCheckBox("Repeats")
    qtbot.addWidget(box)
    assert not is_drawn_on(box, 4, box.height() // 2 - 4, 9, 8)


def test_the_results_window_can_be_read(look, window, qtbot):
    open_example(window, HAWKESBURY)
    run(window, qtbot)
    click_command(window, window._act_results)
    dashboard = window._result_mgr._dashboard
    assert not cut_off(dashboard, "Apply", "Reset", "Best (auto)", "L")
    assert not without_a_sign(dashboard)
    dashboard._current_tab()._btn_table.click()
    assert not cut_off(dashboard, "Copy")


def tab_text(window, name: str) -> str:
    dashboard = window._result_mgr._dashboard
    tabs = dashboard._tab_widget
    return tabs.tabText(tabs.indexOf(dashboard._tabs[element(window, name).id]))


def test_a_tab_shows_the_and_sign_of_a_title(window, qtbot, boxes, tmp_path, monkeypatch):
    """Qt takes a single & as the mark of a shortcut and leaves it out."""
    open_example(window, HAWKESBURY)
    chart = next(e for e in window._graph.elements.values() if "&" in getattr(e, "title", ""))
    run(window, qtbot)
    assert tab_text(window, chart.name) == chart.title.replace("&", "&&")

    edit(window, chart.name, title="Rain & flow")
    assert tab_text(window, chart.name) == "Rain && flow"

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    boxes.replies = [None]
    window._result_mgr._dashboard.export_all()
    assert (tmp_path / "Rain & flow.csv").exists()


def test_old_results_windows_do_not_stay_in_memory(window, qtbot):
    open_example(window, HAWKESBURY)
    for _ in range(3):
        run(window, qtbot)
        qtbot.waitUntil(lambda: len(window.findChildren(ResultsDashboard)) == 1)
    window._act_clear.trigger()
    qtbot.waitUntil(lambda: not window.findChildren(ResultsDashboard))
