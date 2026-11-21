"""Saved Python build configurations can be restored without starting a build."""

import ctypes
import json
import sys

import pytest
from exe_builder.build.build_settings import normalize_setup


@pytest.mark.skipif(sys.platform != "win32", reason="The app uses Windows APIs")
@pytest.mark.parametrize("with_icon", [False, True])
def test_save_restore_restart_and_delete_build_setup(monkeypatch, tmp_path, with_icon):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from exe_builder.controllers.activation_controller import ActivationController

    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    from exe_builder.main import EXEBuilderApp

    interpreter = tmp_path / "python.exe"
    script = tmp_path / "main.py"
    icon = tmp_path / "icon.ico"
    output = tmp_path / "Local Exes" / "Audio Book"
    for path in (interpreter, script, icon):
        path.write_text("test", encoding="utf-8")
    output.mkdir(parents=True)

    app = QApplication.instance() or QApplication([])
    window = EXEBuilderApp()
    try:
        window.show()
        app.processEvents()
        assert not hasattr(window, "build_summary_clear_btn")
        build_page = window.python_section_stack.widget(5)
        saved_setups_section = window.save_build_setup_btn.parentWidget()
        assert saved_setups_section.parentWidget() is build_page
        assert window.saved_build_setup_dropdown.parentWidget() is saved_setups_section
        assert window.saved_build_setup_dropdown.width() == 284
        assert window.saved_build_setup_dropdown.height() == 28
        assert window.saved_build_setup_dropdown.model().item(0).isEnabled()
        assert window.saved_build_setup_dropdown.itemText(0) == "New configuration"
        assert window.saved_build_setup_dropdown.isEnabled()
        sidebar = window.python_sidebar_setup_dropdown
        assert sidebar.parentWidget() is window.python_navigation_sidebar
        sidebar_layout = window.python_navigation_sidebar.layout()
        assert sidebar_layout.indexOf(sidebar) + 1 == sidebar_layout.indexOf(window.python_section_nav)
        assert sidebar.width() <= window.python_navigation_sidebar.width() - 20
        assert sidebar.geometry().bottom() < window.python_section_nav.geometry().top()
        assert sidebar.model() is window.saved_build_setup_dropdown.model()
        assert sidebar.isEnabled()
        assert window.delete_build_setup_btn.parentWidget() is saved_setups_section
        assert window.saved_setups_label.parentWidget() is saved_setups_section
        assert window.saved_setups_label.font().bold()
        assert window.saved_setups_label.font().pointSize() == 12
        assert window.saved_setups_label.alignment() == Qt.AlignCenter
        assert saved_setups_section.layout().spacing() == 16
        controls = saved_setups_section.layout().itemAt(1).layout()
        assert controls.itemAt(0).widget() is window.save_build_setup_btn
        assert controls.itemAt(1).widget() is window.saved_build_setup_dropdown
        assert controls.itemAt(2).widget() is window.delete_build_setup_btn
        build_layout = build_page.layout()
        assert build_layout.spacing() == 6
        assert build_layout.indexOf(window.build_summary_frame) < build_layout.indexOf(
            window.build_title.parentWidget()
        )
        assert build_layout.indexOf(window.build_btn.parentWidget()) < build_layout.indexOf(
            saved_setups_section
        )
        assert saved_setups_section.width() == window.build_summary_frame.width()
        assert window.build_summary_frame.width() == 585
        assert window.python_saved_setups_backup_section.parentWidget() is build_page
        assert window.python_saved_setups_backup_section.layout().spacing() == 16
        assert build_layout.indexOf(saved_setups_section) < build_layout.indexOf(
            window.python_saved_setups_backup_section
        )
        assert build_layout.indexOf(window.build_btn.parentWidget()) < build_layout.indexOf(
            window.python_saved_setups_backup_section
        )
        assert window.save_build_setup_btn.font().bold()
        assert window.save_build_setup_btn.font().pointSize() == 12
        assert window.saved_build_setup_dropdown.font().pointSize() == 12
        assert window.save_build_setup_btn.width() == 175
        assert window.save_build_setup_btn.height() == 28
        assert window.delete_build_setup_btn.font().bold()
        assert window.delete_build_setup_btn.font().pointSize() == 12
        assert window.delete_build_setup_menu.font().pointSize() == 12
        assert window.delete_build_setup_btn.text() == "Delete"
        assert window.delete_build_setup_btn.width() == 110
        assert window.delete_build_setup_btn.height() == 28
        assert window.delete_selected_build_setup_action.text() == "Delete selected configuration"
        assert window.delete_all_build_setups_action.text() == "Delete all configurations"
        assert not window.save_build_setup_btn.isEnabled()
        assert not window.delete_build_setup_btn.isEnabled()
        assert not window.delete_selected_build_setup_action.isEnabled()
        assert not window.delete_all_build_setups_action.isEnabled()
        window.python_interpreter_path = window.python_path = str(interpreter)
        window.script_path = window.entry_script = str(script)
        window.project_root = str(tmp_path)
        window.icon_path = str(icon) if with_icon else ""
        window.output_path = str(output)
        window.exe_name = "main"
        window.python_entry_input.set_display_path(str(interpreter))
        window.script_path_input.set_display_path(str(script))
        window.icon_path_input.set_display_path(window.icon_path)
        window.output_path_input.set_display_path(str(output))
        assert window.exe_name_input.text() == "Audio Book"
        assert window.exe_name_input.isReadOnly()
        window.appened_py_version.setChecked(True)
        window._update_python_navigation()
        assert window.save_build_setup_btn.isEnabled()

        window.save_build_setup_btn.click()
        assert not window.save_build_setup_btn.isEnabled()
        assert window.saved_build_setup_dropdown.currentIndex() == 1
        assert sidebar.currentIndex() == 1
        assert str(script) in sidebar.toolTip()
        assert window.delete_build_setup_btn.isEnabled()
        alternate_icon = tmp_path / "alternate.ico"
        alternate_icon.write_text("test", encoding="utf-8")
        window.icon_path_input.set_display_path(str(alternate_icon))
        assert window.save_build_setup_btn.isEnabled()
        window.icon_path_input.set_display_path(window.icon_path)
        assert not window.save_build_setup_btn.isEnabled()
        alternate_output = tmp_path / "Local Exes" / "Alternate Audio Book"
        alternate_output.mkdir()
        window.output_path_input.set_display_path(str(alternate_output))
        assert window.save_build_setup_btn.isEnabled()
        window.output_path_input.set_display_path(str(output))
        assert not window.save_build_setup_btn.isEnabled()
        window.save_build_setup_btn.click()
        assert len(window.saved_build_setups) == 1
        assert window.saved_build_setup_dropdown.count() == 2
        assert window.saved_build_setup_dropdown.itemText(1) == "Local Exes / Audio Book / Audio Book"
        saved_file = tmp_path / "EXEBuilder" / "python_exe_builder_state.json"
        assert len(json.loads(saved_file.read_text())["saved_build_setups"]) == 1

        window.output_path_input.set_display_path(str(alternate_output))
        assert window.saved_build_setup_dropdown.count() == 2
        assert window.saved_build_setup_dropdown.currentIndex() == sidebar.currentIndex() == 1
        assert window.save_build_setup_btn.isEnabled()
        window._load_selected_build_setup(1)
        assert window.python_entry_input.text() == str(interpreter)
        assert window.script_path_input.text() == str(script)
        assert window.icon_path_input.text() == (str(icon) if with_icon else "")
        assert window.output_path_input.text() == str(output)
        assert window.exe_name_input.text() == "Audio Book"
        assert window.appened_py_version.isChecked()
        assert window.python_section_nav.currentRow() == 5
        assert not window.building
        assert window.build_btn.text() == "Build EXE"
        assert not window.save_build_setup_btn.isEnabled()
        assert window.delete_build_setup_btn.isEnabled()
        assert window.delete_selected_build_setup_action.isEnabled()
        assert window.delete_all_build_setups_action.isEnabled()
        saved_setups = list(window.saved_build_setups)
        recents = {key: list(window.state_data.get(key, [])) for key in
                   ("recent_scripts", "recent_icons", "recent_interpreters")}
        profiles = window.environment_sync_controller.serialize_profiles()
        for busy_attribute, owner in (("building", window),
                                      ("is_running", window.environment_sync_controller)):
            setattr(owner, busy_attribute, True)
            window._new_python_build_setup()
            assert window.script_path_input.text() == str(script)
            assert not window.saved_build_setup_dropdown.isEnabled()
            assert not sidebar.isEnabled()
            setattr(owner, busy_attribute, False)
        window._update_saved_build_setup_controls()
        # Programmatic selection must not reset the current draft.
        window.saved_build_setup_dropdown.setCurrentIndex(0)
        assert window.script_path_input.text() == str(script)
        window.saved_build_setup_dropdown.activated.emit(0)
        assert window.python_section_nav.currentRow() == 0
        assert sidebar.currentIndex() == 0
        # The sidebar remains accessible when Build is locked after a reset.
        sidebar.setCurrentIndex(1)
        sidebar.activated.emit(1)
        assert window.python_section_nav.currentRow() == 5
        assert window.script_path_input.text() == str(script)
        assert window.saved_build_setup_dropdown.currentIndex() == sidebar.currentIndex() == 1
        sidebar.setCurrentIndex(0)
        sidebar.activated.emit(0)
        assert window.python_section_nav.currentRow() == 0
        assert window._completed_python_steps == set()
        for field in (window.python_entry_input, window.script_path_input,
                      window.icon_path_input, window.output_path_input, window.exe_name_input):
            assert field.text() == ""
        assert not window.appened_py_version.isChecked()
        assert window.datetime_format is None
        assert window.name_mode == "folder"
        assert window.console_mode == "windowed"
        assert not window.build_btn.isEnabled()
        assert not window.delete_selected_build_setup_action.isEnabled()
        assert window.saved_build_setups == saved_setups
        assert window.environment_sync_controller.serialize_profiles() == profiles
        assert all(window.state_data.get(key, []) == value for key, value in recents.items())
        assert all(not window.python_section_nav.item(i).flags() & Qt.ItemIsEnabled
                   for i in range(1, 6))
        # Activation still works when New configuration is already selected.
        window.script_path_input.set_display_path(str(script))
        window.saved_build_setup_dropdown.activated.emit(0)
        assert window.script_path_input.text() == ""
        script.unlink()
        sidebar.setCurrentIndex(1)
        sidebar.activated.emit(1)
        assert "missing file" in window.status_label.toPlainText()
        assert window.script_path_input.text() == ""
        assert window.python_section_nav.currentRow() == 0
        assert sidebar.currentIndex() == window.saved_build_setup_dropdown.currentIndex() == 0
        script.write_text("test", encoding="utf-8")
    finally:
        window._is_closing = True
        window.close()

    saved_data = json.loads(saved_file.read_text())
    saved_data["last_exe_name"] = "old-script-name"
    saved_data["saved_build_setups"][0]["name"] = "old-script-name"
    saved_file.write_text(json.dumps(saved_data))

    reopened = EXEBuilderApp()
    try:
        assert reopened.python_section_nav.currentRow() == 0
        assert reopened.script_path_input.text() == ""
        reopened.saved_build_setup_dropdown.setCurrentIndex(1)
        assert reopened.exe_name_input.text() == "Audio Book"
        assert reopened.saved_build_setup_dropdown.count() == 2
        reopened.output_path_input.set_display_path(str(alternate_output))
        reopened._load_selected_build_setup(1)
        assert reopened.script_path_input.text() == str(script)
        assert reopened.exe_name_input.text() == "Audio Book"
        assert reopened.delete_build_setup_btn.isEnabled()
        confirmations = []
        reopened._confirm_delete_saved_build_setup = lambda name: confirmations.append(name) or False
        reopened._delete_selected_build_setup()
        assert confirmations == ["Local Exes / Audio Book / Audio Book"]
        assert reopened.saved_build_setup_dropdown.count() == 2
        reopened._confirm_delete_saved_build_setup = lambda _name: True
        reopened._delete_selected_build_setup()
        assert reopened.saved_build_setup_dropdown.count() == 1
        assert reopened.python_sidebar_setup_dropdown.count() == 1
        assert reopened.python_sidebar_setup_dropdown.currentIndex() == 0
        assert reopened.python_sidebar_setup_dropdown.isEnabled()
        assert not reopened.delete_build_setup_btn.isEnabled()
        assert reopened.save_build_setup_btn.isEnabled()
        assert json.loads(saved_file.read_text())["saved_build_setups"] == []
        reopened.saved_build_setups = [reopened._current_build_setup()]
        reopened._populate_saved_build_setups()
        reopened._confirm_delete_all_saved_build_setups = lambda: True
        reopened._delete_all_saved_build_setups()
        assert reopened.saved_build_setups == []
        assert not reopened.delete_build_setup_btn.isEnabled()
        assert all(path.exists() for path in (interpreter, script, icon, output))
    finally:
        reopened._is_closing = True
        reopened.close()


