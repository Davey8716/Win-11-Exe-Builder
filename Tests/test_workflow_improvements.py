import ctypes
from datetime import datetime
import json
from pathlib import Path
import sys

import pytest
from PySide6.QtWidgets import QApplication

from exe_builder.build.build_settings import normalize_setup
from exe_builder.controllers.workflow_controller import BuildArtifact
from exe_builder.installer.setup_config import SetupConfig
from exe_builder.installer.setup_presets import capture_settings


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from exe_builder.controllers.activation_controller import ActivationController
    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    from exe_builder.main import EXEBuilderApp
    application = QApplication.instance() or QApplication([])
    widget = EXEBuilderApp()
    yield widget
    widget.suppress_exit_dialogue_enabled = True
    widget.close()
    application.processEvents()


@pytest.mark.parametrize("mode", ["installer", "combined"])
@pytest.mark.parametrize("preference", [False, True])
def test_installer_pages_offer_desktop_shortcut_only_for_installer_and_remember_preferences(
        window, monkeypatch, tmp_path, mode, preference):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QDialog
    from exe_builder.ui.styles import build_disabled_checkbox_without_checkmark

    window.set_build_mode("python")
    window.create_desktop_shortcut_after_build.setChecked(preference)
    window.pin_built_exe_after_build.setChecked(preference)
    window.set_build_mode(mode)
    options = (window.create_desktop_shortcut_after_build, window.pin_built_exe_after_build)

    def assert_options():
        desktop_available = mode == "installer" and not window.building
        assert window.create_desktop_shortcut_after_build.isEnabled() is desktop_available
        assert window.create_desktop_shortcut_after_build.isChecked() is (preference and desktop_available)
        assert window.pin_built_exe_after_build.isEnabled() is False
        assert not window.pin_built_exe_after_build.isChecked()
        assert window.pin_built_exe_after_build.styleSheet() == build_disabled_checkbox_without_checkmark()
        if mode == "combined":
            assert window.create_desktop_shortcut_after_build.styleSheet() == build_disabled_checkbox_without_checkmark()
        assert window.create_desktop_shortcut_after_build_enabled == preference
        assert window.pin_built_exe_after_build_enabled == preference

    assert_options()
    monkeypatch.setattr(window, "build_cancellation",
                        SimpleNamespace(cancel_build=lambda: None), raising=False)
    for building in (True, False):
        window.building = building
        window.validation_controller.update_ui_state()
        window.dotnet_publish_controller.refresh_ui()
        assert_options()

    def inspect_menu(dialog):
        assert dialog is window.build_options_dialog
        assert_options()
        return 0

    monkeypatch.setattr(QDialog, "exec", inspect_menu)
    window._show_build_options()
    window.state_ctrl.save_all_state()
    reopened = type(window)()
    try:
        assert reopened.build_mode == mode
        assert reopened.create_desktop_shortcut_after_build.isChecked() is (preference and mode == "installer")
        assert not reopened.pin_built_exe_after_build.isChecked()
        assert reopened.create_desktop_shortcut_after_build_enabled == preference
        assert reopened.pin_built_exe_after_build_enabled == preference
    finally:
        reopened.suppress_exit_dialogue_enabled = True
        reopened.close()
    for exe_mode in ("python", "dotnet"):
        window.set_build_mode(exe_mode)
        assert all(option.isChecked() == preference for option in options)
        assert window.create_desktop_shortcut_after_build.isEnabled() is (exe_mode == "python" or exe_mode == "dotnet")
        assert window.pin_built_exe_after_build.isEnabled()


