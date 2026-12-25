# Decisions made while building, December 2026

The user approved the design of the interface refresh, asked for elements like those of GoldSim, and said "go ahead". Everything below was decided on the way without asking. Each line says what was decided, why, and what it costs if it was wrong. Most can be changed in a line or two. S1 to S13 belong to stage 1 of the interface refresh (safe editing and undo), E1 to E69 to the elements.

**The ones an engineer should look at first:** E22 to E25 and E27 (what a rounded time means), E12, E56 and E61 (stores and losses), E40 (days above 0), E43 (runs with a fault), E50 and E51 (the example), E60 (the limit of values), E63 (which CSV files are read).

## Results and time

| No. | Decision | Why | If wrong |
|---|---|---|---|
| E17 | Steps are exactly one timestep apart, also when the run is not a whole number of steps. The settings say up to which day the run goes. | A schedule was read at the wrong time otherwise. | Such runs change; they were wrong before. |
| E20 | How the steps are worked out: from the start to the day where the steps end. | Whole runs stay the same to the last bit. | None known. |
| E21 | A run counts as whole if it misses the end by no more than the rounding of the settings box. | 365/7 or 365/30 days as a timestep. | Spacing differs by at most 0.000001 day, as always. |
| E22 | A timestep within that rounding of a whole number of minutes is that number of minutes: 0.041667 is 1 hour. | 10 years of hours had one step too many. | Old models with such a step change in about the fifth digit. |
| E23 | The same for 1/2 to 1/24 day: 0.142857 is 1/7. | They were read right before. | Some steps change that were read wrongly. |
| E24 | A time typed with four decimals counts too: 0.3333 is 8 hours, 0.0417 is 1 hour. | People type it so. | Whoever means 0.3333 day is 3 seconds off. |
| E25 | A row of a Time Series read step by step counts for a step that begins up to 0.09 seconds before it. | HydroSim's own export writes six decimals. | A row up to 0.09 seconds late counts for that step. |
| E27 | Start and end follow the same rule. The settings keep what was typed. | One rule for all times. | A run from 0.2083 begins 3 seconds later. |
| E29 | A timestep is saved as the exact number. | It is what the run uses. | None. |
| E30 | `t >= 0.6667` in a formula is one step late if the run starts at 0.6667, since `t` is exactly 2/3. | A tolerance inside formulas would change what they say. | Such a formula starts one step later. |
| E52 | Three places that gave a wrong number without a word were settled: `if_` works out only the chosen side, a division by 0 is named in the log, rounded times in the rows of tables count like all typed times. | Silent wrong numbers are the worst that such a tool can do. | Models that relied on them change in those steps. |
| E54 | `t` is a plain number in formulas: `(t >= 1) + (t >= 2)` counts to 2. | It gave 1. | Such formulas in old models give other numbers. |
| E55 | Quarter hours and minutes need six decimals in tables. | Four decimals cannot tell them apart. | Such data come one step late, as before. |
| E58 | A row of a table is moved by at most half of its last decimal, and never to a later time. | Rows that were on time stay so. | A few steps in data by seconds with too few decimals. |
| E68 | Lookup Table and Time Series can differ by one step at the very edge, in data every few seconds. | Neither is better in general. | One step in such data. |
| S6 | Drawing a deleted link again marks the results as out of date. | A false mark is harmless. | One needless run. |

## Stores, sharing and loops

| No. | Decision | Why | If wrong |
|---|---|---|---|
| E8 | A Splitter or Allocator without outlets is refused. | All water would go to `remainder` without a word. | An unfinished model does not run. |
| E12 | A Pool without outlets is allowed. A negative inflow can take a Pool below its lower limit. | Losses are real, and the balance must close. | A check to add. |
| E13, E15 | What counts as an overflow or a shortage: more than a very small part of the limit and of the water moved in the step. | No false events from rounding. | A tiny event is not counted; its water stays in the store. |
| E14 | In a loop through a store and a Routing, both links are read one step late, with a warning. | The rule for all loops. | A return flow arrives up to one step later. |
| E16 | Water Store and Reservoir follow the same rule for rounding. | One rule. | A trickle far below the balance check is dropped. |
| E33 | A Switch that is on at the start does not count as a start. | The pump was running before. | One number. |
| E56 | The lower limit of a Pool holds for users and not for losses. The guide shows a loss that stops by itself. | The design. | A storage below 0. The log now says so. |
| E61, E67 | An Allocator counts a supply below 0 as 0, and the log says in how many steps. The same line exists for a Pool below 0. | The rule of the design; before, nobody was told. | A gap in the balance, which is named. |

## Many runs, statistics and results

