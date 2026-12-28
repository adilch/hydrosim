# Start Page and Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stage 5 of the interface refresh: HydroSim starts with a page that offers New, Open, the recent files and the examples; Ctrl+K finds elements and commands; and the details panel says what is wrong with its element.

**Architecture:** Three new parts stand beside `MainWindow`, and none of them changes the model. `RunRecord` keeps what the last check and the last runs said and works out what the bottom line, the list of problems, the cards and the panel show of it. `StartPage` lies over the canvas and the panel until a model is started, and only sends signals. `SearchBox` is a field with a list, as `AddBox` is, and the two share `PickBox`; what the list holds is worked out by `search.found()` without a widget. `MainWindow` connects them and gets shorter.

**Tech Stack:** Python 3.11 to 3.14, PyQt6, pytest, pytest-qt. No new packages.

**Spec:** `docs/superpowers/specs/2026-12-24-interface-refresh-design.md`, section 6 ("Start page" and "Search"), and the first two points under "Found while stage 4 was built". Picture: `docs/superpowers/specs/2026-12-24-interface-refresh.png`.

## Global Constraints

- The start page stands where the canvas and the details panel stand, below the tabs and above the bottom line. The search box lies over the middle of the window, below the tabs.
- Every change of the model goes through `hydrosim/model/editing.py` and `MainWindow._after_edit()`, and is one undo step. The start page and the search change nothing by themselves: they ask the window for what its commands do.
- The panel always shows the model as it is: after an edit, an undo, a redo, another selection, another model.
- A word has the same meaning in the window, in the guide (`docs/elements.md`), in the README and in the messages. Where a word changes, all change in the same commit.
- A button that does nothing or says "coming soon" is a failure. Theme (stage 6) stays out.
- Every current shortcut stays: Ctrl+N, O, S, Shift+S, Q, Z, Y, Shift+Z, T, D, L, C, V, 0, =, −, Shift+F, F4, F5, Escape, Delete, Backspace. New: Ctrl+K and Ctrl+F open the search.
- Every command has an icon and a word. Icons are drawn for HydroSim like those in `hydrosim/resources/icons/`: 20 × 20, `currentColor`, line width 1.7. None is copied from another set or program, and nothing is downloaded.
- Text is Segoe UI, at least 11 px, and text that is on has a contrast of at least 4.5 to 1. All colours and sizes of the look come from `hydrosim/gui/styles/theme.py`.
- Results of every model stay the same to the last bit. The file format does not change. No file that can be opened and run today gets an error that it did not have. The files of the examples keep their content. Preferences stay in `~/.hydrosim/preferences.json`. `hydrosim/engine` is not changed; `hydrosim/model` stays free of Qt.
- Labels and messages are plain sentences for a water engineer. No class names, no codes, no "port".
- Smallest window: 1024 px wide. With 200 elements, selecting an element shows its values in less than 50 ms, and the list of the search follows a typed letter in less than 50 ms.
- `hydrosim/gui/main_window.py` has 1,629 lines today and does not grow: what a task adds there, it or an earlier task takes out. No new file in `hydrosim/` is longer than 400 lines.
- Tests never touch the real `~/.hydrosim`, nor the clipboard or desktop of the person who runs them.
- A test that measures a time takes the best of five and measures with Python's garbage collector off (`gc.collect()`, `gc.disable()`, and `gc.enable()` in `finally` if it was on): what the collector costs depends on the tests that ran before, and such a test failed that way on Python 3.12 at the end of stage 4.
- `sampleWaterBalance.pdf` in the project folder belongs to the user and stays out of every commit. So do `make_example.py`, `make_reservoir_example.py` and `test_isolated.py` there: they are left as they are.
- Commit messages end with a `Co-Authored-By:` line that names the model that wrote the commit.

## Review Focus

Inputs the design implies but does not spell out. Each has a test in the task named.

