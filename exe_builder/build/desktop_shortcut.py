"""Create a desktop shortcut through Explorer's classic context menu."""
import os
import shutil
import time
from pathlib import Path

from .taskbar_pin import pin_executable


def _same_path(left, right):
    return bool(left) and os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def create_desktop_shortcut(executable, on_stage=None, *, start_folder=None):
    import pythoncom
    import win32com.client

    executable = os.path.abspath(executable)
    pythoncom.CoInitialize()
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        desktop = shell.SpecialFolders("Desktop")
        folder = Path(executable).parent
        destination = Path(desktop) / (Path(executable).stem + ".lnk")
        if destination.exists() and not _same_path(shell.CreateShortcut(str(destination)).TargetPath, executable):
            raise FileExistsError(f"A different shortcut already exists: {destination}")
        before = {os.path.normcase(str(path)) for path in folder.glob("*.lnk")}
        options = {"start_folder": start_folder} if start_folder else {}
        success, diagnostic = pin_executable(
            executable, on_stage=on_stage, menu_action="Create shortcut", **options)
        if not success:
            raise OSError(diagnostic)
        deadline = time.monotonic() + 5
        candidates = []
        while time.monotonic() < deadline:
            candidates = [path for path in folder.glob("*.lnk") if os.path.normcase(str(path)) not in before]
            if candidates:
                break
            time.sleep(0.1)
        if len(candidates) != 1 or not _same_path(shell.CreateShortcut(str(candidates[0])).TargetPath, executable):
            raise OSError("The new shortcut could not be identified and verified in the output folder.")
        created = candidates[0]
        if destination.exists() and not _same_path(shell.CreateShortcut(str(destination)).TargetPath, executable):
            raise FileExistsError(f"A different shortcut already exists: {destination}")
        if not _same_path(str(created), str(destination)):
            shutil.move(str(created), str(destination))
        return str(destination)
    finally:
        pythoncom.CoUninitialize()