| No. | Decision | Why | If wrong |
|---|---|---|---|
| E34 | Pearson III takes a negative skew. | Usual for the logarithms of floods. | A field accepts more than some need. |
| E35 | A spread of 0 gives a constant. | Randomness can be switched off. | A typing mistake is not caught. |
| E36 | The numbers of the Rain Generator count from the first day of the run. | A longer run begins like a shorter one. | Rain would have to be tied to the date. |
| E37 | The results window stays open and shows new results on the same tab. | A window that vanishes while you read is worse. | One line. |
| E39 | A message that comes up in several runs is written once, with the number of runs. | A log that can be read. | Some lines of log. |
| E40 | The statistics have "Days above 0". | The median overflow is 0 although the dam overflows in most runs. | One column too many. |
| E41 | New results wait while a dialog of the results window is open. | The file holds what was on the screen. | They appear a moment later. |
| E42 | Apply with both Y boxes on Auto shows everything. | That is what Auto says. | One more zoom. |
| E43 | A run with a value that is no number has no statistics, and then all runs together have none. | A mean of the rest would hide a fault. | One bad run of 1,000 empties the view. |
| E44 | The CSV of a chart holds the series of that chart only. | "Export All" wrote the same numbers into every file. | Export several files. |
| E38, E60 | At most 50,000,000 values are kept, also in a single run. | A typing error in the end time filled the memory. | A very long run with about 100 charted outputs has to be split. |
| E62, E67 | Exported values have 12 significant digits, times six decimals. Numbers copied from the table are the same, without commas for thousands. | Small values were exported as 0.000000. | A script that reads fixed decimals has to be adapted. |

## Editing, formulas and links

| No. | Decision | Why | If wrong |
|---|---|---|---|
| S5, S12 | Undo works with a text of the whole model. After an undo a file can have 60.0 for 60. | Values are equal. | Untidy differences for someone who compares files as text. |
| S7 | OK stays possible if an old formula is faulty and was not changed. | An element must be nameable while unfinished. | One line. |
| S9 | The question about restored work has a Cancel button. | Escape would have deleted the work. | One more button. |
| E6 | Enter means OK in all dialogs. | It used to close them and lose the edit. | One line. |
| E7 | If an edit of outlets changes what the bare name of an element means, the outlet is written into the formulas. | Nobody gets another outlet's water unnoticed. | A formula text changes that nobody touched. |
| E9, E10, E31, E32 | An edit never moves an open or removed link to other water by itself. | The same. | A link to draw by hand. |
| E11 | The table of outlets remembers which row was which. | "Remove a row, add a row" looked like a rename. | A little bookkeeping. |
| E19 | A link that an edit removes is named after OK. Days since the start follow the run settings: a run from day 100 begins at day 100. | As in all elements. | A help text and one subtraction. |
| E28 | A formula has at most 10,000 characters. | A longer one stops the window. | A longer one has to be split. |
| E53 | `and` and `or` give one of the two values, as in Python. | A change could alter old models. | Whoever does not read the guide adds up wrong things. |
| E57 | Every function is checked for its number of values. | A wrong one could hide in the side of `if_` that is not chosen. | A faulty formula in an old model has to be corrected before it runs. |
| E2, E59 | An element without links never stops a run. What is wrong with it is in the log. | The guide promises it. | A forgotten link is only told in the log. |
| E64 | Double, empty or reserved names in a file made by hand are a warning at each run. | Old files may have them, and run. | Seen only in the log. |

## Files and examples

| No. | Decision | Why | If wrong |
|---|---|---|---|
| E4 | A damaged value in a field that does not apply is kept, and named when the field applies. | One rule for opening and checking. | Noticed later. |
| E18, E63 | Tables read CSV with commas and days since the start. Semicolons, decimal commas and dates are refused with a clear message. A file that is not UTF-8 is read (E67). Pasting from Excel is planned for later. | Reading them well is a feature of its own. | The file has to be saved in another format first. |
| E46 to E49 | File > Open Example. An example opens as a new model, the first start offers the simple one, and nothing is saved into the folder of the examples. Damaged units count as none. | The bundled files stay as they are. | One menu entry, one check. |
| E50, E51 | The example: a catchment of 45 km2, a dam of 4,000 ML, a creek of 1 day. Evaporation is left out and named so. | The farm is cut in dry years and not in usual ones. | The numbers of the example. |

## How the work was done

| No. | Decision | Why | If wrong |
|---|---|---|---|
| S1, S3, S4, S8, S10, S11, S13 | Stage 1: one test file changed, each agent signs its own commits, an extra step for a crash after Delete, five older faults fixed, a hole in the formula reader closed in the first step of the elements. | Each lost work, changed numbers or was unsafe. | Larger commits. |
| S2 | A branch in the project folder, not a separate copy. | The plan named it. | A mixed folder if you edit at the same time. |
| E1, E3, E5 | The form of the new dialogs is a widget of its own; lists and boxes got visible arrows and ticks. | The details panel can take the form over. | One class. |
| E26, E45 | Steps 8 and 12 were split into smaller ones with a review each. | Each is worth a look of its own. | More reviews. |
| E65, E66 | Left for the interface refresh: the old dialogs, colours and fonts, faster drawing. The old balance rules of Water Store and Reservoir stay. | They are planned there, or keep old models as they are. | Small. |
| E69 | Two small commits after the last re-check. | A test failed on Python 3.11 to 3.13, and its fix moved the result of *Test* out of view. | Two more steps. |
