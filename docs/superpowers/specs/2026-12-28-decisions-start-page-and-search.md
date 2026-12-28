# Decisions taken while the start page and the search were built (stage 5)

The design is `2026-12-24-interface-refresh-design.md`, section 6, and its note "Stage 5, first step" under "Found while stage 4 was built". These are the decisions that it left open or that came up on the way, all taken without asking. Each has what it costs to change it. The numbers are those of the working notes; 15 was never used. A decision with a letter came with the instructions of a step, or was an agent's own and was accepted.

**Three to look at first.** Decision 3: the start page shows once, when HydroSim starts, and there is no command that brings it back. Decision 1: a new element that nothing uses yet shows its fault in the panel, while the bottom line still says "No problems" and its card has no mark. Decision 7: the search finds more than the design names, which makes its list longer.

## The start page

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 3 | The page covers the canvas and the panel. It shows once at the start and goes with the first model or change. It does not come back in the same window | The design says "with no model open", but the window always has a model, so "open" is read as "started by you". A page beside an empty panel would show two empty things | A "Start page" command in Home |
| 5 | Four examples, not the three of the design: the water supply example came later. On the page they are "Simple water balance", "Hawkesbury water balance", "Blue Mountains reservoir" and "Water supply system", each with one sentence | The README and the guide now use the same names | Captions and two pictures change |
| 4 | *Delete* beside *Restore* asks first, with *Cancel* as the answer of Enter. Leaving the page any other way keeps the copy for the next start | The pop-up it replaces deleted on "No" with a warning in its text; a button beside *Restore* needs the same care | One click less |
| 19 | A copy that cannot be deleted, because another program has the file open, says so, and its row stays | The agent found that the click did nothing and said nothing. A click that fails has to say why | One message less |
| 20 | *Check*, and a click on the number of problems in the bottom line, make the page go, so that the list is seen. F4 and the zoom act under the page: F4 is seen when the page goes, and the figure in the bottom line answers the zoom at once | *Check* asks a question whose answer must be seen; under the page it looked as if nothing had happened | One more way to leave the page. The kept copy stays for the next start, as for every other way |
| b | The page adds no rule of its own to the commands. Each is on or off as for an empty new model, and one that changes the model makes the page go | A second set of rules for "page shown" would have to be kept in step with the first | A few lines per command that should be off |
| c | A start that opens a model at once leaves no page over it | The page is for the start with nothing to show | None |
| d | The first five recent files, in the order of the menu. An entry that has no file name is no row, in the menu, on the page and in the search | A short list leaves room for the examples in the smallest window. The review found that a damaged entry gave a row without a name | One number |
| f | Saving the empty model under a name makes the page go. *OK* in the run settings without a change leaves it | The first is the start of a model. The second changed nothing | A few lines |
| h | The page is at most 968 px wide, and has one column below 760 px | Lines of text over the whole of a wide screen are hard to read. At 1024 px, the smallest window, two columns still fit | Two numbers in `theme.py` |
| i | The question before a delete is titled "Delete Unsaved Changes". *Restore* is an outlined button, not a filled blue one | White on that blue has a contrast of about 4.0, and the constraints ask for 4.5 | A colour |
| 18 | The plan named a test "the narrow window has one column" for 1024 px. The rule of 760 px stands, and the test was split and named for what it proves | The name came from my plan and was wrong | None |
| o | A file given on the command line is not opened, as before this stage | `main()` never opened one. If it ever does, that start must not show the page | Noted in the design |
| p | A kept copy that belongs to another HydroSim window which is still running is offered like any other | The pop-up did the same | Noted in the design |

