# New elements to match GoldSim: design

Status: the user asked for this on 2026-12-24 ("think about what more elements we can have to achieve the capability of GoldSim elements, implement those elements as well; go ahead"). The choices below are mine unless they are marked otherwise. Built on 2026-12-24. The text was brought in line with the program where the two had come to differ. How to use the elements is in the [guide](../../elements.md). What was decided while building is in the [list of decisions](2026-12-24-decisions-while-building.md).

## Why

Before this work HydroSim had six elements. GoldSim, the program it takes after, has about thirty. The gap shows in ordinary water work. An engineer cannot say who gets water first when there is not enough, cannot delay a flow down a river reach, cannot switch a pump on and off at two levels, cannot read a rating curve, and cannot ask "how likely is a shortage?".

One limit makes this worse: **an input takes only one link.** A store with two inflows needs a formula in between that adds them up.

## Goals

1. Each GoldSim element that calculates something useful in a water balance has a counterpart in HydroSim, or a stated way to get the same result.
2. Water is never created or lost by an element. Every element that holds or divides water is tested for this.
3. A model can be run many times with random inputs, and charts show the range.
4. Existing model files open unchanged and give the same numbers.
5. Each new element can be explained in one sentence to a water engineer who has never used GoldSim.

## GoldSim's elements and HydroSim

GoldSim's side comes from its help pages (help.goldsim.com, read on 2026-12-24).

| GoldSim | HydroSim | |
|---|---|---|
| Data | Constant | has it |
| Time Series | Time Series | has it |
| Lookup Table | **Lookup Table** | new, one input; also monthly and seasonal patterns |
| Stochastic | **Random Value** | new, ten distributions |
| History Generator | **Rain Generator** | new, made for daily rain |
| Integrator | **Running Total** | new |
| Reservoir | Water Store, Reservoir | has it |
| Pool | **Pool** | new |
| Expression | Expression | has it |
| Selector | **Selector** | new |
| Sum | **Sum** | new |
| Extrema | **Peak** | new |
| Splitter | **Splitter** | new |
| Allocator | **Allocator** | new |
| And, Or, Not, Logic Tree | `and`, `or`, `not`, `<`, `>=` in any formula | has it; the guide lists all words for formulas |
| Controller (on/off with a band) | **Switch** | new |
| Status, Milestone, Triggered Event | **Switch**: on or off, times started, days on, first day on | new |
| Timed Event | **Schedule** | new |
| Discrete Change | a rate that lasts one step, for example from a Schedule | same result with fixed steps |
| Decision, Random Choice | Random Value ("yes or no", "from a table") with a Selector | same result |
| Previous Value, Information Delay | **Lag** | new |
| Material Delay, Convolution | **Routing** | new, four methods |
| Event Delay, Discrete Change Delay | Lag | same result with fixed steps |
| Time History result | Time History | has it |
| Distribution and Final Value results | **Statistics view** in the chart window | new |
| Monte Carlo runs | **Number of runs** in the run settings | new |

### Left out, and why

- **Script, External Application.** They run any code a model file contains. Opening a file from someone else must stay safe.
- **Proportional and PID controllers.** They tune fast processes. With daily steps they mostly oscillate. A formula can do the proportional case.
- **Interrupt.** Stop and debug mode cover it.
- **Containers, submodels, clones.** They organise a model rather than calculate. They need the new canvas (stage 3 of the interface refresh) and their own design. This is the largest remaining gap to GoldSim.
- **Vectors, matrices, tables with two inputs.** Every HydroSim value is a single number.
- **Reliability, contaminant transport and financial modules.** Separate GoldSim products.
- **Extra steps between time steps.** GoldSim adds one at the moment a store runs empty. HydroSim keeps fixed steps, and shares out what is available within a step instead.

## Approaches considered

| | What it means | Trade-off |
|---|---|---|
| **A. More functions in formulas** | `lag(...)`, `lookup(...)`, `allocate(...)` in the Expression element. | Little work. Nothing to see on the canvas, one output per formula, and hard for people who avoid code. |
| **B. One class and one dialog per element** | As the six elements are built today. | Familiar. About 3,000 lines of dialogs that stage 4 of the interface refresh removes again. |
| **C. Elements that describe their own fields (chosen)** | Each new element lists its fields once. One dialog, one save format and one set of checks work from that list. | A little groundwork first. After that an element is about 80 lines, and the later details panel can use the same lists. |

