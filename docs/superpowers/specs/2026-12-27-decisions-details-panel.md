# Decisions taken while the details panel was built (stage 4)

The design is `2026-12-24-interface-refresh-design.md`, section 4. These are the decisions that it left open or that came up on the way, all taken without asking. Each has what it costs to change it. The numbers are those of the working notes; 24 was never used, 15 became 16, and 41 replaced 40.

**Two to look at first.** Decision 5: the labels of a store are not those of the picture. Decisions 16, 20, 21 and 42 together: a value that keeps an element's problem can be taken without anything red in the panel, also in a new model. Decision 48 says what is planned for it.

## What the panel shows

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 2 | One form for all 20 kinds of element. The six older kinds (Constant, Expression, Time Series, Water Store, Reservoir, Time History) now list their values the way the newer ones do, and the dialogs of all elements are gone | Two forms would have meant two sets of checks again, which the design itself warned of | The tests that drove the dialogs had to move to the panel |
| 5 | The labels are the words of the guide and of the messages: "Initial storage", "Lower bound", "Upper bound", one below the other. **This is not the picture of the design**, which shows "Start, Lowest, Highest" in one row and "Notes" for the description | One wording in the panel, the guide and the messages; three such labels do not fit a row of 236 px | The form of a store is two rows higher than in the picture. The labels are in one place |
| 3 | "Data Type" of a Time Series is not in the panel | It has no effect on a run, and a setting that does nothing misleads. The file keeps the value | One field back |
| 6 | With nothing selected the panel shows the model: its name as the bottom line has it (the file's, not to be changed there) and its description. The description is part of undo and of "unsaved" | Else a description typed there would be lost at closing without a question | One more field |
| 13 | A selection that is not exactly one element (several, or links alone) shows the count with Copy and Delete | The design names three states and none for a link | A page for one link |
| 10 | "Coming in" and "Going out" list links only. An input without a link is not listed | As in the picture | One grey row per open input |
| 8 | F4 shows and hides the panel | The usual key for properties on Windows, and free | One key |
| 9 | The list of problems stays on the canvas at its lower left; the panel stands beside the canvas | The design asked to decide it | A few lines |
| 46 | The panel scrolls only when what it shows does not fit. The pictures for the guide showed a scroll bar beside a formula although everything fitted; it was put right in the last step, before the pictures were final, and not left for the end | The picture of the guide showed the fault, and a picture taken with it would have had to be taken again | The last step, which was to change texts and pictures only, changed two files of the app as well. They were reviewed with it |

## How a value is set

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 9 | Escape in a field puts the value of the model back and gives the keyboard to the canvas. It never stops a run there | A key that both gives up typing and stops a run would stop runs by accident | A few lines |
| 27 | Unticking "No limit" or "Automatic" sets nothing by itself: the keyboard goes into the number box, and the number is set by Enter or by leaving. Ticking sets at once. **This changes a line of the plan's rules** ("the check box takes effect at once") | A new Water Store would show "Upper bound (0) must be greater than lower bound (0)" the moment the box is unticked | One more key press for a user who wanted 0 |
| 30 | Any command counts as leaving a field, also a command of the View tab | One rule for every command makes sure that a command added later cannot lose typed text | A red reason after a command the user did not think of as leaving |
| 28 | A red field is asked again whenever the model changes. The reason shown is the present one, and it goes when the value has become allowed. The text stays typed, not set | A sentence on screen that is no longer true is worse than none | A little more code |
| 25 | Ctrl+Z and Ctrl+Y in a field work on what is typed there. When the field has nothing of its own to undo, they are the window's Undo and Redo | A key that does nothing right after a value was set reads as broken | A Ctrl+Z too many in a field takes back the last change of the model |
| 29 | Delete, Backspace, Ctrl+C, V, X and A belong to a field only while it holds text. With the keyboard on a drop-down or a check box of the panel they are the window's commands, as on the canvas | As in drawing programs, where the panel of properties does not keep keys that mean nothing to it | Delete right after a choice from a list deletes the selected element. One Ctrl+Z brings it back |
| 18 | Every field for units offers the common units, and an empty one is "-". A choice shows a value from a file that its list does not have | The dialogs did both | A few lines |
| 47 | The guide says "Press Enter or leave the box", and that a click on the canvas or on another card leaves it. It does not say that a typed value is never lost: a click on Undo or Redo while typing drops what is typed, as before | "Go on to another box" read as if a click elsewhere lost the value | Two sentences |

## What is refused, and what is taken

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 16, 20 | What an element already has wrong, word for word, is no reason to refuse another value of it, even if the changed value is the one the reason is about | The panel sets one value at a time. A new Time Series, Expression, Splitter, Allocator and Lookup Table are all incomplete when new, so none could have got its units or its description first. And the checks of the older kinds do not say which value a reason belongs to | An element that was wrong and is still wrong takes the edit without a red mark in the panel. The card, the bottom line and the list of problems show it, and the run stays stopped. **Since decision 42 this needs no damaged file**, see 48 |
| 19 | A value that changes must be right in itself, in every kind | Else one wrong value replaces another without a red mark (a Lag with a delay of 0 from a file took -1) | A table from a file with one wrong cell must have that cell repaired in the same edit as any other cell |
| 21 | Four limits of the newer kinds (such as "Most likely must be from Low to High") go by the same rule of the words: a value that leaves the same sentence standing is taken | A limit of their own would have changed four files of the newer kinds, and the order of their reasons, in a step about the older kinds | When this was decided, the cost was given as "needs a file changed by hand, and then a second wrong value". **That is no longer true since 42:** a new Random Value takes High 0.3, then "Triangular", then "Most likely" 0.9 or 5, with nothing red in the panel. See 48 |
| 22 | The other side of the same rule: where the sentence holds the numbers ("Initial storage (0) must be 5 or more"), another wrong amount makes a new sentence. A Water Store or Reservoir that a file brought with a wrong amount can therefore be refused another amount until the value that the reason names is set first | The checks of the elements give sentences, not codes. It needs a file that was changed by hand | Such an element must be repaired in the order that the reasons give. And it is uneven with 21: one kind of wrong value is refused in red, the other taken without a word |
| 17 | The three volumes of a Reservoir are 0 or more | The boxes of its dialog took no less | One number. A file with a negative volume gets no new error |
| 26 | A formula that changes may not name an element that the model does not have, in every kind | So that every way of editing refuses the same | A formula cannot be typed before the element that it names exists |
| 23 | A table that changes is checked in full, whatever was wrong in it before | Else the table window would take a table that is still wrong without a word | A small hook on two kinds |
| 42 | A choice is always taken, also when a value that it brings into use does not fit yet: "Table of values" of a Random Value and "Unit hydrograph" of a Routing start with an empty table. The element has that problem until it is put right, as a new Splitter has one | With the dialogs gone, these two settings could not be chosen at all: the panel refused the choice because the table was empty, and the table is only there once the choice is made | An element can get a problem by a choice. The card, the bottom line and the list of problems show it, and the run refuses |
| 43 | One exception: a choice is still refused if it would bring into use text where a number belongs | With such a value in use the model could not be saved, run or undone. Only a file changed by hand can have it | That element of such a file cannot be repaired in the app |

## Formulas

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 11 | An element dropped on an Expression with an empty formula sets its name at once. With a formula it puts the name in where the cursor is, and Enter sets it | An empty formula has one sensible result, a written one does not | One click more or less |
| 38, 41 | "Test" never gives a value for a formula that Enter refuses: one that names what the model does not have, the Expression itself, or a loop. It says the reason of Enter, in red. (40 said to leave loops alone; 41 replaced it) | A green value for a formula that cannot be set misleads, and "my store plus the inflow" is a formula a beginner writes | "Test" asks the model more at a click |
| 39 | The box for formulas and the box for the description share the code for their height | It would otherwise be there twice | One small file more |

## Tables

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 4 | A table and the large box for a formula open in windows with OK and Cancel, one undo step each | The design takes them "from the current dialogs", and "no OK button" is said of the panel | No undo cell by cell in a table |
| 33 | A new row of a Time Series has the time of the last row + 1, and 0 in an empty table. Other tables get the defaults of their columns | With 0 and 0 every new row made the table wrong at once | One rule for one kind |
| 35 | Enter goes to the cell below. Tab goes on, and after the last cell to the buttons. Ctrl+Enter is OK from anywhere in the window, and the tooltip of OK says so | Enter must stay the key for the next cell when rows are typed in, and a long table has no last cell within reach | Ctrl+Enter must be learnt |
| 36 | While a cell is typed in, the table is checked 300 ms after the last letter, not at every letter. OK never takes a table that was not checked as it stands | With 100,000 rows one letter took half a second and six letters two and a half | The red reason comes a third of a second later in every table |
| 37 | Ctrl+Enter from a cell that is still typed in takes about 1.4 s at 100,000 rows | To save the second check the model would have to trust a table as already checked | 0.4 s over a second, in a rare case at an extreme size |
| 34 | Copying the values of an element was made faster, in code that every edit uses | 100,000 rows should never hold the app for more than about a second | Paths that every edit takes were changed for speed. They were reviewed for that |

## Links in the panel

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 31 | With the keyboard on the row of a link, Delete and Backspace remove that link, never the element | The row shows a bin and says "Remove this link" | To delete the element the canvas must be clicked first |
| 32 | After a key removed a link, the keyboard stays in that list. After a click of the mouse the canvas has it | A second press of Delete would otherwise delete the element | A key pressed twice removes two links, as in any list |

## The double click, and what went with the dialogs

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 14 | From the third to the eighth step the panel and the old dialogs had different words for the older kinds | Inside this branch only | None, now that the dialogs are gone |
| 44 | Everything that only the dialogs used is gone from the program, also three functions of the model that only tests still called. Tests now change a formula the way the app does | Two ways to change a formula, of which the texts describe the unused one, mislead the next reader | 49 places in 13 test files changed |

## Order of work

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 1 | Stage 4 was started without a new round of approval | Your "go ahead" for the stages of the approved design | You can stop it. Nothing is pushed |
| 12 | "Values of one element" was built in two steps: the values, then what is typed and not yet set | A reviewer can reject the second without the first | One more review |
| 7 | The small class for the state of the run, a note of stage 2 for this stage, was not built | The panel reads none of those fields, so nothing here gets easier by it | The main window's file stays long |
| 15 | Became 16 | | |
| 45 | A test that had been moved from a dialog to the panel no longer pressed the key it was about. It was written again to assert what happens when an element goes while its name is typed | A test that asserts nothing of its name hides the case it was written for | One test |

## After the review of the whole branch

The last review read the whole stage at once. It found nothing that loses work or gives a wrong result, and sixteen smaller points. One round of fixes followed, with one more review of that round. The last run of all tests then found one more thing, in a test and not in the app; it is decision 53.

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 48 | The point of 16, 20, 21 and 42 is **not** repaired in this stage. "The panel says what is wrong with its element" becomes the first step of the next plan, with a review of its own | It needs decisions that a round of fixes with a single review should not carry: what an element shows that nothing uses yet, problems that stop a run and those that do not, when the line is checked again. Nothing is lost meanwhile: the run stays stopped, and the card is marked once the element is in use | Until then, three steps in a new model leave a wrong value without a red reason in the panel |
| 49 | The round of fixes took what a user sees or waits for: a units change and "Add row" and "Remove row" at 100,000 rows, the message about preferences that could not be saved, a sentence that stood twice in the guide, the cut line under a long description in the first picture of the README, three sizes that were not in the theme, one comment in the code. It left the points that change nothing a user can see; they are in the design under "Found while stage 4 was built" | One round, one review of it. The speed fix touches the copy that every edit makes, so it was given conditions: no table may ever be changed through a copy, with a test for every kind that has a table | If sharing a table between an element and its checked copy is ever wrong, an edit that is refused could change a table. The tests of 10 kinds and the reviewer's reading found no such way |
| 50 | The guide's sentence "A click on the canvas or on another card leaves the box too" stays. Two reviews had said that it is false while the list of names is open | They had tried it without a real window. In the real window on Windows, one click closes the list **and** sets the formula: on the empty canvas, on another card and on Run. The sentence now has a test that holds it | On a system that does not hand on the click that closes a list (macOS), the first click only closes the list and the second sets the value. Nothing is lost there either |
| 51 | One reported fault was dropped: "Test" in the larger window was said to show "None" as units for a file without units | It cannot happen: such a file is loaded with "-" for no units, and has been since before this stage. Both the fixer and the reviewer tried it | If a later way of loading skipped that check, the larger window would show "None" |
| 52 | One commit of the round, `0993d61`, has a failing test of its own, which the next commit puts right. The history was left as it is | Commits of this branch are not rewritten | A search through the history for a fault can stop at that commit for a reason that is not the app's. Joining the two commits before a merge would remove that |
| 53 | After the round of fixes, one more change: a speed test of that round failed once, on Python 3.12 only and only in the run of all tests ("283 ms, and 107 ms for the undo state"). The test now measures its two times with Python's garbage collector switched off. No program code changed | The suite has to pass on every supported Python before the branch is offered. The cause was found before the change: the edit of a series of 100,000 rows takes 53 ms of work on every Python, and the rest was the collector, whose cost depends on what the tests before have left in memory. With the copy of the table put back, which is the fault that the test is for, it still fails on all four Pythons (about 200 ms against 100) | The test no longer sees a slowdown that comes from the collector alone. In the real window, Enter in *Units* of such a series took about 250 ms, see below |

## What the last checks showed

**In the real window**, at 125 % as on your screen, on a hidden desktop:

- Before the fix, a long formula showed the top of one more line at the lower edge of its box (in the larger window 2,554 pixels of it). After the fix none, in every state tried: description and formula at 260, 280 and 420 px, the larger window at three heights, scrolled by the bar, the wheel and the keys.
- A Time Series of 100,000 rows, before and after the fix: Enter in *Units* about 500 ms, now about 250. "Add row" 830 to 1,040 ms, now 380 to 520. "Remove row" 860 to 940 ms, now 380 to 490. The rest of an "Add row" is the check of all rows.
- The left edge of the panel can be dragged: it stops at 260 and 420 px, and the width is kept for the next start. A card under the edge can still be clicked.
- A rename that is still typed when another card is pressed, in a model where a message has to open ("Formulas left alone"): the name is set, the pressed card is selected, nothing is dragged.
- The smallest window (1024 x 700) with the panel at 260 px, the log and the list of problems open: nothing is cut and nothing scrolls sideways, for nine kinds of page.

**Tests:** All 8,337 pass on the last version on Python 3.14 and on Python 3.12, each in about nine minutes. On Python 3.11 and 3.13 all 8,337 passed on the version before the change of decision 53, and the one changed test file passes on the last version. The first run on Python 3.12 had the single failure that decision 53 is about. The only noise is the known message "FigureCanvasQTAgg has been deleted" from the tests of the statistics view, which fails nothing.

**Not tried:** macOS and Linux (see 50), and a real drag with the hand on the mouse; all clicks and keys were sent by a script.

