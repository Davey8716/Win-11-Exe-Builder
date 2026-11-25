from pathlib import Path
import sys
import time
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication, QPushButton, QLineEdit
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt

from exe_builder.installer.panel import InstallerPanel
from exe_builder.installer.setup_presets import PresetStore, capture_settings
from exe_builder.ui.styles import Colors, qcolor_name


def wait_validation(panel):
    deadline = time.perf_counter() + 10
    while panel._validation_pending or panel._source_pending:
        QApplication.processEvents()
        if time.perf_counter() > deadline:
            pytest.fail("Installer validation did not finish")
        QTest.qWait(5)


@pytest.fixture
def panel(tmp_path):
    from exe_builder.ui.configuration_folder import ConfigurationFolderController
    app = QApplication.instance() or QApplication([])
    host = Mock(building=False, build_mode="installer", _installer_close_pending=False,
                python_interpreter_path=sys.executable)
    host.python_entry_input = QLineEdit(sys.executable)
    host.state_ctrl._state_dir.return_value = str(tmp_path / "state")
    host.configuration_master_folder = str(tmp_path)
    host.configuration_menu_btn.busy.return_value = False
    host.configuration_menu_btn.folder_controller = ConfigurationFolderController(host)
    host.python_entry_input.textChanged.connect(lambda text: setattr(host, "python_interpreter_path", text))
    widget = InstallerPanel(host, PresetStore(tmp_path / "presets"))
    widget.compiler_page.python_input.setText(sys.executable)
    widget.resize(850, 866)
    wait_validation(widget)
    yield widget
    widget.refresh_timer.stop()
    widget.validation.stop()
    widget.source_timer.stop()
    widget.source_audit.stop()
    widget.deleteLater()
    app.processEvents()


def python_source_setup(tmp_path, name="Demo", **changes):
    script = tmp_path / "main.py"
    script.write_text("print('hello')")
    setup = dict(name=name, name_mode="custom", output=str(tmp_path),
                 interpreter=sys.executable, script=str(script), icon="",
                 datetime_format=None, append_py_version=False, console_mode="windowed")
    setup.update(changes)
    return setup


def python_source_build(tmp_path, name="Demo"):
    folder = tmp_path / name
    folder.mkdir(exist_ok=True)
    executable = folder / (name + ".exe")
    executable.write_bytes(b"MZ")
    return executable


def test_python_source_applies_payload_and_preserves_installer_settings(panel, tmp_path):
    setup = python_source_setup(tmp_path)
    executable = python_source_build(tmp_path)
    support = executable.parent / "_internal"
    support.mkdir()
    data = executable.parent / "data.txt"
    data.write_text("data")
    panel.host.saved_build_setups = [setup]
    source = panel.python_config_source
    source.refresh()
    panel.info_page.version_input.setText("2.0")
    panel.info_page.publisher_input.setText("Publisher")
    panel.info_page.website_input.setText("https://example.com")
    panel.compiler_page.icon_input.setText("old.ico")
    panel.compiler_page.encrypt_files.setChecked(True)
    panel.compiler_page.password_input.setText("secret")
    panel.shortcuts_page.desktop_shortcut.setChecked(True)
    panel.info_page.sync_exe_name.setChecked(True)
    panel.compiler_page.sync_exe_name.setChecked(True)
    panel.files_page.add_paths(["old-file"], "file")
    source.dropdown.setCurrentIndex(2)
    source.dropdown.activated.emit(2)
    assert panel.info_page.name_input.text() == "Demo"
    assert panel.info_page.version_input.text() == "2.0"
    assert panel.info_page.publisher_input.text() == "Publisher"
    assert panel.info_page.website_input.text() == "https://example.com"
    assert panel.folder_page.folder_input.text() == "Demo"
    assert panel.shortcuts_page.folder_input.text() == "Demo"
    assert panel.shortcuts_page.desktop_shortcut.isChecked()
    assert panel.files_page.executable_input.text() == str(executable)
    assert set(panel.files_page.selected_entries()) == {("folder", str(support)), ("file", str(data))}
    assert panel.compiler_page.icon_input.text() == ""
    assert panel.compiler_page.filename_input.text() == "Demo_Setup"
    assert panel.compiler_page.output_folder_input.text() == str(tmp_path)
    assert panel.compiler_page.python_input.text() == sys.executable
    assert panel.compiler_page.password_input.text() == "secret"
    assert not panel.info_page.name_input.isReadOnly()
    assert not panel.compiler_page.filename_input.isReadOnly()
    assert panel.preset_dropdown.currentIndex() == 0
    assert "applied" in source.status.text()


def test_python_source_switch_missing_build_clears_old_payload(panel, tmp_path):
    first = python_source_setup(tmp_path)
    second = python_source_setup(tmp_path, "Other", icon=str(tmp_path / "missing.ico"))
    other_executable = python_source_build(tmp_path, "Other")
    executable = python_source_build(tmp_path)
    panel.host.saved_build_setups = [first, second]
    source = panel.python_config_source
    source.refresh()
    source.activate(2)
    assert panel.files_page.executable_input.text() == str(executable)
    panel.folder_page.folder_edited = True
    panel.folder_page.folder_input.setText("Custom folder")
    panel.shortcuts_page.folder_edited = True
    panel.shortcuts_page.folder_input.setText("Custom menu")
    panel.files_page.add_paths(["old.txt"], "file")
    panel.finish_page.output = "OldSetup.exe"
    panel.finish_page.artifact_exists = True
    other_executable.unlink()
    source.activate(3)
    assert panel.info_page.name_input.text() == "Other"
    assert panel.folder_page.folder_input.text() == "Custom folder"
    assert panel.shortcuts_page.folder_input.text() == "Custom menu"
    assert panel.files_page.executable_input.text() == ""
    assert not panel.files_page.selected_entries()
    assert panel.finish_page.output is None
    assert not panel.finish_page.artifact_exists
    assert panel.compiler_page.filename_input.text() == "Other_Setup"
    assert "Select an EXE" in source.status.text()
    assert "Icon is missing" in source.status.text()


@pytest.mark.parametrize("accept", [True, False])
def test_python_source_ambiguous_builds_require_choice(panel, tmp_path, monkeypatch, accept):
    setup = python_source_setup(tmp_path, datetime_format="%Y-%m-%d")
    first = python_source_build(tmp_path, "Demo_ISO_2026-11-20")
    second = python_source_build(tmp_path, "Demo_ISO_2026-11-21")
    panel.host.saved_build_setups = [setup]
    source = panel.python_config_source
    source.refresh()
    chooser = Mock(return_value=(str(second), accept))
    monkeypatch.setattr("exe_builder.installer.python_config_source.QInputDialog.getItem", chooser)
    source.activate(2)
    assert chooser.call_args.args[3] == [str(first), str(second)]
    assert panel.files_page.executable_input.text() == (str(second) if accept else "")
    assert panel.compiler_page.filename_input.text() == (
        "Demo_ISO_2026-11-21_Setup" if accept else "Demo_Setup")


def test_python_source_refresh_never_reapplies_and_loading_installer_resets_it(panel, tmp_path):
    python_source_build(tmp_path)
    panel.host.saved_build_setups = [python_source_setup(tmp_path)]
    source = panel.python_config_source
    source.refresh()
    assert source.dropdown.count() == 3
    assert source.dropdown.itemData(2, Qt.ToolTipRole).endswith("\n")
    source.dropdown.setCurrentIndex(2)
    source.activate(2)
    panel.info_page.name_input.setText("Manual name")
    snapshot = capture_settings(panel, normalize=False)
    source.refresh()
    assert source.dropdown.currentIndex() == 2
    assert capture_settings(panel, normalize=False) == snapshot
    saved = panel.preset_store.save("From Python", capture_settings(panel))
    panel.info_page.name_input.setText("Changed")
    panel.refresh_presets(saved["id"])
    assert panel.load_selected_setup()
    assert panel.info_page.name_input.text() == "Manual name"
    assert source.dropdown.currentIndex() == 0
    assert not source.status.text()
    panel.host.saved_build_setups = []
    source.refresh()
    assert source.dropdown.count() == 1
    assert panel.info_page.name_input.text() == "Manual name"


def test_python_source_folder_naming_busy_and_explicit_selection(panel, tmp_path):
    python_source_build(tmp_path, tmp_path.name)
    panel.host.saved_build_setups = [python_source_setup(tmp_path, name_mode="folder")]
    source = panel.python_config_source
    source.refresh()
    panel.info_page.name_input.setText("Keep")
    source.dropdown.setCurrentIndex(2)
    assert panel.info_page.name_input.text() == "Keep"
    panel.host.building = True
    panel.update_delete_setup_action()
    assert not source.dropdown.isEnabled()
    source.activate(2)
    assert panel.info_page.name_input.text() == "Keep"
    panel.host.building = False
    panel.update_delete_setup_action()
    assert source.dropdown.isEnabled()
    source.activate(2)
    assert panel.info_page.name_input.text() == tmp_path.name


