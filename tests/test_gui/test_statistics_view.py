"""The range of many runs in the charts, the statistics of each series, and the boxes above them."""
import gc
import io
import json
import re
import weakref

import matplotlib.image
import numpy as np
import pytest
from matplotlib.colors import to_rgb
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QColorDialog

from hydrosim.engine.results import ResultsStore
from hydrosim.gui.dialogs.reservoir_dialog import ReservoirDialog
from hydrosim.gui.dialogs.waterstore_dialog import WaterStoreDialog
from hydrosim.gui.results import hydrograph_widget
from hydrosim.gui.results.hydrograph_widget import ResultTab
from hydrosim.gui.results.statistics_view import number_texts
from hydrosim.gui.styles.theme import SERIES_COLOURS
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import (
    Constant, Expression, Peak, RandomValue, Reservoir, TimeHistoryResult, WaterStore,
)
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from tests.test_gui.conftest import click_command
from tests.test_gui.test_look import cut_off
from tests.test_gui.test_many_runs import lake_model, set_runs, start
from tests.test_gui.test_undo import run

INF, NAN = float("inf"), float("nan")
CHART, TABLE, STATISTICS = "Chart", "Data Table", "Statistics"
COLUMNS = ["Lowest", "Highest", "Mean", "Last", "Total", "Days above 0"]


# ── Helpers ───────────────────────────────────────────────────────────────────

def one_chart(*sources):
    """A model with these elements, and a chart of the outputs that are given with them."""
    graph = ModelGraph()
    chart = TimeHistoryResult("All", element_id="all")
    editing.add(graph, chart)
    for source, *ports in sources:
        editing.add(graph, source)
        for port in ports:
            editing.link(graph, source.id, port, chart.id, chart.growing_inputs()[-1])
    return graph


def random_series(count):
    return one_chart(*((RandomValue(f"Rain{n}", low=n, high=n + 2, drawn="step", element_id=f"rain{n}"), "value")
                       for n in range(count)))


@pytest.fixture
def tab_of(qtbot):
    """A tab with results that are given as {name: rows of a value for each step}, a row for each run."""
    def make(series, units=None, dt=1.0, begin=0.0):
        graph = one_chart(*((Constant(name, units=(units or {}).get(name, "-"), element_id=name), "value")
                            for name in series))
        rows  = {name: np.atleast_2d(np.array(values, dtype=float)) for name, values in series.items()}
        runs, steps = next(iter(rows.values())).shape
        store = ResultsStore(begin + dt * np.arange(steps), [(name, "value") for name in rows], {}, runs, dt)
        for name, values in rows.items():
            store.get_runs(name, "value")[:] = values
        store.begin_run(runs - 1)
        store.completed_steps = steps
        tab = ResultTab(graph.get_element("all"), store, graph)
        # A chart that is deleted before it was drawn prints an error
        qtbot.addWidget(tab, before_close_func=lambda _tab: qtbot.wait(1))
        tab.resize(900, 600)
        tab.show()
        return tab

    return make


def button(tab, text):
    return {CHART: tab._btn_chart, TABLE: tab._btn_table, STATISTICS: tab._btn_statistics}[text]


def results_window(window):
    click_command(window, window._act_results)
    return window._result_mgr._dashboard


def show_statistics(window):
    tab = results_window(window)._current_tab()
    button(tab, STATISTICS).click()
    return tab


def bands(tab):
    """Of each series that has one, in the order of the series."""
    return list(tab._plot.ax1.collections)


def draw(tab):
    tab._plot.canvas.draw()


def legend(tab):
    return [text.get_text() for text in tab._plot.ax1.get_legend().get_texts()]


def series_row(tab, name):
    return next(row for row in tab._series_panel.findChildren(hydrograph_widget._SeriesRow)
                if row.config.label.startswith(name))


def grid(tab):
    """The table of the view with its headers, as it reads. What is in two lines is joined."""
    model = tab._statistics._view.model()
    down = Qt.Orientation.Vertical
    return {model.headerData(row, down, Qt.ItemDataRole.DisplayRole): {
                head: model.data(model.index(row, column)).replace("\n", " ")
                for column, head in enumerate(heads(model))}
            for row in range(model.rowCount())}


def heads(model):
    """The names of the columns."""
    return [model.headerData(column, Qt.Orientation.Horizontal).replace("\n", " ")
            for column in range(model.columnCount())]


def says(tab):
    """What stands above the table."""
    return tab._statistics._says.text()


def set_range(tab, low, high):
    tab._x_lo.setValue(low)
    tab._x_hi.setValue(high)
    tab._apply_btn.click()


# ── The range in the chart ────────────────────────────────────────────────────

def test_many_runs_have_a_band_and_say_what_it_is(window, qtbot):
    start(window, runs=20, graph=random_series(2))
    run(window, qtbot)
    tab, store = results_window(window)._current_tab(), window._results_store
    draw(tab)
    assert len(bands(tab)) == 2
    for band, name, colour in zip(bands(tab), ("rain0", "rain1"), SERIES_COLOURS):
        low, high = np.percentile(store.get_runs(name, "value"), [5, 95], axis=0)
        ((outline,), times) = band.get_paths(), store.timesteps
        for time, bottom, top in zip(times, low, high):
            at = outline.vertices[outline.vertices[:, 0] == time][:, 1]
            assert [at.min(), at.max()] == pytest.approx([bottom, top])
        assert tuple(band.get_facecolor()[0][:3]) == pytest.approx(to_rgb(colour))
        assert band.get_facecolor()[0][3] <= 0.2 and band.get_zorder() < tab._plot.ax1.get_lines()[0].get_zorder()
    assert legend(tab) == ["Rain0.value", "Rain1.value", "median of 20 runs", "5% to 95% of the runs"]


def test_one_run_has_no_band(window, qtbot):
    start(window, graph=random_series(2))
    run(window, qtbot)
    tab = results_window(window)._current_tab()
    assert bands(tab) == [] and legend(tab) == ["Rain0.value", "Rain1.value"]
    set_runs(window, 1000)
    run(window, qtbot)
    tab = results_window(window)._current_tab()
    assert len(bands(tab)) == 2 and legend(tab)[2] == "median of 1,000 runs"


