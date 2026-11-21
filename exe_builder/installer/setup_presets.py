"""Local, password-free wizard presets. Paths reference the original source files."""
import json
import os
from pathlib import Path
import tempfile
import uuid
from .setup_config import windows_name
from exe_builder.build.import_validation import validate_import_sources

from PySide6.QtCore import QSignalBlocker, QStandardPaths


# Explicit bindings keep persisted state independent of widget discovery/order.
TEXT_FIELDS = {
    "info_page": ("name_input", "version_input", "publisher_input", "website_input"),
    "folder_page": ("custom_input", "folder_input"),
    "files_page": ("executable_input",),
    "shortcuts_page": ("folder_input",),
    "documentation_page": ("license_input", "before_input", "after_input"),
    "compiler_page": ("output_folder_input", "filename_input", "icon_input"),
}
BOOL_FIELDS = {
    "info_page": ("sync_exe_name",),
    "folder_page": ("allow_change",),
    "files_page": ("launch_after_install",),
    "shortcuts_page": ("no_start_menu_folder", "allow_folder_change", "allow_no_folder",
                       "website_shortcut", "desktop_shortcut"),
    "uninstaller_page": ("create_uninstaller", "register_app"),
    "install_mode_page": ("administrative_mode", "ask_at_startup", "allow_command_line_override"),
    "compiler_page": ("encrypt_files", "sync_exe_name"),
}


def capture_settings(window, *, normalize=True):
    if normalize:
        window.compiler_page.normalize_filename()
    result = {}
    for bindings, getter in ((TEXT_FIELDS, "text"), (BOOL_FIELDS, "isChecked")):
        for page, fields in bindings.items():
            for field in fields:
                result[f"{page}.{field}"] = getattr(getattr(getattr(window, page), field), getter)()
    result.update(
        location=window.folder_page.location_input.currentIndex(),
        files=[list(entry) for entry in window.files_page.selected_entries()],
        folder_edited=window.folder_page.folder_edited,
        shortcuts_edited=window.shortcuts_page.folder_edited,
        password_required=bool(window.compiler_page.password_input.text())
        or window.compiler_page.needs_password(),
    )
    result["compiler_page.encrypt_files"] = window.compiler_page.encrypt_preference
    result["compiler_page.filename_input"] = window.compiler_page.effective_filename()
    return result


def migrate_settings(settings):
    if isinstance(settings, dict):
        settings = dict(settings)
        settings.setdefault("info_page.sync_exe_name", False)
        settings.setdefault("compiler_page.sync_exe_name", False)
        settings.pop("files_page.use_combined_build", None)
    if isinstance(settings, dict) and "shortcuts_page.uninstall_shortcut" in settings:
        settings = dict(settings)
        settings.pop("shortcuts_page.uninstall_shortcut")
        settings.setdefault("uninstaller_page.create_uninstaller", True)
        settings.setdefault("uninstaller_page.register_app", True)
    return settings


def validate_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError("Invalid preset settings.")
    for bindings, expected in ((TEXT_FIELDS, str), (BOOL_FIELDS, bool)):
        for page, fields in bindings.items():
            for field in fields:
                if type(settings.get(f"{page}.{field}")) is not expected:
                    raise ValueError(f"Invalid preset field: {page}.{field}")
    if type(settings.get("location")) is not int or settings["location"] not in (0, 1, 2):
        raise ValueError("Invalid preset install location.")
    for key in ("folder_edited", "shortcuts_edited", "password_required"):
        if type(settings.get(key)) is not bool:
            raise ValueError(f"Invalid preset field: {key}")
    entries = settings.get("files")
    if not isinstance(entries, list) or any(
        not isinstance(entry, list) or len(entry) != 2
        or entry[0] not in ("file", "folder") or not isinstance(entry[1], str)
        for entry in entries
    ):
        raise ValueError("Invalid preset file list.")