def test_python_source_refresh_on_entry_and_duplicate_labels(panel, tmp_path):
    first = python_source_setup(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    second = python_source_setup(other)
    first_build = python_source_build(tmp_path)
    python_source_build(other)
    unbuilt = python_source_setup(other, "Unbuilt")
    source = panel.python_config_source
    panel.host.saved_build_setups = [first, second, unbuilt]
    panel.show()
    QApplication.processEvents()
    assert source.dropdown.count() == 4
    assert source.dropdown.itemText(2) != source.dropdown.itemText(3)
    assert first["script"] in source.dropdown.itemData(2, Qt.ToolTipRole)
    source.dropdown.setCurrentIndex(2)
    source.activate(2)
    panel.info_page.name_input.setText("Edited")
    first_build.unlink()
    panel.source_timer.timeout.emit()
    assert source.dropdown.count() == 3
    assert source.dropdown.currentIndex() == 0
    assert panel.info_page.name_input.text() == "Edited"
    python_source_build(tmp_path)
    panel.source_timer.timeout.emit()
    assert source.dropdown.count() == 4
    assert panel.info_page.name_input.text() == "Edited"


def test_python_source_build_disappearing_during_choice_clears_payload(panel, tmp_path, monkeypatch):
    panel.host.saved_build_setups = [python_source_setup(tmp_path, datetime_format="%Y-%m-%d")]
    first = python_source_build(tmp_path, "Demo_ISO_2026-11-20")
    python_source_build(tmp_path, "Demo_ISO_2026-11-21")
    source = panel.python_config_source
    source.refresh()
    panel.files_page.executable_input.setText("previous.exe")
    panel.files_page.add_paths(["old.txt"], "file")

    def choose(*_):
        first.unlink()
        return str(first), True

    monkeypatch.setattr("exe_builder.installer.python_config_source.QInputDialog.getItem", choose)
    source.activate(2)
    assert panel.files_page.executable_input.text() == ""
    assert not panel.files_page.selected_entries()
    assert "no longer exists" in source.status.text()


@pytest.mark.parametrize("selection,append_version,names", [
    (None, False, ["Demo"]),
    (None, True, ["Demo_py3.10"]),
    ("%Y-%m-%d", False, ["Demo_ISO_2026-11-21"]),
    ("%d-%m-%Y_%H-%M", True, ["Demo_UK_21-11-2026_13-45_py3.10"]),
    ("__BUILD_ALL_DATETIME_OUTPUTS__", False,
     ["Demo", "Demo_ISO_2026-11-21", "Demo_UK_21-11-2026_13-45", "Demo_USA_11-21-2026"]),
    ("__BUILD_ALL_UK_DATETIME_OUTPUTS__", False, ["Demo_UK_21-11-2026_13-45"]),
])
def test_python_source_matches_complete_names_only(tmp_path, selection, append_version, names):
    from exe_builder.installer.python_config_source import matching_builds
    setup = python_source_setup(tmp_path, datetime_format=selection, append_py_version=append_version,
                                interpreter="C:/Python310/python.exe")
    expected = [python_source_build(tmp_path, name) for name in names]
    for unrelated in ("DemoOther", "Demo_Setup", "Demo_ISO_2026-99-99", "Demo_UK_bad", ".exe-builder-Demo"):
        python_source_build(tmp_path, unrelated)
    nested = tmp_path / "build"
    nested.mkdir()
    python_source_build(nested, "Demo")
    assert set(matching_builds(setup)) == set(expected)
    for executable in expected:
        executable.unlink()
    assert matching_builds(setup) == []


@pytest.mark.parametrize("outcome", ["success", "failure", "cancelled"])
@pytest.mark.parametrize("after_build", ["none", "close", "minimize"])
@pytest.mark.parametrize("combined_active", [False, True])
def test_window_action_waits_for_successful_standalone_worker_stop(
        panel, outcome, after_build, combined_active):
    host = panel.host
    host.close_after_build_enabled = after_build == "close"
    host.minimize_after_build_enabled = after_build == "minimize"
    host._is_closing = False
    host.workflow_controller.combined.active = combined_active
    page = panel.finish_page
    page.worker = Mock()
    page.worker.isRunning.return_value = True
    if outcome == "success":
        page.on_success("Setup.exe")
    elif outcome == "failure":
        page.on_failure("Simulated failure")
    else:
        page.on_cancelled()
    host.close_app.assert_not_called()
    host.showMinimized.assert_not_called()
    page.worker.isRunning.return_value = False

    def assert_stopped():
        assert not page.busy
        assert host.building == combined_active

    host.close_app.side_effect = assert_stopped
    host.showMinimized.side_effect = assert_stopped
    page.on_stopped()
    assert host.close_app.call_count == int(
        outcome == "success" and after_build == "close" and not combined_active)
    assert host.showMinimized.call_count == int(
        outcome == "success" and after_build == "minimize" and not combined_active)


@pytest.mark.parametrize("closing_flag", ["_installer_close_pending", "_is_closing"])
def test_standalone_installer_does_not_minimize_during_close(panel, closing_flag):
    host = panel.host
    host.close_after_build_enabled = False
    host.minimize_after_build_enabled = True
    host._is_closing = False
    host.workflow_controller.combined.active = False
    setattr(host, closing_flag, True)
    panel.finish_page.outcome = "success"
    panel.finish_page.on_stopped()
    host.showMinimized.assert_not_called()
    host.close_app.assert_not_called()


def test_save_button_tracks_saved_settings(panel, monkeypatch, tmp_path):
    assert panel.finish_page.save_button.isEnabled()
    monkeypatch.setattr("exe_builder.installer.finish_setup.prompt_setup_name",
                        lambda *_: ("Saved", True))
    panel.finish_page.save_setup()
    wait_validation(panel)
    assert not panel.finish_page.save_button.isEnabled()
    panel.compiler_page.python_input.setText("C:/Other/python.exe")
    assert not panel.finish_page.save_button.isEnabled()

    for field in (panel.info_page.publisher_input, panel.compiler_page.filename_input):
        original = field.text()
        field.setText("Changed")
        assert panel.finish_page.save_button.isEnabled()
        field.setText(original)
        assert not panel.finish_page.save_button.isEnabled()

    checkbox = panel.shortcuts_page.desktop_shortcut
    checkbox.toggle()
    assert panel.finish_page.save_button.isEnabled()
    checkbox.toggle()
    assert not panel.finish_page.save_button.isEnabled()

    panel.files_page.add_paths([str(tmp_path / "extra.txt")], "file")
    assert panel.finish_page.save_button.isEnabled()
    assert panel.load_selected_setup()
    assert not panel.finish_page.save_button.isEnabled()

    panel.compiler_page.output_folder_input.setText(str(tmp_path))
    assert panel.finish_page.save_button.isEnabled()
    panel.save_output_folder()
    assert not panel.finish_page.save_button.isEnabled()
    panel.info_page.publisher_input.setText("Changed")
    panel.compiler_page.output_folder_input.setText(str(tmp_path / "other"))
    panel.save_output_folder()
    assert panel.finish_page.save_button.isEnabled()

    def fail_save(*_, **__):
        raise OSError("write blocked")
    monkeypatch.setattr(panel.preset_store, "save", fail_save)
    panel.finish_page.save_setup()
    wait_validation(panel)
    assert panel.finish_page.save_button.isEnabled()
    assert "write blocked" in panel.finish_page.save_status.text()
    panel.host.building = True
    panel.finish_page.update_actions()
    assert not panel.finish_page.save_button.isEnabled()


def test_settings_comparison_does_not_normalize_widgets(panel):
    panel.compiler_page.filename_input.setText("Example")
    before = panel.compiler_page.filename_input.text()
    settings = capture_settings(panel, normalize=False)
    assert panel.compiler_page.filename_input.text() == before
    assert settings["compiler_page.filename_input"] == panel.compiler_page.effective_filename()


def test_save_setup_remembers_selection_and_preserves_interpreter(panel, monkeypatch):
    panel.initialize_interpreter()
    panel.compiler_page.python_input.setText("C:/Independent/python.exe")
    panel.compiler_page.password_input.setText("private-password")
    monkeypatch.setattr("exe_builder.installer.finish_setup.prompt_setup_name",
                        lambda *_: ("Remember me", True))
    panel.finish_page.save_setup()
    wait_validation(panel)
    state = panel._read_installer_state()
    assert state["active_preset_id"] == panel.active_preset_id
    assert panel.active_preset_id is not None
    assert state["python_interpreter_path"] == "C:/Independent/python.exe"
    panel.compiler_page.python_input.setText(sys.executable)
    assert panel._read_installer_state()["active_preset_id"] == panel.active_preset_id
    assert "private-password" not in panel._installer_state_path().read_text()


@pytest.mark.parametrize("action", ["new", "delete", "delete_all"])
def test_clearing_active_setup_is_persisted(panel, monkeypatch, action):
    saved = panel.preset_store.save("Remember me", capture_settings(panel))
    panel.refresh_presets(saved["id"])
    assert panel.load_selected_setup()
    assert panel._read_installer_state()["active_preset_id"] == saved["id"]
    monkeypatch.setattr(panel, "confirm_delete_setup", lambda *_, **__: True)
    if action == "new":
        panel.activate_preset(0)
    elif action == "delete":
        panel.delete_selected_setup()
    else:
        panel.delete_all_setups()
    assert panel._read_installer_state()["active_preset_id"] is None
    assert panel.finish_page.save_button.isEnabled()


def test_failed_manual_load_keeps_remembered_setup(panel, monkeypatch):
    first = panel.preset_store.save("First", capture_settings(panel))
    second = panel.preset_store.save("Second", capture_settings(panel))
    panel.refresh_presets(first["id"])
    assert panel.load_selected_setup()
    panel.preset_store.delete(second["id"])
    panel.preset_dropdown.setCurrentIndex(panel.preset_dropdown.findData(second["id"]))
    assert not panel.load_selected_setup()
    assert panel.active_preset_id == first["id"]
    assert panel.preset_dropdown.currentData() == panel.build_preset_dropdown.currentData() == first["id"]
    assert panel._read_installer_state()["active_preset_id"] == first["id"]


def test_state_write_failure_keeps_previous_file_and_reports_warning(panel, monkeypatch):
    panel.initialize_interpreter()
    path = panel._installer_state_path()
    previous = path.read_bytes()
    def fail_replace(*_):
        raise OSError("write blocked")
    monkeypatch.setattr("os.replace", fail_replace)
    panel.active_preset_id = "a" * 32
    panel.save_active_setup()
    assert path.read_bytes() == previous
    assert "write blocked" in panel.preset_warning.text()
    assert list(path.parent.iterdir()) == [path]


def test_delete_selected_setup_preserves_forms_and_other_presets(panel, monkeypatch):
    assert not panel.delete_setup_button.isEnabled()
    settings = capture_settings(panel)
    first = panel.preset_store.save("First", settings)
    other = panel.preset_store.save("Other", settings)
    panel.refresh_presets(first["id"])
    panel.active_preset_id = first["id"]
    panel.active_preset_name = first["name"]
    panel.info_page.name_input.setText("Unsaved changes")
    before = capture_settings(panel)
    assert panel.delete_setup_button.isEnabled()
    monkeypatch.setattr(panel, "confirm_delete_setup", lambda name: False)
    panel.delete_selected_setup_action.trigger()
    assert panel.preset_store.load(first["id"])
    monkeypatch.setattr(panel, "confirm_delete_setup", lambda name: name == "First")
    panel.delete_selected_setup_action.trigger()
    assert capture_settings(panel) == before
    assert panel.active_preset_id is None
    assert panel.active_preset_name == ""
    assert panel.preset_dropdown.currentData() is None
    assert panel.delete_setup_button.isEnabled()
    assert not panel.delete_selected_setup_action.isEnabled()
    assert panel.delete_all_setups_action.isEnabled()

    assert panel._read_installer_state()["active_preset_id"] is None
    reopened = PresetStore(panel.preset_store.root)
    assert [item["id"] for item in reopened.list_presets()[0]] == [other["id"]]


def test_delete_setup_failure_and_busy_guard(panel, monkeypatch):
    preset = panel.preset_store.save("Keep", capture_settings(panel))
    panel.refresh_presets(preset["id"])
    monkeypatch.setattr(panel, "confirm_delete_setup", lambda name: True)
    monkeypatch.setattr(panel.preset_store, "delete", Mock(side_effect=PermissionError("Access denied")))
    panel.delete_selected_setup_action.trigger()
    assert panel.preset_dropdown.currentData() == preset["id"]
    assert "Access denied" in panel.preset_warning.text()
    panel.finish_page.worker = Mock()
    panel.finish_page.worker.isRunning.return_value = True
    panel.update_delete_setup_action()
    assert not panel.delete_setup_button.isEnabled()
    panel.preset_store.delete.reset_mock()
    panel.delete_selected_setup()
    panel.preset_store.delete.assert_not_called()
    panel.finish_page.worker = None


@pytest.mark.parametrize("all_setups", [False, True])
@pytest.mark.parametrize("action", ["yes", "cancel", "escape", "close"])
def test_delete_setup_confirmation(panel, action, all_setups):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import QMessageBox

    def respond():
        dialog = panel.findChild(QMessageBox)
        assert dialog is not None
        assert ("all saved installer configurations" if all_setups else "Selected setup") in dialog.text()
        assert dialog.defaultButton() is dialog.button(QMessageBox.StandardButton.Cancel)
        if action == "escape":
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
        elif action == "close":
            dialog.close()
        else:
            button = QMessageBox.StandardButton.Yes if action == "yes" else QMessageBox.StandardButton.Cancel
            dialog.button(button).click()

    QTimer.singleShot(0, respond)
    assert panel.confirm_delete_setup("Selected setup", all_setups=all_setups) == (action == "yes")


def populate(panel, tmp_path):
    if panel._reachable == 0:
        panel.advance(0)
        wait_validation(panel)
    exe = tmp_path / "App.exe"
    exe.write_bytes(b"MZfixture")
    panel.info_page.name_input.setText("Example")
    panel.info_page.version_input.setText("1.0")
    panel.files_page.executable_input.setText(str(exe))
    panel.compiler_page.output_folder_input.setText(str(tmp_path))
    panel.refresh()
    wait_validation(panel)
    return exe


def test_pending_application_name_allows_navigation_and_resolves(panel, tmp_path):
    panel.info_page.sync_exe_name.setChecked(True)
    assert "Application Files" in panel.info_page.name_input.placeholderText()
    assert panel.info_page.name_input.text() == ""
    assert capture_settings(panel)["info_page.name_input"] == ""
    panel.refresh()
    wait_validation(panel)
    assert panel.section_errors()[1]  # Version remains required.
    panel.info_page.version_input.setText("1.0")
    panel.refresh()
    wait_validation(panel)
    assert not panel.section_errors()[1]
    assert not panel.section_errors()[2]
    panel.advance(1)
    wait_validation(panel)
    assert panel.pages.currentIndex() == 2
    panel.advance(2)
    wait_validation(panel)
    assert panel.pages.currentIndex() == 3
    assert panel.build_error()  # An unresolved name cannot be packaged.
    exe = tmp_path / "Fresh.exe"
    exe.write_bytes(b"MZ")
    panel.files_page.executable_input.setText(str(exe))
    assert panel.info_page.name_input.text() == "Fresh"
    assert panel.folder_page.folder_input.text() == "Fresh"
    assert panel.shortcuts_page.folder_input.text() == "Fresh"
    assert not panel.info_page.name_input.placeholderText()
    panel.files_page.executable_input.clear()
    panel.info_page.sync_exe_name.setChecked(False)
    assert not panel.info_page.name_input.isReadOnly()
    assert not panel.info_page.name_input.placeholderText()


def test_missing_executable_keeps_manual_selection_available(panel):
    panel.info_page.sync_exe_name.setChecked(True)
    assert "Application Files" in panel.info_page.name_input.placeholderText()
    assert panel.files_page.executable_input.isEnabled()
    assert not hasattr(panel.files_page, "use_combined_build")


def test_application_name_sync_tracks_exe_and_preserves_custom_folders(panel):
    info = panel.info_page
    assert not info.sync_exe_name.isChecked()
    info.name_input.setText("Custom App")
    panel.files_page.executable_input.setText(r"C:\builds\Tool_Python3.14_2026-11-19_1430.exe")
    assert info.name_input.text() == "Custom App"
    info.sync_exe_name.setChecked(True)
    expected = "Tool_Python3.14_2026-11-19_1430"
    assert info.name_input.text() == expected
    assert info.name_input.isReadOnly()
    assert panel.folder_page.folder_input.text() == expected
    assert panel.shortcuts_page.folder_input.text() == expected
    for page in (panel.folder_page, panel.shortcuts_page):
        page.folder_input.setText("Custom Folder")
        page.mark_folder_edited("Custom Folder")
    panel.files_page.executable_input.setText(r"C:\builds\Next.EXE")
    assert info.name_input.text() == "Next"
    assert panel.folder_page.folder_input.text() == "Custom Folder"
    assert panel.shortcuts_page.folder_input.text() == "Custom Folder"
    info.sync_exe_name.setChecked(False)
    assert not info.name_input.isReadOnly()
    assert info.name_input.text() == ""
    panel.files_page.executable_input.setText(r"C:\builds\Changed.EXE")
    assert info.name_input.text() == ""
    info.name_input.setText("Manual")
    panel.files_page.executable_input.setText(r"C:\builds\Other.EXE")
    assert info.name_input.text() == "Manual"
    info.sync_exe_name.setChecked(True)
    panel.files_page.executable_input.clear()
    assert info.name_input.text() == ""
    assert not info.sync_hint.isHidden()


@pytest.mark.parametrize("manual_name", ["", "   "])
def test_unsynced_application_name_requires_manual_name(panel, tmp_path, monkeypatch, manual_name):
    from exe_builder.installer.setup_config import SetupConfig

    monkeypatch.setattr("exe_builder.installer.validation.probe_python", lambda python: "3.14.10")
    populate(panel, tmp_path)
    info = panel.info_page
    info.sync_exe_name.setChecked(True)
    panel.refresh()
    wait_validation(panel)
    assert panel.continue_buttons[1].isEnabled()

    info.sync_exe_name.setChecked(False)
    assert info.name_input.text() == ""
    assert not info.name_input.isReadOnly()
    assert panel.continue_buttons[1].isEnabled()
    assert not panel.finish_page.build_button.isEnabled()
    panel.advance(1)
    wait_validation(panel)
    assert panel.pages.currentIndex() == 1
    assert not panel.continue_buttons[1].isEnabled()
    info.name_input.setText(manual_name)
    panel.refresh()
    wait_validation(panel)
    assert panel.section_errors()[1]
    assert not panel.continue_buttons[1].isEnabled()
    assert not panel.finish_page.build_button.isEnabled()
    panel.advance(1)
    assert panel.pages.currentIndex() == 1
    with pytest.raises(ValueError, match="name and version"):
        SetupConfig.from_window(panel).validate(collect=False)

    info.name_input.setText("Manual App")
    panel.refresh()
    wait_validation(panel)
    assert not panel.section_errors()[1]
    assert panel.continue_buttons[1].isEnabled()
    panel.advance(1)
    wait_validation(panel)
    assert panel.pages.currentIndex() == 2


def test_application_name_sync_preset_round_trip_and_legacy(panel, tmp_path):
    from exe_builder.installer.setup_presets import restore_settings

    populate(panel, tmp_path)
    panel.info_page.sync_exe_name.setChecked(True)
    settings = capture_settings(panel)
    preset = panel.preset_store.save("Synced", settings)
    saved = panel.preset_store.load(preset["id"])["settings"]
    panel.info_page.sync_exe_name.setChecked(False)
    panel.info_page.name_input.setText("Other")
    saved["info_page.name_input"] = "Stale name"
    restore_settings(panel, saved)
    assert panel.info_page.sync_exe_name.isChecked()
    assert panel.info_page.name_input.isReadOnly()
    assert panel.info_page.name_input.text() == "App"
    legacy = dict(settings)
    legacy.pop("info_page.sync_exe_name")
    legacy["info_page.name_input"] = "Legacy name"
    restore_settings(panel, legacy)
    assert not panel.info_page.sync_exe_name.isChecked()
    assert not panel.info_page.name_input.isReadOnly()
    assert panel.info_page.name_input.text() == "Legacy name"


def test_setup_filename_sync_is_independent_and_tracks_original_exe(panel):
    compiler = panel.compiler_page
    info = panel.info_page
    assert not compiler.sync_exe_name.isChecked()
    compiler.filename_input.setText("ManualSetup")
    panel.files_page.executable_input.setText(r"C:\builds\Tool_Python3.14_2026-11-19_1430.exe")
    assert compiler.filename_input.text() == "ManualSetup"
    compiler.sync_exe_name.setChecked(True)
    assert compiler.filename_input.isReadOnly()
    assert compiler.filename_input.text() == "Tool_Python3.14_2026-11-19_1430_Setup"
    assert not info.sync_exe_name.isChecked()
    info.name_input.setText("Different display name")
    assert compiler.filename_input.text() == "Tool_Python3.14_2026-11-19_1430_Setup"
    info.sync_exe_name.setChecked(True)
    panel.files_page.executable_input.setText(r"C:\builds\Next_Setup.EXE")
    assert compiler.filename_input.text() == "Next_Setup_Setup"
    assert info.name_input.text() == "Next_Setup"
    compiler.sync_exe_name.setChecked(False)
    assert not compiler.filename_input.isReadOnly()
    assert compiler.filename_input.text() == ""
    panel.files_page.executable_input.setText(r"C:\builds\Changed.exe")
    assert compiler.filename_input.text() == ""
    compiler.filename_input.setText("ManualAgain")
    panel.files_page.executable_input.setText(r"C:\builds\Other.exe")
    assert compiler.filename_input.text() == "ManualAgain"
    compiler.sync_exe_name.setChecked(True)
    panel.files_page.executable_input.clear()
    assert compiler.filename_input.text() == ""
    assert not compiler.sync_hint.isHidden()
    panel.files_page.executable_input.setText(r"C:\builds\source.py")
    assert compiler.filename_input.text() == ""


@pytest.mark.parametrize("manual_name", ["", "   "])
def test_unsynced_setup_filename_requires_manual_name(panel, tmp_path, monkeypatch, manual_name):
    from exe_builder.installer.setup_config import SetupConfig

    monkeypatch.setattr("exe_builder.installer.validation.probe_python", lambda python: "3.14.10")
    populate(panel, tmp_path)
    compiler = panel.compiler_page
    compiler.sync_exe_name.setChecked(True)
    panel.refresh()
    wait_validation(panel)
    assert panel.continue_buttons[8].isEnabled()
    panel.show_section(8)

    compiler.sync_exe_name.setChecked(False)
    assert compiler.filename_input.text() == ""
    assert panel.continue_buttons[8].isEnabled()
    assert not panel.finish_page.build_button.isEnabled()
    compiler.filename_input.setText(manual_name)
    compiler.normalize_filename()
    panel.refresh()
    wait_validation(panel)
    assert panel.section_errors()[8]
    assert not panel.continue_buttons[8].isEnabled()
    assert not panel.finish_page.build_button.isEnabled()
    panel.advance(8)
    assert panel.pages.currentIndex() == 8
    with pytest.raises(ValueError, match="installer filename"):
        SetupConfig.from_window(panel).validate(collect=False)

    compiler.filename_input.setText("ManualAgain")
    panel.refresh()
    wait_validation(panel)
    assert not panel.section_errors()[8]
    assert panel.continue_buttons[8].isEnabled()
    panel.advance(8)
    wait_validation(panel)
    assert panel.pages.currentIndex() == 9


def test_setup_filename_sync_presets_and_output_path(panel, tmp_path):
    from exe_builder.installer.setup_config import SetupConfig
    from exe_builder.installer.setup_presets import restore_settings

    exe = populate(panel, tmp_path)
    panel.compiler_page.sync_exe_name.setChecked(True)
    config = SetupConfig.from_window(panel)
    assert config.output == tmp_path / "App_Setup" / "App_Setup.exe"
    assert config.executable == str(exe)
    settings = capture_settings(panel)
    preset = panel.preset_store.save("Synced setup", settings)
    saved = panel.preset_store.load(preset["id"])["settings"]
    saved["compiler_page.filename_input"] = "StaleSetup"
    panel.compiler_page.sync_exe_name.setChecked(False)
    restore_settings(panel, saved)
    assert panel.compiler_page.sync_exe_name.isChecked()
    assert panel.compiler_page.filename_input.isReadOnly()
    assert panel.compiler_page.filename_input.text() == "App_Setup"
    legacy = dict(settings)
    legacy.pop("compiler_page.sync_exe_name")
    legacy["compiler_page.filename_input"] = "LegacySetup"
    panel.compiler_page.sync_exe_name.setChecked(True)
    restore_settings(panel, legacy)
    assert not panel.compiler_page.sync_exe_name.isChecked()
    assert not panel.compiler_page.filename_input.isReadOnly()
    assert panel.compiler_page.filename_input.text() == "LegacySetup_setup"


@pytest.mark.parametrize("name, expected", [
    ("CustomName", "CustomName_setup"),
    ("CustomName_setup", "CustomName_setup"),
    ("CustomName_Setup", "CustomName_Setup"),
    ("", ""), ("bad.exe", "bad.exe"), ("bad/name", "bad/name"),
    ("CON", "CON"), ("bad.", "bad."),
])
def test_manual_setup_filename_commit(panel, name, expected):
    from exe_builder.installer.setup_config import SetupConfig

    compiler = panel.compiler_page
    compiler.filename_input.setText(name)
    assert compiler.filename_input.text() == name
    assert SetupConfig.from_window(panel).filename == expected
    assert compiler.filename_input.text() == name
    compiler.filename_input.editingFinished.emit()
    assert compiler.filename_input.text() == expected
    compiler.filename_input.editingFinished.emit()
    assert compiler.filename_input.text() == expected


def test_manual_setup_filename_capture_and_build(panel, tmp_path):
    from exe_builder.installer.setup_config import SetupConfig

    populate(panel, tmp_path)
    compiler = panel.compiler_page
    compiler.filename_input.setText("SavedName")
    settings = capture_settings(panel)
    assert settings["compiler_page.filename_input"] == "SavedName_setup"
    assert compiler.filename_input.text() == "SavedName_setup"
    compiler.filename_input.setText("BuildName")
    panel.refresh = Mock()
    panel.finish_page.build()
    assert compiler.filename_input.text() == "BuildName_setup"
    assert SetupConfig.from_window(panel).output == tmp_path / "BuildName_setup" / "BuildName_setup.exe"


def test_python_selection_invalidates_readiness_and_updates_summary(panel, tmp_path):
    populate(panel, tmp_path)
    assert panel.finish_page.build_button.isEnabled()
    assert panel.compiler_page.python_input.text() == sys.executable
    panel.compiler_page.python_input.clear()
    assert panel._validation_pending
    assert not panel.finish_page.build_button.isEnabled()
    panel.refresh()
    wait_validation(panel)
    assert "Select a Python interpreter" in panel.build_error()
    panel.compiler_page.python_input.setText(sys.executable)
    panel.refresh()
    wait_validation(panel)
    panel.nav.setCurrentRow(9)
    assert panel.finish_page.build_button.isEnabled()
    assert sys.executable in panel.finish_page.summary.toPlainText()
    assert panel.python_version in panel.finish_page.summary.toPlainText()
    interpreter = panel.finish_page.summary.document().find(sys.executable)
    assert interpreter.charFormat().foreground().color() == Colors.SUCCESS


def test_compiler_short_fields_keep_compact_widths_in_panel(panel):
    panel._reachable = 9
    panel.show()
    panel.nav.setCurrentRow(8)
    QApplication.processEvents()
    compiler = panel.compiler_page
    for field in (compiler.filename_input, compiler.password_input):
        assert field.maximumWidth() == 300
        assert field.width() == 300
        assert field.minimumWidth() == 0
    assert compiler.output_folder_input.maximumWidth() > 300
    assert compiler.icon_input.maximumWidth() > 300
    assert panel.pages.currentWidget().horizontalScrollBar().maximum() == 0
    panel.hide()


def test_shortcut_location_choices_and_preset_restore(panel):
    from exe_builder.installer.setup_presets import restore_settings

    shortcuts = panel.shortcuts_page
    direct_settings = capture_settings(panel)
    assert shortcuts.no_start_menu_folder.isChecked()
    assert not shortcuts.use_start_menu_folder.isChecked()
    assert not shortcuts.folder_input.isEnabled()
    assert shortcuts.desktop_shortcut.isEnabled()
    assert "No Start Menu folder" in shortcuts.location_help.text()

    shortcuts.use_start_menu_folder.click()
    assert not shortcuts.no_start_menu_folder.isChecked()
    assert shortcuts.folder_input.isEnabled()
    shortcuts.website_shortcut.setChecked(True)
    shortcuts.website_input.setText("https://example.com")
    folder_settings = capture_settings(panel)
    shortcuts.no_start_menu_folder.click()
    assert not shortcuts.use_start_menu_folder.isChecked()
    assert not shortcuts.website_input.isEnabled()
    assert shortcuts.website_shortcut.isChecked()

    restore_settings(panel, folder_settings)
    assert shortcuts.use_start_menu_folder.isChecked()
    assert not shortcuts.no_start_menu_folder.isChecked()
    assert shortcuts.website_input.isEnabled()
    restore_settings(panel, direct_settings)
    assert shortcuts.no_start_menu_folder.isChecked()
    assert not shortcuts.use_start_menu_folder.isChecked()
    assert not shortcuts.folder_input.isEnabled()


@pytest.mark.parametrize("address", ["", "not a website", "https://example.com", "www.youtube.com", "example.com"])
def test_website_shortcut_requires_address_before_continuing(panel, tmp_path, address):
    populate(panel, tmp_path)
    shortcuts = panel.shortcuts_page
    shortcuts.use_start_menu_folder.click()
    shortcuts.website_shortcut.setChecked(True)
    shortcuts.website_input.setText(address)
    wait_validation(panel)
    valid = address not in ("", "not a website")
    assert shortcuts.is_complete() is valid
    assert bool(panel._errors[4]) is not valid
    assert panel.continue_buttons[4].isEnabled() is valid
    assert shortcuts.website_help.isHidden() is valid
    assert "required" in shortcuts.website_label.text()
    if valid:
        from exe_builder.installer.setup_config import SetupConfig
        assert SetupConfig.from_window(panel).website.startswith("https://")
        shortcuts.website_input.editingFinished.emit()
        assert shortcuts.website_input.text().startswith("https://")
        wait_validation(panel)
    if not valid:
        panel.nav.setCurrentRow(4)
        panel.advance(4)
        assert panel.nav.currentRow() == 4
    shortcuts.website_shortcut.setChecked(False)
    wait_validation(panel)
    assert not panel._errors[4]
    assert panel.continue_buttons[4].isEnabled()
    assert shortcuts.website_help.isHidden()


def test_website_shortcut_address_syncs_and_survives_preset_restore(panel):
    from exe_builder.installer.setup_config import SetupConfig
    from exe_builder.installer.setup_presets import restore_settings

    shortcuts = panel.shortcuts_page
    assert not shortcuts.website_input.isEnabled()
    panel.info_page.website_input.setText("https://example.com")
    assert shortcuts.website_input.text() == "https://example.com"
    shortcuts.no_start_menu_folder.setChecked(False)
    assert not shortcuts.website_input.isEnabled()
    shortcuts.website_shortcut.setChecked(True)
    assert shortcuts.website_input.isEnabled()
    shortcuts.website_input.setText("https://example.com/support")
    assert panel.info_page.website_input.text() == "https://example.com/support"
    assert SetupConfig.from_window(panel).website == "https://example.com/support"

    settings = capture_settings(panel)
    shortcuts.website_input.clear()
    restore_settings(panel, settings)
    wait_validation(panel)
    assert shortcuts.website_input.text() == "https://example.com/support"
    assert shortcuts.website_input.isEnabled()
    shortcuts.website_shortcut.setChecked(False)
    assert not shortcuts.website_input.isEnabled()
    shortcuts.website_shortcut.setChecked(True)
    shortcuts.no_start_menu_folder.setChecked(True)
    assert not shortcuts.website_input.isEnabled()
    assert shortcuts.website_input.text() == "https://example.com/support"


@pytest.mark.parametrize("height", [650, 866])
def test_password_checkbox_keeps_compiler_layout_stable(panel, height, tmp_path, monkeypatch):
    monkeypatch.setattr("exe_builder.installer.validation.probe_python", lambda _: "3.14.0")
    populate(panel, tmp_path)
    panel.resize(850, height)
    panel._reachable = 9
    panel.show()
    panel.nav.setCurrentRow(8)
    QApplication.processEvents()
    compiler = panel.compiler_page
    fields = (compiler.filename_input, compiler.icon_input, compiler.password_input,
              compiler.password_visibility_button, compiler.encrypt_files)

    def geometry():
        scroll = panel.pages.currentWidget()
        return ([field.geometry().getRect() for field in fields],
                scroll.verticalScrollBar().value(), scroll.verticalScrollBar().maximum())

    before = geometry()

    def slow_probe(_):
        time.sleep(0.3)
        return "3.14.0"

    monkeypatch.setattr("exe_builder.installer.validation.probe_python", slow_probe)
    for checked in (True, False, True, False):
        pending_geometry = geometry()
        compiler.encrypt_files.click()
        assert compiler.encrypt_files.isChecked() is checked
        QApplication.processEvents()
        QTest.qWait(20)
        assert geometry() == pending_geometry
        QTest.qWait(150)
        assert geometry() == pending_geometry
        wait_validation(panel)
        QApplication.processEvents()
        # Empty messages collapse; a password error may extend the frame below
        # the controls, but must never move them or change the scroll position.
        assert geometry()[:2] == before[:2]
        assert compiler.validation_label.isHidden() is not checked
        if not checked:
            assert geometry() == before
    panel.hide()


def test_empty_password_blocks_compiler_progression(panel, tmp_path, monkeypatch):
    monkeypatch.setattr("exe_builder.installer.validation.probe_python", lambda python: "3.14.10")
    populate(panel, tmp_path)
    panel._reachable = 9
    panel.nav.setCurrentRow(8)
    compiler = panel.compiler_page

    for password in ("", "secret", "", " "):
        compiler.encrypt_files.setChecked(True)
        compiler.password_input.setText(password)
        panel.refresh()
        wait_validation(panel)
        missing = not password
        assert compiler.needs_password() is missing
        assert compiler.is_complete() is not missing
        assert panel.continue_buttons[8].isEnabled() is not missing
        assert panel.finish_page.build_button.isEnabled() is not missing
        color = Colors.ERROR if missing else Colors.SUCCESS
        assert qcolor_name(color) in panel.frames[8].styleSheet()
        if missing:
            assert "Enter an installer password" in compiler.validation_label.text()
            assert "Enter an installer password" in panel.build_error()
            panel.advance(8)
            wait_validation(panel)
            assert panel.nav.currentRow() == 8

    compiler.password_input.clear()
    compiler.encrypt_files.setChecked(False)
    panel.refresh()
    wait_validation(panel)
    assert not compiler.needs_password()
    assert panel.continue_buttons[8].isEnabled()
    assert qcolor_name(Colors.SUCCESS) in panel.frames[8].styleSheet()
    panel.continue_buttons[8].click()
    wait_validation(panel)
    assert panel.nav.currentRow() == 9


def test_encryption_checkbox_controls_password_entry_and_visibility(panel):
    from exe_builder.installer.setup_config import SetupConfig

    compiler = panel.compiler_page
    assert not compiler.encrypt_files.isChecked()
    assert compiler.encrypt_files.isEnabled()
    assert not compiler.password_input.isEnabled()
    assert not compiler.password_visibility_button.isEnabled()
    compiler.encrypt_files.click()
    assert compiler.password_input.isEnabled()
    assert compiler.password_visibility_button.isEnabled()
    assert not SetupConfig.from_window(panel).encrypt
    compiler.password_input.setText("secret")
    assert compiler.encrypt_files.isChecked()
    assert SetupConfig.from_window(panel).encrypt
    compiler.password_visibility_button.click()
    assert compiler.password_input.echoMode() == QLineEdit.EchoMode.Normal
    compiler.password_input.clear()
    assert compiler.encrypt_files.isChecked()
    compiler.password_input.setText("edited secret")
    compiler.encrypt_files.click()
    assert not compiler.encrypt_files.isChecked()
    assert not compiler.password_input.isEnabled()
    assert not compiler.password_visibility_button.isEnabled()
    assert compiler.password_input.text() == ""
    assert not compiler.password_visibility_button.isChecked()
    assert compiler.password_input.echoMode() == QLineEdit.EchoMode.Password
    assert SetupConfig.from_window(panel).password == ""
    assert not SetupConfig.from_window(panel).encrypt
    assert capture_settings(panel)["compiler_page.encrypt_files"] is False
    compiler.encrypt_files.click()
    assert compiler.password_input.isEnabled()
    assert compiler.password_visibility_button.isEnabled()
    assert compiler.password_input.text() == ""


@pytest.mark.parametrize("encrypted", [False, True])
def test_saved_encryption_choice_waits_for_password_reentry(panel, encrypted):
    from exe_builder.installer.setup_presets import restore_settings
    from exe_builder.installer.setup_config import SetupConfig

    compiler = panel.compiler_page
    compiler.encrypt_files.setChecked(True)
    compiler.password_input.setText("secret")
    settings = capture_settings(panel)
    # Older presets can require a password without payload encryption.
    settings["compiler_page.encrypt_files"] = encrypted
    assert "secret" not in str(settings)
    compiler.password_visibility_button.click()
    restore_settings(panel, settings)
    wait_validation(panel)
    assert compiler.needs_password()
    assert compiler.encrypt_files.isEnabled()
    assert compiler.encrypt_files.isChecked() is encrypted
    assert compiler.password_input.isEnabled() is encrypted
    assert compiler.password_visibility_button.isEnabled() is encrypted
    assert not compiler.password_visibility_button.isChecked()
    assert compiler.password_input.echoMode() == QLineEdit.EchoMode.Password
    assert capture_settings(panel)["compiler_page.encrypt_files"] is encrypted
    assert not SetupConfig.from_window(panel).encrypt
    assert ("Yes (after password re-entry)" in panel.finish_page.summary.toPlainText()) is encrypted
    compiler.encrypt_files.setChecked(True)
    compiler.password_input.setText("reentered")
    assert compiler.encrypt_files.isEnabled()
    assert compiler.encrypt_files.isChecked()
    assert SetupConfig.from_window(panel).encrypt
    compiler.encrypt_files.click()
    assert not compiler.needs_password()
    assert not capture_settings(panel)["password_required"]
    assert SetupConfig.from_window(panel).password == ""
    restore_settings(panel, settings)
    compiler.encrypt_files.setChecked(True)
    compiler.encrypt_files.click()
    assert not compiler.needs_password()
    assert not capture_settings(panel)["password_required"]


def test_guided_progression_and_readiness(panel, tmp_path):
    assert panel._reachable == 1
    assert panel.nav.currentRow() == 1
    assert panel.nav.item(0).isHidden()
    panel.advance(1)
    wait_validation(panel)
    assert panel.nav.currentRow() == 1
    assert "name and version" in panel._errors[1]
    populate(panel, tmp_path)
    for index in range(1, 9):
        panel.advance(index)
        wait_validation(panel)
        assert panel.nav.currentRow() == index + 1
    assert panel.finish_page.build_button.isEnabled()
    assert qcolor_name(Colors.SUCCESS) in panel.frames[9].styleSheet()
    panel.info_page.name_input.clear()
    panel.refresh()
    wait_validation(panel)
    assert not panel.finish_page.build_button.isEnabled()
    assert qcolor_name(Colors.ERROR) in panel.frames[1].styleSheet()


def test_ready_installer_has_no_redundant_ready_message(panel):
    panel._reachable = 9
    panel._errors = [None] * 9
    panel._build_error = None
    panel._validation_pending = False
    panel.nav.setCurrentRow(9)
    panel._render_validation()

    assert panel.finish_page.status.text() == ""


@pytest.mark.parametrize("ready", [False, True])
def test_pending_validation_preserves_section_borders(panel, ready):
    panel._errors[1] = None if ready else "Application name is required"
    panel._render_validation()
    borders = [frame.styleSheet() for frame in panel.frames]
    can_continue = panel.continue_buttons[1].isEnabled()
    assert qcolor_name(Colors.SUCCESS if ready else Colors.ERROR) in borders[1]

    for _ in range(3):
        panel._mark_validation_pending()
        assert [frame.styleSheet() for frame in panel.frames] == borders
        assert panel.continue_buttons[1].isEnabled() == can_continue

    panel.refresh()
    wait_validation(panel)
    assert qcolor_name(Colors.ERROR) in panel.frames[1].styleSheet()


def test_build_validation_preserves_border_and_uses_neutral_status(panel, tmp_path, monkeypatch):
    monkeypatch.setattr("exe_builder.installer.validation.probe_python", lambda python: "3.14.10")
    populate(panel, tmp_path)
    panel._reachable = 9
    panel.nav.setCurrentRow(9)
    border = panel.frames[9].styleSheet()
    monkeypatch.setattr(panel.finish_page, "build_validated", Mock())
    panel.finish_page.build_button.click()
    assert panel._validation_pending
    assert panel.frames[9].styleSheet() == border
    assert qcolor_name(Colors.MUTED_BORDER) in panel.finish_page.status.styleSheet()
    wait_validation(panel)
    assert qcolor_name(Colors.SUCCESS) in panel.frames[9].styleSheet()
    assert qcolor_name(Colors.SUCCESS) in panel.finish_page.status.styleSheet()
    panel.finish_page.build_validated.assert_called_once()


def test_dependencies_and_missing_supporting_files_block_build(panel, tmp_path, monkeypatch):
    populate(panel, tmp_path)
    panel.files_page.add_paths([str(tmp_path / "missing.dll")], "file")
    panel.refresh()
    wait_validation(panel)
    assert not panel._errors[3]
    assert panel.files_page.selected_entries() == []
    assert panel.preset_warning.text() == ""
    panel.files_page.files_list.clear()
    def missing_dependencies(python):
        raise ValueError("Install PyInstaller, cryptography in the selected Python.")
    monkeypatch.setattr("exe_builder.installer.validation.probe_python", missing_dependencies)
    panel.refresh()
    wait_validation(panel)
    assert "Install PyInstaller, cryptography" in panel.build_error()
    assert not panel.finish_page.build_button.isEnabled()


def test_legacy_presets_keep_password_private_and_restore_progress(panel, tmp_path):
    populate(panel, tmp_path)
    panel.compiler_page.encrypt_files.setChecked(True)
    panel.compiler_page.password_input.setText("secret")
    settings = capture_settings(panel)
    assert "secret" not in str(settings)
    preset = panel.preset_store.save("Example", settings)
    panel.refresh_presets(preset["id"])
    assert panel.load_selected_setup()
    wait_validation(panel)
    assert panel.compiler_page.password_input.text() == ""
    assert panel.compiler_page.needs_password()
    assert panel._reachable == 8
    assert panel.pages.currentIndex() == 8
    assert not panel.finish_page.build_button.isEnabled()
    panel.compiler_page.password_input.setText("secret")
    wait_validation(panel)
    panel.advance(8)
    wait_validation(panel)
    assert panel.nav.currentRow() == 9
    assert panel.finish_page.build_button.isEnabled()
    panel.preset_dropdown.setCurrentIndex(0)
    panel.advance(0)
    wait_validation(panel)
    assert panel._reachable == 1
    assert panel.info_page.name_input.text() == ""


def test_busy_locks_inputs_and_keeps_cancellation(panel, tmp_path):
    populate(panel, tmp_path)
    worker = Mock()
    worker.isRunning.return_value = True
    panel.finish_page.worker = worker
    panel.on_build_busy(True)
    assert panel.host.building
    assert not panel.info_page.isEnabled()
    current = panel.pages.currentIndex()
    panel.nav.setCurrentRow(8)
    panel.advance(1)
    assert panel.nav.currentRow() == panel.pages.currentIndex() == current
    assert panel.finish_page.build_button.isEnabled()
    assert panel.finish_page.build_button.text() == "Cancel Build"
    assert len([button for button in panel.finish_page.findChildren(QPushButton)
                if button.text() == "Cancel Build"]) == 1
    panel.finish_page.append_build_log("Compiler output")
    assert panel.finish_page.details.toPlainText() == "Compiler output"
    panel.finish_page.build_button.click()
    worker.cancel.assert_called_once()
    assert panel.finish_page.details.toPlainText() == ""
    panel.finish_page.append_build_log("Late cleanup output")
    assert panel.finish_page.details.toPlainText() == ""
    panel.finish_page.on_cancelled()
    assert panel.finish_page.details.toPlainText() == ""
    worker.isRunning.return_value = False
    panel.on_build_busy(False)
    assert panel.info_page.isEnabled()
    assert panel.finish_page.build_button.text() == "Build Installer"


def test_build_page_keeps_existing_artifact_on_revisit(panel, tmp_path):
    populate(panel, tmp_path)
    output = tmp_path / "Setup.exe"
    output.write_bytes(b"MZprevious")
    panel.finish_page.output = str(output)
    panel.refresh()
    wait_validation(panel)
    panel.finish_page.prepare()
    assert panel.finish_page.run_button.isEnabled()
    assert output.read_bytes() == b"MZprevious"


def wait_artifact(page, available):
    deadline = time.perf_counter() + 4
    while page.run_button.isEnabled() != available:
        QApplication.processEvents()
        if time.perf_counter() > deadline:
            pytest.fail("Installer output availability did not update")
        QTest.qWait(10)
    assert page.folder_button.isEnabled() == available


@pytest.mark.parametrize("remove_folder", [False, True])
def test_installer_actions_track_deleted_and_restored_exe(panel, tmp_path, remove_folder):
    folder = tmp_path / "output"
    folder.mkdir()
    output = folder / "Setup.exe"
    output.write_bytes(b"MZ")
    page = panel.finish_page
    page.on_success(str(output))
    wait_validation(panel)
    wait_artifact(page, True)
    output.unlink()
    if remove_folder:
        folder.rmdir()
    wait_artifact(page, False)
    folder.mkdir(exist_ok=True)
    output.write_bytes(b"MZ")
    wait_artifact(page, True)


@pytest.mark.parametrize("action", ["run_setup", "open_folder"])
def test_installer_action_rechecks_missing_exe(panel, tmp_path, monkeypatch, action):
    page = panel.finish_page
    output = tmp_path / "Setup.exe"
    page.output = str(output)
    page.artifact_exists = True
    page.update_actions()
    startfile = Mock()
    monkeypatch.setattr("exe_builder.installer.finish_setup.os.startfile", startfile)
    getattr(page, action)()
    wait_artifact(page, False)
    startfile.assert_not_called()


def test_installer_monitor_ignores_stale_output_and_busy_actions(panel, tmp_path):
    page = panel.finish_page
    page.output = str(tmp_path / "new.exe")
    page._artifact_results.put((str(tmp_path / "old.exe"), page._artifact_revision, True))
    page.worker = Mock()
    page.worker.isRunning.return_value = True
    page.check_artifact()
    page.run_setup()
    page.open_folder()
    assert page._artifact_action is None
    assert not page.run_button.isEnabled()
    assert not page.folder_button.isEnabled()


@pytest.mark.parametrize("action", ["run_setup", "open_folder"])
def test_installer_action_opens_existing_target_after_probe(panel, tmp_path, monkeypatch, action):
    page = panel.finish_page
    output = tmp_path / "Setup.exe"
    output.write_bytes(b"MZ")
    page.output = str(output)
    startfile = Mock()
    monkeypatch.setattr("exe_builder.installer.finish_setup.os.startfile", startfile)
    getattr(page, action)()
    deadline = time.perf_counter() + 4
    while not startfile.called:
        QApplication.processEvents()
        if time.perf_counter() > deadline:
            pytest.fail("Installer action did not complete")
        QTest.qWait(10)
    startfile.assert_called_once_with(str(output if action == "run_setup" else tmp_path))


def test_failure_and_cancel_messages_survive_refresh(panel, tmp_path):
    populate(panel, tmp_path)
    panel._reachable = 9
    panel.nav.setCurrentRow(9)
    panel.finish_page.on_failure("Compiler failed")
    panel.on_build_busy(False)
    assert panel.finish_page.status.text() == "Build failed: Compiler failed"
    panel.finish_page.on_cancelled()
    panel.refresh()
    wait_validation(panel)
    assert "Build cancelled" in panel.finish_page.status.text()


def test_all_tabs_fit_window_without_horizontal_scrolling(panel, tmp_path):
    populate(panel, tmp_path)
    panel._reachable = 9
    panel.show()
    for index in range(10):
        panel.nav.setCurrentRow(index)
        QApplication.processEvents()
        assert panel.pages.currentWidget().horizontalScrollBar().maximum() == 0
    panel.hide()


@pytest.mark.parametrize("size", [(850, 866), (850, 650)])
def test_section_frames_fit_content_with_continue_directly_below(panel, size):
    panel._reachable = 9
    panel.resize(*size)
    panel.show()
    for index in range(1, 10):
        panel.nav.setCurrentRow(index)
        QApplication.processEvents()
        frame = panel.frames[index]
        content = panel.sections[index][1]
        # Only the content widget occupies the frame; no footer row remains.
        assert frame.layout().count() == 1
        if content is panel.finish_page:
            page = frame.parentWidget()
            assert frame.geometry().bottom() == page.height() - page.layout().contentsMargins().bottom() - 1
        else:
            assert frame.height() <= max(frame.sizeHint().height(), frame.heightForWidth(frame.width()))
        assert content.geometry().bottom() < frame.height()
        if index < 9:
            button = panel.continue_buttons[index]
            assert button.x() == frame.x()
            gap = button.y() - (frame.y() + frame.height())
            assert 0 <= gap <= frame.parentWidget().layout().spacing() + 1
        assert panel.pages.currentWidget().horizontalScrollBar().maximum() == 0
    panel.hide()


@pytest.mark.parametrize("with_files", [False, True])
def test_tab_switching_does_not_revalidate(panel, tmp_path, monkeypatch, with_files):
    from exe_builder.installer.setup_config import SetupConfig

    if with_files:
        populate(panel, tmp_path)
        folder = tmp_path / "assets"
        (folder / "nested").mkdir(parents=True)
        (folder / "nested" / "data.txt").write_text("data")
        panel.files_page.add_paths([str(folder)], "folder")
    panel.refresh_timer.stop()
    panel._reachable = 9
    panel.refresh()
    wait_validation(panel)
    validate = Mock(side_effect=AssertionError("Navigation must not validate"))
    monkeypatch.setattr(panel, "build_error", validate)
    monkeypatch.setattr(panel, "section_errors", validate)
    monkeypatch.setattr(SetupConfig, "collect_files", validate)
    for _ in range(3):
        for index in range(1, panel._reachable + 1):
            panel.nav.setCurrentRow(index)
            QApplication.processEvents()
            assert panel.pages.currentIndex() == index
    validate.assert_not_called()


def test_unchanged_render_does_not_reapply_styles(panel, monkeypatch):
    widgets = [*panel.frames, panel.finish_page.build_button]
    setters = []
    for widget in widgets:
        setter = Mock(wraps=widget.setStyleSheet)
        monkeypatch.setattr(widget, "setStyleSheet", setter)
        setters.append(setter)
    panel._render_validation()
    for setter in setters:
        setter.assert_not_called()


def test_build_tab_stays_disabled_while_edits_await_validation(panel, tmp_path):
    populate(panel, tmp_path)
    panel._reachable = 9
    panel.refresh()
    wait_validation(panel)
    panel.info_page.name_input.clear()
    panel.nav.setCurrentRow(9)
    assert not panel.finish_page.build_button.isEnabled()
    panel.refresh_timer.stop()
    panel.refresh()
    wait_validation(panel)
    assert panel._errors[1]
    assert not panel.finish_page.build_button.isEnabled()


def test_tab_switch_reports_diagnostic_timings(panel, tmp_path):
    import json
    from exe_builder.ui.ui_diagnostics import UIDiagnostics

    populate(panel, tmp_path)
    diagnostics = UIDiagnostics(panel, directory=tmp_path)
    panel.diagnostics = diagnostics
    try:
        panel._reachable = 9
        panel.refresh()
        wait_validation(panel)
        panel.nav.setCurrentRow(2)
        QApplication.processEvents()
        rows = [json.loads(line) for line in diagnostics.path.read_text().splitlines()]
        assert {row["event"] for row in rows} >= {
            "session", "switch_start", "switch_handler", "event_loop_resumed"}
        assert all(row["section"] == 2 for row in rows if "section" in row)
    finally:
        diagnostics.stop()
        panel.diagnostics = None


def test_third_mode_switches_and_restores_preference(monkeypatch, tmp_path):
    import ctypes
    from PySide6.QtGui import QCloseEvent
    from exe_builder.controllers.activation_controller import ActivationController
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    from exe_builder.main import EXEBuilderApp

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    app = QApplication.instance() or QApplication([])
    window = EXEBuilderApp()
    window.suppress_exit_dialogue_enabled = True
    window.set_build_mode("installer")
    assert window.build_mode_stack.currentWidget() is window.installer_panel
    window.installer_panel.info_page.name_input.setText("Keep this draft")
    window.set_build_mode("dotnet")
    window.set_build_mode("python")
    window.set_build_mode("installer")
    assert window.installer_panel.info_page.name_input.text() == "Keep this draft"
    worker = Mock()
    worker.isRunning.return_value = True
    window.installer_panel.finish_page.worker = worker
    window.installer_panel.on_build_busy(True)
    assert all(not button.isEnabled() for button, _ in window.installer_panel.mode_buttons)
    assert all(not button.isEnabled() for button in window.installer_mode_buttons)
    window.set_build_mode("python")
    assert window.build_mode == "installer"
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    worker.cancel.assert_called_once()
    worker.isRunning.return_value = False
    window.installer_panel.on_build_busy(False)
    restored = EXEBuilderApp()
    restored.suppress_exit_dialogue_enabled = True
    try:
        assert restored.build_mode == "installer"
        assert restored.build_mode_stack.currentWidget() is restored.installer_panel
    finally:
        restored.close()
        app.processEvents()


def test_sidebar_remains_responsive_during_slow_validation(panel, tmp_path, monkeypatch):
    import threading
    from PySide6.QtCore import QTimer, Qt
    from exe_builder.installer.setup_config import SetupConfig

    monkeypatch.setattr("exe_builder.installer.validation.probe_python", lambda python: "3.14.10")
    populate(panel, tmp_path)
    original = SetupConfig.collect_files
    started = threading.Event()

    def slow_collect(config, **kwargs):
        started.set()
        time.sleep(2)
        return original(config, **kwargs)

    monkeypatch.setattr(SetupConfig, "collect_files", slow_collect)
    panel._reachable = 9
    panel.show()
    beats = []
    timer = QTimer(panel)
    timer.setInterval(20)
    timer.timeout.connect(lambda: beats.append(time.perf_counter()))
    timer.start()
    try:
        panel.nav.setCurrentRow(9)
        panel.refresh()
        assert started.wait(1)
        for index in (8, 6, 4, 2, 1):
            before = time.perf_counter()
            QTest.mouseClick(panel.nav.viewport(), Qt.LeftButton,
                             pos=panel.nav.visualItemRect(panel.nav.item(index)).center())
            QApplication.processEvents()
            assert time.perf_counter() - before < 0.5
            assert panel.pages.currentIndex() == index
        panel.nav.setCurrentRow(9)
        assert panel.pages.currentIndex() == 9
        assert panel.nav.currentRow() == 9
        assert panel._validation_pending
        assert not panel.finish_page.build_button.isEnabled()
        assert panel.continue_buttons[1].isEnabled()
        QTest.qWait(100)
        assert len(beats) >= 2
        wait_validation(panel)
        assert panel.finish_page.build_button.isEnabled()
    finally:
        timer.stop()
        panel.hide()


def test_latest_edit_wins_and_pending_requests_are_coalesced(panel, tmp_path, monkeypatch):
    import threading
    from exe_builder.installer import validation

    populate(panel, tmp_path)
    original = validation.validate_snapshot
    started, release = threading.Event(), threading.Event()
    names = []

    def held_validation(config, *args):
        names.append(config.name)
        if len(names) == 1:
            started.set()
            release.wait(3)
        return original(config, *args)

    monkeypatch.setattr(validation, "validate_snapshot", held_validation)
    panel.refresh()
    assert started.wait(1)
    panel.info_page.name_input.setText("Discard this edit")
    panel.refresh()
    panel.info_page.name_input.clear()
    panel.refresh()
    release.set()
    wait_validation(panel)
    assert names == ["Example", ""]
    assert panel._errors[1]
    assert not panel.finish_page.build_button.isEnabled()


def test_filesystem_field_handlers_do_not_run_synchronous_checks(panel, monkeypatch):
    from pathlib import Path
    check = Mock(side_effect=AssertionError("Filesystem access on UI thread"))
    monkeypatch.setattr(Path, "is_file", check)
    monkeypatch.setattr(Path, "is_dir", check)
    panel.compiler_page.output_folder_input.setText("unavailable-output")
    panel.compiler_page.icon_input.setText("unavailable.ico")
    panel.documentation_page.license_input.setText("unavailable.txt")
    check.assert_not_called()
    panel.refresh_timer.stop()


def test_build_requires_fresh_background_validation(panel, tmp_path, monkeypatch):
    from exe_builder.installer import finish_setup
    exe = populate(panel, tmp_path)
    assert panel.finish_page.build_button.isEnabled()
    exe.unlink()
    worker = Mock()
    monkeypatch.setattr(finish_setup, "BuildThread", worker)
    panel.finish_page.build()
    wait_validation(panel)
    worker.assert_not_called()
    assert "existing application EXE" in panel.finish_page.status.text()


def test_validation_collects_files_once_per_request(panel, tmp_path, monkeypatch):
    from exe_builder.installer.setup_config import SetupConfig
    populate(panel, tmp_path)
    original = SetupConfig.collect_files
    calls = []

    def collect(config, **kwargs):
        calls.append(config)
        return original(config, **kwargs)

    monkeypatch.setattr(SetupConfig, "collect_files", collect)
    panel.refresh()
    wait_validation(panel)
    assert len(calls) == 1


def test_mode_entry_stays_responsive_with_slow_validation(monkeypatch, tmp_path):
    import ctypes
    import threading
    from PySide6.QtCore import Qt
    from exe_builder.controllers.activation_controller import ActivationController
    from exe_builder.installer import validation

    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    from exe_builder.main import EXEBuilderApp

    app = QApplication.instance() or QApplication([])
    previous_style = app.style().objectName()
    app.setStyle("Fusion")
    window = EXEBuilderApp()
    window.suppress_exit_dialogue_enabled = True
    window.show()
    installer = window.installer_panel
    wait_validation(installer)
    original = validation.validate_snapshot
    started = threading.Event()

    def slow_validate(*args):
        started.set()
        time.sleep(2)
        return original(*args)

    monkeypatch.setattr(validation, "validate_snapshot", slow_validate)
    try:
        for mode, button in zip(("python", "dotnet"), window.installer_mode_buttons):
            window.set_build_mode(mode)
            QApplication.processEvents()
            started.clear()
            before = time.perf_counter()
            QTest.mouseClick(button, Qt.LeftButton)
            QApplication.processEvents()
            assert time.perf_counter() - before < 0.5
            assert window.build_mode_stack.currentWidget() is installer
            assert started.wait(1)
            assert installer._validation_pending
            QTest.qWait(100)
            assert installer._validation_pending
            wait_validation(installer)
    finally:
        window.close()
        app.processEvents()
        assert installer.validation._shutdown.is_set()
        app.setStyle(previous_style)


def test_closing_during_validation_does_not_wait_or_apply_results(panel, monkeypatch):
    import threading
    from exe_builder.installer import validation

    started, release = threading.Event(), threading.Event()
    original = validation.validate_snapshot

    def hold(*args):
        started.set()
        release.wait(3)
        return original(*args)

    monkeypatch.setattr(validation, "validate_snapshot", hold)
    completed = Mock()
    panel.validation.completed.connect(completed)
    panel.refresh()
    assert started.wait(1)
    thread = panel.validation._thread
    before = time.perf_counter()
    panel.validation.stop()
    panel.close()
    assert time.perf_counter() - before < 0.5
    release.set()
    thread.join(timeout=2)
    QApplication.processEvents()
    assert not thread.is_alive()
    completed.assert_not_called()


def test_validated_build_starts_worker_with_checked_snapshot(panel, tmp_path, monkeypatch):
    from exe_builder.installer import finish_setup
    populate(panel, tmp_path)
    worker = Mock()
    worker.isRunning.return_value = False
    worker.start.side_effect = lambda: setattr(worker.isRunning, "return_value", True)
    factory = Mock(return_value=worker)
    monkeypatch.setattr(finish_setup, "BuildThread", factory)
    panel.finish_page.build()
    assert panel._validation_pending
    factory.assert_not_called()
    wait_validation(panel)
    factory.assert_called_once()
    assert factory.call_args.args[0].name == "Example"
    worker.start.assert_called_once()
    assert panel.host.building
    page = panel.finish_page
    assert (page.progress.minimum(), page.progress.maximum(), page.progress.value()) == (0, 100, 0)
    assert page.progress.isTextVisible()
    update_progress = worker.progress.connect.call_args.args[0]
    update_progress(48)
    assert page.progress.value() == 48
    page.cancel_build()
    update_progress(70)
    assert page.progress.value() == 48
    page.on_cancelled()
    page.on_stopped()
    assert page.progress.value() == 0
    worker.isRunning.return_value = False
    panel.on_build_busy(False)


def test_edit_cancels_pending_build_preflight(panel, tmp_path, monkeypatch):
    import threading
    from exe_builder.installer import validation, finish_setup
    populate(panel, tmp_path)
    original = validation.validate_snapshot
    started, release = threading.Event(), threading.Event()

    def hold(*args):
        started.set()
        release.wait(3)
        return original(*args)

    monkeypatch.setattr(validation, "validate_snapshot", hold)
    factory = Mock()
    monkeypatch.setattr(finish_setup, "BuildThread", factory)
    panel.finish_page.build()
    assert started.wait(1)
    panel.info_page.name_input.setText("Changed while checking")
    panel.refresh()
    release.set()
    wait_validation(panel)
    factory.assert_not_called()


def test_mode_change_during_overwrite_confirmation_does_not_start_build(panel, tmp_path, monkeypatch):
    from exe_builder.installer import finish_setup
    populate(panel, tmp_path)
    existing_setup = tmp_path / "mysetup_setup" / "mysetup_setup.exe"
    existing_setup.parent.mkdir()
    existing_setup.write_bytes(b"previous setup")
    factory = Mock()
    monkeypatch.setattr(finish_setup, "BuildThread", factory)

    def confirm(*args):
        panel.host.build_mode = "python"
        return finish_setup.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(finish_setup.QMessageBox, "question", confirm)
    panel.finish_page.build()
    wait_validation(panel)
    factory.assert_not_called()
    assert existing_setup.read_bytes() == b"previous setup"


def test_destroyed_owner_cancels_worker_without_touching_qt(panel, monkeypatch):
    import threading
    import shiboken6
    from PySide6.QtCore import QObject
    from exe_builder.installer.setup_config import SetupConfig
    from exe_builder.installer import validation

    started, release = threading.Event(), threading.Event()
    original = validation.validate_snapshot

    def hold(*args):
        started.set()
        release.wait(3)
        return original(*args)

    monkeypatch.setattr(validation, "validate_snapshot", hold)
    owner = QObject()
    coordinator = validation.ValidationCoordinator(owner)
    completed = Mock()
    coordinator.completed.connect(completed)
    coordinator.request(SetupConfig.from_window(panel), False, None)
    assert started.wait(1)
    shutdown = coordinator._shutdown
    thread = coordinator._thread
    shiboken6.delete(owner)
    assert shutdown.is_set()
    release.set()
    thread.join(timeout=2)
    QApplication.processEvents()
    assert not thread.is_alive()
    completed.assert_not_called()


def test_sidebar_loads_new_setup_and_unlocks_valid_jumps(panel, tmp_path):
    from PySide6.QtCore import Qt

    panel.show()
    QTest.mouseClick(panel.nav.viewport(), Qt.LeftButton,
                    pos=panel.nav.visualItemRect(panel.nav.item(1)).center())
    wait_validation(panel)
    assert panel.pages.currentIndex() == 1
    assert panel._reachable == 1
    populate(panel, tmp_path)
    assert panel._reachable == 9
    QTest.mouseClick(panel.nav.viewport(), Qt.LeftButton,
                    pos=panel.nav.visualItemRect(panel.nav.item(8)).center())
    assert panel.pages.currentIndex() == 8
    panel.continue_buttons[8].click()
    wait_validation(panel)
    assert panel.pages.currentIndex() == 9
    panel.info_page.name_input.clear()
    assert panel.pages.currentIndex() == 9
    panel.nav.setCurrentRow(1)
    assert panel.pages.currentIndex() == 1
    panel.nav.setCurrentRow(8)
    assert panel.pages.currentIndex() == 1
    wait_validation(panel)
    assert panel._reachable == 1
    assert not panel.nav.item(2).flags() & Qt.ItemIsEnabled
    panel.advance(8)
    assert panel.pages.currentIndex() == 1
    panel.info_page.name_input.setText("Fixed")
    wait_validation(panel)
    assert panel._reachable == 9
    QTest.keyClick(panel.nav, Qt.Key_End)
    assert panel.pages.currentIndex() == 9
    panel.hide()


def test_sidebar_load_failure_preserves_current_page(panel, monkeypatch):
    monkeypatch.setattr(panel.preset_store, "load", Mock(side_effect=OSError("Cannot read setup")))
    panel.preset_dropdown.addItem("Broken", "broken")
    panel.preset_dropdown.setCurrentIndex(1)
    panel.preset_dropdown.activated.emit(1)
    assert panel.nav.currentRow() == panel.pages.currentIndex() == 1
    assert "Cannot read setup" in panel.preset_warning.text()
    assert panel.preset_dropdown.currentIndex() == panel.build_preset_dropdown.currentIndex() == 0


def test_sidebar_loads_selected_saved_setup(panel, tmp_path):
    populate(panel, tmp_path)
    preset = panel.preset_store.save("Saved", capture_settings(panel))
    panel.refresh_presets(preset["id"])
    panel.preset_dropdown.activated.emit(panel.preset_dropdown.currentIndex())
    wait_validation(panel)
    assert panel.active_preset_id == preset["id"]
    assert panel.pages.currentIndex() == 9
    assert panel._reachable == 9
    panel.nav.setCurrentRow(9)
    assert panel.pages.currentIndex() == 9


@pytest.mark.parametrize("source", ["preset_dropdown", "build_preset_dropdown"])
def test_saved_setup_opens_first_invalid_page(panel, tmp_path, source):
    executable = populate(panel, tmp_path)
    preset = panel.preset_store.save("Missing EXE", capture_settings(panel))
    panel.refresh_presets(preset["id"])
    panel.nav.setCurrentRow(9)
    executable.unlink()
    getattr(panel, source).activated.emit(1)
    wait_validation(panel)
    assert panel.nav.currentRow() == panel.pages.currentIndex() == 3
    assert panel.active_preset_id == preset["id"]
    assert panel.files_page.executable_input.text() == str(executable)
    assert panel.preset_store.load(preset["id"])
    assert not panel.finish_page.build_button.isEnabled()


def test_combined_build_locks_setup_controls(panel, tmp_path, monkeypatch):
    populate(panel, tmp_path)
    preset = panel.preset_store.save("Keep", capture_settings(panel))
    panel.refresh_presets(preset["id"])
    panel.host.building = True
    panel.update_delete_setup_action()
    assert not panel.preset_dropdown.isEnabled()
    assert not panel.build_preset_dropdown.isEnabled()
    assert not panel.delete_setup_button.isEnabled()
    load = Mock()
    delete = Mock()
    monkeypatch.setattr(panel.preset_store, "load", load)
    monkeypatch.setattr(panel.preset_store, "delete", delete)
    panel.activate_preset(1)
    panel.delete_selected_setup()
    load.assert_not_called()
    delete.assert_not_called()


@pytest.mark.parametrize("existing_exe", [False, True])
def test_build_page_uses_selected_executable(panel, tmp_path, monkeypatch, existing_exe):
    from exe_builder.installer import finish_setup

    populate(panel, tmp_path)
    if not existing_exe:
        panel.files_page.executable_input.clear()
    panel.refresh()
    assert panel.files_page.executable_input.isEnabled()
    assert not hasattr(panel.finish_page, "standalone_button")
    wait_validation(panel)
    if not existing_exe:
        assert panel._errors[3]
        assert not panel.finish_page.build_button.isEnabled()
        panel.files_page.executable_input.setText(str(tmp_path / "App.exe"))
        wait_validation(panel)
    panel.nav.setCurrentRow(9)
    assert panel.finish_page.build_button.isEnabled()
    factory = Mock()
    monkeypatch.setattr(finish_setup, "BuildThread", factory)
    factory.return_value.isRunning.return_value = False
    panel.finish_page.build_button.click()
    wait_validation(panel)
    factory.assert_called_once()
    config = factory.call_args.args[0]
    assert not config.application_from_combined
    assert config.executable == str(tmp_path / "App.exe")
    factory.return_value.start.assert_called_once()


def test_installer_setup_dropdowns_load_reset_and_lock_during_build(panel, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt

    assert panel.preset_dropdown.parentWidget() is panel.info_page
    assert panel.python_config_source.dropdown.parentWidget() is panel.info_page
    assert panel.build_preset_dropdown.parentWidget() is panel.finish_page.saved_setups_section
    assert panel.build_preset_dropdown.model() is panel.preset_dropdown.model()
    assert panel.preset_dropdown.height() == 28
    populate(panel, tmp_path)
    preset = panel.preset_store.save("Example", capture_settings(panel))
    panel.refresh_presets(preset["id"])
    panel.nav.setCurrentRow(9)
    panel.info_page.name_input.setText("Unsaved edit")
    panel.build_preset_dropdown.activated.emit(1)
    wait_validation(panel)
    assert panel.info_page.name_input.text() == "Example"
    assert panel.pages.currentIndex() == 9
    assert panel.active_preset_id == preset["id"]
    assert panel.build_preset_dropdown.currentIndex() == panel.preset_dropdown.currentIndex() == 1
    panel.show()
    panel.nav.setCurrentRow(9)
    QApplication.processEvents()
    controls = (panel.finish_page.save_button, panel.build_preset_dropdown, panel.delete_setup_button)
    assert all(control.isVisible() for control in controls)
    assert len({control.mapTo(panel, control.rect().center()).y() for control in controls}) == 1
    assert panel.pages.currentWidget().horizontalScrollBar().maximum() == 0
    panel.finish_page.worker = Mock()
    panel.finish_page.worker.isRunning.return_value = True
    panel.on_build_busy(True)
    assert not panel.preset_dropdown.isEnabled()
    assert not panel.build_preset_dropdown.isEnabled()
    assert not panel.delete_setup_button.isEnabled()
    panel.activate_preset(0)
    assert panel.active_preset_id == preset["id"]
    panel.finish_page.worker = None
    panel.on_build_busy(False)
    assert panel.preset_dropdown.itemText(0) == "Select a saved installer setup…"
    panel.preset_dropdown.activated.emit(0)
    assert panel.active_preset_id == preset["id"]
    panel.python_config_source.dropdown.activated.emit(0)
    wait_validation(panel)
    assert panel.active_preset_id is None
    assert panel.info_page.name_input.text() == ""
    assert panel.nav.currentRow() == 1
    assert panel.build_preset_dropdown.currentIndex() == 0
    assert panel.preset_store.load(preset["id"])
    panel.hide()


def test_installer_backup_round_trip_conflicts_and_private_fields(panel, tmp_path):
    import json
    source = tmp_path / "backup-app.exe"
    source.touch()
    panel.files_page.executable_input.setText(str(source))
    settings = capture_settings(panel)
    settings['compiler_page.password_input'] = 'never-export-this'
    preset = panel.preset_store.save('Example', settings)
    path = tmp_path / 'backup.json'
    assert panel.preset_store.export_setups(path) == (1, 0)
    payload = json.loads(path.read_text())
    assert 'never-export-this' not in path.read_text()
    target = PresetStore(tmp_path / 'imported')
    changed = capture_settings(panel)
    changed['info_page.name_input'] = 'Different'
    original = target.save('Example', changed)
    assert target.import_setups(path) == (1, 0)
    assert target.import_setups(path) == (0, 1)
    items, _ = target.list_presets()
    assert [item['name'] for item in items] == ['Example', 'Example (2)']
    assert target.load(original['id'])['settings'] == changed
    assert all(item['id'] != preset['id'] for item in items)
    payload['saved_setups'].append({'invalid': True})
    path.write_text(json.dumps(payload))
    empty = PresetStore(tmp_path / 'empty')
    with pytest.raises(ValueError):
        empty.import_setups(path)
    assert empty.list_presets() == ([], [])
    payload.update(builder='python', saved_setups=[])
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        target.import_setups(path)


@pytest.mark.parametrize("field", ["files_page.executable_input", "compiler_page.icon_input",
                                  "documentation_page.license_input", "documentation_page.before_input",
                                  "documentation_page.after_input", "file", "folder", "malformed"])
def test_installer_import_allows_missing_sources_but_rejects_malformed_settings(panel, tmp_path, field):
    import copy
    import json
    source = tmp_path / "valid.exe"
    source.touch()
    settings = capture_settings(panel)
    settings["files_page.executable_input"] = str(source)
    original = panel.preset_store.save("Existing", settings)
    backup = tmp_path / "backup.json"
    panel.preset_store.export_setups(backup)
    valid = json.loads(backup.read_text())["saved_setups"][0]
    valid["name"] = "New configuration"
    invalid = copy.deepcopy(valid)
    invalid["name"] = "Invalid configuration"
    if field == "malformed":
        invalid["settings"]["location"] = "invalid"
    elif field in ("file", "folder"):
        invalid["settings"]["files"] = [[field, str(tmp_path / "missing-source")]]
    else:
        invalid["settings"][field] = str(tmp_path / "missing-source")
    payload = dict(format="win11-exe-builder-saved-setups", version=2, builder="installer",
                   saved_setups=[valid, invalid])
    backup.write_text(json.dumps(payload))
    if field == "malformed":
        with pytest.raises(ValueError):
            panel.preset_store.import_setups(backup)
        assert panel.preset_store.list_presets() == ([original], [])
    else:
        assert panel.preset_store.import_setups(backup) == (2, 0)
        items, errors = panel.preset_store.list_presets()
        assert not errors
        restored = next(item for item in items if item["name"] == invalid["name"])
        assert restored["settings"] == invalid["settings"]
        assert panel.preset_store.load(original["id"]) == original


def test_installer_delete_all_menu_and_busy_backup_guards(panel, monkeypatch, tmp_path):
    panel.preset_store.save('One', capture_settings(panel))
    panel.preset_store.save('Two', capture_settings(panel))
    panel.refresh_presets()
    assert panel.delete_setup_button.menu() is panel.delete_setup_menu
    assert not panel.delete_selected_setup_action.isEnabled()
    assert panel.delete_all_setups_action.isEnabled()
    before = capture_settings(panel)
    monkeypatch.setattr(panel, 'confirm_delete_setup', lambda *args, **kwargs: False)
    panel.delete_all_setups_action.trigger()
    assert len(panel.preset_store.list_presets()[0]) == 2
    panel.host.building = True
    panel.update_delete_setup_action()
    assert not panel.finish_page.import_setups_button.isEnabled()
    assert not panel.finish_page.export_setups_button.isEnabled()
    monkeypatch.setattr(panel.preset_store, 'import_setups', Mock())
    panel.import_setups(tmp_path / 'ignored.json')
    panel.preset_store.import_setups.assert_not_called()
    panel.host.building = False
    panel.update_delete_setup_action()
    monkeypatch.setattr(panel, 'confirm_delete_setup', lambda *args, **kwargs: True)
    panel.delete_all_setups_action.trigger()
    assert panel.preset_store.list_presets() == ([], [])
    assert capture_settings(panel) == before
    assert not panel.delete_setup_button.isEnabled()


def test_installer_backup_preserves_draft_selection_and_layout(panel, tmp_path, monkeypatch):
    source = tmp_path / "backup-app.exe"
    source.touch()
    panel.files_page.executable_input.setText(str(source))
    preset = panel.preset_store.save('Saved', capture_settings(panel))
    panel.refresh_presets(preset['id'])
    panel.info_page.name_input.setText('Unsaved draft')
    before = capture_settings(panel)
    panel.export_setups()
    path = next(tmp_path.glob('installer_configurations_*.json'))
    # The isolated panel host is a mock, so bypass dialog construction here.
    monkeypatch.setattr(panel.host.configuration_menu_btn.folder_controller, 'import_path', lambda *args: str(path))
    panel.finish_page.import_setups_button.click()
    assert capture_settings(panel) == before
    assert panel.preset_dropdown.currentData() == preset['id']
    assert panel.build_preset_dropdown.currentData() == preset['id']
    panel.show()
    panel.nav.setCurrentRow(9)
    QApplication.processEvents()
    panel.pages.setCurrentIndex(9)
    QApplication.processEvents()
    finish = panel.finish_page
    finish.prepare()
    QApplication.processEvents()
    assert "Application Information" in finish.summary.toPlainText()
    assert finish.export_setups_button.isVisible()
    assert finish.import_setups_button.isVisible()
    assert panel.pages.currentWidget().horizontalScrollBar().maximum() == 0
    assert panel.pages.currentWidget().verticalScrollBar().maximum() == 0
    assert finish.summary.height() > 50
    assert finish.summary.geometry().bottom() < finish.backup_section.geometry().top()
    panel.grab().save(str(tmp_path / "installer-backups.png"))
    finish.details.setPlainText("Build log preserved")
    finish.details_toggle.setChecked(True)
    QApplication.processEvents()
    assert finish.summary.isHidden()
    assert finish.saved_setups_section.isHidden()
    assert finish.backup_section.isHidden()
    assert finish.details.isVisible()
    assert finish.details.height() > 50
    assert finish.details_toggle.isVisible()
    assert panel.pages.currentWidget().horizontalScrollBar().maximum() == 0
    assert panel.pages.currentWidget().verticalScrollBar().maximum() == 0
    finish.details_toggle.setChecked(False)
    QApplication.processEvents()
    assert finish.summary.isVisible()
    assert finish.saved_setups_section.isVisible()
    assert finish.backup_section.isVisible()
    assert finish.details.isHidden()
    assert finish.details.toPlainText() == "Build log preserved"
    assert capture_settings(panel) == before
    assert panel.build_preset_dropdown.currentData() == preset['id']
    assert panel.preset_store.load(preset['id'])
    panel.hide()


def test_installer_backup_io_errors_and_partial_delete(panel, tmp_path, monkeypatch):
    preset = panel.preset_store.save('First', capture_settings(panel))
    panel.preset_store.save('Second', capture_settings(panel))
    panel.refresh_presets(preset['id'])
    panel.active_preset_id = preset['id']
    panel.active_preset_name = preset['name']
    panel.import_setups(tmp_path / 'missing.json')
    panel.host.configuration_menu_btn.show_result.assert_called_once()
    with pytest.raises(OSError):
        panel.preset_store.export_setups(tmp_path / 'missing' / 'backup.json')
    corrupt = panel.preset_store.root / 'corrupt.json'
    corrupt.write_text('{broken')
    path = tmp_path / 'backup.json'
    assert panel.preset_store.export_setups(path) == (2, 1)
    original_delete = panel.preset_store.delete

    def delete(preset_id):
        if preset_id == preset['id']:
            original_delete(preset_id)
        else:
            raise PermissionError('Locked')

    monkeypatch.setattr(panel.preset_store, 'delete', delete)
    monkeypatch.setattr(panel, 'confirm_delete_setup', lambda *args, **kwargs: True)
    panel.delete_all_setups()
    assert panel.active_preset_id is None
    assert len(panel.preset_store.list_presets()[0]) == 1
    assert 'Deleted 1' in panel.finish_page.save_status.text()
    assert 'Locked' in panel.finish_page.save_status.text()
    assert corrupt.exists()


@pytest.mark.parametrize("kind", ["exe", "file", "folder"])
def test_missing_source_preserves_preset_and_editable_settings(panel, tmp_path, kind):
    exe = tmp_path / "app.exe"
    exe.touch()
    extra = tmp_path / "extra.txt"
    extra.touch()
    folder = tmp_path / "assets"
    folder.mkdir()
    panel.files_page.executable_input.setText(str(exe))
    panel.files_page.add_paths([str(extra)], "file")
    panel.files_page.add_paths([str(folder)], "folder")
    panel.info_page.publisher_input.setText("Keep publisher")
    saved = panel.preset_store.save("Sources", capture_settings(panel))
    panel.refresh_presets(saved["id"])
    panel.active_preset_id = saved["id"]
    panel.active_preset_name = saved["name"]
    target = {"exe": exe, "file": extra, "folder": folder}[kind]
    target.rmdir() if kind == "folder" else target.unlink()
    panel.refresh()
    wait_validation(panel)
    assert panel.preset_store.load(saved["id"])
    assert panel.active_preset_id == saved["id"]
    assert panel.preset_dropdown.currentData() == saved["id"]
    assert panel.build_preset_dropdown.currentData() == saved["id"]
    assert panel.info_page.publisher_input.text() == "Keep publisher"
    assert panel.files_page.executable_input.text() == str(exe)
    assert panel.files_page.selected_entries() == [("file", str(extra)), ("folder", str(folder))]
    assert panel.preset_warning.isHidden()
    assert str(target) in panel.preset_dropdown.itemData(1, Qt.ToolTipRole)
    assert "[missing sources]" in panel.preset_dropdown.currentText()
    assert not panel.finish_page.build_button.isEnabled()
    target.mkdir() if kind == "folder" else target.touch()
    panel.refresh()
    wait_validation(panel)
    assert "[missing sources]" not in panel.preset_dropdown.currentText()
    assert panel.preset_warning.text() == ""



def test_source_replacement_and_stale_audit_preserve_preset(panel, tmp_path):
    from exe_builder.installer.source_paths import audit_sources
    old = tmp_path / "old.exe"
    old.touch()
    new = tmp_path / "new.exe"
    new.touch()
    panel.files_page.executable_input.setText(str(old))
    saved = panel.preset_store.save("Keep", capture_settings(panel))
    panel.refresh_presets(saved["id"])
    snapshot = capture_settings(panel, normalize=False)
    old.unlink()
    result = audit_sources((snapshot, str(panel.preset_store.root)), False, None, lambda: None)
    panel.files_page.executable_input.setText(str(new))
    panel._sources_checked(None, result)
    assert panel.files_page.executable_input.text() == str(new)
    assert panel.preset_store.load(saved["id"])
    old.touch()
    panel.refresh()
    wait_validation(panel)
    assert panel.preset_store.load(saved["id"])


def test_missing_source_audit_never_deletes_saved_entry(panel, tmp_path, monkeypatch):
    path = tmp_path / "gone.exe"
    panel.files_page.executable_input.setText(str(path))
    saved = panel.preset_store.save("Blocked", capture_settings(panel))
    panel.active_preset_id = saved["id"]
    monkeypatch.setattr(panel.preset_store, "delete", Mock(side_effect=PermissionError("Access denied")))
    panel.refresh()
    wait_validation(panel)
    assert panel.preset_store.load(saved["id"])
    assert panel.active_preset_id == saved["id"]
    assert panel.files_page.executable_input.text() == str(path)
    panel.preset_store.delete.assert_not_called()
    assert panel.preset_warning.isHidden()


def test_save_with_missing_source_does_not_prompt_or_save(panel, tmp_path, monkeypatch):
    prompt = Mock()
    monkeypatch.setattr("exe_builder.installer.finish_setup.prompt_setup_name", prompt)
    panel.files_page.add_paths([str(tmp_path / "missing")], "file")
    panel.finish_page.save_setup()
    wait_validation(panel)
    prompt.assert_not_called()
    assert panel.preset_store.list_presets()[0] == []
    assert panel.files_page.selected_entries() == [("file", str(tmp_path / "missing"))]
    assert "Could not save" in panel.finish_page.save_status.text()


def test_source_audit_is_deferred_during_build(panel, tmp_path):
    panel.files_page.executable_input.setText(str(tmp_path / "gone.exe"))
    saved = panel.preset_store.save("Building", capture_settings(panel))
    panel.host.building = True
    panel.check_sources()
    assert panel.preset_store.load(saved["id"])
    assert panel.files_page.executable_input.text()
    panel.host.building = False
    panel.refresh()
    wait_validation(panel)
    assert panel.preset_store.load(saved["id"])
    assert panel.preset_warning.isHidden()



def test_source_permission_error_does_not_delete_preset(panel, tmp_path, monkeypatch):
    from exe_builder.installer import source_paths
    source = tmp_path / "protected.exe"
    source.touch()
    panel.files_page.executable_input.setText(str(source))
    saved = panel.preset_store.save("Protected", capture_settings(panel))
    real_stat = Path.stat
    def stat(path, *args, **kwargs):
        if path == source:
            raise PermissionError("Access denied")
        return real_stat(path, *args, **kwargs)
    monkeypatch.setattr(source_paths.Path, "stat", stat)
    panel.refresh()
    wait_validation(panel)
    assert panel.preset_store.load(saved["id"])
    assert panel.files_page.executable_input.text() == str(source)
    assert "Could not check source" in panel.preset_warning.text()


def test_periodic_source_check_preserves_inactive_entry(panel, tmp_path):
    settings = capture_settings(panel)
    settings["files"] = [["folder", str(tmp_path / "gone")]]
    panel.preset_store.save("Inactive", settings)
    panel.show()
    panel._poll_sources()
    wait_validation(panel)
    assert len(panel.preset_store.list_presets()[0]) == 1
    assert panel.preset_warning.isHidden()
    panel.hide()


@pytest.mark.parametrize("location", [0, 1, 2])
def test_installer_review_colours_paths_and_keeps_notes_white(panel, tmp_path, monkeypatch, location):
    from dataclasses import replace
    from PySide6.QtGui import QColor
    from exe_builder.installer.setup_config import SetupConfig

    panel.folder_page.location_input.setCurrentIndex(location)
    panel.folder_page.custom_input.setText(str(tmp_path / "Custom & <location>"))
    panel.folder_page.folder_input.setText("App & <folder>")
    panel.folder_page.update_preview()
    config = replace(SetupConfig.from_window(panel),
        name="Product & <name>", publisher="Publisher & <company>", website="https://example.com/?a=1&b=2",
        executable=str(tmp_path / "Main & <app>.exe"),
        files=[("folder", str(tmp_path / "Extra & <files>")), ("file", str(tmp_path / "Data & <file>.txt"))],
        documents={key: str(tmp_path / (key + " & <document>.txt")) for key in ("license", "before", "after")},
        output_folder="", filename="Setup & <file>", icon=str(tmp_path / "Icon & <app>.ico"))
    monkeypatch.setattr(SetupConfig, "from_window", lambda _: config)
    finish = panel.finish_page
    finish.prepare()
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QScrollArea
    assert isinstance(finish.summary, QScrollArea)
    assert finish.summary.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
    assert len(finish.summary.section_headings) == 8
    assert all("background-color:" in value.styleSheet() for _, value in finish.summary.rows)
    document = finish.summary.document()

    def check(value, colour):
        cursor = document.find(value)
        assert not cursor.isNull(), (value, finish.summary.toPlainText())
        assert cursor.charFormat().foreground().color() == QColor(colour), value

    for path in [config.executable, config.folder, config.custom_location, config.build_python,
                 config.icon, config.filename + ".exe", config.shortcuts["folder"],
                 *config.documents.values(), *(path for _, path in config.files)]:
        if path:
            check(path, Colors.SUCCESS)
    preview = panel.folder_page.preview.text().split("\n")[0].partition(": ")[2]
    check(preview, Colors.SUCCESS)
    for text in ["Application Information", "Name: Product & <name>", "Publisher: Publisher & <company>",
                 config.website, "Main executable:", " (default)", "Prompt for install mode:"]:
        check(text, "white")
    if location != 2:
        check(" (inactive)", "white")
    if location == 1:
        check("<username> represents the Windows username.", "white")
    assert "Main executable:\n" + config.executable in finish.summary.toPlainText()
    assert finish.summary_text(config) == finish.summary.toPlainText()

    config = replace(config, executable="", build_python="", icon="", documents=dict.fromkeys(config.documents, ""))
    finish.prepare()
    for text in ["Main executable: Not specified", "Python interpreter: Not selected",
                 "Installer icon: Default installer icon", "Licence agreement file: Not specified"]:
        check(text, "white")


def test_loaded_installer_configuration_saves_without_prompts(panel, monkeypatch):
    from exe_builder.installer import finish_setup

    prompt = Mock(return_value=("Saved", True))
    monkeypatch.setattr(finish_setup, "prompt_setup_name", prompt)
    panel.finish_page.save_setup()
    wait_validation(panel)
    assert prompt.call_count == 1
    preset_id = panel.active_preset_id
    old = panel.preset_store.load(preset_id)
    monkeypatch.setattr(finish_setup, "prompt_setup_name", lambda *_: pytest.fail("Unexpected name prompt"))
    monkeypatch.setattr(finish_setup.QMessageBox, "exec", lambda *_: pytest.fail("Unexpected confirmation"))
    panel.info_page.publisher_input.setText("Changed publisher")
    panel.shortcuts_page.desktop_shortcut.toggle()
    panel.finish_page.save_setup()
    wait_validation(panel)
    saved = panel.preset_store.load(preset_id)
    assert saved["id"] == preset_id == panel.active_preset_id
    assert saved["name"] == old["name"] == panel.active_preset_name
    assert saved["settings"]["info_page.publisher_input"] == "Changed publisher"
    assert saved["settings"]["shortcuts_page.desktop_shortcut"] != old["settings"]["shortcuts_page.desktop_shortcut"]
    assert len(panel.preset_store.list_presets()[0]) == 1
    assert panel._read_installer_state()["active_preset_id"] == preset_id
    assert not panel.finish_page.save_button.isEnabled()
    assert panel.load_selected_setup()
    assert panel.info_page.publisher_input.text() == "Changed publisher"


def test_new_installer_configuration_cancel_and_name_collision(panel, monkeypatch):
    from exe_builder.installer import finish_setup

    original = panel.preset_store.save("Saved", capture_settings(panel))
    monkeypatch.setattr(finish_setup, "prompt_setup_name", lambda *_: ("Saved", False))
    panel.finish_page.save_setup()
    wait_validation(panel)
    assert panel.active_preset_id is None
    assert panel.preset_store.load(original["id"]) == original
    monkeypatch.setattr(finish_setup, "prompt_setup_name", lambda *_: ("  sAvEd  ", True))
    monkeypatch.setattr(finish_setup.QMessageBox, "exec", lambda *_: pytest.fail("Unexpected confirmation"))
    panel.info_page.publisher_input.setText("New publisher")
    panel.finish_page.save_setup()
    wait_validation(panel)
    assert panel.active_preset_id == original["id"]
    assert len(panel.preset_store.list_presets()[0]) == 1
    assert panel.preset_store.load(original["id"])["settings"]["info_page.publisher_input"] == "New publisher"


def test_installer_overwrite_write_failure_keeps_saved_configuration(panel, monkeypatch):
    from exe_builder.installer import setup_presets

    monkeypatch.setattr("exe_builder.installer.finish_setup.prompt_setup_name", lambda *_: ("Saved", True))
    panel.finish_page.save_setup()
    wait_validation(panel)
    preset_id = panel.active_preset_id
    original = panel.preset_store.load(preset_id)
    panel.info_page.publisher_input.setText("Unsaved change")

    def fail_replace(*_):
        raise OSError("write blocked")

    monkeypatch.setattr(setup_presets.os, "replace", fail_replace)
    panel.finish_page.save_setup()
    wait_validation(panel)
    assert panel.preset_store.load(preset_id) == original
    assert panel.active_preset_id == preset_id
    assert panel.finish_page.save_button.isEnabled()
    assert "write blocked" in panel.finish_page.save_status.text()


def test_installer_summary_rows_wrap_and_preserve_scroll(panel, tmp_path):
    from dataclasses import replace
    from exe_builder.installer.setup_config import SetupConfig

    panel.show()
    panel.pages.setCurrentIndex(9)
    finish = panel.finish_page
    config = replace(SetupConfig.from_window(panel),
                     executable="C:/" + "long-directory/" * 35 + "application.exe",
                     password="secret-never-displayed",
                     files=[("file", f"C:/extra/file-{index}.txt") for index in range(12)])
    finish.update_summary(config)
    QApplication.processEvents()
    summary = finish.summary
    assert summary.horizontalScrollBar().maximum() == 0
    assert summary.verticalScrollBar().maximum() > 0
    assert "secret-never-displayed" not in summary.toPlainText()
    assert "Set (hidden)" in summary.toPlainText()
    executable = next(value for label, value in summary.rows if label.text() == "Main executable")
    assert executable.height() > executable.fontMetrics().lineSpacing() * 2
    assert all(label.width() == 205 for label, _ in summary.rows)
    summary.verticalScrollBar().setValue(250)
    finish.update_summary(replace(config, publisher="Updated publisher"))
    QApplication.processEvents()
    assert summary.verticalScrollBar().value() == 250
    assert "Updated publisher" in summary.toPlainText()
    finish.prepare()
    QApplication.processEvents()
    assert summary.verticalScrollBar().value() == 0
    assert finish.build_button.isVisible()
    panel.grab().save(str(tmp_path / "installer-summary-rows.png"))


def test_installer_summary_path_targets_and_explorer_connection(panel, tmp_path, monkeypatch):
    from dataclasses import replace
    from PySide6.QtCore import Qt
    from exe_builder.installer.setup_config import SetupConfig
    from exe_builder.ui.clickable_path_label import ClickablePathLabel

    monkeypatch.setenv("ProgramData", str(tmp_path / "Common"))
    main = tmp_path / "Main & app.exe"
    main.write_bytes(b"MZ")
    extra = tmp_path / "Extra & file.txt"
    extra.write_text("data")
    folder = tmp_path / "Extra folder"
    folder.mkdir()
    config = replace(SetupConfig.from_window(panel), executable=str(main),
                     location=2, custom_location=str(tmp_path), folder="Installed app",
                     mode="admin", output_folder=str(tmp_path), filename="Setup",
                     files=[("file", str(extra)), ("file", str(main)), ("folder", str(folder))],
                     icon=str(extra), documents=dict.fromkeys(("license", "before", "after"), str(extra)),
                     shortcuts={**SetupConfig.from_window(panel).shortcuts, "folder": "My Menu", "no_folder": False})
    monkeypatch.setattr(SetupConfig, "from_window", lambda _: config)
    panel.finish_page.prepare()
    rows = panel.finish_page.summary.rows
    targets = {label.text(): value for label, value in rows}
    for name, path in {"Main executable": main, "File": main, "Folder": folder,
                       "Licence agreement file": extra, "Information before installation": extra,
                       "Information after installation": extra, "Installer icon": extra,
                       "Custom location": tmp_path, "Output folder": tmp_path,
                       "Installer filename": tmp_path / "Setup" / "Setup.exe",
                       "Installer EXE": tmp_path / "Setup" / "Setup.exe",
                       "Application folder": tmp_path / "Installed app",
                       "Start Menu folder": tmp_path / "Common/Microsoft/Windows/Start Menu/Programs/My Menu"}.items():
        assert isinstance(targets[name], ClickablePathLabel)
        assert targets[name].path() == str(path)
    assert len([value for label, value in rows if label.text() == "File"]) == 2
    assert not isinstance(targets["Website"], ClickablePathLabel)
    QTest.mouseClick(targets["Main executable"], Qt.LeftButton)
    panel.host.ui_handlers.open_summary_path_in_explorer.assert_called_once_with(str(main))