@pytest.mark.skipif(sys.platform != "win32", reason="The app uses Windows APIs")
def test_save_restore_restart_and_delete_dotnet_build_setup(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from exe_builder.controllers.activation_controller import ActivationController

    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    from exe_builder.main import EXEBuilderApp

    project = tmp_path / "Reader.csproj"
    icon = tmp_path / "reader.ico"
    output = tmp_path / "Local Exes" / "Reader"
    project.write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup /></Project>',
        encoding="utf-8",
    )
    icon.write_text("test", encoding="utf-8")
    output.mkdir(parents=True)

    app = QApplication.instance() or QApplication([])
    window = EXEBuilderApp()
    try:
        window.show()
        app.processEvents()
        build_page = window.dotnet_section_stack.widget(3)
        saved_setups_section = window.dotnet_save_build_setup_btn.parentWidget()
        assert window.dotnet_build_summary_title_frame.parentWidget() is build_page
        assert window.dotnet_build_summary_frame.parentWidget() is build_page
        assert saved_setups_section is window.dotnet_saved_setups_section
        assert saved_setups_section.parentWidget() is build_page
        assert window.saved_dotnet_build_setup_dropdown.parentWidget() is saved_setups_section
        assert window.saved_dotnet_build_setup_dropdown.width() == 274
        assert window.saved_dotnet_build_setup_dropdown.height() == 28
        assert not window.saved_dotnet_build_setup_dropdown.model().item(0).isEnabled()
        assert window.dotnet_delete_build_setup_btn.parentWidget() is saved_setups_section
        assert window.dotnet_delete_build_setup_btn.text() == "Delete"
        assert window.dotnet_delete_selected_build_setup_action.text() == "Delete selected configuration"
        assert window.dotnet_delete_all_build_setups_action.text() == "Delete all configurations"
        assert window.dotnet_saved_setups_label.font().bold()
        assert window.dotnet_saved_setups_label.font().pointSize() == 12
        assert window.dotnet_saved_setups_label.alignment() == Qt.AlignCenter
        assert window.dotnet_save_build_setup_btn.font().pointSize() == 12
        assert window.saved_dotnet_build_setup_dropdown.font().pointSize() == 12
        assert window.dotnet_delete_build_setup_btn.font().pointSize() == 12
        assert window.dotnet_delete_build_setup_menu.font().pointSize() == 12
        assert saved_setups_section.layout().spacing() == 16
        controls = saved_setups_section.layout().itemAt(1).layout()
        assert controls.itemAt(0).widget() is window.dotnet_save_build_setup_btn
        assert controls.itemAt(1).widget() is window.saved_dotnet_build_setup_dropdown
        assert controls.itemAt(2).widget() is window.dotnet_delete_build_setup_btn
        build_layout = build_page.layout()
        assert build_layout.spacing() == 6
        assert build_layout.indexOf(window.dotnet_build_summary_frame) < build_layout.indexOf(
            window.dotnet_build_title_frame
        )
        assert build_layout.indexOf(window.dotnet_build_controls) < build_layout.indexOf(
            saved_setups_section
        )
        assert window.dotnet_build_summary_frame.width() == 575
        assert saved_setups_section.width() == window.dotnet_build_summary_frame.width()
        assert window.dotnet_saved_setups_backup_section.parentWidget() is build_page
        assert window.dotnet_saved_setups_backup_section.layout().spacing() == 16
        assert build_layout.indexOf(saved_setups_section) < build_layout.indexOf(
            window.dotnet_saved_setups_backup_section
        )
        assert build_layout.indexOf(window.dotnet_build_controls) < build_layout.indexOf(
            window.dotnet_saved_setups_backup_section
        )
        assert not window.dotnet_save_build_setup_btn.isEnabled()
        assert not window.dotnet_delete_build_setup_btn.isEnabled()
        assert not window.dotnet_delete_selected_build_setup_action.isEnabled()
        assert not window.dotnet_delete_all_build_setups_action.isEnabled()

        window.dotnet_project_input.set_display_path(str(project))
        window.dotnet_output_input.set_display_path(str(output))
        window.dotnet_icon_input.set_display_path(str(icon))
        assert window.dotnet_name_input.text() == "Reader"
        assert window.dotnet_name_input.isReadOnly()
        window.dotnet_runtime_combo.setCurrentIndex(
            window.dotnet_runtime_combo.findData("win-arm64")
        )
        window.dotnet_date_time_dropdown.setCurrentIndex(
            window.dotnet_date_time_dropdown.findData("%d-%m-%Y")
        )
        window.dotnet_single_file.setChecked(True)
        window.restore_dotnet_guided_workflow(range(3))
        window._on_dotnet_settings_changed()
        assert window.dotnet_save_build_setup_btn.isEnabled()

        window.dotnet_save_build_setup_btn.click()
        assert len(window.saved_dotnet_build_setups) == 1
        assert window.saved_dotnet_build_setup_dropdown.count() == 2
        assert window.saved_dotnet_build_setup_dropdown.itemText(1) == "Local Exes / Reader / Reader"
        assert window.saved_dotnet_build_setup_dropdown.currentIndex() == 1
        assert window.dotnet_delete_build_setup_btn.isEnabled()
        assert window.dotnet_delete_selected_build_setup_action.isEnabled()
        assert window.dotnet_delete_all_build_setups_action.isEnabled()
        assert not window.dotnet_save_build_setup_btn.isEnabled()
        alternate_icon = tmp_path / "alternate-reader.ico"
        alternate_icon.write_text("test", encoding="utf-8")
        window.dotnet_icon_input.set_display_path(str(alternate_icon))
        assert window.dotnet_save_build_setup_btn.isEnabled()
        window.dotnet_icon_input.set_display_path(str(icon))
        assert not window.dotnet_save_build_setup_btn.isEnabled()
        alternate_output = tmp_path / "Local Exes" / "Alternate Reader"
        alternate_output.mkdir()
        window.dotnet_output_input.set_display_path(str(alternate_output))
        assert window.dotnet_save_build_setup_btn.isEnabled()
        window.dotnet_output_input.set_display_path(str(output))
        assert not window.dotnet_save_build_setup_btn.isEnabled()
        window.dotnet_save_build_setup_btn.click()
        assert len(window.saved_dotnet_build_setups) == 1
        saved_file = tmp_path / "EXEBuilder" / "csharp_exe_builder_state.json"
        assert len(json.loads(saved_file.read_text())["saved_build_setups"]) == 1

        window.dotnet_output_input.set_display_path(str(alternate_output))
        assert window.saved_dotnet_build_setup_dropdown.currentIndex() == 0
        assert window.dotnet_save_build_setup_btn.isEnabled()
        window.saved_dotnet_build_setup_dropdown.setCurrentIndex(1)
        assert window.dotnet_project_input.text() == str(project)
        assert window.dotnet_output_input.text() == str(output)
        assert window.dotnet_icon_input.text() == str(icon)
        assert window.dotnet_name_input.text() == "Reader"
        assert window.dotnet_runtime_combo.currentData() == "win-arm64"
        assert window.dotnet_date_time_dropdown.currentData() == "%d-%m-%Y"
        assert window.dotnet_single_file.isChecked()
        assert window.dotnet_self_contained.isChecked()
        assert window.dotnet_build_summary_values["project"].toolTip() == ""
        assert window.dotnet_build_summary_values["icon"].toolTip() == ""
        assert window.dotnet_build_summary_values["output"].toolTip() == ""
        assert window.dotnet_build_summary_values["name"].toolTip() == ""
        assert window.dotnet_build_summary_values["runtime"].toolTip() == ""
        assert window.dotnet_section_nav.currentRow() == 3
        assert not window.building
        assert window.dotnet_publish_btn.text() == "Publish"
        assert not window.dotnet_save_build_setup_btn.isEnabled()
        assert window.dotnet_delete_build_setup_btn.isEnabled()
    finally:
        window._is_closing = True
        window.close()

    saved_data = json.loads(saved_file.read_text())
    saved_data["executable_name"] = "old-project-name"
    saved_data["saved_build_setups"][0]["name"] = "old-project-name"
    saved_file.write_text(json.dumps(saved_data))

    reopened = EXEBuilderApp()
    try:
        assert reopened.dotnet_name_input.text() == "Reader"
        assert reopened.saved_dotnet_build_setup_dropdown.count() == 2
        reopened.dotnet_output_input.set_display_path(str(alternate_output))
        reopened.saved_dotnet_build_setup_dropdown.setCurrentIndex(1)
        assert reopened.dotnet_project_input.text() == str(project)
        assert reopened.dotnet_name_input.text() == "Reader"
        confirmations = []
        reopened._confirm_delete_saved_dotnet_build_setup = (
            lambda name: confirmations.append(name) or False
        )
        reopened._delete_selected_dotnet_build_setup()
        assert confirmations == ["Local Exes / Reader / Reader"]
        assert reopened.saved_dotnet_build_setup_dropdown.count() == 2
        reopened._confirm_delete_saved_dotnet_build_setup = lambda _name: True
        reopened._delete_selected_dotnet_build_setup()
        assert reopened.saved_dotnet_build_setup_dropdown.count() == 1
        assert not reopened.dotnet_delete_build_setup_btn.isEnabled()
        assert reopened.dotnet_save_build_setup_btn.isEnabled()
        assert json.loads(saved_file.read_text())["saved_build_setups"] == []
        reopened.saved_dotnet_build_setups = [reopened._current_dotnet_build_setup()]
        reopened._populate_saved_dotnet_build_setups()
        reopened._confirm_delete_all_saved_dotnet_build_setups = lambda: True
        reopened._delete_all_saved_dotnet_build_setups()
        assert reopened.saved_dotnet_build_setups == []
        assert not reopened.dotnet_delete_build_setup_btn.isEnabled()
    finally:
        reopened._is_closing = True
        reopened.close()


