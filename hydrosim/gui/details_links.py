"""
What comes into an element and what goes out of it, below its values in the details panel. Each link
is a row, with the element at its other end and a button that removes it.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QWindow
from PyQt6.QtWidgets import QAbstractButton, QFrame, QLabel, QToolButton, QVBoxLayout, QWidget

from hydrosim.gui import icons
from hydrosim.gui.bottom_line import ShortenedText
from hydrosim.gui.styles import theme
from hydrosim.model.base import ElementBase
from hydrosim.model.graph import ModelGraph


@dataclass(frozen=True)
class LinkLine:
    """What a row says about a link. The names of inputs and outputs are those on the canvas."""
    link_id:  str
    here:     str       # the input or output of the element that is shown
    other_id: str
    other:    str       # the element at the other end: "Rain", or "Dam.overflow" if it has several outputs


def lines_in(graph: ModelGraph, element: ElementBase) -> list[LinkLine]:
    """The links into an element, in the order of its inputs."""
    lines = []
    for link in graph.get_connections_to(element.id):
        source = graph.get_element(link.from_element_id)
        lines.append(LinkLine(link.id, link.to_port_name, source.id,
                              _other_end(source, link.from_port_name, source.output_ports)))
    return _in_order(lines, element.input_ports)


def lines_out(graph: ModelGraph, element: ElementBase) -> list[LinkLine]:
    """The links out of an element, in the order of its outputs, then of the names of the others."""
    lines = []
    for link in graph.get_connections_from(element.id):
        target = graph.get_element(link.to_element_id)
        lines.append(LinkLine(link.id, link.from_port_name, target.id,
                              _other_end(target, link.to_port_name, target.input_ports)))
    return _in_order(lines, element.output_ports)


def _other_end(element: ElementBase, name: str, of: Sequence[str]) -> str:
    return f"{element.name}.{name}" if len(of) > 1 else element.name


def _in_order(lines: list[LinkLine], names: Sequence[str]) -> list[LinkLine]:
    place = {name: n for n, name in enumerate(names)}
    # (An end that the element has lost comes last)
    return sorted(lines, key=lambda line: (place.get(line.here, len(place)), line.other.lower()))


_DELETE = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
_KEYS_OF_A_ROW = (*_DELETE, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)


class _SecondPress(QObject):
    """
    Keeps the second press of a double click from the window, and those that follow it at once. A click
    in a row can put another row or another page under the mouse, and they would reach what stands there.
    """

    def wait_in(self, window: QWindow) -> None:
        """To call at the first press."""
        self._dropped = None        # when and where the last press was that did not get through
        window.installEventFilter(self)

    def eventFilter(self, window: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonRelease:
            return self._dropped is not None
        # Qt sends the second press as a usual one too, before it sends it as that of a double click
        if kind == QEvent.Type.MouseButtonDblClick or (
                kind == QEvent.Type.MouseButtonPress and self._follows_at_once(event)):
            self._dropped = event.timestamp(), event.position()
            return True
        if (kind == QEvent.Type.MouseButtonPress
                and not event.flags() & Qt.MouseEventFlag.MouseEventCreatedDoubleClick):
            window.removeEventFilter(self)
        return False

    def _follows_at_once(self, press: QMouseEvent) -> bool:
        """The third press of a triple click is a usual one for Qt."""
        if self._dropped is None:
            return False
        time, place = self._dropped
        hints = QGuiApplication.styleHints()
        return (press.timestamp() - time <= hints.mouseDoubleClickInterval()
                and (press.position() - place).manhattanLength() <= hints.mouseDoubleClickDistance())


class _InRow:
    """For a button in a row, which the Enter key clicks too, and not only the space bar."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
        else:
            super().keyPressEvent(event)


