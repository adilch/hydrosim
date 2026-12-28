# HydroSim interface refresh: design

Status: approved by the user on 2026-12-24. Stage 1 was built on 2026-12-24, stage 2 on 2026-12-25, stages 3 and 4 on 2026-12-27. Where stage 2, stage 3 or stage 4 was built otherwise than planned, the text below says what was built.

![The Hawkesbury model in the proposed layout](2026-12-24-interface-refresh.png)

The picture is the real `Hawkesbury_Water_Balance_2020` model, with its saved positions, drawn in a 1440 × 860 window at 90 % zoom. It is a drawing, not working software. The Build tab also gets a "Tidy up" button that the picture leaves out.

## Why

HydroSim is for water resources engineers building water balance models. Today the interface gets in their way: elements on the canvas are large and full of detail, the list on the left takes a 200 px column, and every edit opens a pop-up window. The user asked for icons, menu tabs, compact elements and a layout inspired by their EasyFOAM app, and chose to do this before the modelling features.

Checking the real window for this design also showed that basic editing can lose work. A tidier screen on top of that would not help anyone, so those fixes come first.

## What is wrong today

Problems 1 to 7 were reproduced in the running window, on copies of the example models. Problem 8, and the reservoir curve case below the table, were reproduced without the window.

| # | What happens | Why |
|---|---|---|
| 1 | Edit a formula so it no longer uses one of its inputs, then save: **the file cannot be opened again**. No warning is given. | The old link stays, pointing at an input that no longer exists. `ModelSerialiser.from_dict` then refuses the whole file. |
| 2 | Delete an element: it leaves the canvas but **stays in the model**, still runs, is saved, and is back when the file is reopened. The model is not marked unsaved. | `HydroView._delete_selected` only calls `HydroScene.remove_element`. Nothing in the GUI calls `ModelGraph.remove_element`. |
| 3 | Links cannot be deleted. | `HydroView.keyPressEvent` takes the Delete key and handles elements only, so the scene's link code never runs. |
| 4 | Rename an element used in a formula: the formula keeps the old name and the model no longer runs. | Dialogs set `element.name` directly. `ModelGraph.rename_element` is unused, and reads the old name after overwriting it. |
| 5 | Close, choose Save, cancel the file chooser: the window closes and the work is gone. | `closeEvent` and `_confirm_discard_changes` do not check whether the save happened. |
| 6 | Changing the simulation settings does not mark the model unsaved. | `_on_sim_settings` never calls `_set_modified`. |
| 7 | The example offered at first launch opens as one pile. | All five elements are saved at position 0, 0. |
| 8 | A formula that uses a store both by its bare name and with a dot, such as `S - S.overflow`, **gives 0 at every step**. The model check finds nothing wrong. | `_build_local_ns` in `engine/parser.py` replaces the value of `S` with a helper object that has no value of its own. |

Clearing a reservoir's curve while its `area` or `level` is linked damages the file in the same way as problem 1.

More were found by reading the code:

- Saving drops the model's description, author and creation date, because only the name is passed on.
- Restoring an autosave makes the hidden autosave file the model's own file, so later saves go there. Autosaves are never removed, so the question comes back at each start.
- Moving an element marks the results out of date, though no number changed.
- The log opens itself every time a line is written to it, including when a model is opened.
- The "time series too short" warning is raised by the Hawkesbury and Blue Mountains models although their data covers every step of the run: it compares with the end of the last step, not its start.

## Goals

1. No edit loses work or damages a file, and any edit can be undone.
2. Elements cover about a quarter of the canvas area they cover today. In the Hawkesbury model that is 61,600 instead of 261,400 square px.
3. Every command sits in one of five tabs, with an icon and a word. The few that are always visible may also appear as bare icons.
4. A simple model (inputs, formula, store, chart) can be built, linked and run without a pop-up window. Loading a table of data is the exception.
5. Every existing model file opens, and gives the same results as before, except formulas affected by problem 8. The file format does not change.

## Not part of this

