"""
Whether each command says what it does and why it is off, and whether the row of tabs shows all
of them at any width, for the mouse, the keyboard and a screen reader.
"""
from contextlib import contextmanager
from pathlib import Path

import matplotlib
import pytest
from PyQt6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PyQt6.QtGui import QAction, QFontDatabase, QHelpEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QLabel, QLineEdit, QMenu, QStyle, QTabBar, QToolButton, QToolTip, QVBoxLayout, QWidget,
)

from hydrosim.gui import catalogue, icons
from hydrosim.gui.commands import Command
from hydrosim.gui.ribbon import Group, Ribbon
from hydrosim.gui.styles import theme
from tests.test_gui.conftest import contrast, in_window, move_mouse_to, text_contrast
from tests.test_gui.test_look import colour_of, colours

LEFT = Qt.MouseButton.LeftButton

# The tabs that the main window has, apart from Build: word, icon and shortcuts of each command
TABS = {
    "Home": (
        (("New", "new", "Ctrl+N"), ("Open", "open", "Ctrl+O"), ("Recent", "recent"),
         ("Examples", "examples"), ("Save", "save", "Ctrl+S"), ("Save as", "save_as", "Ctrl+Shift+S")),
        (("Undo", "undo", "Ctrl+Z"), ("Redo", "redo", "Ctrl+Y", "Ctrl+Shift+Z"), ("Delete", "delete"),
         ("Copy", "copy", "Ctrl+C"), ("Paste", "paste", "Ctrl+V")),
        (("About", "about"), ("Exit", "exit", "Ctrl+Q")),
    ),
    "Run": (
        (("Settings", "settings", "Ctrl+T"),),
        (("Run", "run", "F5"), ("Stop", "stop", "Escape"), ("Clear results", "clear_results")),
        (("Debug", "debug", "Ctrl+D"),),
    ),
    "Results": (
        (("Charts", "charts"), ("Export chart", "export_chart"), ("Export all", "export_all")),
    ),
    "View": (
        (("Fit", "fit", "Ctrl+Shift+F"), ("Zoom in", "zoom_in", "Ctrl+="), ("Zoom out", "zoom_out", "Ctrl+-"),
         ("100 %", "zoom_100", "Ctrl+0")),
        (("Log", "log", "Ctrl+L"),),
    ),
}
IN_A_MENU = {
    "Recent":   ("Dam.hydrosim", "Valley.hydrosim"),
    "Examples": ("Simple", "Hawkesbury", "Blue Mountains"),
    "Debug":    ("Every step", "Every 5 %", "Every 10 %", "Every 25 %"),
}
ELEMENTS = {group: [entry.label for entry in catalogue.ENTRIES if entry.group == group]
            for group in catalogue.GROUPS}
AFTER_THEM = ("Tidy up", "tidy")        # the only command of Build, in a group of its own
ORDER = ["Home", "Build", "Run", "Results", "View"]


class Element(QToolButton):
    """Stands in for the button of an element: a widget of its own, with `action` for a menu."""

    def __init__(self, entry: catalogue.Entry):
        super().__init__()
        self.action = QAction(icons.icon(entry.icon), entry.label, self)
        self.setText(entry.label)
        self.setIcon(self.action.icon())
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setFont(theme.font(11))
        self.clicked.connect(self.action.trigger)


