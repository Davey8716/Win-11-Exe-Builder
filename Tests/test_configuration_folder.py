import json
import os
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QMessageBox, QWidget

from exe_builder.controllers.state_controller import StateController
from exe_builder.ui import configuration_folder as module
from exe_builder.ui.configuration_folder import (
    ConfigurationFolderController, ConfigurationFolderWizard, ConfigurationImportPicker,
)


@pytest.fixture
def controller(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    host.configuration_master_folder = ""
    host.configuration_menu_btn = Mock()
    host.configuration_menu_btn.busy.return_value = False
    host.state_ctrl = StateController(host)
    result = ConfigurationFolderController(host)
    yield result
    host.close()
    host.deleteLater()
    app.processEvents()


def test_folder_preference_survives_other_preference_saves(controller, tmp_path):
    state = controller.host.state_ctrl
    state.save_preferences()
    controller.set_folder(str(tmp_path))
    state.save_preferences()
    data = json.loads(Path(state.preferences_file_path()).read_text())
    assert data["configuration_master_folder"] == str(tmp_path.resolve())
    assert data["tooltips_enabled"] is True
    assert controller.ensure_folder()


@pytest.mark.parametrize("builder", ["python", "dotnet", "installer"])
def test_exports_use_builder_date_and_unique_names(controller, tmp_path, monkeypatch, builder):
    controller.set_folder(str(tmp_path))
    fixed = datetime(2026, 11, 21, 14, 30, 25)
    monkeypatch.setattr(module, "datetime", Mock(now=lambda: fixed))
    first = Path(controller.export_path(builder))
    assert first.name == f"{builder}_configurations_2026-11-21_143025.json"
    first.write_text("original")
    second = Path(controller.export_path(builder))
    assert second.name == f"{builder}_configurations_2026-11-21_143025_2.json"
    assert first.read_text() == "original"
    assert second.parent == tmp_path


def test_import_paths_must_be_directly_in_master_folder(controller, tmp_path):
    master = tmp_path / "master"
    master.mkdir()
    controller.set_folder(str(master))
    inside = master / "backup.JSON"
    inside.write_text("{}")
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    nested = master / "nested"
    nested.mkdir()
    nested_file = nested / "backup.json"
    nested_file.write_text("{}")
    assert controller.import_path("python", str(inside)) == str(inside)
    for path in (outside, nested_file, master / "missing.json", master / "wrong.txt"):
        assert controller.import_path("python", str(path)) is None
    assert controller.host.configuration_menu_btn.show_result.call_count == 4


def test_link_to_external_backup_rejected(controller, tmp_path):
    master = tmp_path / "master"
    master.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    linked = master / "linked.json"
    try:
        linked.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symbolic links requires Windows privileges")
    controller.set_folder(str(master))
    assert not controller.contains(linked)
    assert controller.import_path("python", linked) is None


def test_cancelled_setup_aborts_and_prompts_again(controller, monkeypatch):
    execute = Mock(return_value=QDialog.Rejected)
    monkeypatch.setattr(ConfigurationFolderWizard, "exec", lambda self: execute())
    assert not controller.ensure_folder()
    assert controller.export_path("python") is None
    assert controller.import_path("installer") is None
    assert execute.call_count == 3
    assert controller.folder == ""


def test_unavailable_folder_opens_recovery_wizard(controller, tmp_path, monkeypatch):
    controller.host.configuration_master_folder = str(tmp_path / "missing")
    execute = Mock(return_value=QDialog.Rejected)
    monkeypatch.setattr(ConfigurationFolderWizard, "exec", lambda self: execute())
    assert not controller.ensure_folder()
    execute.assert_called_once()


def test_busy_operations_do_not_prompt(controller, monkeypatch):
    controller.host.configuration_menu_btn.busy.return_value = True
    execute = Mock()
    monkeypatch.setattr(ConfigurationFolderWizard, "exec", lambda self: execute())
    assert not controller.configure()
    assert controller.export_path("python") is None
    assert controller.import_path("python") is None
    execute.assert_not_called()


def test_wizard_reports_access_errors_without_saving(controller, tmp_path, monkeypatch):
    wizard = ConfigurationFolderWizard(controller)
    wizard.path_input.setText(str(tmp_path))
    monkeypatch.setattr(module.tempfile, "TemporaryFile", Mock(side_effect=PermissionError("Read only")))
    wizard.accept()
    assert "Read only" in wizard.error.text()
    assert controller.folder == ""
    assert wizard.result() == QDialog.Rejected
    wizard.close()


def test_failed_preference_save_keeps_previous_folder(controller, tmp_path, monkeypatch):
    controller.set_folder(str(tmp_path))
    destination = Path(controller.host.state_ctrl.preferences_file_path())
    original = destination.read_bytes()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setattr(module.os, "replace", Mock(side_effect=PermissionError("Locked")))
    with pytest.raises(PermissionError):
        controller.set_folder(str(other))
    assert controller.folder == str(tmp_path)
    assert destination.read_bytes() == original
    assert not list(destination.parent.glob("*.tmp"))


def test_picker_lists_json_newest_first_and_cancel_does_not_import(controller, tmp_path, monkeypatch):
    controller.set_folder(str(tmp_path))
    older = tmp_path / "old.json"
    newer = tmp_path / "new.JSON"
    payload = json.dumps({"format": "win11-exe-builder-saved-setups", "builder": "python",
                          "version": 2, "saved_setups": [{}]})
    older.write_text(payload)
    newer.write_text(payload)
    (tmp_path / "ignore.txt").touch()
    os.utime(older, (100, 100))
    os.utime(newer, (200, 200))
    picker = ConfigurationImportPicker(controller, "python")
    assert [picker.files.item(i).text() for i in range(picker.files.count())] == ["new.JSON", "old.json"]
    picker.accept()
    assert picker.path == str(newer)
    picker.close()
    monkeypatch.setattr(ConfigurationImportPicker, "exec", lambda self: QDialog.Rejected)
    assert controller.import_path("python") is None


@pytest.mark.parametrize("builder", ["python", "dotnet", "installer"])
def test_picker_deletes_backups_and_preserves_other_types(controller, tmp_path, monkeypatch, builder):
    controller.set_folder(str(tmp_path))
    def backup(name, mode):
        path = tmp_path / name
        path.write_text(json.dumps({"format": "win11-exe-builder-saved-setups", "builder": mode,
                                    "version": 2, "saved_setups": [{}]}))
        return path
    first = backup("first.json", builder)
    second = backup("second.json", builder)
    other = backup("other.json", "installer" if builder != "installer" else "python")
    picker = ConfigurationImportPicker(controller, builder)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.No)
    picker.delete_backups([str(first)])
    assert first.exists()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Yes)
    picker.delete_backups([str(first)])
    assert not first.exists() and second.exists()
    assert picker.files.count() == 1
    picker.delete_backups([picker.files.item(i).data(module.Qt.UserRole)
                           for i in range(picker.files.count())], all_items=True)
    assert not second.exists() and other.exists()
    assert picker.files.count() == 0
    assert not picker.import_buttons.button(QDialogButtonBox.Save).isEnabled()
    assert "No JSON backups" in picker.error.text()
    picker.close()


