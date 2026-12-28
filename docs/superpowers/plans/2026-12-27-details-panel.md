# Details Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stage 4 of the interface refresh: a panel on the right shows what is selected and lets its values be set in place, so that no element needs a dialog any more.

**Architecture:** Every kind of element lists its values as `FIELDS`, so that one form (`FieldForm`) serves all 20 kinds and `hydrosim/model/editing.py` checks and sets every value without Qt. `DetailsPanel` shows the model as the window hands it over after every change and every selection; it changes the model only through `editing` and then tells the window, which calls `_after_edit()`. Tables and the large formula box open in windows of their own with OK and Cancel.

**Tech Stack:** Python 3.11 to 3.14, PyQt6, pytest, pytest-qt. No new packages.

**Spec:** `docs/superpowers/specs/2026-12-24-interface-refresh-design.md`, section 4 ("Details panel"), the last sentence of "Adding" in section 3, and the points for stage 4 under "Found while the elements were built", "Found while stage 2 was built" and "Found while stage 3 was built". Picture: `docs/superpowers/specs/2026-12-24-interface-refresh.png` (the panel on its right side).

## Global Constraints

- The panel stands on the right of the canvas, below the tabs and above the bottom line. It is 280 px wide at first, can be dragged from 260 to 420 px, and can be hidden. Hidden, the canvas has the full width.
- The panel has no OK button. A value takes effect on Enter or on leaving its field, a choice at once, and so does the check box for no value when it is ticked; when it is unticked it waits for the number. A value that is not allowed is marked red with the reason, and the model keeps the previous one.
- Every change of the model goes through `hydrosim/model/editing.py` and `MainWindow._after_edit()`, and is one undo step. A change that changes nothing is no step.
- The panel always shows the model as it is: after an edit, an undo, a redo, another selection, another model.
- A setting has the same words in the panel, in the guide (`docs/elements.md`) and in the messages. Where a word changes, all three change in the same commit.
- Until Task 8, a double click on a card opens its present dialog, so that every task leaves a whole app. After Task 8 no element has a dialog. The dialog of the run settings stays.
- A button that does nothing or says "coming soon" is a failure. Find (stage 5) and Theme (stage 6) stay out.
- Every current shortcut stays: Ctrl+N, O, S, Shift+S, Q, Z, Y, Shift+Z, T, D, L, C, V, 0, =, −, Shift+F, F5, Escape, Delete, Backspace. New: F4 shows and hides the panel.
- Every command has an icon and a word. Icons are drawn for HydroSim like those in `hydrosim/resources/icons/`: 20 × 20, `currentColor`, line width 1.7. None is copied from another set or program, and nothing is downloaded.
- Text is Segoe UI, at least 11 px, and text that is on has a contrast of at least 4.5 to 1. All colours and sizes of the look come from `hydrosim/gui/styles/theme.py`.
- Results of every model stay the same to the last bit. The file format does not change. No file that can be opened and run today gets an error that it did not have. `hydrosim/engine` is not changed; `hydrosim/model` stays free of Qt.
- Labels and messages are plain sentences for a water engineer. No class names, no codes, no "port".
- Smallest window: 1024 px wide, where the canvas keeps 744 px beside the panel. With 200 elements, selecting an element shows its values in less than 50 ms, and an edit is shown as fast as before.
- Tests never touch the real `~/.hydrosim`, nor the clipboard or desktop of the person who runs them.
- `sampleWaterBalance.pdf` in the project folder belongs to the user and stays out of every commit.
- Commit messages end with a `Co-Authored-By:` line that names the model that wrote the commit.

## Review Focus

Inputs the design implies but does not spell out. Each has a test in the task named.

1. A value that is typed and not yet set when the user does something else: clicks another card, presses F5 or Ctrl+S, clicks Undo, opens another model, closes the window. It goes to the element it was typed for or is dropped, never to another element, and Save never leaves it out without a word (Task 4).
2. Undo and redo with the panel open: after each the panel shows what the model has, also when the element shown is gone or comes back, and a field that is left afterwards sets nothing old (Tasks 3 and 4).
3. Odd values from old files: a number that its box cannot show, a formula with a line break, a name of 60 characters, a series of 3,650 rows. The panel shows them and changes nothing until the user does (Tasks 4, 6 and 7).
4. The narrowest panel (260 px) in the smallest window (1024 px) for all 20 kinds, with the list of problems and the log open: nothing is cut, nothing scrolls sideways, and the list stays on the canvas (Tasks 2 and 3).
5. The keys in a field: Escape, Enter, Tab, Delete, Backspace, Ctrl+C and Ctrl+V work on the field, and not on the model or the run. Ctrl+Z and Ctrl+Y work on what is typed in the field as long as it has something to take back or to bring again, and are the Undo and Redo of the window when it has not, so that neither key is ever dead. With the keyboard on the canvas all of them work as before (Tasks 2 and 4).

---

### Task 1: One way to read, check and set the values of every kind

**Files:**
- Modify: `hydrosim/model/fields.py`, `hydrosim/model/editing.py`, and in `hydrosim/model/elements/`: `constant.py`, `timeseries.py`, `waterstore.py`, `reservoir.py`, `expression.py`, `timehistory.py`
- Test: `tests/test_model/test_values.py` (new)

