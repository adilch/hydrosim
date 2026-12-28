"""
The panel at the right of the canvas. It shows the model as a whole, the one element that is
selected, or how much is selected. It sets the values of an element itself, and says so; other
changes the window makes.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time, timedelta
from itertools import pairwise

from PyQt6.QtCore import QCoreApplication, QEvent, QLocale, QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget,
)

from hydrosim.gui import catalogue
from hydrosim.gui.bottom_line import ShortenedText, time_text
from hydrosim.gui.details_links import ElementLinks
from hydrosim.gui.details_problems import PageProblems, rows_by_element
from hydrosim.gui.dialogs import PanelButton
from hydrosim.gui.dialogs.field_form import FieldForm, LabelledBox
from hydrosim.gui.dialogs.formula_box import FormulaWindow
from hydrosim.gui.dialogs.growing_box import GrowingBox, make_room
from hydrosim.gui.dialogs.table_window import TableWindow
from hydrosim.gui.keyboard import LeavesKeyboard, ends_typing, is_undo_of_window
from hydrosim.gui.problem_list import Row
from hydrosim.gui.styles import theme
from hydrosim.model import editing
from hydrosim.model.base import ElementBase, SimulationSettings
from hydrosim.model.fields import number_text
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Problem
from hydrosim.model.validator import ModelValidator


def period_text(settings: SimulationSettings) -> str:
    """From the start to the end of a run: "Day 0 to day 365", or "1 July 2020 to 1 July 2021" with a calendar."""
    if settings.time_mode == "calendar" and settings.start_date is not None:
        try:
            return " to ".join(_date_text(settings, day) for day in (settings.exact_start, settings.exact_end))
        except OverflowError:       # after the year 9999 there are no dates
            pass
    return f"Day {number_text(settings.start_time)} to day {number_text(settings.end_time)}"


def _date_text(settings: SimulationSettings, day: float) -> str:
    """The date of a day of the run, with the time where a day does not begin."""
    exact  = datetime.combine(settings.start_date, time()) + timedelta(days=day, seconds=30)
    minute = exact.replace(second=0, microsecond=0)
    return QLocale.c().toString(minute.date(), "d MMMM yyyy") + ("" if minute.time() == time() else f", {minute:%H:%M}")


def selection_text(elements: int, links: int) -> str:
    """"3 elements and 2 links selected"."""
    counts = [f"{count:,} {word}{'' if count == 1 else 's'}"
              for count, word in ((elements, "element"), (links, "link")) if count]
    return f"{' and '.join(counts)} selected"


class DescriptionBox(GrowingBox):
    """
    The description of the model or of an element, in a box that is as high as its text needs, within limits. It is
    `described` when the user presses Enter or leaves the box, if the text is another one then.
    """

    described = pyqtSignal(str)

    def __init__(self):
        super().__init__(rows=(1, theme.DETAILS_TEXT_ROWS))
        self._given = ""        # what the model has
        self._shown = ""        # the same as the box writes it, which knows only one kind of line end
        self.setFont(theme.font(13))
        self.setAccessibleName("Description")

    def show_text(self, text: str, drop_typed: bool = False) -> None:
        """
        Show what the model has. What is being typed stays, unless the model has got another text or
        it is to be dropped.
        """
        if drop_typed or text != self._given:
            self._given = text
            self.put_back()

    def put_back(self) -> None:
        """Show what the model has, in place of what is typed."""
        self.setPlainText(self._given)
        self._shown = self.toPlainText()

    def set_typed(self) -> None:
        """Set what is typed, if it is another text than the model has."""
        text = self.toPlainText()
        self.document().clearUndoRedoStacks()       # from now on it is a step of the model
        if text != self._shown:
            self._given = self._shown = text
            self.described.emit(text)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.set_typed()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if ends_typing(event):
            self.set_typed()


class ElementValues(QWidget):
    """
    The name, the description and the values of one element. Each is set in the model when the user
    has finished it, and `edited` says so. One that is not allowed stays in its box, in red.
    """

    edited           = pyqtSignal(list, str)    # as in DetailsPanel
    table_requested  = pyqtSignal(str)          # as in FieldForm
    larger_requested = pyqtSignal(str)          # as in FieldForm

    def __init__(self, graph: ModelGraph, element: ElementBase):
        super().__init__()
        self._graph, self._element = graph, element
        self.name_box = QLineEdit()
        self.name_box.setProperty("compact", True)
        self.name_box.setAccessibleName("Name")
        self.name_box.installEventFilter(self)
        self.name_row = LabelledBox("Name", self.name_box)
        self._show_name(element.name)
        self.description_box = DescriptionBox()
        self.description_box.show_text(element.description)
        self.description_box.described.connect(self._set_description)
        self.form = FieldForm(element, graph)
        self.form.committed.connect(self._set_value)
        self.form.table_requested.connect(self.table_requested)
        self.form.larger_requested.connect(self.larger_requested)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.FORM_FIELD_GAP)
        for part in (self.name_row, LabelledBox("Description", self.description_box), self.form):
            layout.addWidget(part)
        self.description_box.textChanged.connect(layout.activate)

    @property
    def element(self) -> ElementBase:
        return self._element

    def is_for(self, element_id: str) -> bool:
        return self._element.id == element_id

    def is_of(self, element: ElementBase) -> bool:
        """Whether it has the boxes for this element. An undo makes another object of the same one."""
        return (element.id, type(element)) == (self._element.id, type(self._element))

    def show_element(self, graph: ModelGraph, element: ElementBase) -> None:
        """
        Show what the element has now. What is typed or refused stays, but not if the model was
        put in place of another one, as by an undo.
        """
        is_other = graph is not self._graph
        self._graph, self._element = graph, element
        if is_other or element.name != self._shown_name:
            self._show_name(element.name)
        elif self._name_is_refused:
            self.name_row.show_reason(self._name_problem())
        self.description_box.show_text(element.description, drop_typed=is_other)
        self.form.show_element(element, graph, drop_typed=is_other)

    def has_field(self, widget: QWidget) -> bool:
        """Whether the user can type or choose something there. The button of a table is a command."""
        return self.isAncestorOf(widget) and not isinstance(widget, PanelButton)

    def edit_table(self, key: str = "") -> None:
        """Open the window of a table, or of the first one if there is no key. Nothing is done without any."""
        if not self._is_there():
            return
        tables = [field for field in self._element.present_fields()
                  if field.kind == "table" and self._element.applies(field) and key in ("", field.key)]
        if not tables:
            return
        window = TableWindow(self._element, tables[0], self._graph, self.window())
        is_ok  = bool(window.exec())
        if is_ok and window.is_changed:
            self.edited.emit(window.removed_links, "")
        self.form.button_of(tables[0].key).setFocus()
        window.deleteLater()

    def edit_formula(self, key: str) -> None:
        """Open the window of a formula, with what is typed in its box. Cancel leaves that there."""
        if not self._is_there():
            return
        box    = self.form.formula_box()
        window = FormulaWindow(self._element, self._graph, self.window(), typed=box.text())
        is_ok  = bool(window.exec())
        if is_ok and window.is_changed:
            self.edited.emit(window.removed_links, "")
        elif is_ok:
            self.form.put_back(key)
        box.setFocus()
        window.deleteLater()

    def unset_formula(self) -> str | None:
        """What is typed in the box of a formula and not set, or None."""
        box = self.form.formula_box()
        return box.text() if box and self.form.is_new(self.form.key_of(box)) else None

    def set_typed(self, box: QWidget) -> None:
        """Set what is typed in this box, as if the user left it."""
        if box is self.name_box:
            self._set_name()
        elif box is self.description_box:
            self.description_box.set_typed()
        else:
            self._set_value(self.form.key_of(box))

    def put_back(self, box: QWidget) -> None:
        """Show what the element has, in place of what is typed or refused in this box."""
        if box is self.name_box:
            self._show_name(self._element.name)
        elif box is self.description_box:
            self.description_box.put_back()
        else:
            self.form.put_back(self.form.key_of(box))

    def let_go(self) -> None:
        """Set nothing more, as something else is shown."""
        self._graph = None

    def in_tab_order(self) -> list[QWidget]:
        """The boxes that the Tab key goes to."""
        return [part for part in self.findChildren(QWidget)
                if part.focusPolicy() & Qt.FocusPolicy.TabFocus and part.focusProxy() is None
                and part.window() is self.window()]

    def _is_there(self) -> bool:
        """The element can be gone from the model while its boxes still are there."""
        return self._graph is not None and self._element.id in self._graph.elements

    def eventFilter(self, box: QWidget, event: QEvent) -> bool:
        if is_undo_of_window(event, self.name_box):
            event.ignore()
            return True
        if ends_typing(event):
            self._set_name()
        return super().eventFilter(box, event)

    def _show_name(self, name: str) -> None:
        self._shown_name = name
        self.name_box.setText(name)
        self.name_box.setCursorPosition(0)      # the start of a long one
        self.name_row.show_reason("")
        self._name_is_refused = False           # as typed when it was finished last

    def _name_problem(self) -> str:
        return editing.name_problem(self._graph, self.name_box.text().strip(), self._element.id)

    def _set_name(self) -> None:
        if not self._is_there():
            return
        old, new = self._element.name, self.name_box.text()
        if new.strip() == old:
            self._show_name(old)
            return
        problem = self._name_problem()
        if problem:
            self._name_is_refused = True
            self.name_row.show_reason(problem)
        else:
            self.edited.emit(editing.rename(self._graph, self._element.id, new.strip()), old)

    def _set_description(self, description: str) -> None:
        if self._is_there():
            editing.describe(self._graph, self._element.id, description)
            self.edited.emit([], "")

    def _set_value(self, key: str) -> None:
        if not self._is_there():
            return
        if not self.form.is_new(key):
            self.form.put_back(key)
            return
        values = {key: self.form.value(key)}
        try:
            removed_links = editing.set_parameters(self._graph, self._element.id, values)
        except editing.EditError:       # whose text begins with the name of the element
            self.form.show_reason(key, editing.parameters_problem(self._graph, self._element.id, values))
        else:
            self.edited.emit(removed_links, "")


class DetailsPanel(LeavesKeyboard):
    """
    What is selected, or the model if nothing is. Each has a page of its own, of which one is shown.
    What does not fit into the height scrolls.

    What is typed belongs to what is shown. It is set before anything else is shown, and
    apply_pending() sets it before the window does anything else. Only another model, or another
    state of the same one after an undo, drops it.
    """

    edited                 = pyqtSignal(list, str)  # the links that went with a change, and the old name after a rename
    description_edited     = pyqtSignal(str)        # of the model
    element_requested      = pyqtSignal(str)        # show this element
    link_removal_requested = pyqtSignal(str)        # the id of a link

    def __init__(self, copy: QAction, delete: QAction, run_settings: QAction, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(theme.DETAILS_W_MIN)
        self.setMaximumWidth(theme.DETAILS_W_MAX)
        self._graph: ModelGraph | None = None       # of the model that is shown
        self._is_setting = False                    # what is typed
        self._problems: dict[str | None, list[Row]] = {}    # as rows_by_element() gives them

        self._model_page     = self._build_model_page(run_settings)
        self._element_page   = self._build_element_page()
        self._selection_page = self._build_selection_page(copy, delete)

        pages = QWidget()
        pages.setObjectName("details_pages")
        in_pages = QVBoxLayout(pages)
        in_pages.setContentsMargins(*[theme.DETAILS_MARGIN] * 4)
        for page in (self._model_page, self._element_page, self._selection_page):
            page.hide()
            in_pages.addWidget(page)
        in_pages.addStretch()

        self._scroll = scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidgetResizable(True)
        scroll.setWidget(pages)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 0, 0, 0)       # the line at the left
        layout.addWidget(scroll)

    # ── The pages ─────────────────────────────────────────────────────────────

    def _build_model_page(self, run_settings: QAction) -> QWidget:
        page, layout = self._page()
        self._name = ShortenedText(theme.TEXT_PRIMARY, bold=True, least=48, size=14)
        self._description = DescriptionBox()
        self._description.described.connect(self.description_edited)
        self._period   = self._value()
        self._step     = self._value()
        self._settings = PanelButton(run_settings)
        layout.addWidget(self._name)
        self._of_the_model = PageProblems()
        layout.addWidget(self._of_the_model)
        for label, shown in (("Description", self._description), ("Run period", self._period),
                             ("Time step", self._step)):
            layout.addLayout(self._labelled(label, shown))
        layout.addWidget(self._settings, alignment=Qt.AlignmentFlag.AlignLeft)
        self._description.textChanged.connect(layout.activate)     # at once, or the page is too low for a moment
        return page

    def _build_element_page(self) -> QWidget:
        page, layout = self._page()
        self._tile = QLabel()
        self._tile.setFixedSize(theme.DETAILS_TILE, theme.DETAILS_TILE)
        self._tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._element_name = ShortenedText(theme.TEXT_PRIMARY, bold=True, least=48, size=14)
        self._kind         = ShortenedText(least=48, size=12)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self._element_name)
        texts.addWidget(self._kind)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(self._tile)
        head.addLayout(texts, stretch=1)
        layout.addLayout(head)
        self._of_the_element = PageProblems()
        layout.addWidget(self._of_the_element)
        self._values: ElementValues | None = None       # those of the element that is shown, above its links
        self._links = ElementLinks()
        self._links.element_requested.connect(self.element_requested)
        self._links.removal_requested.connect(self.link_removal_requested)
        self._links.keyboard_left.connect(self.keyboard_left)
        self._links.keyboard_moved.connect(lambda part: self._scroll.ensureWidgetVisible(part))
        layout.addWidget(self._links)
        return page

    def _build_selection_page(self, copy: QAction, delete: QAction) -> QWidget:
        page, layout = self._page()
        self._how_many = QLabel()
        self._how_many.setFont(theme.font(14, bold=True))
        self._how_many.setWordWrap(True)
        self._copy   = PanelButton(copy)
        self._delete = PanelButton(delete)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self._copy)
        buttons.addWidget(self._delete)
        buttons.addStretch()
        layout.addWidget(self._how_many)
        layout.addLayout(buttons)
        return page

    @staticmethod
    def _page() -> tuple[QWidget, QVBoxLayout]:
        page   = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.DETAILS_GAP)
        return page, layout

    @staticmethod
    def _value() -> QLabel:
        value = QLabel()
        value.setFont(theme.font(13))
        value.setWordWrap(True)
        return value

    @staticmethod
    def _labelled(text: str, shown: QWidget) -> QVBoxLayout:
        """A value with its label above it."""
        label = QLabel(text)
        label.setFont(theme.font(12))
        label.setStyleSheet(f"color: {theme.TEXT_SECONDARY};")
        both = QVBoxLayout()
        both.setSpacing(theme.DETAILS_LABEL_GAP)
        both.addWidget(label)
        both.addWidget(shown)
        return both

    # ── What they show ────────────────────────────────────────────────────────

    def show_model(self, graph: ModelGraph, settings: SimulationSettings, name: str, description: str,
                   element_ids: Sequence[str], link_ids: Sequence[str]) -> None:
        """
        Show the model as it is now, with these elements and links selected. To call after every
        change of any of them. `name` is that of the model.
        """
        element = graph.get_element(element_ids[0]) if len(element_ids) == 1 and not link_ids else None
        if element:
            page = self._element_page
        else:
            page = self._selection_page if element_ids or link_ids else self._model_page
        is_other_model = graph is not self._graph
        if not is_other_model and not self._is_shown(page, element):
            self.apply_pending()
            if self._is_shown(page, element):
                return      # the window has shown the change, and with it what is selected now
        self._graph = graph
        self._description.show_text(description, drop_typed=is_other_model)
        shown_before = self._values
        old = self._show_values(graph, element)
        if element and (self._links.show_element(graph, element) or self._values is not shown_before):
            self._set_tab_order()
        self._show_own_problems(element)
        if page is self._model_page:
            self._name.show_text(name)
            self._period.setText(period_text(settings))
            self._step.setText(time_text(settings.dt, settings.n_steps, ModelValidator(graph).number_of_runs(settings)))
        elif element:
            self._show_head(element)
        else:
            self._how_many.setText(selection_text(len(element_ids), len(link_ids)))
        self._turn_to(page)
        if old:
            old.hide()
            old.deleteLater()
        for links in (self._links.coming_in, self._links.going_out):
            make_room(links)        # or the bar is there for a moment, for the rows of the element before

    def show_problems(self, problems: Sequence[Problem]) -> None:
        """
        Show those of what is selected, now and after the selection changes. To call with all that
        count now, after show_model(): an element has the name in them that it has in the panel.
        After a rename they have the new one with the next check. The box that has the keyboard
        stays in sight, if it was.
        """
        box = self._field_with_keyboard()
        was_in_sight = box is not None and self._out_of_sight(box) == 0
        self._problems = rows_by_element(problems, self._graph)
        self._show_own_problems(self._values.element if self._values else None)
        if was_in_sight:
            bar = self._scroll.verticalScrollBar()
            bar.setValue(bar.value() + self._out_of_sight(box))

    def _out_of_sight(self, box: QWidget) -> int:
        """How far the page has to scroll until all of a box can be seen, upwards if below 0."""
        QCoreApplication.sendEvent(self._scroll, QEvent(QEvent.Type.LayoutRequest))    # else the page has its old height
        view  = self._scroll.viewport()
        above = box.mapTo(view, QPoint()).y()
        below = above + box.height() - view.height()
        return above if above < 0 else max(0, min(above, below))

    def _show_own_problems(self, element: ElementBase | None) -> None:
        """Those of the element that is shown, and on the page of the model those of no element."""
        self._of_the_model.show_rows(self._problems.get(None, []))
        self._of_the_element.show_rows(self._problems.get(element.id, []) if element else [])

    def _is_shown(self, page: QWidget, element: ElementBase | None) -> bool:
        """Whether the panel shows this page already, and on it this element."""
        return not page.isHidden() and (element is None or self._values.is_of(element))

    def _show_values(self, graph: ModelGraph, element: ElementBase | None) -> ElementValues | None:
        """Show the values of an element, or none. Returns the boxes of the last one, if they have to go."""
        old = self._values
        if old and element and old.is_of(element):
            old.show_element(graph, element)
            return None
        if old:
            old.let_go()
        self._values = None
        if element:
            self._values = ElementValues(graph, element)
            self._values.edited.connect(self.edited)
            self._values.table_requested.connect(self._open_table)
            self._values.larger_requested.connect(self._open_formula)
            in_page = self._element_page.layout()
            in_page.insertWidget(in_page.indexOf(self._links), self._values)
            self._scroll.verticalScrollBar().setValue(0)
        return old

    def _set_tab_order(self) -> None:
        """The Tab key goes through the values of the element, then through its links."""
        parts = [*self._values.in_tab_order(), *self._links.in_tab_order()]
        # Qt gives no place to a part that the key does not stop at, and from which it has to go on
        passed_over = [part for part in parts if part.focusPolicy() == Qt.FocusPolicy.NoFocus]
        for part in passed_over:
            part.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        for before, part in pairwise([self._settings, *parts]):
            self.setTabOrder(before, part)
        for part in passed_over:
            part.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    # ── To begin with ─────────────────────────────────────────────────────────

    def edit_name(self) -> None:
        """
        Put the keyboard into the name of the element that is shown, with the whole name selected, so
        that typing takes its place. Nothing is done if no single element is shown.
        """
        if self._values:
            self._scroll.verticalScrollBar().setValue(0)
            self._values.name_box.setFocus()
            self._values.name_box.selectAll()

    # ── Tables and formulas ───────────────────────────────────────────────────

    def open_table(self) -> None:
        """
        Open the first table of the element that is shown in a window of its own. Nothing is done if it
        has none, or if no single element is shown.
        """
        self._open_table()

    def _open_table(self, key: str = "") -> None:
        self.apply_pending()        # it is a command
        if self._values:
            self._values.edit_table(key)

    def _open_formula(self, key: str) -> None:
        holder = self._field_with_keyboard()
        if holder is None or not self._values.form.formula_box().isAncestorOf(holder):
            self.apply_pending()        # what is typed in the formula itself goes into the window
        self._values.edit_formula(key)

    def unset_formula(self, element_id: str) -> str | None:
        """What is typed as the formula of this element and not set. None if there is nothing, or if it is not shown."""
        return self._values.unset_formula() if self._values and self._values.is_for(element_id) else None

    def insert_into_formula(self, names: str) -> None:
        """
        Put a name into the formula of the element that is shown, where the cursor was last. The user
        goes on there, and nothing is set before that is finished.
        """
        box = self._values.form.formula_box()
        box.insert(names)
        box.setFocus()
        self._scroll.ensureWidgetVisible(box)

    # ── What is typed ─────────────────────────────────────────────────────────

    def apply_pending(self) -> None:
        """
        Set what is typed in the field that has the keyboard, as if the user left it. If it is not
        allowed, the model stays as it is and the field gets red.
        """
        box = self._field_with_keyboard()
        if box is None or self._is_setting:     # the window shows the change before that is over
            return
        self._is_setting = True
        try:
            if box is self._description:
                box.set_typed()
            else:
                self._values.set_typed(box)
        finally:
            self._is_setting = False

    def _field_with_keyboard(self) -> QWidget | None:
        """Also while a menu, a dialog or another program is in front, which gives the keyboard back."""
        holder = self.window().focusWidget()
        is_field = holder is self._description or (
            holder is not None and self._values is not None and self._values.has_field(holder))
        return holder if is_field else None

    def event(self, event: QEvent) -> bool:
        # During a run Escape is the key of Stop. In a field it is about the field
        if (event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape
                and self._field_with_keyboard() is not None):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        box = self._field_with_keyboard() if event.key() == Qt.Key.Key_Escape else None
        if box is None:
            super().keyPressEvent(event)
            return
        if box is self._description:
            box.put_back()
        else:
            self._values.put_back(box)
        self.keyboard_left.emit()

    def _show_head(self, element: ElementBase) -> None:
        entry = catalogue.entry(type(element).__name__)
        self._tile.setPixmap(entry.pixmap(theme.DETAILS_ICON))
        self._tile.setStyleSheet(f"background: {theme.ICON_BG[element.category.value]}; "
                                 f"border-radius: {theme.DETAILS_TILE_R}px;")
        self._element_name.show_text(element.name)
        self._kind.show_text(entry.label)

    def _turn_to(self, page: QWidget) -> None:
        """The old page goes first: a button of the new one must not get the keyboard, see LeavesKeyboard."""
        for other in (self._model_page, self._element_page, self._selection_page):
            if other is not page:
                other.hide()
        page.show()
