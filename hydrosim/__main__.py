"""Entry point: python -m hydrosim"""
from __future__ import annotations

import os
import sys


def _apply_light_palette(app) -> None:
    """
    Set an explicit light QPalette on the application so every colour role
    has a known value.  This prevents Windows dark mode (or any other OS
    theme) from injecting dark backgrounds / white-on-white text into native
    widget rendering (dropdown popups, scrollbars, list views, etc.).
    """
    from PyQt6.QtGui import QColor, QPalette
    from hydrosim.gui.styles import theme

    Role = QPalette.ColorRole
    usual = {
        Role.Window:          theme.APP_BG,
        Role.WindowText:      theme.TEXT_PRIMARY,
        Role.Base:            theme.PANEL_BG,
        Role.AlternateBase:   theme.SURFACE_QUIET,
        Role.Text:            theme.TEXT_PRIMARY,
        Role.PlaceholderText: theme.TEXT_SECONDARY,
        Role.Button:          theme.PANEL_BG,
        Role.ButtonText:      theme.TEXT_PRIMARY,
        Role.BrightText:      theme.ON_ACCENT,
        Role.Highlight:       theme.SEL_BLUE,
        Role.HighlightedText: theme.ON_ACCENT,
        Role.Link:            theme.SEL_BLUE,
        Role.LinkVisited:     theme.SEL_BLUE,
        Role.Mid:             theme.BORDER_SUBTLE,
        Role.Light:           theme.PANEL_BG,
        Role.Midlight:        theme.APP_BG,
        Role.Dark:            theme.BORDER_SUBTLE,
        Role.Shadow:          theme.BORDER_STRONG,
        Role.ToolTipBase:     theme.TOOLTIP_BG,
        Role.ToolTipText:     theme.ON_ACCENT,
    }
    off = {
        Role.Window:          theme.SURFACE_QUIET,
        Role.WindowText:      theme.TEXT_TERTIARY,
        Role.Base:            theme.SURFACE_QUIET,
        Role.Text:            theme.TEXT_TERTIARY,
        Role.Button:          theme.SURFACE_QUIET,
        Role.ButtonText:      theme.TEXT_TERTIARY,
        Role.Highlight:       theme.BORDER_SUBTLE,
        Role.HighlightedText: theme.TEXT_SECONDARY,
    }

    p = QPalette()
    for group, colours in ((QPalette.ColorGroup.Active, usual), (QPalette.ColorGroup.Inactive, usual),
                           (QPalette.ColorGroup.Disabled, off)):
        for role, colour in colours.items():
            p.setColor(group, role, QColor(colour))

    app.setPalette(p)


def apply_look(app) -> None:
    """Give the application its style, colours, fonts and style sheet."""
    from PyQt6.QtCore import QDir
    from hydrosim.gui import icons
    from hydrosim.gui.styles import theme

    # ── Force light palette regardless of Windows dark mode ──────────────
    # Qt6 on Windows inherits the system palette (dark or light) for native
    # widget rendering.  Setting Fusion style + an explicit light palette
    # ensures consistent colours on every OS and mode.
    app.setStyle("Fusion")
    _apply_light_palette(app)

    # The fonts are those of the system, there are none in the app
    app.setFont(theme.font(12))

    # Apply global stylesheet (on top of the explicit palette). Its pictures are named
    # as icons:tick.svg, which works from any folder that the app is started in.
    QDir.setSearchPaths("icons", [icons.folder_of_signs().name])
    app.setStyleSheet(theme.stylesheet())


def offer_a_model(window) -> None:
    """
    To call before the window is shown: offer to restore an autosave. Without one,
    offer an example at the first start, which is the one without preferences.
    """
    if window.check_autosave_recovery() or window._prefs_path().exists():
        return

    from PyQt6.QtWidgets import QMessageBox
    from hydrosim.gui import examples
    reply = QMessageBox.question(
        window,
        "Welcome to HydroSim v0.1.0",
        "Welcome!\n\nWould you like to open a small example model to get started?\n"
        "You find all examples later in File > Open Example.",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    # An example is no recent file, so opening it would not leave any preferences
    window._save_prefs(window._load_prefs())
    if reply == QMessageBox.StandardButton.Yes:
        window._load_file(examples.EXAMPLES[examples.FIRST])


def main() -> None:
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"

    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import Qt

    app = QApplication(sys.argv)
    app.setApplicationName("HydroSim")
    app.setApplicationVersion("0.1.0")
    app.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    apply_look(app)

    from hydrosim.gui import faults
    from hydrosim.gui.main_window import MainWindow
    window = MainWindow()
    faults.report_to(window.report_fault)
    offer_a_model(window)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
