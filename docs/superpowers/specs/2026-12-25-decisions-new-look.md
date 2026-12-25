# Decisions taken while the new look was built (stage 2)

The design is `2026-12-24-interface-refresh-design.md`. These are the decisions that it left open or that came up on the way, all taken without asking. Each has what it costs to change it. The numbers are those of the working notes.

## What you see in the window

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 4, 8 | The icons are drawn for HydroSim. They are not the Lucide icons that the design named. In the first version, still in the history of the branch (`4997195`), Undo and Redo were nearly the same as those of Lucide | No download, no licence text, and one style for commands and elements | About 30 small files to exchange. Lucide's licence allows the use, so a notice would do for the history |
| 5 | Tidy up, Copy, Paste, Details, Find and Theme are not there yet | A button that does nothing is a failure, says the design | Nothing: they come with their stages |
| 6 | "No output is linked to a chart" is a note that is not counted, and an empty model has no problems | Every new model starts that way | One word in the program |
| 7 | Switching on Debug still opens the log | It is asked for by that | One line |
| 11 | The results window keeps its own small menu | The plan was about the main window | One small menu to take away |
| 12 | After a run without a Time History, Charts and both exports are grey and say why | The buttons did nothing then | One sentence |
| 13 | Save is never grey, also when nothing has changed | A wrong "nothing to save" can cost a model | The icon does not show that all is saved. The title does, by its star |
| 18 | With *Step*, the last row of a time series holds as long as the longest distance between its last five rows. **This changes a line of the design** | Daily data with steps of 6 hours are complete, and must not give a warning | Rows at irregular times can end early by that distance without a warning |
| 21, 30 | The list of problems is a panel that stays open while you work. Escape on the canvas stops a run and does not close it | You would have to open it again after every repair | It covers a corner of the canvas until you close it |
| 22 | What a run warns about, such as a division by 0, counts as a problem while the results are current. **The design counted only problems of the model** | The log is closed, so nobody would see it | The number has to leave these out |
| 23, 26 | A failed run says "The run failed" and opens the list, without a message box. The reason counts as an error until the model changes | The same place for everything that is wrong | One text |
| 24, 28 | *Run* stands beside *Results out of date*, also after "Saved" and "Stopped", but only if a run can begin | The yellow line did that before | Nothing |
| 25, 26 | The number of elements and the duration of a run are no longer in the bottom line. The duration is in the log and in the results window | The approved picture | One text each |
| 27 | If the preferences cannot be saved, a message says so once, and not while closing | The bottom line is needed for "Model loaded" at that moment | One message |
| 33 | An overflow is a note and not a problem, also with a single run | It is an ordinary result. The example "Water supply system" said "1 problem" after every run | An overflow that you did not expect is only in the list |
| 34 | A click on a line of the last run does not show the element yet | The run would have to tell the element with each line | One click less. Planned with the compact canvas |
| 36 | Del in the list deletes the element of the row that you clicked, and never another one that is still selected | The list itself says "delete it if it is not needed" | Undo brings it back |
| 37, 40 | An old failure gives way to what the results on screen say, unless the bottom line still says "The run failed" | "No problems" stood beside results with a formula taken as 0 | The reason of an old failure is gone from the list after an undo |

## How problems are told

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 16, 17 | One error for each group of elements that hang together in loops, told by its shortest loop | After a repair the next loop shows | The number can stay the same after a first repair |
| 20 | The advice for a delayed flow stays short: with two Lags in one loop the second flow is on time, and a Lag keeps its delay in days when the timestep changes | This is how a run treats loops, and the engine was not to be changed | A sentence more in the guide |
| 29 | A check that fails by a mistake of HydroSim stops the run from starting. "Run once and not 100 times" is a note in the list | Both stood only in the closed log | A few lines |

## Mouse and keyboard

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 1 | A click on a button does not take the keyboard from the canvas. The Tab key reaches all buttons | Space pressed a button by surprise. Use without a mouse has to work | One setting |
| 2 | Delete only shows its key and is not a shortcut of the window | Else it would delete elements while you edit a text | One setting |
| 9, 10 | A double click on *Stop* never starts a run. On *Run* the second click counts if the first run has ended | A run began by surprise | A click on *Run* within half a second after *Stop* does nothing |
| 14 | A key that is held never goes on to another button | After an undo, a second press could delete an element | Nothing |

## Files and texts

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 31, 38 | `download_fonts.py`, the folder for fonts, `hydrosim/app.py` and two style rules are gone | Nothing used them | Git brings them back |
| 32 | The README has a table "Where Things Are Now" | For people who know the old menus | A few lines |

## Order of work

3: between two steps, the text on the timestep and the yellow line stayed where they were, so that every step left a whole app. 15, 19, 29, 35: small points from the reviews were repaired at once where the same lines were open anyway. 35: a test finds a wrong path in the texts only if it is in bold.

39, 41: what was left as it is stands in the design under "Found while stage 2 was built". Beside that: the tooltip of a folded group keeps the old word of a renamed command; one loop through stores can give several warnings, each of them true; a chart without links gives two notes; on a canvas lower than 180 px the list takes more than 40 %; the menu of recent files keeps about 100 small objects in memory for every 20 files.