**Interfaces:**
- Produces: `Field.empty: str = "No limit"`, what a value of None is called in a form.
- Produces, on each of the six older classes, what `FieldForm` and `editing` ask of a `FieldElement`: `FIELDS: tuple[Field, ...]`, `OUTLETS = None`, `parameters() -> dict`, `set_parameters(values: Mapping) -> None` (TypeError and no change for an unknown key; ports made anew; what was prepared for a run is forgotten), `applies(field) -> bool` (always True), `present_fields()` (all of them) and `formulas_by_place()` ("Formula" and its text for an `Expression`, nothing for the others). It is written once and shared by the six. Keys are the names of the attributes. An Enum is given and taken as its value (`"step"`). The classes do not become `FieldElement`s, and `to_dict()` and `from_dict()` stay as they are.

| Class | `FIELDS` (key, label, kind) |
|---|---|
| `Constant` | `value` "Value" number · `units` "Units" text |
| `TimeSeries` | `units` "Units" text · `interpolation` "Interpolation" choice (the two of today, with today's words) · `data` "Data" table with the columns `time` "Time [days]" number and `value` "Value" number |
| `WaterStore` | `units` "Units" text · `initial_storage` "Initial storage" number · `lower_bound` "Lower bound" number · `upper_bound` "Upper bound" number, optional |
| `Reservoir` | `volume_units` "Volume units" choice (`VOLUME_UNITS`) · `flow_units` "Flow units" choice (`FLOW_UNITS`) · `initial_volume` "Initial volume" number · `min_volume` "Minimum volume" number · `max_volume` "Maximum volume" number, optional, the three of them 0 or more (`low=0`) as the boxes of the present dialog have it · `bathymetry` "Bathymetry" table with the columns `elevation` "Elevation", `volume` "Volume" and `area` "Area", an optional number |
| `Expression` | `formula` "Formula" formula · `output_units` "Output units" text |
| `TimeHistoryResult` | `title` "Chart title" text · `y_axis_label` "Y-axis label" text · `y_axis_units` "Y-axis units" text · `show_grid` "Show grid lines" yes_no · `y_min` "Y-axis minimum" and `y_max` "Y-axis maximum", optional numbers with `empty="Automatic"` |

  `data_type` of a `TimeSeries` is no field: it has no effect on a run. The element and the file keep it as it is.
- Produces, in `editing.py`: `set_parameters(graph, element_id, values, rows=None) -> list[str]` and `parameters_problem(graph, element_id, values) -> str` take every kind. For an older kind the problem is the first reason that `validate()` gives for a copy with the new values, without the name in front. A new `formula` of an `Expression` is set as `set_formula()` sets it, and refused as `formula_problem()` and `unknown_names()` refuse it.
- For every kind, a reason that `validate()` gives for the copy is a reason only if `validate()` does not give the same one, word for word, for the element as it is. Values are set one at a time in the panel, and a new Time Series (which has no rows yet), a new Splitter or an element that a file brought with an error must be able to get its other values. What is wrong stays in the list of problems. A test of a dialog that asserts the opposite is changed, and the report lists it.
- A value that changes must be right in itself, whatever was wrong before: its kind, its range, its choice and each cell of its table (`Field.problem()` of the value, for a field that applies to the changed copy), and the names of outlets. So one wrong value does not take the place of another, and nothing is set that a file could not bring back. A limit that only `check()` of an element knows (above 0 for the delay of a Lag, for "Lasts (days)" and "Every (days)" of a Schedule, and for the shape of a Rain Generator) goes by the rule of the words.
- A formula that changes may not name an element that the model does not have, in every kind that has a formula: an `Expression`, and "Otherwise" and the cases of a `Selector`. The reason is that of `unknown_names()`, after the place of the formula as for its other reasons. A formula that is left alone is no reason, whatever it names. So the panel refuses what the present dialogs refuse.

- [ ] **Step 1: Write the failing tests** in `tests/test_model/test_values.py`:
  - `test_every_kind_lists_its_values`: for each of the 20 classes in `ELEMENT_TYPES`, `parameters()` has exactly the keys of `FIELDS`, and an element made again from its `to_dict()` has the same `parameters()`.
  - `test_a_file_is_written_as_before`: `to_dict()` of each of the six, made with values that are not the defaults, equals a literal taken from the code before this task.
  - `test_a_value_is_set`: `editing.set_parameters(graph, store.id, {"upper_bound": 120.0})` returns `[]`, the store has 120.0, and its other values are as before.
  - `test_reasons_are_those_of_the_checks`: `parameters_problem()` gives exactly "Time values must be strictly increasing (row 2)", "Time series must have at least one row", "Elevations must be strictly increasing" and "Volumes must be non-decreasing with elevation" for such values, and nothing is set.
  - `test_what_a_dialog_refuses_is_refused`: for every case in which `_validate()` of one of the six present dialogs gives an error (read them there), `parameters_problem()` gives a reason. A check that only a dialog makes moves into the model so that both give it, unless it would give an error to a file that runs today; then it is a reason only here.
  - `test_new_units_keep_the_links`: a `Constant` that a formula reads gets `{"units": "mm"}`: the link is there and its output has the units "mm".
  - `test_a_formula_as_a_value_links_like_set_formula`: the same links as `editing.set_formula()` makes for the same text, and the same refusal for a name that no element has.
  - `test_a_run_uses_the_new_table`: a `TimeSeries` is run, gets other `data` through `set_parameters()`, and the next run gives the new values.
  - `test_a_formula_that_names_nothing_is_refused_in_every_kind`: "Otherwise" of a `Selector`, and the "if" and the "then" of one of its cases, are refused with "Unknown element(s): Nope" after their place, and nothing is set; another value of a `Selector` whose formula names an element that was deleted since is set.
  - `test_an_unknown_key_changes_nothing`: TypeError, and `parameters()` as before.
  - `test_what_is_wrong_already_is_no_reason`: each of the five kinds that have an error when they are new (Time Series, Expression, Splitter, Allocator, Lookup Table) gets another of its values through `set_parameters()`, and a series whose times do not go up, as a file can bring it, gets `{"units": "mm"}`.
  - `test_a_new_reason_is_one`: that series gets a table that is wrong in another row: the reason names that row, and nothing is set. A store with its bounds the wrong way round gets another initial storage, and then an upper bound that repairs it.
  - `test_one_wrong_value_does_not_take_the_place_of_another`: a number of a newer kind that has a lowest value (`Field.low`), brought by a file below it, does not get another value below it, with the reason of its field, and gets a right one. An Allocator that a file brought with a priority of -1 in row 1 does not get another demand in row 2 until row 1 is right, and the reason names row 1.
  - `test_a_volume_of_a_reservoir_below_zero_is_refused`: a reason for `{"min_volume": -1.0}`. A reservoir that has such a volume from a file keeps it, has no new error, and can get its other values.
- [ ] **Step 2: Run them** — `pytest tests/test_model/test_values.py -q`. Expected: all fail, the first with "has no attribute 'FIELDS'".
- [ ] **Step 3: Implement** as under Interfaces. The dialogs are not touched in this task.
- [ ] **Step 4: Run** `pytest tests/test_model -q`. Expected: pass, with every test that was there unchanged.
- [ ] **Step 5: Commit** — `git commit -m "feat: every kind of element lists its values, and editing checks and sets them"`

### Task 2: The panel, and what it shows without one element

**Files:**
- Create: `hydrosim/gui/details_panel.py`, `hydrosim/resources/icons/details.svg`
- Modify: `hydrosim/gui/main_window.py`, `hydrosim/gui/styles/theme.py`, `hydrosim/model/snapshot.py`, `hydrosim/gui/dialogs/sim_settings_dialog.py`
- Test: `tests/test_gui/test_details_panel.py` (new), `tests/test_model/test_snapshot.py` (new)

**Interfaces:**
- Produces, in `snapshot.py`: `take(graph, settings, description: str = "") -> str` keeps the description of the model in the state; `description(state: str) -> str` reads it; `numbers()` leaves it out, and `restore()` is as before.
- Produces:

```python
class DetailsPanel(QWidget):                      # hydrosim/gui/details_panel.py
    edited               = pyqtSignal(list, str)  # the panel changed the model through editing: the links that
                                                  # went with it, as text, and the old name after a rename, else ""
    description_edited   = pyqtSignal(str)        # of the model
    element_requested    = pyqtSignal(str)        # show this element (Task 5)
    link_removal_requested = pyqtSignal(str)      # the id of a link (Task 5)

    def __init__(self, copy: QAction, delete: QAction, run_settings: QAction, parent: QWidget | None = None): ...
    def show_model(self, graph: ModelGraph, settings: SimulationSettings, name: str, description: str,
                   element_ids: Sequence[str], link_ids: Sequence[str]) -> None: ...
```

- `MainWindow` puts the canvas and the panel into one `QSplitter` and calls `show_model()` from `_show_model_state()` and `_on_selection_changed()`. New command `_act_details`: "Details", icon `details`, checkable, F4, "Show or hide the values of what is selected", in a group "Details" of the View tab before "Log". Whether the panel is shown, and its width, are kept in the preferences beside `_ROW_SHOWN`.
- The description of the model comes from `metadata["description"]` of its file, is part of every state of the history, and is written back when the model is saved or autosaved. The window sets it and calls `_after_edit()`, as it does for the run settings.

What the panel shows:
- **Nothing selected:** the name of the model as the bottom line has it; "Description", a box of up to four lines that wraps, where Enter sets the text; "Run period", from the start to the end as the run settings give them (dates in calendar mode); "Time step", the text of the bottom line; and the command *Settings* of the Run tab as a button. In its dialog no note is cut off at any size of the window, as two can be today.
- **One element:** its icon on its colour, its name and its kind, as in the picture. The fields come in Task 3.
- **Anything else selected:** "3 elements selected", "1 link selected" or "3 elements and 2 links selected", with the commands Copy and Delete as buttons.

- [ ] **Step 1: Write the failing tests**:
  - `test_the_panel_is_280_wide_and_goes_from_260_to_420`
  - `test_f4_hides_it_and_the_canvas_gets_its_room`, `test_shown_and_width_are_remembered` (a second window with the same stand-in home)
  - `test_the_canvas_keeps_744_px_at_1024`, and there the list of problems, the add box and the sentence at the pointer lie within the canvas
  - `test_nothing_selected_shows_the_model`: the name equals that of the bottom line, the time step its text, and the button opens the run settings
  - `test_a_description_of_the_model_is_one_undo_step`: it makes the model unsaved and not the results out of date, undo takes it back, and it is in the file after Save and in the panel after Open
  - `test_a_selection_says_how_many`: the three sentences above, Copy off for links alone, and Delete in the panel removes them in one step
  - `test_one_element_shows_its_name_and_kind`: a name of 60 characters ends in "…" and has a tooltip
  - `test_no_note_of_the_run_settings_is_cut_off`, at the smallest and at the usual size of its dialog
  - in `test_snapshot.py`: `test_the_description_is_in_the_state_and_not_in_the_numbers`
- [ ] **Step 2: Run them.** Expected: fail with "No module named 'hydrosim.gui.details_panel'".
- [ ] **Step 3: Implement.** Sizes and colours go into `theme.py` (`DETAILS_W = 280`, `DETAILS_W_MIN = 260`, `DETAILS_W_MAX = 420`).
- [ ] **Step 4: Run** `pytest tests/test_gui tests/test_model/test_snapshot.py -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "feat: a panel on the right shows the model or how much is selected"`

### Task 3: The values of one element in the panel

**Files:**
- Modify: `hydrosim/gui/dialogs/field_dialog.py` (`FieldForm` and its boxes), `hydrosim/gui/details_panel.py`, `hydrosim/gui/main_window.py`
- Test: `tests/test_gui/test_details_values.py` (new)

**Interfaces:**
- Consumes: Task 1 (`FIELDS` of every kind, `Field.empty`, `editing.set_parameters()`, `editing.parameters_problem()`), Task 2 (`DetailsPanel`).
- Produces: `FieldForm` serves every kind at any width from 236 px, and has `committed = pyqtSignal(str)`: the key of a value that the user has finished, by Enter or by leaving a box of text or of a number, at once for a choice and a check box. `FieldDialog` goes on working until Task 8.

Below the head of an element stand "Name", "Description" and its fields with the labels of `FIELDS`, one below the other (the guide takes these words in this task, the present dialogs keep theirs until they go); where they need more height than the panel has, it scrolls down. A table is one line, "365 rows" (Task 6 gives it its button). The panel never copies a table to show it: the line takes the number of rows from the element itself. A formula has the line that the newer elements have (Task 7 gives an Expression its box). A text field is one of units if its key is `units` or ends in `_units`: it offers the common units while typing, and an empty one is "-", as the present dialogs have it. A choice whose value is not among its options, as a file can bring it, shows that value as one more option and keeps it until the user picks another. The check box for no value has the word of `Field.empty`.

Setting a value: the name by `editing.rename()`, the description by `editing.describe()`, any other by `editing.set_parameters()` with that one value; then `edited` is sent. `MainWindow` calls `_after_edit()` and tells of removed links and of formulas left alone as `_open_property_dialog()` does today. If `editing.name_problem()` or `parameters_problem()` gives a reason, the field turns red, the reason stands below it, the model is not changed, and the text stays until the user changes it or selects something else.

- [ ] **Step 1: Write the failing tests**:
  - `test_every_kind_fits_the_narrowest_panel` (20 kinds, panel 260 px, window 1024 px, list of problems and log open): no editor reaches beyond the panel, and it does not scroll sideways. `test_many_fields_scroll_down` (a Random Value with Pearson III)
  - `test_enter_sets_a_value_as_one_undo_step`, `test_leaving_a_field_sets_it`, `test_a_choice_is_set_at_once`, `test_the_same_value_is_no_step`
  - `test_a_value_that_is_not_allowed`: an upper bound below the lower one is red with exactly the reason of `parameters_problem()`, and the model keeps the old one. `test_it_is_dropped_when_another_element_is_selected`
  - `test_a_new_name`: the card and the formulas that read it follow in one step. `test_a_name_that_is_taken_is_refused`
  - `test_undo_and_redo_are_shown`: the value before and after; the element that was added last is gone after undo and the panel shows the model; it is back after redo
  - `test_units_offer_the_common_ones`, for `units`, `output_units` and `y_axis_units`, and an empty one is "-". `test_a_choice_shows_a_value_that_is_not_in_its_list` (a Reservoir with the volume units "gal": shown, and not changed by selecting and leaving). `test_an_axis_of_a_chart_says_automatic`
  - `test_a_value_can_be_set_during_a_run`, as a dialog allows today
  - `test_selecting_among_200_elements_takes_less_than_50_ms` (the best of five). `test_a_long_series_is_shown_as_fast`: with a Time Series of 100,000 rows among them, selecting it, and showing it again after another of its values was set, each take less than 50 ms
- [ ] **Step 2: Run them.** Expected: fail, the first with "has no attribute 'committed'".
- [ ] **Step 3: Implement.** The panel builds a form when another element or another kind is shown, and otherwise puts the new values into the form it has, so that the keyboard stays where it is.
- [ ] **Step 4: Run** `pytest tests/test_gui -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "feat: the values of the selected element are set in the panel"`

### Task 4: What is typed and not yet set

**Files:**
- Modify: `hydrosim/gui/details_panel.py`, `hydrosim/gui/dialogs/field_dialog.py`, `hydrosim/gui/keyboard.py`, `hydrosim/gui/main_window.py`
- Test: `tests/test_gui/test_details_typing.py` (new)

**Interfaces:**
- Produces: `DetailsPanel.apply_pending() -> None`: what is typed in the field that has the keyboard is set as if the field were left. `MainWindow` calls it before every command except Undo and Redo, before another model is shown and before the window closes. The panel calls it itself before it shows anything else.

A text that is typed belongs to the element it was typed for. Escape in a field puts back the value of the model and gives the keyboard to the canvas; it stops no run and does not close the list of problems. Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z in a field take back and bring again what is typed there; when the field has nothing of its own for the key, the key is the Undo or Redo of the window, as in the description of the model since Task 2. Undo and Redo of the window drop what is typed. All of this holds for the description of the model and of an element as for a field.

The check box for no value ("No limit", "Automatic") sets it at once when it is ticked. When it is unticked nothing is set yet: the keyboard goes into the box of the number with its text selected, and the number is set by Enter or by leaving, as any number that is typed.

A field that is red is asked again whenever the model changes: the reason below it is the one that `parameters_problem()` gives now, and it goes when the value has become allowed. The text stays as typed and is set by Enter or by leaving.

- [ ] **Step 1: Write the failing tests**:
  - `test_a_typed_value_goes_to_its_own_element`: typed for A, then a press on the card of B: A has it, in one step, and the panel shows B. The same after a click on a line of the list of problems
  - `test_f5_and_ctrl_s_take_what_is_typed`: the run and the file have the value. `test_a_typed_value_that_is_not_allowed_does_not_stop_save`: the file has the old one and the field is red
  - `test_closing_and_another_model_take_it_before_they_ask_about_unsaved_changes`
  - `test_escape_puts_the_old_value_back`: the canvas has the keyboard, a run that is going on goes on, and the list of problems stays open
  - `test_keys_in_a_field_work_on_its_text`: with something typed, Ctrl+Z, Ctrl+C, Ctrl+V, Delete and Backspace leave the model and the copy of elements as they are; Tab sets the value and goes to the next field. With the keyboard on the canvas each works as before
  - `test_undo_and_redo_are_never_dead_in_a_field`: a value is set with Enter; Ctrl+Z in the same field takes the step back, and Ctrl+Y and Ctrl+Shift+Z there bring it again, for a line of text, a number and the description of the model
  - `test_a_click_on_undo_while_typing_drops_the_text`: the field shows the value of the model, and leaving it sets nothing
  - `test_unticking_no_limit_waits_for_the_number`: a new Water Store, "No limit" of its upper bound unticked: the model has no step and nothing is red, and the box of the number has the keyboard; "150" and Enter set it in one step. Ticking it again sets no limit at once
  - `test_a_red_reason_is_never_out_of_date`: lower bound 5, an upper bound of 3 is refused; the lower bound is set to 4: the reason names 4; it is set to 1: no reason and no red, the model still has the old upper bound, and Enter in the field sets 3
  - `test_an_odd_value_from_a_file_stays`: a number that its box cannot show, and a name of 60 characters: selecting, tabbing through all fields and selecting something else makes no step
- [ ] **Step 2: Run them.** Expected: fail, the first with "has no attribute 'apply_pending'".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest tests/test_gui -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "feat: what is typed in the panel is never lost and never goes to another element"`

### Task 5: Coming in and going out

**Files:**
- Modify: `hydrosim/gui/details_panel.py`, `hydrosim/gui/main_window.py`
- Test: `tests/test_gui/test_details_links.py` (new)

**Interfaces:**
- Consumes: `DetailsPanel.element_requested`, `DetailsPanel.link_removal_requested` (Task 2).

Below the fields of an element stand "Coming in" and "Going out". Each link is one row: the input or output of this element, the name of the other element as a link, and a small button "Remove this link". Rows are in the order of the inputs or outputs, then of the names. Without a link the heading has one grey line, "Nothing is linked here yet." A click on a name selects that element alone and brings it into view. The button does what Delete does for that link when it alone is selected, in one undo step. With the keyboard on a row, on its name or on its button, Delete and Backspace remove the link of that row, and never the element. After a key has removed a link from its row (Delete, Backspace, or Enter or Space on the button), the keyboard stays in that list: on the row that takes its place, else on the row before it, and when no row is left on the grey line, where these keys do nothing. So a key that is pressed again removes the next link at most, and never the element. After a click of the mouse on the button the canvas has the keyboard. A double or triple click on a name or on a button does what one click does: the presses that follow the first at once reach nothing, whatever stands under the pointer by then.

- [ ] **Step 1: Write the failing tests**:
  - `test_the_rows_are_the_links_of_the_element`: for `SoilMoisture` of the Hawkesbury model, the rows under both headings are its links in the graph, in the order above
  - `test_a_click_on_a_name_shows_that_element`: it alone is selected, in view, and the panel shows it. A value that was typed for the first element is set for it before
  - `test_the_button_removes_the_link_in_one_step`, and for a link that a formula names the model is the same as after Delete on the canvas
  - `test_delete_on_a_row_removes_its_link_and_not_the_element`: Delete and Backspace, with the keyboard on the name and on the button of a row: that link is gone in one step, and the element and its other links are there
  - `test_the_keyboard_stays_in_the_list_after_a_key_removes_a_link`: an element with three links going out, the keyboard on the button of the first row: Delete three times removes the three links one after the other, in three steps; the element is there, the grey line has the keyboard, and a fourth and a fifth Delete change nothing. The same with Enter
  - `test_a_double_click_on_a_name_changes_nothing_there`: both presses go through the window; the other element is shown, none of its values has changed and there is no step, also where a check box or a number of the new page stands under the pointer
  - `test_no_links_says_so`
  - `test_sixty_links_scroll_down_and_not_sideways`, with names of 60 characters ending in "…"
- [ ] **Step 2: Run them.** Expected: fail, no rows are found.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest tests/test_gui -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "feat: the panel lists what comes in and what goes out, and removes a link"`

### Task 6: Tables in a window of their own

**Files:**
- Create: `hydrosim/gui/dialogs/table_window.py`, `hydrosim/resources/icons/table.svg`
- Modify: `hydrosim/gui/dialogs/field_dialog.py`, `hydrosim/gui/details_panel.py`, `hydrosim/model/editing.py`, and in `hydrosim/model/elements/`: `plain_element.py`, `timeseries.py`, `reservoir.py`
- Test: `tests/test_gui/test_table_window.py` (new), `tests/test_model/test_values.py`

**Interfaces:**
- Produces: `TableWindow(element, field: Field, graph, parent=None)`, a `QDialog` with the title "Name — Label of the field". `exec()` is true after OK, and then the table is set by `editing.set_parameters(graph, element.id, {field.key: rows}, rows=...)`, with the rows of outlets as `FieldForm.outlet_rows()` gives them.
- Produces: `DetailsPanel.open_table() -> None` opens the window for the first table of the element that is shown, and sends `edited` after OK. The button of the form does the same for its table.
- Produces: `PlainElement.table_problem(key: str, rows: list) -> str`: what is wrong with a table by itself, or "". For the data of a `TimeSeries` and the bathymetry of a `Reservoir` these are the reasons that `validate()` gives for the table today (at least one row, a number in every cell, times and elevations that go up, volumes that do not go down), in the same words; `validate()` uses it, and no message of it changes. `editing.parameters_problem()` asks it for a table that changes, whatever was wrong with the element before, so that the window never takes a table that is wrong without a word.

In the form a table is a line with its number of rows and the button "Edit table". The window has the table of the form with its buttons to add and remove rows, "Clear all", "Import CSV" for a table of numbers, and for the bathymetry of a reservoir "Preview", which shows the curves as today. A new row of a Time Series continues it: its time is the time of the last row + 1, as in the dialog of today, and 0 in an empty table; a new row of any other table has the defaults of its columns. The reason why a table is not allowed stands in red, and OK is off for as long. OK is one undo step; Cancel and Escape change nothing. The keyboard alone can do all of it: Tab goes from cell to cell and, after the last cell, on to the buttons, and Shift+Tab before the first cell goes back; Ctrl+Tab and Ctrl+Shift+Tab leave the table at once; Ctrl+Enter is OK from anywhere in the window, also while a cell is being typed in, and does nothing while OK is off. The tooltip of OK names that key. While a cell is being typed in, the table is checked 300 ms after the last letter and not at every letter; a changed cell that is left, a row that is added or removed and a file that is brought in are checked at once. OK never takes a table that was not checked as it stands.

- [ ] **Step 1: Write the failing tests**:
  - `test_a_table_is_a_line_with_its_rows_and_a_button`, for every kind that has a table
  - `test_ok_sets_the_table_in_one_step`, `test_cancel_changes_nothing`, `test_ok_without_a_change_is_no_step` with a series of 3,650 rows
  - `test_ok_is_off_with_the_reason`: "Time values must be strictly increasing (row 3)"
  - `test_a_table_that_stays_wrong_is_not_taken`: for a series that a file brought wrong in row 2, another table that is wrong in row 2 leaves OK off with the reason; the same for a curve of a reservoir whose elevations are wrong in another row than before. In `test_values.py`: `parameters_problem()` gives these reasons, and such an element still gets its units
  - `test_a_new_row_of_a_series_has_the_next_time`: after rows at 0, 1 and 2.5 "Add row" gives a row at 3.5 with the value 0, OK stays on and sets four rows; in an empty table the first row is at 0
  - `test_ok_is_reached_with_the_keyboard`: a cell is changed with keys, and Ctrl+Enter sets the table in one step, also while the cell is still being typed in; the same with Ctrl+Tab to the buttons and Space on OK; with a reason shown, Ctrl+Enter sets nothing and the window stays; Tab after the last cell of a table of two rows is on "Add row"
  - `test_a_letter_does_not_check_the_whole_table`: six letters typed into a cell ask for the reason once, and not six times; a wrong time followed at once by Ctrl+Enter is not taken, its reason is shown and the window stays
  - `test_a_csv_file_fills_the_table`, with the cases that the tests of the time series and reservoir dialogs have today
  - `test_the_curves_of_a_reservoir_are_previewed`
  - `test_an_outlet_keeps_its_links_when_its_row_gets_another_name` (a Splitter)
- [ ] **Step 2: Run them.** Expected: fail with "No module named 'hydrosim.gui.dialogs.table_window'".
- [ ] **Step 3: Implement.** The preview of the curves moves from `reservoir_dialog.py` into the new file unchanged.
- [ ] **Step 4: Run** `pytest tests/test_gui -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "feat: a table opens in a window of its own from the panel"`

### Task 7: The formula box

**Files:**
- Create: `hydrosim/gui/dialogs/formula_box.py`
- Modify: `hydrosim/model/fields.py`, `hydrosim/model/elements/expression.py`, `hydrosim/model/editing.py`, `hydrosim/gui/dialogs/field_dialog.py`, `hydrosim/gui/details_panel.py`, `hydrosim/gui/main_window.py`
- Test: `tests/test_gui/test_formula_box.py` (new)

**Interfaces:**
- Produces: `Field.box: bool = False`, true for the formula of an `Expression`: the form shows it as a `FormulaBox`.
- Produces: `FormulaBox(text: str, words: FormulaWords, units: str = "")` with `text() -> str`, `insert(names: str) -> None` and `committed = pyqtSignal()`; and `FormulaWindow(element, graph, parent=None)`, a `QDialog` with the same box, OK and Cancel.
- Produces: `DetailsPanel.insert_into_formula(names: str) -> None` for the element that is shown.

The box wraps its text over several lines, colours it as the present dialog does, and offers names while typing as the formulas of the newer elements do. "Insert name" opens that list with all names, typing narrows it, and Enter or a click puts the name in at the cursor. "Test" shows the value with 0 for every element at t = 0, or the error, in the words of today. It never gives a value for a formula that Enter refuses, such as one that names an element or an output the model does not have, the Expression itself, or a loop: it says the reason that Enter gives, in red. An answer that is shown follows the model: after an edit, an undo or a redo it is worked out again. "Larger" opens the box in a window, where OK is one undo step. Enter sets the formula and makes no new line; a formula from a file that has line breaks is shown and kept as it is until it is changed.

A drop of an element on an `Expression` that does not use it yet (`LinkChoice.to_port == ""`): if the formula is empty, it becomes the name at once, in one step. Otherwise the Expression is selected, the panel is shown, and `insert()` puts the name in where the cursor of the box was last, else at its end, with one space before and after where the neighbour is no space and no bracket; the box has the keyboard, and nothing is set until Enter or leaving. The reason for a drop on another element with formulas says "select" instead of "open".

- [ ] **Step 1: Write the failing tests**:
  - `test_the_formula_of_an_expression_is_a_box`, coloured, at 260 px without scrolling sideways
  - `test_enter_sets_the_formula_and_links_it`, `test_a_formula_with_a_line_break_stays`
  - `test_names_are_offered_and_inserted_at_the_cursor`, with 200 elements
  - `test_the_test_says_the_value_or_the_error`: "2 * Rain" gives "= 0" with the units, "2 *" the error, and "2 * Nobody" the reason "Unknown element(s): Nobody" in red and no value; the name of the Expression itself gives the reason of Enter and no value
  - `test_the_answer_of_test_follows_the_model`: with `Rain` deleted, "Test" of "2 * Rain" gives the reason; after Undo the answer is "= 0" with the units, after Redo the reason again
  - `test_the_larger_window_sets_it_in_one_step`, and Cancel changes nothing
  - `test_a_drop_on_an_empty_formula_links_at_once`
  - `test_a_drop_on_a_formula_puts_the_name_at_the_cursor`: "2 * " and a drop of `Rain` gives "2 * Rain" in the box and no change of the model; Enter then sets it. "2" gives "2 Rain", red on Enter with the reason. Never two spaces
  - `test_a_drop_on_a_selector_says_select`
- [ ] **Step 2: Run them.** Expected: fail with "No module named 'hydrosim.gui.dialogs.formula_box'".
- [ ] **Step 3: Implement.** The colouring moves from `expression_dialog.py` into the new file.
- [ ] **Step 4: Run** `pytest tests/test_gui tests/test_model -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "feat: a formula is written in a box of the panel, and a drop puts a name into it"`

### Task 8: Double click, a new element, and the end of the dialogs

**Files:**
- Delete: `hydrosim/gui/dialogs/constant_dialog.py`, `expression_dialog.py`, `reservoir_dialog.py`, `timehistory_dialog.py`, `timeseries_dialog.py`, `waterstore_dialog.py`; `BaseElementDialog` in `hydrosim/gui/dialogs/__init__.py`; `FieldDialog`
- Rename: `hydrosim/gui/dialogs/field_dialog.py` to `field_form.py`
- Modify: `hydrosim/gui/catalogue.py` (no `dialog`), `hydrosim/gui/main_window.py`, `hydrosim/gui/details_panel.py`, `hydrosim/gui/canvas/view.py`, `hydrosim/gui/canvas/scene.py`
- Test: `tests/test_gui/test_details_open.py` (new); the tests that drive a dialog today

**Interfaces:**
- Consumes: `DetailsPanel.open_table()` (Task 6).
- Produces: `DetailsPanel.edit_name() -> None`: the keyboard is in "Name" of the element that is shown, with the name selected.

- A double click on a card shows the panel, also if it was hidden, with the keyboard in "Name" and the name selected. On a Time Series it opens the table. On a Time History it shows the results if the model has any, as today, and otherwise does as on any card; in both cases the panel has its settings, so that they can be changed after a run without *Clear results*.
- A new element, from a button, a drop or the add box, is selected with the keyboard in "Name" and the name selected, if the panel is shown. Hidden, the canvas keeps the keyboard as today. After Paste the canvas keeps it.
- A double click of the middle button on a card does nothing.
- With the dialogs gone, a choice must not be a dead end. A choice is taken at once, also when a value that it brings into use does not fit yet: a table without rows, as in a new Random Value set to "Table of values" or a new Routing set to "Unit hydrograph", or a number that the others do not allow. The element then has that problem, as a new Splitter has one (the mark on its card, the bottom line), and the value is in the panel to be put right. A value that is itself changed is still refused when it is wrong.
- Every test that drives a dialog drives the panel or a window of Task 6 or 7 instead. A test goes only if what it tests is gone (the OK button of a dialog, the size of its window); the report lists each of those with its reason.

- [ ] **Step 1: Write the failing tests**:
  - `test_a_double_click_puts_the_keyboard_into_the_name`, also with the panel hidden before
  - `test_a_double_click_on_a_time_series_opens_its_table`
  - `test_a_chart_with_results`: a double click shows them, and its title is changed in the panel without *Clear results*
  - `test_a_new_element_has_its_name_ready`: typing and Enter renames it, in a second undo step after the adding. Hidden panel: Delete removes it at once, as today
  - `test_paste_leaves_the_keyboard_on_the_canvas`
  - `test_a_middle_double_click_opens_nothing`
  - `test_a_choice_is_taken_with_what_it_brings` (model): "Table of values" and "Unit hydrograph" on new elements, and "Triangular" after "High" was set below "Most likely"; the reason is then a problem of the element, and goes when the value is put right
  - `test_a_table_behind_a_choice_can_be_reached`: in the panel "Table of values" is taken in one step, "Edit table" is there, its rows are set, and the element has no problem; undo twice gives the element as it was
  - `test_no_element_has_a_dialog`: no class in `hydrosim/gui` except `SimulationSettingsDialog`, `TableWindow`, `FormulaWindow` and the preview of the curves is a `QDialog` that takes an element
- [ ] **Step 2: Run them.** Expected: fail, a dialog opens.
- [ ] **Step 3: Implement, and move the tests.**
- [ ] **Step 4: Run** `pytest tests -q`. Expected: pass. The report gives the number of tests before and after, and the list of those that went.
- [ ] **Step 5: Commit** — `git commit -m "feat: a double click leads into the panel, and the dialogs of the elements are gone"`

### Task 9: The guide, the README and the pictures

**Files:**
- Modify: `docs/elements.md`, `README.md`, `docs/screenshot.png`, `docs/guide_canvas.png`, `docs/guide_problems.png`, `docs/superpowers/specs/2026-12-24-interface-refresh-design.md` (its status line)
- Create: `docs/guide_details.png`
- Test: `tests/test_gui/test_guide.py`

- The guide says how values are set: select, type, Enter or leave; what red means; Escape; where tables and the large formula box open; "Coming in" and "Going out"; F4. Every place that says "dialog", "OK" or "open" for an element is corrected. The table "Where Things Are Now" in the README gets its lines for the dialogs.
- The panel scrolls only when what it shows does not fit. The pictures showed a scroll bar beside an Expression whose values all fit, with empty space below (the page was 796 px high for 563 px of content in a view of 744 px). This is put right in this task, in a commit of its own before the pictures are final, with the test `test_the_panel_scrolls_only_when_it_must` in `tests/test_gui/test_details_values.py`: for every kind and at 260, 280 and 420 px the page is no higher than its parts need at that width; in a window too low for them the bar is there and the last row can be reached.
- Pictures are taken from the real window at 1440 × 860 and 2 to 1, with the panel shown: no path and no name of the person who made them. `docs/guide_details.png` shows the Hawkesbury model with `SoilMoisture` selected, as the picture of the design.

- [ ] **Step 1: Write the failing tests** in `test_guide.py`: the guide names every label of `FIELDS` of all 20 kinds under its element; it has the sentences for Enter, red, Escape and F4 in bold where they are commands; `docs/guide_details.png` is 2880 × 1720; no text says that a double click opens a dialog.
- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Write the texts and take the pictures.**
- [ ] **Step 4: Run** `pytest tests -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "docs: the details panel in the guide, the README and the pictures"`
