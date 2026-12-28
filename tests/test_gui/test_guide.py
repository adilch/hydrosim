"""
docs/elements.md says what HydroSim does: every element, input, output, setting and word for a
formula is in it, and the numbers in its tables are what the elements give. They are read from
there. The numbers in its sentences are not checked: who changes the program has to read those too.
The buttons that it and README.md name are looked for in the window, and the shortcuts too. The
pictures are only checked for their size: who changes the look of the window has to take them again,
with docs/make_pictures.py.
"""
import ast
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from PyQt6.QtGui import QImage, QKeySequence
from PyQt6.QtWidgets import QCheckBox, QLabel, QPushButton

from hydrosim.engine.parser import _RESERVED, SAFE_AST_NODES, SAFE_FUNCTIONS, ExpressionParser
from hydrosim.engine.results import ResultsStore
from hydrosim.engine.runner import SimulationRunner
from hydrosim.engine.statistics import summarise
from hydrosim.gui.canvas.element_item import _fullness, second_line
from hydrosim.gui.catalogue import ENTRIES, GROUPS, entry
from hydrosim.gui.dialogs.field_form import FieldForm
from hydrosim.gui.dialogs.formula_box import FormulaBox
from hydrosim.gui.dialogs.formula_text import FormulaLine
from hydrosim.gui.dialogs.number_table import _read_csv
from hydrosim.gui.dialogs.table_window import TableWindow
from hydrosim.gui.examples import ABOUT, EXAMPLES
from hydrosim.gui.styles import theme
from hydrosim.model import distributions, editing
from hydrosim.model.base import InterpolationType
from hydrosim.model.elements import (
    ELEMENT_TYPES, Allocator, Constant, Expression, LookupTable, Pool, RandomValue, Reservoir, Routing, Schedule,
    Selector, Sum, Switch, TimeHistoryResult, TimeSeries, WaterStore,
)
from hydrosim.model.elements.field_element import DEMAND, FieldElement
from hydrosim.model.fields import sentences
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.helpers import run_element, run_graph, run_settings, set_formula, words_of_a_programmer
from tests.test_gui.conftest import add_by_click, open_example, press

ROOT   = Path(__file__).resolve().parents[2]
GUIDE  = ROOT / "docs" / "elements.md"
README = ROOT / "README.md"

# The labels that the first elements have in the details panel
LABELS = {
    "Constant":   ["Value", "Units"],
    "TimeSeries": ["Units", "Interpolation", "Data"],
    "WaterStore": ["Units", "Initial storage", "Lower bound", "Upper bound", "No limit"],
    "Reservoir":  ["Volume units", "Flow units", "Initial volume", "Minimum volume", "Maximum volume", "No limit",
                   "Bathymetry"],
    "Expression": ["Formula", "Output units"],
    "TimeHistoryResult": ["Chart title", "Y-axis label", "Y-axis units", "Show grid lines", "Y-axis minimum",
                          "Y-axis maximum", "Automatic"],
}

# Two reservoirs in series: where the water of a step goes, and what is in each after a step.
# See test_two_reservoirs_in_series_with_a_pencil
SHARES  = ["Water that …", "… is in the first after the step", "… is in the second", "… has left"]
IN_EACH = ["In the first", "In the second"]
# See test_muskingum_with_a_pencil
MUSKINGUM = ["Share of …", "Formula", "Here"]

SIGNS = {
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "**", ast.Mod: "%",
    ast.USub: "-", ast.UAdd: "+", ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=",
    ast.Gt: ">", ast.GtE: ">=", ast.And: "and", ast.Or: "or", ast.Not: "not",
}


# ── Reading the guide ─────────────────────────────────────────────────────────