1. A start with something odd in the home folder: an autosave that cannot be read, two autosaves, a recent file that is gone or lies on a drive that is not there, a recent file with a name of 200 characters or with `&` in it, damaged preferences, an example that is missing from the folder. The page opens, every row says what it is, and a click that fails says why and leaves the page as it was (Task 4).
2. What the window does while the page is shown: a click on an element of the Build tab, a drag from there, Ctrl+T, Ctrl+V, F4, F5, Delete, Ctrl+K, closing the window. Each either works on the model that the user then sees, or is off with its reason; nothing acts on the canvas or the panel while they are covered, and an autosave that is offered is still there at the next start (Task 4).
3. A text in the search that fits many things or nothing: 200 elements with names that begin alike, a name with `&`, with quotes, of 60 characters, the text in another case or with spaces around it. The list keeps its order, nothing found says so, and a row whose element went with an undo while the box was open breaks nothing (Task 5).
4. The search while something else goes on: during a run, with a value typed and not yet set in the panel, with the list of problems or the add box open, with the keyboard in a box of text of the panel. What is typed is set first, as for every command; a command that is off is shown with its reason and cannot be chosen; Ctrl+K opens the search from each of them (Task 5).
5. The problems of an element in the panel: five of them, a sentence of 200 characters with a name of 60, at 260 px. They follow an edit, an undo, a redo, the end of a run, *Clear results* and another selection, never show those of another element, and when they come or go the box that has the keyboard keeps it and what is typed in it (Task 2).

---

### Task 1: One record of the run and of the problems

**Files:**
- Create: `hydrosim/gui/run_record.py`
- Modify: `hydrosim/gui/main_window.py`
- Test: `tests/test_gui/test_run_record.py` (new)

**Interfaces:**
- Consumes: `Problem`, `Level` (`hydrosim/model/problems.py`), `RunState` (`hydrosim/gui/bottom_line.py`), `ResultsStore`.
- Produces: `RunRecord`, a class without widgets and without a window, and `MainWindow._record`. Later tasks use `RunRecord.told(graph, numbers) -> tuple[list[Problem], list[Problem]]`: the problems that count now (those of the last check, and what a run said if the model is the one that ran), and what the list shows of the runs. `numbers` is a function that gives `snapshot.numbers` of the model as it is; the record calls it only when it has something to compare with, because it takes a while with a long series.

This task changes nothing that a user can see. Today `MainWindow` keeps the state in ten fields (`_problems`, `_waiting`, `_run_lines`, `_failure`, `_said`, `_results_store`, `_run_numbers`, and what `_newest`, `_show_run_state()`, `_show_problems()`, `_mark_cards()` and `_on_clear_results()` work out of them). The record takes the fields and the working out; the window keeps the thread of the run, asks the record, and hands what it gets to the bottom line, the list, the cards and the commands. The record has one function for each of these questions: what the bottom line says (state, text, whether a run would give other results, tooltip), which problems count and which lines of the runs the list shows, which cards are marked and with what, and what *Clear results* forgets.

`MainWindow` keeps `_results_store` and `_problems` as properties that read the record: the tests read them in 106 places. No existing test file changes in this task, which is how we know that nothing changed.

- [ ] **Step 1: Write the failing tests** in `tests/test_gui/test_run_record.py`, each with a record alone, without a window:
  - `test_a_new_record_says_ready`: `RunState.READY`, "Ready", no problems, nothing marked
  - `test_results_of_this_model_say_finished`, `test_results_of_another_model_are_out_of_date` (the text "Results out of date", and a run is offered again), `test_what_was_said_last_stands_until_cleared` ("Model loaded", and with old results "Model loaded, results out of date")
  - `test_new_results_that_wait_are_said_to_wait`
  - `test_a_failure_is_newer_than_the_results`: the list shows the reason of the failure, and after the model changed and "The run failed" is still said, the reason stands before the lines of the older run
  - `test_lines_of_a_run_count_only_for_the_model_that_ran`: counted and marked with the same numbers, shown but not counted with other numbers
  - `test_a_line_about_an_element_that_is_gone_belongs_to_no_element`
  - `test_a_note_marks_no_card`, `test_the_worst_level_marks_a_card` (a warning and an error of one element: the error, with both texts)
  - `test_the_numbers_are_not_asked_for_without_results`: `numbers` is a function that fails when called
  - `test_clear_forgets_all_but_the_problems_of_the_check`
