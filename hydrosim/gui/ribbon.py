"""
The tabs at the top of the window, with the buttons of the current tab below them. They show the
commands that they are given, and know nothing of the model.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFontMetrics, QPainter, QPainterPath
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMenu, QTabBar, QToolButton, QWidget

from hydrosim.gui import icons
from hydrosim.gui.styles import theme
from hydrosim.gui.styles.theme import TAB_ROW_HEIGHT, TABS_HEIGHT

_MARGIN    = 8      # at both ends of the row
_LINE_ROOM = 13     # between two groups, with a line of 1 px in the middle
_LINE_TOP  = 10     # from the edge of the row to the line, and again below it
_LEAST     = 48     # the width of a button with a short word


@dataclass(frozen=True)
class Group:
    """
    Buttons of a tab that belong together, between two thin lines.

    An item is an action, which gets a button, or a widget of its own. The widget has an attribute
    `action`, a QAction with the word and the icon of the widget: it stands for the widget in a
    menu where that does not fit, and triggering it does the same as a click on the widget. A
    RibbonButton has one, and is a base for widgets that look like the other buttons.

    An action with a menu opens the menu. One that can be switched on and off (`isCheckable`) is
    switched by a click, and opens its menu by the arrow beside it.

    `folds_into` names an icon, and `colour` is the one that it gets. Where the tab does not fit,
    the group becomes one button with this icon, its name and a menu, unless it has only one item
    or would not get narrower.
    """
    name:       str
    items:      tuple[QAction | QWidget, ...]
    folds_into: str = ""
    colour:     str = theme.TEXT_PRIMARY


class RibbonButton(QToolButton):
    """An action as a button: its icon above its word or, if it is `bare`, the icon alone."""

    def __init__(self, action: QAction, bare: bool = False):
        super().__init__()
        self.action = action
        self._bare  = bare
        self.setFont(theme.font(11))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)    # a click leaves the keyboard where it is
        self.setIconSize(QSize(18, 18) if bare else QSize(20, 20))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if bare
                                else Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setDefaultAction(action)
        self._show_menu_of_action()

    def sizeHint(self) -> QSize:
        if self._bare:
            return QSize(30, 26)
        return super().sizeHint().expandedTo(QSize(_LEAST, 0))

    def actionEvent(self, event) -> None:
        super().actionEvent(event)
        if event.type() == QEvent.Type.ActionChanged:
            self._show_menu_of_action()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Down and self.action.menu() is not None:
            self.showMenu()     # the arrow of its own can only be clicked in Qt
        else:
            super().keyPressEvent(event)

    def _show_menu_of_action(self) -> None:
        """Whether there is an arrow, and what a click does. The style sheet leaves room for the arrow."""
        Mode = QToolButton.ToolButtonPopupMode
        if self.action.menu() is None:
            mode, arrow = Mode.DelayedPopup, "none"
        elif self.action.isCheckable():
            mode, arrow = Mode.MenuButtonPopup, "beside"
        else:
            mode, arrow = Mode.InstantPopup, "part"
        self.setPopupMode(mode)
        if arrow != self.property("arrow"):
            self.setProperty("arrow", arrow)
            self.style().unpolish(self)
            self.style().polish(self)
            self.updateGeometry()


class RunButton(QToolButton):
    """
    Run or, during a run, Stop with a line at its lower edge that grows. It is one button of one
    width, so that nothing moves when a run begins or ends. A press counts for the action that the
    button had then: if it changes before the button is let go, nothing happens.
    """

    def __init__(self, run: QAction, stop: QAction):
        super().__init__()
        self._run  = run
        self._stop = stop
        self._icons = {run: icons.icon("run", theme.ON_ACCENT), stop: icons.icon("stop", theme.ERR_DARK)}
        self._fraction: float | None = None
        self._pressed_on: QAction | None = None     # what the last press of the mouse was for
        self._press_counts = False
        self.setFont(theme.font(13, bold=True))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setIconSize(QSize(16, 16))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._show(run)

    def set_progress(self, fraction: float | None) -> None:
        self._fraction = None if fraction is None else max(0.0, min(1.0, fraction))
        action = self._run if fraction is None else self._stop
        if action is not self.defaultAction():
            self._show(action)
        self.update()

    def sizeHint(self) -> QSize:
        letters = self.fontMetrics()
        widest  = max(letters.horizontalAdvance(action.text()) for action in (self._run, self._stop))
        return QSize(super().sizeHint().width() - letters.horizontalAdvance(self.text()) + widest, 26)

    def actionEvent(self, event) -> None:
        super().actionEvent(event)
        if event.type() == QEvent.Type.ActionChanged:
            self.setIcon(self._icons[self.defaultAction()])     # Qt has taken the dark one of the action

    def mousePressEvent(self, event) -> None:
        self._pressed_on   = self.defaultAction()
        self._press_counts = True
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press_counts:      # else Qt would take the button as pressed again
            super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        """
        The second click of a double click counts only if both are on Run. After a click on Run the
        button is Stop, and after one on Stop it is Run, which is not what the user means.
        """
        if self._pressed_on is self._run and self.defaultAction() is self._run:
            super().mouseDoubleClickEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._fraction:
            return
        inside = QPainterPath()
        inside.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 5, 5)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(inside)
        line = QRectF(0, self.height() - 4, self._fraction * self.width(), 3)
        painter.fillRect(line, QColor(theme.ERR_DARK if self.isEnabled() else theme.TEXT_TERTIARY))

    def _show(self, action: QAction) -> None:
        self._press_counts = False
        self.setDown(False)
        for before in self.actions():       # Qt would make a menu of two actions
            self.removeAction(before)
        self.setDefaultAction(action)
        self.setIcon(self._icons[action])
        self.setProperty("running", action is self._stop)
        self.style().unpolish(self)
        self.style().polish(self)


class RibbonTabs(QTabBar):
    """The names of the tabs, with a line under the current one."""

    pressed        = pyqtSignal()       # the mouse, on any tab
    double_pressed = pyqtSignal()       # after `pressed`
    chosen         = pyqtSignal()       # Enter or the space bar on the current tab

    def __init__(self, names: Sequence[str]):
        super().__init__()
        self.setFont(theme.font(13))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(False)
        for name in names:
            self.addTab(name)

    def tabSizeHint(self, index: int) -> QSize:
        """With room for bold letters, so that the names stay where they are when one is chosen."""
        letters = QFontMetrics(theme.font(13, bold=True))
        return QSize(letters.horizontalAdvance(self.tabText(index)) + 24, TABS_HEIGHT)

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.tabAt(event.position().toPoint()) >= 0:
            self.pressed.emit()

    def mouseDoubleClickEvent(self, event) -> None:
        # Not by the signal of Qt, after which the same click counts as a press once more
        if event.button() == Qt.MouseButton.LeftButton and self.tabAt(event.position().toPoint()) >= 0:
            self.double_pressed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.chosen.emit()
        else:
            super().keyPressEvent(event)


class SwitchMenu(QMenu):
    """
    The menu of an action that can also be switched by itself, for its place in another menu. An
    entry with a menu does nothing by itself in Qt, so here the action is the first one in its own.
    """

    def __init__(self, action: QAction, parent: QWidget):
        super().__init__(parent)
        self._action = action
        self._switch = QAction(parent)      # not of this menu, which deletes its own ones in clear()
        self._switch.triggered.connect(action.trigger)
        self.setToolTipsVisible(True)
        self.aboutToShow.connect(self._fill)
        action.changed.connect(self._follow)
        self._follow()

    def _follow(self) -> None:
        self.setIcon(self._action.icon())
        for shown in (self.menuAction(), self._switch):
            shown.setText(self._action.text())
            shown.setToolTip(self._action.toolTip())
            shown.setEnabled(self._action.isEnabled())
        self._switch.setCheckable(True)
        self._switch.setChecked(self._action.isChecked())

    def _fill(self) -> None:
        self.clear()
        self.addAction(self._switch)
        self.addSeparator()
        self.addActions(self._action.menu().actions())


class TabRow(QWidget):
    """The buttons of one tab. What does not fit into the width stands in menus."""

    def __init__(self, groups: Sequence[Group], parent: QWidget):
        super().__init__(parent)
        self._groups: list[tuple[list[QWidget], RibbonButton | None]] = []    # items, folded
        self._away:   list[list[QWidget]] = []      # what is in More, by group
        self._lines:  list[int] = []
        self._switch_menus: dict[QAction, SwitchMenu] = {}
        for group in groups:
            items = [item if isinstance(item, QWidget) else RibbonButton(item) for item in group.items]
            self._groups.append((items, self._folded(group, items) if group.folds_into else None))
        menu = self._menu("More", "more")
        menu.aboutToShow.connect(self._fill_more)
        self._more = RibbonButton(menu.menuAction())
        self.widgets = [widget for items, folded in self._groups for widget in (*items, folded) if widget]
        self.widgets.append(self._more)
        for widget in self.widgets:
            widget.setParent(self)

    def arrange(self) -> None:
        """
        Fill the width that the row has. First the groups that can fold do so, from the right, and
        then the last buttons go into More.
        """
        shown = [list(items) for items, _ in self._groups]
        away: list[list[QWidget]] = [[] for _ in shown]
        for number in reversed(range(len(shown))):
            if self._width_of(shown) <= self.width():
                break
            folded = self._groups[number][1]
            if folded is not None and self._width_of([[folded]]) < self._width_of([shown[number]]):
                shown[number] = [folded]
        for number in reversed(range(len(shown))):
            while shown[number] and self._width_of([*shown, self._more_of(away)]) > self.width():
                away[number].insert(0, shown[number].pop())
        self._away = away
        self._place([*shown, self._more_of(away)])

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:       # a button needs more or less room than before
            self.arrange()
        return super().event(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        for x in self._lines:
            painter.fillRect(x, _LINE_TOP, 1, self.height() - 1 - 2 * _LINE_TOP, QColor(theme.BORDER_SUBTLE))

    def _more_of(self, away: list[list[QWidget]]) -> list[QWidget]:
        return [self._more] if any(away) else []

    @staticmethod
    def _width_of(groups: list[list[QWidget]]) -> int:
        """What these groups need, one that is empty nothing."""
        widths = [sum(widget.sizeHint().width() for widget in group) for group in groups if group]
        return 2 * _MARGIN + sum(widths) + _LINE_ROOM * (len(widths) - 1)

    def _place(self, groups: list[list[QWidget]]) -> None:
        x, lines = _MARGIN, []
        for group in filter(None, groups):
            if x > _MARGIN:
                lines.append(x + _LINE_ROOM // 2)
                x += _LINE_ROOM
            for widget in group:
                width = widget.sizeHint().width()
                widget.setGeometry(x, 2, width, self.height() - 5)      # 1 px is the line below the row
                x += width
        shown = {widget for group in groups for widget in group}
        for widget in self.widgets:
            widget.setVisible(widget in shown)
        self._lines = lines
        self.update()

    # ── Menus ─────────────────────────────────────────────────────────────────

    def _menu(self, name: str, icon: str, colour: str = theme.TEXT_PRIMARY) -> QMenu:
        menu = QMenu(name, self)
        menu.setIcon(icons.icon(icon, colour))
        menu.setToolTipsVisible(True)       # with the reason of what is off
        return menu

    def _folded(self, group: Group, items: list[QWidget]) -> RibbonButton | None:
        """The button with the menu that a group becomes."""
        if len(items) < 2:
            return None
        menu = self._menu(group.name, group.folds_into, group.colour)
        for item in items:
            self._add(menu, item.action)
        menu.menuAction().setToolTip(f"{group.name}\n{', '.join(item.action.text() for item in items)}")
        return RibbonButton(menu.menuAction())

    def _fill_more(self) -> None:
        menu = self._more.action.menu()
        menu.clear()
        for group in filter(None, self._away):
            if not menu.isEmpty():
                menu.addSeparator()
            for widget in group:
                self._add(menu, widget.action)

    def _add(self, menu: QMenu, action: QAction) -> None:
        if action.menu() is None or not action.isCheckable():
            menu.addAction(action)
            return
        if action not in self._switch_menus:
            self._switch_menus[action] = SwitchMenu(action, self)
        menu.addMenu(self._switch_menus[action])


class Ribbon(QWidget):
    """
    The logo, the tabs and, on the right, what can always be reached: the actions of `always` as
    icons, and Run or Stop. Below them are the buttons of the current tab, which a double click on
    a tab hides and a click brings back.

    `keyboard_left` says that the button with the keyboard went off or was hidden. Whoever hears it
    takes the keyboard: the next button must not get it, or a key that is pressed twice would run
    that command too.
    """

    row_toggled   = pyqtSignal(bool)
    keyboard_left = pyqtSignal()

    def __init__(self, tabs: Mapping[str, Sequence[Group]], always: Sequence[QAction],
                 run: QAction, stop: QAction):
        super().__init__()
        self._row_shown = True
        self._shown_before_click = True
        self._names = list(tabs)
        self._tabs  = RibbonTabs(self._names)
        self._rows  = {name: TabRow(groups, self) for name, groups in tabs.items()}
        self._run   = RunButton(run, stop)

        logo = QLabel()
        logo.setPixmap(icons.logo(18))
        self._top = QWidget(self)
        layout = QHBoxLayout(self._top)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(4)
        layout.addWidget(logo)
        layout.addSpacing(8)
        layout.addWidget(self._tabs)
        layout.addStretch()
        bare = [RibbonButton(action, bare=True) for action in always]
        for button in bare:
            layout.addWidget(button)
        layout.addSpacing(6)
        layout.addWidget(self._run)

        # The Tab key goes from the tabs to the row below them, and then to the right end above it
        in_rows = [widget for row in self._rows.values() for widget in row.widgets]
        order   = [self._tabs, *in_rows, *bare, self._run]
        for before, after in pairwise(order):
            QWidget.setTabOrder(before, after)

        self._tabs.currentChanged.connect(self._show_row)
        self._tabs.pressed.connect(self._on_tab_pressed)
        self._tabs.double_pressed.connect(lambda: self.set_row_shown(not self._shown_before_click))
        self._tabs.chosen.connect(lambda: self.set_row_shown(not self._row_shown))
        self._show_row()

    @property
    def current(self) -> str:
        """The name of the tab whose buttons are shown."""
        return self._names[self._tabs.currentIndex()]

    def show_tab(self, name: str) -> None:
        self._tabs.setCurrentIndex(self._names.index(name))

    @property
    def row_shown(self) -> bool:
        return self._row_shown

    def set_row_shown(self, on: bool) -> None:
        if on == self._row_shown:
            return
        self._row_shown = on
        self._show_row()
        self.row_toggled.emit(on)

    def set_progress(self, fraction: float | None) -> None:
        """
        How much of a run is done, from 0 to 1, or None if there is no run.

        The action that the button gets must be on by then, and the other one goes off afterwards,
        because Qt takes the keyboard from a button that is off. When a run begins: Stop on,
        set_progress(0.0), Run off. When it ends: Run on, set_progress(None), Stop off.
        """
        self._run.set_progress(fraction)

    def minimumSizeHint(self) -> QSize:
        """The row fits into any width, so only what is above it counts."""
        return QSize(self._top.minimumSizeHint().width(), self.minimumHeight())

    def sizeHint(self) -> QSize:
        return self.minimumSizeHint()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._top.setGeometry(0, 0, self.width(), TABS_HEIGHT)
        self._show_row()

    def focusNextPrevChild(self, forward: bool) -> bool:
        """Qt asks for the next widget after a Tab key, and also when the one with the keyboard cannot keep it."""
        holder = self.window().focusWidget()
        if holder is None or (holder.isEnabled() and holder.isVisible()):
            return super().focusNextPrevChild(forward)
        self.keyboard_left.emit()
        return self.window().focusWidget() is not holder

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.PANEL_BG))
        for bottom in (TABS_HEIGHT, TABS_HEIGHT + TAB_ROW_HEIGHT):
            painter.fillRect(0, bottom - 1, self.width(), 1, QColor(theme.BORDER_SUBTLE))

    def _show_row(self) -> None:
        """
        Show the buttons of the current tab. They are told their width here, because Qt tells a
        hidden widget nothing.
        """
        self.setFixedHeight(TABS_HEIGHT + TAB_ROW_HEIGHT * self._row_shown)
        for name, row in self._rows.items():
            if name != self.current:
                row.hide()
        row = self._rows[self.current]
        row.setGeometry(0, TABS_HEIGHT, self.width(), TAB_ROW_HEIGHT)
        row.arrange()
        row.setVisible(self._row_shown)

    def _on_tab_pressed(self) -> None:
        """A double click begins with a click, which has shown the row if it was hidden."""
        self._shown_before_click = self._row_shown
        self.set_row_shown(True)
