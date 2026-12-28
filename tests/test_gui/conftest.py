"""Fixtures and helpers for the tests of the window."""
from __future__ import annotations

import ctypes
import gc
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from itertools import product
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# matplotlib keeps its settings and font list in the home folder too, and looks
# up the place only once, on import. A fixed place saves listing the fonts again
# in every run.
os.environ["MPLCONFIGDIR"] = str(Path(tempfile.gettempdir(), "hydrosim-tests-matplotlib"))

import matplotlib
import pytest
from PyQt6 import QtGui, sip
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QAction, QColor, QFont, QFontDatabase, QPalette, QWindow
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QToolButton,
    QWidget,
)

from hydrosim.__main__ import apply_look
from hydrosim.gui.canvas.element_item import ElementItem, card_size
from hydrosim.gui.canvas.port_item import PortItem
from hydrosim.gui.commands import Command
from hydrosim.gui.details_panel import ElementValues
from hydrosim.gui.element_button import ElementButton
from hydrosim.gui.main_window import MainWindow
from hydrosim.gui.simulation_thread import SimulationThread
from hydrosim.model import editing, snapshot
from hydrosim.model.base import ElementBase, PortType
from hydrosim.model.elements import Constant
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_model.test_examples import EXAMPLES

LEFT = Qt.MouseButton.LeftButton


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    """
    A temporary home folder, empty as on the first start. All that HydroSim keeps
    is below ~/.hydrosim: preferences.json, with the recent files, and autosave/.
    Every test in this folder gets it, asked for or not.
    """
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("USERPROFILE", str(folder))   # Windows
    monkeypatch.setenv("HOME", str(folder))          # elsewhere
    return folder


class Boxes:
    """
    Stands in for the message boxes and file dialogs, see the fixture `boxes`.

    replies: what the next boxes answer, in order. For a message box the button;
             for a file dialog the path, "" for Cancel.
    shown:   the boxes so far as (title, text). The text of a file dialog is the
             folder or file that it suggests.
    """

    def __init__(self):
        self.replies: list = []
        self.shown:   list[tuple[str, str]] = []

    def message(self, parent, title, text, *_args, **_kwargs):
        return self._reply(title, text)

    def file(self, parent=None, title="", suggestion="", *_args, **_kwargs):
        return str(self._reply(title, suggestion)), ""

    def _reply(self, title: str, text: str):
        self.shown.append((title, text))
        if not self.replies:
            pytest.fail(f"No reply left for the box '{title}': {text}")
        return self.replies.pop(0)