- New modelling features: catchments, calendar months, evaporation on reservoirs, scenarios, water balance table, Excel paste, unit conversion. They get their own designs. This one leaves room for them.
- A **Data** tab. The earlier mockup had one, but everything in it except CSV import belongs to those later features. It arrives with them.
- Link thickness showing flow. It needs flows in comparable units, and today a link can carry mm/day, m³/day or a plain number. It belongs with the water balance table.
- Rebuilding the results window. It keeps its own window and layout, and in stage 2 also its own small menu bar. It only takes the new colours. Its two commands for CSV files stand in the Results tab as well.
- Routing links around elements.

## What would make this a failure

- A button that does nothing or says "coming soon".
- An engineer who knows the current app cannot find a command, or a keyboard shortcut stops working.
- A command that can only be found as an icon without a word.
- Results change for an existing model, other than through the fix for problem 8.

## Approaches considered

| | What it means | Trade-off |
|---|---|---|
| **A. Restyle only** | Shrink the cards and list, keep the layout and pop-ups. | Quickest. Does not give tabs or a side panel, and leaves the editing problems. |
| **B. Rebuild in stages, in the current toolkit (chosen)** | Replace one part of the PyQt6 window at a time. The app works after every stage. | More steps. The old and new styles sit side by side for a while. |
| **C. New front end** | Rewrite the canvas and window in Qt Quick or web technology. | Smoothest look. Throws away about 6,400 lines of working interface code, and nothing is usable until late. |

B is my choice, not something the user picked. The calculation engine is separate from the interface, so B hardly touches it.

## Design

### 1. Safe editing and undo

**One place for edits.** All changes to a model go through a new module without any Qt code, `hydrosim/model/editing.py`: add, delete, rename, change formula, link, unlink, copy, paste, move, tidy. The window calls it and then redraws. It can be tested without opening a window.

**Undo and redo** (Ctrl+Z, Ctrl+Y), 100 steps. Each step stores the elements, links and run settings as text. Measured on the two larger example models, storing or restoring one takes about 1 ms or less and 17 KB. One drag, one field change, one paste or one delete is one step. Undo keeps the zoom and position. It keeps the selection where the element still exists.

**Unsaved and out of date.** Both come from comparing stored text rather than from flags:

- Unsaved: the model differs from the last saved one. `ModelSerialiser.to_dict` writes the current time into its result, so leave the metadata out of the comparison.
- Results out of date: something that affects numbers differs from the model that was run. Positions, descriptions and chart titles do not count. Undoing back to the model that was run makes its results current again.

**Deleting.** Delete or Backspace removes selected elements and links. There is no confirmation question, because undo brings them back.

**Renaming** updates every formula that uses the name, matching whole names only (`Rain` must not change `Rainfall`), including the `Name.area` form. Links survive.

**Formulas and links stay in step.** When a formula is changed:

- An input the formula no longer uses is removed, with its link.
- An input that names an existing element is linked automatically. `BlueReservoir.area` links that output. A bare name links the main output: `storage` for a store, `volume` for a reservoir, the only output for the others.
- A link that already exists and is still used is never re-pointed.

**A reservoir's curve** can be cleared while `level` or `area` is linked. The links are removed with it, a message says so, and undo brings both back.

**Damaged files** open again: links to inputs or outputs that do not exist are dropped, the rest loads, and a message names what was dropped. The file on disk is untouched until the user saves.

**Closing.** Cancelling the file chooser, or a save that fails, returns to the model.

**Saving** keeps the description, author and creation date that were in the file.

**Autosave.** A restored autosave opens as an unsaved model, and Save asks where to put it. The autosave is removed when the model is saved, or when the user chooses not to restore it.

**Problem 8** is fixed in the engine, so that `S` and `S.overflow` can be used in the same formula. It is the only change to what the engine calculates in this design. Stage 2 also changed what a run says about an overflow, see section 5.

### 2. Tabs