def test_a_band_goes_with_its_line(window, qtbot, monkeypatch):
    start(window, runs=20, graph=random_series(3))
    run(window, qtbot)
    tab = results_window(window)._current_tab()
    plot, row = tab._plot, series_row(tab, "Rain1")

    monkeypatch.setattr(QColorDialog, "getColor", lambda *_: QColor("#112233"))
    row._colour_btn.click()
    assert tuple(bands(tab)[1].get_facecolor()[0][:3]) == pytest.approx(to_rgb("#112233"))

    row._axis_combo.setCurrentIndex(1)
    draw(tab)
    low, high = window._results_store.get_band("rain1", "value")
    (line,), right = plot.ax2.get_lines(), bands(tab)[1]
    assert line.get_color() == "#112233" and len(bands(tab)) == 3
    on_screen = right.get_transform().transform(right.get_paths()[0].vertices)[:, 1]
    scale = plot.ax2.transData.transform([(0, low.min()), (0, high.max())])[:, 1]
    assert [on_screen.min(), on_screen.max()] == pytest.approx(scale)
    assert plot.ax2.get_ylim()[0] < low.min() and plot.ax2.get_ylim()[1] > high.max()
    # Behind the lines of the left axis too, whose picture is made before that of the right one
    assert right.axes is plot.ax1 and not plot.ax2.collections

    row._cb.click()
    assert len(bands(tab)) == 2 and "Rain1.value" not in legend(tab)
    for name in ("Rain0", "Rain2"):
        series_row(tab, name)._cb.click()
    assert bands(tab) == [] and plot.ax1.get_legend() is None


def test_the_axis_takes_in_the_bands(tab_of):
    rows = np.zeros((100, 30))
    rows[:10], rows[10:20] = 50, -20
    tab = tab_of({"Lake": rows})
    assert not tab._plot.ax1.get_lines()[0].get_ydata().any()
    low, high = tab._plot.ax1.get_ylim()
    assert low < -20 and high > 50
    tab._plot.ax1.set_ylim(0, 1)            # as with the magnifying glass
    tab._reset_btn.click()
    assert tab._plot.ax1.get_ylim() == (low, high)


@pytest.mark.filterwarnings("error")
def test_steps_without_a_number_are_a_gap(tab_of):
    rows = np.random.default_rng(1).random((20, 30))
    rows[3, 10], rows[:, 20], rows[:, 0] = NAN, INF, NAN
    tab = tab_of({"Lake": rows, "Nothing": np.full((20, 30), NAN)})
    draw(tab)
    lake, nothing = bands(tab)
    assert [(path.vertices[:, 0].min(), path.vertices[:, 0].max()) for path in lake.get_paths()] == [
        (1, 9), (11, 19), (21, 29)]
    assert not nothing.get_paths()
    assert all(np.isfinite(path.vertices).all() for path in lake.get_paths())


def test_the_band_of_a_long_run(tab_of):
    """It is drawn with fewer points than there are steps, and still reaches to the ends of the range."""
    rng   = np.random.default_rng(1)
    rows  = rng.random((20, 100_000)) + rng.random(100_000)
    rows[:, 77_777] = 9
    tab   = tab_of({"Lake": rows})
    low, high = tab._results_store.get_band("Lake", "value")
    draw(tab)
    ((outline,),) = [band.get_paths() for band in bands(tab)]
    points = outline.vertices
    assert len(points) < 25_000
    assert (points[:, 0].min(), points[:, 1].min(), points[:, 1].max()) == (0, low.min(), 9)

    tab._plot.ax1.set_xlim(50_000, 50_100)      # as with the magnifying glass
    draw(tab)
    ((outline,),) = [band.get_paths() for band in bands(tab)]
    shown = outline.vertices[(outline.vertices[:, 0] >= 50_000) & (outline.vertices[:, 0] <= 50_100)]
    assert np.array_equal(np.unique(shown[:, 0]), np.arange(50_000, 50_101))
    assert {*low[50_000:50_101], *high[50_000:50_101]} == set(shown[:, 1])


def test_a_saved_picture_has_the_band(tab_of):
    tab = tab_of({"Lake": np.linspace(0, 1, 100)[:, None] * np.ones(50)})
    file = io.BytesIO()
    tab._plot.fig.savefig(file, format="png")
    file.seek(0)
    pixels = matplotlib.image.imread(file)[:, :, :3]
    share  = bands(tab)[0].get_facecolor()[0][3]
    colour = 1 - share * (1 - np.array(to_rgb(SERIES_COLOURS[0])))
    assert np.mean(np.all(np.abs(pixels - colour) < 0.01, axis=2)) > 0.3


# ── The statistics ────────────────────────────────────────────────────────────

def test_statistics_of_one_run(tab_of):
    tab = tab_of({"Rain": [0, 1, 12, 3], "Flow": [0.5, 0.25, 0, 0]}, units={"Rain": "mm/day"}, dt=0.5)
    button(tab, STATISTICS).click()
    assert grid(tab) == {
        "Rain.value": dict(zip(COLUMNS, ("0", "12", "4", "3", "8", "1.5"))),
        "Flow.value": dict(zip(COLUMNS, ("0", "0.5", "0.1875", "0", "", "1")))}
    assert says(tab) == "Of the whole run, day 0 to 1.5."


def test_statistics_of_many_runs(tab_of):
    tab = tab_of({"Rain": np.arange(101.0)[:, None] * [1, 2]}, units={"Rain": "m3/day"})
    button(tab, STATISTICS).click()
    assert grid(tab) == {"Rain.value": dict(zip(COLUMNS, (
        "50 (5 to 95)", "100 (10 to 190)", "75.0 (7.5 to 142.5)", "100 (10 to 190)", "150 (15 to 285)",
        "2 (2 to 2)")))}
    assert says(tab) == (
        "Of the whole run, day 0 to 1. Worked out for each of the 101 runs: the median of the runs and, in "
        "brackets, the 5th to the 95th percentile, between which 9 of 10 runs are.")


