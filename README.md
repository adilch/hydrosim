# HydroSim

**Open-source probabilistic hydrological simulation platform** — purpose-built for hydrologists.

Build a water balance model by putting elements on a canvas and linking them, run it step by step through time, and look at the results as charts, tables and statistics.

![The HydroSim window with the model "Hawkesbury water balance" after a run](docs/screenshot.png)

**[Guide to the elements](docs/elements.md)** — what each element does, with small examples to follow by hand

---

## Features

- **Canvas** — add elements with a click, by dragging or with a double click on the canvas; drag from one card to another to link them; arrows show where each value goes
- **Details panel** — shows the values and the links of the selected element beside the canvas; type a value and press Enter, and the model has it
- **Copy and paste** — of elements with the links between them, also into another model
- **Tidy up** — puts all elements into columns in the direction of the links
- **Five tabs** — Home, Build, Run, Results and View hold all elements and commands
- **Search** — Ctrl+K or Ctrl+F finds an element by its name and a command by its word, and also the kinds of elements, the examples and the recent models
- **[20 elements](#elements)** — inputs, stores, flows, formulas and logic, and charts
- **Many runs** — random values and made-up rain, with the median and the range of up to 1,000 runs
- **Simulation engine** — fixed time steps; the order of calculation follows from the links
- **List of problems** — the model is checked after every change; a mark on a card shows where something is wrong, and a click on a problem of an element shows that element
- **Results window** — chart with zoom and pan, data table, statistics and CSV export
- **Undo and redo** — for every change of the model and of its settings
- **Save/load** — `.hydrosim` JSON files with full model state
- **Log** — opens on request; with *Debug* on, it also has the values of all elements and, for a single run, the water balance of each store
- **Elements without links** — are left out of a run, and a note in the list of problems says so

---

## Installation

**Requirements:** Python 3.11+

```bash
git clone https://github.com/adilch/hydrosim.git
cd hydrosim
pip install -e .
```

---

## Usage

```bash
# Launch the application
python -m hydrosim

# Or via the installed entry point
hydrosim
```

HydroSim starts with a page that offers a new model, the models that you had open last and the examples. If it ended before you could save, the page also offers the copy that it kept of your changes, which can be up to 5 minutes old. The page goes as soon as you have a model to work on. All examples are in **Home > Examples**. Each opens as a new model, so save it under a name of your own to keep your changes.

| Example | What it shows |
|---|---|
| Simple water balance | Rain, runoff and one soil store over a year: five elements to start with |
| Hawkesbury water balance | A catchment with a soil store and shallow groundwater, day by day through 2020 |
| Blue Mountains reservoir | A reservoir whose level and area follow its volume, with runoff in and evaporation out |
| Water supply system | A dam that supplies a town and a farm, in 100 runs with random rain |

Press F5 to run one.

---

## Quick Start

1. Choose *New model* or an example on the page at the start. Later, they are at **Home > New** and in **Home > Examples**
2. Click an element in the **Build** tab, or drag it onto the canvas. If the window is too narrow for all buttons, some groups are one button with a menu: click the element there. Or double-click the empty canvas and type a part of its name. The details panel has the name and the settings of the new element. Type a value and press Enter to set it. A click on a card shows its element there
3. Drag from the dot on the right of a card (outputs) and let go anywhere on another card. If more than one link is possible, a menu asks which one you mean. **Build > Tidy up** puts the elements into columns
4. Look at the number of problems in the bottom line. A click on it opens the list
5. Press F5, or the green *Run* button at the top right
6. Double-click a [Time History](docs/elements.md#time-history) to see its chart. Only outputs that are linked to one are kept

The guide explains [the window](docs/elements.md#the-window) and [the details panel](docs/elements.md#the-details-panel), and has [a walk through an example](docs/elements.md#a-walk-through-water-supply-system).

---

## Shortcuts

| Keys | Button |
|---|---|
| `Ctrl+N` | **Home > New** |
| `Ctrl+O` | **Home > Open** |
| `Ctrl+S` | **Home > Save** |
| `Ctrl+Shift+S` | **Home > Save as** |
| `Ctrl+Z` | **Home > Undo** |
| `Ctrl+Y` or `Ctrl+Shift+Z` | **Home > Redo** |
| `Del` or `Backspace` | **Home > Delete** |
| `Ctrl+C` | **Home > Copy** |
| `Ctrl+V` | **Home > Paste** |
| `Ctrl+K` or `Ctrl+F` | **Home > Find** |
| `Ctrl+Q` | **Home > Exit** |
| `Ctrl+T` | **Run > Settings** |
| `F5` | **Run > Run** |
| `Escape` | **Run > Stop**. In a box of the details panel it puts back the old value |
| `Ctrl+D` | **Run > Debug** |
| `Ctrl+Shift+F` | **View > Fit** |
| `Ctrl+=` | **View > Zoom in** |
| `Ctrl+-` | **View > Zoom out** |
| `Ctrl+0` | **View > 100 %** |
| `F4` | **View > Details** |
| `Ctrl+L` | **View > Log** |

In a box of the details panel, Escape puts back the value that the model has. A run goes on then. In the window of a table or a formula, Ctrl+Enter is *OK*.

After you opened the list of problems or clicked in it, Escape closes the list and a run goes on. Del then deletes the element of a row, but only once you have clicked the row or pressed Enter on it.

On the canvas, the mouse wheel zooms. Hold the middle button, or the space bar and the left button, and move the mouse to move the view. A drag over the empty canvas draws a box that selects cards, and with Ctrl it adds to what is selected. Cards that you drag keep to a grid. Hold Alt to move them freely.

---

## Where Things Are Now

For those who know the earlier window with menus:

| Before | Now |
|---|---|
| File > New Model, Open Model…, Save Model, Save Model As… | **Home > New**, **Home > Open**, **Home > Save**, **Home > Save as** |
| File > Recent Models | **Home > Recent** |
| File > Open Example | **Home > Examples** |
| File > Exit | **Home > Exit** |
| Edit > Undo, Redo, Delete | **Home > Undo**, **Home > Redo**, **Home > Delete** |
| Simulation > Simulation Settings… | **Run > Settings** |
| Simulation > Run Simulation, Stop Simulation | **Run > Run**, **Run > Stop**, or the button at the top right |
| Simulation > Clear Results | **Run > Clear results** |
| Simulation > Debug Mode | **Run > Debug** |
| Simulation > Debug Verbosity | The arrow of **Run > Debug** |
| View > Zoom In, Zoom Out | **View > Zoom in**, **View > Zoom out**, or - and + in the bottom line |
| View > Zoom to Fit, and the button Zoom Extent | **View > Fit** |
| View > Reset Zoom | **View > 100 %** |
| View > Show Simulation Log | **View > Log** |
| Help > About HydroSim | **Home > About** |
| The list of elements on the left | The **Build** tab. The search field is gone |
| The number of elements in the bottom line | Gone |
| The settings that opened with a new element, or with a double click on a card | The details panel, which shows the element that is selected. **View > Details** hides it and shows it |
| OK and Cancel in the settings of an element | Gone. Enter sets a value in the details panel, and so does leaving the box. Escape puts back the old one |
| The table in the settings of a Time Series or a Reservoir, with Import CSV | *Edit table* in the details panel opens the table in a window, with *Import CSV*. A double click on a Time Series opens it too |
| Preview Curves in the settings of a Reservoir | *Preview* in the window of the table |
| Unbounded in the settings of a store | *No limit* beside the box |
| Auto in the settings of a Time History | *Automatic* beside the box |
| Available Elements in the settings of an Expression | *Insert name*, or the list that opens while you type |
| Test at t=0 | *Test* |
| Connected Series in the settings of a Time History | *Coming in* in the details panel |
| Data Type in the settings of a Time Series | Gone. It changed nothing in the calculation |
| The names of the inputs and outputs on a card, each with a dot | One dot on each side for all of them. Rest the mouse on the card to read the names. If a new link can be meant in several ways, a menu lists them |
| A link drawn from dot to dot | Drag from the right dot of a card and let go anywhere on the other card |
| The formula on the card of an Expression | Rest the mouse on the card. The card has the units, or the formula if there are none |
| The short code under the name on a card | Gone |
| The button Results | **Results > Charts** |
| The menus of the results window | They are still there. **Results > Export chart** and **Results > Export all** do the same as two of their entries |
| The questions at the start, about an example or unsaved changes | The page at the start. *Restore* brings the unsaved changes back |
| Warnings in the log | The list of problems: click the number of problems in the bottom line, or **Run > Check** |
| The yellow line about old results | *Results out of date* in the bottom line |

---

## Changes in Results

Some models give different results than with earlier versions. If you compare with an earlier report, these are the reasons:

- **Stored amounts.** Every element now reads the stored amount of a store as it stood at the start of the timestep, whatever the order in which the elements are calculated. Before, it could depend on that order whether this was the amount before or after the step. In the Hawkesbury example, the last storage of `ShallowGroundwater` changes from 64.15 to 63.24.
- **Overflow and deficit.** They can now reach the next element in the same timestep. Before, they came one step late, so single steps can differ a lot.
- **Rounded times.** A timestep, start or end typed as 0.0417, 0.0208 or 0.3333 is now exactly 1/24, 1/48 or 1/3 of a day, and so are such times in a table that is read step by step. Totals mostly change by less than 1%.
- **`t` in a formula** is now a plain number, so `(t >= 1) + (t >= 2)` counts to 2. Before, it stopped at 1.
- **Wrong number of values.** A formula such as `round(Rain, 1, 2)` has to be corrected before the model runs. Before, it gave 0 in every step.

---

## Architecture

Three layers. The model and the engine have **zero PyQt6 dependencies**:

```
GUI (PyQt6)          — canvas, tabs, details panel, bottom line, results window
   │
Model (pure Python)  — elements, graph, validator, serialiser
   │
Engine (pure Python) — runner, solver, expression parser, results store
```

The layers are not strictly separated in one place: seven files of `hydrosim/model` use the expression parser of the engine, to read and check formulas.

---

## Elements

The names lead to the [guide](docs/elements.md). It gives the inputs and outputs of each element, its rule, and an example with numbers. It also lists the [words for formulas](docs/elements.md#words-that-can-be-used-in-formulas) and explains [many runs](docs/elements.md#many-runs).

| Group | Element | What it is |
|---|---|---|
| Inputs | [Constant](docs/elements.md#constant) | One number that stays the same |
| | [Time Series](docs/elements.md#time-series) | Values that change with time, typed in or from a CSV file |
| | [Lookup Table](docs/elements.md#lookup-table) | Value read from a curve or pattern |
| | [Schedule](docs/elements.md#schedule) | Value that applies at set times |
| | [Random Value](docs/elements.md#random-value) | Value drawn from a distribution |
| | [Rain Generator](docs/elements.md#rain-generator) | Made-up daily rain by month |
| Stores | [Water Store](docs/elements.md#water-store) | Store with limits, one flow in and one out |
| | [Reservoir](docs/elements.md#reservoir) | The same with water level and surface area |
| | [Running Total](docs/elements.md#running-total) | Sum of a rate over time |
| | [Pool](docs/elements.md#pool) | Store with several inflows and users |
| Flows | [Lag](docs/elements.md#lag) | Value as it was some days ago |
| | [Sum](docs/elements.md#sum) | Adds up everything linked to it |
| | [Splitter](docs/elements.md#splitter) | Divides a flow among outlets |
| | [Allocator](docs/elements.md#allocator) | Shares a supply by priority |
| | [Routing](docs/elements.md#routing) | Delays and spreads a flow downstream |
| Formulas and logic | [Expression](docs/elements.md#expression) | Formula using other elements |
| | [Selector](docs/elements.md#selector) | One of several formulas, by conditions |
| | [Switch](docs/elements.md#switch) | On at one level, off at another |
| | [Peak](docs/elements.md#peak) | Highest or lowest value so far |
| Results | [Time History](docs/elements.md#time-history) | Chart, data table and statistics of a run |

---

## Development

```bash
# Tools for development
pip install pytest pytest-qt pytest-cov black ruff

# Run all tests
pytest tests/

# Run with coverage
pytest tests/ --cov=hydrosim --cov-report=term-missing

# Format and lint
black hydrosim/ tests/
ruff check hydrosim/
```

The tests also read the [guide](docs/elements.md): they fail if an element is missing there, or if a number in an example is not what the element gives. In both files they look up every path in bold, such as **Run > Settings**, in the window, and they compare the table of shortcuts with its commands.

---

## Project Structure

```
hydrosim/
├── hydrosim/
│   ├── model/          # Pure Python — elements, graph, validator, serialiser
│   ├── engine/         # Pure Python — runner, solver, parser, results
│   ├── gui/            # PyQt6 — canvas, tabs, details panel, bottom line, results window
│   └── resources/      # SVG icons, example models
├── docs/elements.md    # Guide to the elements
├── tests/              # pytest test suite
└── pyproject.toml
```

---

## License

MIT — see [LICENSE](LICENSE)
