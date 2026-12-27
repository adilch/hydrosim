# Safe Editing and Undo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No edit in HydroSim loses work or damages a file, and every edit can be undone.

**Architecture:** Edits move out of the window and dialogs into `hydrosim/model/editing.py`, which has no Qt code. After each edit the window takes a text snapshot of the model. Undo, "unsaved" and "results out of date" all come from comparing snapshots. The canvas is brought in line with the model by one function, `HydroScene.sync(graph)`.

**Tech Stack:** Python 3.11 to 3.14, PyQt6, networkx, pydantic, pytest, pytest-qt.

**Spec:** `docs/superpowers/specs/2026-12-24-interface-refresh-design.md`, stage 1 (section 1 and "What is wrong today"). The look of the app does not change in this stage.

## Global Constraints

- PyQt6 and the current dependencies only. Python 3.11 to 3.14.
- `hydrosim/engine` is not changed, except for problem 8 (Task 2). `hydrosim/model` stays free of Qt.
- The file format is unchanged.
- Every existing model file opens and gives the same results as before, except formulas affected by problem 8.
- Every current keyboard shortcut stays. Ctrl+D remains debug mode.
- 100 undo steps.
- No confirmation question when deleting.
- Messages are plain sentences. They name elements and say what happened.
- Tests never touch the real `~/.hydrosim`.

**Not in this stage:** copy, paste and tidy up, which arrive with their buttons in stages 2 and 3; the "too short" warning and the log opening itself (stage 2); examples opening as copies (stage 5).

**Added while planning,** both reproduced in the running window: opening a file from the Recent list discards unsaved work without asking (Task 10), and New or Open during a run attaches the old model's results to the new one (Task 9).

## Review Focus

Each line has its test in the task named.

1. **Editing while a run is going:** the run uses the model as it was at the start, and its results are then shown as out of date (Task 9).
2. **Names that contain each other, differ in case, or match a function:** renaming `Rain` leaves `Rainfall` alone and changes `rain`; renaming `Max` leaves `max(` alone (Task 4).
3. **Adding an element after deleting one:** the new element gets a name that nobody else has and no formula still mentions, so it is never linked by accident (Task 5).
4. **A save that fails part-way:** the old file is still complete (Task 10).
5. **Double-clicking a chart added after the last run:** its settings open, not an error about missing results (Task 9).

## Before you start

The timing fix is in the working folder on `fix/store-timing`, not committed. The user's go-ahead for this plan covers these local commits. Nothing is pushed.

- [ ] Commit the timing fix there: the nine changed files and `tests/test_engine/test_store_timing.py`. Leave `sampleWaterBalance.pdf` out of every commit; it is the user's.
- [ ] Commit `docs/superpowers/` (this plan, the design and its picture).
- [ ] Create `feat/safe-editing` from there.
- [ ] Run `QT_QPA_PLATFORM=offscreen python -m pytest tests -q -p no:cacheprovider`. Expected: 256 passed. This is "the full suite" below. The environment needs the project installed (`pip install -e .`) with `pytest` and `pytest-qt`.

## File Structure

| File | Responsibility |
|---|---|
| `hydrosim/model/editing.py` (new) | The rules for changing a model |
| `hydrosim/model/snapshot.py` (new) | A model as text, and back |
| `hydrosim/model/history.py` (new) | The undo list |
| `hydrosim/model/graph.py` | Basic operations: correct rename, no gaps in chart inputs, loop check |
| `hydrosim/model/serialiser.py` | Opening damaged files, saving safely |
| `hydrosim/gui/canvas/scene.py`, `view.py`, `element_item.py` | `sync`, delete and move signals |
| `hydrosim/gui/main_window.py` | Edit menu, history, results state, files |
| `hydrosim/gui/dialogs/*.py` | `apply_changes` uses `editing` |
| `tests/test_gui/` (new) | First tests of the window |

---

### Task 1: Pin the results of the example models

**Files:**
- Test: `tests/test_model/test_examples.py` (new)

**Interfaces:**
- Produces: `EXAMPLES: dict[Path, dict[tuple[str, str], tuple[float, float]]]`, imported by Task 6.

- [ ] **Step 1: Write the test**