@lru_cache
def sections(path=GUIDE):
    """The text below each heading of a level 2 or 3, up to the next one, by the heading."""
    parts = re.split(r"^#{2,3} (.+)$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    headings = parts[1::2]
    assert len(set(headings)) == len(headings)
    return dict(zip(headings, parts[2::2]))


def section(heading, path=GUIDE):
    found = sections(path)
    assert heading in found, f"{path.name} has no heading '{heading}'"
    return found[heading]


def only(found, what):
    """The one that was found. If there is none, or more, the message says what was looked for."""
    assert len(found) == 1, f"{what}: the guide has {len(found)} of it, and not one"
    return found[0]


def tables(text):
    """Each table of a text as a list of rows, with the header first."""
    found = []
    for block in re.findall(r"(?:^\|.*\|[ \t]*\n)+", text + "\n", flags=re.MULTILINE):
        rows = [[cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
                for line in block.strip().split("\n")]
        assert set("".join(rows[1])) <= set("-: "), rows[0]
        assert {len(row) for row in rows} == {len(rows[0])}, f"cells are missing: {rows[0]}"
        found.append([rows[0], *rows[2:]])
    return found


def table(heading, *header):
    """The rows of the only table with this header below a heading."""
    return only([rows[1:] for rows in tables(section(heading)) if rows[0] == list(header)],
                f"'{heading}', a table with the columns {' | '.join(header)}")


def is_named(word, text):
    """
    If a label stands in a text as in the details panel: in italics, or in a cell of a table. A part of
    another word does not count, such as the "low" in "below".
    """
    word  = re.escape(word)
    cells = "\n".join(cell for rows in tables(text) for row in rows for cell in row)
    return re.search(rf"(?<!\w){word}(?!\w)", cells) or re.search(rf"(?<!\*)\*{word}\*(?!\*)", text)


def codes(cell):
    """What is marked as code in a cell."""
    return re.findall(r"`([^`]+)`", cell)


def plain(cell):
    return cell.replace("`", "")


def number(cell):
    return float(plain(cell).split()[0].replace(",", ""))


def agrees(cell, value):
    """If a value is the one in the guide, as far as the guide has digits for it."""
    digits = len(plain(cell).split()[0].partition(".")[2])
    return abs(number(cell) - value) <= 0.5 * 10.0 ** -digits * (1 + 1e-9)


# ── The window ────────────────────────────────────────────────────────────────

# Where the text sends the reader, such as **Run > Settings**. One in the menus of the results
# window has the name of that window after it
PATH = re.compile(r"\*\*(?=\S)([^*\n]*[>→][^*\n]*)(?<=\S)\*\*( (?:of|in) the results window)?")


def words(text):
    return " ".join(text.split())


def entries(menu):
    """What can be chosen in a menu, by its words."""
    return {words(action.text()): action for action in menu.actions() if not action.isSeparator()}


def commands(window):
    """The commands and elements on each tab, by the tab and the word on the button."""
    return {tab: {words(item.action.text()): item.action for items, _ in row._groups for item in items}
            for tab, row in window._ribbon._rows.items()}


def leads_nowhere(path, first):
    """What is wrong with a path, or "". `first` has the buttons of each tab, or the entries of each menu."""
    if "→" in path:
        return f"{path}: the parts are divided by >"
    tab, *rest = map(words, path.split(">"))
    there = first.get(tab)
    for word in rest:
        if there is None or word not in there:
            return f"{path}: there is no '{word if there is not None else tab}'"
        menu  = there[word].menu()
        there = entries(menu) if menu is not None else {}
    return ""


def menus_of_results(window):
    """The menus of the results window. The run before has to have a chart."""
    bar = window._result_mgr._dashboard.menuBar()
    return {words(menu.text()): entries(menu.menu()) for menu in bar.actions()}


@pytest.fixture
def after_a_run(window, qtbot):
    open_example(window, "simple_water_balance")
    window._on_run()
    qtbot.waitUntil(lambda: window._sim_thread is None, timeout=20_000)
    return window


@pytest.mark.parametrize("path", [GUIDE, README], ids=lambda path: path.name)
def test_every_path_leads_to_a_button(after_a_run, path):
    found = PATH.findall(path.read_text(encoding="utf-8"))
    assert found, f"{path.name} names no button"
    buttons, menus = commands(after_a_run), menus_of_results(after_a_run)
    wrong = [leads_nowhere(steps, menus if in_results else buttons) for steps, in_results in found]
    assert not list(filter(None, wrong))


def test_a_path_that_leads_nowhere_is_found(after_a_run):
    buttons, menus = commands(after_a_run), menus_of_results(after_a_run)
    for path in ("Run > Settings", "Home > Examples > Water supply system", "Build > Time Series",
                 "View > 100 %", "Run > Debug > Every 10% (summary)"):
        assert not leads_nowhere(path, buttons)
    for path in ("Simulation > Settings", "Run > Options", "Run > Settings > Runs", "Home > Examples > Desert",
                 "Build > Inputs", "Run → Settings", "File > Close"):
        assert leads_nowhere(path, buttons)
    assert not leads_nowhere("File > Close", menus)
    assert leads_nowhere("File > Open", menus) and leads_nowhere("Run > Settings", menus)
    assert PATH.findall("**File > Close** in the results window, or **Run > Stop**. **Not** this > **one**.") == [
        ("File > Close", " in the results window"), ("Run > Stop", "")]


def test_the_shortcuts_are_those_of_the_commands(window, qtbot):
    rows  = only([rows[1:] for rows in tables(section("Shortcuts", README)) if rows[0] == ["Keys", "Button"]],
                 "README, a table of shortcuts")
    # Escape has a second meaning, which stands behind the button
    given = {PATH.match(button)[1]: codes(keys) for keys, button in rows}
    assert len(given) == len(rows)

    def deletes(key):
        constant = add_by_click(window, "Constant")
        press(window, qtbot, QKeySequence(key)[0].key())
        return constant.id not in window._graph.elements

    # The canvas takes the keys of Delete itself, so they have to be tried
    delete = given.pop("Home > Delete")
    assert delete[0] == window._act_delete._key
    assert delete == [key for key in dict.fromkeys((*delete, "Del", "Backspace")) if deletes(key)]

    keys = {f"{tab} > {word}": [key.toString() for key in action.shortcuts()]
            for tab, buttons in commands(window).items() for word, action in buttons.items()}
    assert not keys.pop("Home > Delete")
    # The window calls this key by its short name
    assert given == {path: ["Escape" if key == "Esc" else key for key in its] for path, its in keys.items() if its}


@pytest.mark.parametrize("path", [GUIDE, README], ids=lambda path: path.name)
def test_every_key_in_the_text_is_one_of_the_window(window, path):
    text  = path.read_text(encoding="utf-8")
    named = set(re.findall(r"(?<!\w)(?:Ctrl\+(?:Shift\+)?[A-Z0-9=-]|F\d+)(?!\w)", text))
    there = {key.toString() for command in window.actions() for key in command.shortcuts()}
    assert {"Ctrl+C", "Ctrl+V", "Ctrl+Z", "F5"} <= named
    assert not named - there


@pytest.mark.parametrize("path", [GUIDE, README], ids=lambda path: path.name)
def test_the_commands_for_arranging_and_copying_are_named(path):
    """That they are in the window is checked by test_every_path_leads_to_a_button."""
    named = {steps for steps, _ in PATH.findall(path.read_text(encoding="utf-8"))}
    assert {"Build > Tidy up", "Home > Copy", "Home > Paste"} <= named


def test_what_the_line_and_the_bar_of_a_card_say(qapp):
    text = section("Building a model")
    assert (second_line(Sum("S")), second_line(Expression("E"))) == ("Sum", "Expression")
    assert "An element without such a setting has its kind there, such as *Sum*, and so has a new Expression." in text
    for store in (WaterStore("Dam"), Reservoir("Lake")):
        assert _fullness(store) == 0
    assert _fullness(WaterStore("Dam", 100.0, 0.0, None)) == 0
    assert "Without an upper limit the bar stays empty, whatever is in the store at the start." in text


def test_tidy_up_and_a_loop(window):
    """The example of the walk has a pump that looks at the dam it fills: a link of the loop leads back."""
    open_example(window, "water_supply_system")
    window._act_tidy.trigger()
    graph  = window._graph
    column = {id_: element.position[0] for id_, element in graph.elements.items()}
    back   = {(graph.elements[link.from_element_id].name, graph.elements[link.to_element_id].name)
              for link in graph.connections.values() if column[link.to_element_id] <= column[link.from_element_id]}
    assert back == {("Borehole", "Inflow"), ("Farm_need", "Dam")}
    text = only([line for line in section("Building a model").splitlines() if line.startswith("**Tidy up.**")], "Tidy up")
    assert "In a [loop](#loops), at least one link still leads back to the left." in text


def test_what_is_shown_of_a_model_that_is_too_large():
    """See test_every_card_of_a_large_model_can_be_reached for the rest of it."""
    text = section("Building a model")
    assert "the whole model" not in only([line for line in text.splitlines() if line.startswith("**Tidy up.**")], "Tidy up")
    assert f"too large for the smallest zoom, {round(100 * theme.ZOOM_MIN)} %, is shown from its middle" in text


# What was so before the cards were small: a dot for each input and output, links from dot to dot,
# and settings that opened with a new element
NO_LONGER = [
    r"(settings|dialog|window) of a new element open", r"new element[^.]*\b(settings|dialog)\b[^.]*\bopens?\b",
    r"\ba dot on the (left|right)", r"\bdot (for|of) (each|every) (in|out)put", r"\bto a dot\b",
]


@pytest.mark.parametrize("path", [GUIDE, README], ids=lambda path: path.name)
def test_the_text_does_not_tell_of_the_large_cards(path):
    # The table for those who know the earlier window says what was there
    text  = words(path.read_text(encoding="utf-8").partition("## Where Things Are Now")[0])
    found = [match[0] for pattern in NO_LONGER for match in re.finditer(pattern, text, re.IGNORECASE)]
    assert not found


# ── The start page ────────────────────────────────────────────────────────────

def test_the_guide_explains_the_start_page(window):
    """All its words are there as they are on the page, and what it shows is in the README too."""
    text = words(section("The window"))
    assert "**The start page** comes first" in text and "![The start page" in text
    window.show_start_page()
    page  = window._start_page
    names = [button.accessibleName() for button in page.findChildren(QPushButton)]
    for word in {"New model", "Open a model", "Restore", "Delete"}:
        assert word in names and f"*{word}*" in text, word
    for heading in ("Recent", "Examples"):
        assert any(label.text() == heading for label in page.findChildren(QLabel)) and f"*{heading}*" in text
    window._act_check.trigger()
    assert not page.isVisible() and "or when you open the list of problems" in text
    usage = words(section("Usage", README))
    assert "HydroSim starts with a page" in usage and "At the first start" not in usage
    minutes = window._autosave_timer.interval() // 60_000
    for told in (text, usage):
        assert "the copy that it kept of your changes" in told and f"can be up to {minutes} minutes old" in told
        assert "last changes" not in told
    assert "If several copies were kept, the page offers the newest, and after *Delete* the next one." in text
    assert not words_of_a_programmer(text.partition("**The start page**")[2].partition("**The bottom line**")[0].replace(
        "guide_start.png", "").replace("HydroSim", ""))


# ── The search ────────────────────────────────────────────────────────────────

def test_the_guide_explains_the_search(window):
    """What it finds, in the words of the box, and its keys, there and in the README."""
    text = words(section("The window").partition("**The search**")[2].partition("**The bottom line**")[0])
    assert "**Home > Find**" in text and "Ctrl+K or Ctrl+F" in text
    assert "or with **Home > Find**. It finds " + window._act_find.tip.removeprefix("Find ") + "." in text
    window._act_find.trigger()
    box = window._search_box
    box._field.setText("res")
    rows = [box._list.item(n).text() for n in range(box._list.count())]
    assert box.isVisible() and "Add Reservoir" in rows and "*Add Reservoir*" in text
    for said in ("grey", "Enter", "Escape", "examples", "recent"):
        assert said in text, said
    assert not words_of_a_programmer(text)
    features = section("Features", README)
    assert "**Search**" in features and "Ctrl+K or Ctrl+F" in features


# ── The details panel ─────────────────────────────────────────────────────────

PANEL = "The details panel"


@pytest.mark.parametrize("said", [
    "**View > Details** or F4 hides the panel and shows it again.",
    "Press Enter or leave the box, and the model has the value.",
    "A click on the canvas or on another card leaves the box too.",
    "There is no *OK* for this.",
    "A choice from a list counts at once, and so does a tick.",
    "is marked **red**, and the reason stands below it. The model keeps the value that it had.",
    "**Escape** in a box puts back the value that the model has",
    "It does not stop a run then.",
    "*Coming in* lists the links that lead to the element, and *Going out* those that lead away from it.",
])
def test_the_guide_says_how_values_are_set(said):
    """What the panel does then is checked in test_details_values.py, _typing.py and _links.py."""
    assert said in words(section(PANEL))


def test_the_guide_says_where_the_problems_of_an_element_stand():
    """That they stand there is checked in test_details_problems.py."""
    text = words(section(PANEL))
    assert "Below the name of the element stands what is wrong with it, with the signs of an error and a warning" in text
    assert "An element without any link has its faults there too" in text


def test_the_readme_says_that_leaving_a_box_sets_its_value():
    assert "Enter sets a value in the details panel, and so does leaving the box." in section("Where Things Are Now", README)


def test_the_readme_says_what_escape_and_ctrl_enter_do():
    text = words(section("Shortcuts", README))
    assert "In a box of the details panel, Escape puts back the value that the model has. A run goes on then." in text
    assert "In the window of a table or a formula, Ctrl+Enter is *OK*." in text


def test_the_window_of_a_table_is_explained(qtbot):
    """All its buttons, and the key of OK, which its tooltip names."""
    graph, lake = ModelGraph(), Reservoir("Lake")
    editing.add(graph, lake)
    table  = only([field for field in Reservoir.FIELDS if field.kind == "table"], "a table of the Reservoir")
    opened = TableWindow(lake, table, graph)
    qtbot.addWidget(opened)
    buttons = {button.text(): button for button in opened.findChildren(QPushButton)}
    assert {"Add row", "Import CSV", "OK"} <= set(buttons)
    text = words(section(PANEL))
    # Only a Reservoir has a preview
    missing = [word for word in buttons if not is_named(word, section("Reservoir") if word == "Preview" else text)]
    assert not missing and is_named("Edit table", text)
    assert "OK (Ctrl+Enter)" in buttons["OK"].toolTip()
    assert "Press *OK*, or Ctrl+Enter from anywhere in the window" in text


def test_the_buttons_of_a_formula_are_explained(qtbot):
    form = FieldForm(Expression("Shown"), ModelGraph())
    qtbot.addWidget(form)
    found = [button.text() for button in form.findChild(FormulaBox).buttons]
    assert "Larger" in found and not [word for word in found if not is_named(word, section("Expression"))]
    assert "Enter, Ctrl+Enter or *OK* sets the formula there" in section("Expression")


def test_only_the_formula_of_an_expression_has_these_buttons(qtbot):
    """A Selector has formulas too, with a list of names while they are typed and nothing more."""
    form = FieldForm(Selector("Shown"), ModelGraph())
    qtbot.addWidget(form)
    assert form.findChild(FormulaBox) is None and form.findChild(FormulaLine)
    general = only(re.findall(r"^\*\*[^*]*[Ff]ormula.*", section(PANEL), re.MULTILINE), "a paragraph about formulas")
    assert general.startswith("**The formula of an Expression** has a box")
    about = [part for part in re.split(r"(?<=\.) ", general) if "Selector" in part]
    assert about == ["In a [Selector](#selector), a list offers the names while you type."]
    own = section("Selector")
    assert "While you type a name in *If*, *Then* or *Otherwise*, a list offers those that begin like it." in own
    for text in (*about, own):
        assert not [word for word in ("larger window", "Larger", "Insert name", "Test") if word in text]


@pytest.mark.parametrize("cls, key, option", [
    (RandomValue, "distribution", "table"), (Routing, "method", "unit_hydrograph")])
def test_a_choice_that_brings_an_empty_table(cls, key, option):
    """That it is taken is checked in test_details_open.py, test_a_table_behind_a_choice_can_be_reached."""
    graph, element = ModelGraph(), cls("New")
    editing.add(graph, element)
    editing.set_parameters(graph, element.id, {key: option})
    problem = only([error.message for error in element.validate()], "a problem of the new element")
    table   = only([field.label for field in element.present_fields()
                    if field.kind == "table" and element.applies(field)], "a table of the element")
    assert problem == f"'New': {table} must have at least one row"
    choice = dict(next(field for field in cls.FIELDS if field.key == key).options)[option]
    text = section(entry(cls.__name__).label)
    assert f"If you choose *{choice}* in a new {entry(cls.__name__).label}, the table *{table}* is empty at first." in text
    assert "Until it has a row, the model cannot run with this element" in text


# What the element dialogs did, before the details panel took their place
NO_DIALOG = [
    r"\bdialogs?\b", r"\bdouble[- ]click[^.|]*\bopens?\b[^.|]*\b(settings|properties)\b", r"\bData Type\b",
    r"double-click (a|the|its) card to (read|change|give|set)",
]
# The windows that do have an OK
WITH_OK = re.compile(r"\b(table|formula|window)\b|\*\*Run > Settings\*\*|There is no \*OK\*")


def tells_of_dialogs(text):
    """The parts of a text that say that an element has a dialog, or an OK of its own."""
    found = [match[0] for pattern in NO_DIALOG for match in re.finditer(pattern, words(text), re.IGNORECASE)]
    parts = [part for line in text.splitlines() for part in re.split(r"(?<=[.:]) |\|", line)]
    return found + [part for part in parts if re.search(r"\bOK\b", part) and not WITH_OK.search(part)]


@pytest.mark.parametrize("path", [GUIDE, README], ids=lambda path: path.name)
def test_no_element_is_said_to_have_a_dialog(path):
    text = path.read_text(encoding="utf-8")
    if path is README:      # what was there before stands in the first column of this table
        before = section("Where Things Are Now", path)
        ((_, *rows),) = tables(before)
        text = text.replace(before, "\n".join(now for _, now in rows))
    assert not tells_of_dialogs(text)


def test_a_text_about_a_dialog_is_found():
    for text in ("A double click on a card opens the settings of the element.", "The dialog of a Pool.",
                 "Double-click a card to read it.", "Complete the formula. Then press *OK*, and the link is there.",
                 "Type the value and press OK.", "The box *Data Type* changes nothing."):
        assert tells_of_dialogs(text), text
    for text in ("There is no *OK* for this.", "Press *OK* in the window of the table.",
                 "For a Time Series, a double click opens the table.", "Set it in **Run > Settings** and press *OK*."):
        assert not tells_of_dialogs(text), text


def test_the_readme_says_where_the_settings_of_the_elements_went():
    rows = dict(only([rows[1:] for rows in tables(section("Where Things Are Now", README))], "README, what was where"))
    now  = [text for before, text in rows.items() if "settings of" in before]
    assert len(now) >= 3 and any("details panel" in text for text in now)
    for word in ("Edit table", "Import CSV", "Preview", "No limit", "Automatic", "Insert name", "Test", "Coming in"):
        assert any(f"*{word}*" in text for text in rows.values()), word


def test_the_new_texts_have_no_words_of_a_programmer():
    # What is marked as code is a name of the model, and so is what stands in quotes
    found = words_of_a_programmer(re.sub(r"`[^`]*`|\]\([^)]*\)", "", section(PANEL)))
    assert not found


# ── The pictures ──────────────────────────────────────────────────────────────

# Of the whole window, 1440 x 860, with two pixels for one
OF_THE_WINDOW = ["screenshot", "guide_start", "guide_canvas", "guide_problems", "guide_details"]
OF_A_CHART    = ["guide_chart"]


@pytest.mark.parametrize("name", OF_THE_WINDOW)
def test_the_size_of_the_pictures_of_the_window(name):
    picture = QImage(str(ROOT / "docs" / f"{name}.png"))
    assert (picture.width(), picture.height()) == (2880, 1720)


def test_the_first_picture_is_the_model_that_its_caption_names():
    captions = re.findall(r"!\[([^\]]+)\]\(docs/screenshot\.png\)", README.read_text(encoding="utf-8"))
    caption  = only(captions, "README, the picture of the window")
    names = re.findall(r'"([^"]+)"', caption)
    assert names == ["Hawkesbury water balance"] and names[0] in EXAMPLES


def test_the_picture_of_the_panel_is_what_its_caption_says():
    captions = re.findall(r"!\[([^\]]+)\]\(guide_details\.png\)", section(PANEL))
    caption  = only(captions, f"'{PANEL}', the picture of the panel")
    model, name = re.fullmatch(r'The model "([^"]+)" with the Water Store "([^"]+)" selected', caption).groups()
    graph, _, _ = ModelSerialiser.load(EXAMPLES[model])
    assert isinstance(graph.get_element_by_name(name), WaterStore)


def test_the_script_takes_the_pictures_of_the_window():
    """The script is only read here: it would take the pictures anew."""
    script = ast.parse((ROOT / "docs" / "make_pictures.py").read_text(encoding="utf-8"))
    taken  = only([node.value for node in script.body if isinstance(node, ast.Assign)
                   and [target.id for target in node.targets if isinstance(target, ast.Name)] == ["PICTURES"]],
                  "docs/make_pictures.py, PICTURES")
    shown  = [name for path in (README, GUIDE)
              for name in re.findall(r"!\[[^\]]+\]\((?:docs/)?(\w+)\.png\)", path.read_text(encoding="utf-8"))]
    assert sorted(shown) == sorted(OF_THE_WINDOW + OF_A_CHART)
    assert sorted(key.value for key in taken.keys) == sorted(OF_THE_WINDOW)


def test_the_readme_says_where_the_examples_are():
    usage = section("Usage", README)
    assert "All examples are in **Home > Examples**." in usage
    rows = only([rows[1:] for rows in tables(usage) if rows[0] == ["Example", "What it shows"]],
                "README, the table of the examples")
    assert rows == [[name, ABOUT[name]] for name in EXAMPLES]
    # None is a file to look for in the project folder
    text = README.read_text(encoding="utf-8")
    assert not re.findall(r"\w+\.hydrosim\b", text)
    assert not [path.stem for path in EXAMPLES.values() if path.stem in text]


# ── The elements ──────────────────────────────────────────────────────────────

def examples(type_name):
    """The worked examples of an element: for each the values it is set up with, and its table of steps."""
    text = section(entry(type_name).label)
    for example in re.split(r"^\*\*Example\b", text, flags=re.MULTILINE)[1:]:
        values, start, steps = {}, None, None
        for header, *rows in tables(example):
            if header in (SHARES, MUSKINGUM):
                continue
            if header == ["Setting", "Value"]:
                rows   = {label: cell for label, cell in rows}
                start  = rows.pop("Start Date", None)
                values |= rows
            elif setting := table_setting(type_name, header):
                values[setting] = [[None if not cell else plain(cell) for cell in row] for row in rows]
            else:
                assert steps is None, f"{type_name}: two tables of steps in an example"
                steps = [header, *rows]
        assert steps, f"{type_name}: an example without a table of steps"
        yield values, start and date.fromisoformat(plain(start)), steps


def table_setting(type_name, header):
    """The setting that a table with this header holds, or None if it is one of steps."""
    for field in ELEMENT_TYPES[type_name].FIELDS:
        labels = {tuple(column.label for column in shown.columns) for shown in shown_as(type_name, field.key)}
        if field.kind == "table" and tuple(header) in labels:
            return field.label
    # That of a chart is no value of it, but what it shows
    return "statistics" if header == ["Statistic", "Value"] else None


def shown_as(type_name, key):
    """A field with the labels that it has for each choice of the others."""
    cls = ELEMENT_TYPES[type_name]
    for choice in (field for field in cls.FIELDS if field.kind == "choice"):
        for option, _ in choice.options:
            yield from (field for field in cls("Shown", **{choice.key: option}).present_fields()
                        if field.key == key)
    yield from (field for field in cls("Shown").present_fields() if field.key == key)


def build(type_name, values):
    """An element with the values of an example."""
    cls = ELEMENT_TYPES[type_name]
    if type_name == "TimeHistoryResult":
        return cls(type_name)
    fields = {field.label: field for field in cls.FIELDS}
    stored = {fields[label].key: field_value(fields[label], value) for label, value in values.items()}
    for key, enum in getattr(cls, "ENUMS", {}).items():
        if key in stored:
            stored[key] = enum(stored[key])
    return cls(type_name, **stored)


def field_value(field, value):
    if field.kind == "table":
        return [[field_value(column, cell) for column, cell in zip(field.columns, row)] for row in value]
    if value in (None, "") or field.optional and value == field.empty:
        return None
    if field.kind == "choice":
        return {label: option for option, label in field.options}[plain(value)]
    if field.kind == "yes_no":
        return {"Yes": True, "No": False}[value]
    if field.kind == "number":
        return number(value)
    return int(number(value)) if field.kind == "integer" else re.sub(r"^`|`$", "", value)


def test_every_element_has_its_place():
    """In the groups and the order of the Build tab."""
    headings = re.findall(r"^(#{2,3}) (.+)$", GUIDE.read_text(encoding="utf-8"), flags=re.MULTILINE)
    groups, group = {}, None
    for level, heading in headings:
        if level == "##":
            group = heading
        elif group in GROUPS:
            groups.setdefault(group, []).append(heading)
    missing = {item.label for item in ENTRIES} - {label for labels in groups.values() for label in labels}
    assert not missing, f"the guide has no section for {sorted(missing)}"
    assert groups == {name: [item.label for item in ENTRIES if item.group == name] for name in GROUPS}
    assert {item.type_name for item in ENTRIES} == set(ELEMENT_TYPES)


@pytest.mark.parametrize("type_name", ELEMENT_TYPES)
def test_inputs_outputs_and_settings_are_named(type_name):
    label, cls = entry(type_name).label, ELEMENT_TYPES[type_name]
    text = section(label)
    assert "In GoldSim:" in text, f"{label}: the guide does not say what it is in GoldSim"

    rows   = table(label, "", "Name", "Units", "What it is")
    listed = {(side, name): units for side, names, units, _ in rows for name in codes(names)}
    built  = [build(type_name, values) for values, _, _ in examples(type_name)] or [cls("Plain")]
    ports  = {}
    for element in built:
        outlets = element.outlet_names() if isinstance(element, FieldElement) else []
        named   = {**{name: "<Name>" for name in outlets},
                   **{name + DEMAND: "<Name>" + DEMAND for name in outlets}}
        for side, of_side in (("in", element.input_ports), ("out", element.output_ports)):
            for port in of_side.values():
                name = named.get(port.name, port.name)
                if side == "in" and element.formulas():
                    name = "<Element>"          # the names in the formulas
                ports[side, name] = port
    if cls.GROWING_INPUT:
        prefix, most = cls.GROWING_INPUT
        ports["in", f"{prefix}{most}"] = ports["in", f"{prefix}1"]
    assert set(listed) == set(ports), f"{label}: inputs and outputs in the guide, and those that there are"

    words = [field.label for field in cls.FIELDS]
    words += [option for field in cls.FIELDS if not field.key.endswith("_units") for _, option in field.options]
    words += [column.label for field in cls.FIELDS for shown in shown_as(type_name, field.key)
              for column in shown.columns]
    words += [field.empty for field in cls.FIELDS if field.optional]
    words += LABELS.get(type_name, [])
    missing = [word for word in dict.fromkeys(words) if not is_named(word, text)]
    assert not missing, f"{label}: the guide does not name the settings {missing}"


@pytest.mark.parametrize("type_name", LABELS)
def test_the_labels_of_the_first_elements_are_in_the_panel(qtbot, type_name):
    form = FieldForm(ELEMENT_TYPES[type_name]("Shown"), ModelGraph())
    qtbot.addWidget(form)
    shown = {shown.text() for kind in (QLabel, QCheckBox) for shown in form.findChildren(kind)}
    assert set(LABELS[type_name]) <= shown


@pytest.mark.parametrize("type_name", ELEMENT_TYPES)
def test_units_are_those_of_the_ports(type_name):
    label, cls = entry(type_name).label, ELEMENT_TYPES[type_name]
    given = {"TimeHistoryResult": {}, "Switch": {}, "Expression": {"output_units": "XY"},
             "Reservoir": {"volume_units": "XY", "flow_units": "XY/day",
                           "bathymetry": [[0, 0, 1], [1, 1, 2]]}}.get(type_name, {"units": "XY"})
    element = cls("Shown", **given)
    shown   = {"XY": "Units", "XY/day": "Units per day"}
    if type_name == "Reservoir":
        shown = {"XY": "Volume units", "XY/day": "Flow units"}
    for side, names, units, _ in table(label, "", "Name", "Units", "What it is"):
        ports = element.input_ports if side == "in" else element.output_ports
        for port in (ports[name] for name in codes(names) if name in ports):
            real = shown.get(port.units, port.units)
            assert units == ("any" if side == "in" and real == "-" else real), f"{label}: units of {port.name}"


@pytest.mark.parametrize("type_name", ELEMENT_TYPES)
def test_the_examples_are_what_the_element_gives(type_name, monkeypatch):
    label = entry(type_name).label
    assert list(examples(type_name)), f"{label}: the guide has no worked example"
    for place, (values, start, (header, *rows)) in enumerate(examples(type_name), 1):
        columns = {plain(name): cells for name, *cells in zip(header, *rows) if name not in IN_EACH}
        if type_name == "TimeHistoryResult":
            check_statistics(label, columns, values["statistics"])
            continue
        element = build(type_name, values)
        assert element.validate() == [], f"{label}, example {place}"
        days    = [number(cell) for cell in columns.pop("Day", map(str, range(len(rows))))]
        drawn   = [[number(cell) for cell in columns.pop(name)]
                   for name in list(columns) if name.startswith("Number")]
        if drawn:       # the numbers between 0 and 1 that the element would get by chance
            numbers = np.array(drawn).T.ravel()
            monkeypatch.setattr(distributions, "chances", lambda _, count: numbers[:count])
        if isinstance(element, RandomValue):
            element.set_parameters({"drawn": "step"})
        inputs = {name: [number(cell) for cell in columns.pop(name)]
                  for name in list(columns) if name not in element.output_ports}
        assert columns, f"{label}, example {place}: no output"
        dt = days[1] - days[0] if len(days) > 1 else 1.0
        assert days == pytest.approx([n * dt for n in range(len(days))]), f"{label}, example {place}: the days"
        given = run_element(element, inputs, dt, start, len(days))
        for output, cells in columns.items():
            for day, cell, value in zip(days, cells, given[output]):
                assert agrees(cell, value), (
                    f"{label}, example {place}, day {day:g}: "
                    f"'{output}' is {cell} in the guide, and the element gives {value:.6g}")


def check_statistics(label, columns, statistics):
    """The example of a chart: the values that it shows, and what the statistics make of them."""
    shown = np.array([[number(cell) for cell in columns["Flow (ML/day)"]]])
    given = {name: value for name, (value, _, _) in summarise(shown, 1.0).items()}
    assert [name for name, _ in statistics] == list(given)
    for name, cell in statistics:
        assert agrees(cell, given[name]), f"{label}: '{name}' is {cell} in the guide, and it is {given[name]:.6g}"


def test_two_reservoirs_in_series_with_a_pencil():
    """With the rounded numbers of the guide, each step leads to those that are in the guide."""
    into, first, second = [[number(cell) for cell in row[1:]] for row in table("Routing", *SHARES)]
    rows = table("Routing", "Day", "`inflow`", *IN_EACH, "`outflow`")
    assert len(rows) >= 3
    values = only([values for values, _, (header, *_) in examples("Routing") if IN_EACH[0] in header],
                  f"Routing, an example with the column {IN_EACH[0]}")
    inflow = [number(row[1]) for row in rows]
    both   = run_element(build("Routing", values), {"inflow": inflow})["in_transit"]
    half   = number(values["Travel time (days)"]) / 2       # the first knows nothing of the second
    alone  = run_element(Routing("First", method="reservoirs", days=half, count=1), {"inflow": inflow})
    before = 0.0, 0.0
    for row, flow, after, all_of_it in zip(rows, inflow, alone["in_transit"], both, strict=True):
        cells = row[2:]
        by_hand = [flow * a + before[0] * b + before[1] * c for a, b, c in zip(into, first, second)]
        for name, cell, value in zip([*IN_EACH, "outflow"], cells, by_hand, strict=True):
            assert agrees(cell, value), f"day {row[0]}: '{name}' is {cell} in the guide, and by hand {value:.6g}"
        assert agrees(cells[0], after) and agrees(cells[1], all_of_it - after), f"day {row[0]}"
        before = number(cells[0]), number(cells[1])


def test_muskingum_with_a_pencil():
    """The formulas of the shares, for the example and for other reaches and steps."""
    rows    = table("Routing", *MUSKINGUM)
    divisor = only(re.findall(r"With D = ([^,]+),", section("Routing")), "Routing, 'With D = …,'")
    inflow  = [100, 30, 0, 50, 0, 0]

    def by_hand(k, x, step):
        def worked_out(formula, **names):
            formula = formula.replace("×", "*").replace("−", "-")
            return ExpressionParser(formula, {}).evaluate({"K": k, "X": x, "step": step, **names}, 0, 1)
        total = worked_out(divisor)
        return total, [worked_out(formula, D=total) for _, formula, _ in rows]

    total, shares = by_hand(2, 0.25, 1)
    assert f"which is {total:g} here" in section("Routing")
    assert all(agrees(row[2], share) for row, share in zip(rows, shares, strict=True)), shares
    for k, x, step in (2, 0.25, 1), (1, 0.2, 0.5), (3, 0.1, 1), (1.5, 0.3, 2):
        now, before, again = by_hand(k, x, step)[1]
        reach = Routing("Reach", method="muskingum", days=k, x=x)
        given, last_in, last_out = [], 0.0, 0.0
        for flow in inflow:
            last_out = now * flow + before * last_in + again * last_out
            last_in  = flow
            given.append(last_out)
        assert run_element(reach, {"inflow": inflow}, step)["outflow"] == pytest.approx(given), (k, x, step)


def pool_with_losses(formulas, river, initial):
    """What is in the Pool "Dam" after each step, and what the town gets. It asks for 1 ML/day."""
    graph = ModelGraph()
    dam   = Pool("Dam", initial=initial, outlets=[["Town", 1, 1]])
    editing.add(graph, dam)
    for element in (TimeSeries("River", data=[[day, flow] for day, flow in enumerate(river)]),
                    *(Expression(f"Loss_{n}", formula) for n, formula in enumerate(formulas))):
        editing.add(graph, element)
        editing.link(graph, element.id, "value", dam.id, dam.growing_inputs()[-1])
    return run_graph(graph, run_settings(len(river)), [(dam, "storage"), (dam, "Town")])


def test_losses_that_stop_when_the_store_is_empty():
    """Two losses: the Constants that the guide warns of, and the one formula that it gives instead."""
    text = section("Pool")
    loss = only([code for code in codes(text) if "min(" in code], "Pool, a formula for the losses")
    rows = table("Pool", "Day", "River", "Storage with -4 and -3", "Town with -4 and -3",
                 "Storage with the formula", "Town with the formula")
    assert "a dam holds 10 ML at the start" in text and "4 + 3" in loss
    assert len(rows) >= 5 and [number(row[0]) for row in rows] == list(range(len(rows)))
    river = [number(row[1]) for row in rows]
    for formulas, column in (["-4", "-3"], 2), ([loss], 4):
        for row, *values in zip(rows, *pool_with_losses(formulas, river, 10), strict=True):
            assert agrees(row[column], values[0]) and agrees(row[column + 1], values[1]), (formulas, row, values)

    dry = [0] * 6
    assert pool_with_losses([loss], dry, 5) == [dry, dry]
    # "An Expression for each loss does not work", and "Without it, the loss would bring water in"
    each = [loss.replace("4 + 3", one) for one in ("4", "3")]
    assert min(pool_with_losses(each, dry, 5)[0]) == -2
    storage, _ = pool_with_losses([loss, "-2"], dry, 5)
    assert storage == [-2, -4, -6, -8, -10, -12]


# ── What holds for all ────────────────────────────────────────────────────────

def test_rounded_times_in_a_table():
    """By quarter hours: which times are understood, and which come late."""
    rows = table("Times and dates", "Time", "Four decimals", "Value in this step",
                 "Six decimals", "Value in this step")
    assert len(rows) >= 6 and [row[0] for row in rows] == [f"{n // 4}:{n % 4 * 15:02}" for n in range(len(rows))]
    for typed, shown, near in (1, 2, 5e-5), (3, 4, 5e-7):
        points = [[number(row[typed]), n] for n, row in enumerate(rows)]
        assert all(abs(time - n / 96) <= near + 1e-12 for time, n in points)
        for element in (TimeSeries("Gauge", data=points, interpolation=InterpolationType.STEP),
                        LookupTable("Gauge", read_with="elapsed", between="previous", points=points)):
            given = run_element(element, {}, 1 / 96, steps=len(rows))["value"]
            assert [number(row[shown]) for row in rows] == given, (
                f"{type(element).__name__}: with these times it gives {given}")


def test_division_by_0():
    heading = "Division by 0"
    names = {plain(name): number(value) for name, value in table(heading, "Name", "Value here")}
    rows  = table(heading, "Formula", "Gives")
    assert 0 in names.values() and len(rows) >= 3
    for formula, gives in rows:
        value = ExpressionParser(plain(formula), {}).evaluate(names, 0.0, 1.0)
        assert agrees(gives, value), f"{formula} is {gives} in the guide, and gives {value:.6g}"


def test_the_line_about_a_division_by_0():
    line = only(re.findall(r"^> (.+)$", section("Division by 0"), re.M), "Division by 0, a line of the run")
    graph, area = ModelGraph(), Schedule("Area", amount=0, other=1, lasts=12)
    runoff = Expression("Runoff", "1 / Area")
    for element in (area, runoff):
        editing.add(graph, element)
    assert SimulationRunner(graph, run_settings(365)).run().warnings == [line]


def test_the_line_about_a_pool_below_0():
    line = only(re.findall(r"^> (.+)$", section("Pool"), re.M), "Pool, a line of the run")
    graph, dam = ModelGraph(), Pool("Dam")
    river = Schedule("River", amount=-12, other=1, lasts=1)     # paid back after 12 more days
    for element in (dam, river):
        editing.add(graph, element)
    editing.link(graph, river.id, "value", dam.id, "inflow_1")
    assert SimulationRunner(graph, run_settings(365)).run().warnings == [line]


def test_the_line_about_a_supply_below_0():
    line = only(re.findall(r"^> (.+)$", section("Allocator"), re.M), "Allocator, a line of the run")
    graph, weir = ModelGraph(), Allocator("Weir", demands=[["Town", 1, 2]])
    river = Schedule("River", amount=-1, other=1, lasts=12)
    for element in (weir, river):
        editing.add(graph, element)
    editing.link(graph, river.id, "value", weir.id, "supply")
    assert SimulationRunner(graph, run_settings(365)).run().warnings == [line]


def test_the_csv_file_of_the_guide_can_be_read():
    text = only(re.findall(r"^```\n(.+?)^```", section("Time Series"), re.M | re.S), "Time Series, a CSV file")
    assert _read_csv(text.encode(), 2, 2) == ([[0, 4], [2, 10.5]], 0)


def test_the_pump_and_the_tank_follow_each_other_as_the_guide_says():
    rows = table("A level is read as it was at the start of the step", "Day", "Tank in the chart", "Pump")
    graph = ModelGraph()
    tank, pump = WaterStore("Tank", initial_storage=10, units="ML"), Switch(
        "Pump", turns_on="below", on_at=4, off_at=9)
    fill, use = Expression("Fill", "Pump * 5"), Constant("Use", 3)
    for element in (tank, pump, fill, use):
        editing.add(graph, element)
    editing.link(graph, tank.id, "storage", pump.id, "level")
    editing.link(graph, fill.id, "value", tank.id, "inflow")
    editing.link(graph, use.id, "value", tank.id, "outflow")
    stored, on = run_graph(graph, run_settings(len(rows)), [(tank, "storage"), (pump, "on")])
    for row, *given in zip(rows, range(len(rows)), stored, on, strict=True):
        assert [number(cell) for cell in row] == given, f"day {row[0]}: tank and pump are {given[1:]}"


def test_every_word_of_a_formula_is_explained():
    heading = "Words that can be used in formulas"
    names   = {plain(name): number(value) for name, value in table(heading, "Name", "Value in the examples")}
    explained, wrong = set(), []
    for words, _, example, gives in table(heading, "Word", "What it does", "Example", "Gives"):
        explained |= set(codes(words))
        (formula,) = codes(example)
        assert any(word in formula for word in codes(words)), f"{formula} is no example of {words}"
        value = ExpressionParser(formula, {}).evaluate(
            {name: value for name, value in names.items() if name not in ("t", "dt")}, names["t"], names["dt"])
        if not agrees(gives, value):
            wrong.append(f"{formula} is {gives} in the guide, and gives {value:.6g}")
    assert not wrong
    signs = {SIGNS[node] for node in SAFE_AST_NODES
             if issubclass(node, (ast.operator, ast.unaryop, ast.boolop, ast.cmpop))}
    # None is reserved but has no meaning in a formula
    there_are = set(SAFE_FUNCTIONS) | (set(_RESERVED) - {"None"}) | signs | {"if", "else"}
    assert not there_are - explained, f"the guide does not explain {sorted(there_are - explained)}"
    assert not explained - there_are, f"a formula cannot have {sorted(explained - there_are)}"


def test_floods_by_log_pearson(monkeypatch):
    heading = "Floods by log-Pearson III"
    settings = dict(table(heading, "Setting", "Value"))
    fields   = {field.label: field for field in RandomValue.FIELDS}
    rows     = table(heading, "Number from 0 to 1", "`LogFlood`", "`Flood` (m3/s)", "Exceeded in one year of")
    numbers  = np.array([number(row[0]) for row in rows])
    monkeypatch.setattr(distributions, "chances", lambda _, count: numbers[:count])
    graph = ModelGraph()
    log   = RandomValue("LogFlood", **{
        fields[label].key: field_value(fields[label], value) for label, value in settings.items()})
    assert log.drawn == "once"
    log.set_parameters({"drawn": "step"})       # one for each row of the table
    formula = only([code for code in codes(section(heading)) if "**" in code], f"'{heading}', a formula with **")
    flood = Expression("Flood", formula)
    editing.add(graph, log)
    editing.add(graph, flood)
    for row, *values in zip(rows, *run_graph(graph, run_settings(len(rows)), [(log, "value"), (flood, "value")])):
        assert agrees(row[1], values[0]) and agrees(row[2], values[1]), (row, values)
        assert agrees(row[3], 1 / (1 - number(row[0]))), row


def test_the_line_of_medians():
    heading = "The median and the range"
    header, *rows = only([rows for rows in tables(section(heading)) if rows[0][0] == ""],
                         f"'{heading}', a table with an empty first heading")
    *runs, median = [[number(cell) for cell in row[1:]] for row in rows]
    results = ResultsStore(np.arange(len(median)), [("Dam", "storage")], {}, runs=len(runs))
    results.get_runs("Dam", "storage")[:] = runs
    assert results.get_series("Dam", "storage").tolist() == median


# ── The example "Water supply system" ─────────────────────────────────────────

WALK = 'A walk through "Water supply system"'


def supply(change=lambda graph: None, seed=1):
    """What is said about the example, after a change to it."""
    graph, settings, _ = ModelSerialiser.load(EXAMPLES["Water supply system"])
    settings.seed = seed
    change(graph)
    outputs = {"dam": ("Dam", "storage"), "short": ("Shortage", "total"), "pump": ("Borehole", "value"),
               "farm": ("Farm_need", "value")}
    chart = TimeHistoryResult("More")
    editing.add(graph, chart)
    for n, (name, output) in enumerate(outputs.values(), 1):
        editing.link(graph, graph.get_element_by_name(name).id, output, chart.id, f"series_{n}")
    results = SimulationRunner(graph, settings).run()
    runs = {key: results.get_runs(graph.get_element_by_name(name).id, output)
            for key, (name, output) in outputs.items()}
    short = summarise(runs["short"], 1.0)
    return {
        "Dam.storage, Last": summarise(runs["dam"], 1.0)["Last"],
        "Dam.storage, Lowest": summarise(runs["dam"], 1.0)["Lowest"],
        "Shortage.total, Last": short["Last"],
        "Borehole.value, Days above 0": summarise(runs["pump"], 1.0)["Days above 0"],
        "Runs with a shortage": ((runs["short"][:, -1] > 1e-6).sum(),),
        "Runs in which the borehole runs": ((runs["pump"] > 0).any(axis=1).sum(),),
        "Runs in which the farm is cut": ((runs["farm"] < 6).any(axis=1).sum(),),
        "Largest shortage of a run (ML)": (runs["short"][:, -1].max(),),
    }


def add_losses(graph):
    """As the guide says: an Expression with this formula, linked to the Sum of all inflows."""
    settings = {label: plain(value) for label, value in table(WALK, "Setting", "Value")}
    assert list(settings) == ["Name", "Formula", "Output units"], f"'{WALK}', the settings of the losses"
    losses   = Expression(settings["Name"], settings["Formula"], settings["Output units"])
    editing.add(graph, losses)
    editing.link(graph, losses.id, "value", graph.get_element_by_name("Inflow").id, "in_4")


def without_borehole(graph):
    set_formula(graph, graph.get_element_by_name("Borehole").id, "Pump * 0")


def test_the_numbers_of_the_walk():
    as_it_is = supply()
    rows = table(WALK, "Series and statistic", "Median", "5% to 95% of the runs")
    assert len(rows) >= 3
    for name, median, reach in rows:
        for cell, value in zip((median, *reach.split(" to ")), as_it_is[plain(name)], strict=True):
            assert agrees(cell, value), f"{name}: {cell} in the guide, and it is {value:.6g}"
    said = [as_it_is, supply(add_losses), supply(without_borehole)]
    rows = table(WALK, "Counted over the 100 runs", "As it is", "With losses", "Without the borehole")
    assert len(rows) >= 3
    for name, *cells in rows:
        for cell, given in zip(cells, said, strict=True):
            assert agrees(cell, given[name][0]), f"{name}: {cell} in the guide, and it is {given[name][0]:.6g}"


def test_the_line_about_the_dam_that_overflows():
    line = only(re.findall(r"^> (.+)$", section(WALK), re.M), "the walk, a line of the run")
    graph, settings, _ = ModelSerialiser.load(EXAMPLES["Water supply system"])
    results = SimulationRunner(graph, settings).run()
    assert [sentences(said) for said in results.notes] == [line] and results.warnings == []


def test_other_seeds_give_other_numbers_of_dry_years():
    rows = table("How many runs", "Random seed", "Runs with a shortage, of 100")
    assert len(rows) >= 3
    for seed, count in rows:
        given = supply(seed=int(seed))["Runs with a shortage"][0]
        assert agrees(count, given), f"seed {seed}: {count} in the guide, and it is {given}"


# ── Links ─────────────────────────────────────────────────────────────────────

def anchors(path):
    """The places that a link can lead to in a file, as GitHub names them."""
    text  = re.sub(r"^```.*?^```", "", path.read_text(encoding="utf-8"), flags=re.MULTILINE | re.DOTALL)
    names = []
    found = []
    for heading in re.findall(r"^#{1,6} (.+?)[ \t]*$", text, flags=re.MULTILINE):
        heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").replace("*", "")
        name    = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        found.append(f"{name}-{names.count(name)}" if name in names else name)
        names.append(name)
    return found


def test_equal_headings_are_counted(tmp_path):
    path = tmp_path / "guide.md"
    path.write_text("## Times\n### Example\n## Units\n### Example\n### Example\n", encoding="utf-8")
    assert anchors(path) == ["times", "example", "units", "example-1", "example-2"]


@pytest.mark.parametrize("name", ["docs/elements.md", "README.md"])
def test_every_link_leads_somewhere(name):
    path, wrong = ROOT / name, []
    text = path.read_text(encoding="utf-8")
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if target.startswith(("https://", "http://")):
            continue
        file, _, place = target.partition("#")
        file = (path.parent / file).resolve() if file else path
        if not file.is_file() or (place and place not in anchors(file)):
            wrong.append(target)
    assert not wrong


def test_the_readme_lists_every_element():
    rows = tables(section("Elements", README))[0][1:]
    links = [re.fullmatch(r"\[(.+)\]\(docs/elements\.md#(.+)\)", row[1]).groups() for row in rows]
    assert links == [(item.label, item.label.lower().replace(" ", "-")) for item in ENTRIES]
    assert [row[0] for row in rows if row[0]] == list(GROUPS)
