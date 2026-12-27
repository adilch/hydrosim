# Compact Canvas Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stage 3 of the interface refresh: small cards with one dot on each side, links made by a drop on an element, adding without a pop-up, copy and paste, tidy up, and marks on the cards for what is wrong.

**Architecture:** What a drop can mean, what a copy is and where Tidy up puts the elements is worked out in `hydrosim/model` without Qt (`editing.py`, `layout.py`). The scene draws cards and links and reports what the user does; the window applies every change through `editing` and `_after_edit()`, so each is one undo step. `card_size()` is the one source for the size of a card.

**Tech Stack:** Python 3.11 to 3.14, PyQt6, pytest, pytest-qt. No new packages.

**Spec:** `docs/superpowers/specs/2026-12-24-interface-refresh-design.md`, section 3 ("The canvas"), the marks of section 5, and the points for stage 3 under "Found while the elements were built" and "Found while stage 2 was built". Picture: `docs/superpowers/specs/2026-12-24-interface-refresh.png`.

## Global Constraints

- A card is 40 px high and 120, 140, 160 or 180 px wide. It shows its icon, its name and one more line. The internal id is not shown.
- Saved positions are kept as they are. Only the user moving a card, Paste and Tidy up set positions.
- Until stage 4: a double click on a card opens its present dialog, a new element is only selected, and a drop on a formula that does not use the element yet opens the present formula dialog.
- A button that does nothing or says "coming soon" is a failure. Details (stage 4), Find (stage 5) and Theme (stage 6) stay out.
- Every current shortcut stays: Ctrl+N, O, S, Shift+S, Q, Z, Y, Shift+Z, T, D, L, 0, =, −, Shift+F, F5, Escape, Delete, Backspace. New: Ctrl+C, Ctrl+V. There is none for duplicating, as Ctrl+D is Debug.
- Every command has an icon and a word. Icons are drawn for HydroSim like those in `hydrosim/resources/icons/`: 20 × 20, `currentColor`, line width 1.7. None is copied from another set or program, and nothing is downloaded.
- Panning stays on the middle button and on Space with a drag.
- Text is Segoe UI, at least 11 px, and text that is on has a contrast of at least 4.5 to 1. All colours and sizes of the look come from `hydrosim/gui/styles/theme.py`.
- Results of every model stay the same to the last bit. The file format does not change. `hydrosim/engine` is not changed; `hydrosim/model` stays free of Qt.
- Every change of the model goes through `hydrosim/model/editing.py` and `MainWindow._after_edit()`, and is one undo step. A change that changes nothing is no step.
- Labels and messages are plain sentences for a water engineer. No class names, no codes, no "port".
- Smallest window: 1024 px wide. With 200 elements an edit is shown as fast as before.
- A card's shadow stays painted. It must not become a `QGraphicsDropShadowEffect` (see the comment in `element_item.py`).
- Tests never touch the real `~/.hydrosim`, nor the clipboard or desktop of the person who runs them.
- `sampleWaterBalance.pdf` in the project folder belongs to the user and stays out of every commit.
- Commit messages end with the line `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

Inputs the design implies but does not spell out. Each has a test in the task named.

1. Names that are long, or wide in the font of the machine: the card is never wider than 180 px, the name ends in "…", and the tooltip has it in full (Task 2).
2. A drop of any of the 20 kinds of element on any other: it gives a link, a menu or a reason, and never an error (Tasks 1 and 2).
3. Undo after each new kind of change (link by a drop, move with snapping, paste, tidy up) brings back exactly the model of before, in one step (Tasks 2, 4, 5 and 6).
4. Paste when the originals were renamed or deleted meanwhile, twice in a row, of a name that ends in a number, and into another model whose elements the copied formulas do not find (Task 5).
5. Old files: positions that are not on the grid, all elements in one place, and a model of 200 elements with loops (Tasks 4 and 6).

---

### Task 1: What a drop of one element on another can mean

**Files:**
- Modify: `hydrosim/model/editing.py`
- Test: `tests/test_model/test_editing.py`

**Interfaces:**
- Produces, in `editing.py`:

```python
@dataclass(frozen=True)
class LinkChoice:
    from_port: str      # an output of the source
    to_port:   str      # an input of the target, or "" if the formula of the target has to name the source first
    names:     str = "" # only with to_port "": what to write into that formula, "Rain" or "S.overflow"

    @property
    def label(self) -> str: ...     # "overflow → inflow"; with to_port "": "overflow → formula"