```python
ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = {   # (element, output): (sum over the run, last value), from before this work
    ROOT / "Hawkesbury_Water_Balance_2020.hydrosim": {
        ("SoilMoisture", "storage"): (70834.925, 200.0),
        ("SoilMoisture", "overflow"): (443.9, 0.29),
        ("ShallowGroundwater", "storage"): (37490.255, 63.24),
        ("Daily_Rainfall", "value"): (998.0, 5.8),
    },
    ROOT / "BlueMountains_Reservoir_2020.hydrosim": {
        ("BlueReservoir", "volume"): (17537882811.710571, 49969190.0),
        ("BlueReservoir", "overflow"): (68215447.156035, 0.0),
        ("BlueReservoir", "level"): (78288.319303, 214.991197),
        ("Daily_Rainfall", "value"): (1562.1, 0.0),
    },
    ROOT / "hydrosim/resources/examples/simple_water_balance.hydrosim": {
        ("SoilMoisture", "storage"): (52885.8, 150.0),
    },
}

@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_example_results_are_unchanged(path):
    graph, settings, _ = ModelSerialiser.load(path)
    results = SimulationRunner(graph, settings).run()
    for (name, port), (total, last) in EXAMPLES[path].items():
        series = results.get_series_by_name(name, port)
        assert series.sum() == pytest.approx(total, rel=1e-8)
        assert series[-1] == pytest.approx(last, rel=1e-6, abs=1e-9)
```

- [ ] **Step 2: Run it.** Expected: 3 passed. It pins today's behaviour, so it passes at once. To prove it can fail, change one number, see it fail, and change it back.
- [ ] **Step 3: Commit** `test: pin the results of the example models`

### Task 2: A store's bare name and its outputs in one formula

**Files:**
- Modify: `hydrosim/engine/parser.py:58-103`
- Test: `tests/test_engine/test_parser.py`

**Interfaces:**
- Produces: no new names. `S - S.overflow` evaluates.

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.parametrize("formula, expected", [
    ("S - S.overflow", 97.0), ("S.overflow + S", 103.0), ("max(S, S.storage) * 2", 200.0), ("-S", -100.0),
])
def test_bare_name_and_dotted_name_together(formula, expected):
    values = {"S": 100.0, "S.overflow": 3.0, "S.storage": 100.0}
    assert ExpressionParser(formula, {}).evaluate(values, 0.0, 1.0) == expected
```

- [ ] **Step 2: Run it.** Expected: all four fail, with "unsupported operand", "not supported between" or "bad operand type".
- [ ] **Step 3: Implement.** Add `class _ElementValue(float)`, a number that also answers `.port` the way `_ElementProxy` does. In `_build_local_ns` use it when the prefix is itself a key of `input_values`; otherwise keep `_ElementProxy`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `fix: allow S and S.overflow in the same formula`

### Task 3: Chart inputs without gaps, damaged files that open

Removing a chart's first link today leaves only `series_2`, and such a file cannot be reopened. That could not happen while links could not be deleted; after Task 8 it could.

**Files:**
- Modify: `hydrosim/model/elements/timehistory.py`, `hydrosim/model/graph.py:199-214`, `hydrosim/model/serialiser.py:103-116,165-270`
- Test: `tests/test_model/test_graph.py`, `tests/test_model/test_serialiser.py`

**Interfaces:**
- Produces:
  - `TimeHistoryResult.set_series_count(n: int) -> None`: inputs become `series_1` to `series_n`, with 1 ≤ n ≤ 8; only `series_1` is required.
  - `ModelGraph.remove_connection` renumbers the remaining links of a chart from 1, in their old order, and leaves one free input (none when 8 are used).
  - `ModelSerialiser.load(filepath, repairs: list[str] | None = None)` and `from_dict(data, repairs=None)`. With a list, links to inputs, outputs or elements that do not exist are left out and described there as `"RunoffCoeff.value → RunoffRate.RunoffCoeff"`, with `(missing element)` for an unknown id. Without one they raise `ModelFileError`, as today. Any other fault, such as a loop, raises in both cases.

- [ ] **Step 1: Write the failing tests**

```python
def test_removing_first_chart_link_closes_the_gap():   # test_graph.py; a, b, c are Constants, h a chart
    ...  # link a, b, c to series_1, series_2, series_3
    g.remove_connection(link_a.id)
    assert {l.from_element_id: l.to_port_name for l in g.get_connections_to(h.id)} == {b.id: "series_1", c.id: "series_2"}
    assert list(h.input_ports) == ["series_1", "series_2", "series_3"]