## The groundwork

**Fields.** `hydrosim/model/fields.py` describes a field: key, label, kind (number, whole number, text, choice, yes/no, formula, table), default, limits, help text, and when it applies ("only when the distribution is normal"). New elements derive from `FieldElement`, which does the constructor, saving, loading and the ordinary checks from that list. The six existing elements stay as they are.

**One dialog** builds itself from the fields. It checks a copy of the element while the user types and shows the first problem in words.

**One catalogue.** Name, label, description, icon and group of every element are in one list. Today they are spread over five places. The list on the left is drawn from it, with rows of 28 px instead of about 60, because twenty elements would not fit otherwise. Groups: Inputs, Stores, Flows, Formulas and logic, Results. Expression is in the fourth.

**The run.** Four additions to the engine:

- Every element is told about the run before it starts (time step, number of steps, start date, random numbers) and may refuse settings that cannot work, in words.
- An element may work out its output at the start of a step, before anything else. Lag needs this, and it is what lets Lag break a loop.
- Values an element must remember between steps are kept in the run, not in the element, so that runs cannot disturb each other.
- The message for a loop now says that a Lag can break it.

**Named outputs.** Splitter, Allocator and Pool have a table of outlets, each with a name that follows the rules for element names. The name becomes an output, usable in a formula as `Dam.Town`. Renaming an outlet keeps its links and updates formulas. Removing it removes its links, a message says so, and undo brings both back.

**Growing inputs.** Sum and Pool always show one free input, as charts do today. They take up to 20.

**Safe formulas.** Checking for this design showed that a formula can reach Python's internals through dotted names, so a crafted model file could run code. Formulas will accept only numbers, element names, `Element.output`, and calls to the listed functions. This comes first.

## The elements

Rates are per day and volumes are rate × days, as in Water Store. A step lasts `dt` days. "Optional" inputs count as 0 when nothing is linked.

### Flows

**Sum**: adds up everything linked to it. Inputs `in_1`, `in_2` and so on; output `total`.

**Splitter**: divides one flow among outlets; the rest goes to `remainder`.
- By share: each outlet gets its fraction. Fractions are 0 or more and add up to at most 1.
- By amount: each outlet in turn takes up to its amount from what is left.
- A negative flow counts as 0 for outlets by amount, and all of it goes to `remainder`.

**Allocator**: shares a limited supply among demands, by priority. Input `supply`, and one optional input `Town_demand` per row. The table has name, priority and demand; the demand in the table is used when nothing is linked. Outputs: one per row, plus `unused` and `unmet`.
- Priority 1 is served before 2. Equal priorities share **equally** (nobody gets more than asked, and what one leaves goes to the others) or **in proportion** to demand.
- Supply 100, demands 75 (priority 1) and 20, 10, 5 (all priority 2) give 75, 10, 10, 5 when shared equally, and 75, 14.29, 7.14, 3.57 in proportion. These are the results in GoldSim's help.
- Negative supply or demand counts as 0.

**Routing**: delays and spreads a flow on its way downstream, without losing any. Input `inflow`; outputs `outflow` and `in_transit` (a volume). Four methods, with one travel time in days:

