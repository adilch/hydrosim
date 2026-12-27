# GoldSim-style Elements Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give HydroSim fourteen new elements, many random runs and a statistics view, so that it covers what GoldSim's calculating elements do in a water balance.

**Architecture:** New elements describe their fields once (`FieldElement`). One dialog, one save format and one set of checks work from that list. The engine gets a few hooks (told about the run, output at the start of a step, memory kept in the run), and a loop over runs.

**Tech Stack:** Python 3.11 to 3.14, PyQt6, numpy, scipy, networkx, pydantic, matplotlib, pytest, pytest-qt. No new packages.

**Spec:** `docs/superpowers/specs/2026-12-24-goldsim-elements-design.md`

**Before:** `docs/superpowers/plans/2026-12-24-safe-editing-and-undo.md` must be finished. This plan uses its `editing`, `snapshot`, `HydroScene.sync`, `MainWindow._after_edit` and the test fixtures `home`, `boxes`, `window`, `open_example`, `item`, `in_dialog`.

## Global Constraints

- `hydrosim/model` and `hydrosim/engine` stay free of Qt.
- Every existing model file opens and gives the same results. `tests/test_model/test_examples.py` pins them.
- A model that uses nothing new is saved exactly as before, as file version 1.
- Water is never created or lost: for every element that holds or divides water, water in equals water out plus change in storage, to a relative 1e-9, for time steps 0.25, 1 and 2.
- Every value is one number (float). Rates are per day, volumes are rate × days.
- An input and an output of the same element never have the same name.
- Changes to a model go through `hydrosim/model/editing.py`, and every edit can be undone.
- Labels and messages are plain sentences for a water engineer. No class names, no "None", no "NaN".
- New icons: `hydrosim/resources/icons/<icon>.svg`, 20 × 20, `currentColor`, line width 1.7, in the style of the existing six.
- Tests never touch the real `~/.hydrosim`.

## Review Focus

Inputs the design implies but does not spell out. Each has a test in the task named.

1. An outlet called `real`, `max`, `2nd`, `storage`, or `Town` and `town` together: refused with a reason, never a wrong number (Tasks 1 and 4).
2. A new element whose dialog is cancelled at once, with empty tables: running the model names the element and what is missing, and nothing crashes (Task 3).
3. A travel time, delay or schedule longer than the whole run (Tasks 2, 6 and 7).
4. Stopping, editing or choosing New during many runs (Task 10).
5. A file with a missing or unknown parameter for a new element: missing ones get their default, unknown ones are ignored (Task 2).

---

### Task 1: Safe formulas

A formula such as `(1).__class__.__base__.__subclasses__()` passes the check today and is run. A crafted model file could run code.

**Files:**
- Modify: `hydrosim/engine/parser.py`
- Test: `tests/test_engine/test_parser.py`

**Interfaces:**
- Produces: `ExpressionParser.validate_syntax(formula) -> list[str]` accepts only numbers, `True`, `False`, names, `Name.name`, the listed operators, and calls by name to `SAFE_FUNCTIONS` without keyword arguments. `ExpressionParser(formula, ids)` raises `ExpressionEvaluationError` with the first problem, so nothing unchecked is ever compiled.
- `A.b` is looked up as the single key `"A.b"`. `_ElementProxy` and `_ElementValue` are removed.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("formula", [
    "(1).__class__", "S.__class__", "S.overflow.real", "__x + 1", "S.pop()", "S(1)", "max(1, 2).real",
    "'a'", "1j", "round(number=1)", "abs", "max + 1", "sum(1)",
])
def test_unsafe_or_meaningless_formulas_are_refused(formula):
    assert ExpressionParser.validate_syntax(formula)
    with pytest.raises(ExpressionEvaluationError):
        ExpressionParser(formula, {})

@pytest.mark.parametrize("formula", ["9**9**9", "floor(9)**floor(9)**floor(9)"])
def test_huge_powers_fail_at_once(formula):
    with pytest.raises(ExpressionEvaluationError):
        ExpressionParser(formula, {}).evaluate({}, 0.0, 1.0)

def test_output_named_like_a_number_attribute():
    assert ExpressionParser("S + S.real", {}).evaluate({"S": 1.0, "S.real": 5.0}, 0.0, 1.0) == 6.0
```

  Also `test_unknown_output_is_an_error`: `"S + S.nope"` with only `S` given raises `ExpressionEvaluationError` whose text contains `S.nope`. Also `test_logic_in_formulas`: with `a = 1.0`, `b = 0.0`, the formulas `a > 0 and b > 0`, `a > 0 or b > 0`, `not b`, `a >= 1` give 0, 1, 1, 1.

- [ ] **Step 2: Run them.** Expected: the refusals fail, and `9**9**9` does not return; run it with `timeout 20`.
- [ ] **Step 3: Implement.** Transform the checked tree before compiling: `Name.name` becomes one `Name` node with the dotted text as id; `a ** b` becomes a call to a helper that works in floats, so that an overflow raises. Names and outputs that start with `__` are refused; a single `_` stays allowed, because element names may start with it. The message for a function name without a call: `"max" is a function and needs brackets`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `fix: formulas cannot reach Python internals`

### Task 2: Field elements, the run, Lag and Running Total

**Files:**
- Create: `hydrosim/model/fields.py`, `hydrosim/model/elements/field_element.py`, `hydrosim/model/elements/lag.py`, `hydrosim/model/elements/running_total.py`
- Modify: `hydrosim/model/base.py`, `hydrosim/model/graph.py`, `hydrosim/model/editing.py`, `hydrosim/model/validator.py`, `hydrosim/model/serialiser.py`, `hydrosim/model/elements/__init__.py`, `hydrosim/model/elements/{timeseries,expression,reservoir}.py`, `hydrosim/engine/runner.py`
- Test: `tests/helpers.py`, `tests/test_elements/test_field_element.py`, `tests/test_elements/test_lag.py`, `tests/test_elements/test_running_total.py` (new)

**Interfaces:**
- Produces, in `fields.py`:

```python
@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str                       # "number" | "integer" | "text" | "choice" | "yes_no" | "formula" | "table"
    default: object = None
    low: float | None = None        # allowed range, limits included
    high: float | None = None
    optional: bool = False          # None is allowed
    options: tuple[tuple[str, str], ...] = ()      # choice: (stored value, label)
    columns: tuple["Field", ...] = ()              # table: rows are lists in this order
    row_labels: tuple[str, ...] = ()               # table with fixed rows, such as the months
    when: tuple[str, tuple] | None = None          # applies only when that field has one of these values
    help: str = ""