A 32 px row holds the logo, the five tabs and, on the right, buttons that are always visible: save, undo, redo as icons with tooltips, and Run. Search joins them in stage 5. Under it a 56 px row shows the chosen tab's buttons: a 20 px icon above an 11 px word. Together they are 88 px high; the menu bar and toolbar they replace are 80 px. Double-clicking a tab hides or shows the button row.

| Tab | Buttons |
|---|---|
| Home | New, Open, Recent, Examples, Save, Save as · Undo, Redo, Delete, Copy, Paste · About, Exit. Find comes with stage 5 |
| Build | The five groups of the catalogue: Inputs · Stores · Flows · Formulas and logic · Results. Then Tidy up |
| Run | Settings · Check, Run, Stop, Clear results · Debug, with its four levels of detail in a menu |
| Results | Charts, Export chart, Export all |
| View | Fit, Zoom in, Zoom out, 100 % · Log. Details comes with stage 4, Theme with stage 6 |

- The Build tab was drawn when there were six elements. There are twenty now. Each group shows its elements as buttons, and a group that does not fit becomes one button with a menu.
- The old menus go. Every current shortcut stays. The commands must be attached to the window itself, because shortcuts stop working when the menu holding them is removed.
- While a run is going, Run turns into Stop with a progress line. A command that cannot be used is greyed out, and its tooltip says why. Save is always on, also without changes: the file can be gone without the window knowing.
- The Help menu's "Documentation" entry does nothing today and is dropped until there is something to open.
- If the window is too narrow for a tab, the last buttons move into a "more" menu.

### 3. The canvas

**Elements** are 40 px high and 120 to 180 px wide, in steps of 20: the first width in which the name and the second line have room. Longer names and lines are shortened with "…", the second line never within a number. The full texts are in the tooltip. All 26 names in the three example models fit without being shortened. An element shows its icon, its name and one line:

| Element | Second line |
|---|---|
| Constant | value and units |
| Time series | number of rows |
| Store, Reservoir | small bar and starting level or volume |
| Formula | units, or the formula if there are none. A formula does not widen the card |
| Chart | number of series, and a green dot if there are results |
| Others | what they are set to, such as "2 outlets by share", or else their kind |

Everything else moves to the tooltip and, with stage 4, to the details panel. The tooltip has the kind, the description, the formulas, the inputs and outputs with their units, and what is wrong with the element. The internal ID is no longer shown.

The earlier mockup had 36 px. Drawn at real size, two lines of readable text need 40.

**Connecting.** Each element has one dot on the left (in) and one on the right (out), whatever its number of inputs. Drag from the right dot and drop anywhere on another element.

- If only one combination is possible, the link is made.
- If several are, a small menu at the pointer lists them, for example "overflow → inflow". Inputs already taken are not offered.
- Dropping on a formula that already uses the element makes the link. If it does not use it yet, the settings of the formula open with the name inserted, and the link appears once the formula is valid and confirmed. If the source has several outputs, the menu offers one choice for each. The settings are the current dialog, until stage 4 brings the details panel. A Selector has several formulas, so a message says to write the name there.
- Dropping on a chart adds the next series, up to its limit of 8.
- If nothing fits, a short message at the pointer says why.

**Links** keep their colour and curve. Several links between the same two elements are drawn side by side. A click close to a link selects the nearest one. Selecting an element shows its links at full strength and fades the others, except a link that is selected itself. This is how the design deals with links that pass behind elements: small elements only reduce these cases from 4 to 3 in the Hawkesbury model.

**Adding.** Click a Build button to place the element at a free place near the middle of the view, drag it to a position, or double-click empty canvas. That opens a small box with a field and a list of all kinds of element. Typing leaves those whose name, group or description has the text, names that begin with it first. Enter adds the first, a click any other, and Escape closes the box. The new element is selected. No pop-up opens. Stage 4 makes its name ready to type over.

**Selecting and moving.** Dragging on empty canvas draws a selection box. It selects the elements it touches, and no links. Panning stays on the middle button and Space. Elements snap to the 20 px grid, each by itself; Alt moves them freely. Ctrl+C and Ctrl+V copy and paste. The window keeps the copy, not the clipboard of Windows: it can be pasted into another model opened in the same window, and not into another program. There is no separate shortcut for duplicating, because Ctrl+D already switches debug mode.

