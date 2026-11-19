from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication

from exe_builder.installer.panel import InstallerPanel
from exe_builder.installer.setup_presets import PresetStore, capture_settings
from exe_builder.ui.styles import Colors, qcolor_name


@pytest.fixture
def panel(tmp_path):
    app = QApplication.instance() or QApplication([])
    host = Mock(building=False, build_mode="installer", _installer_close_pending=False)
    widget = InstallerPanel(host, PresetStore(tmp_path / "presets"))
    widget.resize(850, 866)
    yield widget
    widget.refresh_timer.stop()
    widget.deleteLater()
    app.processEvents()


def populate(panel, tmp_path):
    exe = tmp_path / "App.exe"
    exe.write_bytes(b"MZfixture")
    panel.info_page.name_input.setText("Example")
    panel.info_page.version_input.setText("1.0")
    panel.files_page.executable_input.setText(str(exe))
    panel.compiler_page.output_folder_input.setText(str(tmp_path))
    panel.refresh()
    return exe


def test_guided_progression_and_readiness(panel, tmp_path):
    assert panel._reachable == 0
    panel.advance(0)
    panel.advance(1)
    assert panel.nav.currentRow() == 1
    assert "name and version" in panel.statuses[1].text()
    populate(panel, tmp_path)
    for index in range(1, 9):
        panel.advance(index)
        assert panel.nav.currentRow() == index + 1
    assert panel.finish_page.build_button.isEnabled()
    assert qcolor_name(Colors.SUCCESS) in panel.frames[9].styleSheet()
    assert panel.statuses[9].text() == "Build ready"
    panel.info_page.name_input.clear()
    panel.refresh()
    assert not panel.finish_page.build_button.isEnabled()
    assert qcolor_name(Colors.ERROR) in panel.frames[1].styleSheet()


def test_dependencies_and_missing_supporting_files_block_build(panel, tmp_path, monkeypatch):
    populate(panel, tmp_path)
    panel.files_page.add_paths([str(tmp_path / "missing.dll")], "file")
    panel.refresh()
    assert panel._errors[3]
    assert not panel.finish_page.build_button.isEnabled()
    panel.files_page.files_list.clear()
    monkeypatch.setattr("exe_builder.installer.panel.importlib.util.find_spec", lambda name: None)
    panel.refresh()
    assert "Install PyInstaller, cryptography" in panel.build_error()
    assert not panel.finish_page.build_button.isEnabled()


def test_legacy_presets_keep_password_private_and_restore_progress(panel, tmp_path):
    populate(panel, tmp_path)
    panel.compiler_page.password_input.setText("secret")
    settings = capture_settings(panel)
    assert "secret" not in str(settings)
    preset = panel.preset_store.save("Example", settings)
    panel.refresh_presets(preset["id"])
    assert panel.load_selected_setup()
    assert panel.compiler_page.password_input.text() == ""
    assert panel.compiler_page.needs_password()
    assert panel._reachable == 8
    assert not panel.finish_page.build_button.isEnabled()
    panel.compiler_page.password_input.setText("secret")
    panel.advance(8)
    assert panel.nav.currentRow() == 9
    assert panel.finish_page.build_button.isEnabled()
    panel.preset_dropdown.setCurrentIndex(0)
    panel.advance(0)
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
    assert not panel.finish_page.build_button.isEnabled()
    assert not panel.cancel_button.isHidden()
    panel.cancel_button.click()
    worker.cancel.assert_called_once()
    worker.isRunning.return_value = False
    panel.on_build_busy(False)
    assert panel.info_page.isEnabled()


def test_build_page_keeps_existing_artifact_on_revisit(panel, tmp_path):
    populate(panel, tmp_path)
    output = tmp_path / "Setup.exe"
    output.write_bytes(b"MZprevious")
    panel.finish_page.output = str(output)
    panel.finish_page.prepare()
    assert panel.finish_page.run_button.isEnabled()
    assert output.read_bytes() == b"MZprevious"


def test_failure_and_cancel_messages_survive_refresh(panel, tmp_path):
    populate(panel, tmp_path)
    panel._reachable = 9
    panel.nav.setCurrentRow(9)
    panel.finish_page.on_failure("Compiler failed")
    panel.on_build_busy(False)
    assert panel.finish_page.status.text() == "Build failed: Compiler failed"
    panel.finish_page.on_cancelled()
    panel.refresh()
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


def test_third_mode_switches_and_restores_preference(monkeypatch, tmp_path):
    import ctypes
    from PySide6.QtGui import QCloseEvent
    from exe_builder.controllers.activation_controller import ActivationController
    from exe_builder.main import EXEBuilderApp

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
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