```

- `FieldElement(ElementBase)`, the base of all new elements:
  - Class attributes `FIELDS: tuple[Field, ...]`, `CATEGORY: ElementCategory`, `OUTLETS: str | None = None` (key of a table whose first column names outputs).
  - `__init__(name, description="", element_id=None, position=(0.0, 0.0), **parameters)`; each field is an attribute; an unknown parameter is a `TypeError`.
  - `parameters() -> dict` (an independent copy), `set_parameters(values: Mapping) -> None` (replaces the given ones and rebuilds the ports), `applies(field) -> bool`.
  - `validate()` checks kind, range, choices and table rows of fields that apply, then `check() -> list[str]`, which elements override. Messages start with the element's name in quotes, like today's.
  - `to_dict()`, `from_dict()`: `type` is the class name. Missing parameters get their default, unknown ones are ignored.
  - `summary() -> str`: one short line for the canvas, for example `2 days`.
- On `ElementBase`, all doing nothing by default:
  - `prepare_run(run: RunInfo) -> None`, once, before the first run. Time Series, Expression and Reservoir call their own `prepare` here; the runner no longer lists types.
  - `check_run(settings: SimulationSettings) -> list[ValidationError]`, reported with the other errors before a run.
  - `initialise(state) -> None`, now called at the start of each run for every element that takes part in it. An element without any link takes no part: it is neither prepared nor checked, so it cannot stop a run. `state.run` tells which run it is.
  - `READY_AT_START: bool = False` and `start_step(state) -> None`: when true, the outputs are set in `start_step`, before any element computes. Links from such an element never make a loop: `ModelGraph.would_loop` and `_should_add_nx_edge` treat it like a stock, but without the warning that a value arrives one step late.
  - Whole-number fields accept `2.0` and keep it as `2`, table cells included, because an undo state holds every number as a decimal. `2.5` is refused by `validate`.
- `RunInfo(settings, name_to_id, seed=1, run=0)` in `base.py`, frozen, with `dt`, `n_steps`, `date_at(t: float) -> date` and `random(element_id: str) -> numpy.random.Generator` (stream from seed, run and the CRC-32 of the id). `date_at`: with a calendar date, that date plus whole days; otherwise day 0 is 1 January of a year with 365 days, repeated.
- `SimState.run: RunInfo | None = None`, and `SimState.memory: dict[str, object]` for what an element remembers during a run. Nothing from a run is stored on the element itself.
- `SimState.begin_step` remembers the outputs of every element that has `LEVEL_PORTS`, not only of those in `state.storage`. A level kept in `state.memory`, such as the total of a Running Total, would otherwise be read as it is now and not as it stood at the start of the step.
- `hydrosim.model.elements.ELEMENT_TYPES: dict[str, type[ElementBase]]`, used by the serialiser.
- `tests/helpers.py`: `run_element(element, inputs: dict[str, list[float]], dt=1.0, start_date=None) -> dict[str, list[float]]` runs the real `SimulationRunner` with a Time Series (step) per input and a chart per output, and returns every output by name.
- `Lag`: fields `days` (default 1, above 0), `starting_value` (0), `units` (text, `-`). Input `input` (required), output `value`.
- `RunningTotal`: fields `starting_value` (0), `units` (`m3`). Inputs `rate` (required), `reset`. Output `total`, a level.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("days, dt, expected", [
    (2, 1.0, [9, 9, 1, 2, 3]), (1.2, 0.5, [9, 9, 1, 2, 3]), (0.1, 1.0, [9, 1, 2, 3, 4]), (500, 1.0, [9] * 5),
])
def test_lag(days, dt, expected):
    out = run_element(Lag("L", days=days, starting_value=9), {"input": [1, 2, 3, 4, 5]}, dt=dt)
    assert out["value"] == expected

def test_lag_breaks_a_loop():        # X = "L + 1", X linked to L.input, both on a chart
    assert series("X") == [1, 2, 3, 4] and series("L") == [0, 1, 2, 3]
    # and get_warnings() has no FEEDBACK_DELAY

def test_running_total():
    el = RunningTotal("T", starting_value=1)
    assert run_element(el, {"rate": [2, 2, 2, 2]}, dt=0.5)["total"] == [2, 3, 4, 5]
    assert run_element(el, {"rate": [2, 2, 2, 2], "reset": [0, 0, 1, 0]}, dt=0.5)["total"] == [2, 3, 2, 3]
```

  Also:
  - `test_defaults_for_missing_parameters`: `from_dict` of a Lag with `parameters == {"colour": 1}` gives `days == 1` and no `colour`.
  - `test_messages`: a Lag with `days = 0`, `days = float("nan")` and `days = "x"` each give one error that names the element and the label "Delay (days)".
  - `test_loop_message_names_lag`: linking two expressions into a loop raises an error whose text contains "Lag".
  - `test_total_is_read_as_a_level`: X = "T" with a rate of 2 and a start of 1 gives 1, 3, 5 with step 1, while the chart of T gives 3, 5, 7: the same as for a Water Store with the same inflow.
  - `test_two_runs_do_not_disturb_each_other`: one runner after another on the same graph gives identical results.
  - `test_dates`: start 2020-02-28: days 0, 1, 2 are 28 February, 29 February, 1 March. Without a date: days 0, 31, 364, 365 are 1 January, 1 February, 31 December, 1 January.