@pytest.mark.parametrize("units, filled", [
    ("mm/day", True), ("m3/day", True), ("m³ / Day", True), ("ML/day", True), ("m3/d", True), ("ML/d", True),
    ("l / D", True), ("m3", False), ("m", False), ("m3/s", False), ("cfs", False), ("days", False), ("day", False),
    ("d", False), ("m3/dd", False), ("m3/id", False), ("m3/d/km2", False), ("-", False), ("", False)])
def test_a_total_only_for_what_is_per_day(tab_of, units, filled):
    tab = tab_of({"A": [1, 2]}, units={"A": units})
    button(tab, STATISTICS).click()
    row = grid(tab)["A.value"]
    assert row["Total"] == ("3" if filled else "") and row["Last"] == "2"
    model = tab._statistics._view.model()
    tip = model.data(model.index(0, 4), Qt.ItemDataRole.ToolTipRole)
    assert ("per day" in tip) != filled
    if filled:
        assert tip == f"In {units.split('/')[0].strip()}"
    else:
        assert "/day or /d" in tip


def test_a_peak_has_no_total(window, qtbot):
    """To add up the highest flow so far, once for each day, means nothing."""
    graph = one_chart((Constant("Flow", 5, "m3/d", element_id="flow"), "value"),
                      (Peak("Most", units="m3/d", element_id="most"), "value", "time"))
    editing.link(graph, "flow", "value", "most", "input")
    start(window, graph=graph)
    run(window, qtbot)
    tab = show_statistics(window)
    assert {name: row["Total"] for name, row in grid(tab).items()} == {
        "Flow.value": "150", "Most.value": "", "Most.time": ""}
    assert grid(tab)["Most.value"]["Highest"] == "5"
    model = tab._statistics._view.model()
    tip = model.data(model.index(1, 4), Qt.ItemDataRole.ToolTipRole)
    assert "highest or lowest value so far" in tip and "per day" not in tip
    tab._statistics._copy_btn.click()
    assert QApplication.clipboard().text().split("\n")[2] == "Most.value\t5\t5\t5\t5\t\t30"


def test_a_store_has_the_units_that_its_outputs_say(window, qtbot):
    lake = WaterStore("Lake", initial_storage=3, upper_bound=4, units="ML")
    start(window, graph=one_chart((lake, "storage", "overflow"), (Expression("Sum", "1 + 1", "mm/day"), "value")))
    run(window, qtbot)
    shown = grid(show_statistics(window))
    assert [bool(row["Total"]) for row in shown.values()] == [False, True, True]
    assert shown["Sum.value"]["Total"] == "60"


def test_a_hidden_series_has_no_row(window, qtbot):
    start(window, runs=20, graph=random_series(3))
    run(window, qtbot)
    tab = show_statistics(window)
    assert list(grid(tab)) == ["Rain0.value", "Rain1.value", "Rain2.value"]
    series_row(tab, "Rain1")._cb.click()
    assert list(grid(tab)) == ["Rain0.value", "Rain2.value"]
    series_row(tab, "Rain1")._cb.click()
    assert list(grid(tab)) == ["Rain0.value", "Rain1.value", "Rain2.value"]


def test_the_table_follows_a_hidden_series_too(window, qtbot):
    start(window, graph=random_series(2))
    run(window, qtbot)
    tab = results_window(window)._current_tab()
    button(tab, TABLE).click()
    series_row(tab, "Rain0")._cb.click()
    assert tab._table._model.columnCount() == 2


def test_statistics_follow_a_new_run(window, qtbot):
    """And stay in front, like the table."""
    start(window, runs=1)
    run(window, qtbot)
    dashboard = results_window(window)
    dashboard._select_tab("Rain_chart")
    tab = show_statistics(window)
    dashboard._select_tab("Rain_chart")
    button(dashboard._current_tab(), STATISTICS).click()
    before = grid(dashboard._current_tab())["Rain.value"]
    assert "(" not in before["Mean"]

    set_runs(window, 20, steps=10)
    run(window, qtbot)
    tab = dashboard._current_tab()
    assert tab.title == "Rain_chart" and tab._stack.currentWidget() is tab._statistics
    after = grid(tab)["Rain.value"]
    assert after.keys() == before.keys() and "(" in after["Mean"]
    assert "day 0 to 9" in says(tab) and "20 runs" in says(tab)
    dashboard._select_tab("Lake_chart")
    assert dashboard._current_tab()._stack.currentWidget() is dashboard._current_tab()._plot


def test_statistics_keep_the_names_of_the_run(window, qtbot):
    """Like the table: the results are those of the model that ran."""
    start(window)
    run(window, qtbot)
    dashboard = results_window(window)
    dashboard._select_tab("Rain_chart")
    button(dashboard._current_tab(), STATISTICS).click()
    editing.rename(window._graph, "rain", "Storm")
    window._after_edit()
    assert list(grid(dashboard._current_tab())) == ["Rain.value"]
    run(window, qtbot)
    assert list(grid(dashboard._current_tab())) == ["Storm.value"]


def test_a_series_without_results_has_no_row(tab_of):
    tab = tab_of({"A": [1, 2], "B": [3, 4]})
    del tab._results_store._arrays["A", "value"]
    button(tab, STATISTICS).click()
    assert list(grid(tab)) == ["B.value"]


def test_statistics_are_worked_out_when_they_are_looked_at(window, qtbot, monkeypatch):
    """And only once, because it takes a while for many values."""
    asked, original = [], hydrograph_widget.summarise
    monkeypatch.setattr(hydrograph_widget, "summarise", lambda *args: (asked.append(1), original(*args))[1])
    start(window, runs=20, graph=random_series(2))
    run(window, qtbot)
    dashboard = results_window(window)
    tab = dashboard._current_tab()
    button(tab, TABLE).click()
    assert not asked
    button(tab, STATISTICS).click()
    assert len(asked) == 2
    button(tab, CHART).click()
    button(tab, STATISTICS).click()
    series_row(tab, "Rain0")._cb.click()
    series_row(tab, "Rain0")._cb.click()
    assert len(asked) == 2
    dashboard.close()
    run(window, qtbot)
    assert len(asked) == 2      # new results, but nobody looks
    assert len(grid(results_window(window)._current_tab())) == 2 and len(asked) == 4


