# HydroSim

**Open-source probabilistic hydrological simulation platform** — purpose-built for hydrologists.

Build water balance models visually by dragging and connecting elements on a canvas, run time-stepping simulations, and view interactive hydrograph results.

![HydroSim canvas showing the Hawkesbury Water Balance model](docs/screenshot.png)

**[Guide to the elements](docs/elements.md)** — what each element does, with small examples to follow by hand

---

## Features

- **Drag-and-drop canvas** — place and connect elements visually; bezier arrows show data flow
- **[20 elements](#elements)** — inputs, stores, flows, formulas and logic, and charts
- **Many runs** — random values and made-up rain, with the median and the range of up to 1,000 runs
- **Simulation engine** — fixed time steps; the order of calculation follows from the links
- **Results window** — chart with zoom and pan, data table, statistics and CSV export
- **Save/load** — `.hydrosim` JSON files with full model state
- **Debug mode** — per-step element values, validation warnings, water balance diagnostics in the log panel
- **Isolated element handling** — unused elements on canvas are silently skipped with a log notice

---

## Installation

**Requirements:** Python 3.11+

```bash
git clone https://github.com/adilch/hydrosim.git
cd hydrosim
pip install -e .
```

**Optional — download bundled fonts (Inter + Fira Code):**
```bash
python download_fonts.py
```

---

## Usage

```bash
# Launch the application
python -m hydrosim

# Or via the installed entry point
hydrosim
```

On first launch, HydroSim will offer to open a small example model. The examples are always in **File → Open Example**. Each opens as a new model, so save it under a name of your own to keep your changes.

A more detailed example is also included:
```
Hawkesbury_Water_Balance_2020.hydrosim   — dual-store daily water balance, 365 days
```
Open it via **File → Open Model…**, then press **F5** to run.

---

## Quick Start

1. **File → New Model** (or **File → Open Example**)
2. Drag elements from the list on the left onto the canvas, and double-click them to set their values
3. Draw connections by dragging from an output port (right edge) to an input port (left edge)
4. Press **F5** (or the green **Run** button) to simulate
5. Double-click a **Time History** element to see its chart. Only outputs that are linked to one are kept

The guide has [a walk through an example](docs/elements.md#a-walk-through-water-supply-system).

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
GUI (PyQt6)          — canvas, dialogs, palette, result viewer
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

The tests also read the [guide](docs/elements.md): they fail if an element is missing there, or if a number in an example is not what the element gives.

---

## Project Structure

```
hydrosim/
├── hydrosim/
│   ├── model/          # Pure Python — elements, graph, validator, serialiser
│   ├── engine/         # Pure Python — runner, solver, parser, results
│   ├── gui/            # PyQt6 — canvas, palette, dialogs, result viewer
│   └── resources/      # SVG icons, fonts, example models
├── docs/elements.md    # Guide to the elements
├── tests/              # pytest test suite
├── pyproject.toml
└── Hawkesbury_Water_Balance_2020.hydrosim   # example model
```

---

## License

MIT — see [LICENSE](LICENSE)