- [ ] **Step 2: Run them.** Expected: fail, modules missing.
- [ ] **Step 3: Implement.** Order in a step: `state.begin_step()`, then `start_step` of every element that is ready at the start, then the elements in order. Lag keeps its last inputs in `state.memory`; steps = `floor(days / dt + 0.5)`, at least 1. Loop messages (graph, editing, validator) end with "Put a Lag between them to break the loop."
- [ ] **Step 4: Run the full suite.** Expected: all pass, pinned results included.
- [ ] **Step 5: Commit** `feat: field elements, Lag and Running Total`

### Task 3: One catalogue, one dialog, a compact list

**Files:**
- Create: `hydrosim/gui/catalogue.py`, `hydrosim/gui/dialogs/field_dialog.py`, icons `lag.svg`, `running_total.svg`
- Modify: `hydrosim/gui/palette/palette_panel.py`, `hydrosim/gui/canvas/element_item.py`, `hydrosim/gui/dialogs/__init__.py`, `hydrosim/gui/main_window.py`, `hydrosim/model/editing.py`
- Test: `tests/test_gui/test_catalogue.py` (new), `tests/test_model/test_editing.py`

**Interfaces:**
- Produces:
  - `catalogue.Entry(type_name, label, description, group, icon, dialog)`, `catalogue.ENTRIES: tuple[Entry, ...]`, `catalogue.entry(type_name) -> Entry`, `catalogue.GROUPS` = Inputs, Stores, Flows, Formulas and logic, Results. The list, the canvas, the dialogs' headers and the window all read from it; their own tables are removed. Groups: Constant and Time Series in Inputs; Water Store, Reservoir and Running Total in Stores; Lag in Flows; Expression in Formulas and logic; Time History in Results.
  - `FieldForm(QWidget)` draws the fields and works from 300 px wide without a horizontal scroll bar, so that the details panel of the interface refresh can take it over unchanged. `FieldDialog(element, graph, parent)` only puts it in a window, and shows the first problem next to OK, where it is always visible: name, description, then the fields. Labels above, help text below in grey. Numbers in `QDoubleSpinBox` or `QSpinBox`, with the shared helper that keeps a value as it is while its box still shows the rounded form; an optional number has a check box "No limit"; a choice in a `QComboBox`; a table in a `QTableWidget` with Add row and Remove row, except with fixed rows. Fields that do not apply are hidden. Every change checks a copy of the element, shows the first message and disables OK.
  - `editing.set_parameters(graph, element_id: str, values: Mapping) -> list[str]`: raises `EditError` with the first message of `validate()` of a copy and then changes nothing; returns the removed links, worded as in `refresh_links`.
- The canvas shows `summary()` for new elements, where a formula is shown today.
- `MainWindow._on_run` passes the simulation settings to `validate_all`, so that a refusal by `check_run` is shown with its own message before the run, like every other error.
- List rows are 28 px high: icon and label, with the description in the tooltip. Group headings 24 px.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("entry", catalogue.ENTRIES, ids=lambda e: e.type_name)
def test_every_element_from_list_to_file(window, entry, tmp_path):
    ...  # double-click it in the list, cancel its dialog, open the dialog again from the canvas, change the
         # description, press OK if it is enabled, save, open: to_dict of the element is equal; undo twice: canvas empty

@pytest.mark.parametrize("entry", catalogue.ENTRIES, ids=lambda e: e.type_name)
def test_untouched_element_never_crashes_a_run(window, boxes, entry):
    ...  # add it, cancel the dialog, link its first output (if any) to a chart and a Constant to its first input
         # (if any), run: either results, or a message that contains the element's name

def test_catalogue_is_complete():
    assert {e.type_name for e in catalogue.ENTRIES} == set(ELEMENT_TYPES)
    for e in catalogue.ENTRIES:
        assert (ICONS / f"{e.icon}.svg").exists() and e.group in catalogue.GROUPS
```

  Also `test_list_rows_are_compact`: every row is 28 px high and all labels fit in a list 200 px wide. Also `test_dialog_refuses_a_bad_value`: a Lag with 0 days disables OK and shows the message. Also `test_run_refusal_is_shown`: with a `check_run` that refuses, Run shows its message and starts nothing. Also `test_set_parameters_refuses` in `test_editing.py`: the element is unchanged after an `EditError`.

- [ ] **Step 2: Run them.** Expected: fail, module missing.
- [ ] **Step 3: Implement.** New elements get names from `editing.free_name` as before.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: one catalogue and one dialog for new elements`

### Task 4: Sum and Splitter, growing inputs and named outlets

**Files:**
- Create: `hydrosim/model/elements/sum.py`, `hydrosim/model/elements/splitter.py`, icons `sum.svg`, `splitter.svg`
- Modify: `hydrosim/model/base.py`, `hydrosim/model/graph.py`, `hydrosim/model/serialiser.py`, `hydrosim/model/elements/timehistory.py`, `hydrosim/model/elements/field_element.py`, `hydrosim/model/editing.py`, `hydrosim/gui/catalogue.py`
- Test: `tests/test_elements/test_sum.py`, `tests/test_elements/test_splitter.py` (new), `tests/test_model/test_editing.py`

**Interfaces:**
- Produces:
  - `ElementBase.GROWING_INPUT: tuple[str, int] | None`, the prefix and the largest number: `("series_", 8)` for a chart, `("in_", 20)` for Sum. An element may have other inputs beside the growing ones, so every rule looks at the inputs with that prefix only: `close_series_gaps`, the test for a new free input in `add_connection`, and setting the number of inputs, which must leave the others alone. The rules that exist for charts (one free input, no gaps after removing, loading in any order) now go by this and not by type.
  - `FieldElement` with `OUTLETS`: `outlet_names() -> list[str]`. A name must pass `editing.name_problem`'s spelling rules, must not be a word the element uses for its other inputs or outputs, must not end in `_demand`, and must differ from the others even without regard to case. The reason is shown.
  - `editing.set_parameters` keeps the links of every port of a renamed outlet and rewrites `Dam.Town` in formulas. The form knows which row is which, and says so: `set_parameters(graph, element_id, values, rows=None)`, where `rows` gives for each new row the number of the old row it was, or None for an added one. A row that was there before is the same outlet, whatever changed in it. Without `rows`, an outlet that keeps its name is the same one, and one with a new name is a renamed one only if the table has as many rows as before, its row has the same place and the same other values, and the old name is gone. A formula goes on reading the same outlet, or none: if the bare name would stand for another output, the one it stood for is written into the formula, and an open input is linked only to an outlet that the edit adds.
