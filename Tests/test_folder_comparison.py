import pytest
from exe_builder.controllers.folder_comparison import create_missing_project_folders


def test_creates_only_missing_empty_folders(tmp_path):
    source, output = tmp_path / 'projects', tmp_path / 'output'
    source.mkdir(); output.mkdir()
    (source / 'Existing').mkdir(); (source / 'New').mkdir()
    (source / 'New' / 'main.py').write_text('test')
    (source / 'file.py').write_text('test')
    (output / 'Existing').mkdir(); (output / 'Existing' / 'app.exe').write_text('keep')
    (output / 'OutputOnly').mkdir(); (output / 'OutputOnly' / 'app.exe').write_text('keep')
    created, errors = create_missing_project_folders(source, output)
    assert created == [('Output', 'New'), ('Projects', 'OutputOnly')] and errors == []
    assert list((output / 'New').iterdir()) == []
    assert list((source / 'OutputOnly').iterdir()) == []
    assert (output / 'OutputOnly' / 'app.exe').read_text() == 'keep'
    assert (output / 'Existing' / 'app.exe').read_text() == 'keep'
    assert create_missing_project_folders(source, output) == ([], [])


def test_conflicts_are_reported_and_nested_folders_rejected(tmp_path):
    source, output = tmp_path / 'projects', tmp_path / 'output'
    source.mkdir(); output.mkdir(); (source / 'Project').mkdir()
    (output / 'project').write_text('keep')
    created, errors = create_missing_project_folders(source, output)
    assert not created and len(errors) == 1
    assert (output / 'project').read_text() == 'keep'
    with pytest.raises(ValueError):
        create_missing_project_folders(source, source)


def test_toggle_checks_continuously_and_preferences_persist(tmp_path, monkeypatch):
    import ctypes
    import os
    import sys
    if sys.platform != 'win32':
        pytest.skip('Windows GUI')
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'appdata'))
    from PySide6.QtWidgets import QApplication, QMessageBox
    from exe_builder.controllers.activation_controller import ActivationController
    monkeypatch.setattr(ActivationController, 'listen_for_activation', lambda self: None)
    monkeypatch.setattr(ctypes, 'GetLastError', lambda: 0)
    from exe_builder.main import EXEBuilderApp
    app = QApplication.instance() or QApplication([])
    source, output = tmp_path / 'projects', tmp_path / 'output'
    source.mkdir(); output.mkdir(); (source / 'First').mkdir()
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: None)
    window = EXEBuilderApp()
    window.projects_master_folder = str(source)
    window.output_master_folder = str(output)
    window.folder_compare_toggle.setChecked(True)
    assert (output / 'First').is_dir()
    assert window.folder_comparison_timer.isActive()
    assert window.folder_comparison_timer.interval() == 2000
    (source / 'Second').mkdir()
    window.state_ctrl.save_preferences()
    window.folder_comparison_timer.timeout.emit()
    assert (output / 'Second').is_dir()
    (output / 'OutputSecond').mkdir()
    window.folder_comparison_timer.timeout.emit()
    assert (source / 'OutputSecond').is_dir()
    window.folder_compare_toggle.setChecked(False)
    assert not window.folder_comparison_timer.isActive()
    (source / 'Disabled').mkdir()
    window.folder_comparison_timer.timeout.emit()
    assert not (output / 'Disabled').exists()
    window.folder_compare_toggle.setChecked(True)
    assert (output / 'Disabled').is_dir()
    window.state_ctrl.save_preferences()
    (source / 'Third').mkdir()
    window.suppress_exit_dialogue_enabled = True
    window.close()
    again = EXEBuilderApp()
    assert again.folder_compare_toggle.isChecked()
    assert again.folder_comparison_timer.isActive()
    assert again.projects_master_folder == str(source)
    assert again.output_master_folder == str(output)
    app.processEvents()
    assert (output / 'Third').is_dir()
    again.suppress_exit_dialogue_enabled = True
    again.close()
    app.processEvents()