class ElementName(_InRow, QAbstractButton):
    """The name of another element, which looks like a link. "…" stands at its end where it has no room."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._name = ""
        self.setFont(theme.font(13))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def text(self) -> str:
        return self._name

    def show_text(self, text: str) -> None:
        """Not as the text of the button, in which Qt takes a "&" for the sign of a key."""
        self._name = text
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update()

    def sizeHint(self) -> QSize:
        letters = self.fontMetrics()
        return QSize(letters.horizontalAdvance(self._name) + 1, letters.height())

    def shown(self) -> str:
        """As much of the name as there is room for."""
        return self.fontMetrics().elidedText(self._name, Qt.TextElideMode.ElideRight, self.width())

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if self.hasFocus():
            painter.fillRect(self.rect(), QColor(theme.SEL_TINT))
        letters = self.font()
        letters.setUnderline(self.underMouse() or self.hasFocus())
        painter.setFont(letters)
        painter.setPen(QColor(theme.SEL_TEXT))
        place = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(self.rect(), place | Qt.TextFlag.TextSingleLine, self.shown())


class RemoveButton(_InRow, QToolButton):
    """Removes a link."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.is_by_mouse = False        # the click that is told of now
        self.setIcon(icons.icon("delete", theme.TEXT_SECONDARY))
        self.setIconSize(QSize(theme.DETAILS_LINK_ICON, theme.DETAILS_LINK_ICON))
        self.setFixedSize(theme.DETAILS_LINK_H, theme.DETAILS_LINK_H)
        self.setToolTip("Remove this link")
        self.setAccessibleName("Remove this link")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def mouseReleaseEvent(self, event) -> None:
        self.is_by_mouse = True
        super().mouseReleaseEvent(event)
        self.is_by_mouse = False


class NothingLinked(QLabel):
    """
    Stands in place of the rows if there are none. It has the keyboard only after a key has removed the
    last link: a key that is pressed once more must not reach anything else.
    """

    def __init__(self):
        super().__init__("Nothing is linked here yet.")
        self.setFont(theme.font(12))
        self.setStyleSheet(f"QLabel {{ color: {theme.TEXT_SECONDARY}; }} "
                           f"QLabel:focus {{ background: {theme.SEL_TINT}; }}")
        self.setWordWrap(True)

    def keyPressEvent(self, event) -> None:
        if event.key() not in _KEYS_OF_A_ROW:
            super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()