A copy keeps its name where that is free, as it can be in another model. Otherwise it gets the next free one (`RunoffRate_2`). Copies lie 20 px to the right of their originals and below them, each further paste another 20 px on, and keep the links among themselves. A copied formula refers to the copies where its inputs were copied too, and to the originals where they were not, so a copied formula always works. Other links to elements outside the copy, such as the inflow of a copied store, are not copied.

**Tidy up** arranges the model in columns from inputs on the left to charts on the right, and then shows all of it. Elements without links stand at the bottom of the first column. The columns are centred on each other. A link that skips a column gets free room, as high as an element, in each column between. It can still pass behind an element. Tidy up is one undo step, and never runs by itself except when a file has every element at the same position.

**Opening a model** fits it to the window, at no more than 100 %.

**Marks.** An element with a problem that is counted has a mark at its upper right corner: a red circle if the problem stops the run, an amber triangle if not. See section 5.

### 4. Details panel

A panel on the right, 280 px wide, adjustable from 260 to 420 by dragging its left edge, which can be hidden (View tab, or F4). Its width and whether it is hidden are kept for the next start. It is wider than the 200 px list it replaces, so with the panel open the canvas is 80 px narrower than before. With it hidden the canvas has the full width. The panel scrolls down when what it shows does not fit, and never sideways.