def test_chart_links_load_in_any_order_and_without_gaps():   # test_serialiser.py
    ...  # data = to_dict of a chart with links to series_1 and series_2
    data["connections"].reverse()
    graph, _, _ = ModelSerialiser.from_dict(data)
    assert len(graph.connections) == 2
    data["connections"] = [c for c in data["connections"] if c["to_port_name"] == "series_2"]
    graph, _, _ = ModelSerialiser.from_dict(data)
    assert [c.to_port_name for c in graph.connections.values()] == ["series_1"]

@pytest.mark.parametrize("change", [{"to_port_name": "gone"}, {"from_port_name": "gone"}, {"from_element_id": "gone"}])
def test_link_to_something_missing(change):
    ...  # data = to_dict of a model with 3 links
    data["connections"][0].update(change)
    with pytest.raises(ModelFileError):
        ModelSerialiser.from_dict(data)
    repairs = []
    graph, _, _ = ModelSerialiser.from_dict(data, repairs)
    assert len(graph.connections) == 2 and len(repairs) == 1
    assert ("(missing element)" if "from_element_id" in change else "gone") in repairs[0]
```

- [ ] **Step 2: Run them.** Expected: all fail.
- [ ] **Step 3: Implement.** When loading, set each chart's series count to the highest `series_n` its links use (at most 8) before adding links, then renumber as `remove_connection` does. Share that renumbering as `ModelGraph.close_series_gaps(chart_id: str) -> None`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `fix: keep chart inputs numbered without gaps and open damaged files`

### Task 4: Renaming

**Files:**
- Create: `hydrosim/model/editing.py`
- Modify: `hydrosim/model/graph.py:79-100`
- Test: `tests/test_model/test_editing.py` (new)

**Interfaces:**
- Produces, in `editing`:
  - `class EditError(ValueError)`: its text can be shown to the user.
  - `name_problem(graph: ModelGraph, name: str, element_id: str | None = None) -> str`: `""` when fine. Keeps the three messages of `BaseElementDialog._validate_name`, and also refuses Python keywords and the parser's `_RESERVED` names. The element's present name is always fine.
  - `rename(graph, element_id: str, new_name: str) -> None`: raises `EditError(name_problem(...))` and then changes nothing.
- `ModelGraph.rename_element` rewrites the formulas and `to_port_name` of the links into them.

- [ ] **Step 1: Write the failing tests.** Helper used by Tasks 4 to 6:

```python
def model(**formulas):
    """Constants Rain, Rainfall, Max and store S; one Expression per keyword, inputs linked by hand.
    Returns the graph and the first Expression."""

@pytest.mark.parametrize("old, new, before, after", [
    ("Rain", "Wet", "Rain * 2 + Rainfall", "Wet * 2 + Rainfall"),
    ("Rain", "Wet", "rain * 2", "Wet * 2"),
    ("Max", "Top", "max(Max, 1)", "max(Top, 1)"),
    ("S", "Lake", "S.overflow + S", "Lake.overflow + Lake"),
])
def test_rename_updates_formulas_and_keeps_links(old, new, before, after):
    g, x = model(X=before)
    links = {c.id: (c.from_element_id, c.from_port_name) for c in g.get_connections_to(x.id)}
    editing.rename(g, g.get_element_by_name(old).id, new)
    assert x.formula == after
    assert {c.id: (c.from_element_id, c.from_port_name) for c in g.get_connections_to(x.id)} == links
    assert {c.to_port_name for c in g.get_connections_to(x.id)} == set(x.input_ports)

@pytest.mark.parametrize("name", ["", "2nd", "a b", "Rainfall", "rainfall", "max", "t", "if"])
def test_rename_refuses_bad_names(name):
    g, x = model(X="Rain * 2")
    with pytest.raises(editing.EditError):
        editing.rename(g, g.get_element_by_name("Rain").id, name)
    assert x.formula == "Rain * 2" and g.get_element_by_name("Rain")