- `Sum`: field `units`. Inputs `in_1`…; output `total`.
- `Splitter`: fields `mode` (`share` "By share", `amount` "By amount"), `outlets` (table: name; number "Share" or "Amount"), `units`. Input `inflow` (required). Outputs: one per outlet, then `remainder`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("mode, outlets, inflow, expected", [
    ("share",  [["A", 0.2], ["B", 0.3]],            100, {"A": 20, "B": 30, "remainder": 50}),
    ("share",  [["A", 0.2], ["B", 0.3]],            -10, {"A": -2, "B": -3, "remainder": -5}),
    ("amount", [["A", 30], ["B", 50], ["C", 40]],   100, {"A": 30, "B": 50, "C": 20, "remainder": 0}),
    ("amount", [["A", 30]],                          45, {"A": 30, "remainder": 15}),
    ("amount", [["A", 30]],                         -10, {"A": 0, "remainder": -10}),
])
def test_splitter(mode, outlets, inflow, expected):
    out = run_element(Splitter("Weir", mode=mode, outlets=outlets), {"inflow": [inflow]})
    assert {k: v[0] for k, v in out.items()} == pytest.approx(expected)

@pytest.mark.parametrize("names", [["2nd"], ["max"], ["a b"], ["remainder"], ["inflow"], ["x_demand"], ["Town", "town"], [""]])
def test_bad_outlet_names(names): ...          # validate() gives one message that contains the name

def test_renaming_an_outlet_keeps_links_and_formulas(): ...
    # Weir.Town linked to a chart and used in X = "Weir.Town * 2"; Town becomes City:
    # both links stay, X.formula == "Weir.City * 2", set_parameters returned []

def test_removing_an_outlet_removes_its_links(): ...   # returned ["Weir.Town → Chart_1", "Weir.Town → X"]
```

  Also: shares of 0.7 and 0.4 are refused, three shares of 1/3 are accepted; Sum of 3 links gives their sum, always shows one free input, stops at 20, and closes the gap when the first link is removed; an outlet called `real` works in `"Weir + Weir.real"`; a file with 5 links to a Sum opens with its links in any order.

- [ ] **Step 2: Run them.** Expected: fail, modules missing.
- [ ] **Step 3: Implement.** Negative shares are refused by `low=0`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: Sum and Splitter`

### Task 5: Allocator and Pool

**Files:**
- Create: `hydrosim/model/allocation.py`, `hydrosim/model/elements/allocator.py`, `hydrosim/model/elements/pool.py`, icons `allocator.svg`, `pool.svg`
- Modify: `hydrosim/gui/catalogue.py`, `hydrosim/engine/runner.py` (balance log), `hydrosim/gui/simulation_thread.py` (balance log)
- Test: `tests/test_model/test_allocation.py`, `tests/test_elements/test_allocator.py`, `tests/test_elements/test_pool.py` (new)

**Interfaces:**
- Produces: `allocate(available: float, requests: Sequence[tuple[float, float]], proportional: bool = False) -> list[float]`, each request being (priority, amount).
- `Allocator`: fields `demands` (table: name; priority, whole number, default 1; demand, default 0, "Used when nothing is linked"), `sharing` (`equal` "Equal amounts", `proportional` "In proportion to demand"), `units`. Inputs `supply` (required), `<name>_demand`. Outputs: one per row, `unused`, `unmet`.
- `Pool`: fields `initial`, `lower` (0), `upper` (optional), `outlets` (as `demands`), `sharing`, `units`. Inputs `inflow_1`…, `<name>_demand`. Outputs `storage` (a level), one per outlet, `overflow`, `unmet`. The checks on limits are those of Water Store.

- [ ] **Step 1: Write the failing tests**

```python
P = [(1, 75), (2, 20), (2, 10), (2, 5)]
@pytest.mark.parametrize("available, requests, proportional, expected", [
    (100, P, False, [75, 10, 10, 5]), (100, P, True, [75, 100/7, 50/7, 25/7]),       # GoldSim's own example
    (200, P, False, [75, 20, 10, 5]), (0, P, False, [0] * 4), (-5, P, True, [0] * 4),
    (10, [(1, 0), (1, 0)], True, [0, 0]), (10, [(1, -4), (1, 6)], False, [0, 6]), (10, [], False, []),
])
def test_allocate(available, requests, proportional, expected):
    assert allocate(available, requests, proportional) == pytest.approx(expected)

def test_allocate_properties():          # 500 random cases, seed 1: nobody gets more than asked, the total is
    ...                                  # min(available, asked), a lower priority gets water only when higher ones are full

def pool(**kw):
    return Pool("Dam", outlets=[["Town", 1, 40], ["Farm", 2, 50]], **kw)

@pytest.mark.parametrize("kw, dt, inflows, expected", [
    (dict(initial=50, lower=10), 1.0, (20, 10), dict(storage=[10, 10], Town=[40, 30], Farm=[30, 0], unmet=[20, 60], overflow=[0, 0])),
    (dict(initial=50, lower=10), 0.5, (20, 10), dict(storage=[20, 10], Town=[40, 40], Farm=[50, 10], unmet=[0, 40], overflow=[0, 0])),
    (dict(initial=95, upper=100), 1.0, (100, 20), dict(storage=[100, 100], Town=[40, 40], Farm=[50, 50], unmet=[0, 0], overflow=[25, 30])),
])
def test_pool(kw, dt, inflows, expected): ...     # two steps with constant inflows
```

  Also:
  - `test_pool_keeps_every_drop`, for steps 0.25, 1 and 2 and 50 random models each (seed 1): change in storage equals (inflows − deliveries − overflow) × dt in every step.
  - `test_linked_demand_replaces_the_number` for both elements.
  - `test_inflows_grow_beside_demands`: with `Town_demand` not linked, linking `inflow_1` shows `inflow_2`; removing the first of three inflow links closes the gap; the link to `Town_demand` stays through both.
  - `test_renaming_an_outlet_keeps_its_demand`: `Town` becomes `City` through `set_parameters`; the links of `Town` and of `Town_demand` both stay.
  - `test_pool_level_and_flows`: a formula reading `Dam` gets the storage at the start of the step, one reading `Dam.Town` gets this step's delivery, as with Water Store.
  - `test_pool_in_a_loop`: an outlet that returns to an inflow through a formula runs, with the one-step-late warning.

