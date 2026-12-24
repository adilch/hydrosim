"""
The elements that can be put into a model: what each is called, where it stands in the
list, its icon and its dialog. The list, the canvas, the dialogs and the window all
read it from here.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QGuiApplication, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from hydrosim.gui.dialogs import BaseElementDialog
from hydrosim.gui.dialogs.constant_dialog import ConstantDialog
from hydrosim.gui.dialogs.expression_dialog import ExpressionDialog
from hydrosim.gui.dialogs.field_dialog import FieldDialog
from hydrosim.gui.dialogs.reservoir_dialog import ReservoirDialog
from hydrosim.gui.dialogs.timehistory_dialog import TimeHistoryDialog
from hydrosim.gui.dialogs.timeseries_dialog import TimeSeriesDialog
from hydrosim.gui.dialogs.waterstore_dialog import WaterStoreDialog

_ICONS = Path(__file__).parent.parent / "resources" / "icons"


@dataclass(frozen=True)
class Entry:
    """One type of element."""
    type_name:   str        # its class in hydrosim.model.elements
    label:       str
    description: str
    group:       str        # one of GROUPS
    icon:        str        # a file in resources/icons, without its ending
    dialog:      type[BaseElementDialog]

    def pixmap(self, size: int, colour: str) -> QPixmap:
        """The icon in one colour, sharp on a screen of any scale."""
        svg = (_ICONS / f"{self.icon}.svg").read_text(encoding="utf-8")
        renderer = QSvgRenderer(svg.replace("currentColor", colour).encode("utf-8"))
        scale = QGuiApplication.instance().devicePixelRatio()
        pixmap = QPixmap(round(size * scale), round(size * scale))
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        return pixmap


GROUPS = INPUTS, STORES, FLOWS, FORMULAS, RESULTS = (
    "Inputs", "Stores", "Flows", "Formulas and logic", "Results")

ENTRIES: tuple[Entry, ...] = (
    Entry("Constant", "Constant", "Fixed scalar value",
          INPUTS, "constant", ConstantDialog),
    Entry("TimeSeries", "Time Series", "Time-varying input from table",
          INPUTS, "timeseries", TimeSeriesDialog),
    Entry("LookupTable", "Lookup Table", "Value read from a curve or pattern",
          INPUTS, "lookup_table", FieldDialog),
    Entry("Schedule", "Schedule", "Value that applies at set times",
          INPUTS, "schedule", FieldDialog),
    Entry("RandomValue", "Random Value", "Value drawn from a distribution",
          INPUTS, "random_value", FieldDialog),
    Entry("RainGenerator", "Rain Generator", "Made-up daily rain by month",
          INPUTS, "rain_generator", FieldDialog),
    Entry("WaterStore", "Water Store", "Bounded storage with routing",
          STORES, "waterstore", WaterStoreDialog),
    Entry("Reservoir", "Reservoir", "Storage with E-V bathymetry",
          STORES, "reservoir", ReservoirDialog),
    Entry("RunningTotal", "Running Total", "Sum of a rate over time",
          STORES, "running_total", FieldDialog),
    Entry("Pool", "Pool", "Store with several inflows and users",
          STORES, "pool", FieldDialog),
    Entry("Lag", "Lag", "Value as it was some days ago",
          FLOWS, "lag", FieldDialog),
    Entry("Sum", "Sum", "Adds up everything linked to it",
          FLOWS, "sum", FieldDialog),
    Entry("Splitter", "Splitter", "Divides a flow among outlets",
          FLOWS, "splitter", FieldDialog),
    Entry("Allocator", "Allocator", "Shares a supply by priority",
          FLOWS, "allocator", FieldDialog),
    Entry("Routing", "Routing", "Delays and spreads a flow downstream",
          FLOWS, "routing", FieldDialog),
    Entry("Expression", "Expression", "Formula using other elements",
          FORMULAS, "expression", ExpressionDialog),
    Entry("Selector", "Selector", "One of several formulas, by conditions",
          FORMULAS, "selector", FieldDialog),
    Entry("Switch", "Switch", "On at one level, off at another",
          FORMULAS, "switch", FieldDialog),
    Entry("Peak", "Peak", "Highest or lowest value so far",
          FORMULAS, "peak", FieldDialog),
    Entry("TimeHistoryResult", "Time History", "Hydrograph result viewer",
          RESULTS, "timehistory", TimeHistoryDialog),
)

_BY_TYPE = {entry.type_name: entry for entry in ENTRIES}


def entry(type_name: str) -> Entry:
    """The entry of a type of element, given the name of its class."""
    return _BY_TYPE[type_name]