```

  Also `test_rename_merges_two_spellings`: `"rain + Rain"` with both inputs linked becomes `"Wet + Wet"` with one input and one link.

- [ ] **Step 2: Run them.** Expected: fail, no module `editing`.
- [ ] **Step 3: Implement.** Match whole names with `(?<![\w.])[A-Za-z_]\w*`, compare without case, and skip a match that is exactly one of the reserved names. Apply the same replacement to the formula and to each link's `to_port_name`. If two links end up on one input, keep the first.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `fix: renaming an element updates the formulas that use it`

### Task 5: Formulas, links and deleting

**Files:**
- Modify: `hydrosim/model/editing.py`, `hydrosim/model/graph.py`
- Test: `tests/test_model/test_editing.py`

**Interfaces:**
- Consumes: `EditError`, `rename`, the `model` helper (Task 4).
- Produces, in `editing`:
  - `main_output(element: ElementBase) -> str | None`: the first output, `None` for a chart.
  - `free_name(graph, base: str) -> str`: `base_1`, `base_2` and so on, the first that no element has and no formula mentions.
  - `add(graph, element: ElementBase) -> None`
  - `formula_problem(graph, element_id: str, formula: str) -> str`: `""`, or why the formula cannot be used: a syntax error, it names itself, or it would make a loop. A name that no element has is not refused here; its input stays unlinked, and the model check reports it.
  - `set_formula(graph, element_id: str, formula: str) -> None`: raises `EditError(formula_problem(...))` and then changes nothing.
  - `link(graph, from_id: str, from_port: str, to_id: str, to_port: str) -> Connection`: raises `EditError` when the link is not possible.
  - `delete(graph, element_ids: Iterable[str], connection_ids: Iterable[str] = ()) -> None`: ids already gone are ignored.
  - `move(graph, positions: Mapping[str, tuple[float, float]]) -> None`: ids already gone are ignored.
  - `refresh_links(graph, element_id: str) -> list[str]`: drops links to ports the element no longer has, returned as `"BlueReservoir.area → EvapLoss"`; then links any unlinked formula input that names this element, except where that would make a loop. `rename` calls it too.
- `ModelGraph.would_loop(from_id: str, to_id: str) -> bool`: `False` when the source is a stock.

- [ ] **Step 1: Write the failing tests**

```python
def test_formula_links_follow_the_text():
    g, x = model(X="Rain * 2")
    kept = g.get_connections_to(x.id)[0].id
    editing.set_formula(g, x.id, "Rain + S.overflow + S")
    assert inputs(g, x) == {"Rain": ("Rain", "value"), "S.overflow": ("S", "overflow"), "S": ("S", "storage")}
    assert kept in g.connections
    editing.set_formula(g, x.id, "S * 2")
    assert inputs(g, x) == {"S": ("S", "storage")}
```

  where `inputs(g, x)` returns `{to_port_name: (source name, from_port_name)}`. Further tests, each with these assertions:

  - `test_existing_link_is_not_repointed`: input `S` linked by hand to `overflow` still is after `set_formula(g, x.id, "S * 3")`.
  - `test_bare_reservoir_name_links_volume`: `inputs == {"R": ("R", "volume")}`.
  - `test_formula_with_a_syntax_error_is_refused`: `set_formula(g, x.id, "Rain * (")` raises `EditError`; formula and links of `X` are unchanged.
  - `test_formula_that_loops_is_refused`: with `X = "Rain"` and `Y = "X * 2"`, `set_formula(g, x.id, "Y")` raises `EditError` naming both `X` and `Y`; formula and links of `X` are unchanged. The same for `set_formula(g, x.id, "X + 1")`.
  - `test_formula_reading_a_store_it_feeds_is_allowed`: `X` linked to `S.inflow`; `set_formula(g, x.id, "S * 0.1")` links and does not raise.
  - `test_delete`: deleting `Rain` and one link by id removes them and every link of `Rain`; the formula text stays; deleting the same ids again does nothing.
  - `test_new_element_with_the_missing_name_is_linked`: delete `Rain`, add a Constant `C`, rename it to `Rain`; `X` has its input linked again.
  - `test_new_name_that_would_loop`: with `X = "Rain * 2"` and `Y = "X"`, delete `Rain` and rename `Y` to `Rain`; nothing is raised and the input of `X` stays unlinked.
  - `test_free_name_after_delete`: with `Constant_1` and `Constant_2`, delete `Constant_1`: `free_name(g, "Constant") == "Constant_1"`, but `"Constant_3"` when a formula still mentions `Constant_1`. With only `Constant_1` deleted from three, `add` of two new elements gives four different names.
  - `test_clearing_the_curve`: on a copy of the Blue Mountains model, set `bathymetry = []`, call `rebuild_output_ports()`, then `refresh_links` returns two texts, for `level` and `area`; the model saves and reopens without repairs.

- [ ] **Step 2: Run them.** Expected: fail, functions missing.
- [ ] **Step 3: Implement.** In `set_formula`, check first and change afterwards. Match an old link to a new input by exact name first, then without case. `would_loop` is true when a path leads from `to_id` to `from_id` in `_nx_graph`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: links follow formulas, and deleting removes from the model`

