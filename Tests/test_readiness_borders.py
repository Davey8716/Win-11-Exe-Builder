from types import SimpleNamespace

from PySide6.QtWidgets import QFrame

from Tests.test_workflow_improvements import window
from exe_builder.ui.styles import Colors, qcolor_name


def assert_page(window, mode, label, ready):
    controls = getattr(window, f'_{mode}_readiness_controls')[label]
    frames = [controls, *controls.findChildren(QFrame)]
    summaries = getattr(window, f'{mode}_selection_summaries')
    if label in summaries:
        frames.append(summaries[label][1])
    if label == 'Build':
        frames.append(window.build_summary_frame if mode == 'python' else window.dotnet_build_summary_frame)
    frames = [frame for frame in frames if frame.objectName() == 'configurationFrame']
    assert frames
    expected = 'border-color: ' + qcolor_name(Colors.SUCCESS if ready else Colors.ERROR)
    assert all(expected in frame.styleSheet() for frame in frames)


def test_python_readiness_borders_follow_continuation_and_build(window, tmp_path):
    window.python_entry_input.clear()
    window.script_path_input.clear()
    window.output_path_input.clear()
    window._update_python_navigation()
    for label in ('Environment Sync', 'Icons'):
        assert_page(window, 'python', label, True)
    for label in ('Interpreter', 'File', 'Output'):
        assert_page(window, 'python', label, False)
    window.python_entry_input.set_display_path('python.exe')
    window.script_path_input.set_display_path('main.py')
    window.output_path_input.set_display_path(str(tmp_path))
    window.exe_name_input.setText('App')
    window._update_python_navigation()
    for label in ('Interpreter', 'File', 'Output'):
        assert_page(window, 'python', label, True)
    window.validation_controller.update_build_button()
    assert_page(window, 'python', 'Build', window.build_btn.isEnabled())
    window.build_cancellation = SimpleNamespace(cancel_build=lambda: None)
    window.building = True
    window.validation_controller.update_build_button()
    for label in ('Environment Sync', 'Interpreter', 'Icons', 'File', 'Output', 'Build'):
        assert_page(window, 'python', label, True)
    assert qcolor_name(Colors.CANCEL) in window.build_btn.styleSheet()
    window.building = False
    window.script_path_input.clear()
    window._update_python_navigation()
    assert_page(window, 'python', 'File', False)


def test_dotnet_readiness_borders_survive_refresh_and_reset(window, tmp_path, monkeypatch):
    project = tmp_path / 'App.csproj'
    project.write_text('<Project Sdk="Microsoft.NET.Sdk"/>')
    window.dotnet_project_input.clear()
    window.dotnet_output_input.clear()
    window.dotnet_publish_controller.refresh_ui()
    assert_page(window, 'dotnet', 'Icons Select', True)
    assert_page(window, 'dotnet', 'File Select', False)
    assert_page(window, 'dotnet', 'Output Select', False)
    window.dotnet_project_input.set_display_path(str(project))
    window.dotnet_output_input.set_display_path(str(tmp_path))
    window.dotnet_name_input.setText('App')
    monkeypatch.setattr(window.dotnet_publish_controller, 'validation_error', lambda: '')
    window.dotnet_publish_controller.refresh_ui()
    for label in ('Icons Select', 'File Select', 'Output Select', 'Build'):
        assert_page(window, 'dotnet', label, True)
    window.building = True
    window.dotnet_publish_controller.refresh_ui()
    for label in ('Icons Select', 'File Select', 'Output Select', 'Build'):
        assert_page(window, 'dotnet', label, True)
    assert qcolor_name(Colors.CANCEL) in window.dotnet_publish_btn.styleSheet()
    window.building = False
    window.dotnet_project_input.clear()
    window.dotnet_publish_controller.refresh_ui()
    assert_page(window, 'dotnet', 'File Select', False)
