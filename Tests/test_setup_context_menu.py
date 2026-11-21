import ctypes

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from exe_builder.installer.setup_presets import capture_settings


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from exe_builder.controllers.activation_controller import ActivationController
    monkeypatch.setattr(ActivationController, "listen_for_activation", lambda self: None)
    monkeypatch.setattr(ctypes, "GetLastError", lambda: 0)
    from exe_builder.main import EXEBuilderApp
    app = QApplication.instance() or QApplication([])
    widget = EXEBuilderApp()
    yield widget
    widget.suppress_exit_dialogue_enabled = True
    widget.close()
    app.processEvents()


def click_delete_menu(dropdown):
    menu = next(menu for menu in dropdown.findChildren(QMenu) if menu.isVisible())
    QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(menu.actions()[0]).center())


def popup_delete(dropdown, row):
    dropdown.showPopup()
    QApplication.processEvents()
    view = dropdown.view()
    position = view.visualRect(view.model().index(row, 0)).center()
    QTest.mouseClick(view.viewport(), Qt.RightButton, pos=position)
    click_delete_menu(dropdown)


@pytest.mark.parametrize("confirm", [False, True])
def test_python_stale_popup_target_without_loading(window, monkeypatch, tmp_path, confirm):
    setup = dict(window._current_build_setup())
    setup.update(name="Same label", interpreter=str(tmp_path / "missing.exe"))
    other = dict(setup)
    window.saved_build_setups = [setup, other]
    window._active_python_build_setup = other
    window._populate_saved_build_setups()
    monkeypatch.setattr(window, "_confirm_delete_saved_build_setup", lambda name: confirm)
    monkeypatch.setattr(window, "_load_selected_build_setup",
                        lambda *args: pytest.fail("Deletion must not load a setup"))
    popup_delete(window.python_sidebar_setup_dropdown, 1)
    assert len(window.saved_build_setups) == (1 if confirm else 2)
    assert window._active_python_build_setup is other
    assert window.saved_build_setups[-1] is other
    assert window.python_sidebar_setup_dropdown.currentIndex() == (1 if confirm else 2)
    if confirm:
        window.state_ctrl.load_state()
        assert len(window.saved_build_setups) == 1


@pytest.mark.parametrize("confirm", [False, True])
def test_installer_stale_popup_target_without_loading(window, monkeypatch, tmp_path, confirm):
    panel = window.installer_panel
    settings = capture_settings(panel)
    settings["files_page.executable_input"] = str(tmp_path / "missing.exe")
    first = panel.preset_store.save("First", settings)
    other = panel.preset_store.save("Other", settings)
    panel.active_preset_id = other["id"]
    panel.active_preset_name = other["name"]
    panel.refresh_presets(other["id"])
    monkeypatch.setattr(panel, "confirm_delete_setup", lambda name: confirm)
    monkeypatch.setattr(panel, "load_selected_setup",
                        lambda: pytest.fail("Deletion must not load a setup"))
    row = panel.preset_dropdown.findData(first["id"])
    popup_delete(panel.preset_dropdown, row)
    presets, _ = panel.preset_store.list_presets()
    assert len(presets) == (1 if confirm else 2)
    assert panel.active_preset_id == other["id"]
    assert panel.preset_dropdown.currentData() == other["id"]
    assert panel.build_preset_dropdown.currentData() == other["id"]


def test_context_menu_placeholder_busy_and_closed_selection(window, monkeypatch):
    dropdown = window.python_sidebar_setup_dropdown
    QTest.mouseClick(dropdown, Qt.RightButton)
    assert not any(menu.isVisible() for menu in dropdown.findChildren(QMenu))
    setup = dict(window._current_build_setup())
    window.saved_build_setups = [setup]
    window._active_python_build_setup = setup
    window._populate_saved_build_setups()
    window.building = True
    QTest.mouseClick(dropdown, Qt.RightButton)
    assert not any(menu.isVisible() for menu in dropdown.findChildren(QMenu))
    window.building = False
    monkeypatch.setattr(window, "_confirm_delete_saved_build_setup", lambda name: True)
    QTest.mouseClick(dropdown, Qt.RightButton)
    click_delete_menu(dropdown)
    assert window.saved_build_setups == []
    assert window._active_python_build_setup is None
    assert dropdown.currentIndex() == 0


def test_installer_delete_storage_error_keeps_entry(window, monkeypatch):
    panel = window.installer_panel
    preset = panel.preset_store.save("Keep", capture_settings(panel))
    panel.refresh_presets(preset["id"])
    monkeypatch.setattr(panel, "confirm_delete_setup", lambda name: True)
    def fail_delete(preset_id):
        raise OSError("Storage unavailable")
    monkeypatch.setattr(panel.preset_store, "delete", fail_delete)
    panel.delete_setup(preset["id"])
    assert panel.preset_dropdown.findData(preset["id"]) > 0
    assert "Storage unavailable" in panel.preset_warning.text()


def test_real_popup_menu_deletes_active_installer_without_clearing_form(window, monkeypatch):
    panel = window.installer_panel
    panel.info_page.name_input.setText("Retain my draft")
    preset = panel.preset_store.save("Saved", capture_settings(panel))
    panel.active_preset_id = preset["id"]
    panel.active_preset_name = preset["name"]
    panel.refresh_presets(preset["id"])
    monkeypatch.setattr(panel, "confirm_delete_setup", lambda name: True)
    QTest.mouseClick(panel.preset_dropdown, Qt.RightButton)
    click_delete_menu(panel.preset_dropdown)
    assert panel.active_preset_id is None
    assert panel.preset_dropdown.currentIndex() == panel.build_preset_dropdown.currentIndex() == 0
    assert panel.info_page.name_input.text() == "Retain my draft"
