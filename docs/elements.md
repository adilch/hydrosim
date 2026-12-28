# Guide to the elements

A HydroSim model is made of elements and of links between them. This guide says for each element what it is for, what goes in, what comes out and by which rule. Each one has a small example that you can follow with a pencil.

The guide is written for people who know water. You need no programming. If you know GoldSim, each section names the element that does the same there.

- [The window](#the-window): start page, tabs, search, bottom line, list of problems
- [Building a model](#building-a-model): cards, adding, linking, selecting, copying, tidying up
- [The details panel](#the-details-panel): setting values, tables, links of an element
- [The basics](#the-basics): time steps, levels, times, units, links, loops
- [Inputs](#inputs): [Constant](#constant), [Time Series](#time-series), [Lookup Table](#lookup-table), [Schedule](#schedule), [Random Value](#random-value), [Rain Generator](#rain-generator)
- [Stores](#stores): [Water Store](#water-store), [Reservoir](#reservoir), [Running Total](#running-total), [Pool](#pool)
- [Flows](#flows): [Lag](#lag), [Sum](#sum), [Splitter](#splitter), [Allocator](#allocator), [Routing](#routing)
- [Formulas and logic](#formulas-and-logic): [Expression](#expression), [Selector](#selector), [Switch](#switch), [Peak](#peak)
- [Results](#results): [Time History](#time-history)
- [Words that can be used in formulas](#words-that-can-be-used-in-formulas)
- [Many runs](#many-runs)
- [What GoldSim has and HydroSim does not](#what-goldsim-has-and-hydrosim-does-not)
- [A walk through "Water supply system"](#a-walk-through-water-supply-system)

## The window

The model lies on the canvas: a card for each element and a line for each link. The buttons above it stand on five tabs.

| Tab | What you find there |
|---|---|
| **Home** | New, open and save, the examples, undo, redo, delete, copy and paste, find |
| **Build** | The elements, and *Tidy up* |
| **Run** | The settings of a run, check, run and stop |
| **Results** | The charts, and their values as CSV files |
| **View** | Zoom, the details panel and the log |

*Find*, *Save*, *Undo*, *Redo* and the green *Run* stay at the top right on every tab. Rest the mouse on a button to read what it does or, if it is grey, why it is off.

How to put elements on the canvas and link them is in [Building a model](#building-a-model). How to set their values is in [The details panel](#the-details-panel).

**The start page** comes first when you start HydroSim. It lies over the canvas and the details panel, and offers what you can begin with:

- *New model* starts with an empty model, and *Open a model* asks for a file. They do the same as **Home > New** and **Home > Open**.
- *Recent* lists up to five models that you had open last, the newest at the top. Below each name stands its folder. Rest the mouse on it to read the whole path.
- *Examples* are the models that come with HydroSim. Each opens as a new model.

HydroSim keeps a copy of unsaved changes every 5 minutes. If it ended before you could save them, the top of the page offers the copy that it kept of your changes, which can be up to 5 minutes old. *Restore* opens it, and you save it under a name of your own. *Delete* asks first, and then removes the copy for good. If you do neither, the copy is offered again at the next start. If several copies were kept, the page offers the newest, and after *Delete* the next one.

![The start page with two recent models and unsaved changes](guide_start.png)

The page goes as soon as there is a model to work on, or when you open the list of problems. You can also begin at once with an element of the **Build** tab. To see the examples and the recent models later, use **Home > Examples** and **Home > Recent**.

**The search** opens with Ctrl+K or Ctrl+F, or with **Home > Find**. It finds an element by its name, or a command by its word. A box comes up below the tabs. Type a part of a name or a word, and the list below it shows what has it:

- The elements of the model, each with its kind. Choose one to select it and bring it to the middle of the canvas.
- The commands, each with its tab. A command is also found by what its tooltip says: "timestep" finds *Settings*. One that is off is grey, with the reason beside it, and cannot be chosen.
- The kinds of elements: "res" finds *Add Reservoir*, which adds one as a click in the **Build** tab does.
- The examples, and the recent models by the names of their files.

Enter chooses the marked row, and the arrow keys go to another one. A click on a row chooses it too. Escape or a click beside the box closes it.

**The bottom line** says how things stand: the name of the model, the number of problems, how far a run is or how it ended, the timestep, and the zoom. If you change something after a run that the results depend on, it says *Results out of date*, and *Run* stands beside it.

**The list of problems** opens with a click on their number, or with **Run > Check**. It opens by itself if a run fails or cannot begin. HydroSim looks through the model after every change, so the number is always that of the model as it is now. There are three kinds:

- An **error** has to be put right before the model can run.
- A **warning** does not stop a run, but look at it before you trust the results.
- A **note** is not counted. An element without a description gets one.

Under *In the last run* stands what went wrong during the run, such as a division by 0. That is counted too, as long as the results are not out of date. A store that overflowed stands there as a note, because that is no mistake.

A click on an error, a warning or a note shows the element that it is about on the canvas. A few are about no element, such as "No output is linked to a Time History". A line under *In the last run* shows the element that it names first.

The card of an element with an error has a red mark at its upper right corner, and one with a warning an amber mark. What went wrong in the last run gives a mark too, as long as it is counted. A note gives none. Rest the mouse on the card to read what is wrong.

The list stays open while you work. Its cross or a second click on the number closes it, and so does Escape after a click in the list.

![A model with an error, a warning and a note in the list of problems](guide_problems.png)

Here a letter is missing in the formula of `Runoff`: it says `Cachment`. That is the error, and the card of `Runoff` has a red mark. It is also why `Catchment` has no link, which is the note. The warning is another mistake: the runoff is in m3/day, and the dam counts in ML. So the card of `Dam` has an amber mark. `Runoff` is selected, so you can correct its formula in the details panel at the right.

The **log** keeps a record of each run: when it began, what it warned about and how it ended. It is closed until you open it with **View > Log**, or switch on **Run > Debug**, which writes the values of all elements to it at intervals during a run.

## Building a model

**A card** shows the icon of the element, its name and one more line. The line says what the element is set to, such as the value of a Constant, the number of rows of a Time Series or the units of an Expression. An Expression without units has its formula there. An element without such a setting has its kind there, such as *Sum*, and so has a new Expression. For a Water Store and a Reservoir it is what is in them at the start, and a small bar shows where that lies between the lower and the upper limit. Without an upper limit the bar stays empty, whatever is in the store at the start. A chart that has results gets a green dot.

If there is no room for all of a name or a line, it ends with "…". Rest the mouse on the card to read the whole name, the kind of the element, its description, its formulas, its inputs and outputs with their units, and what is wrong with it.

A double click on a card shows the element in the details panel, with its name ready to type over. If the panel is hidden, it is shown again. For a [Time Series](#time-series) it opens the table, and for a [Time History](#time-history) with results the chart.

**Add an element** in one of three ways:

- Click it in the **Build** tab. It takes a free place near the middle of the view.
- Drag it from the **Build** tab to the place where you want it.
- Double-click an empty place on the canvas. A small box opens there with a list of all elements. Type a part of a name, such as "res" for a Reservoir, and press Enter to add the first one in the list, or click another. The list also finds words such as "flow" or "csv", from the group and the description of an element. Escape closes the box.

If the window is too narrow for all buttons, as it is at first, a group such as *Formulas and logic* becomes one button with a menu. An element in a menu can only be clicked.

The new element is selected. It has a name such as `Reservoir_1`. The name is ready to type over in the details panel, with the numbers of the element below it. If the panel is hidden, press F4 to show it.

**Link two elements.** A card has one dot on the left for all its inputs and one on the right for all its outputs. An element without inputs, such as a Constant, has none on the left, and a chart has none on the right. Drag from the right dot of one card and let go anywhere on another:

- If only one link is possible, it is made.
- If several are, a menu lists them, such as *overflow → inflow*. Choose one, or press Escape to make none. An input that has its link already is not in the menu.
- On a [Time History](#time-history), the link becomes the next line of the chart, up to 8.
- On an [Expression](#expression) that does not use the element yet, the name goes into its formula. An empty formula is the name then, and the link is there at once. Otherwise the Expression is selected and the name is put into the box *Formula* of the details panel at the right, where the cursor was last, or else at the end. Complete the formula and press Enter, and the link is there. If the element has several outputs, a menu asks first which one you mean. In a [Selector](#selector), type the name yourself.
- If nothing fits, a short message at the pointer says why.

What can be linked to what is in [Links and names in formulas](#links-and-names-in-formulas).

Several links between the same two elements run side by side. Rest the mouse on a link to read which output and which input it joins. As long as a card is selected, its links stand out and the others are faded.

**Select and move.** Click a card, or click on a link or close beside it. A drag over the empty canvas draws a box, which selects all cards that it touches, but no links. With Ctrl held, a click or a box adds to what is selected. Drag a card to move it, and all selected ones move with it. Cards keep to a grid. Hold Alt to put them anywhere.

To move the view, hold the middle button, or the space bar and the left button, and move the mouse. The mouse wheel zooms. A model that you open is fitted to the window, at 100 % at most. One that is too large for the smallest zoom, 40 %, is shown from its middle: move the view to see the rest.

**Delete** what is selected with Del. The links of a deleted element go with it.

**Copy and paste.** Ctrl+C or **Home > Copy** keeps a copy of the selected elements and of the links between them. Ctrl+V or **Home > Paste** adds them a little to the right of the originals and below them, and selects them.

- A copy keeps its name if that is free. Otherwise it gets a number: the copy of `Dam` is `Dam_2`, and the next one `Dam_3`.
- A copied formula uses the copies of the elements that were copied with it. For all others it uses the originals.
- Other links to elements that were not copied are left out, such as the one to the `inflow` of a store that is copied alone.
- You can open another model in the same window and paste there. A formula then uses the elements that have the names in it. Pasting into another program is not possible.

**Tidy up.** **Build > Tidy up** puts all elements into columns, so that the links lead from left to right: sources on the left, charts in the last column, and elements without links at the bottom of the first. In a [loop](#loops), at least one link still leads back to the left. Some links can still pass behind a card. After that, the model is fitted to the window as when you open it. A file in which all elements lie at the same place is tidied when you open it.

**Undo.** Ctrl+Z takes back the last change of the model, then the one before it. This holds for deleted elements, for changed settings and for *Tidy up* too.

## The details panel

The panel at the right of the canvas shows what is selected, and you change it there. Click a card, and the panel shows the element: its name, its description and its settings, and below them its links.

![The model "Hawkesbury water balance" with the Water Store "SoilMoisture" selected](guide_details.png)

If nothing is selected, the panel shows the model: its name, its description, the run period and the time step. *Settings* opens the same window as **Run > Settings**. If you select several cards, or a link, the panel says how many, with the buttons *Copy* and *Delete*.

Below the name of the element stands what is wrong with it, with the signs of an error and a warning as in the list of problems, and below the name of the model what is wrong with no single element. An element without any link has its faults there too, as warnings, because it is left out of a run.

**View > Details** or F4 hides the panel and shows it again. Drag its left edge to make it wider or narrower.

**Set a value.** Click in a box and type. Press Enter or leave the box, and the model has the value. A click on the canvas or on another card leaves the box too. There is no *OK* for this. A choice from a list counts at once, and so does a tick. Some limits can be left out: tick *No limit* beside the box. To set a limit again, take the tick away and type the number.

Each change is one step for Ctrl+Z.

**A value that is not allowed** is marked **red**, and the reason stands below it. The model keeps the value that it had. Correct the value, or press Escape. If you select another element, the red value is dropped.

**Escape** in a box puts back the value that the model has, and the keyboard goes back to the canvas. It does not stop a run then. If a list is open at the box, Escape closes only the list.

**Tables** open in a window of their own. The panel says how many rows a table has, and *Edit table* opens it. For a Time Series, a double click on the card does the same.

- *Add row*, *Remove row* and *Clear all* change the rows. *Import CSV* takes them from a file, as at [Time Series](#time-series). It is there if all columns are numbers. The table *Months* of a Rain Generator always has its 12 rows and none of these buttons.
- Enter goes to the cell below, and Tab to the next cell.
- Press *OK*, or Ctrl+Enter from anywhere in the window, and the model has the whole table. That is one step for Ctrl+Z. As long as something in the table is not allowed, *OK* is off and the reason stands in the window in red.
- *Cancel* or Escape closes the window and leaves the table as it was. While you type in a cell, Escape only takes back what you typed there.

**The formula of an Expression** has a box that helps with the names and can be opened in a larger window. See [Expression](#expression). In a [Selector](#selector), a list offers the names while you type.

**Links.** *Coming in* lists the links that lead to the element, and *Going out* those that lead away from it. On the left stands the input or output of this element, on the right the other element. Click the name of the other element to select it and show it on the canvas. The button beside it removes the link. A formula keeps its text then, so correct it too if it used the link.

## The basics

### How a time step works

A run goes from the start time to the end time in steps of the same length. You set all three in **Run > Settings**. Steps are never made shorter during a run, also not at the moment when a store runs empty.

In each step HydroSim does this:

1. It notes what is in each store at the start of the step.
2. It works out every element once. An element comes after the ones that feed it. You do not have to arrange anything for this: the order follows from the links, not from the place on the canvas.
3. Every flow holds for the whole step. A flow of 5 ML/day in a step of a quarter of a day is 1.25 ML.
4. Each store gets what flowed in and loses what flowed out.

In a chart or a table, the value beside a time belongs to the step that begins then. For a flow it is the flow during that step. For a store it is what is in it **after** that step.

The length of the step matters. A long step hides a short storm, and a store can only run empty or spill at the end of a step. To see if a step is short enough, run the model again with half of it and compare.

If the run is no whole number of steps, HydroSim takes the nearest whole number. The settings window then says up to which day the run goes.

### A level is read as it was at the start of the step

What is in a store is a *level*. Levels are `storage` of a Water Store and a Pool, `volume`, `level` and `area` of a Reservoir, `total` of a Running Total, and `in_transit` of a Routing. All other outputs are flows or plain values, and they reach the next element in the same step.

An element that reads a level always gets it as it was at the **start** of the step. So a Switch, a Peak or a formula follows a store one step later than the store's own line in a chart.

This is no fault. It is what lets a pump watch the tank that it fills: the pump looks at the tank, then runs for the whole step, and then the tank has changed.

Here a tank starts with 10 ML, and 3 ML/day are taken from it. A pump gives 5 ML/day. It starts when the tank is down to 4 ML and stops when the tank has passed 9 ML.

| Day | Tank in the chart | Pump |
|---|---|---|
| 0 | 7 | 0 |
| 1 | 4 | 0 |
| 2 | 6 | 1 |
| 3 | 8 | 1 |
| 4 | 10 | 1 |
| 5 | 7 | 0 |

The tank is down to 4 ML at the end of day 1. The pump sees that at the start of day 2.

### Times and dates

All times are in days. An hour is 1/24 of a day, and a minute is 1/1440.

- With **Elapsed Days**, a run has no dates. Where an element needs a month, day 0 is 1 January of a year with 365 days.
- With **Calendar**, day 0 is the start date. Leap years are counted.

Most parts of a day cannot be typed exactly. HydroSim knows what is meant: 0.0417 is taken as 1 hour and 0.3333 as 8 hours. This holds for the timestep, the start and the end, and for the days in Schedule, Lag and Routing. It also holds for the times in a table that is read step by step: a [Time Series](#time-series) with *Step*, and a [Lookup Table](#lookup-table) that is read with *Days since the start* and *Previous value*. It does not hold in formulas.

- **Four decimals are enough** for hours and half hours on every day, such as 0.7083 or 365.0417. They are also enough for 1/2, 1/3 and so on up to 1/24 of the first day: 0.1429 is taken as 1/7, but 0.7143 not as 5/7.
- **All other times need six decimals**, such as quarter hours and minutes. A time with six decimals stays as it is typed.
- **Type the start of a run in the same way**, with 0.010417 for 0:15. With 0.0104 all steps begin a little too early, and a row can come one step late, also with six decimals. Rows that are whole days after the start are right all the same, if they are typed like it: 0.0104, 1.0104, 2.0104.

A quarter hour with four decimals can be a little too late. Then the step that begins there still gets the row before it, and no message says so. Here the value of each row is the number of its quarter hour:

| Time | Four decimals | Value in this step | Six decimals | Value in this step |
|---|---|---|---|---|
| 0:00 | 0 | 0 | 0 | 0 |
| 0:15 | 0.0104 | 1 | 0.010417 | 1 |
| 0:30 | 0.0208 | 2 | 0.020833 | 2 |
| 0:45 | 0.0313 | 2 | 0.03125 | 3 |
| 1:00 | 0.0417 | 4 | 0.041667 | 4 |
| 1:15 | 0.0521 | 4 | 0.052083 | 5 |
| 1:30 | 0.0625 | 6 | 0.0625 | 6 |

If two rows of a table stand for the same time, the later one holds.

**Times in a formula.** There, `t` is the exact time, and a number is what you type:

- `t >= 0.3333` is right for 8 hours, because 8 hours are 0.33333… day.
- `t >= 0.6667` begins one step late for 16 hours, because 16 hours are 0.66666… day. Write `t >= 0.6666` or `t >= 16/24`.

### Units are labels

HydroSim does not convert units. It shows what you type and calculates with the bare numbers.

- Flows have to be **per day** wherever they go into a store, because the volume of a step is flow × days. A flow in m3/s into a store in m3 gives a wrong volume. Multiply it by 86,400 first: 1 m3/s is 86,400 m3/day or 86.4 ML/day.
- 1 mm of rain on 1 km2 is 1 ML, or 1,000 m3.
- If a link joins two different units, there is a warning in the [list of problems](#the-window): "Units do not match". The model still runs, and nothing is converted. Check the numbers and the labels. The warning compares the text only, so "ML/d" and "ML/day" are different for it.
- "-" means no units. A link from or to it is never warned about, also if the numbers do not fit.

No warning is therefore no proof that the units are right.

In the tables of this guide, *Units* stands for the units that you type for the element, and *Units per day* for a rate of them. *Any* means that the input takes a value in whatever units it has.

### Links and names in formulas

A link leads from an output of one element to an input of another. How to draw one is in [Building a model](#building-a-model). An output can have many links. An input takes one. To bring several flows together, use a [Sum](#sum) or a [Pool](#pool).

An input has to be linked, unless its table says that it may stay open. An element with no links at all is left out of the run. A note in the [list of problems](#the-window) says so, and what else in it needs attention. It never stops a run.

In a formula, type the name of an element. The link is then made by itself.

- `Rain` is the main output of the element Rain. That is the first one in its table below, such as `storage` for a Pool.
- `Dam.overflow` is another output of the element Dam.
- `RAIN` and `rain` are the same name.
- A name has only letters, digits and underscores, and does not begin with a digit: `Town_need`, not `Town need`.
- If you rename an element, the formulas that use it follow.

### Loops

Sometimes A needs B and B needs A in the same step. Neither can be worked out first, so HydroSim refuses such a loop.

- A loop through a **level** is no problem, because the level is known at the start of the step. The pump and the tank above are one.
- Put a [Lag](#lag) between two formulas to break any other loop. One of them then gets the value of an earlier step.
- If a **flow** of a store, such as `overflow`, comes back to that store through other elements, it arrives one step late. A warning in the list of problems says so.

## Inputs

### Constant

One number that stays the same for the whole run, such as the area of a catchment or a fixed demand.

In GoldSim: Data.

| | Name | Units | What it is |
|---|---|---|---|
| out | `value` | Units | the number |

**Rule.** The output is always the *Value* that you typed. *Units* is its label.

**Example.** A spring that always gives the same.

| Setting | Value |
|---|---|
| Value | 1.5 |
| Units | ML/day |

| Day | `value` |
|---|---|
| 0 | 1.5 |
| 1 | 1.5 |

### Time Series

Numbers that change with time and that you have: a rain gauge, a river gauge, a measured demand. *Edit table* opens a window to type them in, or to bring them in with *Import CSV*.

In GoldSim: Time Series.

| | Name | Units | What it is |
|---|---|---|---|
| out | `value` | Units | the number that holds at the start of the step |

**Rule.** The table has a time in days and a value in each row. The times must go up from row to row. *Interpolation* says what holds between two rows: with *Step* the last value holds until the next row, with *Linear* a straight line joins the rows. Before the first row the first value holds, and after the last row the last value. A warning in the list of problems says if the data end too early for the run. With *Linear*, the rows have to reach the start of the last step. With *Step*, the last row holds as long as the longest distance between the last five rows: daily data are complete with the row of the last day, and monthly data with the row of the last month.

**What to know.** With *Step*, four decimals are enough for whole and half hours. Give all other parts of a day with six, or some values come [one step late](#times-and-dates). The table of *Data* is read once, at the start of each step. If your steps are longer than the distance between the rows, the rows in between are not used, and nothing is added up. *Units* is a label.

**A CSV file.** *Import CSV* takes the rows from a file, in place of those in the table. The file has the columns of the table in the same order, here the time and the value:

```
Time (days),Value
0,4
2,10.5
```

- A comma stands between two columns, and decimals have a point.
- One line of headings can stand above the numbers. More than one, or a title, cannot.
- A time is a number of days, with 0 for the start date. Dates are not read.
- A row in which a number is missing or cannot be read is left out, and HydroSim says how many there were.
- An Excel file has to be saved as a CSV file first. If Excel then writes semicolons and decimal commas, replace them, first the commas with points and then the semicolons with commas.

**Example.** *Step*, for daily totals.

| Setting | Value |
|---|---|
| Interpolation | Step |

| Time [days] | Value |
|---|---|
| 0 | 4 |
| 2 | 10 |
| 3 | 0 |

| Day | `value` |
|---|---|
| 0 | 4 |
| 1 | 4 |
| 2 | 10 |
| 3 | 0 |
| 4 | 0 |

**Example.** The same table with *Linear*. On day 1, halfway from 4 to 10, it gives 7.

| Setting | Value |
|---|---|
| Interpolation | Linear |

| Time [days] | Value |
|---|---|
| 0 | 4 |
| 2 | 10 |
| 3 | 0 |

| Day | `value` |
|---|---|
| 0 | 4 |
| 1 | 7 |
| 2 | 10 |
| 3 | 0 |
| 4 | 0 |

### Lookup Table

A curve or a pattern: the rating curve of a weir, the curve of a pump, the demand of each month.

In GoldSim: Lookup Table. There it can have two or three inputs. Here it has one.

| | Name | Units | What it is |
|---|---|---|---|
| in | `input` | any | where the table is read. It is only there with *A linked value* |
| out | `value` | Units | what the table gives there |

**Rule.** *Read with* says where the table is read:

- *A linked value*: at the value of the input.
- *The month (1 to 12)* or *The day of the year (1 to 366)*: at the date on which the step begins.
- *Days since the start*: at the time of the step. Day 0 is the start date, or time 0.

Each row of the *Points* has *Read at* and *Value*. *Between the points* there is a *Straight line*, or the *Previous value* holds. With a straight line you also choose what is *Outside the points*: *Hold the end value* or *Continue the line*. With the previous value, the end values hold. *Import CSV* takes the points from a CSV file, as at [Time Series](#time-series).

**What to know.** With *Days since the start* and *Previous value*, four decimals are enough for whole and half hours. Give all other parts of a day with six, or some values come [one step late](#times-and-dates).

The year is not closed: there is no line from December to January. For a monthly pattern, give all twelve months and choose *Previous value*. With a straight line, the value still changes only once a month, because the month is a whole number.

**Example.** A rating curve: flow over a weir by water level.

| Setting | Value |
|---|---|
| Read with | A linked value |
| Between the points | Straight line |
| Outside the points | Hold the end value |
| Units | ML/day |

| Read at | Value |
|---|---|
| 0 | 0 |
| 1 | 5 |
| 2 | 20 |

| Day | `input` | `value` |
|---|---|---|
| 0 | 0.5 | 2.5 |
| 1 | 1.5 | 12.5 |
| 2 | 3 | 20 |

With *Continue the line*, the last one goes on as steeply as between 1 and 2, and gives 35:

**Example.**

| Setting | Value |
|---|---|
| Read with | A linked value |
| Between the points | Straight line |
| Outside the points | Continue the line |

| Read at | Value |
|---|---|
| 0 | 0 |
| 1 | 5 |
| 2 | 20 |

| Day | `input` | `value` |
|---|---|---|
| 0 | 3 | 35 |

**Example.** A demand by month, in a run that begins two days before the new year. Only two of the twelve rows are shown.

| Setting | Value |
|---|---|
| Read with | The month (1 to 12) |
| Between the points | Previous value |
| Start Date | 2026-12-30 |

| Read at | Value |
|---|---|
| 1 | 12 |
| 12 | 11 |

| Day | `value` |
|---|---|
| 0 | 11 |
| 1 | 11 |
| 2 | 12 |

### Schedule

Something that happens at set times: a release from a dam every spring, a filter that is washed once a week, a pump that is out of order for ten days.

In GoldSim: Timed Event. A Discrete Change, such as 50 ML at once, is here a rate that lasts one step.

| | Name | Units | What it is |
|---|---|---|---|
| out | `value` | Units | the value in this step |
| out | `on` | - | 1 if any part of the step is covered, else 0 |
| out | `count` | - | how many times it has begun so far |

**Rule.** The *Value* holds from the *First day* on, for as many days as in *Lasts (days)*. If *Repeats* is ticked, it begins again *Every (days)*, counted from start to start. *How many times* sets an end to this. With *No limit* it goes on to the end of the run. At all other times the *Value at other times* holds.

If only a part of a step is covered, the step gets each of the two values for its part of the time. So the volume does not depend on the length of the step.

**What to know.** A Schedule counts days, not dates. "Every 1 April" is only right in years of the same length: 365 days later is one day off after a leap day. For a pattern that follows the calendar, take a [Lookup Table](#lookup-table).

**Example.** 10 ML/day for a day and a half, every four days, and 2 ML/day in between.

| Setting | Value |
|---|---|
| Value | 10 |
| Value at other times | 2 |
| First day | 1 |
| Lasts (days) | 1.5 |
| Repeats | Yes |
| Every (days) | 4 |
| How many times | No limit |

| Day | `value` | `on` | `count` |
|---|---|---|---|
| 0 | 2 | 0 | 0 |
| 1 | 10 | 1 | 1 |
| 2 | 6 | 1 | 1 |
| 3 | 2 | 0 | 1 |
| 4 | 2 | 0 | 1 |
| 5 | 10 | 1 | 2 |
| 6 | 6 | 1 | 2 |

Day 2 is covered for half of the day: 10 × 0.5 + 2 × 0.5 = 6.

### Random Value

A number that you do not know well, or that changes by chance: the permeability of a soil, the largest flood of a year, a pump that may fail. It only says something together with [many runs](#many-runs).

In GoldSim: Stochastic. For a Decision or a Random Choice, link it to a [Selector](#selector).

| | Name | Units | What it is |
|---|---|---|---|
| out | `value` | Units | the number that was drawn |

**Rule.** HydroSim draws a number between 0 and 1, where each is as likely as any other. It says how high the value is among all possible ones: with 0.9, nine of ten drawn values are lower. *Drawn* says how often this is done: *Once per run*, for something that you do not know, or *Every step*, for something that changes.

| Distribution | You give | Used for |
|---|---|---|
| Uniform | Low, High | only the limits are known |
| Triangular | Low, Most likely, High | an estimate |
| Normal | Mean, Standard deviation | errors of measurement, yearly rain |
| Log-normal | Mean, Standard deviation | soil values such as the permeability |
| Exponential | Mean | days between storms |
| Gamma | Mean, Standard deviation | rain on wet days |
| Gumbel | Mean, Standard deviation | the largest flood of a year |
| Pearson III | Mean, Standard deviation, Skew | floods, see [log-Pearson III](#floods-by-log-pearson-iii) |
| Yes or no | Chance of yes | a failure: 1 for yes, 0 for no |
| Table of values | Values, each with a Weight. *Import CSV* takes them from a CSV file, as at [Time Series](#time-series) | a few measured values |

If you choose *Table of values* in a new Random Value, the table *Values* is empty at first. Until it has a row, the model cannot run with this element: once the element is linked, the list of problems has an error for it, and its card a red mark. *Edit table* opens the table.

The mean and the standard deviation are those of the value itself, also for Log-normal, not those of its logarithm.

*Lowest allowed* and *Highest allowed* cut the distribution. Only what lies between them is drawn, and nothing piles up at the limits. With *No limit*, as at first, that side is not cut. The mean and the standard deviation are the ones before the cut.

**What to know.**

- Random Values know nothing of each other. A dry year does not go with a high demand, unless you make one from the other in a formula.
- With *Every step*, each step is drawn on its own. Yesterday has no effect on today. With shorter steps the ups and downs even out more, so the result depends on the length of the step.

**Example.** *Triangular*. The numbers between 0 and 1 are chosen here; in a run they come by chance.

| Setting | Value |
|---|---|
| Distribution | Triangular |
| Low | 0 |
| Most likely | 2 |
| High | 10 |

| Number from 0 to 1 | `value` |
|---|---|
| 0.05 | 1 |
| 0.2 | 2 |
| 0.5 | 3.68 |
| 0.9 | 7.17 |

A share of (2 − 0) / (10 − 0) = 0.2 lies below the most likely value. Above it, the value is 10 − √((1 − number) × 10 × 8).

**Example.** *Table of values*: 8 has twice the weight, so it is drawn in half of all cases.

| Setting | Value |
|---|---|
| Distribution | Table of values |

| Value | Weight |
|---|---|
| 5 | 1 |
| 8 | 2 |
| 12 | 1 |

| Number from 0 to 1 | `value` |
|---|---|
| 0.1 | 5 |
| 0.5 | 8 |
| 0.9 | 12 |

### Rain Generator

Made-up daily rain, when the record of a gauge is too short or when you want to see many possible years.

In GoldSim: the nearest is the History Generator, but its method is another one. The method here, a wet or a dry day and then an amount, is a usual one for daily rain.

| | Name | Units | What it is |
|---|---|---|---|
| out | `value` | Units | the rain in this step, as a rate per day. The units are mm/day unless you type others |

**Rule.** Each day takes two numbers between 0 and 1.

1. The first one says if the day is wet. It is wet if the number is below the *Chance of rain after a dry day* or the *Chance of rain after a wet day*, depending on the day before.
2. The second one says how much falls on a wet day. The *Mean rain on a wet day* is the mean, and *Shape* says how uneven the days are. With 0.75 most wet days have little rain and a few have a lot. With a high number all are close to the mean.

The table *Months* has these three numbers for each month. Get them by counting in the record of your gauge. For the chance after a dry day: of all dry days in July, after how many was the next day wet?

The first day has no day before. It is wet as often as days are in the long run: with chances of 0.2 and 0.6, that is 0.2 / (0.2 + 1 − 0.6) = 0.33.

Rain is made for whole days. A shorter step gets the rate of its day, and a longer one the mean of its days.

**What to know.**

- The rain counts from the first day of the run. With another start date, the same calendar day gets other rain. With a later end, the first years stay as they were.
- One day only knows the day before. Long dry spells and wet years come only by chance, and real ones are often longer and more extreme than that. Compare the yearly totals and the longest dry spells with your record before you size a dam with it.
- Each Rain Generator makes rain for one place, and two of them do not get wet together. For two catchments side by side, use one of them for both, with a factor for each in a formula.

**Example.** *Shape* 1, because then the amount is easy: mean × −ln(1 − number). All months have the chances 0.2 and 0.6 and a mean of 8 mm, as in a new Rain Generator.

| Setting | Value |
|---|---|
| Shape | 1 |

| Day | Number for wet or dry | Number for the amount | `value` |
|---|---|---|---|
| 0 | 0.5 | 0.5 | 0 |
| 1 | 0.1 | 0.5 | 5.5 |
| 2 | 0.5 | 0.9 | 18.4 |
| 3 | 0.7 | 0.5 | 0 |

The number 0.5 is too high for rain on day 0, but not on day 2, which comes after a wet day.

## Stores

### Water Store

A store with one flow in and one out: a tank, the water in the soil, groundwater. Limits are possible at both ends.

In GoldSim: Reservoir.

| | Name | Units | What it is |
|---|---|---|---|
| in | `inflow` | Units per day | what flows in. It may stay open and counts as 0 then |
| in | `outflow` | Units per day | what is asked for. It may stay open and counts as 0 then |
| out | `storage` | Units | what is in the store |
| out | `overflow` | Units per day | what does not fit in |
| out | `deficit` | Units per day | what was asked for and not there |

**Rule.** New storage = old storage + (`inflow` − `outflow`) × length of the step. The run begins with the *Initial storage*. What is above the *Upper bound* becomes `overflow`. With *No limit* there is no upper limit. What is missing down to the *Lower bound* becomes `deficit`.

**What to know.** The store cannot tell anybody downstream that it ran dry. If the same demand also feeds a town, the town still gets all of it, and water has come from nowhere. Take the `deficit` off, or use a [Pool](#pool), whose outputs are what was really delivered.

**Example.**

| Setting | Value |
|---|---|
| Initial storage | 100 |
| Lower bound | 20 |
| Upper bound | 120 |
| Units | ML |

| Day | `inflow` | `outflow` | `storage` | `overflow` | `deficit` |
|---|---|---|---|---|---|
| 0 | 30 | 0 | 120 | 10 | 0 |
| 1 | 0 | 70 | 50 | 0 | 0 |
| 2 | 5 | 45 | 20 | 0 | 10 |

### Reservoir

A Water Store for a dam that has a survey: it also gives the water level and the surface area, for a spillway curve or for evaporation.

In GoldSim: Reservoir, with Lookup Tables for the level and the area.

| | Name | Units | What it is |
|---|---|---|---|
| in | `inflow` | Flow units | what flows in. It may stay open and counts as 0 then |
| in | `outflow` | Flow units | what is asked for. It may stay open and counts as 0 then |
| out | `volume` | Volume units | what is in the reservoir |
| out | `overflow` | Flow units | what does not fit in |
| out | `deficit` | Flow units | what was asked for and not there |
| out | `level` | m | the water level. It is there if the table has two rows or more |
| out | `area` | m2 | the surface area. It is there if two rows or more have an area |

**Rule.** The volume goes as in a [Water Store](#water-store), with *Initial volume*, *Minimum volume* and *Maximum volume*. With *No limit* there is no maximum. The level is read from the table *Bathymetry*, which has elevations in m, volumes, and areas in m2, on a straight line between two rows. The area is then read at that level. Outside the table the end values hold. *Edit table* opens it in a window. There *Preview* draws its curves, and *Import CSV* takes it from a file, as at [Time Series](#time-series): the elevation, the volume and, if you have it, the area.

**What to know.** *Volume units* and *Flow units* are chosen from lists, but they are labels as well. HydroSim adds flow × days to the volume, whatever you choose. Only pairs such as m3 with m3/day or ML with ML/day are right. With m3/s, ML/s or cfs the volume is wrong.

The area comes in m2. For evaporation in mm/day and a dam in ML, the loss is area × mm / 1,000,000 ML/day.

**Example.**

| Setting | Value |
|---|---|
| Initial volume | 100 |
| Minimum volume | 10 |
| Maximum volume | 200 |
| Volume units | ML |
| Flow units | ML/day |

| Elevation | Volume | Area |
|---|---|---|
| 90 | 0 | 0 |
| 100 | 100 | 20000 |
| 105 | 200 | 30000 |

| Day | `inflow` | `outflow` | `volume` | `level` | `area` | `overflow` | `deficit` |
|---|---|---|---|---|---|---|---|
| 0 | 50 | 0 | 150 | 102.5 | 25,000 | 0 | 0 |
| 1 | 80 | 0 | 200 | 105 | 30,000 | 30 | 0 |
| 2 | 0 | 150 | 50 | 95 | 10,000 | 0 | 0 |

### Running Total

Adds up a rate over time: the rain since the start, the water pumped this year, the shortage of a whole run.

In GoldSim: Integrator.

| | Name | Units | What it is |
|---|---|---|---|
| in | `rate` | Units per day | what is added up |
| in | `reset` | any | above 0: begin again. It may stay open |
| out | `total` | Units | the sum so far |

**Rule.** New total = old total + `rate` × length of the step. It begins with the *Starting value*. In a step with a `reset` above 0 it goes back to the starting value first, and then adds the rate of this step.

**What to know.** *Units* are those of the total, not of the rate. There are no limits, and the total can go down if the rate is negative.

**Example.** A [Schedule](#schedule) can give the reset, here on day 3.

| Setting | Value |
|---|---|
| Starting value | 0 |
| Units | mm |

| Day | `rate` | `reset` | `total` |
|---|---|---|---|
| 0 | 5 | 0 | 5 |
| 1 | 0 | 0 | 5 |
| 2 | 10 | 0 | 15 |
| 3 | 4 | 1 | 4 |

### Pool

A dam or a tank with several inflows and several users, some of whom come first when there is not enough.

In GoldSim: Pool.

| | Name | Units | What it is |
|---|---|---|---|
| in | `inflow_1` to `inflow_20` | Units per day | what flows in. There is always a free one. They may stay open |
| in | `<Name>_demand` | Units per day | what this outlet asks for, such as `Town_demand`. If it stays open, the demand in the table counts |
| out | `storage` | Units | what is in the store |
| out | `<Name>` | Units per day | what this outlet gets, such as `Town` |
| out | `overflow` | Units per day | what does not fit in |
| out | `unmet` | Units per day | what all outlets together asked for and did not get |

**Rule.** Every row of the *Outlets* has a *Name*, a *Priority* and a *Demand*. In each step:

1. What can be used is all that is above the *Lower limit*, and the inflow of the step.
2. Priority 1 is served first, then 2, and so on. Users of the same priority share as in an [Allocator](#allocator): *Sharing* is *Equal amounts* or *In proportion to demand*.
3. What is then above the *Upper limit* flows over. With *No limit* nothing does.

The run begins with the *Initial storage*. What goes in is always what comes out or stays.

**What to know.** Evaporation and seepage have no input of their own. Link them as a negative inflow. The *Lower limit* holds for the users and not for losses, as a dam goes on drying up below its outlet. The users then wait until inflow has filled it up again.

**All losses belong in one formula that stops when the store is empty.** The Pool takes out all that you link, also from an empty store. Then the storage falls below 0, and later inflow pays that back first, so the shortages come out too high. For 4 ML/day of evaporation and 3 ML/day of seepage, do not link Constants of -4 and -3, but one Expression with this formula:

`-min(4 + 3, max(0, Dam / dt))`

- `Dam / dt` is the flow that empties the dam in one step.
- An Expression for each loss does not work. Each of them would take the last water once more, and the storage would fall below 0 all the same.
- The `max(0, …)` is for a store that something else has taken below 0. Without it, the loss would bring water in.

After a run in which a Pool was below 0, the list of problems says so:

> 'Dam' was below 0 in 12 of 365 steps, since losses took more than there was.

Here a dam holds 10 ML at the start, its lower limit is 0, and a town asks for 1 ML/day:

| Day | River | Storage with -4 and -3 | Town with -4 and -3 | Storage with the formula | Town with the formula |
|---|---|---|---|---|---|
| 0 | 0 | 2 | 1 | 2 | 1 |
| 1 | 0 | -5 | 0 | 0 | 0 |
| 2 | 0 | -12 | 0 | 0 | 0 |
| 3 | 15 | -4 | 0 | 14 | 1 |
| 4 | 15 | 3 | 1 | 21 | 1 |

On day 3 the river brings 15 ML. With -4 and -3 the town still gets nothing.

**Example.**

| Setting | Value |
|---|---|
| Initial storage | 60 |
| Lower limit | 10 |
| Upper limit | 100 |
| Sharing | Equal amounts |
| Units | ML |

| Name | Priority | Demand |
|---|---|---|
| Town | 1 | 20 |
| River | 2 | 10 |
| Farm | 2 | 30 |

| Day | `inflow_1` | `Town` | `River` | `Farm` | `unmet` | `overflow` | `storage` |
|---|---|---|---|---|---|---|---|
| 0 | 5 | 20 | 10 | 25 | 5 | 0 | 10 |
| 1 | 12 | 12 | 0 | 0 | 48 | 0 | 10 |
| 2 | 160 | 20 | 10 | 30 | 0 | 10 | 100 |

On day 0 there are 60 − 10 + 5 = 55 ML to use. The town takes 20. Of the 35 that are left, the river needs only 10, and the farm gets the other 25.

## Flows

### Lag

A value as it was some days ago: a rule that looks at yesterday's flow, a report that arrives a week late. It also breaks a [loop](#loops).

In GoldSim: Previous Value and Information Delay, and with fixed steps also Event Delay and Discrete Change Delay.

| | Name | Units | What it is |
|---|---|---|---|
| in | `input` | Units | the value to delay |
| out | `value` | Units | the value as it was before the delay |

**Rule.** *Delay (days)* is rounded to whole steps, and is at least one step. Until the delay has passed for the first time, the output is the *Starting value*.

**What to know.** A Lag does not look after water. What is on its way at the end of the run is lost, and the starting value comes from nowhere. To delay a flow of water, use [Routing](#routing).

**Example.**

| Setting | Value |
|---|---|
| Delay (days) | 2 |
| Starting value | 0 |

| Day | `input` | `value` |
|---|---|---|
| 0 | 5 | 0 |
| 1 | 8 | 0 |
| 2 | 3 | 5 |
| 3 | 0 | 8 |

### Sum

Adds up everything that is linked to it, such as all creeks that reach a dam.

In GoldSim: Sum.

| | Name | Units | What it is |
|---|---|---|---|
| in | `in_1` to `in_20` | Units | the values to add. There is always a free one |
| out | `total` | Units | all of them added up |

**Rule.** Plain addition. Free inputs count as nothing, and negative values are taken off. *Units* is a label: a Sum adds mm to ML without a complaint if the labels are missing.

**Example.** Two inflows and a loss.

| Setting | Value |
|---|---|
| Units | ML/day |

| Day | `in_1` | `in_2` | `in_3` | `total` |
|---|---|---|---|---|
| 0 | 5 | 3 | -2 | 6 |

### Splitter

Divides one flow: a weir that sends a part into a canal, the water of a town for houses and industry.

In GoldSim: Splitter.

| | Name | Units | What it is |
|---|---|---|---|
| in | `inflow` | Units | the flow to divide |
| out | `<Name>` | Units | what this outlet gets, such as `Canal` |
| out | `remainder` | Units | what the outlets do not get |

**Rule.** The *Outlets* have a *Name* and, depending on the *Method*, a *Share* or an *Amount*:

- *By share*: each outlet gets its part of the inflow. The shares are 0 or more and add up to 1 at most.
- *By amount*: from the top of the table, each outlet takes up to its amount from what is left.

**What to know.** Link the `remainder` to something, or at least look at it: water that nobody takes ends there. Shares and amounts are fixed numbers. If they change with time, use an [Allocator](#allocator) or a formula. If the inflow is negative, outlets by amount get 0 and the `remainder` is negative; by share it is divided as any other.

**Example.** *By share*.

| Setting | Value |
|---|---|
| Method | By share |
| Units | ML/day |

| Name | Share |
|---|---|
| Houses | 0.5 |
| Industry | 0.3 |

| Day | `inflow` | `Houses` | `Industry` | `remainder` |
|---|---|---|---|---|
| 0 | 100 | 50 | 30 | 20 |
| 1 | 10 | 5 | 3 | 2 |

**Example.** *By amount*.

| Setting | Value |
|---|---|
| Method | By amount |
| Units | ML/day |

| Name | Amount |
|---|---|
| Canal | 40 |
| Pond | 30 |

| Day | `inflow` | `Canal` | `Pond` | `remainder` |
|---|---|---|---|---|
| 0 | 100 | 40 | 30 | 30 |
| 1 | 50 | 40 | 10 | 0 |
| 2 | -5 | 0 | 0 | -5 |

### Allocator

Shares a flow among users when there is not enough for all: water rights on a river, a treatment plant with several customers. It stores nothing. For a store with users, take a [Pool](#pool).

In GoldSim: Allocator.

| | Name | Units | What it is |
|---|---|---|---|
| in | `supply` | Units | the flow to share |
| in | `<Name>_demand` | Units | what this user asks for, such as `Farm_demand`. If it stays open, the demand in the table counts |
| out | `<Name>` | Units | what this user gets, such as `Farm` |
| out | `unused` | Units | what nobody asked for |
| out | `unmet` | Units | what all users together asked for and did not get |

**Rule.** The *Demands* have a *Name*, a *Priority* and a *Demand* in each row. Priority 1 is served before 2. *Sharing* says what happens among users of the same priority if there is not enough:

- *Equal amounts*: all get the same, but nobody more than they asked for. What one does not need goes to the others.
- *In proportion to demand*: all get the same part of what they asked for.

A supply or a demand below 0 counts as 0. If the supply is, the water that is missing upstream is not taken from anybody. So the list of problems says after the run how often that was:

> 'Weir': the supply was below 0 in 12 of 365 steps, and was taken as 0 there.

To share only what is there, look at the formula or the element that gives the supply.

**Example.** *Equal amounts*.

| Setting | Value |
|---|---|
| Sharing | Equal amounts |

| Name | Priority | Demand |
|---|---|---|
| Town | 1 | 75 |
| Farm | 2 | 20 |
| Golf | 2 | 10 |
| Park | 2 | 5 |

| Day | `supply` | `Town` | `Farm` | `Golf` | `Park` | `unused` | `unmet` |
|---|---|---|---|---|---|---|---|
| 0 | 100 | 75 | 10 | 10 | 5 | 0 | 10 |
| 1 | 120 | 75 | 20 | 10 | 5 | 10 | 0 |

On day 0, 25 are left for three users. A third of it is 8.33. The park needs only 5, so farm and golf course share the other 20.

**Example.** The same with *In proportion to demand*: each of the three gets 25/35 of what it asks for.

| Setting | Value |
|---|---|
| Sharing | In proportion to demand |

| Name | Priority | Demand |
|---|---|---|
| Town | 1 | 75 |
| Farm | 2 | 20 |
| Golf | 2 | 10 |
| Park | 2 | 5 |

| Day | `supply` | `Town` | `Farm` | `Golf` | `Park` | `unused` | `unmet` |
|---|---|---|---|---|---|---|---|
| 0 | 100 | 75 | 14.29 | 7.14 | 3.57 | 0 | 10 |

### Routing

Water on its way downstream: it arrives later, and a flood gets flatter. No water is lost.

In GoldSim: Material Delay and Convolution.

| | Name | Units | What it is |
|---|---|---|---|
| in | `inflow` | Units per day | what flows into the reach |
| out | `outflow` | Units per day | what flows out at the lower end |
| out | `in_transit` | Units | the water that is still on its way |

**Rule.** The inflow of each step leaves in parts, in this step and in later ones. The *Method* says in which parts.

| Method | You give | What it does |
|---|---|---|
| Delay | Travel time (days) | all arrives after this time, and a wave keeps its shape |
| Reservoirs in series | Travel time (days), Number of reservoirs | the water runs through so many equal stores. More of them flatten a wave less |
| Muskingum | Travel time (days), Weight X | the usual method for a flood wave in a river. The travel time is K |
| Unit hydrograph | Shares | the parts as you measured them, one row for each step. They are scaled to add up to 1. *Import CSV* takes them from a CSV file, as at [Time Series](#time-series) |

If you choose *Unit hydrograph* in a new Routing, the table *Shares* is empty at first. Until it has a row, the model cannot run with this element: once the element is linked, the list of problems has an error for it, and its card a red mark. *Edit table* opens the table.

The travel time is the mean time that the water takes. *Starting flow* is a flow that has always run before the start, so that the reach is not empty.

**What to know.**

- The numbers do not change with the flow. A big flood travels as fast as a small one, and nothing leaves the banks.
- Muskingum needs a step between 2 × K × X and 2 × K × (1 − X). Otherwise the run does not begin, and the message says which steps are possible.
- The rows of a unit hydrograph are steps, not days. If you change the timestep, change the table.
- *Units* are those of the water in transit.

**Example.** *Delay* by a day and a half: half of the water arrives in the next step and half in the one after.

| Setting | Value |
|---|---|
| Method | Delay |
| Travel time (days) | 1.5 |
| Starting flow | 0 |

| Day | `inflow` | `outflow` | `in_transit` |
|---|---|---|---|
| 0 | 100 | 0 | 100 |
| 1 | 0 | 50 | 50 |
| 2 | 0 | 50 | 0 |

**Example.** *Reservoirs in series* with only one. It holds the water for 2 days on average. Of what is in it at the start of a day, a part of 1 − e^(−1/2) = 0.3935 leaves on that day. Of what flows in during the day, less leaves on the same day, because it comes in little by little: 1 − 0.3935 / (1/2) = 0.213. In both, 1/2 is the step divided by the travel time.

| Setting | Value |
|---|---|
| Method | Reservoirs in series |
| Travel time (days) | 2 |
| Number of reservoirs | 1 |

| Day | `inflow` | `outflow` | `in_transit` |
|---|---|---|---|
| 0 | 100 | 21.3 | 78.7 |
| 1 | 0 | 31.0 | 47.7 |
| 2 | 0 | 18.8 | 28.9 |

Day 0: 100 × 0.213 = 21.3 leave, and 78.7 stay. Day 1: 78.7 × 0.3935 = 31.0 leave.

**Example.** The same with two reservoirs. Each holds the water for 2 / 2 = 1 day on average. Water runs from the first into the second all day long, and not only at the end of the step. So some of it passes both in one day. The shares are those of volumes: the water that flows in during a step is `inflow` × step, and the `outflow` is the water that has left, divided by the step. With steps of a day the numbers are the same.

| Setting | Value |
|---|---|
| Method | Reservoirs in series |
| Travel time (days) | 2 |
| Number of reservoirs | 2 |

| Water that … | … is in the first after the step | … is in the second | … has left |
|---|---|---|---|
| flows in during the step | 0.632 | 0.264 | 0.104 |
| was in the first at the start | 0.368 | 0.368 | 0.264 |
| was in the second at the start | 0 | 0.368 | 0.632 |

| Day | `inflow` | In the first | In the second | `outflow` |
|---|---|---|---|---|
| 0 | 100 | 63.2 | 26.4 | 10.4 |
| 1 | 0 | 23.3 | 33.0 | 33.4 |
| 2 | 0 | 8.6 | 20.7 | 27.0 |

Day 0: 100 × 0.104 = 10.4 leave. Day 1: 63.2 × 0.264 + 26.4 × 0.632 = 33.4 leave. The `in_transit` is what is in both together.

For another step or travel time, let r be the step divided by the time in *one* reservoir, here 1, and e^(−r) = 0.368. The first row is then (1 − e^(−r)) / r, (1 − (1 + r) × e^(−r)) / r and the rest. The second row is e^(−r), r × e^(−r) and the rest. The third is 0, e^(−r) and the rest. With more reservoirs, the water runs on from each to the next in the same way.

**Example.** *Muskingum*. With K = 2, X = 0.25 and steps of a day, the outflow is half of the inflow of the day before and half of the outflow of the day before. Other numbers give other shares. With D = 2 × K × (1 − X) + step, which is 4 here, they are:

| Share of … | Formula | Here |
|---|---|---|
| the inflow of this step | (step − 2 × K × X) / D | 0 |
| the inflow of the step before | (step + 2 × K × X) / D | 0.5 |
| the outflow of the step before | (2 × K × (1 − X) − step) / D | 0.5 |

| Setting | Value |
|---|---|
| Method | Muskingum |
| Travel time (days) | 2 |
| Weight X | 0.25 |

| Day | `inflow` | `outflow` | `in_transit` |
|---|---|---|---|
| 0 | 100 | 0 | 100 |
| 1 | 0 | 50 | 50 |
| 2 | 0 | 25 | 25 |
| 3 | 0 | 12.5 | 12.5 |

**Example.** *Unit hydrograph*. On day 1 the outflow is 0.2 × 20 + 0.5 × 10 = 9.

| Setting | Value |
|---|---|
| Method | Unit hydrograph |

| Share |
|---|
| 0.2 |
| 0.5 |
| 0.3 |

| Day | `inflow` | `outflow` | `in_transit` |
|---|---|---|---|
| 0 | 10 | 2 | 8 |
| 1 | 20 | 9 | 19 |
| 2 | 0 | 13 | 6 |
| 3 | 0 | 6 | 0 |

## Formulas and logic

### Expression

A formula with the values of other elements: runoff from rain, evaporation from an area, a change of units.

In GoldSim: Expression. And, Or, Not and the Logic Tree are [words in a formula](#words-that-can-be-used-in-formulas) here.

| | Name | Units | What it is |
|---|---|---|---|
| in | `<Element>` | any | one input for each name in the formula, such as `Rain` or `Dam.overflow` |
| out | `value` | Units | what the formula gives |

**Rule.** The *Formula* is worked out once in each step. *Output units* is the label of the result.

**What to know.**

- If anything in a formula is divided by 0, the whole formula gives 0 in that step. After the run the list of problems says in how many steps. See [Division by 0](#division-by-0) for what to do.
- Any other calculation that is not possible, such as the root of a negative number, gives 0 in that step too. After the run the list of problems says in how many steps, and why it was not possible the first time.
- In the details panel the formula has a box that grows with it. While you type a name, a list offers those that begin like it. Enter sets the formula, and so does leaving the box. A formula that is not allowed stays in the box in red, with the reason below it.
- *Insert name* opens a list of all names at the cursor. Type to narrow it, then press Enter or click a name. *Larger* opens the box in a window with more room, with what you have typed so far. Enter, Ctrl+Enter or *OK* sets the formula there. *Cancel* closes the window and sets nothing.
- *Test* puts in 0 for every element, at the time 0. It shows if the formula can be read, not what the model gives, and it sets nothing. If Enter would refuse the formula, such as one with the name of an element that the model does not have, it says why and gives no value. An answer that is shown follows the model, also after an undo.
- The formula cannot read what an element gave in earlier steps. For that, link a [Lag](#lag).

**Example.** Runoff in ML/day from a catchment of 45 km2. The first 10 mm of a day soak in, and 60% of the rest runs off.

| Setting | Value |
|---|---|
| Formula | `max(0, Rain - 10) * 0.6 * Catchment` |
| Output units | ML/day |

| Day | `Rain` | `Catchment` | `value` |
|---|---|---|---|
| 0 | 5 | 45 | 0 |
| 1 | 30 | 45 | 540 |

### Selector

One of several values, by conditions: a farm that has to do with less when the dam is low, a release that depends on the season.

In GoldSim: Selector.

| | Name | Units | What it is |
|---|---|---|---|
| in | `<Element>` | any | one input for each name in the formulas |
| out | `value` | Units | the value of the case that was chosen |

**Rule.** The *Cases* have an *If* and a *Then* in each row. From the top, the first row whose condition is true gives the value. If none is true, *Otherwise* does. Both columns take formulas. Only the chosen one is worked out. While you type a name in *If*, *Then* or *Otherwise*, a list offers those that begin like it.

**What to know.** A condition in which something is [divided by 0](#division-by-0) counts as not true, and after the run the list of problems names its row. The order of the rows matters. Put the narrow condition above the wide one. With a single limit, the value can jump to and fro from step to step. If that is not wanted, use a [Switch](#switch).

**Example.** The supply of a farm, by the water in the dam.

| Setting | Value |
|---|---|
| Otherwise | 6 |
| Units | ML/day |

| If | Then |
|---|---|
| `Dam < 20` | `0` |
| `Dam < 60 and Rain == 0` | `3` |

| Day | `Dam` | `Rain` | `value` |
|---|---|---|---|
| 0 | 10 | 0 | 0 |
| 1 | 50 | 0 | 3 |
| 2 | 50 | 12 | 6 |
| 3 | 80 | 0 | 6 |

### Switch

A pump with a float: it starts at one level and stops at another. In between it stays as it is, so it does not start and stop all the time.

In GoldSim: the Controller with a band, and Status, Milestone and Triggered Event.

| | Name | Units | What it is |
|---|---|---|---|
| in | `level` | any | the value that it goes by |
| out | `on` | - | 1 if it is on in this step, else 0 |
| out | `starts` | - | how many times it has turned on so far |
| out | `days_on` | days | for how many days it has been on so far |
| out | `first_on` | days | the time when it first turned on, and -1 until then |

**Rule.** *Turns on* says in which direction it works: *When the level is at or above* a value, for a pump that empties a sump, or *When the level is at or below* it, for one that fills a tank. It turns on **at** *On at*. It turns off only when the level has **passed** *Off at*: at exactly this value it stays on. *On at the start* is for a pump that already ran before.

**What to know.** The output is 1 or 0. For the flow, multiply it in an Expression: `Pump * 3`. A pump is on or off for a whole step. If a tank is small and the steps are long, it can run empty or spill before the switch looks again.

**Example.**

| Setting | Value |
|---|---|
| Turns on | When the level is at or below |
| On at | 4 |
| Off at | 9 |
| On at the start | No |

| Day | `level` | `on` | `starts` | `days_on` | `first_on` |
|---|---|---|---|---|---|
| 0 | 5 | 0 | 0 | 0 | -1 |
| 1 | 4 | 1 | 1 | 1 | 1 |
| 2 | 7 | 1 | 1 | 2 | 1 |
| 3 | 9 | 1 | 1 | 3 | 1 |
| 4 | 10 | 0 | 1 | 3 | 1 |
| 5 | 3 | 1 | 2 | 4 | 1 |

### Peak

The highest or the lowest value so far, and when it came: the peak of a flood, the lowest level of a dam.

In GoldSim: Extrema.

| | Name | Units | What it is |
|---|---|---|---|
| in | `input` | Units | the value to follow |
| in | `reset` | any | above 0: begin again. It may stay open |
| out | `value` | Units | the highest or lowest value so far |
| out | `time` | days | the start of the step in which it came, and -1 until there is one |

**Rule.** *Keeps* is *The highest value* or *The lowest value*. If a value comes back that is just as high, the first one counts. In a step with a `reset` above 0 it begins again with the value of this step.

**What to know.** A Peak sees one value in each step. If a storm is shorter than a step, its real peak was higher. For the highest value of a whole run you do not need a Peak: the *Statistics* of a [Time History](#time-history) have it.

**Example.**

| Setting | Value |
|---|---|
| Keeps | The highest value |

| Day | `input` | `reset` | `value` | `time` |
|---|---|---|---|---|
| 0 | 3 | 0 | 3 | 0 |
| 1 | 8 | 0 | 8 | 1 |
| 2 | 8 | 0 | 8 | 1 |
| 3 | 5 | 1 | 5 | 3 |
| 4 | 6 | 0 | 6 | 4 |

## Results

### Time History

The chart of a run. Double-click it after a run to open the results window. **Results > Charts** opens it too. The details panel has the settings of the chart, also after a run.

In GoldSim: Time History result. What Distribution and Final Value results show there is in the view *Statistics* here.

| | Name | Units | What it is |
|---|---|---|---|
| in | `series_1` to `series_8` | any | the lines of the chart. There is always a free one |

**Rule.** HydroSim keeps **only** outputs that are linked to a Time History. Link everything that you want to see before the run. The results window has a tab for each Time History, and three views in it:

- *Chart*: the lines.
- *Data Table*: the values of all steps.
- *Statistics*: for each line the lowest, highest, mean and last value, the total, and the days above 0.

The settings change how the chart looks, and not what is calculated:

- *Chart title* is also the name of the tab. If it is empty, the name of the element stands there.
- *Y-axis label* and *Y-axis units* are written beside the left axis. No number is converted.
- *Y-axis minimum* and *Y-axis maximum* are the ends of the left axis. With *Automatic* the chart finds its own. *Reset* in the results window shows all values, also those outside this range.
- *Show grid lines* draws a grid behind the lines.

The boxes beside *X Axis* choose a part of the run: press *Apply*. The statistics are then of this part only. **File > Export Current Tab CSV…** in the results window saves the values of the chart in front as a CSV file. **Results > Export chart** does the same from the main window, and **Results > Export all** saves every chart, each in a file of its own.

**What to know.** *Total* is value × days, and is only shown for units that end in "/day" or "/d". For a [Peak](#peak) it is not shown whatever the units are, because the highest values so far, added up day by day, mean nothing. *Days above 0* is a time, not a number of events: two floods of three days are 6 days.

**Example.** What the *Statistics* say of a flow in steps of a day.

| Day | Flow (ML/day) |
|---|---|
| 0 | 0 |
| 1 | 5 |
| 2 | 12 |
| 3 | 3 |

| Statistic | Value |
|---|---|
| Lowest | 0 |
| Highest | 12 |
| Mean | 5 |
| Last | 3 |
| Total | 20 |
| Days above 0 | 3 |

## Words that can be used in formulas

These are all of them, for [Expression](#expression) and [Selector](#selector). The examples are worked out with these values:

| Name | Value in the examples |
|---|---|
| `t` | 12 |
| `dt` | 0.25 |
| `Rain` | 30 |
| `Dam` | 400 |

| Word | What it does | Example | Gives |
|---|---|---|---|
| `+` `-` | plus and minus | `Rain + 5 - 1` | 34 |
| `*` `/` | times and divided by | `Rain * 2 / 3` | 20 |
| `**` | to the power of. `^` does not work | `Rain ** 2` | 900 |
| `%` | the rest of a division, here the day of the week | `t % 7` | 5 |
| `<` `<=` `>` `>=` | compare: 1 if true, 0 if not | `10 < Rain <= 30` | 1 |
| `==` `!=` | equal, and not equal. A single `=` does not work | `Rain == 0` | 0 |
| `and` | between comparisons: 1 if both are true | `Rain > 10 and Dam < 300` | 0 |
| `and` | between bare numbers: one of the two, not 1 | `Rain and Dam` | 400 |
| `or` | between comparisons: 1 if one is true, or both | `Rain > 10 or Dam < 300` | 1 |
| `or` | between bare numbers: one of the two, not 1 | `Rain or Dam` | 30 |
| `not` | turns true and false around | `not Rain > 10` | 0 |
| `if` `else` | one value or the other. Only the chosen one is worked out | `6 if Dam > 600 else 3` | 3 |
| `if_` | condition, value if true, value if not. Only the chosen one is worked out | `if_(Rain > 10, 1, 0.5)` | 1 |
| `True` `False` | 1 and 0 | `(Dam > 300) == True` | 1 |
| `min` | the lowest of two values or more | `min(Rain, 25)` | 25 |
| `max` | the highest of two values or more | `max(0, Rain - 10)` | 20 |
| `abs` | without the minus sign | `abs(Rain - 50)` | 20 |
| `sqrt` | square root | `sqrt(Dam)` | 20 |
| `exp` | e to the power of | `exp(-Rain / 30)` | 0.368 |
| `log` | the **natural** logarithm. A second value is the base: `log(8, 2)` is 3 | `log(Dam)` | 5.99 |
| `log10` | the logarithm to base 10 | `log10(Dam)` | 2.60 |
| `sin` | sine. The angle is in radians, here for a wave of one year | `sin(2 * 3.1416 * t / 365)` | 0.205 |
| `cos` | cosine | `cos(2 * 3.1416 * t / 365)` | 0.979 |
| `tan` | tangent | `tan(2 * 3.1416 * t / 365)` | 0.210 |
| `round` | to the nearest whole number. A second value is the number of decimals | `round(Rain / 7, 1)` | 4.3 |
| `floor` | down to a whole number | `floor(Rain / 7)` | 4 |
| `ceil` | up to a whole number | `ceil(Rain / 7)` | 5 |
| `t` | the time at the start of the step, in days | `t >= 10` | 1 |
| `dt` | the length of the step, in days | `Rain * dt` | 7.5 |

- A bare number counts as true if it is not 0. Beside `and` and `or`, always write comparisons: `Rain > 0 or Dam.overflow > 0` is 1 or 0. `Rain or Dam.overflow` is the rain itself if there is any, so a count of days with it becomes a sum of millimetres.
- Decimals have a point: `2.5`. A comma stands between two values.
- `round` takes a half to the nearest **even** number: `round(2.5)` is 2 and `round(3.5)` is 4.
- `t` is explained in [Times and dates](#times-and-dates). There is no word for the month. Use a [Lookup Table](#lookup-table) that is read with the month.
- An element cannot have one of these words as its name. The details panel says so.

### Division by 0

If anything in a formula is divided by 0, the **whole formula** gives 0 in that step. Not only the division is lost, but all that is added to it. After the run the list of problems says how often that was:

> Expression 'Runoff': a division by 0 in 12 of 365 steps. The whole formula was taken as 0 there.

With many runs, it says in how many runs it was. If there is no such line, nothing was divided by 0. With these values:

| Name | Value here |
|---|---|
| `Use` | 5 |
| `Loss` | 2 |
| `Area` | 0 |

| Formula | Gives |
|---|---|
| `Use + Loss / Area` | 0 |
| `Use + (Loss / Area if Area > 0 else 0)` | 5 |
| `Use + if_(Area > 0, Loss / Area, 0)` | 5 |

- If something that you divide by can be 0, say what holds then, with `if` and `else` as in the second formula or with `if_` as in the third. Only the value that is chosen is worked out, so nothing is divided by 0 and the list of problems has no line about it.
- The brackets in the second formula are needed: without them, the `if` is about the whole formula, and it gives 0 again.
- `%` with 0 after it, 0 to the power of a negative number, and a logarithm to base 1 are divisions by 0 too.
- In a [Selector](#selector), each *If*, each *Then* and *Otherwise* is a formula of its own. An *If* that gives 0 counts as not true, so its row is passed over: `10 / Dam > 1` is not true when `Dam` is 0.

## Many runs

One run shows one possible future. With a [Random Value](#random-value) or a [Rain Generator](#rain-generator) in the model, HydroSim can make many and show how far they lie apart.

### How to set them

In **Run > Settings**:

- *Number of runs*, from 1 to 1,000. Without a random element all runs would be the same, so the model is then run once, and a note in the list of problems says so.
- *Random seed*, any whole number. The same seed gives the same numbers each time. Another seed gives other ones.

Each random element has its own numbers. If you add another element or change a demand, the rain of every run stays what it was. So you can compare two versions of a model run by run: a difference comes from your change and not from luck. If you delete a random element and put in a new one, that one gets other numbers.

Every run starts with the same water in the stores. What is left at the end of a run does not go into the next one.

At most 50 million values are kept: runs × steps × outputs in charts. That holds for a single run too. HydroSim refuses a run with more, and says what to change.

### The median and the range

A chart of many runs shows a line and a band.

- The line is the **median**: at each step, half of the runs are above it and half below.
- The band goes from **5% to 95% of the runs**: at each step, 9 of 10 runs are in it, 1 in 20 is above and 1 in 20 is below.

Both are worked out for each step on its own. So the line of medians is no run, and no run has to look like it. In this example, every run falls to 2 once, and the median never does:

| | Day 0 | Day 1 | Day 2 |
|---|---|---|---|
| Run 1 | 10 | 2 | 6 |
| Run 2 | 2 | 6 | 10 |
| Run 3 | 6 | 10 | 2 |
| Median | 6 | 6 | 6 |

For the same reason the band says nothing about time. "On 1 March, 1 run in 20 is below 300 ML" does not say how long the dam stays that low, or if it is the same run in April. To ask for a time or a sum, put it into the model, and let it be worked out within each run: a [Running Total](#running-total) of the shortage, a [Switch](#switch) for the days below a level, a [Peak](#peak) for the lowest level.

*Statistics* does it in this order as well. *Highest*, *Total* or *Days above 0* are worked out for each run first. Then you see the median of the runs, and in brackets the 5th to the 95th percentile. So the highest value there can be higher than the highest point of the line in the chart.

### How many runs

The ends of the band stand on few runs: with 100 runs, only 5 lie above it. For anything rarer, 100 runs are too few. A shortage that comes once in 100 years is seen once in 100 runs of a year, or twice, or not at all.

As a rough rule, make at least ten times as many runs as the event has years: 1,000 for the 100-year event. And try other seeds. If the answer changes much, it was luck. The example [Water supply system](#a-walk-through-water-supply-system) with 100 runs gives this:

| Random seed | Runs with a shortage, of 100 |
|---|---|
| 1 | 9 |
| 2 | 17 |
| 3 | 8 |
| 4 | 5 |

All four are the same dam and the same climate. "About one year in ten" is a fair answer. "9%" is not.

More runs only make the luck smaller. They do not make the model better: if the rain in it is too even or evaporation is missing, a thousand runs are wrong a thousand times.

### Floods by log-Pearson III

If the logarithms of the yearly floods follow Pearson III, draw the logarithm and take 10 to its power.

1. Take the largest flow of each year of your record, and the logarithm to base 10 of each. Work out the mean, the standard deviation and the skew of these logarithms.
2. Put in a Random Value with the name `LogFlood`:

| Setting | Value |
|---|---|
| Distribution | Pearson III |
| Mean | 2.0 |
| Standard deviation | 0.25 |
| Skew | 0.4 |
| Drawn | Once per run |

3. Put in an Expression with the name `Flood` and the formula `10 ** LogFlood`.

| Number from 0 to 1 | `LogFlood` | `Flood` (m3/s) | Exceeded in one year of |
|---|---|---|---|
| 0.5 | 1.98 | 96 | 2 |
| 0.9 | 2.33 | 213 | 10 |
| 0.99 | 2.65 | 451 | 100 |

By hand it is mean + K × standard deviation, with K from the table of frequency factors: 2.615 for a skew of 0.4 and 100 years. The skew can be negative, as it often is for logarithms.

### What many runs leave out

- **Values that go together.** Each random element is drawn on its own. There is no setting for a correlation.
- **Real years.** HydroSim cannot draw whole years from a record. A [Time Series](#time-series) is the same in every run.
- **Starting levels.** What is in a store at the start is a fixed number and cannot be drawn. The same holds for limits, delays and tables.
- **Single runs.** The results window shows the median and the range, not one run out of many. It does not count the runs in which something happened. The list of problems does that for some things: a store that overflowed or a Pool that was below 0, a formula that could not be worked out, and a supply below 0. To look at the first run alone, set the number of runs to 1. The list then says in how many steps it happened. To see when a store overflowed, link its `overflow` to a chart.
- **Other percentiles.** The range is always 5% to 95%.

## What GoldSim has and HydroSim does not

- **Containers, submodels and clones.** All elements lie on one canvas.
- **Vectors and matrices, tables with two inputs.** Each output is one number.
- **Extra steps.** GoldSim puts in a step at the moment when a store runs empty or full. HydroSim shares out what is there within the step.
- **Conversion of units.** See [Units are labels](#units-are-labels).
- **Script and External.** There are formulas, but no programs of your own and no links to other programs.
- **Controllers that work by proportion (PID).** For a simple one, use a formula.
- **Interrupt.** You can stop a run by hand, but the model cannot stop it by a condition.
- **The modules for reliability, contaminants and finance.**

## A walk through "Water supply system"

Open it with **Home > Examples > Water supply system**, and press F5. It is a made-up system, but its sizes are possible ones.

![The example after a run](guide_canvas.png)

Rain falls on a catchment, and the runoff reaches a small dam through a creek. A spring helps a little. The dam serves a town first, then the river, then a farm. When the dam gets low, the farm is cut first, and then a borehole starts. The run goes over one year from 1 July, 100 times, each time with other rain. The description of each element says why its numbers are as they are: click a card to read it in the details panel.

After the run the bottom line has *No problems*. A click on it opens the list, which has a note:

> 'Dam' overflowed in 61 of 100 runs.

In 61 of the 100 years the dam fills up, and the rest runs over. That is no mistake in the model, so it is not counted. The line is there because nobody looks at 100 runs one by one.

**What to look at.** Double-click `Storage_chart`.

![The water in the dam: median and range of 100 runs](guide_chart.png)

The line is the median of the dam. It stays far from empty. The band shows that this is not all: at the end of March, about day 270, its lower end is at the outlet, where 100 ML are left. The red band is the shortage.

Now choose *Statistics*. The same is there in numbers, and for the borehole in the other chart:

| Series and statistic | Median | 5% to 95% of the runs |
|---|---|---|
| `Dam.storage`, Last | 2,957 | 1,024 to 4,000 |
| `Dam.storage`, Lowest | 1,154 | 100 to 1,988 |
| `Shortage.total`, Last | 0 | 0 to 149 |
| `Borehole.value`, Days above 0 | 0 | 0 to 88 |

The median of the shortage is 0: in most years nobody runs short. The upper end is not 0, so in at least 5 of 100 years somebody does. If you only look at the median, you miss what the dam is there for.

**Two changes to try.** Run the model after each, and look at the shortage again.

1. *Add what was left out.* The dam has no evaporation and no seepage. Its description estimates them at up to 1,000 ML a year, which is 2.7 ML/day. Put in an Expression and link it to the free input of `Inflow`. It takes the same every day, and stops [when the dam is empty](#pool). In truth the loss is larger in summer:

| Setting | Value |
|---|---|
| Name | Losses |
| Formula | `-min(2.7, max(0, Dam / dt))` |
| Output units | ML/day |

2. *Take the borehole away.* Open the example again, so that the losses are gone, and change the formula of `Borehole` to `Pump * 0`.

HydroSim does not count runs like these for you. For this guide they were counted outside of it:

| Counted over the 100 runs | As it is | With losses | Without the borehole |
|---|---|---|---|
| Runs with a shortage | 9 | 25 | 10 |
| Runs in which the farm is cut | 24 | 57 | 24 |
| Runs in which the borehole runs | 18 | 43 | 0 |
| Largest shortage of a run (ML) | 683 | 1,247 | 947 |

The losses matter much more than the borehole. They are the first thing to add before anybody uses such a model for a real dam. The borehole hardly changes how often there is a shortage, but it makes the worst one smaller.