class LinkRow(QWidget):
    """
    [input or output of this element]    [other element] [button]. Without room for both names the one
    of the other element is shortened first, down to half of the row. With the keyboard on the name or
    on the button, Delete and Backspace are about the link, and not about what is selected.
    """

    delete_pressed = pyqtSignal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.line: LinkLine | None = None
        self.here   = ShortenedText()
        self.here.setParent(self)
        self.other  = ElementName(self)
        self.remove = RemoveButton(self)
        self.setFixedHeight(theme.DETAILS_LINK_H)

    def show_line(self, line: LinkLine) -> None:
        if line == self.line:
            return
        self.line = line
        self.here.show_text(line.here)
        self.other.show_text(line.other)
        self._divide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._divide()

    def keyPressEvent(self, event) -> None:
        """The name and the button leave the keys to the row that they do not know."""
        if event.key() in _DELETE:
            if not event.isAutoRepeat():
                self.delete_pressed.emit()
        else:
            super().keyPressEvent(event)

    def _divide(self) -> None:
        """Give each part its place."""
        height, gap = self.height(), theme.DETAILS_LINK_GAP
        button = self.width() - self.remove.width()
        room   = max(0, button - 2 * gap)
        here, other = self.here.sizeHint().width(), self.other.sizeHint().width()
        other  = min(other, max(room // 2, room - here))
        self.here.setGeometry(0, 0, min(here, room - other), height)
        self.other.setGeometry(button - gap - other, 0, other, height)
        self.remove.move(button, 0)


class LinkList(QWidget):
    """The links on one side of an element below a heading, or a line that says that there are none."""

    element_requested = pyqtSignal(str)
    removal_requested = pyqtSignal(str)
    pressed           = pyqtSignal()        # a name or a button
    keyboard_left     = pyqtSignal()        # as in LeavesKeyboard
    keyboard_moved    = pyqtSignal(QWidget) # to this part of the list

    def __init__(self, heading: str):
        super().__init__()
        self.rows: list[LinkRow] = []
        self.heading = QLabel(heading)
        self.heading.setFont(theme.font(13, bold=True))
        self.nothing = NothingLinked()
        self._in_rows = QVBoxLayout()
        self._in_rows.setSpacing(0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.DETAILS_LABEL_GAP)
        layout.addWidget(self.heading)
        layout.addWidget(self.nothing)
        layout.addLayout(self._in_rows)

    def show_lines(self, lines: Sequence[LinkLine]) -> bool:
        """
        Show these links. One that was there keeps its row, and with it the keyboard. Returns whether
        there are other rows now, or in another order.
        """
        before = {row.line.link_id: row for row in self.rows}
        rows   = [before.pop(line.link_id, None) or self._new_row() for line in lines]
        for row in before.values():
            self._in_rows.removeWidget(row)
            row.hide()
            row.deleteLater()
        for n, (row, line) in enumerate(zip(rows, lines)):
            row.show_line(line)
            if self._in_rows.indexOf(row) != n:
                self._in_rows.insertWidget(n, row)
        self.nothing.setVisible(not rows)
        is_other  = rows != self.rows
        self.rows = rows
        return is_other

    def _new_row(self) -> LinkRow:
        row = LinkRow(self)
        row.other.pressed.connect(self.pressed)
        row.remove.pressed.connect(self.pressed)
        row.other.clicked.connect(lambda: self.element_requested.emit(row.line.other_id))
        row.remove.clicked.connect(lambda: self._remove(row, row.remove.is_by_mouse))
        row.delete_pressed.connect(lambda: self._remove(row, False))
        return row

    def _remove(self, row: LinkRow, is_by_mouse: bool) -> None:
        """
        Ask for the link to be removed, and give the keyboard on. After a key it stays in the list, or
        the same key pressed again would delete the element.
        """
        place, is_on_name = self.rows.index(row), self.window().focusWidget() is row.other
        self.removal_requested.emit(row.line.link_id)
        if is_by_mouse:
            self.keyboard_left.emit()
        elif row not in self.rows and self.isVisible():
            part = self.nothing
            if self.rows:
                then = self.rows[min(place, len(self.rows) - 1)]
                part = then.other if is_on_name else then.remove
            part.setFocus()
            self.keyboard_moved.emit(part)


class ElementLinks(QWidget):
    """The links of one element: what comes in, and what goes out."""

    element_requested = pyqtSignal(str)     # the id of an element at the other end
    removal_requested = pyqtSignal(str)     # the id of a link
    keyboard_left     = pyqtSignal()        # as in LinkList
    keyboard_moved    = pyqtSignal(QWidget)

    def __init__(self):
        super().__init__()
        self.coming_in = LinkList("Coming in")
        self.going_out = LinkList("Going out")
        line = QFrame()
        line.setObjectName("details_line")
        line.setFixedHeight(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.DETAILS_GAP)
        layout.addWidget(line)
        for one in (self.coming_in, self.going_out):
            layout.addWidget(one)
            one.element_requested.connect(self.element_requested)
            one.removal_requested.connect(self.removal_requested)
            one.keyboard_left.connect(self.keyboard_left)
            one.keyboard_moved.connect(self.keyboard_moved)
            one.pressed.connect(lambda: self._second_press.wait_in(self.window().windowHandle()))
        self._second_press = _SecondPress(self)

    def show_element(self, graph: ModelGraph, element: ElementBase) -> bool:
        """Show its links as they are now. Returns whether the Tab key has other rows to go through."""
        is_other = self.coming_in.show_lines(lines_in(graph, element))
        return self.going_out.show_lines(lines_out(graph, element)) or is_other

    def in_tab_order(self) -> list[QWidget]:
        """What the Tab key goes to, row by row. A line in place of the rows has its place there too."""
        return [part for one in (self.coming_in, self.going_out)
                for part in ([part for row in one.rows for part in (row.other, row.remove)] or [one.nothing])]
