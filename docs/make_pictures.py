"""
Takes the pictures of the main window that README.md and docs/elements.md show, from the app itself:

    python docs/make_pictures.py

They are written over those in docs/. No window comes up, and nothing in the home folder of the
person who runs it is read or changed. The letters are those of Windows, so it runs only there.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

DOCS = Path(__file__).resolve().parent
HOME = tempfile.TemporaryDirectory(prefix="hydrosim-pictures-", ignore_cleanup_errors=True)

# Before Qt, HydroSim and matplotlib are loaded, as they read these only once
os.environ.update(
    QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="2",
    USERPROFILE=HOME.name, HOME=HOME.name, MPLCONFIGDIR=str(Path(HOME.name, "matplotlib")))
sys.path.insert(0, str(DOCS.parent))

from PyQt6.QtGui import QFontDatabase
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from hydrosim.__main__ import apply_look
from hydrosim.gui import autosaves
from hydrosim.gui.examples import EXAMPLES
from hydrosim.gui.main_window import MainWindow
from hydrosim.model import editing
from hydrosim.model.elements import Constant, Expression, TimeHistoryResult, WaterStore
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser

SIZE   = (1440, 860)
PIXELS = (2880, 1720)       # two for one

# Segoe UI in its three weights, and Consolas for formulas. Without a screen Qt finds no fonts
FONTS = ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "consola.ttf", "consolab.ttf")


# ── What each picture shows ───────────────────────────────────────────────────

def after_a_run(window: MainWindow) -> None:
    window._load_file(EXAMPLES["Hawkesbury water balance"])
    run(window)


def the_example_of_the_walk(window: MainWindow) -> None:
    window._load_file(EXAMPLES["Water supply system"])
    run(window)


def the_list_of_problems(window: MainWindow) -> None:
    window._load_file(small_dam())
    window._on_problems_clicked()
    select(window, "Runoff")


def the_details_panel(window: MainWindow) -> None:
    window._load_file(EXAMPLES["Hawkesbury water balance"])
    select(window, "SoilMoisture")


def the_start_page(window: MainWindow) -> None:
    """With files that do not exist: the picture shows no folder of the person who takes it."""
    window._save_prefs({"recent_files": [
        r"C:\Models\Upper Nepean\Storage yield 2026.hydrosim", r"C:\Models\Town supply\Dam and borehole.hydrosim"]})
    autosaves.folder().mkdir(parents=True, exist_ok=True)
    autosave = small_dam().replace(autosaves.new_file("Storage yield 2026"))
    model = json.loads(autosave.read_text(encoding="utf-8"))
    model["metadata"]["modified"] = "2026-12-24T16:05:00"       # without a zone, so it is the same everywhere
    autosave.write_text(json.dumps(model), encoding="utf-8")
    window.show_start_page()


# By the name of the file in docs/
PICTURES = {
    "screenshot":     after_a_run,
    "guide_start":    the_start_page,
    "guide_canvas":   the_example_of_the_walk,
    "guide_problems": the_list_of_problems,
    "guide_details":  the_details_panel,
}


def small_dam() -> Path:
    """A model with an error, a warning and a note. The guide explains all three below the picture."""
    graph  = ModelGraph()
    rain   = Constant("Rain", 12.0, "mm/day", "A wet day", position=(0.0, 0.0))
    area   = Constant("Catchment", 45.0, "km2", "The land that drains to the dam", position=(0.0, 100.0))
    runoff = Expression("Runoff", "Rain * Cachment * 0.6", "m3/day", "60 % of the rain runs off",
                        position=(220.0, 40.0))
    dam    = WaterStore("Dam", initial_storage=100.0, lower_bound=0.0, upper_bound=400.0, units="ML",
                        description="Serves the town", position=(440.0, 40.0))
    chart  = TimeHistoryResult("Dam_chart", description="What is in the dam", position=(660.0, 40.0))
    for element in (rain, area, runoff, dam, chart):
        editing.add(graph, element)
    editing.link(graph, runoff.id, "value", dam.id, "inflow")
    editing.link(graph, dam.id, "storage", chart.id, "series_1")
    path = Path(HOME.name, "Small dam.hydrosim")
    ModelSerialiser.save(graph, MainWindow._default_settings(), path)
    return path


# ── The window ────────────────────────────────────────────────────────────────

def run(window: MainWindow) -> None:
    window._on_run()
    while window._sim_thread is not None:
        QTest.qWait(20)
    if window._results_store is None:
        sys.exit(f"The run of '{window._get_model_name()}' gave no results, so there is no picture of them.")


def select(window: MainWindow, name: str) -> None:
    window._scene.element_items[window._graph.get_element_by_name(name).id].setSelected(True)


def end_at_messages() -> None:
    """A message box of the app would wait for a click that never comes, so it ends the script with its text."""
    def end(title: str, text: str) -> None:
        print(f"HydroSim shows a message, and no picture was taken of it. {title}: {text}", file=sys.stderr, flush=True)
        HOME.cleanup()
        os._exit(1)     # Qt may have called this, and would not let an exception through

    for name in ("question", "warning", "critical", "information", "about"):
        setattr(QMessageBox, name, lambda _parent, title, text, *_: end(title, text))
    QMessageBox.exec = lambda box: end(box.windowTitle(), box.text())


def load_fonts() -> None:
    folder = Path(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
    for name in FONTS:
        if QFontDatabase.addApplicationFont(str(folder / name)) < 0:
            sys.exit(f"The pictures need the fonts of Windows, and {folder / name} cannot be read.")


def take(name: str) -> None:
    """Take one picture, in a window of its own."""
    window = MainWindow()
    window.resize(*SIZE)
    window.show()
    QTest.qWait(50)
    PICTURES[name](window)
    QTest.qWait(400)        # until everything has its place
    picture = window.grab().toImage()
    picture.setDevicePixelRatio(1)
    path = DOCS / f"{name}.png"
    if (picture.width(), picture.height()) != PIXELS or not picture.save(str(path)):
        sys.exit(f"{path} was not taken: the picture has {picture.width()} x {picture.height()} pixels.")
    print(path)
    window.close()
    window.deleteLater()


def main() -> None:
    app = QApplication([])
    load_fonts()
    apply_look(app)
    end_at_messages()
    for name in PICTURES:
        take(name)
        app.processEvents()


if __name__ == "__main__":
    main()