@pytest.fixture
def boxes(monkeypatch) -> Boxes:
    """
    Message boxes and file dialogs answer from boxes.replies instead of waiting
    for a user. Warnings and other boxes with only an OK button take a reply too.
    A box with no reply left fails the test.
    """
    stand_in = Boxes()
    for name in ("question", "warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, stand_in.message)
    monkeypatch.setattr(QMessageBox, "exec", lambda box: stand_in.message(box.parent(), box.windowTitle(), box.text()))
    for name in ("getSaveFileName", "getOpenFileName"):
        monkeypatch.setattr(QFileDialog, name, stand_in.file)
    return stand_in


@pytest.fixture
def window(qtbot, home, boxes) -> MainWindow:
    """
    The main window, shown, with an empty model.

    The start page does not lie over the canvas: hydrosim.__main__.main() calls
    show_start_page() before the window is shown, and the fixture makes the window
    itself. A test of the page calls it too.
    """
    main_window = MainWindow()
    main_window.show()
    qtbot.waitExposed(main_window)
    yield main_window
    _close_without_question(main_window)


@pytest.fixture
def held_run(window, monkeypatch):
    """Runs do not begin before held_run.set(), unless they are stopped."""
    go, original = threading.Event(), SimulationThread.run

    def wait_and_run(thread):
        for _ in range(2000):
            if go.wait(0.01) or thread._stop_requested:
                break
        original(thread)

    monkeypatch.setattr(SimulationThread, "run", wait_and_run)
    yield go
    go.set()


@pytest.fixture
def look(qapp):
    """The style, colours, fonts and style sheet with which the app starts."""
    style, palette, usual = qapp.style().objectName(), QPalette(qapp.palette()), qapp.font().toString()
    apply_look(qapp)
    yield
    qapp.setStyleSheet("")
    qapp.setStyle(style)
    qapp.setPalette(palette)
    # A font that was used keeps the letters it had, so the app gets a new one
    font = QFont()
    font.fromString(usual)
    qapp.setFont(font)


@pytest.fixture
def real_font(look):
    """
    The look of the app with letters of the usual width. The offscreen platform finds
    no fonts, and draws every letter as a box twice as wide. This one comes with
    matplotlib, and is a little wider than the one that Windows takes.
    """
    folder = Path(matplotlib.get_data_path(), "fonts", "ttf")
    number = QFontDatabase.addApplicationFont(str(folder / "DejaVuSans.ttf"))
    yield
    QFontDatabase.removeApplicationFont(number)


def _close_without_question(window: MainWindow) -> None:
    """
    Drop unsaved work and close, which also ends a run. The window is deleted too,
    because its autosave timer would otherwise go on after the test, with the real
    home folder back.
    """
    window._details.apply_pending()     # or closing would do it, and ask about that change
    window._saved_state = window._history.current
    window.close()
    window.deleteLater()
    QApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


# ── Helpers ───────────────────────────────────────────────────────────────────

def open_example(window: MainWindow, name: str) -> Path:
    """Open a copy of an example model, given its file name without the ending."""
    example = next(path for path in EXAMPLES if path.stem == name)
    copy = Path(shutil.copy(example, Path.home()))   # the folder made by `home`
    window._load_file(copy)
    return copy


def item(window: MainWindow, name: str) -> ElementItem:
    """The card on the canvas of the element with this name."""
    return window._scene.element_items[window._graph.get_element_by_name(name).id]


def element(window: MainWindow, name: str) -> ElementBase | None:
    return window._graph.get_element_by_name(name)


def state(window: MainWindow) -> str:
    """The model and its run settings as text, taken now."""
    return snapshot.take(window._graph, window._sim_settings)


def press(window: MainWindow, qtbot, key, modifier=Qt.KeyboardModifier.NoModifier) -> None:
    """Press a key while the canvas has the focus."""
    qtbot.keyClick(window._canvas, key, modifier)


def repeat(window: MainWindow, key: Qt.Key, times: int = 3) -> None:
    """
    What the keyboard goes on sending while a key is held, after its first press: presses that say
    that they are repeated ones. Each goes to whatever has the keyboard by then. QTest cannot send
    them, so this calls the function of Qt that QTest calls.
    """
    if sys.platform != "win32":
        pytest.skip("The name of the function in the library is known for Windows only")
    library = ctypes.CDLL(str(Path(QtGui.__file__).parent / "Qt6" / "bin" / "Qt6Gui.dll"))
    send = library["?qt_handleKeyEvent@@YAXPEAVQWindow@@W4Type@QEvent@@HV?$QFlags@W4KeyboardModifier@Qt@@@@AEBVQString@@_NG@Z"]
    send.restype  = None
    send.argtypes = [ctypes.c_void_p, *[ctypes.c_int] * 3, ctypes.c_void_p, ctypes.c_bool, ctypes.c_ushort]
    no_text = ctypes.create_string_buffer(24)       # an empty QString: three members that are 0
    for _ in range(times):
        send(sip.unwrapinstance(window.windowHandle()), QEvent.Type.KeyPress.value, key.value, 0,
             ctypes.addressof(no_text), True, 1)


def place(window: MainWindow, shown, x=80.0, y=20.0) -> QPoint:
    """Where a point of a card or a dot is in the view, for the mouse."""
    return window._canvas.mapFromScene(shown.mapToScene(QPointF(x, y)))


# What can be done in a number box without changing it, with the mouse and the keyboard
WITHOUT_A_CHANGE = {
    "Return": lambda qtbot, box: qtbot.keyClick(box, Qt.Key.Key_Return),
    "Enter":  lambda qtbot, box: qtbot.keyClick(box, Qt.Key.Key_Enter),
    "Tab":    lambda qtbot, box: qtbot.keyClick(box, Qt.Key.Key_Tab),
    "click":  lambda qtbot, box: qtbot.mouseClick(box.lineEdit(), LEFT),
    "focus":  lambda qtbot, box: (box.setFocus(), box.clearFocus()),
}


def fill(widget: QWidget, text: str, leave_with: Qt.Key | None = Qt.Key.Key_Return) -> None:
    """Type in place of what is there."""
    widget.setFocus()
    assert widget.hasFocus()
    widget.selectAll()
    QTest.keyClick(widget, Qt.Key.Key_Delete)
    QTest.keyClicks(widget, text)
    if leave_with is not None:
        QTest.keyClick(widget, leave_with)


@contextmanager
def in_panel(window: MainWindow, name: str) -> Iterator[ElementValues]:
    """
    For the time of this block the element is selected alone, and the details panel has its values. After
    it the same is selected as before, and the canvas has the keyboard.
    """
    scene    = window._scene
    selected = scene.selectedItems()
    make_active(window)
    scene.clearSelection()
    item(window, name).setSelected(True)
    yield window._details._values
    scene.clearSelection()
    for one in selected:
        one.setSelected(True)
    make_active(window)
    window._canvas.setFocus()


def make_active(window: QWidget) -> None:
    """
    To call after a list or another window was open. Windows gives the keyboard back by itself, the
    offscreen platform leaves it there.
    """
    window.activateWindow()
    QTest.qWaitForWindowActive(window)


def edit(window: MainWindow, name_now: str, /, **values: object) -> None:
    """
    Type these values of an element into the details panel, each with Enter: name="Rain", value=2. A
    choice is given with its label. Fails if one is not allowed.
    """
    with in_panel(window, name_now) as shown:
        for key, value in values.items():
            row = shown.name_row if key == "name" else shown.form._rows.get(key)
            box = {"name": shown.name_box, "description": shown.description_box}.get(key) or shown.form._editors[key]
            box = box.findChild(QWidget, "box") or box
            if isinstance(box, QComboBox):
                assert box.findText(value) >= 0, value
                box.setCurrentIndex(box.findText(value))
            else:
                fill(box, str(value))
            assert row is None or row._reason.isHidden(), row._reason.text()


def edit_table(window: MainWindow, name: str, change: Callable[[QDialog], None]) -> None:
    """Open the table of an element by the details panel, call change(its window), and click OK."""
    def act(dialog: QDialog) -> None:
        change(dialog)
        make_active(dialog)    # a closed list of names that is still active stops Qt when its window goes
        click_in(dialog, "OK")

    with in_panel(window, name):
        in_dialog(window._details.open_table, act)


def leave_as_it_is(window: MainWindow, name: str) -> None:
    """Press Enter in every box of the details panel for an element, and OK in the window of its table."""
    with in_panel(window, name) as shown:
        boxes = [shown.name_box, shown.description_box, *shown.form._typed_in]
        if shown.form.formula_box():
            boxes.append(shown.form.formula_box())
        for box in boxes:
            if box.isVisible() and box.isEnabled():
                box.setFocus()
                QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
        if has_table(shown):
            in_dialog(window._details.open_table, lambda dialog: click_in(dialog, "OK"))


def has_table(shown: ElementValues) -> bool:
    element = shown._element
    return any(field.kind == "table" and element.applies(field) for field in element.present_fields())


def click_in(dialog: QDialog, *words: str) -> None:
    """Click the buttons of a window that have these words, one after the other. Fails if one is off."""
    for word in words:
        button = next(one for one in dialog.findChildren(QPushButton) if one.text() == word)
        assert button.isEnabled(), word
        QTest.mouseClick(button, LEFT)


def drag(window: MainWindow, qtbot, card: ElementItem, *steps: int) -> None:
    """Drag a card with the mouse, by these distances from where it was taken."""
    viewport, start = window._canvas.viewport(), place(window, card)
    qtbot.mousePress(viewport, LEFT, pos=start)
    for step in steps:
        qtbot.mouseMove(viewport, start + QPoint(step, step))
    qtbot.mouseRelease(viewport, LEFT, pos=start + QPoint(steps[-1], steps[-1]))


def drop_on(window: MainWindow, qtbot, source: str, target: str) -> None:
    """Drag with the mouse from the right dot of one element, and let go on the middle of the card of another."""
    card  = item(window, target)
    size  = card_size(card.element)
    viewport = window._canvas.viewport()
    end = place(window, card, size.width() / 2, size.height() / 2)
    qtbot.mousePress(viewport, LEFT, pos=place(window, item(window, source).dot(PortType.OUTPUT), 0, 0))
    qtbot.mouseMove(viewport, end)
    qtbot.mouseRelease(viewport, LEFT, pos=end)


def draw_link(window: MainWindow, qtbot, source: str, output: str,
              target: str, input_name: str) -> None:
    """
    Zoom to fit, then link two elements by a drop. If a menu asks which link is meant, it is this one.
    Fails if the drop did not make this link. An input that comes from a formula has the name used there.
    """
    window._canvas.zoom_to_fit()
    before = set(window._graph.connections)
    with _in_the_link_menu(f"{output} → {input_name}"):
        drop_on(window, qtbot, source, target)
    names = {element_id: one.name for element_id, one in window._graph.elements.items()}
    made  = [f"{names[link.from_element_id]}.{link.from_port_name} → {names[link.to_element_id]}.{link.to_port_name}"
             for link_id, link in window._graph.connections.items() if link_id not in before]
    wanted = f"{source}.{output} → {target}.{input_name}"
    assert wanted in made, f"The drop did not make {wanted}. It made: {made}"


@contextmanager
def choose_link(label: str | None) -> Iterator[list[str]]:
    """
    A drop within this block opens a menu, and this entry of it is clicked. With None it is closed
    by Escape. Gives the entries that the menu had. Fails if no menu opens.
    """
    with _in_the_link_menu(label) as labels:
        yield labels
    if not labels:
        pytest.fail("No menu was opened")


@contextmanager
def _in_the_link_menu(label: str | None) -> Iterator[list[str]]:
    """The same, but there need not be a menu."""
    labels: list[str] = []
    errors: list[BaseException] = []
    window = QApplication.activeWindow()

    def look_for_menu() -> None:
        menu = QApplication.activePopupWidget()
        if not isinstance(menu, QMenu):
            return
        timer.stop()
        try:
            entries = {entry.text(): entry for entry in menu.actions()}
            labels.extend(entries)
            if label is None:
                QTest.keyClick(menu, Qt.Key.Key_Escape)
            else:
                assert label in entries, labels
                QTest.mouseClick(menu, LEFT, pos=menu.actionGeometry(entries[label]).center())
        except BaseException as error:   # pytest's own failures are no Exception
            errors.append(error)
        finally:
            menu.close()

    timer = QTimer()
    timer.timeout.connect(look_for_menu)
    timer.start(0)
    try:
        yield labels
    finally:
        timer.stop()
        # As in in_dialog()
        if labels and window is not None:
            window.activateWindow()
            QApplication.processEvents()
    if errors:
        raise errors[0]


def assert_in_step(window: MainWindow) -> None:
    """
    To call after every edit. The canvas shows exactly the model, each link drawn
    from the right dot of its source to the left dot of its target, and the model is
    the same after save and reopen. A dot is filled if a link uses it. Several links from
    one element to the same other one end 6 px apart, in the order of the outputs.
    """
    graph, scene = window._graph, window._scene

    def ports(element):
        return [*element.input_ports.values(), *element.output_ports.values()]

    dots = []
    assert scene.element_items.keys() == graph.elements.keys()
    for element_id, element in graph.elements.items():
        card = scene.element_items[element_id]
        assert card.element is element
        assert (card.x(), card.y()) == tuple(element.position)
        size = card_size(element)
        assert card._card_rect() == QRectF(QPointF(), size)
        for side, needed, used, x in (
                (PortType.INPUT, element.input_ports or element.formulas(),
                 graph.get_connections_to(element_id), 0),
                (PortType.OUTPUT, element.output_ports, graph.get_connections_from(element_id), size.width())):
            dot = card.dot(side)
            assert (dot is not None) == bool(needed)
            if dot is not None:
                assert dot.side is side and dot.pos() == QPointF(x, size.height() / 2)
                assert dot._connected == bool(used)
            dots.append(dot)
    assert {shown for shown in scene.items() if isinstance(shown, PortItem)} == set(dots) - {None}

    assert scene.connection_items.keys() == graph.connections.keys()
    for link_id, link in graph.connections.items():
        shown = scene.connection_items[link_id]
        start = scene.element_items[link.from_element_id].dot(PortType.OUTPUT)
        end = scene.element_items[link.to_element_id].dot(PortType.INPUT)
        assert shown.from_port_item is start and shown.to_port_item is end
        source, target = graph.get_element(link.from_element_id), graph.get_element(link.to_element_id)
        linked = {(other.from_port_name, other.to_port_name) for other in graph.get_connections_from(source.id)
                  if other.to_element_id == target.id}
        beside = [ends for ends in product(source.output_ports, target.input_ports) if ends in linked]
        below = QPointF(0, 6 * beside.index((link.from_port_name, link.to_port_name)) - 3 * (len(beside) - 1))
        assert shown._start == start.scene_connection_point() + below
        assert shown._end == end.scene_connection_point() + below

    path = Path.home() / "in_step.hydrosim"
    ModelSerialiser.save(graph, window._sim_settings, path)
    reopened, settings, _ = ModelSerialiser.load(path)
    assert snapshot.take(reopened, settings) == snapshot.take(graph, window._sim_settings)
    for element_id, element in graph.elements.items():
        assert ports(reopened.get_element(element_id)) == ports(element)


def click_command(window: MainWindow, command: Command) -> None:
    """Show the tab of a command and click its button there, as a user does who looks for its word."""
    ribbon = window._ribbon
    name, button = next((name, button) for name, row in ribbon._rows.items()
                        for button in row.widgets if button.action is command)
    ribbon.show_tab(name)
    assert button.isVisible() and button.isEnabled(), command.toolTip()
    QTest.mouseClick(button, LEFT)


def on_the_page(window: MainWindow, name: str) -> QPushButton:
    """The button of the start page with this word, or with this name of a file or an example."""
    return next(button for button in window._start_page.findChildren(QPushButton)
                if button.accessibleName() == name and button.isVisibleTo(window._start_page))


def offered(window: MainWindow) -> str | None:
    """What the start page says about an autosave, without the places where a long name may be broken."""
    page = window._start_page
    said = [label.text().replace("\u200b", "") for label in page.findChildren(QLabel) if label.isVisibleTo(page)]
    return next((text for text in said if text.startswith("Unsaved changes")), None)


def element_button(window: MainWindow, type_name: str) -> ElementButton:
    """
    The button for a type of element, given the name of its class, in the Build tab, which is
    shown. Fails if the window is so narrow that the button stands in the menu of its group.
    """
    button = _any_element_button(window, type_name)
    assert button.isVisible() and button.isEnabled(), f"The button of {type_name} cannot be clicked"
    return button


def _any_element_button(window: MainWindow, type_name: str) -> ElementButton:
    window._ribbon.show_tab("Build")
    return next(button for button in window._ribbon.findChildren(ElementButton)
                if button.entry.type_name == type_name)


def add_by_click(window: MainWindow, type_name: str) -> ElementBase:
    """
    Click an element in the Build tab, as a user does: its button or, if that has no room, the
    button of its group and then the element in the menu. Returns the new element. Fails if a
    dialog opens.
    """
    known, button = set(window._graph.elements), _any_element_button(window, type_name)
    with no_dialog():
        if button.isVisible():
            QTest.mouseClick(button, LEFT)
        else:
            group = next(shown for shown in window._ribbon._rows["Build"].widgets
                         if shown.isVisible() and shown.action.menu() is not None
                         and button.action in shown.action.menu().actions())
            click_in_menu(group, button.action)
    (new,) = set(window._graph.elements) - known
    return window._graph.get_element(new)


def click_in_menu(button: QToolButton, entry: QAction) -> None:
    """Open the menu of a button and click an entry of it, with the mouse."""
    assert button.isVisible() and button.isEnabled()
    errors: list[BaseException] = []
    ended:  list[bool] = []

    def choose() -> None:
        menu = QApplication.activePopupWidget()
        try:
            assert menu is button.action.menu() and entry.isVisible() and entry.isEnabled()
            QTest.mouseClick(menu, LEFT, pos=menu.actionGeometry(entry).center())
        except BaseException as error:
            errors.append(error)
        finally:
            if menu is not None:
                menu.close()        # else the click below may never end
            ended.append(True)

    QTimer.singleShot(0, choose)
    QTest.mouseClick(button, LEFT)
    while not ended:        # Qt may go on before the menu is closed
        QApplication.processEvents()
    if errors:
        raise errors[0]


def text_field(window: MainWindow) -> QLineEdit:
    """
    A field to type in, in the window itself, with the keyboard. The window has none of its own at
    present; this one stands in for any that it gets, such as a search.
    """
    field = QLineEdit(window)
    field.show()
    field.setFocus()
    assert field.hasFocus()
    return field


def progress_shown(window: MainWindow) -> float | None:
    """How much of the run is done, as the button at the top right shows it, or None if it says Run."""
    return window._ribbon._run._fraction


def run_state(window: MainWindow) -> str:
    """What the bottom line says about the run and the results."""
    return window._bottom_line._state.text()


def step_shown(window: MainWindow) -> str:
    """The timestep and the length of a run in the bottom line."""
    return window._bottom_line._step.text()


def offers_a_run(window: MainWindow) -> bool:
    """Whether Run stands beside the state in the bottom line, because the results are out of date."""
    return window._bottom_line._run.isVisible()


def problems_shown(window: MainWindow) -> str:
    """What the bottom line says about the problems of the model."""
    return window._bottom_line._problems.text()


def listed(window: MainWindow) -> list[tuple[str, str]] | None:
    """
    The rows of the list of problems as (sign, text with advice), or None if it is closed. A
    heading has no sign.
    """
    if not window._problem_list.isVisible():
        return None
    return [(row.sign, " ".join(filter(None, (row.text, row.advice)))) for row in window._problem_list._list.rows]


def log_text(window: MainWindow) -> str:
    return window._log_dock._text.toPlainText()


def in_dialog(open_it: Callable[[], None], act: Callable[[QDialog], None]) -> None:
    """
    Call open_it, and run act on the dialog that it opens. A dialog that act
    leaves open is cancelled. Fails if no dialog opens. An error in act reaches
    the test.
    """
    errors: list[BaseException] = []
    dialogs: list[QDialog] = []
    window = QApplication.activeWindow()

    def look_for_dialog() -> None:
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, QDialog) or not dialog.isActiveWindow():
            return
        timer.stop()
        dialogs.append(dialog)
        try:
            act(dialog)
        except BaseException as error:   # pytest's own failures are no Exception
            errors.append(error)
        finally:
            if dialog.isVisible():
                dialog.reject()

    timer = QTimer()
    timer.timeout.connect(look_for_dialog)
    timer.start(0)
    try:
        open_it()
    finally:
        timer.stop()
        # Windows gives the keyboard back to the window, the offscreen platform does not
        if window is not None:
            window.activateWindow()
            QApplication.processEvents()
    if errors:
        raise errors[0]
    if not dialogs:
        pytest.fail("No dialog was opened")