### Task 6: Snapshots, history and random edits

**Files:**
- Create: `hydrosim/model/snapshot.py`, `hydrosim/model/history.py`
- Test: `tests/test_model/test_history.py`, `tests/test_model/test_random_edits.py` (new)

**Interfaces:**
- Consumes: all of `editing`; `EXAMPLES` (Task 1).
- Produces:
  - `snapshot.take(graph: ModelGraph, settings: SimulationSettings) -> str`: the text of `ModelSerialiser.to_dict` with empty metadata, so it holds no time stamp.
  - `snapshot.restore(state: str) -> tuple[ModelGraph, SimulationSettings]`: new, independent objects.
  - `snapshot.numbers(state: str) -> str`: the same without positions, descriptions and charts. Links to charts stay in, because a run records only what is linked to a chart. A changed element name counts, because results carry names.
  - `History(state: str, limit: int = 100)` with `current: str`, `can_undo: bool`, `can_redo: bool`, `record(state: str) -> bool` (`False` when nothing changed), `undo() -> str`, `redo() -> str`.

- [ ] **Step 1: Write the failing tests**

  - `test_round_trip`: for each path in `EXAMPLES`, `take(*restore(s)) == s`.
  - `test_numbers`: moving, changing a description, a chart's title, or adding an unlinked chart leaves `numbers` equal; changing a constant, a link, a name or the end time does not.
  - `test_history`: record `a, b, c`; undo gives `b`, then `a`; `can_undo` is false; redo gives `b`; recording `d` clears redo; recording the current state returns `False` and keeps redo; with 150 records, exactly 100 undos are possible.
  - `test_random_edits`, for seeds 0 to 199:

```python
def check(graph, settings):
    state = snapshot.take(graph, settings)
    assert snapshot.take(*snapshot.restore(state)) == state
    for c in graph.connections.values():
        assert c.from_port_name in graph.get_element(c.from_element_id).output_ports
        assert c.to_port_name in graph.get_element(c.to_element_id).input_ports
    return state

@pytest.mark.parametrize("seed", range(200))
def test_random_edits(seed):
    rng = random.Random(seed)
    graph, settings = start_model(rng)             # one of EXAMPLES, or an empty model
    history = History(check(graph, settings))
    first, steps = history.current, 0
    for _ in range(25):
        try:
            random_edit(rng, graph)                # add, delete, rename, set_formula, link, move, clear a curve
        except editing.EditError:
            pass                                   # a refused edit must change nothing
        steps += history.record(check(graph, settings))
        if rng.random() < 0.2 and history.can_undo:
            graph, settings = snapshot.restore(history.undo()); steps -= 1
    for _ in range(steps):
        history.undo()
    assert history.current == first
```

  When `EditError` is raised, also assert that `take` gives the same text as before the edit. `random_edit` picks names from existing elements half of the time, so that clashes, loops and self-references occur.

- [ ] **Step 2: Run them.** Expected: fail, modules missing.
- [ ] **Step 3: Implement** both modules. `restore` calls `ModelSerialiser.from_dict` without `repairs`, so a damaged state fails loudly.
- [ ] **Step 4: Run the full suite.** Expected: all pass. A failing seed is a real fault: fix the cause and keep the seed.
- [ ] **Step 5: Commit** `feat: model snapshots and undo history`

### Task 7: The canvas follows the model

**Files:**
- Modify: `hydrosim/gui/canvas/scene.py`, `hydrosim/gui/canvas/element_item.py:191-200`, `hydrosim/gui/main_window.py:822-857`
- Test: `tests/test_gui/__init__.py`, `tests/test_gui/conftest.py`, `tests/test_gui/test_canvas.py` (new)

**Interfaces:**
- Produces:
  - `HydroScene.sync(graph: ModelGraph) -> None`: afterwards the canvas shows exactly the elements, dots and links of `graph`. An element whose id is still there keeps its `ElementItem`, so it stays selected. Its dots are rebuilt only if their names, kinds or units changed. All links are redrawn, and a dot shows as connected only if it has a link. A link drag in progress is cancelled.
  - `ElementItem.set_element(element: ElementBase) -> None`
  - Fixtures `home`, `boxes` and `window` (a shown `MainWindow`, using the other two).
  - Helpers in `conftest.py`: `open_example(window, name) -> Path` copies an example to the temporary folder and opens it; `item(window, name) -> ElementItem`; `in_dialog(open_it: Callable[[], None], act: Callable[[QDialog], None]) -> None` calls `open_it`, and runs `act` on the dialog that it opens.