- [ ] **Step 2: Run them.** Expected: fail with "No module named 'hydrosim.gui.run_record'".
- [ ] **Step 3: Implement** `RunRecord`, and let `MainWindow` use it in place of its fields. Move the code, do not write it anew: the sentences and their order stay to the letter.
- [ ] **Step 4: Run** `pytest tests/test_gui -q`. Expected: pass, with no change in any existing test file (`git status` shows only the three files above).
- [ ] **Step 5: Commit** — `git commit -m "refactor: the state of the run and the problems have a record of their own"`

### Task 2: The panel says what is wrong with its element

**Files:**
- Modify: `hydrosim/model/problems.py`, `hydrosim/model/validator.py`, `hydrosim/gui/details_panel.py`, `hydrosim/gui/main_window.py`, `hydrosim/gui/styles/theme.py`, `docs/elements.md` (section "The details panel"), `tests/test_gui/test_guide.py`
- Test: `tests/test_model/test_problems.py`, `tests/test_gui/test_details_problems.py` (new)

**Interfaces:**
- Consumes: Task 1 (`RunRecord.told()`, whose first list `MainWindow._show_problems()` hands on).
- Produces: `Problem.also: tuple[Problem, ...] = ()`, and `DetailsPanel.show_problems(problems: list[Problem]) -> None`, called by `MainWindow._show_problems()` with the problems that count now.

Today a value that leaves an element with the fault it already had is taken without a word in the panel. And a new element is linked to nothing, so its fault is only a part of a note in the list ("'Random_1' is not linked and is left out. It also needs attention: Most likely must be from Low to High"), its card has no mark, and the bottom line counts nothing.

From now on the page of an element shows, below its head and above "Name", what is wrong with this element now, one below the other:

- every problem of the list that is about this element and is an error or a warning, with its sign as in the list, in the order of the list;
- for an element that nothing uses yet: each fault that its note calls "needs attention", with the sign of a warning, as it stops no run while the element is left out. `problems_of()` gives these as `Problem.also` of that note: each with the level of a warning, the sentence of the fault, its advice, and the id of the element. The sentence of the note in the list stays as it is, to the letter.

Each has its sentence and below it, in the quieter colour, its advice. They are the words of the list, but a sentence that begins with the name of the element and a colon (`'Random_1': `) stands without them, as the head names the element. The page of the model shows in the same way the errors and warnings that belong to no element, such as "The run settings give no timestep". The page of several selected elements shows none. Where nothing is wrong there is no such part and no empty room for it.

The plain notes are not shown here (an element that nothing uses yet and has no fault, a missing description, no chart, a single run): they mark no card and are not counted, and the list has them.

The part is as new as the list: it changes when `show_problems()` is called, which is at once after an undo, a redo, the opening of a model, the end of a run and *Clear results*, and 300 ms after an edit; and it shows the problems of what is selected at once when the selection changes. Between an edit and its check it keeps what it showed. It is part of the page, so it scrolls with it. It takes no keyboard, and when it comes, goes or changes its height, the box that has the keyboard keeps it, with what is typed and the place of the cursor. The red sentence of a refused value stays below its box as it is: that is about what was typed, this is about the model.