def link_choices(graph: ModelGraph, from_id: str, to_id: str) -> list[LinkChoice]: ...
def no_link_reason(graph: ModelGraph, from_id: str, to_id: str) -> str: ...   # "" if there are choices
```

Rules, in this order:

1. The same element twice, or a source without an output (a chart): no choice.
2. A link that `ModelGraph.would_loop(from_id, to_id)` refuses: no choice.
3. **The target reads its inputs from its formulas** (as `_with_formulas()` tells): one choice for each of its inputs that is open and names an output of the source, as `named_output()` reads it. If no input names the source and the target is an `Expression`: one choice for each output of the source with `to_port=""`, and `names` the way a formula writes that output (the bare name for `main_output()`, else `Name.output`). Any other target whose formulas do not name the source: no choice.
4. **Any other target:** each output of the source with each open input of the target, outputs first. Of the inputs that grow (`GROWING_INPUT`: the series of a chart, the inputs of a Sum, the inflows of a Pool) only the first open one is offered.
5. An input that has a link is never offered.

Reasons, one sentence each, with the names of the elements in single quotes: an element cannot be linked to itself; the source is a chart and only shows values; the link would make a loop (with `BREAK_A_LOOP`); the target takes no input; every input of the target has a link already; a chart shows the most series already, with the number; the target is linked to the source already; the formulas of the target do not use the source, so open it and write the name there.

- [ ] **Step 1: Write the failing tests** for: Constant on Water Store gives `inflow` and `outflow`; with `inflow` linked only `outflow`; with both linked none, and the reason; Water Store on a chart gives its three outputs to `series_1`, and after a link to `series_2`; a chart with 8 series gives none, and the reason has "8"; Constant on an Expression that names it gives one choice with that input; on one that names it and is linked: none, with the reason; on an Expression that does not name it: `LinkChoice("value", "", "Rain")`; Water Store on such an Expression: `S`, `S.overflow`, `S.deficit` in `names`; on a Selector that does not name it: none, with the reason; a drop that would close a loop of formulas: none, with the reason; from a store back to what feeds it: allowed; a drop on itself and from a chart: none, with the reasons; the labels. **Review Focus 2:** for every pair of the 20 types in `ELEMENT_TYPES`, each as a new element with its defaults: `link_choices` and `no_link_reason` do not raise, exactly one of them is empty, and `link()` accepts every choice that has a `to_port`. No reason contains a word that `tests/helpers.py::words_of_a_programmer` finds.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** Nothing in the window uses it yet.
- [ ] **Step 4: Run the full suite, commit** `feat: what a drop of one element on another can mean`

### Task 2: Small cards with one dot on each side, and links by a drop

**Files:**
- Modify: `hydrosim/gui/canvas/element_item.py`, `hydrosim/gui/canvas/port_item.py`, `hydrosim/gui/canvas/scene.py`, `hydrosim/gui/canvas/connection_item.py`, `hydrosim/gui/styles/theme.py`, `hydrosim/gui/main_window.py`, `hydrosim/gui/dialogs/expression_dialog.py`, `tests/test_gui/conftest.py`, and the tests that use dots of single inputs and outputs
- Test: `tests/test_gui/test_cards.py` (new)

**Interfaces:**
- Consumes: `editing.link_choices`, `editing.no_link_reason`, `LinkChoice` (Task 1).
- Produces:
  - `card_size(element) -> QSizeF`: 40 high; the smallest of 120, 140, 160, 180 wide in which the name fits, else 180. `theme.CARD_HEIGHT = 40` and `theme.CARD_WIDTHS = (120, 140, 160, 180)`; `CARD_WIDTH`, `CARD_TOP_BAR_H` and `PORT_ROW_HEIGHT` go. Nothing but `card_size()` works out the size of a card.
  - `second_line(element) -> str` in `element_item.py`.
  - `ElementItem.dot(side: PortType) -> PortItem | None` in place of `get_port_item`. `PortItem(side: PortType, category: str, parent)` has `.side` and no `.port`.
  - `HydroScene.link_dropped = pyqtSignal(str, str, QPoint)`: source id, target id, place on the screen. `connection_requested` goes. So do the signals `element_added` and `element_removed`, which nothing uses.
  - `ExpressionDialog(element, graph, parent=None, insert: str = "")`: opens with `insert` added to the formula, after a space if the formula is not empty.
  - `tests/test_gui/conftest.py`: `draw_link(window, qtbot, source, output, target, input_name)` keeps its signature: it drags from the right dot of the source onto the card of the target and, if a menu opens, chooses "output → input". `choose_link(label)` chooses in that menu. `assert_in_step()` checks the new dots.

**The card:** white with round corners, a border of 1 px, 2 px in `SEL_BLUE` when selected, and the painted shadow. At the left the icon on a small tile in a tint of the colour of its category. Beside it the name (13 px, one line, "…" at the end if it does not fit in 180 px) and under it the second line (11 px, `TEXT_SECONDARY`). No coloured bar at the top, no id, no names of inputs or outputs.

| Element | `second_line` |
|---|---|
| Constant | value and units: "0.25", "1.2 mm/day" |
| Time Series | "365 rows", "1 row" |
| Water Store, Reservoir | starting storage or volume with its units, "110 mm", after a small bar that shows how full it is |
| Expression | its units; without units ("" or "-") the formula |
| Time History | "2 series", "1 series", "No series": the inputs that have a link. The card is told the number by the scene |
| the other 14 | `element.summary()`; if that is empty, the label of the kind from the catalogue |

**Tooltip of a card:** the full name and the kind, the description if there is one, the formulas if it has any, then its inputs and its outputs with their units.

**Dots:** one at the middle of the left edge if the element has an input or reads its inputs from formulas, one at the middle of the right edge if it has an output. A dot is filled when one of its links exists, else hollow (left) or paler (right). The right dot's tooltip says that it is dragged onto another element.

**A link is made** by a drag from the right dot that ends anywhere on another card, also on one of its dots. Released elsewhere, nothing happens. Escape ends the drag, as today. The dots are no longer coloured green and red during the drag. The window then asks `link_choices`:

- none: `no_link_reason` is shown at the pointer for a few seconds, and the model stays as it is;
- one: it is made at once;
- several: a menu at the pointer lists their labels, and the one chosen is made. Escape or a click outside makes none.

A choice with a `to_port` is `editing.link()` and `_after_edit()`. One without opens the formula dialog of the target with `names` inserted; the link appears when the user accepts a formula that is valid, as after any edit of a formula.

**Links** start at the right dot of their source and end at the left dot of their target. Their tooltip names both ends: "SoilMoisture.overflow → ShallowGroundwater.inflow".

**Results:** a chart that has results keeps its green dot, now at the right end of its second line, where it touches neither the name nor the corner of the card.

- [ ] **Step 1: Write the failing tests** for: the sizes of cards for names of 3, 14 and 18 letters and for one of 60, which is 180 wide, ends in "…" when drawn and is whole in the tooltip (**Review Focus 1**; also with the fonts scaled by 1.5); with the real font (`real_font`) none of the names in the three example models is shortened, and the cards of the Hawkesbury model cover at most 65,350 px² together, a quarter of before; `second_line` for every row of the table, with a Constant of 50,000,000 and one without units; the outline of a card is `card_size()` whatever its inputs; a card has at most two dots, none on the left for a Constant, none on the right for a chart, one on the left for an Expression without a formula; a dot is filled exactly when a link uses its side; every link ends at the two dots, also after a move and after an undo; a drag from Daily_Rainfall onto the middle of a new chart links it, in one undo step, and undo brings back the model of before (**Review Focus 3**); a drag from a Constant onto a Water Store opens a menu with "value → inflow" and "value → outflow", the one chosen is made, Escape makes none and leaves no undo step; a drag onto a card with all inputs linked shows the reason at the pointer and changes nothing; a drag onto an Expression that does not use the element opens its dialog with the name in the formula, OK links it and Cancel changes nothing; a drag released on empty canvas or on the source does nothing; the mouse is free after each of these; an undo by Ctrl+Z during the drag ends it; **Review Focus 2:** with one card of each of the 20 kinds, a drop of each on each raises nothing (menus are closed with Escape, dialogs cancelled); the tooltip of a card, and of a link also after its source was renamed; a chart with results shows its green dot, and none after Clear results; `draw_link` still links as the tests of stage 1 expect.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.** Bring the existing tests in line where they looked for a dot of a single input or output. Reword the two comments that say "Phase 8".
- [ ] **Step 4: Run the full suite, commit** `feat: small cards with one dot each side, and links by a drop on an element`

### Task 3: Links that can be told apart, and a lighter grid

**Files:**
- Modify: `hydrosim/gui/canvas/connection_item.py`, `hydrosim/gui/canvas/scene.py`, `hydrosim/gui/styles/theme.py`
- Test: `tests/test_gui/test_links.py` (new)

**Interfaces:**
- Consumes: `ElementItem.dot()` (Task 2).
- Produces: `grid_step(zoom: float) -> int` in `scene.py`: 20 from 70 % upward, 40 below. `theme.CONN_FADED_OPACITY = 0.25`.

- Several links between the same two elements lie side by side: their ends are 6 px apart, one above the other around the dots, in the order of the outputs of the source. One link alone ends at the dots as before.
- While at least one card is selected, the links of the selected cards are drawn at full strength and all others at `CONN_FADED_OPACITY`. With no card selected all are as today. A selected link is blue as today.
- A click within 4 px of a link selects it, so that one of several side by side can be deleted.
- The grid is drawn in one call, and with the step of `grid_step()`.

- [ ] **Step 1: Write the failing tests** for: three links from SoilMoisture to a chart end 6 px apart and none on another; after one is deleted the two left are 6 px apart around the dots; one link ends at the dots; the order follows the outputs after a save and reopen; selecting SoilMoisture leaves its links at full strength and fades the others, and clearing the selection brings all back; a selected link stays blue beside a selected card; a click 3 px beside a link selects it, one 8 px away does not; Delete then removes that link alone, in one undo step; `grid_step` at 40, 69, 70, 100 and 200 %.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite, commit** `feat: links side by side, links of the selection stand out, a lighter grid`

### Task 4: Adding, selecting and moving without a pop-up, and a model that opens fitted

**Files:**
- Create: `hydrosim/gui/add_box.py`
- Modify: `hydrosim/gui/main_window.py`, `hydrosim/gui/canvas/view.py`, `hydrosim/gui/canvas/element_item.py`, `tests/test_gui/conftest.py` (`add_by_click`)
- Test: `tests/test_gui/test_adding.py` (new)

**Interfaces:**
- Produces:
  - `AddBox(parent: QWidget)` with `open_at(place: QPoint)` and signal `chosen(str)` (the type of element).
  - `HydroView.empty_double_clicked = pyqtSignal(QPointF)`, the place on the scene.
  - `HydroView.zoom_to_fit(most: float = ZOOM_MAX)`: the zoom that is shown and the one that is told are always the same.

- **Adding:** a new element, however it was added, is selected alone, and no dialog opens. A double click on its card opens the dialog, as today.
- **Add box:** a double click on empty canvas opens a field there with the 20 elements listed under it, each with its icon and label. Typing narrows the list to those whose label, group or description has the typed text, in any case. Up and Down move in the list, Enter or a click adds that element with its top left corner at the place of the grid nearest to the double click, and it is selected. Escape or a click outside closes the box and adds nothing. With nothing left in the list, Enter does nothing.
- **Selecting:** a drag with the left button on empty canvas draws a box, and what it touches is selected. Ctrl adds to the selection.
- **Moving:** a card that is dragged lands on the 20 px grid, in x and in y. With Alt held it moves freely. A card that is not dragged keeps its place, also one that is not on the grid.
- **Opening:** after a model was opened from a file, an example, the recent files or an autosave, it is fitted into the view at no more than 100 %. If the window is not shown yet, that happens when it is. An empty model is shown at 100 %. Undo, redo and edits never move the view. **View > Fit** goes up to 200 % as today.

- [ ] **Step 1: Write the failing tests** for: a click on a Build button, a drag from it and the add box each add one selected element without a dialog, in one undo step; the tests of the Build tab hold with `add_by_click` no longer handling a dialog; a double click on a card still opens its dialog; a double click on empty canvas opens the box there, and one on a card or a link does not; "res" leaves Reservoir, "stores" the four stores, "zzz" nothing; Enter adds the first of the list at the grid place nearest to the double click; Up, Down and a click; Escape adds nothing and gives the keyboard back to the canvas, so that Delete then removes the selected card; Ctrl+Z typed in the field does not undo the model; a drag on empty canvas selects the cards and links that the box touches, and Ctrl adds; Space with a drag and the middle button still pan and select nothing; a card dragged by 33 px lands on the grid and is one undo step that brings back the exact place of before (**Review Focus 3**); with Alt it lands 33 px away; **Review Focus 5:** in a model with all places off the grid, dragging one card leaves the others where they were, and opening and saving it changes no position; the Hawkesbury model opens fitted with all cards in view at no more than 100 %; a model of two cards opens at 100 %, not above; one opened before the window is shown is fitted once it is; after an undo the view is where it was; after `zoom_to_fit` the transform of the view and the zoom in the bottom line agree, also for one card alone.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite, commit** `feat: adding without a pop-up, a box to select, cards that snap to the grid, and models that open fitted`

### Task 5: Copy and paste

**Files:**
- Create: `hydrosim/resources/icons/copy.svg`, `hydrosim/resources/icons/paste.svg`
- Modify: `hydrosim/model/editing.py`, `hydrosim/gui/main_window.py`
- Test: `tests/test_model/test_editing.py`, `tests/test_gui/test_copy_paste.py` (new)

**Interfaces:**
- Produces, in `editing.py`:

```python
def copy(graph: ModelGraph, element_ids: Iterable[str]) -> str: ...
    # text that paste() reads: these elements and the links among them. "" for none