- [ ] **Step 2: Run them.** Expected: fail, modules missing.
- [ ] **Step 3: Implement.** Available rate = (storage − lower) / dt + inflows, not below 0. Equal sharing: go through a priority's requests from smallest to largest, each getting the smaller of its request and what is left divided by the number still waiting. The run log reports the water balance of Pool like that of Water Store.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: Allocator and Pool share water by priority`

### Task 6: Routing

**Files:**
- Create: `hydrosim/model/elements/routing.py`, icon `routing.svg`
- Modify: `hydrosim/gui/catalogue.py`
- Test: `tests/test_elements/test_routing.py` (new)

**Interfaces:**
- Produces:
  - `delay_weights(days, dt, n)`, `cascade_weights(days, count, dt, n)`, `muskingum_weights(days, x, dt, n)`, each `-> numpy.ndarray` of length n: the share of one step's inflow that leaves 0, 1, 2 … steps later.
  - `Routing`: fields `method` (`delay` "Delay", `reservoirs` "Reservoirs in series", `muskingum` "Muskingum", `unit_hydrograph` "Unit hydrograph"), `days` (default 1, from 0; for the first three), `count` (1 to 50, default 2; reservoirs), `x` (0 to 0.5, default 0.2; Muskingum), `shares` (table with one column; unit hydrograph), `starting_flow` (0), `units`. Input `inflow` (required). Outputs `outflow`, `in_transit` (a level).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("weights, start", [
    (delay_weights(2.5, 1, 400), [0, 0, .5, .5]),
    (cascade_weights(3, 2, 1, 400), [.053668, .210649, .229709, .180346]),
    (muskingum_weights(2, .2, 1, 400), [.047619, .453515, .237555, .124434]),
])
def test_weights(weights, start):
    assert weights[:4] == pytest.approx(start, abs=1e-6)
    assert weights.sum() == pytest.approx(1) and weights.min() > -1e-9

@pytest.mark.parametrize("dt", [0.25, 1, 2])
@pytest.mark.parametrize("make", [lambda dt, n: delay_weights(5.3, dt, n), lambda dt, n: cascade_weights(5.3, 3, dt, n)])
def test_mean_delay_is_the_travel_time(make, dt):
    w = make(dt, 2000)
    assert (w * np.arange(2000)).sum() * dt == pytest.approx(5.3)
```

  Also:
  - `test_methods_in_a_run`: inflow 10 for one step, then 0: outflow is 10 × the weights, for each method; shares 1, 2, 1 give 2.5, 5, 2.5.
  - `test_nothing_is_lost`: random inflow, all methods, steps 0.25, 1 and 2: in − out = change of `in_transit` in every step. After a long dry time `in_transit` is 0 to within 1e-6.
  - `test_starting_flow`: with inflow equal to the starting flow, the outflow never changes. At the start `in_transit` is starting flow × travel time.
  - `test_travel_time_longer_than_the_run`: `days = 500` in a run of 10 steps: outflow is the starting flow, `in_transit` holds the rest.
  - `test_muskingum_step_limits`: K = 2, X = 0.2 allows steps from 0.8 to 3.2 days; 0.5 and 4 are refused by `check_run` with a message that contains `0.8` and `3.2`; 0.8 and 3.2 are accepted.
  - `test_shares_must_make_sense`: no rows, a negative share and all zeros are each refused.
  - `test_zero_travel_time`: outflow equals inflow.

- [ ] **Step 2: Run them.** Expected: fail, module missing.
- [ ] **Step 3: Implement.**

```python
def cascade_weights(days, count, dt, n):          # exact for a flow that is steady within a step
    k = days / count
    def area(x):                                  # integral of the S-curve from 0 to x
        x = np.maximum(x, 0.0)
        return x * gammainc(count, x / k) - count * k * gammainc(count + 1, x / k)
    j = np.arange(n) * dt
    return (area(j + dt) - 2 * area(j) + area(j - dt)) / dt
```

  Muskingum: D = 2K(1−X) + dt, C0 = (dt − 2KX)/D, C1 = (dt + 2KX)/D, C2 = (2K(1−X) − dt)/D; weights C0, C0·C2 + C1, then each C2 times the one before. In a run, each step's inflow × weights is added to a list of coming outflows; `in_transit` follows from the balance. The weights are as long as the run; what would leave later stays in transit. Zero travel time is a delay of 0 for the first two methods and refused for Muskingum.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: Routing with four methods`

### Task 7: Lookup Table and Schedule

**Files:**
- Create: `hydrosim/model/elements/lookup_table.py`, `hydrosim/model/elements/schedule.py`, icons `lookup_table.svg`, `schedule.svg`
- Modify: `hydrosim/gui/catalogue.py`
- Test: `tests/test_elements/test_lookup_table.py`, `tests/test_elements/test_schedule.py` (new)

**Interfaces:**
- `run_element` in `tests/helpers.py` gets `steps: int | None = None`, for elements without inputs; with inputs, their length counts.
- `LookupTable`: fields `read_with` (`input` "A linked value", `month` "The month (1 to 12)", `day_of_year` "The day of the year (1 to 366)", `elapsed` "Days since the start"), `points` (table: "Read at", "Value"), `between` (`line` "Straight line", `previous` "Previous value"), `outside` (`hold` "Hold the end value", `extend` "Continue the line"; only with `line`), `units`. Input `input`, required, exists only with `read_with = input`. Output `value`.
- `Schedule`: fields `amount` (1), `other` (0, "Value at other times"), `first_day` (0), `lasts` (1, above 0), `repeats` (yes/no, no), `every` (7, above 0; when it repeats), `times` (whole number, optional "No limit"; when it repeats), `units`. No inputs. Outputs `value`, `on`, `count`.

