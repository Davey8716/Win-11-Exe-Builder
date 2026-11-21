"""Local destinations corresponding to installer review folder names."""
import os
from pathlib import Path


def installation_folder(config):
    if not config.folder:
        return ""
    if config.location == 2:
        base = config.custom_location
    elif config.location == 1 or (config.location == 0 and config.mode != "admin"):
        base = str(Path(os.environ["LOCALAPPDATA"]) / "Programs") if os.environ.get("LOCALAPPDATA") else ""
    elif config.location == 0:
        base = os.environ.get("ProgramFiles", r"C:\Program Files")
    else:
        return ""
    return str(Path(base) / config.folder) if base else ""


def start_menu_folder(config):
    folder = config.shortcuts.get("folder")
    if config.shortcuts.get("no_folder", True) or not folder:
        return ""
    base = os.environ.get("ProgramData", r"C:\ProgramData") if config.mode == "admin" else os.environ.get("APPDATA", "")
    return str(Path(base) / "Microsoft/Windows/Start Menu/Programs" / folder) if base else ""