class Bench(QWidget):
    """A window with the tabs of the main window and a box to type in, which notes each command that runs."""

    def __init__(self):
        super().__init__()
        self.ran: list[str] = []
        self.commands: dict[str, Command] = {}
        self.elements: dict[str, Element] = {}
        self._menus: list[QMenu] = []
        tabs = {name: [Group("", tuple(self._command(*about) for about in group)) for group in groups]
                for name, groups in TABS.items()}
        tabs["Build"] = [
            Group(name, tuple(self._element(entry) for entry in catalogue.ENTRIES if entry.group == name),
                  next(entry.icon for entry in catalogue.ENTRIES if entry.group == name),
                  theme.CAT_STOCK if name == catalogue.STORES else theme.TEXT_PRIMARY)
            for name in catalogue.GROUPS] + [Group("Arrange", (self._command(*AFTER_THEM),))]
        always = [self.commands[name] for name in ("Save", "Undo", "Redo")]
        self.ribbon = Ribbon({name: tabs[name] for name in ORDER}, always,
                             self.commands["Run"], self.commands["Stop"])
        self.field = QLineEdit()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.ribbon)
        layout.addWidget(self.field)
        layout.addStretch()

    def _command(self, word: str, icon: str, *shortcuts: str) -> Command:
        command = Command(self, word, icon, f"All about {word}", shortcuts, "Del" if word == "Delete" else "")
        self._noted(command)
        self.commands[word] = command
        if word in IN_A_MENU:
            menu = QMenu(self)
            for name in IN_A_MENU[word]:
                self._noted(menu.addAction(name))
            command.setCheckable(word == "Debug")
            command.setMenu(menu)
            self._menus.append(menu)
        return command

    def _element(self, entry: catalogue.Entry) -> Element:
        element = self.elements[entry.label] = Element(entry)
        self._noted(element.action)
        return element

    def _noted(self, action: QAction) -> None:
        action.triggered.connect(lambda: self.ran.append(action.text()))

    # What is to be seen

    @property
    def tabs(self) -> QTabBar:
        return self.ribbon.findChild(QTabBar)

    def row(self) -> list[QToolButton]:
        """The buttons below the tabs, from left to right."""
        return self._buttons(lambda top: top >= 32)

    def words(self) -> list[str]:
        return [button.text() for button in self.row()]

    def button(self, word: str) -> QToolButton:
        return next(button for button in self.row() if button.text() == word)

    def always(self) -> list[QToolButton]:
        """The buttons beside the tabs. The last is Run or Stop."""
        return self._buttons(lambda top: top < 32)

    def _buttons(self, at) -> list[QToolButton]:
        shown = {button: button.mapTo(self.ribbon, QPoint()) for button in self.ribbon.findChildren(QToolButton)
                 if button.isVisible() and button.window() is self}
        return sorted((button for button, place in shown.items() if at(place.y())), key=lambda b: shown[b].x())

    def click_tab(self, name: str, double: bool = False) -> None:
        number = next(n for n in range(self.tabs.count()) if self.tabs.tabText(n) == name)
        click(self.tabs, self.tabs.tabRect(number).center(), double)


@pytest.fixture
def bench(qtbot) -> Bench:
    made = Bench()
    qtbot.addWidget(made)
    made.resize(1440, 300)
    with qtbot.waitActive(made):
        made.show()
        made.activateWindow()
    return made


def click(widget: QWidget, place: QPoint | None = None, double: bool = False) -> None:
    """As a mouse does it: the window gets two clicks for a double click, and Qt finds out what they are."""
    window, point = in_window(widget, place)
    (QTest.mouseDClick if double else QTest.mouseClick)(window, LEFT, pos=point)


def tooltip(widget: QWidget) -> str:
    """What stands beside the mouse when it rests on the widget."""
    middle = widget.rect().center()
    QToolTip.hideText()
    QApplication.sendEvent(widget, QHelpEvent(QEvent.Type.ToolTip, middle, widget.mapToGlobal(middle)))
    return QToolTip.text()


def menu_opened_by(act, qtbot) -> QMenu:
    """The menu that is open after act(), which waits until the menu is closed again."""
    menus = []

    def close():
        menus.append(QApplication.activePopupWidget())
        if menus[-1] is not None:
            menus[-1].close()

    QTimer.singleShot(30, close)
    act()
    qtbot.waitUntil(lambda: bool(menus))
    assert isinstance(menus[0], QMenu)
    return menus[0]


# ── Commands ──────────────────────────────────────────────────────────────────

def test_the_tooltip_of_a_command(qapp):
    redo = Command(None, "Redo", "redo", "Do again what you took back", ("Ctrl+Y", "Ctrl+Shift+Z"))
    assert redo.toolTip() == "Redo (Ctrl+Y)\nDo again what you took back"
    assert [key.toString() for key in redo.shortcuts()] == ["Ctrl+Y", "Ctrl+Shift+Z"]
    assert redo.text() == "Redo" and not redo.icon().isNull()

    delete = Command(None, "Delete", "delete", "Remove what is selected", key="Del")
    assert delete.toolTip() == "Delete (Del)\nRemove what is selected"
    assert delete.shortcuts() == []

    assert Command(None, "About", "about", "Version and licence").toolTip() == "About\nVersion and licence"


def test_a_command_that_is_off_says_why(qapp):
    undo = Command(None, "Undo", "undo", "Take back the last change", ("Ctrl+Z",))
    assert undo.isEnabled()
    undo.set_available(False, "There is nothing to undo")
    assert not undo.isEnabled()
    assert undo.toolTip() == "Undo (Ctrl+Z)\nThere is nothing to undo"
    undo.set_available(True, "There is nothing to undo")
    assert undo.isEnabled()
    assert undo.toolTip() == "Undo (Ctrl+Z)\nTake back the last change"
    undo.set_available(False)       # nothing is known, so the tip is better than an empty line
    assert undo.toolTip() == "Undo (Ctrl+Z)\nTake back the last change"


# ── What the ribbon shows ─────────────────────────────────────────────────────

def test_the_heights(look, bench):
    assert bench.ribbon.height() == 32 + 56
    assert bench.tabs.height() == 32 and bench.tabs.mapTo(bench.ribbon, QPoint()).y() == 0
    for button in bench.row():
        place = QRect(button.mapTo(bench.ribbon, QPoint()), button.size())
        assert QRect(0, 32, 1440, 56).contains(place)
        assert button.iconSize().height() == 20 and button.font().pixelSize() == 11