- [ ] **Step 1: Write the failing tests**

```python
T = [[10, 100], [0, 0], [20, 150]]              # any order
@pytest.mark.parametrize("between, outside, x, y", [
    ("line", "hold", 5, 50), ("line", "hold", 15, 125), ("line", "hold", 25, 150), ("line", "hold", -2, 0),
    ("line", "extend", 25, 175), ("line", "extend", -2, -20), ("line", "hold", 10, 100),
    ("previous", "hold", 19.9, 100), ("previous", "hold", 20, 150), ("previous", "hold", -2, 0), ("previous", "hold", 99, 150),
])
def test_lookup(between, outside, x, y): ...

@pytest.mark.parametrize("kw, dt, value, on, count", [
    (dict(amount=10, first_day=2, lasts=3), 1, [0, 0, 10, 10, 10, 0], [0, 0, 1, 1, 1, 0], [0, 0, 1, 1, 1, 1]),
    (dict(amount=10, first_day=2, lasts=3), 2, [0, 10, 5, 0], [0, 1, 1, 0], [0, 1, 1, 1]),
    (dict(amount=10, other=4, first_day=1, lasts=1), 2, [7, 4], [1, 0], [1, 1]),
    (dict(amount=5, first_day=0, lasts=1, repeats=True, every=3, times=2), 1, [5, 0, 0, 5, 0, 0, 0], [1, 0, 0, 1, 0, 0, 0], [1, 1, 1, 2, 2, 2, 2]),
])
def test_schedule(kw, dt, value, on, count): ...
```

  Also: `test_month_and_day` (start 2020-02-28, one point per month: 2, 2, 3; day of the year 59, 60, 61; without a date day 31 reads month 2); no points, two points read at the same place, and `extend` with one point are refused; one point gives a constant; `test_volume_does_not_depend_on_the_step`: for steps 0.25, 0.5, 1, 2, 3 and a run of 60 days, the sum of value × dt is the same to 1e-9, for once and for every 7 days; `lasts` longer than `every` is refused; a first day after the end of the run gives `other` throughout.

- [ ] **Step 2: Run them.** Expected: fail, modules missing.
- [ ] **Step 3: Implement.** Changing `read_with` in the dialog removes the link to `input` and says so. `value` = other + (amount − other) × share of the step that is covered. `count` = events begun by the end of the step.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: Lookup Table and Schedule`

### Task 8: Selector, Switch and Peak

**Files:**
- Create: `hydrosim/model/elements/selector.py`, `hydrosim/model/elements/switch.py`, `hydrosim/model/elements/peak.py`, icons `selector.svg`, `switch.svg`, `peak.svg`
- Modify: `hydrosim/model/base.py`, `hydrosim/model/editing.py`, `hydrosim/model/graph.py`, `hydrosim/model/validator.py`, `hydrosim/gui/dialogs/field_dialog.py`, `hydrosim/gui/catalogue.py`
- Test: `tests/test_elements/test_selector.py`, `tests/test_elements/test_switch.py`, `tests/test_elements/test_peak.py` (new), `tests/test_model/test_editing.py`

**Interfaces:**
- Produces: `ElementBase.formulas() -> list[str]` (empty by default) and `set_formulas(texts: list[str]) -> None`, in a fixed order. Renaming, linking, loops, unknown names and removing inputs go by these and not by the Expression type. `editing.formula_problem` is also used by `set_parameters` for every formula of the element.
- `Selector`: fields `cases` (table: "If", "Then", both formulas), `otherwise` (formula, `0`), `units`. One required input per name used, as in Expression. Output `value`.
- `Switch`: fields `turns_on` (`above` "When the level is at or above", `below` "When the level is at or below"), `on_at` (1), `off_at` (0), `on_at_start` (yes/no, no). Input `level` (required). Outputs `on`, `starts`, `days_on`, `first_on`.
- `Peak`: fields `keep` (`highest`, `lowest`), `units`. Inputs `input` (required), `reset`. Outputs `value`, `time`.

- [ ] **Step 1: Write the failing tests**

```python
CASES = [["Storage < 20", "0"], ["Storage < 50 and Rain > 0", "Rain * 2"]]
@pytest.mark.parametrize("storage, rain, expected", [(10, 5, 0), (30, 5, 10), (30, 0, 10.5), (90, 5, 10.5)])
def test_selector(storage, rain, expected): ...            # otherwise "10.5"

def test_switch_above():
    out = run_element(Switch("P", on_at=80, off_at=40), {"level": [50, 80, 60, 40, 39, 85]})
    assert out == {"on": [0, 1, 1, 1, 0, 1], "starts": [0, 1, 1, 1, 1, 2], "days_on": [0, 1, 2, 3, 3, 4], "first_on": [-1, 1, 1, 1, 1, 1]}

def test_switch_below():                                   # a filling pump
    assert run_element(Switch("P", turns_on="below", on_at=20, off_at=60), {"level": [50, 20, 40, 60, 61]})["on"] == [0, 1, 1, 1, 0]

def test_peak():
    assert run_element(Peak("M"), {"input": [3, 1, 5, 5]}) == {"value": [3, 3, 5, 5], "time": [0, 0, 2, 2]}
    assert run_element(Peak("M", keep="lowest"), {"input": [3, 1, 5, 2]})["value"] == [3, 1, 1, 1]
    assert run_element(Peak("M"), {"input": [3, 1, 5, 2], "reset": [0, 0, 0, 1]}) == {"value": [3, 3, 5, 2], "time": [0, 0, 2, 3]}