@contextmanager
def no_dialog() -> Iterator[None]:
    """Fails if a dialog opens within this block. It is cancelled, or the block would never end."""
    opened: list[str] = []

    def cancel() -> None:
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            opened.append(dialog.windowTitle())
            dialog.reject()

    window, timer = QApplication.activeWindow(), QTimer()
    timer.timeout.connect(cancel)
    timer.start(0)
    try:
        yield
        QApplication.processEvents()
    finally:
        timer.stop()
        if window is not None:      # as in in_dialog(), also after a menu
            window.activateWindow()
            QApplication.processEvents()
    assert opened == [], "A dialog was opened"


# ── In a process of its own ───────────────────────────────────────────────────

def run_alone(function: Callable[[MainWindow], None]) -> None:
    """
    Run a function of a test module with a new window in a new Python process, for
    faults that end the process instead of raising an error. There are no fixtures
    in it, only the temporary home folder, which it inherits. Unsaved changes are
    discarded without a question, and warnings are not shown. Fails with what the
    process printed.
    """
    code = (f"from {function.__module__} import {function.__name__} as function\n"
            "from tests.test_gui.conftest import _run_here\n"
            "_run_here(function)")
    done = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", code],
        cwd=Path(__file__).parents[2], capture_output=True, text=True, timeout=300)
    if done.returncode != 0 or not done.stdout.endswith("reached the end\n"):
        pytest.fail(f"{function.__name__} ended with code {done.returncode}\n"
                    f"{done.stdout[-1500:]}\n{done.stderr[:3000]}")


