# Tabs, Icons and Bottom Line Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stage 2 of the interface refresh: five tabs with icon buttons take the place of the menus, the toolbar and the list on the left, and the bottom line says in plain words what is wrong with the model.

**Architecture:** Every command is one `Command` (a `QAction` with icon, tip and a reason when it is off) that belongs to the window. A `Ribbon` widget shows commands and knows nothing of the model. What is wrong with a model is worked out in `hydrosim/model/problems.py` without Qt, and the bottom line shows it. All colours, fonts and icons come from one place each.

**Tech Stack:** Python 3.11 to 3.14, PyQt6, pytest, pytest-qt. No new packages.

**Spec:** `docs/superpowers/specs/2026-12-24-interface-refresh-design.md`, sections 2 and 5, and "Icons", "Colours" and "Text" of section 6. Picture: `docs/superpowers/specs/2026-12-24-interface-refresh.png`.

## Global Constraints

- A button that does nothing or says "coming soon" is a failure. What belongs to a later stage is left out until then: Tidy up, Copy and Paste (stage 3), Details (stage 4), Find (stage 5), Theme (stage 6).
- Every current shortcut stays: Ctrl+N, O, S, Shift+S, Q, Z, Y, Shift+Z, T, D, L, 0, =, −, Shift+F, F5, Escape, Delete, Backspace.
- Every command has an icon and a word. Bare icons only for those that are also in a tab with their word.
- The row of tabs is 32 px high, the row of buttons 56 px: a 20 px icon above an 11 px word.
- Smallest window: 1024 px wide.
- Text is Segoe UI, at least 11 px. Inputs green, stores blue, formulas violet, charts orange.
- All colours come from `hydrosim/gui/styles/theme.py`.
- Icons are drawn for HydroSim: `hydrosim/resources/icons/<name>.svg`, 20 × 20, `currentColor`, line width 1.7, like those of the elements. No icon is copied from another set or program, and nothing is downloaded.
- Results of every model stay the same to the last bit. The file format does not change. `hydrosim/engine` is not changed; `hydrosim/model` stays free of Qt.
- Labels and messages are plain sentences for a water engineer. No class names, no codes, no "port".
- Settings of the window go into `~/.hydrosim/preferences.json`. Tests never touch the real one.
- The window keeps its `_act_…` names for the commands; the tests of stage 1 use them.

## Review Focus

Inputs the design implies but does not spell out. Each has a test in the task named.

1. A window 1024 px wide, and one with Windows text at 150 %: every command can still be reached (Task 2).
2. After a click on a button the canvas still has the keyboard, so that Delete removes the selected element and not a letter (Task 3).
3. Escape, Ctrl+Z and Delete in a text field or a dialog belong to that field or dialog, also during a run (Task 3).
4. A model in which 12 formulas all use one another: the check after an edit answers within a second (Task 5).
5. A click on a problem of an element that was deleted or undone meanwhile (Task 6).

---

### Task 1: Colours, text and icons from one place

**Files:**
- Create: `hydrosim/gui/icons.py`, the command icons in `hydrosim/resources/icons/`
- Modify: `hydrosim/gui/styles/theme.py`, `hydrosim/gui/styles/stylesheet.qss`, `hydrosim/__main__.py`, `hydrosim/gui/catalogue.py`, and every file under `hydrosim/gui` with a colour or a `QFont` of its own
- Test: `tests/test_gui/test_look.py`

**Interfaces:**
- Produces:
  - `icons.pixmap(name: str, size: int, colour: str) -> QPixmap`: sharp on any scale, drawn once per name, size, colour and scale. `catalogue.Entry.pixmap` uses it.
  - `icons.icon(name: str, colour: str = theme.TEXT_PRIMARY) -> QIcon`: with a picture in `theme.TEXT_FAINT` for a command that is off.
  - `theme.stylesheet() -> str`: `stylesheet.qss` with every `@NAME@` replaced by the constant of that name in `theme.py`; a name that does not exist raises `KeyError`.
  - `theme.font(pixels: int, bold: bool = False, mono: bool = False) -> QFont`: families `Segoe UI`, then what macOS and Linux have; mono `Cascadia Mono`, `Consolas`, then theirs.
  - `theme.CAT_EXPR = "#7650BE"`, its tint in dialogs `"#EFEAF8"`.
- Command icons: `new`, `open`, `recent`, `examples`, `save`, `save_as`, `undo`, `redo`, `delete`, `about`, `exit`, `settings`, `check`, `run`, `stop`, `clear_results`, `debug`, `charts`, `export_chart`, `export_all`, `fit`, `zoom_in`, `zoom_out`, `zoom_100`, `log`, `more`, `error`, `warning`, `note`, `no_problems`.