```

  Also:
  - Only the chosen formula is worked out: `[["x > 0", "log(x)"]]`, otherwise `5`, with x = 0, gives 5 and logs nothing.
  - `editing` with a Selector: renaming `Storage` rewrites every formula and keeps the links; a name added in a formula is linked by itself; a syntax error in one row is refused with the row number in the message; a loop is refused; deleting `Rain` leaves the text and an unlinked input, and the model check names `Rain`.
  - Switch: `off_at` above `on_at` with `above`, and below it with `below`, are refused with both numbers in the message; equal levels are allowed; `on_at_start` with level 60 stays on, `starts` 0, `first_on` 0.
  - A pump filling a store that it watches (store → Switch → formula → store inflow) runs without a loop.

- [ ] **Step 2: Run them.** Expected: fail, modules missing.
- [ ] **Step 3: Implement.** In the dialog, formula fields complete element names as the Expression dialog does.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: Selector, Switch and Peak`

### Task 9: Random Value and Rain Generator

**Files:**
- Create: `hydrosim/model/elements/random_value.py`, `hydrosim/model/elements/rain_generator.py`, icons `random_value.svg`, `rain_generator.svg`
- Modify: `hydrosim/model/base.py`, `hydrosim/gui/catalogue.py`
- Test: `tests/test_elements/test_random_value.py`, `tests/test_elements/test_rain_generator.py` (new)

**Interfaces:**
- Consumes: `RunInfo.random`, `RunInfo.date_at`.
- Produces: `ElementBase.USES_RANDOM: bool = False`, true for these two.
- `RandomValue`: fields `distribution` (`uniform`, `triangular`, `normal`, `lognormal`, `exponential`, `gamma`, `gumbel`, `pearson3`, `yes_no`, `table`), `low`, `likely`, `high`, `mean`, `sd`, `skew`, `chance`, `values` (table: value; weight, default 1), `drawn` (`once` "Once per run", `step` "Every step"), `lowest` and `highest` (optional; not for the last two), `units`. Each distribution shows only its own fields. No inputs. Output `value`.
- `RainGenerator`: fields `months` (12 fixed rows: chance of rain after a dry day 0.2, after a wet day 0.6, mean rain on a wet day 8), `shape` (0.75, above 0), `units` (`mm/day`). Output `value`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("kw, mean, sd", [
    (dict(distribution="uniform", low=2, high=6), 4, 1.154701), (dict(distribution="triangular", low=0, likely=3, high=9), 4, 1.870829),
    (dict(distribution="normal", mean=10, sd=4), 10, 4), (dict(distribution="lognormal", mean=10, sd=4), 10, 4),
    (dict(distribution="exponential", mean=10), 10, 10), (dict(distribution="gamma", mean=10, sd=4), 10, 4),
    (dict(distribution="gumbel", mean=10, sd=4), 10, 4), (dict(distribution="pearson3", mean=10, sd=4, skew=1.2), 10, 4),
    (dict(distribution="yes_no", chance=0.3), 0.3, 0.458258), (dict(distribution="table", values=[[1, 1], [5, 3]]), 4, 1.732051),
])
def test_mean_and_spread(kw, mean, sd):          # 100,000 steps, seed 1; within 2 % of sd for the mean and 3 % for sd
    ...
```

  Also:
  - `once` gives one value for the whole run; two runs with the same seed are equal, another seed differs, and adding a second Random Value does not change the first.
  - Normal 10, 4 cut to 5 to 12: all values lie inside, fewer than 0.1 % within 0.001 of a limit, and the mean equals that of `scipy.stats.truncnorm` to 1 %.
  - Refused with a reason: lowest not below highest; a cut that leaves nothing (normal 0, 1 from 50 to 60); mean 0 for log-normal, exponential and gamma; likely outside low to high; no rows; all weights 0; chance 1.2.
  - Rain, 100,000 days with the default rows: a third of the days are wet (± 0.01), rain follows a wet day with chance 0.6 (± 0.01), mean 2.667 (± 3 %). With January all 0 there is no rain in January and there is in February. With step 0.25 each day's four values are equal, and with step 2 each value is the mean of the two days made with step 1.

- [ ] **Step 2: Run them.** Expected: fail, modules missing.
- [ ] **Step 3: Implement.** All values of a run are made in `initialise` with numpy and kept in `state.memory`. Cutting: draw uniformly between the chances of the two limits and use the inverse distribution. Log-normal from mean m and sd s: variance of the logarithm ln(1 + s²/m²). Gumbel: scale s√6/π, location m − 0.5772156649 × scale. Whether the first day is wet: chance a / (1 + a − b).
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: Random Value and Rain Generator`

### Task 10: Many runs

**Files:**
- Modify: `hydrosim/model/base.py`, `hydrosim/engine/runner.py`, `hydrosim/engine/results.py`, `hydrosim/model/serialiser.py`, `hydrosim/gui/dialogs/sim_settings_dialog.py`, `hydrosim/gui/simulation_thread.py`, `hydrosim/gui/main_window.py`
- Test: `tests/test_engine/test_many_runs.py`, `tests/test_gui/test_many_runs.py` (new), `tests/test_model/test_serialiser.py`

**Interfaces:**
- Produces:
  - `SimulationSettings.runs: int = 1` (1 to 1,000) and `seed: int = 1` (0 to 999,999,999). Both are still whole numbers after an undo.
  - `ResultsStore(timesteps, tracked, element_names, runs=1)`, with `runs`, `begin_run(index)`, `get_runs(element_id, port) -> ndarray` of shape (runs, steps), `get_band(element_id, port) -> tuple[ndarray, ndarray] | None` (5th and 95th percentile per step; `None` for one run). `get_series` gives the median per step when there are several runs. `export_dataframe` adds `<name>_p5` and `<name>_p95` then.
  - The file holds `runs` and `seed` in `simulation_settings` only when they are not 1. `file_format_version` is `"2"` when they are written or when an element is not one of the original six, else `"1"`. `CURRENT_FORMAT_VERSION = "2"`.
  - The run settings dialog has "Number of runs" and "Random seed", with the note "Only used when the model has a Random Value or Rain Generator."