def _run_here(function: Callable[[MainWindow], None]) -> None:
    app = QApplication([])
    QMessageBox.question = lambda *_: QMessageBox.StandardButton.Discard
    QMessageBox.warning = lambda *_: QMessageBox.StandardButton.Ok
    window = MainWindow()
    window.show()
    app.processEvents()
    gc.freeze()   # or repaint() goes through all the imported libraries every time
    function(window)
    _close_without_question(window)
    print("reached the end", flush=True)


def repaint(window: MainWindow, times: int = 2) -> None:
    """Free what nobody holds any more, then draw the whole canvas again."""
    gc.collect()
    for _ in range(times):
        window._canvas.viewport().update()
        QTest.qWait(5)


def crowd(window: MainWindow) -> None:
    """
    Add 60 constants, C0 to C59, in a row in which each covers most of the one before.
    With more than about a hundred cards and dots Qt divides the canvas into small
    areas, and with a card every 10 pixels some lie at the border of one. Only there
    can a deleted card be left behind, see test_a_deleted_card_is_forgotten.
    """
    for n in range(60):
        editing.add(window._graph, Constant(f"C{n}", position=(10.0 * n, 0.0)))
    window._after_edit()


# ── Whether a text can be read ────────────────────────────────────────────────

def contrast(first: QColor | str, second: QColor | str) -> float:
    """From 1, for the same colour twice, to 21, for black on white. A text needs 4.5."""
    def light(colour) -> float:
        parts = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4
                 for part in QColor(colour).getRgbF()[:3]]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    dark, bright = sorted((light(first), light(second)))
    return (bright + 0.05) / (dark + 0.05)


def text_contrast(widget: QWidget, part: QRect | None = None) -> float:
    """
    The contrast of a text as it is drawn now, in a part of the widget or in all of it. What there
    is most of counts as the background, and what differs most from it as the text: leave out an
    icon or a line that is stronger than the text. Needs the fixture `real_font`.
    """
    window = widget.window()        # a widget alone is drawn without what is behind it
    part   = part or widget.rect()
    image  = window.grab(QRect(widget.mapTo(window, part.topLeft()), part.size())).toImage()
    drawn  = Counter(image.pixelColor(x, y).name()
                     for x in range(image.width()) for y in range(image.height()))
    behind = drawn.most_common(1)[0][0]
    return max(contrast(colour, behind) for colour in drawn)


def in_window(widget: QWidget, place: QPoint | None = None) -> tuple[QWindow, QPoint]:
    """The window of a widget, and where the middle or another place of the widget is in it."""
    window = widget.window()
    return window.windowHandle(), widget.mapTo(window, place or widget.rect().center())


def move_mouse_to(widget: QWidget, place: QPoint | None = None) -> None:
    """As a real mouse does it, so that the widget knows that it is under the mouse."""
    window, point = in_window(widget, place)
    QTest.mouseMove(window, point)
    QApplication.processEvents()
