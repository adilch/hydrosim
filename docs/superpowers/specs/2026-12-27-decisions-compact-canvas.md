# Decisions taken while the compact canvas was built (stage 3)

The design is `2026-12-24-interface-refresh-design.md`, section 3. These are the decisions that it left open or that came up on the way, all taken without asking. Each has what it costs to change it. The numbers are those of the working notes.

## What you see on a card

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 16 | A card is as wide as its name and its second line need (120 to 180 px). If the line does not fit at 180, a store drops its bar first, then the line is shortened at a space and never within a number. **This changes a line of the design**, which said "by name" | A cut number reads as another value | Cards with a short name and a long value are 20 to 60 px wider |
| 5 | An Expression without units shows its formula as its second line, and a new one without a formula shows its kind | "-" says nothing | One line |
| 15 | The small bar of a store shows the start between the lowest and the highest storage. Without a highest it stays empty | The design says only "small bar" | A few lines |
| 11 | A chart with results keeps its green dot, on its second line | It tells that a double click opens the results | One dot |
| 36, 39 | What is wrong shows at the top right corner of the card: a red circle for an error, an amber triangle for a warning, with no sign inside | A shape as well as a colour, for people who see red and amber alike; the same shapes as in the list of problems | The paint of one small thing and one picture of the guide |
| 37 | The tooltip of a card ends with the texts of its problems, without the advice | Short. The list has the advice | One line |
| 10 | Below 70 % the grid shows every second dot | With all dots drawn, a canvas that is zoomed out reads as grey | One number |

## Links

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 6 | A drop on a formula that does not use the element yet offers one choice for each output of a store (the storage, the overflow, the deficit) | A store has three | A menu where the design puts the name in at once |
| 7, 14 | The dots are no longer coloured green and red during the drag of a link. Why no link is possible is told in a sentence at the pointer, which goes after 4 seconds, at the next press or when the model changes | A drop goes on the card, not on a dot, and the reason says more than a colour | Less guidance during the drag |
| 18 | Links are "between the same two elements" only with the same source and the same target. They lie 6 px apart at the dots. A link of the selection is never faded | The design gives no numbers | A few numbers |
| 19, 20 | Links of a group lie side by side along their whole length, at least 4 px apart where the two dots are at least 80 px apart sideways. Nearer than that they never cross | "Side by side" is there so that links can be told apart, and a plain shift lost that on a slope in two examples | The shape of the curves in a group |
| 10, 21 | A click within 4 px of a link selects it. Where several lie under the pointer, the nearest takes the click, the tooltip and the highlight | Else one of several links side by side cannot be deleted | One number |
| 24 | A selection box takes cards only, never links | A link that only passes through the box would be deleted with the selection | A few lines |

## Adding and moving

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 9, 23 | The add box lists the 20 kinds, narrowed by what is typed. It is a small part of the window over the canvas, not a pop-up window. The element's own name is typed later, in the panel of stage 4 | "Type its name or kind" was read as the name of the kind | One more field |
| 22 | The add box orders what matches: kinds that begin with the typed text, kinds that contain it, groups, descriptions. **This changes a test of the plan** ("res" leaves only Reservoir), which could not hold | Typing the beginning of a name and pressing Enter must give that element | The order of a list |
| 25 | The add box is as high as its rows, says when nothing matches, and closes when the wheel is turned outside it | It stood half empty over the bottom line, and a zoom under it put the new card elsewhere | A few lines |
| 8 | Every dragged card lands on the grid by itself, also in a group | Simple, and every card ends on the grid | In a group that was off the grid, places change by up to 10 px against each other |

## Copy and paste

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 3 | The copy is kept by the window, not on the clipboard of Windows | A test must never change the clipboard of the person who runs it | No paste from one HydroSim window into another |
| 27 | A copy keeps the name of its original where that name is free, and counts on only otherwise. **This changes a line of the plan** (every copy is `_2` or higher) | Elements can be taken into another model, and `Tank_2` without a `Tank` has to be renamed by hand | One function and its tests |
| 28 | After a paste the view moves so that the copies are seen beside the list of problems, also at 1024 px | The smallest window that the design names | A few lines |

## Tidy up

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 29 | The columns are centred on one middle line. In a column, elements stand in the order of the middle height of what feeds them | Many inputs into few stores give shorter and flatter links | One line of the placing |
| 30, 32 | A link that skips columns gets a lane, a free place as high as a card in every column it passes. It is a help, not a promise: links still pass behind 2 cards in the Hawkesbury model and behind 5 in the water supply example | A link that comes out from behind a card reads as that card's link. Leading links around cards is not part of this stage | Columns are 40 px higher for each lane |
| 31 | In a loop, the link that does not count for the columns is the one that goes back to where the loop was entered | It gives the same answer every time | One function |
| 4 | A file with all elements in one place is tidied when it is opened, without an undo step and without counting as changed | Nothing of the user's is in such a layout | Closing without saving leaves the file as it was, and it is tidied again next time |

## Marks and the list of problems

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 2, 34 | The marks come from exactly the list that the bottom line counts. A note gives no mark | One source, so the number and the marks cannot disagree | One function |
| 2, 35, 38 | A click on a line of the last run shows its element. The element is the first name in single quotes in the line; the longest name that fits counts, and a name that two elements have gives none | The engine was not to be changed, and every line of a run names its element first | A line that quotes another element first leads to that one |

## Speed

| | Decision | Why | If it is wrong |
|---|---|---|---|
| 26, 33 | Drawing many cards was made faster in a step of its own after the marks: a card keeps its texts and shapes until what they depend on changes. Qt's own way of keeping a finished picture was tried and dropped | The slow selection box with 200 cards came from the cost of drawing a card. Qt's way changed pixels in every comparison | One more review. A change that forgets to renew what is kept would show an old text, which a test of its own watches |

## Order of work

1: stage 3 began without a new round of approval, on "go ahead" for the stages of the approved design. 12: the plan was corrected before the first step (the tooltip of a link, the place of the green dot, six columns for the Hawkesbury model). 13: the last line of a commit names the model that wrote it. 17, 21, 28: small points from the reviews were repaired at once where the same lines were open anyway. 40: after the review of the whole branch, one round of fixes took its three findings that mattered and the small ones worth it: every card can be brought into view however large the model is, the chosen row of the list of problems stays with its problem, and a copy of a formula reads what its original reads or the user is told. 41, 42: two small points of the check of those fixes were left as they are. What was left stands in the design under "Found while stage 3 was built".