- [ ] **Step 1: Write the fixtures.** Set `QT_QPA_PLATFORM` to `offscreen` if unset. `home` points `USERPROFILE` and `HOME` at a temporary folder. `boxes` replaces `QMessageBox.question`, `warning`, `critical`, `information` and `QFileDialog.getSaveFileName`, `getOpenFileName`: each call takes the next reply from `boxes.replies` and is stored in `boxes.shown` as `(title, text)`; a call with no reply left fails the test. At the end `window` is closed without a question.
- [ ] **Step 2: Write the failing tests**

```python
def dots(window):
    return sum(isinstance(i, PortItem) for i in window._scene.items())

def test_redrawing_leaves_no_stray_dots(window):       # today: 30 becomes 54
    open_example(window, "Hawkesbury_Water_Balance_2020")
    ports = sum(len(e.all_ports) for e in window._graph.elements.values())
    for eid in window._graph.elements:
        window._scene.update_element_card(eid)
    assert dots(window) == ports == 30

def test_sync_shows_exactly_the_model(window):
    open_example(window, "Hawkesbury_Water_Balance_2020")
    keep = item(window, "SoilMoisture"); keep.setSelected(True)
    editing.delete(window._graph, [item(window, "RunoffRate").element.id])
    window._scene.sync(window._graph)
    assert set(window._scene.element_items) == set(window._graph.elements)
    assert set(window._scene.connection_items) == set(window._graph.connections)
    assert item(window, "SoilMoisture") is keep and keep.isSelected()
    for link in window._scene.connection_items.values():
        assert link.from_port_item.scene() and link.to_port_item.scene()
```

  Also `test_links_follow_after_ports_change`: after `set_formula` on `RunoffRate` and `sync`, moving its item by (0, 300) moves the end of each of its links by the same amount.

- [ ] **Step 3: Run them.** Expected: fail; the first with 54 dots.
- [ ] **Step 4: Implement.** `refresh_ports` must take old dots out of the scene; `setParentItem(None)` leaves them on it. `sync` replaces `_clear_canvas` and `_rebuild_canvas_from_graph`; opening and New call it, New with an empty graph.
- [ ] **Step 5: Run the full suite.** Expected: all pass.
- [ ] **Step 6: Commit** `fix: draw the canvas from the model, without stray dots`

### Task 8: Delete, move, and dialogs that edit safely

**Files:**
- Modify: `hydrosim/gui/canvas/scene.py`, `hydrosim/gui/canvas/view.py:112-191`, `hydrosim/gui/main_window.py:1045-1195`, `hydrosim/gui/dialogs/__init__.py:193-212`, the six element dialogs
- Modify: `00_instructions/02_HydroSim_AppFlow.md:512-515,798-803`
- Test: `tests/test_gui/test_editing.py` (new)

**Interfaces:**
- Consumes: `editing`; `HydroScene.sync`; the fixtures.
- Produces:
  - `HydroScene.delete_requested = pyqtSignal(list, list)` (element ids, link ids), sent for Delete and Backspace when something is selected.
  - `HydroScene.moves_finished = pyqtSignal(object)` with `{id: (x, y)}`, sent once when the mouse is released after a drag.
  - `BaseElementDialog.removed_links: list[str]`, empty unless a reservoir's curve was cleared.
  - `MainWindow._after_edit() -> None`: the one call after every edit. Here it calls `sync` and `_set_modified(True)`; Task 9 replaces the second.

- [ ] **Step 1: Write the failing tests**

  - `test_delete_key_removes_from_model_and_file`: select `SoilMoisture_Plot`, press Delete; it is gone from canvas, model and the saved file; no question was asked (`boxes.shown == []`). The same with Backspace.
  - `test_delete_key_removes_a_link`: 14 links become 13, on the canvas and in the model.
  - `test_drag_is_reported_once`: drag an element with several mouse moves; `moves_finished` is sent once and `element.position` is the new place.
  - `test_rename_in_the_dialog`: `ConstantDialog` for `RunoffCoeff`, name `RunoffC`, OK; `RunoffRate.formula == "Daily_Rainfall * RunoffC"` and the model validates.
  - `test_formula_in_the_dialog`: `"Daily_Rainfall * 0.25"`, OK, save, reopen; 11 elements and 13 links, no message.
  - `test_formula_that_loops`: in the dialog for `RunoffRate`, `"NetSoilInflow * 2"` disables OK and shows the text of `formula_problem`.
  - `test_clearing_the_curve_in_the_dialog`: a message names `BlueReservoir.area → EvapLoss`; the file saves and reopens.
  - `test_new_elements_get_free_names`: add two constants, delete the first, add another; all names differ.