- [ ] **Step 1: Write the failing tests**

```python
def test_colours_and_fonts_come_from_the_theme():
    own = [f"{path.name}:{number}" for path in GUI.rglob("*.py") if path.name != "theme.py"
           for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
           if re.search(r"#[0-9A-Fa-f]{6}\b|QFont\(", line)]
    assert own == []
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", (GUI / "styles" / "stylesheet.qss").read_text(encoding="utf-8"))

def test_an_icon_is_drawn_once(monkeypatch):      # count the calls of QSvgRenderer
def test_every_icon_can_be_drawn(name):           # all .svg: not empty, only currentColor, 20 x 20
def test_an_icon_that_is_off_is_fainter():
def test_no_text_is_smaller_than_11_pixels(look, window, qtbot):   # window, one old and one new dialog, results
def test_the_text_is_segoe_ui(look, window):      # QFontInfo on Windows, else skipped
def test_formulas_are_violet(window):             # card, link, list, dialog
```

- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** Take the sizes from what is on the screen today, not from the numbers in the code: `QFont(name, 11)` is 11 points, which is 15 px. Colours that differ by a shade become one constant; no two constants for the same use. Series colours of the charts stay as they are.
- [ ] **Step 4: Compare pictures** of the window, one old and one new dialog and the results window before and after. Nothing is cut off that was whole.
- [ ] **Step 5: Run the full suite, commit** `feat: colours, text and icons come from one place, and formulas are violet`

### Task 2: Commands and the ribbon, as widgets of their own

**Files:**
- Create: `hydrosim/gui/commands.py`, `hydrosim/gui/ribbon.py`
- Test: `tests/test_gui/test_ribbon.py`

**Interfaces:**
- Produces:
  - `class Command(QAction)`: `Command(parent, text: str, icon: str, tip: str, shortcuts: Sequence[str] = (), key: str = "")`. Its tooltip is `f"{text} ({key})\n{tip}"`, where `key` is the first shortcut unless it is given. Delete gives only `key="Del"`: the canvas handles that key, and as a shortcut it would not reach the text fields. `set_available(on: bool, reason: str = "")` switches it, and the reason takes the place of the tip while it is off.
  - `@dataclass(frozen=True) class Group: name: str; items: tuple[QAction | QWidget, ...]; folds_into: str = ""` (`folds_into`: name of the icon under which a group that does not fit becomes one button with a menu).
  - `class Ribbon(QWidget)`: `Ribbon(tabs: Mapping[str, Sequence[Group]], always: Sequence[QAction], run: QAction, stop: QAction)`; `current: str` and `show_tab(name)`; `row_shown: bool`, `set_row_shown(on)`, signal `row_toggled(bool)`; `set_progress(fraction: float | None)`, where None means no run: then the green Run button is there, else Stop with a progress line.
- An action with a menu shows a small arrow; one that also does something by itself has the arrow as a part of its own.

- [ ] **Step 1: Write the failing tests** for: heights 32 and 56; a click runs its action once; an action that is off is grey and its tooltip has the reason; double-click on a tab hides the row, again shows it, and a click on a tab while it is hidden shows it too; Run becomes Stop during a run and back; at 1024 px, and with a font of 150 %, `reachable(ribbon) == set(all actions)` for every tab, where `reachable` collects visible buttons and all entries of menus and of "More"; from 1024 to 2560 px and back, buttons come back in their order; a click on a button or a tab does not take the focus, but the Tab key reaches the tabs and then the buttons of the row (`Qt.FocusPolicy.TabFocus`), and the arrow keys change the tab; a screen reader gets each button's word.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** First groups with `folds_into` fold, from the right; then single buttons go into "More", from the right.
- [ ] **Step 4: Look at pictures** at 1024, 1440 and 2560 px, and at scale 150 %.
- [ ] **Step 5: Run the full suite, commit** `feat: commands with a reason when they are off, and a row of tabs`

### Task 3: The window gets its tabs, and the menus and the toolbar go

**Files:**
- Modify: `hydrosim/gui/main_window.py`, `hydrosim/gui/results/hydrograph_widget.py` (the two exports become public), `hydrosim/__main__.py`, `hydrosim/model/serialiser.py` (its message names a menu)
- Test: `tests/test_gui/test_tabs.py`, and the tests that use `_toolbar` or `menuBar`

**Interfaces:**
- Consumes: `Command`, `Group`, `Ribbon` of Task 2.
- Produces: `MainWindow._ribbon`; the commands under their old names, with `_act_results`, `_act_export_chart`, `_act_export_all` new; `ResultWindowManager.export_current()` and `.export_all()`, which open the results window first if it is not shown.