- [ ] **Step 1: Write the failing tests**:
  - in `test_problems.py`: `test_the_faults_of_an_element_that_is_left_out_are_also_given_one_by_one` (a Random Value with High 0.3 and "Triangular", linked to nothing: the note has its sentence as before, and `also` has one warning, "Most likely must be from Low to High", with the id of the element); `test_a_problem_has_nothing_else_by_itself`; `test_an_element_that_is_left_out_without_a_fault_has_none`
  - `test_a_fault_of_a_new_element_stands_below_its_head`: a new Random Value takes High 0.3 and then "Triangular", and no box is red; 300 ms later the page has "Most likely must be from Low to High" with the sign of a warning, above "Name"
  - `test_linked_it_is_an_error_in_the_same_words`: the same element linked to a chart: the sign of an error, the sentence without `'Random_1': ` before it, and the advice of the list
  - `test_it_goes_when_the_fault_is_put_right`, `test_undo_brings_it_back`, `test_redo_takes_it_away_again`
  - `test_an_element_without_problems_has_no_such_part`: and the place of "Name" on the page is the one it has in a panel that never showed a problem
  - `test_another_element_shows_its_own`: two elements with a fault each; after selecting the other, only its sentence is there, with no wait
  - `test_a_plain_note_is_not_shown`: a new Constant that nothing uses
  - `test_a_warning_of_the_list_has_the_sign_of_a_warning`
  - `test_what_a_run_said_about_the_element`: after a run that wrote a line about it, the line is there; after an edit of the model it is gone, as the mark of the card is; after *Clear results* too
  - `test_the_page_of_the_model_has_the_problems_of_no_element`: an element on the canvas, nothing selected, and run settings that give no timestep
  - `test_several_selected_elements_show_none`
  - `test_the_keyboard_stays_in_the_box`: "High" is typed and set with Enter, the part goes 300 ms later; the box still has the keyboard, and letters typed meanwhile and the place of the cursor are kept
  - `test_five_problems_and_a_long_sentence_fit_260_px` (a name of 60 characters): every sentence is whole on lines of its own, nothing reaches beyond the panel, and it does not scroll sideways
  - `test_selecting_among_200_elements_still_takes_less_than_50_ms`: with a fault on each
  - in `test_guide.py`, `test_the_guide_says_where_the_problems_of_an_element_stand`
- [ ] **Step 2: Run them.** Expected: fail, the first with "has no attribute 'also'".
- [ ] **Step 3: Implement**, and write two sentences into the guide's section on the panel.
- [ ] **Step 4: Run** `pytest tests/test_model tests/test_gui -q`. Expected: pass.
- [ ] **Step 5: Commit** — `git commit -m "feat: the panel says what is wrong with its element"`

### Task 3: All examples come with the package

**Files:**
- Move: `Hawkesbury_Water_Balance_2020.hydrosim` and `BlueMountains_Reservoir_2020.hydrosim` from the project folder to `hydrosim/resources/examples/`, with `git mv`, under the same file names and with the same content
- Modify: `hydrosim/gui/examples.py`, `tests/test_model/test_examples.py`, `tests/test_gui/test_guide.py`, `tests/test_gui/test_files.py`, `README.md`, `docs/elements.md`, `docs/screenshot.png`, `docs/guide_details.png`
- Create: `docs/make_pictures.py`
- Test: the files above

**Interfaces:**
- Consumes: nothing of this plan.
- Produces: `examples.EXAMPLES` with four entries in this order, and `examples.ABOUT: dict[str, str]` with one sentence for each, without a full stop:

| Name | File | Sentence |
|---|---|---|
| Simple water balance | `simple_water_balance.hydrosim` | Rain, runoff and one soil store over a year: five elements to start with |
| Hawkesbury water balance | `Hawkesbury_Water_Balance_2020.hydrosim` | A catchment with a soil store and shallow groundwater, day by day through 2020 |
| Blue Mountains reservoir | `BlueMountains_Reservoir_2020.hydrosim` | A reservoir whose level and area follow its volume, with runoff in and evaporation out |
| Water supply system | `water_supply_system.hydrosim` | A dam that supplies a town and a farm, in 100 runs with random rain |

  `docs/make_pictures.py`: started as `python docs/make_pictures.py`, it takes the pictures of the main window that the README and the guide show (`screenshot`, `guide_canvas`, `guide_problems`, `guide_details`) from the app, without a screen (`QT_QPA_PLATFORM=offscreen`), 1440 × 860 with two pixels for one, each as its caption says, into `docs/`. It uses a home folder of its own in a temporary place and never the real one. Tasks 4 and 5 add to it and run it.

Both models then open from **Home > Examples** as new models, as the other two do, and an installed HydroSim has them. "The simple example gets proper positions" of the design is done already (`test_first_example_is_laid_out`).