def test_installer_success_uses_shared_post_build_flow(window, monkeypatch):
    window.set_build_mode("installer")
    finish = window.installer_panel.finish_page
    finish.busy_changed.disconnect(window.installer_panel.on_build_busy)
    finish.outcome = "success"
    finish._cancelling = False
    events = []
    monkeypatch.setattr(finish, "update_actions", lambda: None)
    monkeypatch.setattr(window, "_apply_build_mode_button_state", lambda mode: None)
    monkeypatch.setattr(window.build_controller, "_run_success_post_build_action",
                        lambda: events.append("shared post-build flow"))
    monkeypatch.setattr(window, "close_app", lambda: events.append("close"))
    monkeypatch.setattr(window, "showMinimized", lambda: events.append("minimize"))

    finish.on_stopped()

    assert events == ["shared post-build flow"]


@pytest.mark.parametrize("mode", ["python", "dotnet"])
def test_close_and_minimize_can_be_selected_directly(window, mode):
    window.set_build_mode(mode)
    window.close_after_build.setChecked(True)
    window.dotnet_publish_controller.refresh_ui()
    assert window.minimize_after_build.isEnabled()
    window.minimize_after_build.click()
    assert window.minimize_after_build.isChecked()
    assert window.minimize_after_build_enabled
    assert not window.close_after_build.isChecked()
    assert not window.close_after_build_enabled
    assert window.close_after_build.isEnabled()
    window.close_after_build.click()
    assert window.close_after_build.isChecked()
    assert window.close_after_build_enabled
    assert not window.minimize_after_build.isChecked()
    assert not window.minimize_after_build_enabled
    window.building = True
    try:
        window._sync_build_option_availability()
        assert not window.close_after_build.isEnabled()
        assert not window.minimize_after_build.isEnabled()
    finally:
        window.building = False


def test_dotnet_desktop_output_keeps_taskbar_pin_available(window):
    import os

    window.set_build_mode("dotnet")
    window.dotnet_output_input.set_display_path(
        os.path.join(os.path.expanduser("~"), "Desktop"))
    window.pin_built_exe_after_build.setChecked(True)
    for refresh in (window.validation_controller.update_ui_state,
                    window.dotnet_publish_controller.refresh_ui,
                    window._sync_build_option_availability):
        refresh()
        assert window.pin_built_exe_after_build.isChecked()
        assert window.pin_built_exe_after_build.isEnabled()
        assert window.pin_built_exe_after_build.styleSheet() == ""
        assert window.minimize_after_build.isEnabled()


def test_custom_names_survive_output_changes_state_and_setup_restore(window, tmp_path):
    output = tmp_path / "Shared builds"
    output.mkdir()
    window.output_path_input.set_display_path(str(output))
    window.python_automatic_name.setChecked(False)
    window.exe_name_input.setText("MyApp")
    window.workflow_controller.console_combo.setCurrentIndex(1)
    another = tmp_path / "Another output"
    another.mkdir()
    window.output_path_input.set_display_path(str(another))
    assert window.exe_name_input.text() == "MyApp"
    assert not window.exe_name_input.isReadOnly()
    window.state_ctrl.save_python_state()
    data = json.loads(Path(window.state_ctrl.python_state_file_path()).read_text())
    assert (data["last_exe_name"], data["name_mode"], data["console_mode"]) == ("MyApp", "custom", "console")
    window.exe_name_input.blockSignals(True)
    window.exe_name_input.setText("Other")
    window.exe_name_input.blockSignals(False)
    window.state_ctrl.load_state()
    window.workflow_controller.restore_controls()
    assert window.exe_name_input.text() == "MyApp"
    assert window.console_mode == "console"
    window.python_automatic_name.setChecked(True)
    assert window.exe_name_input.text() == "Another output"