def test_the_tabs_and_their_words(look, bench):
    assert [bench.tabs.tabText(n) for n in range(bench.tabs.count())] == ORDER
    assert bench.ribbon.current == "Home"
    for name, groups in TABS.items():
        bench.ribbon.show_tab(name)
        assert bench.ribbon.current == name
        assert bench.words() == [about[0] for group in groups for about in group]
    with pytest.raises(ValueError):
        bench.ribbon.show_tab("Data")
    assert bench.ribbon.current == "View"


def test_the_logo_is_at_the_left(look, bench):
    logo = bench.ribbon.findChild(QLabel)
    assert logo.mapTo(bench.ribbon, QPoint()).x() < bench.tabs.mapTo(bench.ribbon, QPoint()).x()
    assert theme.SEL_BLUE.lower() in colours(logo.grab())


def test_a_click_runs_a_command_once(look, bench):
    bench.resize(2760, 300)     # all of Build, with the wide letters of the tests
    for name in ORDER:
        bench.ribbon.show_tab(name)
        for button in bench.row():
            if button.text() in ("Recent", "Examples"):
                continue
            bench.ran.clear()
            click(button)
            assert bench.ran == [button.text()]
    bench.ran.clear()
    for button in bench.always():
        click(button)
    assert bench.ran == ["Save", "Undo", "Redo", "Run"]


def test_a_click_on_a_tab_shows_it(look, bench):
    bench.click_tab("View")
    assert bench.ribbon.current == "View"
    assert bench.words()[0] == "Fit"