- [ ] **Step 2: Run them.** Expected: all fail.
- [ ] **Step 3: Implement.**
  - The window stops listening to `element_moved`, which the scene keeps for redrawing links; it acts on `moves_finished` only.
  - The view passes both keys to the scene. Remove the confirmation, `connection_removed_requested`, `_delete_selected_items` and `_on_connection_delete_requested`.
  - `_validate_name` returns `editing.name_problem(...)`. In every `apply_changes`, `editing.rename` replaces setting `element.name`. The Expression dialog also calls `editing.set_formula` and shows `formula_problem` in `_validate`. The Reservoir dialog calls `editing.refresh_links` after `rebuild_output_ports()` and keeps the result in `removed_links`.
  - Message: title "Links removed", text "These links used the curve and were removed with it:", one per line, then "Undo brings them back."
  - Adding uses `editing.free_name` and `editing.add`; linking uses `editing.link`.
  - The AppFlow document: Delete works on elements and links, without a question, and can be undone. Remove the right-click entry, which does not exist.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `fix: deleting, renaming and formula edits reach the model`

### Task 9: Undo, unsaved mark and results state

**Files:**
- Modify: `hydrosim/gui/main_window.py`, `hydrosim/gui/results/hydrograph_widget.py:987-1176`
- Modify: `00_instructions/02_HydroSim_AppFlow.md` (shortcut table: Undo Ctrl+Z, Redo Ctrl+Y)
- Test: `tests/test_gui/test_undo.py` (new)

**Interfaces:**
- Consumes: `History`, `snapshot`, `_after_edit`.
- Produces, on `MainWindow`:
  - `_act_undo` (Ctrl+Z), `_act_redo` (Ctrl+Y, also Ctrl+Shift+Z) and `_act_delete` (no shortcut of its own, because the canvas handles the key) in a new Edit menu between File and Simulation.
  - `_history: History`, `_saved_state: str | None` (`None`: never saved in this form), `_modified: bool` (read-only property: `_history.current != _saved_state`), `_run_numbers: str | None`.
  - `_after_edit()`: record a snapshot, then `sync` and `_show_model_state()`.
  - `_show_model_state()`: title star, element count, Undo and Redo enabled, time step text, results state.
  - `_start_model(graph, settings, saved: bool) -> None`: used by New, Open and restore; begins a new history, stops a run in progress and ignores its results.
- `ResultWindowManager.rebind(graph) -> None` (open tabs use the elements of `graph`, titles updated; a tab whose chart is gone keeps what it shows) and `has(element_id: str) -> bool`.

- [ ] **Step 1: Write the failing tests**

  - `test_undo_and_redo_a_delete`: delete `SoilMoisture`; Ctrl+Z brings back the element, its 4 links and its place; Ctrl+Y deletes it again. Zoom and scroll position are the same throughout, and another element that was selected still is.
  - `test_one_drag_is_one_step`: after one drag, one undo puts the element back.
  - `test_undo_while_drawing_a_link`: start a link drag, Ctrl+Z; no dashed line is left and the window still works.
  - `test_unsaved_mark`: opening: no star; edit: star; undo: no star; changing the end time in the settings: star; a cancelled dialog: no star.
  - `test_results_state`: run Hawkesbury; moving an element or changing a chart's title keeps Results enabled; changing `RunoffCoeff` disables it and shows the banner; undo enables it again and hides the banner.
  - `test_edit_during_a_run`: start a run, change `RunoffCoeff` before it finishes; the results equal those pinned in Task 1, and are shown as out of date.
  - `test_new_model_during_a_run`: start a run, choose New; when the run has ended the new model has no results and no error is shown.
  - `test_chart_added_after_the_run`: double-clicking it opens its settings dialog; double-clicking `SoilMoisture_Plot` opens the results.
  - `test_build_link_run_undo`: with mouse and keys only: double-click Constant and Chart in the list and accept their dialogs, drag a link between them, press F5, see Results enabled, then Ctrl+Z until nothing is left on the canvas. Adding an element is one step and accepting its changed dialog another.
  - `test_new_model_starts_clean`: after New: no undo, default run settings (0 to 365, step 1), no star.