def test_csharp_options_combine_and_all_off_means_framework_dependent(window):
    window.dotnet_single_file.setChecked(True)
    assert window.dotnet_self_contained.isChecked()
    assert window.dotnet_single_file.isChecked()
    window.dotnet_trim.setChecked(True)
    window.dotnet_self_contained.setChecked(False)
    assert not window.dotnet_trim.isChecked()
    assert window.dotnet_single_file.isChecked()
    window.dotnet_single_file.setChecked(False)
    assert not any(c.isChecked() for c in (window.dotnet_self_contained, window.dotnet_single_file, window.dotnet_trim))
    window.dotnet_trim.setChecked(True)
    assert window.dotnet_self_contained.isChecked()
    window.dotnet_single_file.setChecked(True)
    window.state_ctrl.save_csharp_state()
    data = json.loads(Path(window.state_ctrl.csharp_state_file_path()).read_text())
    assert all(data[key] for key in ("self_contained", "single_file", "trim"))


def test_legacy_settings_get_compatible_defaults():
    assert normalize_setup({"output": "C:/Builds/App", "name": "Old"}, "python") == {
        "output": "C:/Builds/App", "name": "App", "name_mode": "folder", "console_mode": "windowed"}
    assert normalize_setup({"trim": True, "self_contained": False}, "dotnet")["self_contained"]


def artifact(tmp_path, name="App"):
    directory = tmp_path / name
    directory.mkdir()
    exe = directory / (name + ".exe")
    exe.write_bytes(b"MZfixture")
    (directory / "App.runtimeconfig.json").write_text("{}")
    internal = directory / "_internal"
    internal.mkdir()
    (internal / "dependency.dll").write_bytes(b"dependency")
    return BuildArtifact("python", "source.py", "Readable name", str(exe), str(directory), "", datetime.now())


def test_installer_handoff_preserves_root_layout_and_reuses_metadata(window, tmp_path):
    built = artifact(tmp_path)
    panel = window.installer_panel
    panel.info_page.name_input.setText("Existing product")
    panel.info_page.version_input.setText("2.0")
    panel.compiler_page.encrypt_files.setChecked(True)
    panel.compiler_page.password_input.setText("secret")
    panel.compiler_page.icon_input.setText("obsolete.ico")
    window.workflow_controller.apply_artifact(built, "reuse")
    config = SetupConfig.from_window(panel)
    assert config.name == "Existing product"
    assert config.version == "2.0"
    assert config.password == "secret"
    assert config.icon == ""
    destinations = {destination for _, destination in config.collect_files()}
    assert destinations == {"App.exe", "App.runtimeconfig.json", "_internal/dependency.dll"}
    assert window.build_mode == "installer"
    assert panel.pages.currentIndex() == 1


def test_new_handoff_clears_old_metadata_and_does_not_save_preset(window, tmp_path):
    built = artifact(tmp_path)
    panel = window.installer_panel
    panel.info_page.version_input.setText("9.0")
    panel.compiler_page.encrypt_files.setChecked(True)
    panel.compiler_page.password_input.setText("secret")
    window.workflow_controller.apply_artifact(built, "new")
    assert panel.info_page.name_input.text() == "Readable name"
    assert panel.info_page.version_input.text() == ""
    assert panel.compiler_page.password_input.text() == ""
    assert panel.active_preset_id is None
    assert panel.preset_store.list_presets()[0] == []


def test_missing_handoff_does_not_mutate_installer(window, tmp_path):
    built = artifact(tmp_path)
    Path(built.executable).unlink()
    window.installer_panel.info_page.name_input.setText("Keep")
    with pytest.raises(ValueError, match="no longer exists"):
        window.workflow_controller.apply_artifact(built, "new")
    assert window.installer_panel.info_page.name_input.text() == "Keep"