| Tab | Groups |
|---|---|
| Home | New, Open, Recent ▾, Examples ▾, Save, Save as · Undo, Redo, Delete · About, Exit |
| Build | empty until Task 4, so it is left out here, and Home is shown at the start |
| Run | Settings · Run, Stop, Clear results · Debug, with its four levels in its menu |
| Results | Charts, Export chart, Export all |
| View | Fit, Zoom in, Zoom out, 100 % · Log |

Always visible: Save, Undo, Redo, Run.

Reasons when off: Save "There are no changes to save", Undo "There is nothing to undo", Redo "There is nothing to redo", Delete "Select an element or a link first", Run "Add elements first" or "A run is going on", Stop "No run is going on", Charts, both exports and Clear results "Run the model first", Recent "You have not opened a model yet". Save stays on for a model without a file.

- [ ] **Step 1: Write the failing tests** for: `menuBar()` has no entries; the tabs and words of the table, in order; every shortcut of the Global Constraints works in a shown window and none is given twice; every reason above; after a click on Undo and on a tab, Delete still removes the selected element; Escape in an open dialog during a run closes the dialog and the run goes on; Ctrl+Z in a text field undoes the typing only; hiding the row is remembered in the preferences and holds after a new start; 1024 × 700 is possible; Charts opens the results window also when the results are out of date; both exports from the tab.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** `_Toolbar` and `_setup_menus` go. The text on the time step moves to the present bottom line, on the left of the zoom, until Task 6 gives it its new form; the banner stays until then too. Commands are added to the window with `addAction`, or their shortcuts die with the menus. Every text that names a menu names the tab now, as "Run > Settings".
- [ ] **Step 4: Run the full suite, commit** `feat: five tabs take the place of the menus and the toolbar`

### Task 4: The Build tab, and the list on the left goes

**Files:**
- Create: `hydrosim/gui/element_button.py`
- Modify: `hydrosim/gui/main_window.py`, `hydrosim/gui/canvas/scene.py`, `hydrosim/gui/canvas/view.py`
- Delete: `hydrosim/gui/palette/`
- Test: `tests/test_gui/test_build_tab.py`, `tests/test_gui/test_catalogue.py`

**Interfaces:**
- Produces: `ElementButton(entry: catalogue.Entry)` with signal `add_requested(str)` and the drag that `HydroView` accepts today; `HydroScene.free_place(near: QPointF, size: QSizeF) -> QPointF`, the nearest place on the 20 px grid where no card is touched.

- [ ] **Step 1: Write the failing tests** for: five groups with the 20 elements of the catalogue in its order; icon in the colour of its category; tooltip is the description; a click adds the element in the middle of the view, selects it and opens its dialog, one undo step; ten clicks on Constant give ten cards that do not touch; dragging a button drops the element where the mouse is let go; the same from the menu of a folded group, by a click; at 1024 px every element can be reached; Build is the tab at the start; the canvas begins at the left edge.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** If the user cancels the dialog of a new element, the element stays, as today.
- [ ] **Step 4: Run the full suite, commit** `feat: the Build tab has all elements, and the list on the left goes`

### Task 5: What is wrong with a model, in plain words

**Files:**
- Create: `hydrosim/model/problems.py`
- Modify: `hydrosim/model/validator.py`
- Test: `tests/test_model/test_problems.py`

**Interfaces:**
- Produces: `class Level(IntEnum): NOTE = 0; WARNING = 1; ERROR = 2`; `@dataclass(frozen=True) class Problem: level: Level; text: str; advice: str = ""; element_id: str | None = None`; `problems_of(graph: ModelGraph, settings: SimulationSettings) -> list[Problem]`, errors first, then in the order of the elements; `counted(problems) -> int`, those that are no notes.

- Error: all that `validate_all(settings)` reports. Warning: units that do not match, a time series that is too short, a loop that is read one step late, names. Note: an element without links, one without a description, nothing linked to a chart. A model without elements has no problems at all.
- An element without links whose settings are wrong is a note too, and says what is wrong: it does not stop a run.

- [ ] **Step 1: Write the failing tests**

