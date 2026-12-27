from hydrosim.model.base import ElementBase
from hydrosim.model.elements.constant      import Constant
from hydrosim.model.elements.timeseries    import TimeSeries
from hydrosim.model.elements.waterstore    import WaterStore
from hydrosim.model.elements.reservoir     import Reservoir
from hydrosim.model.elements.expression    import Expression
from hydrosim.model.elements.timehistory   import TimeHistoryResult
from hydrosim.model.elements.lag           import Lag
from hydrosim.model.elements.running_total import RunningTotal
from hydrosim.model.elements.sum           import Sum
from hydrosim.model.elements.splitter      import Splitter
from hydrosim.model.elements.allocator     import Allocator
from hydrosim.model.elements.pool          import Pool
from hydrosim.model.elements.routing       import Routing
from hydrosim.model.elements.lookup_table  import LookupTable
from hydrosim.model.elements.schedule      import Schedule
from hydrosim.model.elements.selector      import Selector
from hydrosim.model.elements.switch        import Switch
from hydrosim.model.elements.peak          import Peak
from hydrosim.model.elements.random_value  import RandomValue
from hydrosim.model.elements.rain_generator import RainGenerator

# Every element there is, by the name of its type in a file
ELEMENT_TYPES: dict[str, type[ElementBase]] = {
    cls.__name__: cls
    for cls in (Constant, TimeSeries, WaterStore, Reservoir, Expression,
                TimeHistoryResult, Lag, RunningTotal, Sum, Splitter, Allocator, Pool, Routing,
                LookupTable, Schedule, Selector, Switch, Peak, RandomValue, RainGenerator)
}

__all__ = ["Constant", "TimeSeries", "WaterStore", "Reservoir",
           "Expression", "TimeHistoryResult", "Lag", "RunningTotal", "Sum", "Splitter",
           "Allocator", "Pool", "Routing", "LookupTable", "Schedule", "Selector", "Switch", "Peak",
           "RandomValue", "RainGenerator", "ELEMENT_TYPES"]