def test_old_results_do_not_stay_in_memory(window, qtbot):
    start(window, runs=3)
    run(window, qtbot)
    show_statistics(window)
    old = weakref.ref(window._results_store)
    run(window, qtbot)
    gc.collect()
    assert old() is None


def test_values_that_are_no_numbers(tab_of):
    tab = tab_of({"Bad": [[1, 2], [NAN, 2], [3, 4]], "Good": [[1, 2]] * 3, "Endless": [[INF, 1]] * 3},
                 units={"Bad": "mm/day"})
    button(tab, STATISTICS).click()
    shown = grid(tab)
    assert set(shown["Bad.value"].values()) == {"no number"}
    assert shown["Good.value"]["Last"] == "2 (2 to 2)"
    assert shown["Endless.value"]["Highest"] == "infinite (infinite to infinite)"
    assert "“no number”" in says(tab) and "in some step" in says(tab)
    series_row(tab, "Bad")._cb.click()
    assert "no number" not in says(tab)


@pytest.mark.parametrize("wrong", [None, 5, 2.5, True, False, ["m3/day"], {}], ids=str)
def test_a_file_with_texts_that_are_none(window, qtbot, home, wrong):
    """It opens, as it always did, without those units and titles."""
    graph = one_chart((Constant("Flow", 5, "m3/day", element_id="flow"), "value"))
    data  = ModelSerialiser.to_dict(graph, SimulationSettings(0.0, 30.0, 1.0, "elapsed", None))
    for element in data["elements"]:
        for key in {"units", "title", "y_axis_label", "y_axis_units"} & element["parameters"].keys():
            element["parameters"][key] = wrong
    path = home / "damaged.hydrosim"
    path.write_text(json.dumps(data), encoding="utf-8")
    window._load_file(path)
    run(window, qtbot)
    dashboard, tab = results_window(window), show_statistics(window)
    draw(tab)
    assert grid(tab)["Flow.value"] == dict(zip(COLUMNS, ("5", "5", "5", "5", "", "30")))
    assert tab._statistics._view.model().headerData(0, Qt.Orientation.Vertical, Qt.ItemDataRole.ToolTipRole) \
        == "Flow.value"
    assert dashboard._tab_widget.tabText(0) == "All"
    assert (tab._plot.ax1.get_title(loc="left"), tab._plot.ax1.get_ylabel()) == ("All", "Value")


@pytest.mark.parametrize("units", ["ML", None, 5, 2.5, False, True, ["ML"], {"ML": 1}], ids=str)
def test_damaged_units_of_a_store(window, qtbot, home, units):
    """No units are shown then, and none are made up: 50 ML of overflow was "50" with the tooltip "In m3"."""
    dam  = WaterStore("Dam", initial_storage=50, upper_bound=60, element_id="dam")
    lake = Reservoir("Lake", initial_volume=50, max_volume=60, element_id="lake")
    graph = one_chart((dam, "storage", "overflow"), (lake, "volume", "overflow"))
    editing.add(graph, Constant("Flow", 2, "-", element_id="flow"))
    for store in ("dam", "lake"):
        editing.link(graph, "flow", "value", store, "inflow")
    data = ModelSerialiser.to_dict(graph, SimulationSettings(0.0, 30.0, 1.0, "elapsed", None))
    in_file = {element["id"]: element["parameters"] for element in data["elements"]}
    in_file["dam"]["units"] = in_file["lake"]["volume_units"] = units
    in_file["lake"]["flow_units"] = "ML/day" if units == "ML" else units
    path = home / "damaged.hydrosim"
    path.write_text(json.dumps(data), encoding="utf-8")
    window._load_file(path)
    run(window, qtbot)
    tab   = show_statistics(window)
    model = tab._statistics._view.model()
    names = ["Dam.storage", "Dam.overflow", "Lake.volume", "Lake.overflow"]
    right = units == "ML"

    draw(tab)
    assert legend(tab) == names and tab._plot.ax1.get_ylabel() == "Value"
    assert [grid(tab)[name]["Total"] for name in names] == (["", "50", "", "50"] if right else [""] * 4)
    assert [grid(tab)[name]["Days above 0"] for name in names] == ["30", "25", "30", "25"]
    tips = [model.data(model.index(row, COLUMNS.index("Total")), Qt.ItemDataRole.ToolTipRole) for row in (1, 3)]
    assert tips == ["In ML"] * 2 if right else all("with units that end in /day or /d" in tip for tip in tips)
    assert [model.headerData(row, Qt.Orientation.Vertical, Qt.ItemDataRole.ToolTipRole) for row in range(4)] == (
        ["Dam.storage, in ML", "Dam.overflow, in ML/day", "Lake.volume, in ML", "Lake.overflow, in ML/day"]
        if right else names)
    button(tab, TABLE).click()
    table = tab._table._model
    assert [table.headerData(column, Qt.Orientation.Horizontal) for column in range(1, table.columnCount())] == names

    for name, dialog_class, level in (("Dam", WaterStoreDialog, "storage"), ("Lake", ReservoirDialog, "volume")):
        store = window._graph.get_element_by_name(name)
        *_, inputs, outputs = window._scene.element_items[store.id].toolTip().split("\n")
        ports = dict(re.fullmatch(r"(\w+)(.*)", port).groups()
                     for line in (inputs, outputs) for port in line.partition(": ")[2].split(", "))
        assert len(ports) == 5
        assert ports.pop(level) == (" (ML)" if right else "")
        assert set(ports.values()) == {" (ML/day)" if right else ""}
        dialog, before = dialog_class(store, window._graph, window), store.to_dict()
        qtbot.addWidget(dialog)
        shown = ([dialog._units_field.text()] if name == "Dam" else
                 [dialog._vol_units.currentText(), dialog._flow_units.currentText()])
        assert shown == (["ML", "ML/day"][:len(shown)] if right else ["-"] * len(shown))
        dialog.apply_changes()
        assert store.to_dict() == before


