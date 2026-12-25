"""The models that come with HydroSim, for File > Open Example and the first start."""
from __future__ import annotations

from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "resources" / "examples"

# In the order of the menu. An opened example has its name until it is saved
EXAMPLES: dict[str, Path] = {
    "Simple water balance": FOLDER / "simple_water_balance.hydrosim",
    "Water supply system": FOLDER / "water_supply_system.hydrosim",
}

# What the first start offers: small enough to be understood at a glance
FIRST = "Simple water balance"


def example_name(path: Path) -> str | None:
    """The name of the example that a path leads to, or None for any other file."""
    path = path.resolve()
    return next((name for name, example in EXAMPLES.items() if example == path), None)