## The search

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 7 | Besides elements and commands, the search lists the kinds of element ("Add Reservoir"), the examples and the recent files. A command that is off is shown grey with its reason | The design names elements and commands only. Whoever types "reservoir" expects to be able to add one, and *Recent* and *Examples* are menus whose entries are what is looked for | A shorter list: one line per kind of row in `search.py` |
| 8 | Ctrl+F opens the search as well as Ctrl+K | It is the key that people try first, and it was free | One key |
| 21 | Each thing is one row. A command that stands in several tabs has the name of the first; a command that only opens a list is no row. All recent files are rows, with the whole path as tooltip | Two rows for one command look like two commands | A longer list |
| 21 | Ctrl+K while the box is open keeps it and selects its text. The box stays in the middle, below the tabs, when the window changes its size. The tooltip of *Find* names Ctrl+K | A second press is usually the wish to type again | A few lines |
| k | "add" finds all "Add …" rows. A command that is off is also found by the words of its tooltip. The arrows can go to a row that is off; Enter does nothing there | The agent's choices. A row that the arrows jump over makes the list hard to follow by eye | A few lines each |
| n | After an element is chosen, the canvas has the keyboard, from wherever the search was opened, so that Delete acts on the element. If the element is gone meanwhile, the keyboard stays where it was | The agent had left the keyboard where the search was opened from. The review found that Delete then did nothing | The older behaviour is one line |
| 22 | Ctrl+K and Ctrl+F typed in the add box open the search, and the add box closes | The key of a command must not do nothing where its button works | A few lines in `pick_box.py` |
| 23 | When commands come on or go off while the box is open, as at the end of a run, the list is found again with the same text, and the current row is kept if it is still there | Else a row stayed grey with "A run is going on" after the run, and Enter did nothing on it | A few lines |
| 24 | The older test "no key in the field of the add box is a shortcut of the window" now leaves out Ctrl+K and Ctrl+F besides Escape | Its rule stands: a key that means something in a text field belongs to the field. These two mean nothing there | The refactoring commit `55aba24` is the proof that the add box was kept: its tests passed there unchanged |
| 27 | **Found in the real window after the reviews:** on a screen at 125 % about half of the notes at the right of the rows were cut with "…" although there was room ("Ho…" for "Home"). It got a fix and a check of its own (`1892b3a`) | The note was given the rounded width of its text, and on a scaled screen the text is a fraction of a pixel wider. No test saw it, as the tests run at 100 %. It shows in the first second of use on your screen | One more round of an agent, and the last test runs were started again |

## The panel says what is wrong with its element

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 1 | The panel shows the faults of an element that nothing uses yet, one by one, with the sign of a warning. Its card has no mark and the bottom line counts nothing, as before | The check words such a fault only as part of a note. A new element is exactly the case that decision 48 of stage 4 was about | If the card and the bottom line should show it too, the note has to become a warning in the list of problems |
| 2 | The sentences stand below the head of the panel, above *Name*, and take no room when nothing is wrong | The design note asks for "below its head" | The boxes move by its height when it comes or goes, 300 ms after an edit. A place of fixed height would end that |
| 12 | When the sentences come, go or change their height while a box of the panel has the keyboard and was in sight, the panel scrolls the least that brings the box back. Else the scroll position stays | A box that is typed in must not leave the screen by itself. The plan only said that the keyboard stays | A small move of the page that you did not ask for |
| 13 | "In sight" means the whole box | A box that is half seen was not fully seen before either | A half-seen box that is typed in can leave the screen when a problem comes |
| 11 | The new part has a file of its own, `details_problems.py` | `details_panel.py` had 595 lines | One more file than the plan names |

## Examples, pictures and old files

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 6 | `make_example.py`, `make_reservoir_example.py` and `test_isolated.py` in the project folder were first left alone, as files of the first version. **You said they can go, and they are removed** (`d2170c7`) | They would have written a model into whatever folder they were started in | `git revert d2170c7` |
| 9 | A script takes the pictures of the guide and is committed: `docs/make_pictures.py`. It stops with a message if HydroSim shows a message box or a run does not end, and writes no picture then | The pictures were taken three times in this stage and will be taken again with the dark theme | One more file to keep working |
| 14 | `docs/guide_problems.png` was taken again one step earlier than planned; all five older pictures were taken again when *Find* came to the top row | The step before had changed the panel in that picture | More changed pictures in the history |
| 17 | The picture of the start page shows made-up recent files and a fixed time, and comes out the same on every run | A committed picture with a real path would give away the account name of this computer | The picture shows files that do not exist |
| 10 | `field_form.py` (856 lines) and `editing.py` (923) are still not split | Nothing in this stage changes them | They stay long |

## Order of work

