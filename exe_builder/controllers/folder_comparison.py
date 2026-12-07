"""Match immediate folder names in the projects and output master folders."""
from pathlib import Path


def create_missing_project_folders(projects, output):
    projects_path = Path(projects).resolve(strict=True)
    output_path = Path(output).resolve(strict=True)
    if not projects_path.is_dir() or not output_path.is_dir():
        raise ValueError("Both master folders must exist.")
    if (projects_path == output_path or projects_path in output_path.parents
            or output_path in projects_path.parents):
        raise ValueError("Choose separate master folders that are not inside one another.")

    # Capture both sides before creating anything, so each missing name is handled once.
    project_items = {p.name.casefold(): p for p in projects_path.iterdir()}
    output_items = {p.name.casefold(): p for p in output_path.iterdir()}
    created, errors = [], []
    for source_items, destination_items, destination, label in (
        (project_items, output_items, output_path, "Output"),
        (output_items, project_items, projects_path, "Projects"),
    ):
        for key, item in sorted(source_items.items()):
            if not item.is_dir():
                continue
            match = destination_items.get(key)
            if match is not None:
                if not match.is_dir() or match.name != item.name:
                    errors.append(f"{label} / {item.name}: an item with a conflicting name already exists")
                continue
            try:
                (destination / item.name).mkdir()
                created.append((label, item.name))
            except OSError as error:
                errors.append(f"{label} / {item.name}: {error}")
    return created, errors