def restore_settings(window, settings):
    settings = migrate_settings(settings)
    validate_settings(settings)
    widgets = [getattr(getattr(window, page), field)
               for bindings in (TEXT_FIELDS, BOOL_FIELDS) for page, fields in bindings.items()
               for field in fields]
    widgets += [window.folder_page.location_input, window.compiler_page.password_input,
                window.install_mode_page.current_user_mode, window.compiler_page.remove_password_requirement]
    blockers = [QSignalBlocker(widget) for widget in widgets]
    try:
        for bindings, setter in ((TEXT_FIELDS, "setText"), (BOOL_FIELDS, "setChecked")):
            for page, fields in bindings.items():
                for field in fields:
                    getattr(getattr(getattr(window, page), field), setter)(settings[f"{page}.{field}"])
        window.install_mode_page.current_user_mode.setChecked(
            not settings["install_mode_page.administrative_mode"])
        window.folder_page.location_input.setCurrentIndex(settings["location"])
        window.folder_page.folder_edited = settings["folder_edited"]
        window.shortcuts_page.folder_edited = settings["shortcuts_edited"]
        window.files_page.files_list.clear()
        for kind, path in settings["files"]:
            window.files_page.add_paths([path], kind)
        window.compiler_page.password_input.clear()
        window.compiler_page.password_visibility_button.setChecked(False)
        window.compiler_page.encrypt_preference = settings["compiler_page.encrypt_files"]
        window.compiler_page.saved_password_required = settings["password_required"]
        window.compiler_page.remove_password_requirement.setChecked(False)
    finally:
        del blockers
    window.info_page.set_executable(window.files_page.executable_input.text())
    window.compiler_page.set_executable(window.files_page.executable_input.text())
    window.compiler_page.normalize_filename()
    window.folder_page.update_location()
    window.shortcuts_page.website_input.setText(window.info_page.website_input.text())
    window.shortcuts_page.update_folder_controls()
    window.uninstaller_page.update_controls()
    window.install_mode_page.update_mode_help()
    window.documentation_page.update_validation()
    window.compiler_page.update_password_state()
    window.compiler_page.update_validation()
    window.compiler_page.output_save_status.clear()
    window.compiler_page.output_save_status.hide()
    window.finish_page.details.clear()
    window.finish_page.details_toggle.setChecked(False)
    window.finish_page.save_status.clear()
    window.finish_page.save_status.setVisible(False)
    window.finish_page.prepare()
    window.refresh()


