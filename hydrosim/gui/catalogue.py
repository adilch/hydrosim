"""
The elements that can be put into a model: what each is called, where it stands in the
Build tab, its icon and its colour. The Build tab, the canvas, the details panel and the
window all read it from here.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from PyQt6.QtGui import QPixmap

from hydrosim.gui import icons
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
          INPUTS, "constant"),
    Entry("TimeSeries", "Time Series", "Values that change with time, typed in or from a CSV file",
          INPUTS, "timeseries"),
    Entry("LookupTable", "Lookup Table", "Value read from a curve or pattern",
          INPUTS, "lookup_table"),
    Entry("Schedule", "Schedule", "Value that applies at set times",
          INPUTS, "schedule"),
    Entry("RandomValue", "Random Value", "Value drawn from a distribution",
          INPUTS, "random_value"),
    Entry("RainGenerator", "Rain Generator", "Made-up daily rain by month",
          INPUTS, "rain_generator"),
    Entry("WaterStore", "Water Store", "Tank, soil or groundwater with one flow in and one out",
          STORES, "waterstore"),
    Entry("Reservoir", "Reservoir", "Dam that also gives its water level and surface area",
          STORES, "reservoir"),
    Entry("RunningTotal", "Running Total", "Sum of a rate over time",
          STORES, "running_total"),
    Entry("Pool", "Pool", "Store with several inflows and users",
          STORES, "pool"),
    Entry("Lag", "Lag", "Value as it was some days ago",
          FLOWS, "lag"),
    Entry("Sum", "Sum", "Adds up everything linked to it",
          FLOWS, "sum"),
    Entry("Splitter", "Splitter", "Divides a flow among outlets",
          FLOWS, "splitter"),
    Entry("Allocator", "Allocator", "Shares a supply by priority",
          FLOWS, "allocator"),
    Entry("Routing", "Routing", "Delays and spreads a flow downstream",
          FLOWS, "routing"),
    Entry("Expression", "Expression", "Formula using other elements",
          FORMULAS, "expression"),
    Entry("Selector", "Selector", "One of several formulas, by conditions",
          FORMULAS, "selector"),
    Entry("Switch", "Switch", "On at one level, off at another",
          FORMULAS, "switch"),
    Entry("Peak", "Peak", "Highest or lowest value so far",
          FORMULAS, "peak"),
    Entry("TimeHistoryResult", "Time History", "Chart of the results over time",
          RESULTS, "timehistory"),
)

_BY_TYPE = {entry.type_name: entry for entry in ENTRIES}


def entry(type_name: str) -> Entry:
    """The entry of a type of element, given the name of its class."""
    return _BY_TYPE[type_name]