def test_installer_python_source_uses_saved_list_without_changing_python_draft(window, tmp_path):
    built = artifact(tmp_path)
    script = tmp_path / "main.py"
    script.write_text("print('hello')")
    setup = dict(name="App", name_mode="custom", interpreter=sys.executable,
                 script=str(script), output=str(tmp_path), icon="",
                 datetime_format=None, append_py_version=False, console_mode="windowed")
    window.saved_build_setups = [setup]
    window._populate_saved_build_setups()
    before = window._current_build_setup()
    window.show()
    window.set_build_mode("installer")
    QApplication.processEvents()
    panel = window.installer_panel
    source = panel.python_config_source
    assert source.dropdown.count() == 3
    assert source.dropdown.itemText(2) == window.saved_build_setup_dropdown.itemText(1)
    source.dropdown.setCurrentIndex(2)
    source.dropdown.activated.emit(2)
    assert panel.files_page.executable_input.text() == built.executable
    assert window._current_build_setup() == before
    assert window.saved_build_setups == [setup]
    assert panel.pages.currentIndex() == 1
    QApplication.processEvents()
    assert panel.pages.currentWidget().horizontalScrollBar().maximum() == 0
    assert panel.grab().save(str(tmp_path / "python-config-autofill.png"))


def test_installer_interpreter_is_independent_and_not_in_presets(window):
    window.set_build_mode("installer")
    panel = window.installer_panel
    window.python_interpreter_path = "C:/Different/python.exe"
    panel.compiler_page.python_input.setText(sys.executable)
    config = SetupConfig.from_window(panel)
    assert config.build_python == sys.executable
    assert window.python_interpreter_path == "C:/Different/python.exe"
    assert "build_python" not in config.manifest()
    saved = json.loads(panel._interpreter_state_path.read_text())
    assert saved["python_interpreter_path"] == sys.executable


def test_cancelled_combined_action_keeps_existing_artifacts_and_does_not_handoff(window, tmp_path, monkeypatch):
    built = artifact(tmp_path)
    workflow = window.workflow_controller
    workflow.artifacts["python"] = [built]
    workflow.pending = ("python", "reuse")
    transferred = []
    monkeypatch.setattr(workflow, "handoff", lambda *args, **kwargs: transferred.append(args))
    assert workflow.finished("python", False)
    assert workflow.pending is None
    assert not transferred
    assert workflow.artifacts["python"] == [built]


@pytest.mark.parametrize("mode", ["python", "dotnet"])
def test_custom_saved_setups_and_v2_backups_round_trip(window, tmp_path, monkeypatch, mode):
    from PySide6.QtWidgets import QFileDialog
    output = tmp_path / "Shared output"
    output.mkdir()
    source = tmp_path / ("main.py" if mode == "python" else "App.csproj")
    source.write_text("print('test')" if mode == "python" else '<Project Sdk="Microsoft.NET.Sdk"/>')
    if mode == "python":
        window.python_entry_input.set_display_path(sys.executable)
        window.script_path_input.set_display_path(str(source))
        window.output_path_input.set_display_path(str(output))
        window.python_automatic_name.setChecked(False)
        window.exe_name_input.setText("CustomApp")
        window.workflow_controller.console_combo.setCurrentIndex(1)
        window._save_current_build_setup()
        setups = window.saved_build_setups
        field = window.exe_name_input
        dropdown = window.saved_build_setup_dropdown
    else:
        window.dotnet_project_input.set_display_path(str(source))
        window.dotnet_output_input.set_display_path(str(output))
        window.dotnet_automatic_name.setChecked(False)
        window.dotnet_name_input.setText("CustomApp")
        window.dotnet_single_file.setChecked(True)
        window.dotnet_trim.setChecked(True)
        window._save_current_dotnet_build_setup()
        setups = window.saved_dotnet_build_setups
        field = window.dotnet_name_input
        dropdown = window.saved_dotnet_build_setup_dropdown
    assert len(setups) == 1
    assert setups[0]["name_mode"] == "custom"
    field.setText("Changed")
    if mode == "python":
        dropdown.activated.emit(1)
    else:
        dropdown.setCurrentIndex(1)
    assert field.text() == "CustomApp"
    backup = tmp_path / "backup.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(backup), ""))
    window._export_saved_build_setups(mode)
    payload = json.loads(backup.read_text())
    assert payload["version"] == 2
    assert payload["saved_setups"][0]["name"] == "CustomApp"
    window._replace_saved_setup_collection(mode, [])
    window._import_saved_build_setups(mode, str(backup))
    assert window._saved_setup_collection(mode) == setups
    if mode == "python":
        assert window.console_mode == "console"
    else:
        assert all(setups[0][key] for key in ("self_contained", "single_file", "trim"))