@pytest.fixture
def bold_font(real_font):
    """The same letters in bold, which are wider."""
    number = QFontDatabase.addApplicationFont(
        str(Path(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans-Bold.ttf")))
    yield
    QFontDatabase.removeApplicationFont(number)


def test_the_names_of_the_tabs_do_not_move(bold_font, bench):
    """Though the name of the current one is bold."""
    def places():
        return [bench.tabs.tabRect(n) for n in range(bench.tabs.count())]

    before = places()
    bench.ribbon.show_tab("Results")
    assert places() == before


# ── Commands that are off, and menus ──────────────────────────────────────────

def test_a_button_that_is_off_is_grey_and_says_why(look, bench):
    undo = bench.commands["Undo"]
    for button in (bench.button("Undo"), bench.always()[1]):
        assert theme.TEXT_PRIMARY.lower() in colours(button.grab())
        assert tooltip(button) == "Undo (Ctrl+Z)\nAll about Undo"
        undo.set_available(False, "There is nothing to undo")
        assert not button.isEnabled()
        assert theme.TEXT_PRIMARY.lower() not in colours(button.grab())
        assert theme.TEXT_FAINT.lower() in colours(button.grab())
        assert tooltip(button) == "Undo (Ctrl+Z)\nThere is nothing to undo"
        undo.set_available(True)
    click(button)
    assert bench.ran == ["Undo"]


def test_an_action_with_a_menu_shows_an_arrow(look, bench):
    arrow = theme.TEXT_SECONDARY.lower()
    assert arrow in colours(bench.button("Recent").grab())
    assert arrow not in colours(bench.button("Save").grab())
    bench.ribbon.show_tab("Run")
    assert arrow in colours(bench.button("Debug").grab())


def test_a_click_opens_the_menu(look, bench, qtbot):
    menu = menu_opened_by(lambda: click(bench.button("Recent")), qtbot)
    assert menu is bench.commands["Recent"].menu()
    assert bench.ran == []


def test_an_arrow_beside_an_action_opens_its_menu(look, bench, qtbot):
    """Debug can be switched by itself, and the arrow has its levels."""
    bench.ribbon.show_tab("Run")
    debug = bench.button("Debug")
    click(debug)
    assert bench.ran == ["Debug"] and bench.commands["Debug"].isChecked()
    arrow = QPoint(debug.width() - 5, debug.height() // 2)
    menu  = menu_opened_by(lambda: click(debug, arrow), qtbot)
    assert menu is bench.commands["Debug"].menu()
    assert bench.ran == ["Debug"]


def test_a_menu_that_comes_later(look, bench, qtbot):
    """The action gets its menu when the ribbon is there already."""
    menu = QMenu(bench)
    menu.addAction("Version")
    before = bench.button("About").width()
    bench.commands["About"].setMenu(menu)
    QApplication.processEvents()
    assert bench.button("About").width() > before
    assert menu_opened_by(lambda: click(bench.button("About")), qtbot) is menu


# ── The row can be hidden ─────────────────────────────────────────────────────

def test_a_double_click_on_a_tab_hides_the_row(look, bench):
    told = []
    bench.ribbon.row_toggled.connect(told.append)
    assert bench.ribbon.row_shown

    bench.click_tab("Home", double=True)
    assert not bench.ribbon.row_shown and bench.row() == []
    QApplication.processEvents()
    assert bench.ribbon.height() == 32 and bench.field.y() == 32

    bench.click_tab("Home", double=True)
    assert bench.ribbon.row_shown and bench.words()[0] == "New"
    QApplication.processEvents()
    assert bench.ribbon.height() == 88
    assert told == [False, True]


@pytest.mark.parametrize("name", ["Home", "View"])
def test_a_click_on_a_tab_shows_the_row(look, bench, name):
    told = []
    bench.ribbon.set_row_shown(False)
    bench.ribbon.row_toggled.connect(told.append)
    bench.click_tab(name)
    assert bench.ribbon.row_shown and bench.ribbon.current == name
    assert bench.words()[0] == ("New" if name == "Home" else "Fit")
    bench.click_tab(name)       # and it stays
    assert bench.ribbon.row_shown and told == [True]


def test_the_row_is_shown_by_the_keyboard_too(look, bench):
    """Else it could not be brought back without a mouse."""
    bench.ribbon.set_row_shown(False)
    bench.tabs.setFocus()
    QTest.keyClick(bench.tabs, Qt.Key.Key_Return)
    assert bench.ribbon.row_shown
    QTest.keyClick(bench.tabs, Qt.Key.Key_Return)
    assert not bench.ribbon.row_shown


def test_another_tab_of_a_hidden_row(look, bench):
    """The window chooses a tab, and the row stays as the user wants it."""
    bench.ribbon.set_row_shown(False)
    bench.ribbon.show_tab("View")
    assert bench.ribbon.current == "View" and bench.row() == []
    bench.ribbon.set_row_shown(True)
    assert bench.words()[0] == "Fit"


# ── Run and Stop ──────────────────────────────────────────────────────────────

def begin_run(bench: Bench) -> None:
    """What the window does, in the order that set_progress() names."""
    bench.commands["Stop"].set_available(True)
    bench.ribbon.set_progress(0.0)
    bench.commands["Run"].set_available(False, "A run is going on")


def end_run(bench: Bench) -> None:
    bench.commands["Run"].set_available(True)
    bench.ribbon.set_progress(None)
    bench.commands["Stop"].set_available(False, "No run is going on")


def line_of(button: QToolButton) -> int:
    """How long the line at the lower edge of the button is."""
    image = button.grab().toImage()
    red   = theme.ERR_DARK.lower()
    return sum(image.pixelColor(x, button.height() - 3).name() == red for x in range(button.width()))


def test_run_becomes_stop_and_back(look, bench):
    button = bench.always()[-1]
    place  = button.geometry()
    assert button.text() == "Run" and theme.OK_DARK.lower() in colours(button.grab())

    bench.ribbon.set_progress(0.0)
    assert bench.always()[-1] is button
    assert button.text() == "Stop" and theme.OK_DARK.lower() not in colours(button.grab())
    assert tooltip(button) == "Stop (Escape)\nAll about Stop"
    assert line_of(button) == 0
    click(button)
    assert bench.ran == ["Stop"]

    lengths = []
    for fraction in (0.25, 0.75, 1.0, 7.0):
        bench.ribbon.set_progress(fraction)
        QApplication.processEvents()
        assert button.geometry() == place
        lengths.append(line_of(button))
    assert 0 < lengths[0] <= place.width() / 4
    assert lengths[1] - lengths[0] == pytest.approx(place.width() / 2, abs=1)
    assert lengths[2] == lengths[3] >= place.width() - 8

    bench.ribbon.set_progress(None)
    QApplication.processEvents()
    assert button.text() == "Run" and button.geometry() == place and line_of(button) == 0
    click(button)
    assert bench.ran == ["Stop", "Run"]


def test_run_held_down_opens_no_menu(look, bench):
    """As Qt does with a button that has two actions."""
    button = bench.always()[-1]
    bench.ribbon.set_progress(0.5)
    window, point = in_window(button)
    QTest.mousePress(window, LEFT, pos=point)
    QTest.qWait(button.style().styleHint(QStyle.StyleHint.SH_ToolButton_PopupDelay) + 100)
    menu = QApplication.activePopupWidget()
    if menu is not None:
        menu.close()
    QTest.mouseRelease(window, LEFT, pos=point)
    assert menu is None and bench.ran == ["Stop"]


def test_a_double_click_on_run_does_not_stop_the_run(look, bench):
    bench.commands["Run"].triggered.connect(lambda: begin_run(bench))
    click(bench.always()[-1], double=True)
    assert bench.ran == ["Run"]


def test_a_double_click_on_run_counts_twice_if_the_first_run_has_ended(look, bench):
    """A small model runs in less time than there is between the two clicks."""
    bench.commands["Run"].triggered.connect(lambda: (begin_run(bench), end_run(bench)))
    click(bench.always()[-1], double=True)
    assert bench.ran == ["Run", "Run"]


def test_a_double_click_on_stop_does_not_start_a_run(look, bench):
    begin_run(bench)
    bench.commands["Stop"].triggered.connect(lambda: end_run(bench))
    click(bench.always()[-1], double=True)
    assert bench.ran == ["Stop"]


@contextmanager
def held_down(button: QToolButton, how: str):
    """The button is pressed, and let go at the end. A hand on a mouse is never quite still."""
    window, point = in_window(button)
    if how == "space bar":
        button.setFocus()
        QTest.keyPress(button, Qt.Key.Key_Space)
    else:
        QTest.mousePress(window, LEFT, pos=point)
    assert button.isDown()
    yield
    if how == "space bar":
        QTest.keyRelease(button, Qt.Key.Key_Space)
        return
    if how == "moving mouse":
        QTest.mouseMove(window, point + QPoint(1, 0))
        QApplication.processEvents()
    QTest.mouseRelease(window, LEFT, pos=point)


HOW = pytest.mark.parametrize("how", ["mouse", "moving mouse", "space bar"])


@HOW
def test_a_press_on_stop_never_starts_a_run(look, bench, how):
    """The run ends while the button is held down."""
    button = bench.always()[-1]
    begin_run(bench)
    with held_down(button, how):
        end_run(bench)
        assert button.text() == "Run" and not button.isDown()
    assert bench.ran == []
    button.click()      # the next press counts again
    assert bench.ran == ["Run"]


@HOW
def test_a_press_on_run_never_stops_a_run(look, bench, how):
    """The run begins by F5 while the button is held down."""
    button = bench.always()[-1]
    with held_down(button, how):
        begin_run(bench)
        assert button.text() == "Stop" and not button.isDown()
    assert bench.ran == []
    button.click()
    assert bench.ran == ["Stop"]


@HOW
def test_a_press_on_stop_does_not_stop_the_next_run(look, bench, how):
    button = bench.always()[-1]
    begin_run(bench)
    with held_down(button, how):
        end_run(bench)
        begin_run(bench)
    assert bench.ran == []


def test_run_and_stop_keep_the_keyboard(look, bench):
    """In the orders that set_progress() names. Qt takes the keyboard from a button that is off."""
    button = bench.always()[-1]
    end_run(bench)      # so that Stop is off, as it is without a run
    button.setFocus()
    begin_run(bench)
    assert button.hasFocus() and button.text() == "Stop"
    end_run(bench)
    assert button.hasFocus() and button.text() == "Run"


def test_stop_that_is_off_is_grey(look, bench):
    """Also under the mouse, and with its line."""
    button = bench.always()[-1]
    begin_run(bench)
    bench.ribbon.set_progress(0.4)
    red = {theme.ERR_DARK.lower(), theme.ERR_TINT.lower()}
    move_mouse_to(bench.field)
    assert red <= colours(button.grab()).keys()
    bench.commands["Stop"].set_available(False, "The run is ending")
    red |= {theme.ERR_TINT_HOVER.lower(), theme.ERR_BORDER.lower()}
    for place in (bench.field, button):
        move_mouse_to(place)
        shown = colours(button.grab())
        assert not red & shown.keys()
        assert shown.most_common(1)[0][0] == theme.SURFACE_ACTIVE.lower()
        assert theme.TEXT_TERTIARY.lower() in shown


def test_run_that_is_off_says_why(look, bench):
    bench.commands["Run"].set_available(False, "Add elements first")
    button = bench.always()[-1]
    assert not button.isEnabled() and tooltip(button) == "Run (F5)\nAdd elements first"
    assert theme.OK_DARK.lower() not in colours(button.grab())
    bench.ribbon.set_progress(0.5)      # Stop has nothing to do with the reason of Run
    assert button.isEnabled()
    click(button)
    assert bench.ran == ["Stop"]


def test_the_icon_of_run_stays_white(look, bench):
    """Also after its action has changed."""
    button = bench.always()[-1]
    bench.commands["Run"].set_available(False, "Add elements first")
    bench.commands["Run"].set_available(True)
    assert theme.TEXT_PRIMARY.lower() not in colours(button.grab())
    assert theme.ON_ACCENT.lower() in colours(button.icon().pixmap(40, 40))


# ── Any width and size of text ────────────────────────────────────────────────

@pytest.fixture(params=[1.0, 1.5], ids=["text 100 %", "text 150 %"])
def any_text(request, monkeypatch, look):
    """The usual text, and one that is half as large again."""
    original = theme.font
    monkeypatch.setattr(theme, "font", lambda pixels, *args, **kwargs:
                        original(round(pixels * request.param), *args, **kwargs))
    return request.param


def reachable(bench: Bench) -> set[str]:
    """The commands that run when each button of the row is used, and each entry of all their menus."""
    bench.ran.clear()

    def use(menu: QMenu) -> None:
        menu.aboutToShow.emit()
        for entry in list(menu.actions()):
            if entry.menu() is not None:
                use(entry.menu())
            elif not entry.isSeparator():
                entry.trigger()

    for button in bench.row():
        menu = button.defaultAction().menu() if button.defaultAction() else None
        if menu is None or button.popupMode() == QToolButton.ToolButtonPopupMode.MenuButtonPopup:
            button.click()
        if menu is not None:
            use(menu)
    return set(bench.ran)


def all_of(name: str) -> set[str]:
    if name == "Build":
        return {word for group in ELEMENTS.values() for word in group} | {AFTER_THEM[0]}
    words = {about[0] for group in TABS[name] for about in group}
    inside = {entry for word in words for entry in IN_A_MENU.get(word, ())}
    return words - {"Recent", "Examples"} | inside      # these two only open their menus


def assert_whole(bench: Bench) -> None:
    """No button is cut off, and none lies on another."""
    end = 0
    for button in bench.row():
        place = QRect(button.mapTo(bench.ribbon, QPoint()), button.size())
        assert place.left() >= end and place.right() < bench.ribbon.width(), button.text()
        assert place.width() >= button.sizeHint().width(), button.text()
        end = place.right() + 1


@pytest.mark.parametrize("width", [1024, 700, 520])
@pytest.mark.parametrize("name", ORDER)
def test_every_command_can_be_reached(any_text, bench, name, width):
    bench.resize(width, 300)
    assert bench.width() == max(width, bench.minimumSizeHint().width())
    bench.ribbon.show_tab(name)
    assert_whole(bench)
    assert reachable(bench) == all_of(name)
    assert bench.minimumSizeHint().width() <= 1024
    for button in bench.always():
        place = QRect(button.mapTo(bench.ribbon, QPoint()), button.size())
        assert QRect(0, 0, bench.width(), 32).contains(place)


def test_a_tab_that_was_never_shown_is_laid_out_right(real_font, bench):
    """Qt tells a hidden widget nothing about its size."""
    bench.resize(2560, 300)
    bench.resize(1024, 300)
    bench.ribbon.show_tab("Build")
    first = bench.words()
    assert_whole(bench)
    QApplication.processEvents()
    assert bench.words() == first
    bench.ribbon.show_tab("Home")
    bench.resize(2560, 300)
    bench.ribbon.show_tab("Build")
    assert bench.words() == [word for group in ELEMENTS.values() for word in group] + [AFTER_THEM[0]]


def test_groups_fold_from_the_right(real_font, bench):
    """Each one into a button with its name. One element alone does not become a menu."""
    bench.ribbon.show_tab("Build")
    names, seen = list(ELEMENTS), []
    for width in range(2560, 500, -20):
        bench.resize(width, 300)
        if bench.words() not in seen:
            seen.append(bench.words())
        if "More" in bench.words():
            break
        assert_whole(bench)
    folded = [[name for name in names if name in words] for words in seen]
    assert folded[:5] == [[], names[3:4], names[2:4], names[1:4], names[0:4]]
    assert seen[0] == [word for group in ELEMENTS.values() for word in group] + [AFTER_THEM[0]]
    assert seen[2] == ELEMENTS["Inputs"] + ELEMENTS["Stores"] + [
        "Flows", "Formulas and logic", "Time History", "Tidy up"]


def test_a_folded_group_has_its_elements_in_a_menu(real_font, bench, qtbot):
    bench.resize(1024, 300)
    bench.ribbon.show_tab("Build")
    button = bench.button("Flows")
    menu = menu_opened_by(lambda: click(button), qtbot)
    assert [entry.text() for entry in menu.actions()] == ELEMENTS["Flows"]
    assert menu.actions() == [bench.elements[word].action for word in ELEMENTS["Flows"]]
    assert not bench.elements["Lag"].isVisible()
    assert tooltip(button) == "Flows\nLag, Sum, Splitter, Allocator, Routing"
    menu.actions()[1].trigger()
    assert bench.ran == ["Sum"]


def test_the_icon_of_a_folded_group_can_have_a_colour(real_font, bench):
    bench.resize(700, 300)
    bench.ribbon.show_tab("Build")
    assert colour_of(bench.button("Stores").icon().pixmap(40, 40)) == theme.CAT_STOCK.lower()
    assert colour_of(bench.button("Flows").icon().pixmap(40, 40)) == theme.TEXT_PRIMARY.lower()


def test_the_last_buttons_go_into_more(real_font, bench, qtbot):
    bench.resize(520, 300)
    words = [about[0] for group in TABS["Home"] for about in group]
    shown = bench.words()
    assert shown[-1] == "More" and shown[:-1] == words[:len(shown) - 1] and len(shown) > 4
    menu = menu_opened_by(lambda: click(bench.button("More")), qtbot)
    assert [entry.text() for entry in menu.actions() if not entry.isSeparator()] == words[len(shown) - 1:]
    assert not menu.actions()[0].isSeparator() and not menu.actions()[-1].isSeparator()


def test_the_buttons_come_back_in_their_order(any_text, bench):
    for name in ORDER:
        bench.ribbon.show_tab(name)
        seen = {}
        for width in (*range(1024, 2561, 128), *range(2560, 1023, -128)):
            bench.resize(width, 300)
            assert seen.setdefault(width, bench.words()) == bench.words()
            assert_whole(bench)
        if any_text == 1.0 and name != "Build":
            assert seen[2560] == [about[0] for group in TABS[name] for about in group]


def test_an_entry_of_a_menu_says_why_it_is_off(real_font, bench):
    """The tooltips of a menu are off in Qt."""
    bench.resize(520, 300)
    bench.commands["Exit"].set_available(False, "A run is going on")
    more = bench.button("More").defaultAction().menu()
    more.popup(QPoint(0, 0))
    place = more.actionGeometry(bench.commands["Exit"]).center()
    QToolTip.hideText()
    QApplication.sendEvent(more, QHelpEvent(QEvent.Type.ToolTip, place, more.mapToGlobal(place)))
    assert QToolTip.text() == "Exit (Ctrl+Q)\nA run is going on"
    more.close()


def test_debug_in_more_can_be_switched_too(look, bench, qtbot):
    """An entry with a menu cannot be clicked in Qt, so it is the first entry of its menu again."""
    names  = ("New", "Open", "Save", "Debug")
    ribbon = Ribbon({"All": [Group("", tuple(bench.commands[name] for name in names))]}, [],
                    bench.commands["Run"], bench.commands["Stop"])
    qtbot.addWidget(ribbon)
    ribbon.resize(ribbon.minimumSizeHint())
    ribbon.show()
    shown = [button for button in ribbon.findChildren(QToolButton) if button.isVisible()]
    assert not [button for button in shown if button.text() == "Debug"]
    more = next(button for button in shown if button.text() == "More").defaultAction().menu()
    more.aboutToShow.emit()
    inside = next(entry for entry in more.actions() if entry.text() == "Debug").menu()
    inside.aboutToShow.emit()
    entries = [entry for entry in inside.actions() if not entry.isSeparator()]
    assert [entry.text() for entry in entries] == ["Debug", *IN_A_MENU["Debug"]]

    debug, switch = bench.commands["Debug"], entries[0]
    switch.trigger()
    assert bench.ran == ["Debug"] and debug.isChecked() and switch.isChecked()
    debug.setChecked(False)
    assert not switch.isChecked()
    debug.set_available(False, "A run is going on")
    assert not switch.isEnabled()


# ── Without a mouse ───────────────────────────────────────────────────────────

def test_a_click_does_not_take_the_keyboard(look, bench):
    bench.field.setFocus()
    bench.click_tab("Run")
    for button in (bench.button("Settings"), *bench.always()):
        click(button)
        assert bench.field.hasFocus()
    assert bench.ran == ["Settings", "Save", "Undo", "Redo", "Run"]
    QTest.keyClicks(QApplication.focusWidget(), "12")
    assert bench.field.text() == "12"


def test_the_tab_key_goes_through_the_tabs_and_the_row(real_font, bench):
    for width, name in ((1440, "Home"), (1024, "Build"), (520, "Home")):
        bench.resize(width, 300)
        bench.ribbon.show_tab(name)
        bench.tabs.setFocus()
        there = []
        for _ in range(len(bench.row()) + len(bench.always())):
            QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Tab)
            there.append(QApplication.focusWidget())
        assert there == bench.row() + bench.always()


def test_the_arrow_keys_change_the_tab(real_font, bench):
    bench.resize(2560, 300)
    bench.tabs.setFocus()
    seen = []
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Right, Qt.Key.Key_Left):
        QTest.keyClick(bench.tabs, key)
        seen.append((bench.ribbon.current, bench.words()[0]))
    assert seen == [("Build", "Constant"), ("Run", "Settings"), ("Build", "Constant")]


def test_the_keyboard_runs_commands_and_opens_menus(look, bench, qtbot):
    bench.button("New").setFocus()
    QTest.keyClick(bench.button("New"), Qt.Key.Key_Space)
    assert bench.ran == ["New"]
    recent = bench.button("Recent")
    assert menu_opened_by(lambda: QTest.keyClick(recent, Qt.Key.Key_Space), qtbot) is recent.defaultAction().menu()
    bench.ribbon.show_tab("Run")
    debug = bench.button("Debug")
    assert menu_opened_by(lambda: QTest.keyClick(debug, Qt.Key.Key_Down), qtbot) is debug.defaultAction().menu()


@pytest.mark.parametrize("place", ["row", "always"])
def test_the_keyboard_never_moves_to_another_button_by_itself(look, bench, place):
    """Else a key that is pressed twice would run another command the second time."""
    bench.ribbon.keyboard_left.connect(bench.field.setFocus)
    for button in bench.row() if place == "row" else bench.always():
        button.setFocus()
        assert button.hasFocus()
        for other in bench.commands.values():
            if other is not button.defaultAction():
                other.setEnabled(False)
                other.setEnabled(True)
        assert button.hasFocus()        # what happens to others does not matter
        button.defaultAction().setEnabled(False)
        assert bench.field.hasFocus(), button.text()
        button.defaultAction().setEnabled(True)
        assert bench.field.hasFocus()


def test_the_keyboard_leaves_a_button_that_is_hidden(real_font, bench):
    """By another tab, by the row, or because it goes into More."""
    bench.ribbon.keyboard_left.connect(bench.field.setFocus)
    bench.resize(2000, 300)
    for hide in (lambda: bench.click_tab("Run"), lambda: bench.ribbon.set_row_shown(False),
                 lambda: bench.resize(420, 300)):
        bench.ribbon.set_row_shown(True)
        bench.ribbon.show_tab("Home")
        button = bench.button("Exit")
        button.setFocus()
        assert button.hasFocus()
        hide()
        assert not button.isVisible() and bench.field.hasFocus()


def test_a_button_that_is_off_lets_go_of_the_keyboard_if_nobody_takes_it(look, bench):
    button = bench.button("Undo")
    button.setFocus()
    bench.commands["Undo"].setEnabled(False)
    assert bench.focusWidget() is None


def test_what_has_the_keyboard_can_be_seen(real_font, bench):
    for widget in (bench.tabs, bench.button("New"), *bench.always()):
        bench.field.setFocus()
        before = widget.grab().toImage()
        widget.setFocus(Qt.FocusReason.TabFocusReason)
        assert widget.grab().toImage() != before


def test_a_screen_reader_gets_the_words(look, bench):
    """It takes the name of a button, and without one its text, also where only an icon is drawn."""
    def read(buttons):
        return [button.accessibleName() or button.text() for button in buttons]

    assert read(bench.always()) == ["Save", "Undo", "Redo", "Run"]
    assert read(bench.row()) == [about[0] for group in TABS["Home"] for about in group]
    bench.ribbon.set_progress(0.1)
    assert read(bench.always())[-1] == "Stop"


# ── Whether the texts can be read ─────────────────────────────────────────────

def test_the_helper_for_contrast():
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21)
    assert contrast("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)
    assert contrast("#FFFFFF", "#777777") == contrast("#777777", "#FFFFFF")


def test_the_words_on_run_and_stop_can_be_read(real_font, bench):
    button = bench.always()[-1]
    word   = QRect(26, 6, button.width() - 32, button.height() - 12)
    for progress in (None, 0.5):
        bench.ribbon.set_progress(progress)
        move_mouse_to(bench.field)
        beside = colours(button.grab())
        assert text_contrast(button, word) >= 4.5
        move_mouse_to(button)
        assert colours(button.grab()) != beside, "The button does not show that the mouse is on it"
        assert text_contrast(button, word) >= 4.5
        window, point = in_window(button)
        QTest.mousePress(window, LEFT, pos=point)
        assert button.isDown() and text_contrast(button, word) >= 4.5
        QTest.mouseRelease(window, LEFT, pos=point)


def test_the_names_of_the_tabs_can_be_read(real_font, bench):
    for with_the_keyboard in (bench.field, bench.tabs):
        with_the_keyboard.setFocus()
        for number in range(bench.tabs.count()):
            name = bench.tabs.tabRect(number).adjusted(0, 0, 0, -4)     # without the blue line
            move_mouse_to(bench.field)
            assert text_contrast(bench.tabs, name) >= 4.5
            move_mouse_to(bench.tabs, name.center())
            assert text_contrast(bench.tabs, name) >= 4.5


def test_the_words_of_the_row_can_be_read(real_font, bench):
    bench.ribbon.show_tab("Run")
    bench.commands["Debug"].setChecked(True)
    for button in bench.row():
        word = QRect(4, 28, button.width() - 20, button.height() - 32)
        move_mouse_to(bench.field)
        beside = colours(button.grab())
        assert text_contrast(button, word) >= 4.5
        move_mouse_to(button)
        assert text_contrast(button, word) >= 4.5
        assert colours(button.grab()) != beside or button.isChecked()