- [ ] **Step 2: Run them.** Expected: all fail.
- [ ] **Step 3: Implement.**
  - A run gets its own model: `snapshot.restore(self._history.current)`. Its `snapshot.numbers` is kept, and becomes `_run_numbers` when the run finishes. Result tabs are filled from the run's model, then `rebind` is called with the present one.
  - Results are current when `_run_numbers == snapshot.numbers(_history.current)`.
  - Undo restores a snapshot, replaces `_graph` and `_sim_settings`, then `sync`, `rebind` and `_show_model_state`.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: undo and redo`

### Task 10: Saving, closing, autosave and the first example

**Files:**
- Modify: `hydrosim/gui/main_window.py:712-820,1279-1367`, `hydrosim/model/serialiser.py:103-116`
- Modify: `hydrosim/resources/examples/simple_water_balance.hydrosim` (positions only)
- Test: `tests/test_gui/test_files.py` (new), `tests/test_model/test_serialiser.py`, `tests/test_model/test_examples.py`

**Interfaces:**
- Consumes: `_start_model`, `_saved_state`, `ModelSerialiser.load(path, repairs)`.
- Produces: `_on_save`, `_on_save_as`, `_save_to(path)` return `bool`; `_metadata: dict`; `_autosave_file: Path | None`.

- [ ] **Step 1: Write the failing tests**

  - `test_cancelled_save_keeps_the_window`: unsaved new model; close, reply Save, then an empty path: `window.close()` is `False` and the model is still there. The same for New and Open. The same when the save fails.
  - `test_recent_file_asks_first`: with unsaved work, choosing a file from the Recent list asks; Cancel keeps the model.
  - `test_saving_keeps_the_description`: open Hawkesbury, edit, save: `name`, `description`, `author` and `created` are as before. A new model saved twice keeps the `created` of the first save.
  - `test_failed_save_keeps_the_old_file` (serialiser): with `os.replace` raising `OSError`, the old file is unchanged and no temporary file is left.
  - `test_damaged_file_opens`: a Hawkesbury copy with one link to a missing input opens with 11 elements and 13 links; the message names the link; the title has a star; the file on disk is unchanged.
  - `test_restored_autosave`: restoring opens the model with a star and no path; Save asks where, suggesting the original name; after saving, the autosave file is gone and `recent_files` has no autosave path.
  - `test_declined_autosave_is_removed`, and `test_leaving_removes_the_autosave`: choosing Discard, or closing without unsaved changes, removes the autosave of that model.
  - `test_first_example_is_laid_out` (in `test_examples.py`): for every pair of elements in the simple example, `abs(dx) >= 200 or abs(dy) >= 140`.

- [ ] **Step 2: Run them.** Expected: all fail.
- [ ] **Step 3: Implement.**
  - `closeEvent` uses `_confirm_discard_changes`, which returns the result of `_on_save()`.
  - Save writes the complete text to a temporary file next to the target, then `os.replace`.
  - The Recent list calls `_confirm_discard_changes` before opening.
  - Metadata is what was loaded; a new model gets the file name as its name and the time of its first save as `created`.
  - `_autosave` writes to `_autosave_file` if there is one, so a restored model keeps using the same file.
  - Repair message: title "Some links were left out", text "These links pointed at inputs or outputs that no longer exist:", one per line, then "The file is unchanged until you save."
  - The autosave question ends with "If you choose No, the auto-saved version is deleted."
  - Positions: RunoffCoeff (60, 60), Daily_Rainfall (60, 220), RunoffRate (340, 140), SoilMoisture (620, 140), Storage_Plot (900, 140). `git diff` of that file shows only these.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** `fix: cancelled or failed saves no longer lose work`

### Task 11: Check the real window

- [ ] **Step 1: Run the full suite twice.** Expected: all pass, with no warnings from HydroSim.
- [ ] **Step 2: Open the real window** (not offscreen) with a temporary home folder and a copy of Hawkesbury, and work with real mouse and key events: move, delete, undo, redo, rename, change a formula, draw a link, run, save, close, reopen. Take a picture before and after. The look is unchanged.
- [ ] **Step 3: Go through the table in "What is wrong today"** in the design and repeat each problem by hand. Expected: none can be repeated, except the log and the "too short" warning, which belong to stage 2.
- [ ] **Step 4: Update the design's status line:** stage 1 built, with the date. Commit `docs: stage 1 is built`.