# ── Which steps they are of ───────────────────────────────────────────────────

def test_statistics_of_the_days_that_were_typed(tab_of):
    """Like the table, whose rows they are of. So the days in which a model settles can be left out."""
    tab = tab_of({"Rain": np.arange(100.0)}, units={"Rain": "mm/day"})
    button(tab, STATISTICS).click()
    set_range(tab, 10, 19)
    assert grid(tab)["Rain.value"] == dict(zip(COLUMNS, ("10", "19", "14.5", "19", "145", "10")))
    assert says(tab) == "Only of day 10 to 19, as in the boxes of the X axis. Reset shows the whole run."
    button(tab, TABLE).click()
    assert tab._table._model.rowCount() == 10
    button(tab, STATISTICS).click()
    assert grid(tab)["Rain.value"]["Highest"] == "19"
    tab._reset_btn.click()
    assert grid(tab)["Rain.value"]["Highest"] == "99" and says(tab) == "Of the whole run, day 0 to 99."


def test_no_steps_in_the_days_that_were_typed(tab_of):
    tab = tab_of({"Rain": np.arange(100.0)})
    button(tab, STATISTICS).click()
    set_range(tab, 60, 40)
    assert grid(tab) == {} and says(tab) == (
        "The run has no step from day 60 to 40, as in the boxes of the X axis. Reset shows the whole run.")
    button(tab, TABLE).click()
    assert tab._table._model.rowCount() == 0


@pytest.mark.filterwarnings("ignore:Attempting to set identical")     # a chart of one day
@pytest.mark.parametrize("low, high, days", [
    (0, 0.3, [0, 0.1, 0.2, 0.3]), (0.3, 0.6, [0.3, 0.4, 0.5, 0.6]), (0.3, 0.3, [0.3]),
    (0.8, 1.2, [0.8, 0.9, 1.0, 1.1, 1.2]), (0.31, 0.39, []), (0.301, 0.399, []), (0.29, 0.31, [0.3]), (0.4, 0.3, [])])
def test_a_typed_day_is_that_of_its_step(tab_of, low, high, days):
    """Though the computer has the step at day 0.3 at 0.30000000000000004, or a hair before."""
    for hair in (1e-15, 0, -1e-15):
        tab = tab_of({"Rain": np.arange(20.0)}, units={"Rain": "mm/d"}, dt=0.1)
        tab._results_store.timesteps[1:] += hair
        for box in (tab._x_lo, tab._x_hi):
            box.setDecimals(3)
        button(tab, TABLE).click()
        set_range(tab, low, high)
        model = tab._table._model
        assert [float(model.data(model.index(row, 0))) for row in range(model.rowCount())] == days
        button(tab, STATISTICS).click()
        if days:
            assert grid(tab)["Rain.value"]["Total"] == f"{sum(days):g}"
            assert says(tab).startswith(f"Only of day {days[0]:g} to {days[-1]:g}, ") or days == [0.3]
        else:
            assert grid(tab) == {} and says(tab).startswith("The run has no step from day ")


@pytest.mark.parametrize("begin", [0.6667, 0.04, 0.05, 12.0])
def test_all_steps_are_there_until_a_range_is_typed(tab_of, begin):
    """The boxes have one decimal, so what they show can be after the first step or before the last."""
    tab = tab_of({"Rain": [5, 1, 2, 3, 9]}, begin=begin)
    button(tab, TABLE).click()
    assert tab._table._model.rowCount() == 5 and tab._table._row_count_lbl.text() == "5 rows"
    button(tab, STATISTICS).click()
    assert (grid(tab)["Rain.value"]["Highest"], says(tab)[:17]) == ("9", "Of the whole run,")
    tab._apply_btn.click()
    assert tab._table._model.rowCount() == 5 and grid(tab)["Rain.value"]["Highest"] == "9"
    assert tab._plot.ax1.get_xlim() == (begin, begin + 4)
    tab._x_hi.setValue(begin + 2.1)
    button(tab, TABLE).click()
    assert tab._table._model.rowCount() == 3        # the first one is still among them
    assert tab._table._model.data(tab._table._model.index(0, 1)) == "5"


def test_a_step_that_is_far_beyond_the_range_is_not_in_it(tab_of):
    """A thousandth of a long step is more than the one decimal of the boxes."""
    tab = tab_of({"Rain": range(5)}, dt=365.0)
    button(tab, TABLE).click()
    set_range(tab, 365.3, 1459.8)       # the steps are on day 365 and 1460
    assert tab._table._model.rowCount() == 2
    set_range(tab, 365.0, 1460.0)
    assert tab._table._model.rowCount() == 4


# ── What the chart draws ──────────────────────────────────────────────────────

def test_zoom_to_fit_all_shows_both_axes(window, qtbot):
    start(window, graph=random_series(2))
    run(window, qtbot)
    dashboard = results_window(window)
    series_row(dashboard._current_tab(), "Rain1")._axis_combo.setCurrentIndex(1)
    axes = dashboard._current_tab()._plot.ax1, dashboard._current_tab()._plot.ax2
    before = [(axis.get_xlim(), axis.get_ylim()) for axis in axes]
    for axis in axes:
        axis.set_xlim(1, 2)
        axis.set_ylim(100, 101)
    (fit,) = [action for menu in dashboard.menuBar().actions() for action in menu.menu().actions()
              if action.text() == "Zoom to Fit All"]
    fit.trigger()
    assert [(axis.get_xlim(), axis.get_ylim()) for axis in axes] == before


def test_the_grid_is_drawn_if_it_is_on(tab_of):
    tab = tab_of({"Rain": range(5), "Flow": range(5)})
    series_row(tab, "Flow")._axis_combo.setCurrentIndex(1)

    def has_grid():
        draw(tab)
        shown = {line.get_visible() for axis in (tab._plot.ax1, tab._plot.ax2)
                 for line in (*axis.get_xgridlines(), *axis.get_ygridlines())}
        assert len(shown) == 1
        return shown.pop()

    chart = tab._result_element
    assert chart.show_grid and has_grid()
    for on in (False, True):
        chart.show_grid = on
        tab.rebind(chart)       # as after OK in the window of the chart
        assert has_grid() == on