```python
def test_the_examples_have_no_problems(example):    # all examples and the models of tests/test_model
    assert counted(problems_of(*example)) == 0

def test_a_missing_link_is_said_in_plain_words():
    assert texts(model_with_an_empty_store) == ["'Dam' has nothing linked to its input 'inflow'"]

def test_many_loops_are_found_quickly():
    names = [f"F{i}" for i in range(12)]            # each uses all others
    ...
    assert seconds < 1 and len(errors) == 1 and "F0" in errors[0].text
```

  and one for each kind above with its exact text; no text holds "port", "None", "ERR" or a class name (over all errors and warnings that the tests of the model produce).
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** A loop is told by one example, the shortest: never list all of them. The log of a run uses the same texts.
- [ ] **Step 4: Measure** `problems_of` on 200 elements with 10 time series of 10,000 rows: at most 50 ms, else say in the report what takes the time.
- [ ] **Step 5: Run the full suite, commit** `feat: problems of a model in plain words, also with many loops`

### Task 6: The bottom line, the list of problems, and a log that stays closed

**Files:**
- Create: `hydrosim/gui/bottom_line.py`, `hydrosim/gui/problem_list.py`
- Modify: `hydrosim/gui/main_window.py`, `hydrosim/gui/canvas/view.py` (`show_element(element_id)`: select and centre), `hydrosim/gui/results/hydrograph_widget.py` (the note on old results)
- Test: `tests/test_gui/test_bottom_line.py`

**Interfaces:**
- Consumes: `problems_of`, `counted`, `Level` of Task 5; `Command`, `icons`.
- Produces: `BottomLine` with `set_model(name)`, `set_problems(list[Problem])`, `set_run(state, text)`, `set_step(text)`, `set_zoom(percent)`, signals `problems_clicked`, `run_clicked`, `zoom_in_clicked`, `zoom_out_clicked`, `zoom_reset_clicked`; `ProblemList` with `show_problems(list[Problem], of_the_run: list[str])` and signal `element_clicked(str)`.

From left to right: name · problems · state of the run · step · zoom.

- Problems: "No problems" with a green tick, "1 problem" or "2 problems" in amber, in red if one is an error. Checked 300 ms after the last change, never during one. A click opens the list above the line.
- The list has the errors, the warnings, the notes, and under "In the last run" the lines of `results.warnings`. A click on one with an element selects and centres it. The element may be gone: then nothing happens and the list is brought up to date.
- State: "Ready", "Running, 40 %", "Finished, 365 steps", "Finished, 100 runs of 365 steps", "Stopped", "Results out of date" with a Run button, "New results are ready" while a dialog of the results window holds them back. After a file is saved or opened, that is said until the next edit, as today.
- Step: "Daily, 365 steps", "Hourly, 8,760 steps", else "Step 6 hours, 1,460 steps"; with ", 100 runs" if there are more than one.
- The yellow banner and the text at the right of the toolbar go. The results window has the note "The model has changed since this run" while its results are out of date.
- Run tab: "Check" is added before Run. It opens the list, also if there are no problems.
- Run with errors opens the list and no message box. A run that fails opens it too, with the reason.
- The log opens only by its command, or when debug mode is switched on. The debug mode keeps its message in the log.

- [ ] **Step 1: Write the failing tests** for each line above, with the exact texts; ten quick edits give one check; opening a model, saving, a warning and a run leave the log closed; a problem of a deleted element; the list closes with Escape and gives the keyboard back to the canvas; the line fits at 1024 px with a name of 60 characters, which is shortened with "…" and whole in its tooltip; the list can be used with the keyboard alone.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** `_StatusBar`, the banner and `set_sim_state` go.
- [ ] **Step 4: Look at pictures** of the line in each state, and of the list with errors, warnings, notes and messages of a run.
- [ ] **Step 5: Run the full suite, commit** `feat: the bottom line names problems, and the log opens only when asked`

### Task 7: Guide, README and pictures

**Files:**
- Modify: `README.md`, `docs/elements.md`, `docs/superpowers/specs/2026-12-24-interface-refresh-design.md` (status line; what was built otherwise)
- Replace: `docs/screenshot.png`, `docs/guide_canvas.png`; delete `docs/ss_*.png` if nothing links to them
- Test: `tests/test_gui/test_guide.py`

- [ ] **Step 1: Write the failing test:** every path in the guide and the README such as **Run > Settings** names a tab and a button that exist.
- [ ] **Step 2: Bring the texts in line with the window.** Shortcuts in a table in the README.
- [ ] **Step 3: Make the pictures** from "Water supply system" at 1440 × 860, on the native platform, without touching the user's desktop or clipboard.
- [ ] **Step 4: Run the full suite, commit** `docs: guide, README and pictures show the new window`

## Afterwards (controller)

The whole routine in the real window on Windows, with a fresh home folder: first start, example, Build tab by click, undo, problems, run, charts, both exports, save, open, close. Then the full suite on Python 3.11 to 3.14, and the review of the whole stage.