def test_picker_reports_partial_delete_failure(controller, tmp_path, monkeypatch):
    controller.set_folder(str(tmp_path))
    paths = [tmp_path / "one.json", tmp_path / "two.json"]
    for path in paths:
        path.write_text(json.dumps({"format": "win11-exe-builder-saved-setups", "builder": "python",
                                    "version": 2, "saved_setups": [{}]}))
    picker = ConfigurationImportPicker(controller, "python")
    original = Path.unlink
    def unlink(path, *args, **kwargs):
        if path == paths[0]:
            raise PermissionError("Locked")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Yes)
    picker.delete_backups([str(path) for path in paths], all_items=True)
    assert paths[0].exists() and not paths[1].exists()
    assert picker.files.count() == 1
    assert "Locked" in picker.error.text()
    picker.close()
def test_empty_picker_explains_how_to_add_backups(controller, tmp_path):
    controller.set_folder(str(tmp_path))
    picker = ConfigurationImportPicker(controller, "installer")
    assert picker.files.count() == 0
    assert "No JSON backups" in picker.error.text()
    picker.accept()
    assert picker.path is None
    picker.close()


def test_import_picker_folder_link_opens_configuration_folder(controller, tmp_path, monkeypatch):
    folder = tmp_path / "configs & backups"
    folder.mkdir()
    controller.set_folder(str(folder))
    open_url = Mock(return_value=True)
    monkeypatch.setattr(module.QDesktopServices, "openUrl", open_url)
    picker = ConfigurationImportPicker(controller, "python")
    location = next(label for label in picker.findChildren(QLabel)
                    if label.accessibleName() == "Open configuration folder")

    assert "&amp;" in location.text()
    location.linkActivated.emit("folder")
    assert Path(open_url.call_args.args[0].toLocalFile()) == folder
    assert picker.result() == QDialog.Rejected
    picker.close()


def test_wizard_save_changes_folder_without_moving_backups(controller, tmp_path):
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    backup = old / "saved.json"
    backup.write_text("{}")
    controller.set_folder(str(old))
    wizard = ConfigurationFolderWizard(controller)
    wizard.path_input.setText(str(new))
    wizard.accept()
    assert wizard.result() == QDialog.Accepted
    assert controller.folder == str(new)
    assert backup.exists()
    assert not list(new.iterdir())
    wizard.close()


def test_startup_schedules_folder_setup_after_showing_main_window(controller, monkeypatch):
    import exe_builder.main as main_module

    window = Mock()
    application = Mock()
    application.exec.return_value = 0
    factory = Mock(return_value=application)
    scheduled = []
    monkeypatch.setattr(main_module, "activate_existing_instance", lambda: False)
    monkeypatch.setattr(main_module, "QApplication", factory)
    monkeypatch.setattr(main_module, "EXEBuilderApp", lambda: window)
    monkeypatch.setattr(main_module, "apply_native_title_bar_style", lambda _: None)
    def schedule(delay, callback):
        window.show.assert_called_once()
        scheduled.append((delay, callback))
    monkeypatch.setattr(main_module.QTimer, "singleShot", schedule)
    assert main_module.main() == 0
    assert scheduled == [(0, window.configuration_menu_btn.folder_controller.ensure_folder)]