The README and the guide name the model of their pictures as the window does from now on: "Hawkesbury water balance". The two pictures that show its name are taken again with the new script; the other two it takes must come out as they are, or differ only where the look changed since they were taken, which the report then says.

- [ ] **Step 1: Write the failing tests**:
  - in `test_examples.py`: the paths of `EXAMPLES` there lead into `examples.FOLDER`; `test_every_file_of_the_folder_is_an_example` and `test_every_example_has_its_file_and_its_sentence` (no sentence ends with a full stop or is longer than 90 characters)
  - in `test_files.py`: `test_the_menu_lists_every_example` now has four; `test_an_example_opens_as_a_new_model` for each of the four
  - in `test_guide.py`: `test_the_first_picture_is_the_model_that_its_caption_names` and `test_the_picture_of_the_panel_is_what_its_caption_says` hold the captions to a name of `examples.EXAMPLES`; `test_the_readme_says_where_the_examples_are` (all four names, and no sentence about a file in the project folder); `test_the_script_takes_the_pictures_of_the_window` (the names in the script are those of the pictures of the main window in the README and the guide)
- [ ] **Step 2: Run them.** Expected: fail, the first because the files are not in the folder.
- [ ] **Step 3: Implement.** Every test that reads one of the two files reads it from the folder of the examples; none is skipped or weakened.
- [ ] **Step 4: Run** `pytest tests -q -x`. Expected: pass, with the same results of every example as before (`test_example_results_are_unchanged`). `git diff --cached -M --stat` shows the two files as renamed, with nothing changed in them.
- [ ] **Step 5: Commit** — `git commit -m "feat: the two larger examples come with HydroSim"`

### Task 4: The start page

**Files:**
- Create: `hydrosim/gui/start_page.py`, `hydrosim/gui/autosaves.py`
- Modify: `hydrosim/gui/main_window.py`, `hydrosim/__main__.py`, `hydrosim/gui/examples.py`, `hydrosim/gui/styles/theme.py`, `tests/test_gui/conftest.py`, `tests/test_gui/test_files.py`, `README.md`, `docs/elements.md` (section "The window"), `docs/make_pictures.py`, `docs/guide_start.png` (new)
- Test: `tests/test_gui/test_start_page.py` (new), `tests/test_gui/test_files.py`, `tests/test_gui/test_guide.py`

**Interfaces:**
- Consumes: Task 3 (`examples.EXAMPLES`, `examples.ABOUT`).
- Produces: `autosaves.py` with what `MainWindow` has today about the files in the autosave folder and that needs no window, moved and not written anew: `folder() -> Path`, `is_one(path) -> bool`, `name_in(path) -> str` (the name of the model), `time_of(path) -> str` (as "24 December 2026, 04:41", or empty), `new_file(model_name) -> Path`, `delete(path) -> None`, and new `kept() -> list[Path]`, the autosaves that are there, the newest first. `StartPage(QWidget)` with `show_page(recent: list[Path], autosave: Path | None)` and the signals `new_requested()`, `open_requested()`, `recent_requested(Path)`, `example_requested(str)`, `restore_requested(Path)`, `delete_requested(Path)`. `MainWindow.show_start_page() -> None`, which `main()` calls before the window is shown, in place of `offer_a_model()`.

The page stands over the canvas and the details panel; the tabs and the bottom line stay. It has, from the top:

- the sign and "HydroSim", and below it "Version " and `hydrosim.__version__` in the quieter colour;
- if there is an autosave: a row with "Unsaved changes to '*name*' from *time* were kept." and the buttons **Restore** and **Delete**. Without a time that can be read, the sentence has none. Of several autosaves it is the newest, as today;
- at the left "Start" with **New model** and **Open a model**, each with the icon and the keys of its command, and below them "Recent" with the up to five recent files: the name of the file, and below it its folder in the quieter colour, shortened in the middle where it is too long, with the whole path as the tooltip. Without recent files: "Models that you open are listed here."
- at the right "Examples" with the four examples: the name, and below it its sentence.

