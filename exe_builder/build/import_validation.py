"""Source checks performed before committing configuration imports."""

from pathlib import Path


def validate_import_sources(builder, setup):
    if builder == "installer":
        settings = setup["settings"]
        name = setup["name"]
        sources = [("files_page.executable_input", settings["files_page.executable_input"], "file", True)]
        sources += [(key, settings[key], "file", False) for key in (
            "compiler_page.icon_input", "documentation_page.license_input",
            "documentation_page.before_input", "documentation_page.after_input")]
        sources += [(f"files[{index}]", path, kind, True)
                    for index, (kind, path) in enumerate(settings["files"])]
    else:
        name = setup.get("name", "Unnamed")
        keys = ("interpreter", "script") if builder == "python" else ("project",)
        sources = [(key, setup[key], "file", True) for key in keys]
        sources.append(("icon", setup["icon"], "file", False))
    errors = []
    for field, path, kind, required in sources:
        if not path and not required:
            continue
        try:
            valid = bool(path.strip()) and (Path(path).is_dir() if kind == "folder" else Path(path).is_file())
        except (OSError, ValueError):
            valid = False
        if not valid:
            errors.append(f"{field}: expected an existing {kind}: {path or '(empty)'}")
    if errors:
        raise ValueError(f"Configuration '{name}' has invalid sources:\n" + "\n".join(errors))