- **One element selected:** its name and description, its values, then "Coming in" and "Going out" with a link to each neighbour and a button to remove the link. An input without a link is not listed.
- **Nothing selected:** the name of the model (the file's, not to be changed there), its description, run period, time step, and a button for the run settings. The description of the model is part of undo and of "unsaved".
- **Several selected, or links alone:** how many, with Copy and Delete.

There is no OK button. A value takes effect on Enter or on leaving the field. A command counts as leaving, and so does a click on the canvas or on another card; a click on Undo or Redo drops what is typed, and Escape puts the value of the model back. A value that is not allowed is marked red with the reason, and the model keeps the previous one. Three things were built otherwise than that sentence reads:

- What an element already has wrong is no reason to refuse another value of it, or a new element could not get its units before its table. So a value that keeps the same problem is taken without red in the panel; the card, the bottom line and the list of problems show the problem. See "Found while stage 4 was built".
- A choice from a list is always taken, also when it brings a value into use that does not fit yet: "Table of values" starts with an empty table.
- Unticking "No limit" or "Automatic" sets nothing by itself. The number box gets the keyboard, and the number is set by Enter or by leaving.

The dialogs could not simply be moved into the panel: their contents needed between 314 px (Constant) and 768 px (Reservoir). The panel has one form for all 20 kinds of element, and its checks are those of `editing.py`. Its labels are the words of the guide and of the messages, one below the other ("Initial storage", "Lower bound", "Upper bound"), and not those of the picture above ("Start, Lowest, Highest" in one row, and "Notes"). "Data Type" of a Time Series is not shown, as it has no effect on a run.

Every table (a time series, the curve of a reservoir, the cases of a Selector and the others) opens from the button "Edit table" in a window with OK and Cancel, as one undo step, with CSV import and, for a reservoir, a preview of its curves. The formula of an Expression has its colouring, "Insert name", "Test" and "Larger", which opens the same box in a window. The formula lines of a Selector offer the names while typing. "Test" gives no value for a formula that Enter would refuse, and says the reason. A long description or formula shows whole lines only. The old element dialogs are removed.

A double click on an element makes its name ready to type over. For a time series it opens the table. For a chart it opens the results once the model has been run, as before; its settings are in the panel like those of any element.

### 5. Bottom line and log

The bottom line shows the model name, problems, the state of the run, the time step with the number of steps, and the zoom.

**Problems.** The model is checked shortly after each change. "2 problems" opens a list in plain words; clicking one selects its element and brings it into view. A click on a line of the last run does the same with the element whose name is the first thing in single quotes in it. The list is a panel over the lower left corner of the canvas. It stays open while the user works, until its cross, Escape or a second click on the number closes it.

- Red, stops the run: everything `validate_all` reports, and run settings that give no timestep.
- Amber, does not stop it: units that do not match, a time series that is too short, a loop that delays a flow by one step, a name that two elements have or that a formula cannot use.
- Grey, in the list only: an element with no links or without a description, no output linked to a chart, and more than one run asked for when nothing is random, so that only one is made. These are not counted and put no mark on the canvas, because every new element starts that way, or because nothing is wrong.
- What the last run said, such as a division by 0, stands under a heading of its own, "In the last run". It counts as amber as long as the results are current. After that it stays in the list without being counted. The reason why a run failed stands there in red.
- A store that overflowed in the last run stands below that in grey, with the number of steps or, with several runs, the number of runs. It is an ordinary result, so it is not counted.

The "too short" check is corrected to look at the start of the last step. With *Step*, the last row also holds as long as the longest distance between the last five rows: it warns if the last step begins later than the end of the data + that distance − 0.0001 day, so that daily data with steps of an hour, or monthly data with steps of a day, are not called too short. *Linear* and a series with one row have no such time. With that, all three example models show "No problems".

**After a run** the bottom line says "Finished, 365 steps" and the Charts button becomes available. Charts do not open by themselves. When results are out of date, the bottom line says "Results out of date" with a Run button next to it, replacing today's yellow banner. Old charts can still be opened, and carry the same note.

The log never opens by itself, except when Debug is switched on, which writes to it. If a run fails, or cannot begin because of an error, the problem list opens instead.

### 6. Start page, search, look

**Start page.** When HydroSim starts, a page over the canvas and the details panel shows New, Open, recent files and the four example models. It replaces the first-launch question. If there is an autosave to restore, the page offers it at the top, in place of today's pop-up. Examples open as unsaved copies, so saving cannot overwrite the originals. The two larger examples move into the installed package. The simple example gets proper positions.

**Search** (Ctrl+K or Ctrl+F) finds elements by name and commands by word, and also the kinds of element to add, the examples and the recent files. Choosing an element selects and centres it.

**Icons.** Outline icons drawn for HydroSim, one for each command and each element, all in one style. They are not from the Lucide set that EasyFOAM uses, so no licence text comes with them. EasyFOAM's code is not copied: it is under the GPL and HydroSim is under the MIT licence. Its ideas are followed in newly written code. Drawn icons are kept in memory; before stage 2 the file was read again on every repaint.

**Colours.** Inputs green, stores blue, formulas violet, charts orange. Formulas change from teal to violet because teal and green lines are hard to tell apart. All colours come from `theme.py`; before stage 2 about 120 lines elsewhere had their own.

**Text.** Segoe UI, at least 11 px. Before stage 2 the code asked for the font Inter, which was not included, so Windows showed Tahoma instead.

**Dark theme.** Light, dark or "same as Windows", light by default. This comes last and can be dropped without affecting the rest.

## Stages

Each stage ends with a working app, and can be released or stopped at.

1. **Safe editing and undo** (section 1), in the current look. Also everything else listed under "What is wrong today", apart from the log and the "too short" warning, which belong to stage 2.
2. **Tabs, icons, bottom line, log** (sections 2 and 5, icons, colours and text from 6). The left list goes when the Build tab arrives.
3. **Compact canvas** (section 3). Until stage 4, double-click still opens the current dialogs, a new element is only selected, and dropping a link on a formula that does not use the element yet opens the current formula dialog.
4. **Details panel** (section 4).
5. **Start page and search** (section 6).
6. **Dark theme.**

Stage 1 builds on the timing fix in this folder (branch `fix/store-timing`), which is not committed yet and changes some of the same files.

## Found while the elements were built

Small points that were left for the stages below. None gives a wrong result or loses work.

- **Results window:** colours, hidden series, axes and zoom start afresh with each run; "Right axis" stands over the left numbers; boxes overlap at 760 × 520; a typed range is dropped when a series, colour or legend changes. `hydrograph_widget.py` has over 1,400 lines and should be split before its layout changes.
- **Messages of a run** (what failed, in how many steps) stood only in the log. Since stage 2 they stand in the list of problems too. They belong beside the results as well.
- **Old dialogs** (Water Store, Reservoir, Time Series, Expression, Constant, Time History) set values directly and have a layout of their own. The common form of the new elements (`FieldForm`) can replace them, also in the details panel. The dialog of Random Value with Pearson III is 904 px high. "Data Type" of a Time Series has no effect. Two notes in the simulation settings may be cut off.
- **Models:** a disabled start box can show 3 while 10 is stored, in calendar mode. Troubles are counted by the name of the element, so two with the same name share a line. An Allocator can call a rounding remainder a supply below 0, with flows of 100,000,000 beside a demand of 0.001. A value of 200,000 characters in a damaged file is quoted in full.
- **Rare cases, kept as they are:** a chart title like a Windows short name can share a file with another; a second fault at the same line of the program is not logged; up to 0.00000000000002 of the upper limit can stay in a Pool for a step; a formula with an outlet name that would make it longer than 10,000 characters keeps the old name.
- **Dragging** from the list on the left, now the Build tab, and by a double-click was tested with simulated events only, not with a real mouse.
- **Other files:** `docs/screenshot.png` shows the window of stage 3. The script that downloaded the fonts Inter and Fira Code is gone, because nothing used them.
- **Reasons of failed formulas:** a harmless power inside `abs()` can be named in place of the one that failed, and an exponent just beside 3 is shown as 3.

## Found while stage 2 was built

For the plans of the next stages. None gives a wrong result or loses work.

- **Stage 4, details panel:** after a run, a double-click on a Time History opens the results, and its settings can only be opened after *Clear results*. The panel has to end that. Decide who gets Escape, which is Stop for the whole window and closes the list of problems, and where the list stands beside the panel. The state of the run and the problems are kept in several fields of `MainWindow`; one small class for them belongs before the panel.
- **Rows of buttons:** a button in "More" comes back only when the window is resized, and Enter works on the tabs but not on the buttons below them.
- **Results window:** the legend of a chart can lie over a line in its first place, "Best (auto)".
- **After a failed run**, which is rare: "Saved" can stand beside the reason of the failure, and after an edit and an undo "Finished" beside a red "1 problem", if the same model ran before and then failed.
- **Tests:** "FigureCanvasQTAgg has been deleted" is printed by `test_statistics_view.py` without a failure, and `repeat()` in `tests/test_gui/conftest.py` calls a private function of Qt.
- **By hand, not tried yet:** a real drag with the mouse from the Build tab, Escape during it, and a drop outside the window.

## Found while stage 3 was built

For the plans of the next stages. None gives a wrong result or loses work.

- **Stage 4, details panel:** a name dropped on a formula that has something already goes to its end (`2` becomes `2 Rain`), and OK stays off until the formula is completed; the panel should take it where the cursor is, and without a second space where the formula ends in one. The name of a new element is typed there too: until then a new Time History is "Result_1". A double click of the middle button on a card during a selection box opens that card's dialog.
- **Links:** leading links around cards is not built, so after Tidy up a link can still pass behind a card that is not its own (2 in the Hawkesbury model, 5 in the water supply example). Where the two dots of a group are 0 to 2 px apart sideways its links lie nearer than elsewhere, and the group changes its shape when a card is dragged past that point. A link let go on the outer edge of a card's mark makes no link and gives no reason.
- **Tidy up:** one very long column (60 values are 3,600 px) could be broken into several.
- **Cards:** amounts of more than 10 digits are shown as `1.23456789e+11`. At 125 % scaling a part of the canvas that is drawn again differs slightly from a full drawing, which is older than this stage.
- **Add box and paste:** the sentence for no match has room for about ten typed letters, and the wheel over the edge of the box does not scroll its list. After the undo of a paste, the next copy lies two steps of the grid away. A pasted block that is too big for the free part of the canvas shows its first copy, but not always as many as could be seen. A formula that is pasted after its source was renamed, and after another element got the old name, reads that other element; nothing says so.
- **Reasons:** a Selector whose formula names the element with an output that does not exist is told that its formulas "do not use" the element.
- **Window:** a window that is shown maximized from its first moment is fitted to its old size. The app does not start that way today. After a card was moved far out and the move undone, the view can still be moved over the empty canvas out there, until *Fit* is used.
- **Tests:** "FigureCanvasQTAgg has been deleted" is still printed without a failure. The random edits of `test_undo.py` link through the window and not through the canvas. `tidy()` in `layout.py` does five things in one function.
- **By hand, not tried yet:** moving a card freely with Alt held, with real key presses; and a pan with the middle button whose release goes to another window, which now ends at the next move of the mouse.

## Found while stage 4 was built

For the plans of the next stages. None gives a wrong result or loses work.

- **Stage 5, first step: the panel says what is wrong with its element.** A value that keeps the same problem is taken without red in the panel: a new Random Value takes High 0.3, then "Triangular", then "Most likely" 0.9. And it is uneven: where the sentence of a reason holds the numbers, as for the amounts of a store, such a value is refused in red, and after a choice the value that puts it right can be refused until another is changed. The panel should show the present problems of its element below its head; the rule in `editing.py` can then stay. To decide: what an element shows that nothing uses yet, problems that do not stop a run, and when the line is checked again.
- **Before search is added:** the state of the run and the problems are still kept in several fields of `MainWindow`, whose file has 1,629 lines; the small class for them was put off twice. `field_form.py` (856 lines) holds the form and every single box, and `editing.py` has 923.
- **Long tables:** at 100,000 rows every change in the table window checks all rows, which takes 0.3 to 0.4 s ("Add row", a cell), and Ctrl+Enter from a cell that is still typed in takes about 1.4 s. `editing.table_problem()` misses some wrong tables of the newer kinds when another value of the element is wrong from a file.
- **Formula box:** "Insert name" ignores a name that is half typed, and a letter that fits no name ends its list. The red sentence can stand twice after "Test" and Enter. A click in the empty strip below the last whole line of a long text puts the cursor into the line that is not shown, which then scrolls into view. `tested()` asks about the value "formula" whatever the field is, and the larger window reads the units without the guard that the panel has.
- **Links in the panel:** ten links to one Sum are listed "in_10" before "in_2". Quick clicks to remove several links lose every second click, which is the price of the guard against a double click.
- **Keys:** the arrow keys in a number box and then Ctrl+Z take back the last change of the model; Ctrl+Y brings it back. Ctrl+Tab with a name chosen in a list only puts the name in.
- **Other systems:** where the click that closes a list is not handed on, as on macOS, a click on the canvas while the list of names is open only closes the list, and the second click sets the value. Not tried there.
- **Tests and code:** "FigureCanvasQTAgg has been deleted" is still printed without a failure. Two speed tests allow more time than the constraint says and print their times. A third, which holds the time of an edit of a long series against the time of keeping the undo state, measures both without Python's garbage collector: with it, it failed once on Python 3.12 in a run of all tests. An edit of such a series still makes about 180,000 small objects, which set the collector off; the tests before decide what its turn costs, which the docstring of that test says less exactly. A refused value is checked twice, "which values changed" is worked out in two places, and the table window decides "Preview" and sorting by the class of the element. A few names have no user left: the rule `QPushButton[primary="true"]` and eight functions. The commit `0993d61` has a failing test of its own that the next one puts right. Once, and offscreen only, a table window crashed that closed while its hidden list of names was the active window; it could not be made to happen again in four ways.
- **By hand, not tried yet:** a drag of the panel's edge with the mouse in the hand, and the app on a screen at 150 %.

## Found while stage 5 was built

For the plans of the next stages. None gives a wrong result or loses work.

Done from the list above: the panel now says what is wrong with its element, and the state of the run has a class of its own (`run_record.py`).

- **Stage 6 (dark theme):** `docs/make_pictures.py` takes the six pictures of the guide and has to take them in the new colours too. The rows of the search, and the row of the start page that offers a kept copy, have colours of their own in `theme.py`. The test `test_the_rows_can_be_read` holds the rows of the search to a contrast of 4.5 and needs the dark values.
- **Screens that are not at 100 %:** the tests run at 100 %, where a text is a whole number of pixels wide. On a screen at 125 % it is not, and a text that was given its rounded width was cut: "Ho…" for "Home" in the search. That place is put right (`_width_of` in `search_box.py`). 184 other shortened texts were looked at on such a screen and none was cut where it had room, but new code that measures a text and then shortens it to that width has to round up.
- **Start page:** it does not come back in the same window, and there is no command for it. F4 and the zoom act under it. A kept copy that belongs to another HydroSim window which is still running is offered like any other, as the pop-up did. A file given on the command line is not opened today; if one ever is, that start must not show the page.
- **Words:** README and guide say that the page offers "the copy that it kept", where "that HydroSim kept" is meant, and one older sentence of the README says that *Restore* "brings the unsaved changes back", though the copy can be up to 5 minutes old. `test_guide.py` holds the present words.
- **Version:** `pyproject.toml` has the version by hand beside `hydrosim.__version__`, and no test holds the two together.
- **Package:** no test would notice if a built package left out `hydrosim/resources/examples/*.hydrosim`. None was built here.
- **Panel:** an element without links that has a fault shows a warning in the panel, while the bottom line says "No problems" and its card has no mark. For up to 300 ms after a rename the sentence can keep the old name. `_out_of_sight()` reads like a question but also lays the page out. No test covers the scroll bar that comes only because the sentences come.
- **Tests:** in `test_run_record.py` no test shows that `begin_run()` forgets what was said last; a test of the bottom line notices it. The test that a "&" in a file name is shown as it is only proves that two texts are drawn differently.
- **Long files:** `main_window.py` has 1,600 lines. `field_form.py` (856) and `editing.py` (923) are still not split.
- **By hand, not tried yet:** a screen at 150 %, a screen reader, and the app on macOS or Linux.

## Constraints

- PyQt6 and the current dependencies. Python 3.11 to 3.14.
- `hydrosim/engine` is not changed, except for problem 8 and the note on an overflow. `hydrosim/model` stays free of Qt.
- File format unchanged. Theme, panel width and similar choices go in the existing `~/.hydrosim/preferences.json`.
- Saved positions are kept as they are.
- Smallest supported window: 1024 px wide (1280 before stage 2).

## How we know it works

- The 256 existing tests still pass.
- Every problem in the table above gets a test that fails before the fix.
- `editing.py` is tested without a window: rename, formula and link changes, delete, copy and paste, undo and redo. Random sequences of edits must always leave a model that saves, reopens unchanged and can be undone to the start.
- The interface gets its first tests, with `pytest-qt` (already a development dependency): build, link, run and undo a small model using clicks and keys.
- All example models (four since stage 5) give the same results before and after every stage.
- After every stage the real window is opened with the Hawkesbury model and compared with the picture.

## Left to the builder

How files and classes are divided beyond `editing.py`, animation, exact spacing, wording of tooltips and messages, what the icon of each command shows, the order of buttons within a group, and how the clipboard content is stored.

## My choices to check

These were not asked for or decided by the user:

1. Safe editing comes before anything visible.
2. Five tabs, without Data for now.
3. No confirmation question when deleting, because undo exists.
4. Changes in the panel apply at once, without OK or Cancel.
5. Typing a name in a formula makes the link by itself.
6. Elements snap to the grid.
7. Formulas become violet.
8. No link thickness for flow yet.
9. One small correction in the engine, for problem 8, and a note on an overflow in place of a warning.
10. Missing descriptions and unlinked elements are not counted as problems.