Below 760 px of width the right part stands below the left one, and what does not fit into the height scrolls down; nothing scrolls sideways. Every row is a button: Tab goes through them from the top, Enter and the space bar press the one with the keyboard, and the one that the mouse is over or that has the keyboard shows it. When the page opens, the keyboard is on **Restore** if there is one, else on **New model**.

What the rows do is what the commands do, with their questions and messages: New, Open, a recent file as **Home > Recent**, an example as **Home > Examples**, **Restore** as the answer Yes of today's question. **Delete** first asks "Delete the unsaved changes to '*name*'? They cannot be brought back.", with **Delete** and **Cancel** and Cancel as the answer of Escape; after it the row shows the next autosave, or goes. Leaving the page in any other way keeps the autosave for the next start, as Cancel does today.

The page is shown when HydroSim starts, and goes as soon as there is a model to work on: when one is started or opened by any means, and when the empty model is changed (an element from the Build tab, new run settings). It does not come back in the same window. If Open is cancelled, or a file cannot be opened, the page stays. While it is shown the canvas and the panel take no mouse and no keys: Delete, Tab and a double click do nothing there; a drag from the Build tab cannot be dropped on the page.

The question of the first start ("Welcome to HydroSim") and the question "Auto-save Found" go, with `offer_a_model()`, `MainWindow.check_autosave_recovery()` and `examples.FIRST`. The fixture `next_start` of `test_files.py` calls `show_start_page()`, and the tests of the two questions keep what they prove, with the click on the page in place of the answer; where one would prove the same as a test listed below, it goes. The fixture `window` stays without a page, so that the other tests work on the canvas as before.

- [ ] **Step 1: Write the failing tests**:
  - `test_the_page_is_there_at_the_start`: over the canvas and the panel, between the tabs and the bottom line, with the keyboard on "New model"; `test_it_names_every_example_with_its_sentence`; `test_without_recent_files_it_says_where_they_will_be`
  - `test_new_leaves_the_page`: the canvas has the keyboard, the model is "Untitled" and not marked as changed. `test_a_cancelled_open_stays_on_the_page`, `test_a_file_that_cannot_be_opened_stays_on_the_page` (the message of today, once)
  - `test_a_recent_file_opens`, `test_a_recent_file_that_is_gone_says_so_and_stays` (also one on a drive that is not there), `test_a_long_path_is_shortened_in_the_middle` (200 characters, and `&` in the name is shown as `&`), `test_five_recent_files_in_their_order`
  - `test_an_example_opens_as_a_new_model`, `test_an_example_that_is_missing_says_so_and_stays`
  - `test_an_autosave_is_offered_at_the_top`: the sentence with name and time, the keyboard on "Restore". `test_restore_opens_it_as_unsaved_work`, `test_delete_asks_first`, `test_delete_removes_it_and_shows_the_next`, `test_cancel_keeps_it`, `test_leaving_the_page_keeps_it_for_the_next_start` (New, an example, closing the window), `test_an_autosave_that_cannot_be_read_says_so_and_stays_offered`
  - `test_an_element_of_the_build_tab_closes_the_page`: it is on the canvas, selected, and Ctrl+Z takes it back without bringing the page. `test_new_run_settings_close_the_page`
  - `test_the_covered_canvas_takes_no_keys_and_no_mouse`: Delete, Tab from the last row, a double click on the page; F5 and Ctrl+V are off with their reasons; a drag from the Build tab is not taken. `test_f4_under_the_page_is_seen_when_it_goes`: the panel is hidden or shown as F4 left it
  - `test_the_search_opens_over_the_page` is added in Task 5
  - `test_tab_goes_through_every_row`, `test_enter_and_space_press_a_row`
  - `test_the_narrow_window_has_one_column` (1024 px with the smallest height: nothing is cut, nothing scrolls sideways), `test_the_text_of_the_page_can_be_read` (contrast and size, with the fixtures `look` and `real_font`)
  - `test_damaged_preferences` (existing, now with the page): the page opens with what can still be read
  - in `test_files.py`: the tests of the autosave question and `test_only_the_first_start_offers_an_example`, the latter as `test_every_start_shows_the_examples`
  - in `test_guide.py`: `test_the_guide_explains_the_start_page`, and `guide_start` joins the pictures of the window