# ── Small and large values ────────────────────────────────────────────────────

SMALL = [1e-7, 0.0, 1234.56789012345, 2 / 3]


def test_small_values_are_exported(tab_of, tmp_path):
    """A flow in m3/s can be below a millionth. The time can be read again as it was: see the guide."""
    tab = tab_of({"Flow": SMALL}, dt=1 / 24, begin=36500.0)
    tab.write_csv(tmp_path / "flow.csv")
    assert (tmp_path / "flow.csv").read_text().splitlines() == [
        "time_days,Flow.value", "36500.000000,1e-07", "36500.041667,0", "36500.083333,1234.56789012", "36500.125000,0.666666666667"]


def test_the_table_shows_numbers_as_the_statistics_do(tab_of):
    tab = tab_of({"Flow": [*SMALL, -1e-9, 2e16, NAN]}, dt=1 / 24)
    button(tab, TABLE).click()
    model = tab._table._model
    assert [model.data(model.index(row, 1)) for row in range(model.rowCount())] == [
        "1e-07", "0", "1,234.57", "0.666667", "-1e-09", "2e+16", "no number"]
    tab._table._copy_to_clipboard()
    assert QApplication.clipboard().text().split("\n") == [
        "Time (days)\tFlow.value", "0.000000\t1e-07", "0.041667\t0", "0.083333\t1234.56789012",
        "0.125000\t0.666666666667", "0.166667\t-1e-09", "0.208333\t2e+16", "0.250000\tnan"]


# ── How they read ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("values, digits, texts", [
    ([82.1, 71.0, 97.3], 4, ["82.1", "71.0", "97.3"]),
    ([0.00012], 6, ["0.00012"]), ([12_345_678.0], 6, ["12,345,678"]), ([12_345_678.4], 6, ["12,345,678"]),
    ([1234.5678], 6, ["1,234.57"]), ([0.1 + 0.2], 6, ["0.3"]), ([0.0], 6, ["0"]), ([-0.0], 6, ["0"]),
    ([-0.004, 0.0, 100.0], 4, ["-0.004", "0", "100"]), ([999.96], 4, ["1,000"]), ([-1234.5], 6, ["-1,234.5"]),
    ([0.25, 0.0, 1000.0], 4, ["0.25", "0", "1,000"]), ([1 / 3, 2 / 3, 1000.0], 4, ["0.33", "0.67", "1,000"]),
    ([0.4, 0.6, 1000.0], 4, ["0.4", "0.6", "1,000"]), ([-0.6, 0.06, 100.0], 4, ["-0.6", "0.06", "100.0"]),
    ([0.066, 1.0, 250.0], 4, ["0.066", "1.0", "250.0"]), ([0.996, 0.5, 1000.0], 4, ["1", "0.5", "1,000"]),
    ([0.66, 1.5, 1000.0], 4, ["0.66", "2", "1,000"]),
    ([0.0, 0.0, 1000.0], 4, ["0", "0", "1,000"]), ([-0.0, 0.0, 1000.0], 4, ["0", "0", "1,000"]),
    ([0.0004, 0.0, 1.5], 4, ["0.0004", "0.0", "1.5"]), ([3.725e-9, 0.0, 2e7], 4, ["3.7e-09", "0", "20,000,000"]),
    ([0.5, 1e-300, 1e14], 4, ["0.5", "1e-300", "100,000,000,000,000"]), ([0.25, -INF, INF], 4, ["0.25", "-infinite", "infinite"]),
    ([0.25, 0.0, 2e20], 4, ["0.25", "0", "2e+20"]), ([1e-9, 0.0, 2e-7], 4, ["1e-09", "0", "2e-07"]),
    ([0.00012, 0.0001, 0.000136], 4, ["0.000120", "0.000100", "0.000136"]),
    ([12_345_678, 10_000_000, 14_567_890.4], 4, ["12,345,678", "10,000,000", "14,567,890"]),
    ([1000.001, 1000.0, 1000.002], 4, ["1,000.001", "1,000.000", "1,000.002"]),      # which tells them apart
    ([5.0, 5.0, 5.0 + 1e-14], 4, ["5", "5", "5"]), ([0.0, 0.0, 0.5], 4, ["0.0", "0.0", "0.5"]),
    ([2e20, 1e20, 3e20], 4, ["2e+20", "1e+20", "3e+20"]), ([1.25e-12], 6, ["1.25e-12"]),
    ([NAN], 6, ["no number"]), ([INF], 6, ["infinite"]), ([5.25, -INF, INF], 4, ["5.25", "-infinite", "infinite"]),
], ids=str)
def test_numbers_can_be_read(values, digits, texts):
    assert number_texts(values, digits) == texts


@pytest.mark.parametrize("digits", [4, 6])
def test_only_0_reads_as_0(digits):
    sizes = [0.0, *(sign * part * 10.0 ** power for power in range(-12, 18, 2) for part in (1, 4.9999, 7)
                    for sign in (1, -1))]
    for values in ([a, b, c] for a in sizes for b in sizes[::5] for c in sizes[::7]):
        texts = number_texts(values, digits)
        assert [not text.strip("0.") for text in texts] == [value == 0 for value in values], (values, texts)
        assert [text.startswith("-") for text in texts] == [value < 0 for value in values], (values, texts)


def test_a_small_value_in_the_view(tab_of):
    """The mean of 0.25 beside a run with 1,000. Copy gives it as it is."""
    tab = tab_of({"Flow": [[0.123456789, 0.123456789]] * 3 + [[0, 0]] * 3 + [[1000, 1000]] * 2})
    button(tab, STATISTICS).click()
    assert grid(tab)["Flow.value"]["Mean"] == "0.12 (0 to 1,000)"
    tab._statistics._copy_btn.click()
    assert QApplication.clipboard().text().split("\n")[1].split("\t")[7] == "0.123456789"


