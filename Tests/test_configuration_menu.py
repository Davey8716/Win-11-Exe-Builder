import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QWidget

from exe_builder.ui.configuration_menu import ConfigurationMenu


@pytest.fixture
def menu(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    host.building = False
    host.saved_build_setups = []
    host.installer_panel = SimpleNamespace(
        finish_page=SimpleNamespace(busy=False),
        preset_dropdown=SimpleNamespace(count=lambda: 1),
        import_setups=Mock(), export_setups=Mock(),
    )
    host._import_saved_build_setups = Mock()
    host._export_saved_build_setups = Mock()
    button = ConfigurationMenu(host)
    button.show_result = Mock()
    yield button
    button.refresh_timer.stop()
    button.close()
    host.close()
    button.deleteLater()
    host.deleteLater()
    app.processEvents()


def test_menu_fonts_are_bold(menu):
    assert menu.font().bold()
    assert menu.backup_menu.font().bold()
    assert all(action.font().bold() for action in menu.actions_by_builder.values())


def drop(menu, paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    event = QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    menu.dropEvent(event)
    return event.isAccepted()


@pytest.mark.parametrize("builder", ["python", "installer"])
def test_drop_routes_by_backup_builder(menu, tmp_path, builder):
    path = tmp_path / "backup.json"
    path.write_text(json.dumps(dict(format="win11-exe-builder-saved-setups",
                                   version=2, builder=builder, saved_setups=[])))
    assert drop(menu, [path])
    if builder == "python":
        menu.host._import_saved_build_setups.assert_called_once_with("python", path.as_posix())
        menu.host.installer_panel.import_setups.assert_not_called()
    else:
        menu.host.installer_panel.import_setups.assert_called_once_with(path.as_posix())
        menu.host._import_saved_build_setups.assert_not_called()
    assert menu.host._shared_configuration_feedback is False


@pytest.mark.parametrize("payload", ["{", "[]", '{"builder":"dotnet"}'])
def test_invalid_drops_report_without_import(menu, tmp_path, payload):
    path = tmp_path / "bad.json"
    path.write_text(payload)
    assert not drop(menu, [path])
    menu.show_result.assert_called_once()
    menu.host._import_saved_build_setups.assert_not_called()
    menu.host.installer_panel.import_setups.assert_not_called()


def test_multiple_files_rejected(menu, tmp_path):
    assert not drop(menu, [tmp_path / "one.json", tmp_path / "two.json"])
    menu.show_result.assert_called_once()


def test_empty_state_and_busy_actions(menu, tmp_path):
    menu.host.configuration_master_folder = str(tmp_path)
    menu.refresh_actions()
    for builder in ("python", "installer"):
        assert not menu.actions_by_builder[builder, "import"].isEnabled()
        assert not menu.actions_by_builder[builder, "export"].isEnabled()
    for builder in ("python", "installer"):
        (tmp_path / f"{builder}.json").write_text(json.dumps(dict(
            format="win11-exe-builder-saved-setups", version=2, builder=builder,
            saved_setups=[{"name": "Example"}],
        )))
        menu.refresh_actions()
        assert menu.actions_by_builder[builder, "import"].isEnabled()
        if builder == "python":
            assert not menu.actions_by_builder["installer", "import"].isEnabled()
    menu.host.saved_build_setups = [{}]
    menu.host.installer_panel.preset_dropdown.count = lambda: 2
    menu.refresh_actions()
    assert all(action.isEnabled() for action in menu.actions_by_builder.values())
    for busy_source in (menu.host, menu.host.installer_panel.finish_page):
        attr = "building" if busy_source is menu.host else "busy"
        setattr(busy_source, attr, True)
        menu.refresh_actions()
        assert not menu.isEnabled()
        assert not any(action.isEnabled() for action in menu.actions_by_builder.values())
        menu.run_operation("python", "import")
        assert not drop(menu, [tmp_path / "backup.json"])
        menu.host._import_saved_build_setups.assert_not_called()
        setattr(busy_source, attr, False)


@pytest.mark.parametrize("builder", ["python", "installer"])
@pytest.mark.parametrize("operation", ["import", "export"])
def test_menu_actions_use_existing_handlers(menu, builder, operation, tmp_path):
    menu.host.configuration_master_folder = str(tmp_path)
    (tmp_path / "backup.json").write_text(json.dumps(dict(
        format="win11-exe-builder-saved-setups", version=2, builder=builder,
        saved_setups=[{"name": "Example"}],
    )))
    menu.host.saved_build_setups = [{}]
    menu.host.installer_panel.preset_dropdown.count = lambda: 2
    menu.refresh_actions()
    menu.actions_by_builder[builder, operation].trigger()
    handler = (getattr(menu.host.installer_panel, f"{operation}_setups") if builder == "installer"
               else getattr(menu.host, f"_{operation}_saved_build_setups"))
    handler.assert_called_once()


@pytest.mark.parametrize("import_method", ["drop", "menu"])
def test_fresh_application_shared_header_and_feedback(monkeypatch, tmp_path, import_method):
    import ctypes
    from exe_builder.controllers.activation_controller import ActivationController
    from exe_builder.main import EXEBuilderApp

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    app = QApplication.instance() or QApplication([])
    window = EXEBuilderApp()
    window.show()
    button = window.configuration_menu_btn
    button.folder_controller.set_folder(str(tmp_path))
    results = []
    monkeypatch.setattr(button, "show_result", results.append)

    def import_backup(path, builder):
        if import_method == "drop":
            assert drop(button, [path])
        else:
            from exe_builder.ui.configuration_folder import ConfigurationImportPicker
            def select(picker):
                picker.path = str(path)
                return 1
            monkeypatch.setattr(ConfigurationImportPicker, "exec", select)
            button.refresh_actions()
            button.actions_by_builder[builder, "import"].trigger()

    try:
        window.set_build_mode("installer", save=False)
        app.processEvents()
        assert button.isVisible()
        assert not window.saved_build_setups
        assert window.installer_panel.preset_dropdown.count() == 1
        # Exercise real import handlers, not just routing mocks: both visible
        # saved-configuration lists must update immediately after a drop.
        interpreter = tmp_path / "python.exe"
        script = tmp_path / "main.py"
        python_backup = tmp_path / "python-backup.json"
        python_backup.write_text(json.dumps(dict(
            format="win11-exe-builder-saved-setups", version=2, builder="python",
            saved_setups=[dict(interpreter=str(interpreter), script=str(script),
                              icon="", output="C:/Builds/Tool", name="Tool",
                              datetime_format=None, append_py_version=False)],
        )))
        import_backup(python_backup, "python")
        assert window.saved_build_setup_dropdown.count() == 2
        assert "Imported 1 saved configuration" in results[-1]
        assert window.saved_build_setups[0]["script"] == str(script)
        interpreter.touch()
        script.touch()
        import_backup(python_backup, "python")
        assert window.saved_build_setup_dropdown.count() == 2
        assert window.python_sidebar_setup_dropdown.count() == 2
        original_payload = json.loads(python_backup.read_text())
        original_setups = list(window.saved_build_setups)
        for invalid in ({"name": "Malformed"},
                        dict(original_payload["saved_setups"][0], script=123)):
            mixed = dict(original_payload, saved_setups=[
                dict(original_payload["saved_setups"][0], name="New", name_mode="custom"), invalid])
            python_backup.write_text(json.dumps(mixed))
            import_backup(python_backup, "python")
            assert window.saved_build_setups == original_setups
            assert window.saved_build_setup_dropdown.count() == 2
        python_backup.write_text(json.dumps(original_payload))
        # The pre-existing JSON drop targets must import the same collection
        # rather than treating a portable backup as replacement app state.
        window._replace_saved_setup_collection("python", [])
        window.json_import_controller.load_json(str(python_backup))
        assert window.saved_build_setup_dropdown.count() == 2
        assert window.python_sidebar_setup_dropdown.count() == 2
        assert "Tool" in window.python_sidebar_setup_dropdown.itemText(1)
        # State JSON imports also need to synchronize the in-memory list before
        # save_state writes it back to disk.
        state_backup = tmp_path / "python-state.json"
        setups = list(window.saved_build_setups)
        state_backup.write_text(json.dumps(dict(saved_build_setups=setups)))
        window._replace_saved_setup_collection("python", [])
        window.json_import_controller.load_json(str(state_backup))
        assert window.saved_build_setups == setups
        assert window.saved_build_setup_dropdown.count() == 2
        assert window.python_sidebar_setup_dropdown.count() == 2
        from exe_builder.installer.setup_presets import capture_settings
        panel = window.installer_panel
        settings = capture_settings(panel)
        missing_exe = str(tmp_path / "not-copied" / "App.exe")
        settings["files_page.executable_input"] = missing_exe
        settings["info_page.publisher_input"] = "Imported publisher"
        settings["files"] = [["file", str(tmp_path / "missing-data.txt")],
                             ["folder", str(tmp_path / "missing-assets")]]
        preset = panel.preset_store.save("Imported installer", settings)
        installer_backup = tmp_path / "installer-backup.json"
        panel.preset_store.export_setups(installer_backup)
        panel.preset_store.delete(preset["id"])
        panel.refresh_presets()
        import_backup(installer_backup, "installer")
        assert panel.preset_dropdown.count() == 2
        assert "Imported 1" in results[-1]
        restored = panel.preset_store.load(panel.preset_dropdown.itemData(1))
        assert restored["settings"]["files_page.executable_input"] == missing_exe
        assert restored["settings"]["files"] == settings["files"]
        from pathlib import Path
        Path(missing_exe).parent.mkdir()
        Path(missing_exe).touch()
        Path(settings["files"][0][1]).touch()
        Path(settings["files"][1][1]).mkdir()
        import_backup(installer_backup, "installer")
        from PySide6.QtTest import QTest
        import time

        def settle_sources():
            deadline = time.monotonic() + 10
            while panel._source_pending or panel._validation_pending:
                app.processEvents()
                assert time.monotonic() < deadline, "Installer checks did not settle"
                QTest.qWait(5)

        settle_sources()
        panel.check_sources()
        settle_sources()
        assert panel.preset_dropdown.count() == panel.build_preset_dropdown.count() == 2
        assert panel.preset_dropdown.itemText(1) == "Imported installer"
        imported_id = panel.preset_dropdown.itemData(1)
        panel.activate_preset(1)
        settle_sources()
        assert panel.active_preset_id == imported_id
        assert panel.files_page.executable_input.text() == missing_exe
        assert panel.info_page.publisher_input.text() == "Imported publisher"
        assert panel.files_page.selected_entries() == [tuple(item) for item in settings["files"]]
        Path(missing_exe).unlink()
        panel.check_sources()
        settle_sources()
        assert panel.preset_dropdown.itemText(1) == "Imported installer [missing sources]"
        assert not panel.finish_page.build_button.isEnabled()
        Path(missing_exe).touch()
        panel.preset_store.delete(imported_id)
        panel.refresh_presets()
        window.json_import_controller.load_json(str(installer_backup))
        assert panel.preset_dropdown.count() == panel.build_preset_dropdown.count() == 2
        Path(missing_exe).unlink()
        results.clear()
        for mode, slot in (
            ("python", window.title_options_slot),
            ("dotnet", window.dotnet_title_options_slot),
            ("installer", window.installer_panel.title_options_slot),
            ("combined", window.workflow_controller.combined.title_options_slot),
        ):
            window.set_build_mode(mode, save=False)
            app.processEvents()
            assert window.shared_header_controls.parentWidget() is slot
            assert button.isVisible()
            assert button.x() == window.build_options_btn.width() + 6
            assert button.geometry().right() < window.shared_header_controls.width()
        bad = tmp_path / "bad.json"
        bad.write_text("{")
        button.run_operation("python", "import", str(bad))
        button.run_operation("installer", "import", str(bad))
        assert len(results) == 2
        assert all("Could not import" in message for message in results)
        window.workflow_controller.combined.active = True
        button.refresh_actions()
        assert not button.isEnabled()
        window.workflow_controller.combined.active = False
    finally:
        button.refresh_timer.stop()
        window.suppress_exit_dialogue.setChecked(True)
        window.close()
        window.deleteLater()
        app.processEvents()
    reopened = EXEBuilderApp()
    try:
        assert reopened.configuration_master_folder == str(tmp_path.resolve())
        panel = reopened.installer_panel
        settle_sources()
        panel.check_sources()
        settle_sources()
        assert panel.preset_dropdown.count() == 2
        assert panel.preset_dropdown.itemText(1) == "Imported installer [missing sources]"
        panel.activate_preset(1)
        settle_sources()
        assert panel.files_page.executable_input.text() == missing_exe
        assert panel.info_page.publisher_input.text() == "Imported publisher"
        assert not panel.finish_page.build_button.isEnabled()
    finally:
        reopened.configuration_menu_btn.refresh_timer.stop()
        reopened._is_closing = True
        reopened.close()
        reopened.deleteLater()
        app.processEvents()