- [ ] **Step 2: Run them.** Expected: fail, the first with "No module named 'hydrosim.gui.start_page'".
- [ ] **Step 3: Implement.** The README says how HydroSim starts now, the guide gets a paragraph and the picture `guide_start.png` (the page with two recent files and an autosave), which `docs/make_pictures.py` takes.
- [ ] **Step 4: Run** `pytest tests/test_gui -q`. Expected: pass. `wc -l hydrosim/gui/main_window.py` is below 1,629.
- [ ] **Step 5: Commit** — `git commit -m "feat: HydroSim starts with a page of the recent models and the examples"`

### Task 5: Search

**Files:**
- Create: `hydrosim/gui/pick_box.py`, `hydrosim/gui/search.py`, `hydrosim/gui/search_box.py`, `hydrosim/resources/icons/find.svg`
- Modify: `hydrosim/gui/add_box.py`, `hydrosim/gui/commands.py`, `hydrosim/gui/main_window.py`, `hydrosim/gui/styles/theme.py`, `README.md`, `docs/elements.md`, `docs/make_pictures.py`, the five pictures of the window in `docs/`
- Test: `tests/test_gui/test_search.py` (new), `tests/test_gui/test_adding.py` (unchanged, as the proof for the add box), `tests/test_gui/test_guide.py`, `tests/test_gui/test_start_page.py`

**Interfaces:**
- Consumes: `add_box.matching()`, `catalogue.ENTRIES`, `Command`, `examples.EXAMPLES`, `HydroView.show_element()`, `MainWindow._on_add_requested()`.
- Produces:
  - `PickBox(LeavesKeyboard)` in `pick_box.py`: what `AddBox` has and a search needs too (the field that keeps the keyboard, the list below it, the sentence when nothing matches, the keys Up, Down, Enter and Escape, closing on a click or the wheel elsewhere and when the keyboard leaves). `AddBox` becomes a `PickBox` that opens at a place of the canvas, with its tests unchanged.
  - `Command.why_off: str`, the reason given to `set_available()`, empty while the command is on.
  - `search.Found`, a frozen dataclass: `kind` (`"element"`, `"command"`, `"add"`, `"example"` or `"recent"`), `text`, `note`, `target` (the id of the element, the `Command`, the type name, the name of the example, the `Path`) and `off` (why it cannot be chosen now, else empty). `search.found(text: str, graph: ModelGraph, commands: Sequence[tuple[Command, str]], recent: Sequence[Path]) -> list[Found]`, where each command comes with the name of its tab.
  - `SearchBox(PickBox)` with `open_with(find: Callable[[str], list[Found]])` and the signal `chosen(object)`, a `Found`.
  - The command **Find** (`MainWindow._act_find`): icon `find`, tooltip "Find an element by its name, or a command by its word", keys Ctrl+K and Ctrl+F. It is the last of **Home > Edit** and the first of the icons at the right end of the top row.

The box opens below the tabs, in the middle of the window's width, 480 px wide or as wide as the window allows, with up to ten rows and a scroll bar for more. Its field says "Find an element or a command". Each row has an icon (that of the kind of the element, of the command, of the kind, of **Examples** or of **Recent**), its text and, at the right in the quieter colour, its note:

| Rows, in this order | Text | Note | Choosing it |
|---|---|---|---|
| the elements of the model, in its order | the name | the kind, as the Build tab calls it | selects it alone and brings it to the middle, at the same zoom, as a click in the list of problems does |
| the commands, in the order of the tabs | the word | the name of the tab | does what its button does |
| the kinds of elements, as the add box orders them | "Add " and the label | "Build" | adds one as a click on its button does |
| the examples | the name | "Example" | opens it as **Home > Examples** does |
| the recent files | the name of the file | "Recent" | opens it as **Home > Recent** does |