def test_python_saved_setup_edits_update_selected_entry(window, tmp_path):
    source = tmp_path / "main.py"
    source.write_text("print('test')")
    output = tmp_path / "Builds"
    output.mkdir()
    window.python_entry_input.set_display_path(sys.executable)
    window.script_path_input.set_display_path(str(source))
    window.output_path_input.set_display_path(str(output))
    window._save_current_build_setup()
    original = dict(window.saved_build_setups[0])
    dropdown = window.saved_build_setup_dropdown
    sidebar = window.python_sidebar_setup_dropdown

    window.python_automatic_name.setChecked(False)
    assert dropdown.currentIndex() == sidebar.currentIndex() == 1
    assert window.save_build_setup_btn.isEnabled()
    assert window.saved_build_setups[0] == original
    window.python_automatic_name.setChecked(True)
    assert not window.save_build_setup_btn.isEnabled()
    window.python_automatic_name.setChecked(False)
    window.exe_name_input.setText("CustomApp")
    window._save_current_build_setup()
    assert len(window.saved_build_setups) == 1
    assert window.saved_build_setups[0]["name"] == "CustomApp"
    assert window.saved_build_setups[0]["name_mode"] == "custom"
    assert dropdown.currentIndex() == sidebar.currentIndex() == 1
    assert not window.save_build_setup_btn.isEnabled()

    window.exe_name_input.setText("invalid/name")
    assert dropdown.currentIndex() == sidebar.currentIndex() == 1
    assert not window.save_build_setup_btn.isEnabled()
    window._save_current_build_setup()
    assert window.saved_build_setups[0]["name"] == "CustomApp"
    dropdown.activated.emit(1)
    assert window.exe_name_input.text() == "CustomApp"
    window.state_ctrl.load_state()
    window.workflow_controller.restore_controls()
    assert dropdown.currentIndex() == sidebar.currentIndex() == 1
    assert window.exe_name_input.text() == "CustomApp"
    assert not window.python_automatic_name.isChecked()

    # Removing a different entry must preserve the active entry's identity.
    window.saved_build_setups.insert(0, original)
    window._populate_saved_build_setups()
    assert dropdown.currentIndex() == sidebar.currentIndex() == 2
    del window.saved_build_setups[0]
    window._populate_saved_build_setups()
    assert dropdown.currentIndex() == sidebar.currentIndex() == 1
    window._confirm_delete_saved_build_setup = lambda _name: True
    window._delete_selected_build_setup()
    assert dropdown.currentIndex() == sidebar.currentIndex() == 0
    assert window.save_build_setup_btn.isEnabled()

    window._save_current_build_setup()
    window.exe_name_input.setText("Unsaved")
    window.state_ctrl.load_state()
    assert dropdown.currentIndex() == sidebar.currentIndex() == 0
    assert window.exe_name_input.text() == "Unsaved"
    dropdown.activated.emit(1)
    window._new_python_build_setup()
    assert dropdown.currentIndex() == sidebar.currentIndex() == 0
    assert window._active_python_build_setup is None


def test_installer_seeds_on_first_use_and_restores_its_own_interpreter(window):
    assert not window.installer_panel._interpreter_initialized
    window.python_interpreter_path = sys.executable
    window.set_build_mode("installer")
    assert window.installer_panel.compiler_page.python_input.text() == sys.executable
    chosen = "C:/Independent/python.exe"
    window.installer_panel.compiler_page.python_input.setText(chosen)
    reopened = type(window)()
    try:
        assert reopened.installer_panel.compiler_page.python_input.text() == chosen
        assert reopened.installer_panel._interpreter_initialized
    finally:
        reopened.suppress_exit_dialogue_enabled = True
        reopened.close()