@pytest.mark.skipif(sys.platform != "win32", reason="The app uses Windows APIs")
def test_export_import_saved_setups_are_portable_and_mode_specific(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog
    from exe_builder.controllers.activation_controller import ActivationController
    from exe_builder.ui.styles import Colors, qcolor_name

    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    from exe_builder.main import EXEBuilderApp

    python_setup = {
        "interpreter": "C:/Python/python.exe",
        "icon": "C:/Icons/tool.ico",
        "script": "C:/Project/tool.py",
        "output": "C:/Builds/Tool",
        "name": "Tool",
        "datetime_format": None,
        "append_py_version": False,
    }
    dotnet_setup = {
        "project": "C:/Project/Tool.csproj",
        "icon": "C:/Icons/tool.ico",
        "output": "C:/Builds/Tool",
        "name": "Tool",
        "runtime": "win-x64",
        "datetime_format": None,
        "self_contained": True,
        "single_file": False,
        "trim": False,
    }
    for setup, keys in ((python_setup, ("interpreter", "script", "icon")),
                        (dotnet_setup, ("project", "icon"))):
        for key in keys:
            source = tmp_path / (key + ".source")
            source.touch()
            setup[key] = str(source)
    python_backup = tmp_path / "python-setups.json"
    dotnet_backup = tmp_path / "dotnet-setups.json"
    app = QApplication.instance() or QApplication([])
    window = EXEBuilderApp()
    try:
        scheduled_resets = []
        monkeypatch.setattr(
            QTimer, "singleShot",
            lambda milliseconds, callback: scheduled_resets.append((milliseconds, callback)),
        )
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *_args: (str(python_backup), "")
        )
        window.saved_build_setups = [python_setup]
        window._export_saved_build_setups("python")
        payload = json.loads(python_backup.read_text(encoding="utf-8"))
        assert payload == {
            "format": "win11-exe-builder-saved-setups",
            "version": 2,
            "builder": "python",
            "saved_setups": [python_setup],
        }

        window.saved_build_setups = []
        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *_args: (str(python_backup), "")
        )
        window._import_saved_build_setups("python")
        assert window.saved_build_setups == [normalize_setup(python_setup, "python")]
        assert window.python_sidebar_setup_dropdown.count() == window.saved_build_setup_dropdown.count() == 2
        assert window.python_sidebar_setup_dropdown.currentIndex() == window.saved_build_setup_dropdown.currentIndex()
        assert qcolor_name(Colors.SUCCESS) in window.status_label.styleSheet()
        assert scheduled_resets[-1][0] == 3000
        python_refreshes = []
        window.validator.update_ui_state = lambda: python_refreshes.append(True)
        scheduled_resets[-1][1]()
        assert python_refreshes == [True]

        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *_args: (str(dotnet_backup), "")
        )
        window.saved_dotnet_build_setups = [dotnet_setup]
        window._export_saved_build_setups("dotnet")
        payload = json.loads(dotnet_backup.read_text(encoding="utf-8"))
        assert payload["builder"] == "dotnet"
        assert payload["saved_setups"] == [dotnet_setup]

        window.saved_dotnet_build_setups = []
        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *_args: (str(dotnet_backup), "")
        )
        window._import_saved_build_setups("dotnet")
        assert window.saved_dotnet_build_setups == [normalize_setup(dotnet_setup, "dotnet")]
        assert qcolor_name(Colors.SUCCESS) in window.dotnet_status_label.styleSheet()
        assert scheduled_resets[-1][0] == 3000
        dotnet_refreshes = []
        window.dotnet_publish_controller.refresh_ui = lambda: dotnet_refreshes.append(True)
        scheduled_resets[-1][1]()
        assert dotnet_refreshes == [True]

        window._import_saved_build_setups("dotnet")
        assert "Imported 0 saved configurations" in window.dotnet_status_label.toPlainText()
        assert qcolor_name(Colors.ERROR) in window.dotnet_status_label.styleSheet()
        assert scheduled_resets[-1][0] == 5000
        scheduled_resets[-1][1]()
        assert dotnet_refreshes == [True, True]

        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *_args: (str(python_backup), "")
        )
        window._import_saved_build_setups("dotnet")
        assert window.saved_dotnet_build_setups == [normalize_setup(dotnet_setup, "dotnet")]
        assert "different builder" in window.dotnet_status_label.toPlainText()
        assert qcolor_name(Colors.ERROR) in window.dotnet_status_label.styleSheet()
        assert scheduled_resets[-1][0] == 5000
        scheduled_resets[-1][1]()
        assert dotnet_refreshes == [True, True, True]
    finally:
        window._is_closing = True
        window.close()


