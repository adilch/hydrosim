"""The models that come with HydroSim, for Home > Examples and the first start."""
from __future__ import annotations

import os
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "resources" / "examples"

# In the order of the menu. An opened example has its name until it is saved
EXAMPLES: dict[str, Path] = {
    "Simple water balance": FOLDER / "simple_water_balance.hydrosim",
    "Hawkesbury water balance": FOLDER / "Hawkesbury_Water_Balance_2020.hydrosim",
    "Blue Mountains reservoir": FOLDER / "BlueMountains_Reservoir_2020.hydrosim",
    "Water supply system": FOLDER / "water_supply_system.hydrosim",
}

# What each example shows, in one sentence without a full stop
ABOUT: dict[str, str] = {
    "Simple water balance":
        "Rain, runoff and one soil store over a year: five elements to start with",
    "Hawkesbury water balance":
        "A catchment with a soil store and shallow groundwater, day by day through 2020",
    "Blue Mountains reservoir":
        "A reservoir whose level and area follow its volume, with runoff in and evaporation out",
    "Water supply system":
        "A dam that supplies a town and a farm, in 100 runs with random rain",
}

# What the first start offers: small enough to be understood at a glance
FIRST = "Simple water balance"


def is_among_the_examples(path: Path) -> bool:
    """
    True if a path leads into the folder of the examples or one below it, whether there is
    something or not, and however it is spelled, such as \\\\localhost\\C$\\...
    """
    for folder in path.resolve().parents:
        try:
            if os.path.samefile(folder, FOLDER):
                return True
        except OSError:     # there is no such folder yet
            pass
    return False


def example_name(path: Path) -> str | None:
    """The name of the example that a path leads to, or None for any other file."""
    path = path.resolve()
    return next((name for name, example in EXAMPLES.items() if example == path), None)