class PresetStore:
    def __init__(self, root=None):
        base = os.environ.get("LOCALAPPDATA") or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.GenericDataLocation)
        self.root = Path(root) if root is not None else Path(base) / "EXE Setup Builder" / "Presets"

    def _read(self, path):
        data = json.loads(path.read_text(encoding="utf-8"))
        return self._validate_preset(data)

    @staticmethod
    def _validate_preset(data):
        if (not isinstance(data, dict) or type(data.get("schema_version")) is not int
                or data.get("schema_version") != 1):
            raise ValueError("Unsupported preset format.")
        preset_id = data.get("id")
        if not isinstance(preset_id, str) or len(preset_id) != 32 or any(
            c not in "0123456789abcdef" for c in preset_id
        ):
            raise ValueError("Invalid preset ID.")
        if not isinstance(data.get("name"), str) or not data["name"].strip():
            raise ValueError("Invalid preset identity.")
        data["settings"] = migrate_settings(data.get("settings"))
        validate_settings(data.get("settings"))
        return data

    @staticmethod
    def _portable_settings(settings):
        keys = {f"{page}.{field}" for bindings in (TEXT_FIELDS, BOOL_FIELDS)
                for page, fields in bindings.items() for field in fields}
        keys.update(("location", "files", "folder_edited", "shortcuts_edited", "password_required"))
        return {key: value for key, value in settings.items() if key in keys}

    def export_setups(self, path):
        presets, errors = self.list_presets()
        payload = dict(format="win11-exe-builder-saved-setups", version=2,
                       builder="installer", saved_setups=[
                           dict(schema_version=1, id=preset["id"], name=preset["name"],
                                settings=self._portable_settings(preset["settings"]))
                           for preset in presets])
        path = Path(path)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return len(presets), len(errors)

    def import_setups(self, path):
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if (not isinstance(payload, dict)
                or payload.get("format") != "win11-exe-builder-saved-setups"
                or type(payload.get("version")) is not int
                or payload.get("version") != 2 or payload.get("builder") != "installer"
                or not isinstance(payload.get("saved_setups"), list)):
            raise ValueError("Choose an Installer Builder configuration backup.")
        # Validate the entire collection before writing any presets.
        imported = []
        for index, item in enumerate(payload["saved_setups"], 1):
            try:
                preset = self._validate_preset(item)
            except ValueError as error:
                name = item.get("name", index) if isinstance(item, dict) else index
                raise ValueError(f"Configuration '{name}': {error}") from error
            validate_import_sources("installer", preset)
            imported.append(preset)
        existing, _ = self.list_presets()
        identities = [(item["name"], self._portable_settings(item["settings"])) for item in existing]
        names = {item["name"].casefold() for item in existing}
        added = skipped = 0
        for item in imported:
            settings = self._portable_settings(item["settings"])
            identity = (item["name"], settings)
            if identity in identities:
                skipped += 1
                continue
            name, suffix = item["name"], 2
            while name.casefold() in names:
                if any(saved_name.casefold() == name.casefold() and saved_settings == settings
                       for saved_name, saved_settings in identities):
                    break
                name = f"{item['name']} ({suffix})"
                suffix += 1
            if name.casefold() in names:
                skipped += 1
                continue
            try:
                self.save(name, settings)
            except OSError as error:
                raise OSError(f"Imported {added} configuration(s) before saving failed: {error}") from error
            identities.append(identity)
            identities.append((name, settings))
            names.add(name.casefold())
            added += 1
        return added, skipped

    def delete_all(self):
        presets, errors = self.list_presets()
        deleted = 0
        for preset in presets:
            try:
                self.delete(preset["id"])
            except (OSError, ValueError) as error:
                raise OSError(f"Deleted {deleted} configuration(s) before deletion failed: {error}") from error
            deleted += 1
        return deleted, len(errors)

    def delete(self, preset_id):
        for path in self.root.glob("*.json"):
            try:
                data = self._read(path)
            except (OSError, ValueError):
                continue
            if data["id"] == preset_id:
                path.unlink()
                return
        raise ValueError("Saved configuration could not be found or read.")

    def load(self, preset_id):
        for path in self.root.glob("*.json"):
            try:
                data = self._read(path)
            except (OSError, ValueError):
                continue
            if data["id"] == preset_id:
                return data
        raise ValueError("Saved configuration could not be found or read.")

    def list_presets(self):
        presets, errors = [], []
        if not self.root.exists():
            return presets, errors
        for path in self.root.glob("*.json"):
            try:
                presets.append(self._read(path))
            except (OSError, ValueError) as error:
                errors.append(f"{path.name}: {error}")
        return sorted(presets, key=lambda item: item["name"].casefold()), errors

    def save(self, name, settings, preset_id=None):
        name = name.strip()
        if not name:
            raise ValueError("Enter a name for the saved configuration.")
        validate_settings(settings)
        preset_id = preset_id or uuid.uuid4().hex
        if len(preset_id) != 32 or any(c not in "0123456789abcdef" for c in preset_id):
            raise ValueError("Invalid preset ID.")
        data = dict(schema_version=1, id=preset_id, name=name, settings=settings)
        self.root.mkdir(parents=True, exist_ok=True)
        stem = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name)
        stem = stem[:120].rstrip(". ") or "Setup"
        if not windows_name(stem):
            stem = "Setup " + stem
        old_paths = []
        occupied = set()
        for path in self.root.glob("*.json"):
            try:
                same = self._read(path)["id"] == preset_id
            except (OSError, ValueError):
                same = False
            if same:
                old_paths.append(path)
            else:
                occupied.add(path.name.casefold())
        target = self.root / f"{stem}.json"
        suffix = 2
        while target.name.casefold() in occupied:
            target = self.root / f"{stem} ({suffix}).json"
            suffix += 1
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root,
                                             suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
            for old_path in old_paths:
                if old_path.name.casefold() != target.name.casefold():
                    old_path.unlink()
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return data
