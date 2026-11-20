"""Filesystem-only source auditing, suitable for background workers."""
import stat
from pathlib import Path


def missing_sources(settings):
    entries = list(settings.get("files", []))
    executable = settings.get("files_page.executable_input", "").strip()
    if executable:
        entries.insert(0, ("file", executable))
    missing, errors = [], []
    for kind, path in entries:
        try:
            mode = Path(path).stat().st_mode
            valid = stat.S_ISDIR(mode) if kind == "folder" else stat.S_ISREG(mode)
        except (FileNotFoundError, NotADirectoryError):
            valid = False
        except OSError as error:
            errors.append(f"Could not check source {path}: {error}")
            continue
        if not valid:
            missing.append(path)
    return missing, errors


def audit_sources(snapshot, _password, _artifact, check):
    settings, root = snapshot
    from .setup_presets import PresetStore
    missing, errors = missing_sources(settings)
    invalid = []
    try:
        presets, _ = PresetStore(root).list_presets()
    except OSError as error:
        return settings, missing, [], errors + [f"Could not check saved configurations: {error}"]
    for preset in presets:
        check()
        paths, failures = missing_sources(preset["settings"])
        errors.extend(failures)
        if paths:
            invalid.append((preset, paths))
    return settings, missing, invalid, errors