- [ ] **Step 1: Write the failing tests**

  - `test_runs_differ_and_repeat`: 50 runs of a store fed by a Random Value: `get_runs` has shape (50, steps), rows differ, a second run of the same model gives identical arrays, and run 0 equals the result with `runs = 1`.
  - `test_median_and_band`: a Random Value uniform from 0 to 1, once, 1,000 runs: median 0.5, band 0.05 and 0.95, each ± 0.03, and `np.median(get_runs, axis=0)` equals `get_series`.
  - `test_without_random_elements_one_run_is_made`: `runs = 100` on the Hawkesbury example gives `results.runs == 1`, the pinned results, and one log line that says why.
  - `test_stores_start_fresh_in_every_run`: a deterministic store next to a random element has equal rows.
  - `test_too_many_values`: runs × steps × series above 50,000,000 is refused before starting, with the three numbers in the message.
  - `test_file_version`: the three examples save as version 1 with the same keys as today; adding a Sum, or 2 runs, gives version 2; a version 1 file opens; a version 3 file raises `VersionMismatchError`.
  - In the window: Stop during 1,000 runs ends within 2 seconds and leaves the results of the run before it, with their banner if they are out of date (`_on_run` therefore clears old results only when new ones arrive); New during the runs shows nothing of the old model; the progress bar never goes back; changing the number of runs marks results as out of date and can be undone.

- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Implement.** `prepare_run` is called once. Each run gets a new `SimState`, whose `run` holds its number, and calls `initialise`. The balance lines in the log are written for a single run only. Progress counts all steps of all runs. Medians and bands are worked out once, after the last run.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: many runs with random inputs`

### Task 11: Range in charts, and statistics

**Files:**
- Create: `hydrosim/engine/statistics.py`
- Modify: `hydrosim/gui/results/hydrograph_widget.py`
- Test: `tests/test_engine/test_statistics.py`, `tests/test_gui/test_statistics_view.py` (new)

**Interfaces:**
- Consumes: `ResultsStore.get_runs`, `get_band`.
- Produces: `summarise(runs: ndarray, dt: float) -> dict[str, tuple[float, float | None, float | None]]` with the keys `Lowest`, `Highest`, `Mean`, `Last`, `Total`: the value for one run, or the median, 5th and 95th percentile of that value over the runs. `Total` is the sum × dt.
- The chart window has three views: Chart, Table, Statistics. Statistics has one row per shown series and one column per key; with several runs a cell reads `82.1 (71.0 to 97.3)`. Total is shown only for outputs whose units end in `/day` and is left empty otherwise, because adding up a volume, a level or a flow in m³/s day by day means nothing.

- [ ] **Step 1: Write the failing tests**

```python
def test_summarise():
    one = summarise(np.array([[1.0, 4.0, 1.0]]), 0.5)
    assert one == {"Lowest": (1, None, None), "Highest": (4, None, None), "Mean": (2, None, None), "Last": (1, None, None), "Total": (3, None, None)}
    many = summarise(np.arange(101.0)[:, None] * [1, 2], 1.0)       # run k is [k, 2k]
    assert many["Highest"] == (100, 10, 190) and many["Total"] == (150, 15, 285)
```

  In the window: with 20 runs the chart has a filled band per series and the legend says "median of 20 runs"; with one run neither; hiding a series hides its band and its row; the statistics follow a new run; Total is filled for `mm/day` and `m3/day` and empty for `m3`, `m` and `m3/s`; the texts on the page fit their columns at the window's smallest size; the statistics can be copied like the table.

- [ ] **Step 2: Run them.** Expected: fail.
- [ ] **Step 3: Implement.** Use `SeriesConfig.unc_low` and `unc_high`, which exist for this.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: range of the runs in charts, and a statistics view`

### Task 12: Example, guide and a check in the real window

**Files:**
- Create: `hydrosim/resources/examples/water_supply_system.hydrosim`, `docs/elements.md`
- Modify: `README.md` (elements), `tests/test_model/test_random_edits.py`, `tests/test_model/test_examples.py`, `docs/superpowers/specs/2026-12-24-goldsim-elements-design.md` (status), `docs/superpowers/specs/2026-12-24-interface-refresh-design.md` (Build tab: the five groups)
- Test: `tests/test_model/test_example_supply_system.py` (new)

**Interfaces:**
- The example, 365 days from 2020-07-01, 100 runs, seed 1, with every element at a position of its own (columns at least 260 px apart, rows at least 200 px, no overlap): Rain Generator → runoff formula → Routing → Sum with a spring (Constant) → Pool `Dam` with outlets `Town`, `Farm` and `River`. The town's demand comes from a Lookup Table by month, the farm's from a Selector that cuts it when the dam is low. A Switch starts a borehole when the dam is low; its water goes to the Sum. A Splitter divides the town's water into `Houses` and `Industry`. A Running Total adds up the shortage. Charts for storage and for deliveries.

- [ ] **Step 1: Write the failing tests.** The example opens without repairs, validates without errors or loop warnings, and runs; in every run and step the water going into the system equals what leaves it plus the change of water in the dam and the reach (relative 1e-9); the median storage on the last day and the median total shortage are pinned. Random edits add new elements too and call `set_parameters`, for the same 200 seeds.
- [ ] **Step 2: Run them.** Expected: fail, file missing.
- [ ] **Step 3: Make the example and write `docs/elements.md`:** for each of the twenty elements what it is for, its GoldSim counterpart, inputs, outputs, the rule in words, and one small worked example whose numbers come from a test; then the words that can be used in formulas; then many runs. The README gets a table of all elements with a link to the guide.
- [ ] **Step 4: Run the full suite.** Expected: all pass. A failing seed is a real fault: fix the cause.
- [ ] **Step 5: Check in the real window** (not `offscreen`), with a stand-in home folder: open the example, look at the canvas, the list and each of the fourteen dialogs, run, look at the chart, table and statistics, undo and redo an outlet's name. Save screenshots outside the repository. Fix what is wrong, with a test where one can catch it.
- [ ] **Step 6: Commit** `docs: guide to the elements, and an example that uses them`