A row fits if the typed text, without the spaces around it and in any case, stands in its text; for a command also if it stands in the sentence of its tooltip, and for a kind as `add_box.matching()` has it. Within each of the five parts the rows whose text begins with it come first. With nothing typed, the list has everything. **Find** itself, **Recent** and **Examples** are no rows: their entries are. A command that is off is a row in the quieter colour with its reason in place of the note; it cannot be chosen, and Enter on it does nothing. If nothing fits: "Nothing matches '*text*'.", with as much of the text as there is room for.

The first row that can be chosen is the current one. Choosing closes the box first and then acts, so that a question of the command stands over the window and not over the box. Escape, and a click elsewhere, close it and give the keyboard back to where it was. As for every command, what is typed in the panel is set before the box opens.

- [ ] **Step 1: Write the failing tests**:
  - `search.found()` alone, without a window: `test_elements_come_before_commands`, `test_names_that_begin_with_the_text_come_first`, `test_case_and_spaces_around_do_not_matter`, `test_a_command_is_found_by_a_word_of_its_tooltip` ("timestep" finds Settings), `test_a_kind_is_found_as_in_the_add_box`, `test_examples_and_recent_files_are_found_by_name`, `test_nothing_typed_lists_everything`, `test_find_recent_and_examples_are_no_rows`, `test_a_command_that_is_off_has_its_reason`, `test_200_elements_that_begin_alike_keep_the_order_of_the_model`, `test_a_name_with_an_ampersand_quotes_or_60_characters`
  - `test_ctrl_k_and_ctrl_f_open_the_box`: below the tabs, in the middle, the field has the keyboard. `test_the_button_of_the_top_row_opens_it`, `test_find_is_in_home`
  - `test_choosing_an_element_selects_and_centres_it`: alone, in the middle of the canvas at the same zoom, shown in the panel; with the list of problems open, not behind it
  - `test_choosing_a_command_does_it` (Tidy up, one undo step), `test_choosing_a_kind_adds_one`, `test_choosing_an_example_asks_about_unsaved_changes_first`, `test_choosing_a_recent_file_opens_it`
  - `test_a_command_that_is_off_cannot_be_chosen`: Enter and a click do nothing, the box stays, the reason is shown
  - `test_escape_gives_the_keyboard_back` (to the canvas, and to a box of the panel), `test_a_click_elsewhere_closes_it`, `test_escape_in_the_box_does_not_stop_a_run`
  - `test_what_is_typed_in_the_panel_is_set_first`; `test_ctrl_k_in_a_box_of_text_opens_the_search` (name, description, formula, and a formula whose list of names is open: the list closes)
  - `test_it_works_during_a_run`: an element is found and selected; Run is a row that is off with "A run is going on"
  - `test_the_add_box_closes_when_the_search_opens`, `test_the_list_of_problems_stays_open`
  - `test_an_element_that_is_gone_breaks_nothing`: the row of an element that an undo took away while the box was open is chosen: the box closes, nothing is selected, no fault
  - `test_nothing_matches_says_so`, with a text of 100 characters
  - `test_the_list_follows_a_letter_in_less_than_50_ms`, with 200 elements (the best of five)
  - `test_the_box_fits_the_smallest_window`, `test_the_rows_can_be_read` (contrast and size)
  - in `test_start_page.py`: `test_the_search_opens_over_the_page`, and choosing New there leaves the page
  - in `test_guide.py`: `test_the_guide_explains_the_search`; the keys Ctrl+K and Ctrl+F pass `test_the_shortcuts_are_those_of_the_commands`
- [ ] **Step 2: Run them.** Expected: fail, the first with "No module named 'hydrosim.gui.search'".
- [ ] **Step 3: Implement.** First `PickBox` with `AddBox` on it and `tests/test_gui/test_adding.py` passing unchanged, as a commit of its own (`refactor: the add box shares its field and list`). Then the search. The guide and the README name Find and its keys, and all five pictures of the window are taken again with `docs/make_pictures.py`, as the top row has one more icon.
- [ ] **Step 4: Run** `pytest tests -q`. Expected: pass. `wc -l hydrosim/gui/main_window.py` is below 1,629.
- [ ] **Step 5: Commit** — `git commit -m "feat: Ctrl+K finds elements and commands"`