@pytest.mark.skipif(sys.platform != "win32", reason="The app uses Windows APIs")
def test_saved_setup_backup_sections_accept_matching_json_drops(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from exe_builder.controllers.activation_controller import ActivationController
    from exe_builder.main import EXEBuilderApp

    class DropUrl:
        def __init__(self, path):
            self.path = path

        def toLocalFile(self):
            return self.path

    class DropMimeData:
        def __init__(self, path):
            self.path = path

        def urls(self):
            return [DropUrl(self.path)]

    class DropEvent:
        def __init__(self, path):
            self.mime_data = DropMimeData(path)
            self.accepted = False

        def type(self):
            return QEvent.Drop

        def mimeData(self):
            return self.mime_data

        def acceptProposedAction(self):
            self.accepted = True

        def ignore(self):
            self.accepted = False

    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    app = QApplication.instance() or QApplication([])
    window = EXEBuilderApp()
    try:
        setup = {
            "interpreter": "C:/Python/python.exe",
            "icon": "",
            "script": "C:/Project/tool.py",
            "output": "C:/Builds/Tool",
            "name": "Tool",
            "datetime_format": None,
            "append_py_version": False,
        }
        for key in ("interpreter", "script"):
            source = tmp_path / key
            source.touch()
            setup[key] = str(source)
        backup = tmp_path / "python-setups.json"
        backup.write_text(
            json.dumps({
                "format": "win11-exe-builder-saved-setups",
                "version": 1,
                "builder": "python",
                "saved_setups": [setup],
            }),
            encoding="utf-8",
        )

        event = DropEvent(str(backup))
        assert window.json_import_controller.eventFilter(
            window.python_saved_setups_backup_section, event
        )
        assert event.accepted
        assert window.saved_build_setups == [normalize_setup(setup, "python")]
    finally:
        window._is_closing = True
        window.close()
