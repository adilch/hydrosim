"""The range of many runs in the charts, the statistics of each series, and the boxes above them."""
import gc
import io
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
from hydrosim.gui.results import hydrograph_widget
from hydrosim.gui.results.hydrograph_widget import _COLOURS, ResultTab
from hydrosim.gui.results.statistics_view import number_texts
from hydrosim.model import editing
from hydrosim.model.base import SimulationSettings
from hydrosim.model.elements import Constant, Expression, RandomValue, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph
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
    window._toolbar._btn_results.click()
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
    """The table of the view with its headers, as it reads."""
    model = tab._statistics._view.model()
    show, across, down = Qt.ItemDataRole.DisplayRole, Qt.Orientation.Horizontal, Qt.Orientation.Vertical
    heads = [model.headerData(column, across, show) for column in range(model.columnCount())]
    return {model.headerData(row, down, show): {
                head: model.data(model.index(row, column), show) for column, head in enumerate(heads)}
            for row in range(model.rowCount())}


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
    for band, name, colour in zip(bands(tab), ("rain0", "rain1"), _COLOURS):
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
    colour = 1 - share * (1 - np.array(to_rgb(_COLOURS[0])))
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
    ("mm/day", True), ("m3/day", True), ("m³ / Day", True), ("ML/day", True), ("m3", False), ("m", False),
    ("m3/s", False), ("cfs", False), ("days", False), ("day", False), ("-", False), ("", False)])
def test_a_total_only_for_what_is_per_day(tab_of, units, filled):
    tab = tab_of({"A": [1, 2]}, units={"A": units})
    button(tab, STATISTICS).click()
    row = grid(tab)["A.value"]
    assert row["Total"] == ("3" if filled else "") and row["Last"] == "2"
    model = tab._statistics._view.model()
    tip = model.data(model.index(0, 4), Qt.ItemDataRole.ToolTipRole)
    assert ("per day" in tip) != filled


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
    assert tab._table._model.data(tab._table._model.index(0, 1)) == "5.0000"


# ── How they read ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("values, digits, texts", [
    ([82.1, 71.0, 97.3], 4, ["82.1", "71.0", "97.3"]),
    ([0.00012], 6, ["0.00012"]), ([12_345_678.0], 6, ["12,345,678"]), ([12_345_678.4], 6, ["12,345,678"]),
    ([1234.5678], 6, ["1,234.57"]), ([0.1 + 0.2], 6, ["0.3"]), ([0.0], 6, ["0"]), ([-0.0], 6, ["0"]),
    ([-0.004, 0.0, 100.0], 4, ["0", "0", "100"]), ([999.96], 4, ["1,000"]), ([-1234.5], 6, ["-1,234.5"]),
    ([0.00012, 0.0001, 0.000136], 4, ["0.000120", "0.000100", "0.000136"]),
    ([12_345_678, 10_000_000, 14_567_890.4], 4, ["12,345,678", "10,000,000", "14,567,890"]),
    ([1000.001, 1000.0, 1000.002], 4, ["1,000.001", "1,000.000", "1,000.002"]),      # which tells them apart
    ([5.0, 5.0, 5.0 + 1e-14], 4, ["5", "5", "5"]), ([0.0, 0.0, 0.5], 4, ["0.0", "0.0", "0.5"]),
    ([2e20, 1e20, 3e20], 4, ["2e+20", "1e+20", "3e+20"]), ([1.25e-12], 6, ["1.25e-12"]),
    ([NAN], 6, ["no number"]), ([INF], 6, ["infinite"]), ([5.25, -INF, INF], 4, ["5.25", "-infinite", "infinite"]),
], ids=str)
def test_numbers_can_be_read(values, digits, texts):
    assert number_texts(values, digits) == texts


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
    model, across, down = view.model(), view.horizontalHeader(), view.verticalHeader()
    for column in range(model.columnCount()):
        head = model.headerData(column, Qt.Orientation.Horizontal)
        assert across.sectionSize(column) >= across.fontMetrics().horizontalAdvance(head) + 12
        for row in range(model.rowCount()):
            text = model.data(model.index(row, column))
            assert across.sectionSize(column) >= view.fontMetrics().horizontalAdvance(text) + 12, text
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
    tips = {model.headerData(column, Qt.Orientation.Horizontal):
            model.headerData(column, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
            for column in range(model.columnCount())}
    assert list(tips) == COLUMNS and all(tip.endswith(".") for tip in tips.values())
    assert all(word in tips["Days above 0"] for word in ("overflow", "shortage", "pumping"))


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