def test_rounding_that_counts_as_a_day_can_be_seen(tab_of):
    """What a formula with flows of 2e7 L/day can leave in place of 0."""
    tab = tab_of({"Left": [0, 3.7252902984619e-09, 0]}, units={"Left": "L/day"})
    button(tab, STATISTICS).click()
    row = grid(tab)["Left.value"]
    assert (row["Days above 0"], row["Highest"]) == ("1", "3.72529e-09")


def test_all_columns_are_in_sight(look, window, qtbot):
    """At the usual width of the window, with many runs and ordinary names and numbers."""
    start(window, runs=100, graph=one_chart(
        (WaterStore("Dam", initial_storage=60, upper_bound=80), "storage", "overflow"),
        (RandomValue("Inflow", low=0, high=3000, units="m3/day", drawn="step"), "value"),
        (RandomValue("Demand", low=0.5, high=1.5, units="ML/d", drawn="step"), "value")), steps=365)
    run(window, qtbot)
    dashboard, tab = results_window(window), show_statistics(window)
    dashboard.resize(1140, 700)
    qtbot.wait(20)
    view = tab._statistics._view
    assert "(" in grid(tab)["Demand.value"]["Days above 0"]
    all_can_be_read(view)
    model, down, across = view.model(), view.verticalHeader(), view.horizontalHeader()
    rows, columns = range(model.rowCount()), range(model.columnCount())
    sizes = [(down.width(), [model.headerData(row, Qt.Orientation.Vertical) for row in rows]),
             *((across.sectionSize(n), "\n".join(model.data(model.index(row, n)) for row in rows).split("\n"))
               for n in columns)]
    # The offscreen platform has no fonts, and a box of 13 pixels for each character. In the font
    # on Windows this range takes 108 pixels, so the texts are counted as that much narrower.
    advance = view.fontMetrics().horizontalAdvance
    part    = 108 / advance("(0.5002 to 0.5074)")
    taken   = sum(size - (1 - part) * max(map(advance, texts)) for size, texts in sizes)
    assert taken <= view.width()


def all_can_be_read(view):
    """Nothing is cut off, in the cells and in the headers."""
    model, across, down = view.model(), view.horizontalHeader(), view.verticalHeader()

    def needs(metrics, text):
        lines = text.split("\n")
        return max(map(metrics.horizontalAdvance, lines)), metrics.height() * len(lines)

    for column in range(model.columnCount()):
        width, height = needs(across.fontMetrics(), model.headerData(column, Qt.Orientation.Horizontal))
        assert across.sectionSize(column) >= width + 8 and across.height() >= height
        for row in range(model.rowCount()):
            text = model.data(model.index(row, column))
            width, height = needs(view.fontMetrics(), text)
            assert across.sectionSize(column) >= width + 8 and down.sectionSize(row) >= height + 8, text


def test_the_statistics_fit_the_smallest_window(look, window, qtbot):
    long = "Runoff_from_the_upper_part_of_the_catchment_after_the_dam"
    start(window, runs=20, graph=one_chart(
        (WaterStore(long, initial_storage=1e7, upper_bound=9e7), "storage", "overflow"),
        (RandomValue("Rain", low=1e7, high=9e7, units="m3/day", drawn="step"), "value"),
        (RandomValue("Small", low=0.0001, high=0.0002, units="mm/day", drawn="step"), "value")))
    run(window, qtbot)
    dashboard, tab = results_window(window), show_statistics(window)
    qtbot.wait(20)
    assert not cut_off(dashboard, "Chart", "Data Table", "Statistics", "Copy", "Apply", "Reset")
    dashboard.resize(dashboard.minimumSize())
    qtbot.wait(20)
    assert (dashboard.width(), dashboard.height()) == (760, 520)
    view = tab._statistics._view
    model, down = view.model(), view.verticalHeader()
    all_can_be_read(view)
    for column in range(model.columnCount()):
        for row in range(model.rowCount()):
            assert model.data(model.index(row, column), Qt.ItemDataRole.TextAlignmentRole) \
                & Qt.AlignmentFlag.AlignRight.value
    assert view.horizontalScrollBar().maximum() > 0     # the rest can be scrolled to
    assert down.width() < view.width() / 2              # and the names leave room for it
    names = [model.headerData(row, Qt.Orientation.Vertical) for row in range(model.rowCount())]
    assert names[0].startswith("Runoff_") and names[0].endswith("rage") and "…" in names[0]
    assert names[1].endswith("flow") and names[2:] == ["Rain.value", "Small.value"]
    assert model.headerData(0, Qt.Orientation.Vertical, Qt.ItemDataRole.ToolTipRole) == f"{long}.storage, in m3"
    for name in names:
        assert down.fontMetrics().horizontalAdvance(name) + 16 <= down.width()
    tab._statistics._copy_btn.click()
    assert f"\n{long}.storage\t" in QApplication.clipboard().text()
    label = tab._statistics._says
    assert label.height() >= label.heightForWidth(label.width()) and label.width() <= view.width()