@pytest.mark.parametrize("mode", ["installer", "python"])
def test_restart_reloads_saved_installer_setup_without_unsaved_edits(window, mode):
    panel = window.installer_panel
    window.set_build_mode("installer")
    panel.info_page.name_input.setText("Saved application")
    panel.compiler_page.encrypt_files.setChecked(True)
    panel.compiler_page.password_input.setText("private-password")
    saved = panel.preset_store.save("Remember me", capture_settings(panel))
    panel.refresh_presets(saved["id"])
    assert panel.load_selected_setup()
    panel.info_page.name_input.setText("Unsaved change")
    panel.compiler_page.python_input.setText("C:/Independent/python.exe")
    window.set_build_mode(mode)
    # Construct another app before closing the first: selection must already be on disk.
    reopened = type(window)()
    try:
        restored = reopened.installer_panel
        assert reopened.build_mode == mode
        assert restored.active_preset_id == saved["id"]
        assert restored.active_preset_name == saved["name"]
        assert restored.preset_dropdown.currentData() == restored.build_preset_dropdown.currentData() == saved["id"]
        assert restored.info_page.name_input.text() == "Saved application"
        assert restored.compiler_page.python_input.text() == "C:/Independent/python.exe"
        assert restored.compiler_page.password_input.text() == ""
        assert restored.compiler_page.needs_password()
    finally:
        reopened.suppress_exit_dialogue_enabled = True
        reopened.close()


@pytest.mark.parametrize("problem", ["missing", "corrupt_setup", "corrupt_state", "invalid_state_type", "invalid_id"])
def test_restart_tolerates_unavailable_installer_setup_and_bad_state(window, problem):
    panel = window.installer_panel
    saved = panel.preset_store.save("Remember me", capture_settings(panel))
    panel.refresh_presets(saved["id"])
    assert panel.load_selected_setup()
    if problem == "missing":
        panel.preset_store.delete(saved["id"])
    elif problem == "corrupt_setup":
        for path in panel.preset_store.root.glob("*.json"):
            path.write_text("invalid JSON")
    elif problem == "invalid_id":
        panel._update_installer_state(active_preset_id=["invalid"])
    else:
        panel._installer_state_path().write_text("invalid JSON" if problem == "corrupt_state" else "[]")
    reopened = type(window)()
    try:
        restored = reopened.installer_panel
        assert restored.active_preset_id is None
        assert restored.preset_dropdown.currentData() is None
        assert restored.build_preset_dropdown.currentData() is None
        assert restored.info_page.name_input.text() == ""
        assert restored._read_installer_state().get("active_preset_id") is None
        if problem in ("missing", "corrupt_setup", "invalid_id"):
            assert "previously open saved configuration" in restored.preset_warning.text()
    finally:
        reopened.suppress_exit_dialogue_enabled = True
        reopened.close()


def test_new_installer_handoff_clears_remembered_setup(window, tmp_path):
    panel = window.installer_panel
    saved = panel.preset_store.save("Remember me", capture_settings(panel))
    panel.refresh_presets(saved["id"])
    assert panel.load_selected_setup()
    window.workflow_controller.apply_artifact(artifact(tmp_path), "new")
    assert panel.active_preset_id is None
    assert panel._read_installer_state()["active_preset_id"] is None


def test_combined_action_cancel_does_not_compile(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window.workflow_controller, "choose_action", lambda: None)
    monkeypatch.setattr(window.build_controller, "build_exe", lambda: calls.append(True))
    window.workflow_controller.start_combined("python")
    assert not calls
    assert window.workflow_controller.pending is None


def test_portable_setup_validation_rejects_bad_new_fields_without_crashing(window):
    assert not window._portable_saved_setup_is_valid("python", {"output": 123})
    assert not window._portable_saved_setup_is_valid("python", {"console_mode": "invalid"})