def paste(graph: ModelGraph, copied: str, shift: tuple[float, float] = (20.0, 20.0)) -> list[str]: ...
    # adds the copies, each `shift` away from where its original was; returns their ids in the order of the copy
```

- A copy of `RunoffRate` is called `RunoffRate_2`, the next `RunoffRate_3`; a copy of `Tank_2` is `Tank_3`. A name is free by the rule of `free_name()`: no element has it and no formula mentions it.
- Links among the copied elements are copied. Links to and from elements outside are not, except through formulas: a copied formula names the copies where its inputs were copied too, and the originals where they were not, and is linked to them where they exist, so it works at once.
- What the formula of a copy names and the model does not have stays in the formula as an open input, as after any edit.
- `paste()` raises `EditError` and changes nothing for a text that is not a copy.
- **Home > Copy** (`Ctrl+C`) and **Home > Paste** (`Ctrl+V`) stand after Delete, as `_act_copy` and `_act_paste`. Copy is off without a selected card ("Select an element first"), Paste before anything was copied ("Copy an element first"). Selected links alone are not copied.
- The window keeps the copy itself, in a field. It is not put on the clipboard of Windows. It stays when another model is opened, so that elements can be taken from one model into another.
- Paste is one undo step. The copies are selected alone and brought into view. Each further paste of the same copy lies another 20 px to the right and down.
- In a text field, Ctrl+C and Ctrl+V copy and paste text as always.

- [ ] **Step 1: Write the failing tests**, without a window: a copy of the six elements from Daily_Rainfall to SoilMoisture of the Hawkesbury model pasted into the same model: names, the formulas of the copies name the copies, the links among them are there, none goes to an original; a copy of RunoffRate alone names and is linked to the original Daily_Rainfall and RunoffCoeff; a copied store has no inflow; a copied chart keeps the series that come from copies, on the same inputs, and loses the others; positions; the ids of the copies are new and the originals are untouched; saving and reopening after a paste gives the same model; `copy` writes nothing into the graph; garbage raises `EditError` and changes nothing. **Review Focus 4:** paste twice gives `_2` and `_3`; a copy of `Tank_2` beside a `Tank_3` is `Tank_4`; paste after the original was renamed, and after it was deleted; paste into an empty model, where the formulas keep their names and the inputs are open; paste of a formula 9,990 characters long whose names get longer. The random sequences of edits in `tests/test_model/test_editing.py` take copy and paste as two more edits. With the window: Ctrl+C then Ctrl+V on a selection of three; one undo brings back the model of before (**Review Focus 3**); the copies are selected; the two commands are off with their reasons and on at the right moments; a second paste is 40 px away; paste after New; Ctrl+C in the field of the add box copies its text and no element; the icons are drawn and have the form the constraints ask for; the Home tab at 1024 px still reaches every command.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite, commit** `feat: copy and paste of elements`

### Task 6: Tidy up

**Files:**
- Create: `hydrosim/model/layout.py`, `hydrosim/resources/icons/tidy.svg`
- Modify: `hydrosim/gui/main_window.py`
- Test: `tests/test_model/test_layout.py` (new), `tests/test_gui/test_tidy.py` (new)

**Interfaces:**
- Consumes: `card_size()` (Task 2), `HydroView.zoom_to_fit(most)` (Task 4), `editing.move()`.
- Produces, in `layout.py`, without Qt:

```python
def tidy(graph: ModelGraph, sizes: Mapping[str, tuple[float, float]]) -> dict[str, tuple[float, float]]: ...
    # a place for every element, given the width and height of its card
