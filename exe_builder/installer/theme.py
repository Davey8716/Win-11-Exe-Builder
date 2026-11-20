"""Shared Installer Builder and standalone runtime appearance.

This module deliberately has no imports from the builder application.
"""
import ctypes
from ctypes import wintypes
from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

WINDOW = "#282832"
PANEL = "#3a4860"
BUTTON = "#4a6fa8"
BUTTON_HOVER = "#6085be"
SUCCESS = "#11bd27"


def asset_path(name):
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    # Generated setup EXEs bundle theme_assets; the frozen builder bundles Icons.
    folder = root / "theme_assets"
    if not folder.is_dir():
        folder = root / "Icons"
    return (folder / name).as_posix()


def installer_stylesheet(*, use_runtime_font=True):
    check = asset_path("check_black.svg")
    disabled_check = asset_path("check_disabled.svg")
    up = asset_path("scroll_up_white.svg")
    down = asset_path("scroll_down_white.svg")
    font = "font: bold 12pt 'Rubik', 'Segoe UI';" if use_runtime_font else ""
    return f"""
        QWidget {{ color: white; {font} }}
        QLabel, QCheckBox, QRadioButton {{ background: transparent; }}
        QLineEdit, QComboBox, QListWidget, QPlainTextEdit, QTextEdit {{
            background: {PANEL}; color: white; border: 2px solid black;
            border-radius: 4px; padding: 5px; selection-background-color: {BUTTON}; }}
        QComboBox QAbstractItemView {{ background: {PANEL}; color: white;
            selection-background-color: {BUTTON}; border: 2px solid black; }}
        QPushButton {{ background: {BUTTON}; color: white; border: 2px solid black;
            border-radius: 4px; padding: 6px 9px; }}
        QPushButton:enabled:hover:!pressed {{ background: {BUTTON_HOVER}; }}
        QPushButton:pressed {{ background: {PANEL}; }}
        QPushButton:focus, QLineEdit:focus, QComboBox:focus {{ border-color: #50beff; }}
        QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled {{
            background: #3c3c3c; color: #aaaaaa; border-color: black; }}
        QCheckBox:disabled, QRadioButton:disabled {{ color: #aaaaaa; }}
        QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px;
            border: 2px solid #aaaaaa; border-radius: 3px; background: {PANEL}; }}
        QRadioButton::indicator {{ border-radius: 8px; }}
        QCheckBox::indicator:checked {{ background: {SUCCESS}; image: url("{check}"); }}
        QRadioButton::indicator:checked {{ background: {SUCCESS}; }}
        QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ background: #3c3c3c; }}
        QCheckBox::indicator:checked:disabled {{ image: url("{disabled_check}"); }}
        QProgressBar {{ border: 1px solid black; border-radius: 3px;
            background: #3c3c3c; color: white; text-align: center; min-height: 18px; }}
        QProgressBar::chunk {{ background: {SUCCESS}; }}
        QWizardPage {{ background: {PANEL};
            border: 2px solid black; border-radius: 6px; }}
        QLabel#installerHeading {{ font-size: 14pt; font-weight: 700; }}
        QScrollArea {{ border: 0; }}
        QScrollBar:vertical {{ background: {WINDOW}; width: 16px; margin: 16px 0; }}
        QScrollBar::handle:vertical {{ background: {BUTTON}; min-height: 24px;
            border: 1px solid black; border-radius: 3px; }}
        QScrollBar::handle:vertical:hover {{ background: #5d6b83; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            background: {PANEL}; height: 16px; subcontrol-origin: margin; }}
        QScrollBar::sub-line:vertical {{ subcontrol-position: top; }}
        QScrollBar::add-line:vertical {{ subcontrol-position: bottom; }}
        QScrollBar::up-arrow:vertical {{ image: url("{up}"); width: 10px; height: 10px; }}
        QScrollBar::down-arrow:vertical {{ image: url("{down}"); width: 10px; height: 10px; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QToolTip {{ background: {WINDOW}; color: white; border: 1px solid black; }}
    """


def configure_installer_theme(app):
    """Apply before constructing windows, including startup error dialogs."""
    # Clear the stylesheet proxy before replacing the underlying Qt style.
    app.setStyleSheet("")
    app.setStyle("Fusion")
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Dark)
    palette = QPalette()
    roles = {
        "Window": WINDOW, "WindowText": "#ffffff", "Base": PANEL,
        "AlternateBase": WINDOW, "Text": "#ffffff", "Button": BUTTON,
        "ButtonText": "#ffffff", "ToolTipBase": WINDOW, "ToolTipText": "#ffffff",
        "Highlight": BUTTON, "HighlightedText": "#ffffff", "Link": "#50beff",
        "LinkVisited": "#b6a5ff", "PlaceholderText": "#aaaaaa",
        "Light": "#5d6b83", "Midlight": BUTTON, "Mid": PANEL,
        "Dark": "#191919", "Shadow": "#000000",
    }
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
        for role, color in roles.items():
            palette.setColor(group, getattr(QPalette.ColorRole, role), QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#aaaaaa"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor("#3c3c3c"))
    app.setPalette(palette)
    family = "Rubik" if "Rubik" in QFontDatabase.families() else "Segoe UI"
    app.setFont(QFont(family, 12, QFont.Weight.Bold))
    app.setStyleSheet(installer_stylesheet())


def apply_title_bar_theme(window):
    if sys.platform != "win32":
        return
    try:
        setter = ctypes.windll.dwmapi.DwmSetWindowAttribute
        setter.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        setter.restype = ctypes.c_long
        for attribute, value in ((20, 1), (35, 0x00322828), (36, 0x00FFFFFF), (34, 0x00322828)):
            color = wintypes.DWORD(value)
            setter(int(window.winId()), attribute, ctypes.byref(color), ctypes.sizeof(color))
    except (AttributeError, OSError, TypeError, ValueError):
        pass
