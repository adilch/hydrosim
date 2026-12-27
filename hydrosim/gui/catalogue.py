"""
The elements that can be put into a model: what each is called, where it stands in the
Build tab, its icon, its colour and its dialog. The Build tab, the canvas, the dialogs
and the window all read it from here.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from PyQt6.QtGui import QPixmap

from hydrosim.gui import icons
from hydrosim.gui.dialogs import BaseElementDialog
from hydrosim.gui.dialogs.constant_dialog import ConstantDialog
from hydrosim.gui.dialogs.expression_dialog import ExpressionDialog
from hydrosim.gui.dialogs.field_dialog import FieldDialog
from hydrosim.gui.dialogs.reservoir_dialog import ReservoirDialog
from hydrosim.gui.dialogs.timehistory_dialog import TimeHistoryDialog
from hydrosim.gui.dialogs.timeseries_dialog import TimeSeriesDialog
from hydrosim.gui.dialogs.waterstore_dialog import WaterStoreDialog
from hydrosim.gui.styles.theme import CAT_COLOURS
from hydrosim.model.elements import ELEMENT_TYPES


@dataclass(frozen=True)
class Entry:
    """One type of element."""
    type_name:   str        # its class in hydrosim.model.elements
    label:       str
    description: str        # one short sentence for the user, without a full stop
    group:       str        # one of GROUPS
    icon:        str        # a file in resources/icons, without its ending
    dialog:      type[BaseElementDialog]

    @cached_property
    def colour(self) -> str:
        """That of its category, wherever the element is shown."""
        an_element = ELEMENT_TYPES[self.type_name](self.label)      # only that knows its category
        return CAT_COLOURS[an_element.category.value]

    def pixmap(self, size: int) -> QPixmap:
        """The icon in the colour of the element, sharp on a screen of any scale."""
        return icons.pixmap(self.icon, size, self.colour)


GROUPS = INPUTS, STORES, FLOWS, FORMULAS, RESULTS = (
    "Inputs", "Stores", "Flows", "Formulas and logic", "Results")

ENTRIES: tuple[Entry, ...] = (
    Entry("Constant", "Constant", "One number that stays the same for the whole run",
          INPUTS, "constant", ConstantDialog),
    Entry("TimeSeries", "Time Series", "Values that change with time, typed in or from a CSV file",
          INPUTS, "timeseries", TimeSeriesDialog),
    Entry("LookupTable", "Lookup Table", "Value read from a curve or pattern",
          INPUTS, "lookup_table", FieldDialog),
    Entry("Schedule", "Schedule", "Value that applies at set times",
          INPUTS, "schedule", FieldDialog),
    Entry("RandomValue", "Random Value", "Value drawn from a distribution",
          INPUTS, "random_value", FieldDialog),
    Entry("RainGenerator", "Rain Generator", "Made-up daily rain by month",
          INPUTS, "rain_generator", FieldDialog),
    Entry("WaterStore", "Water Store", "Tank, soil or groundwater with one flow in and one out",
          STORES, "waterstore", WaterStoreDialog),
    Entry("Reservoir", "Reservoir", "Dam that also gives its water level and surface area",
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
    Entry("TimeHistoryResult", "Time History", "Chart of the results over time",
          RESULTS, "timehistory", TimeHistoryDialog),
)

_BY_TYPE = {entry.type_name: entry for entry in ENTRIES}


def entry(type_name: str) -> Entry:
    """The entry of a type of element, given the name of its class."""
    return _BY_TYPE[type_name]