| Method | What it is |
|---|---|
| Delay | everything arrives after the travel time; parts of a step are split between two steps |
| Reservoirs in series | the travel time is the mean; more reservoirs, less spread (Nash cascade, GoldSim's "Erlang" delay) |
| Muskingum | travel time K and weight X from 0 to 0.5 |
| Unit hydrograph | a table with the share that leaves in each step; scaled to add up to 1 |

  All four are the same calculation: a list of shares by which the inflow of one step leaves in later steps. The mean of that list equals the travel time. Muskingum needs a time step from 2KX to 2K(1−X); outside that range the run is refused, with the allowed range in the message. Water already in the reach at the start is given as a steady starting flow.

**Lag**: gives a value as it was some days ago. Input `input`; output `value`. The delay is rounded to whole steps, at least one. Before enough time has passed it gives the starting value. It does not conserve water; its help text points to Routing for that.

### Stores

**Pool**: a store with several inflows and several users, who are served by priority. Inputs `inflow_1` and so on, and one optional `Town_demand` per outlet. Outputs `storage`, one per outlet, `overflow` and `unmet`.
- Available in a step is what is stored above the lower limit plus the inflow of that step. It is shared as in Allocator.
- What is above the upper limit after that is `overflow`.
- Change in storage = (inflows − deliveries − overflow) × dt, exactly.

**Running Total**: adds up a rate over time, without limits, for example the rain so far. Input `rate`, optional `reset`; output `total`. When `reset` is above 0, it starts again from the starting value before adding that step.

### Inputs

**Lookup Table**: reads a value from a table of points: a rating curve, a pump curve, or a pattern. The table is read with one of: a linked input, the month (1 to 12), the day of the year, or the days since the start. Between points: straight line or previous value. Outside: hold the end value or continue the line.
- Month and day of the year need a calendar date. With elapsed days, day 0 counts as 1 January of a year with 365 days, and the help text says so.

**Schedule**: a value that applies at set times: from a first day, for so many days, once or every so many days, with an optional limit on repeats. Outputs `value`, `on` and `count`.
- When a step is only partly covered, the value is reduced in proportion, so the volume released does not depend on the time step.

**Random Value**: a random number, drawn once per run or for every step.
- Distributions: uniform, triangular, normal, log-normal, exponential, gamma, Gumbel, Pearson III, yes or no, and from a table of values with weights. Where it makes sense they are entered as mean and standard deviation of the value itself.
- Optional lowest and highest value. The distribution is cut there, not piled up at the limit.

**Rain Generator**: made-up daily rain that behaves like real rain. A table with twelve rows holds, for each month, the chance of rain after a dry day, the chance after a wet day, and the mean rain on a wet day. One shape number sets how uneven the wet days are. Output `value`, a rate per day.
- The rain is made per day, whatever the time step. A longer step gets the mean of its days.

### Formulas and logic

**Selector**: picks one of several formulas. A table of "if … then …" rows, and an "otherwise". The first true condition wins, and only the chosen formula is worked out.

**Switch**: turns on at one level and off at another, like a pump with a float. Input `level`. Settings: turns on when the level is at or above `on_at` (or at or below it), and off again once the level has passed `off_at`; at exactly `off_at` it stays on. Outputs `on` (1 or 0), `starts`, `days_on` and `first_on` (the day it first turned on, −1 until then).

**Peak**: the highest or lowest value so far. Input `input`, optional `reset`; outputs `value` and `time`.

## Many runs

The run settings get **Number of runs** (1 to 1,000) and **Random seed**. The same seed gives the same results. Each random element has its own stream of numbers, so adding one does not change the others. A model without random elements is run once, whatever the number, and the log says so.

A chart then shows the median as a line and the range from the 5th to the 95th percentile as a band. The median is taken separately for each day, so the line is not one of the runs. The legend says "median of 100 runs".

The chart window gets a third view next to chart and table: **Statistics**. For each series: lowest, highest, mean, last value, the days above 0 and, if its units end in "/day" or "/d", the total over the run. With many runs these are worked out for each run first, and the view shows the median and the 5th and 95th percentiles of the results. For example: "highest storage: 82 (71 to 97)".

CSV export gets two more columns per series, `_p5` and `_p95`.

## Files

New elements are new entries in the file. Number of runs and seed are written only when they are not 1.

A model that uses any of this is saved as file version 2. All others are still saved as version 1 and stay readable by the current release.

## What would make this a failure

- An element that quietly loses or creates water.
- A number in an existing model changes.
- An element that works in a test but cannot be set up in the window.
- Random runs that cannot be repeated.
- Words that only a GoldSim user or a programmer understands.

## Effect on the interface refresh

- The Build tab was drawn with six buttons. It needs the five groups of the catalogue, with a menu for each group that does not fit. The rest of that design is unaffected.
- The details panel can use the field lists for the new elements.

## Testing

- Each rule above has a test with numbers worked out by hand or by an independent formula.
- Water in equals water out plus change in storage, on random inputs, for Splitter, Allocator, Pool, Routing and Running Total.
- For every element in the catalogue: create, set in the dialog, save, open, run, undo.
- The random edits from stage 1 also use the new elements.
- A new example model, "Water supply system", uses most of them together. Its results are fixed in a test.