def all_in_one_place(graph: ModelGraph) -> bool: ...
    # at least two elements, and all at the same position
```

- **Columns:** an element with no link coming in is in the first column. Every other one is one column to the right of the last of its sources. Charts are all in one column, to the right of everything else. A link that closes a loop does not count: of the links of a loop, the one that goes back to the element that was added to the model first.
- **Rows:** in a column, elements stand in the order of the average row of their sources, and where that says nothing, in the order they have from top to bottom now. Elements without any link stand at the bottom of the first column.
- **Places:** all on the 20 px grid. A column begins 80 px right of the widest card of the column before it. Cards of a column are 20 px apart. The top left corner of the whole is where the top left corner of the model was, moved to the grid.
- No two cards touch, whatever the model.
- **Build > Tidy up** (`_act_tidy`, no key) stands in a group of its own at the end of the Build tab. It is off with fewer than two elements ("Add at least two elements first"). It is one undo step, and then the model is fitted into the view at no more than 100 %. If every element stands where it would be put, nothing changes and there is no step.
- A file in which `all_in_one_place()` is tidied when it is opened, before it is shown. That is no undo step, and the model does not count as changed.

- [ ] **Step 1: Write the failing tests**, without a window: the Hawkesbury model gives six columns: its four inputs, RunoffRate and ActualET, NetSoilInflow, SoilMoisture, ShallowGroundwater, and both charts in the last; a chain of five; an element with two sources stands right of the later one; two stores that feed each other; a loop of three formulas through a Lag; elements without links; a model of one element; every place is a multiple of 20; no two cards touch, for the three example models and for 50 random models of 30 elements; the top left corner stays; tidying twice changes nothing the second time; the graph is not changed by `tidy`; **Review Focus 5:** 200 elements with loops take under a second. With the window: the button stands at the end of Build, is off for one element with its reason, and at 1024 px can still be reached; a click is one undo step that brings back every place (**Review Focus 3**), and the model is fitted afterwards; a second click adds no step; a file with all elements at one place opens tidied, without the star in the title and with nothing to undo; a file with two of three elements at one place opens as it is; the icon.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite, commit** `feat: Tidy up puts a model into columns`

### Task 7: Marks on the cards, and lines of the last run that lead to their element

**Files:**
- Modify: `hydrosim/model/problems.py`, `hydrosim/gui/canvas/element_item.py`, `hydrosim/gui/canvas/scene.py`, `hydrosim/gui/main_window.py`, and the sentences in `README.md`, `docs/` and the design that say that lines of the last run only name their element
- Test: `tests/test_gui/test_marks.py` (new), `tests/test_model/test_problems.py`

**Interfaces:**
- Produces:
  - `element_named_in(graph: ModelGraph, line: str) -> str | None` in `problems.py`: the id of the element whose name stands in single quotes at the beginning of the line, if exactly one element has that name.
  - `HydroScene.mark_problems(marks: Mapping[str, tuple[Level, Sequence[str]]])`: these cards get a mark, all others lose theirs.

- A card whose element has a problem that is counted carries a small round mark on its top right corner: red (`ERR_RED`) if one of them stops the run, amber (`WARN_AMBER`) otherwise. The texts stand at the end of the tooltip of the card, each on a line of its own. Notes, which are not counted, give no mark.
- What counts is what the bottom line counts: the problems of the model, and what the last run said as long as its results are current.
- A line of the last run gets the element that `element_named_in` finds. A click on it in the list then shows the element, as for a problem of the model. The engine is not changed for this.
- The green dot of a chart that has results stays where Task 2 put it, and does not touch the mark.

- [ ] **Step 1: Write the failing tests** for: `element_named_in` for a line of a run, a line without a name, a name that no element has, one that two have, and a name inside the line but not at its beginning; a formula with an unknown name gives its card a red mark, and repairing it takes the mark away after the check; a too short Time Series gives amber; both on one card give red, and the tooltip has both texts; an element without links has no mark; a division by 0 in a run gives the card of the formula an amber mark, which goes when the model changes and comes back with an undo; a click on that line in the list selects the element and brings it into view; a line about an element that was deleted since does nothing; after Clear results no mark of a run is left; New leaves no mark; a chart with results shows its green dot and a mark together.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite, commit** `feat: marks on the cards for what is wrong, and lines of the last run lead to their element`

### Task 8: Guide, README, design and pictures

**Files:**
- Modify: `README.md`, `docs/elements.md`, `docs/superpowers/specs/2026-12-24-interface-refresh-design.md`, `docs/screenshot.png`, `docs/guide_canvas.png`, `docs/guide_problems.png`, `tests/test_gui/test_guide.py`

- README and guide say how a model is built now: adding by a click, a drag or a double click on the canvas; linking by a drag from the right dot onto an element, with the menu and the formula case; selecting with a box; the grid and Alt; copy and paste, with what a copy keeps; Tidy up; the marks. The table of keys gets Ctrl+C and Ctrl+V, and "Where Things Are Now" gets the lines for what moved in this stage, such as the names of inputs and outputs, which are now in the tooltip and the menu.
- Every text that still describes the large cards, the dots of single inputs, or a dialog that opens for a new element is corrected.
- The design gets the date of stage 3 in its status line and, where something was built otherwise than it says, what was built. The points of "Found while…" that this stage settled are taken out there.
- The three pictures are taken again from the app itself, in a window of 1440 × 860 with the font of Windows: the Hawkesbury model after a run, the list of problems with a mark on a card, and the canvas of the guide.

- [ ] **Step 1: Write the failing tests** in `test_guide.py`, in the way of the tests there: every command, tab and key that the texts name exists; Ctrl+C and Ctrl+V are in the table of keys; the texts no longer say what stage 3 ended.
- [ ] **Step 2: Run them, expect failures.**
- [ ] **Step 3: Write the texts and take the pictures.**
- [ ] **Step 4: Run the full suite, commit** `docs: the compact canvas in the guide, the README and the pictures`