def test_the_columns_say_what_they_are(tab_of):
    tab = tab_of({"Rain": [1, 2]})
    button(tab, STATISTICS).click()
    model = tab._statistics._view.model()
    tips = {head: model.headerData(column, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
            for column, head in enumerate(heads(model))}
    assert list(tips) == COLUMNS and all(tip.endswith(".") for tip in tips.values())
    assert all(word in tips["Days above 0"] for word in ("overflow", "shortage", "pumping", "very large flows"))
    assert "/day or /d" in tips["Total"] and "Peak" in tips["Total"]


def test_copied_statistics_have_a_number_in_each_cell(tab_of):
    many = tab_of({"Rain": np.arange(101.0)[:, None] * [1e6, 2e6], "Level": np.full((101, 2), 0.00012)},
                  units={"Rain": "m3/day"})
    button(many, STATISTICS).click()
    many._statistics._copy_btn.click()
    head, rain, level = (line.split("\t") for line in QApplication.clipboard().text().split("\n"))
    assert head == ["Series", *(f"{name}{end}" for name in COLUMNS for end in ("", "_p5", "_p95"))]
    assert rain[:7] == ["Rain.value", "50000000", "5000000", "95000000", "100000000", "10000000", "190000000"]
    assert level[1:4] == ["0.00012"] * 3 and level[13:16] == ["", "", ""]
    assert len(head) == len(rain) == len(level)

    one = tab_of({"Rain": [1234567.875, 0], "Bad": [NAN, 1]})
    button(one, STATISTICS).click()
    one._statistics._copy_btn.click()
    assert QApplication.clipboard().text().split("\n") == [
        "\t".join(["Series", *COLUMNS]), "Rain.value\t0\t1234567.875\t617283.9375\t0\t\t1",
        "Bad.value\tno number\tno number\tno number\tno number\t\tno number"]


def test_the_views_by_keyboard(window, qtbot):
    start(window)
    run(window, qtbot)
    dashboard = results_window(window)
    tab = dashboard._current_tab()
    tab._btn_chart.setFocus()
    views = [tab._plot, tab._table, tab._statistics]
    for text, view in zip((CHART, TABLE, STATISTICS), views):
        assert button(tab, text).text() == text and dashboard.focusWidget() is button(tab, text)
        QTest.keyClick(button(tab, text), Qt.Key.Key_Space)
        assert tab._stack.currentWidget() is view
        styles = [button(tab, other).styleSheet() == tab._btn_style_active for other in (CHART, TABLE, STATISTICS)]
        assert styles == [other is view for other in views]
        QTest.keyClick(button(tab, text), Qt.Key.Key_Tab)


# ── The boxes of the axes, and the line below ─────────────────────────────────

def test_both_boxes_of_the_y_axis_say_auto(tab_of):
    tab = tab_of({"Rain": [1, 5, 3]})
    before = tab._plot.ax1.get_ylim()
    assert [box.text() for box in (tab._y_lo, tab._y_hi)] == ["Auto", "Auto"]
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim() == before

    tab._y_hi.setValue(500_000_000)         # m3 in a large lake
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim() == (before[0], 500_000_000)
    tab._y_lo.setValue(-2)
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim() == (-2, 500_000_000)

    tab._reset_btn.click()
    assert [box.text() for box in (tab._y_lo, tab._y_hi)] == ["Auto", "Auto"]
    assert tab._plot.ax1.get_ylim() == before


@pytest.mark.parametrize("name", ["_y_lo", "_y_hi"])
@pytest.mark.parametrize("way", ["click at the left", "click at the right", "tab"])
def test_a_number_can_be_typed_over_auto(tab_of, qtbot, name, way):
    tab = tab_of({"Rain": [1, 5, 3]})
    before = tab._plot.ax1.get_ylim()
    box = getattr(tab, name)
    line = box.lineEdit()
    tab.activateWindow()
    if way == "tab":
        box.setFocus(Qt.FocusReason.TabFocusReason)
    else:
        at = QPoint(3 if "left" in way else line.width() - 3, line.height() // 2)
        QTest.mouseClick(line, Qt.MouseButton.LeftButton, pos=at)
    QTest.keyClicks(line, "12.5")
    assert box.value() == 12.5
    QTest.keyClick(line, Qt.Key.Key_Return)
    assert box.text() == "12.50"
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim()[name == "_y_hi"] == 12.5

    box.selectAll()                         # and an empty box is Auto again
    QTest.keyClick(line, Qt.Key.Key_Delete)
    QTest.keyClick(line, Qt.Key.Key_Return)
    assert box.text() == "Auto"
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim() == before


def test_reset_shows_all_again(tab_of):
    """Also after a range from a high number to a low one, which turns the chart round."""
    tab  = tab_of({"Rain": np.arange(100.0), "Flow": np.arange(100.0)})
    series_row(tab, "Flow")._axis_combo.setCurrentIndex(1)
    plot = tab._plot
    before = (plot.ax1.get_xlim(), plot.ax1.get_ylim(), plot.ax2.get_ylim())
    set_range(tab, 60, 40)
    tab._y_lo.setValue(70)
    tab._y_hi.setValue(30)
    tab._apply_btn.click()
    plot.ax2.set_ylim(3, 4)                 # as with the magnifying glass
    assert (plot.ax1.get_xlim(), plot.ax1.get_ylim()) == ((60, 40), (70, 30))
    tab._reset_btn.click()
    assert (plot.ax1.get_xlim(), plot.ax1.get_ylim(), plot.ax2.get_ylim()) == before


def test_the_arrows_of_a_box_start_at_0(tab_of):
    box = tab_of({"Rain": [1, 5, 3]})._y_hi
    box.stepDown()
    assert box.text() == "Auto"
    box.stepUp()
    assert box.text() == "0.00"
    box.stepDown()
    assert box.text() == "-1.00"


def test_auto_keeps_the_limits_of_the_chart(window, qtbot):
    graph = lake_model(["Lake"])
    graph.get_element_by_name("Lake_chart").y_max = 77.0
    start(window, graph=graph)
    run(window, qtbot)
    tab = results_window(window)._current_tab()
    before = tab._plot.ax1.get_ylim()
    assert before[1] == 77
    tab._y_hi.setValue(5)
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim() == (before[0], 5)
    tab._y_hi.setValue(tab._y_hi.minimum())
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim() == before
    tab._reset_btn.click()              # which shows all there is, as it always did
    whole = tab._plot.ax1.get_ylim()
    assert whole[1] < 10
    tab._apply_btn.click()
    assert tab._plot.ax1.get_ylim() == whole


@pytest.mark.parametrize("dt, end, text", [(0.25, 0.25, "0.25 days"), (7.0, 7.0, "7 days"), (1.0, 5.0, "1 day")])
def test_the_length_of_the_step_in_the_line_below(window, qtbot, dt, end, text):
    window._start_model(lake_model(), SimulationSettings(0.0, end, dt, "elapsed", None), saved=True)
    run(window, qtbot)
    assert f"•  Δt = {text}  •" in results_window(window)._status.currentMessage()
