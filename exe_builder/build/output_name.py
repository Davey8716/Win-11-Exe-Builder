"""Derive and validate executable names from selected output folders."""
import ntpath
import re


def python_version_suffix(python_path):
    parent = ntpath.basename(ntpath.dirname(python_path or "")).lower()
    if parent.startswith("python"):
        raw = parent[len("python"):]
        if raw.isdigit():
            return f"py{raw[0]}.{raw[1:]}" if len(raw) > 1 else f"py{raw}"
    return "py"


def output_folder_name(path):
    path = (path or "").strip()
    if not path:
        return ""
    return ntpath.basename(ntpath.normpath(path))


def executable_name_error(name):
    if not name:
        return "Enter an executable name or use an output folder with a usable name."
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if (name in {".", ".."} or name.endswith((" ", ".")) or name.lower().endswith(".exe")
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or name.split(".")[0].upper() in reserved):
        return "Executable filename contains invalid characters, a reserved name, a path, or the .exe extension."
    return ""