| | Decision | Why | If it is wrong |
|---|---|---|---|
| a | The state of the run moved out of the window into a small class, `RunRecord`. A value that an older test sets directly can still be set on the window | The design note asked for this class before the search. Rewriting the older tests at the same time would have mixed a move with changes of tests | A few pass-through names in the window |
| 21 | The search came in two commits: first the add box gave its field and list to a shared class with its tests unchanged, then the search was built on it | A refactoring that passes the old tests unchanged can be trusted by itself | None |
| 16 | Two small faults of the picture script, found in the review of its step, were put right in the next step, which used the script again | It saved a round for two lines | They were open for one step |
| 21 | The test of speed (200 elements, each letter typed) takes the best of five and measures without Python's garbage collector | The rule from stage 4: a comparison of two measured times is not to depend on when the collector runs | A letter takes 3 to 5 ms there; the limit is 50 |

## After the review of the whole branch

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 25 | The review of the whole branch found nothing critical and one important point: decision 20 was decided but not yet in the program. One round of fixes took that, every point marked "must" or "should", three new small ones (the keyboard after a find, the version written in three places, the recent entry without a name), and one line of documentation. Four points marked "can stay" stayed, each with the reviewer's reason | All were a few lines each and make the branch true to its own rules | They are listed in the design for the next plan |
| 26 | A second reviewer checked the fixes: all ten done, nothing broken. Three remarks stay as they are: README and guide say the page offers "the copy that it kept", where "that HydroSim kept" would be clearer; one older sentence of the README still says *Restore* "brings the unsaved changes back", though the copy can be 5 minutes old; and `pyproject.toml` has the version by hand beside the one of the program | None misleads about what happens: the page itself says what was kept and from when. Each needs a test changed with it, which would be a further round | The wording stays slightly loose until the next stage; a new version number has to be written in two places |

## What the last checks showed

**In the real window**, at 125 % as on your screen, on a hidden desktop, with a home folder of its own:

- **Start page.** The keyboard starts on *Restore* when a copy was kept, else on *New model*. Tab goes through the rows of the page, the bottom line and the tabs, and never to the canvas or the panel under the page. Delete, F5 and Ctrl+V do nothing there. The real question before a delete: Escape keeps the copy; *Delete* removes it, and the page then offers the next copy. A recent file, *Restore* and an example each open their model, and the canvas has the keyboard afterwards. A model restored from a copy is marked as unsaved.
- **Search.** Ctrl+K and Ctrl+F open the box, 480 px wide, in the middle, 6 px below the tabs. "soil" and Enter select `SoilMoisture` and put its card in the middle of the canvas, to one pixel. Text that fits nothing says "Nothing matches". Escape gives the keyboard back to where it was. Ctrl+K while the list of names of a formula is open closes that list and opens the search, changes no formula, and Escape gives the formula its keyboard back. Ctrl+K in the add box closes it and adds nothing. *Tidy up* by the search is one step of Undo. During a run of the 100-run example *Run* says "A run is going on"; when the run ends with the box open, the row comes on by itself. Over the start page, "check" and Enter make the page go with the list of problems open, and "reservoir" and Enter add one.
- **Panel**, 260 px wide: after an element that a formula uses is deleted, the sentence and its advice stand above *Name*; a click into the formula keeps the whole box in sight; Undo takes the sentence away and Redo brings it back.
- **After the fix of decision 27** every note of the search is whole. A further look at 184 other texts that are shortened to their width (the links of the panel for every element of the four examples, the bottom line, the rows of the start page at two sizes of the window) found none cut where it had room; the only cut ones were folders on the start page that are longer than their column, which is meant.
- The six pictures of the guide, taken again by the script on the last version, are the same files as the committed ones, byte for byte.

**Tests:** All 8,547 pass on the last version of the program (`1892b3a`) on Python 3.11, 3.12, 3.13 and 3.14, each in about nine minutes, run one after the other on a copy with a home folder of its own. This document and the update of the design came after those runs; no test reads them. The only noise is the known message "FigureCanvasQTAgg has been deleted" from the tests of the statistics view, which fails nothing.

**Not tried:** a built package (that the four examples are in it was judged from `pyproject.toml`; nothing to build one with is installed here); macOS and Linux; a screen at 150 %; a screen reader (the descriptions it would read were tested as text); and a real hand on the mouse: all clicks and keys were sent by a script.
