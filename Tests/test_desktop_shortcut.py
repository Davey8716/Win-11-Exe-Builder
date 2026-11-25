import os
import sys
from types import SimpleNamespace

import pytest

from exe_builder.build.desktop_shortcut import create_desktop_shortcut
from exe_builder.controllers.build_controller import BuildController


def test_shortcut_create_update_and_conflict(tmp_path, monkeypatch):
    from exe_builder.build import desktop_shortcut
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    folder = tmp_path / "app"
    folder.mkdir()
    executable = folder / "Example.exe"
    executable.touch()
    destination = desktop / "Example.lnk"
    targets = {}
    shell = SimpleNamespace(SpecialFolders=lambda name: str(desktop),
                            CreateShortcut=lambda path: SimpleNamespace(TargetPath=targets.get(str(path), "")))
    client = SimpleNamespace(Dispatch=lambda name: shell)
    monkeypatch.setitem(sys.modules, "pythoncom", SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: None))
    monkeypatch.setitem(sys.modules, "win32com", SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    calls = []
    starts = []
    def invoke(path, on_stage=None, menu_action=None, start_folder=None):
        calls.append(menu_action)
        starts.append(start_folder)
        created = folder / "Example - Shortcut.lnk"
        created.touch()
        targets[str(created)] = str(executable)
        return True, "invoked"
    monkeypatch.setattr(desktop_shortcut, "pin_executable", invoke)
    assert create_desktop_shortcut(str(executable)) == str(destination)
    assert destination.exists()
    targets[str(destination)] = str(executable)
    create_desktop_shortcut(str(executable))
    targets[str(destination)] = str(executable)
    create_desktop_shortcut(str(executable), start_folder=str(tmp_path))
    targets[str(destination)] = str(tmp_path / "other.exe")
    with pytest.raises(FileExistsError):
        create_desktop_shortcut(str(executable))
    assert calls == ["Create shortcut", "Create shortcut", "Create shortcut"]
    assert starts == [None, None, str(tmp_path)]


def test_unverified_new_shortcut_is_not_moved(tmp_path, monkeypatch):
    from exe_builder.build import desktop_shortcut
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    folder = tmp_path / "app"
    folder.mkdir()
    executable = folder / "Example.exe"
    executable.touch()
    shell = SimpleNamespace(SpecialFolders=lambda name: str(desktop),
                            CreateShortcut=lambda path: SimpleNamespace(TargetPath="other.exe"))
    client = SimpleNamespace(Dispatch=lambda name: shell)
    monkeypatch.setitem(sys.modules, "pythoncom", SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: None))
    monkeypatch.setitem(sys.modules, "win32com", SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    def invoke(*args, **kwargs):
        (folder / "new.lnk").touch()
        return True, "invoked"
    monkeypatch.setattr(desktop_shortcut, "pin_executable", invoke)
    with pytest.raises(OSError, match="identified and verified"):
        create_desktop_shortcut(str(executable))
    assert (folder / "new.lnk").exists()
    assert not (desktop / "Example.lnk").exists()


def test_post_build_waits_for_shortcut_before_other_actions(monkeypatch):
    events = []
    app = SimpleNamespace(minimize_after_build_enabled=True, close_after_build_enabled=True,
                          showMinimized=lambda: events.append("minimize"), close_app=lambda: events.append("close"))
    controller = BuildController.__new__(BuildController)
    controller.app = app
    monkeypatch.setattr(controller, "_create_desktop_shortcut_on_success", lambda: events.append("shortcut") or True)
    monkeypatch.setattr(controller, "_run_built_application_on_success", lambda: events.append("run"))
    controller._run_success_post_build_action()
    assert events == ["shortcut"]
    controller._finish_success_post_build_action()
    assert events == ["shortcut", "run", "minimize", "close"]


def test_dated_dotnet_output_uses_published_executable(tmp_path):
    output = tmp_path / "Example 2026-11-13"
    output.mkdir()
    executable = output / (output.name + ".exe")
    executable.touch()
    controller = BuildController.__new__(BuildController)
    controller.app = SimpleNamespace(build_mode="dotnet", current_build_paths=[str(output)],
                                     dotnet_name_input=SimpleNamespace(text=lambda: "Example"))
    assert controller._successful_executable() == str(executable)


def test_installer_success_uses_generated_installer_executable(tmp_path):
    executable = tmp_path / "Example Setup.exe"
    executable.touch()
    controller = BuildController.__new__(BuildController)
    controller.app = SimpleNamespace(
        build_mode="installer",
        installer_panel=SimpleNamespace(
            finish_page=SimpleNamespace(output=str(executable))),
    )

    assert controller._successful_executable() == str(executable)


def test_shortcut_menu_script_targets_classic_named_action(tmp_path, monkeypatch):
    import io
    from exe_builder.build import taskbar_pin
    executable = tmp_path / "Example.exe"
    executable.touch()
    captured = []
    class Process:
        args = []
        stdout = io.BytesIO(b"")
        def __init__(self, args, **kwargs):
            captured.append(Path(args[-1]).read_text(encoding="utf-8-sig"))
        def wait(self, timeout=None):
            return 0
    from pathlib import Path
    monkeypatch.setattr(taskbar_pin.sys, "platform", "win32")
    monkeypatch.setattr(taskbar_pin.subprocess, "Popen", Process)
    ok, _ = taskbar_pin.pin_executable(str(executable), menu_action="Create shortcut")
    assert ok
    assert "Invoke-NamedMenu 'Create shortcut'" in captured[0]
    assert "$expected -eq 'Create shortcut'" in captured[0]
    assert "Invoke-NamedMenu 'Show more options'" in captured[0]
    assert "ClickMenuItem" not in captured[0]
    assert "OpenClassicContextMenu" not in captured[0]
    assert "$method = [PinWindow]::InvokeItem($element)" in captured[0]
    assert "Start-Process explorer.exe" in captured[0]
    assert "-ArgumentList ('\"' + $folder + '\"')" in captured[0]


def test_taskbar_completion_starts_shortcut_for_single_python_build(monkeypatch):
    events = []
    jobs = []
    validator = SimpleNamespace(
        _run_built_app_is_available=lambda: True,
        update_build_button=lambda: None, update_ui_state=lambda: None,
    )
    app = SimpleNamespace(
        build_mode="python", create_desktop_shortcut_after_build_enabled=True,
        pin_built_exe_after_build_enabled=True,
        current_build_paths=["dist/Example", "build/Example", "Example.spec"],
        validation_controller=validator, building=True,
        state_ctrl=SimpleNamespace(save_state=lambda: None),
        minimize_after_build_enabled=True, close_after_build_enabled=False,
        showMinimized=lambda: events.append("minimize"),
    )
    controller = BuildController(app)
    monkeypatch.setattr(controller, "_restore_builder_after_pin", lambda: None)
    monkeypatch.setattr(controller, "_lower_builder_for_pin", lambda: None)
    monkeypatch.setattr(controller, "_successful_executable", lambda: "Example.exe")
    monkeypatch.setattr(controller, "_log_pin_stage", lambda message: None)
    monkeypatch.setattr(controller, "_run_built_application_on_success", lambda: events.append("run"))
    monkeypatch.setattr("exe_builder.controllers.build_controller.QTimer.singleShot", lambda *args: None)
    monkeypatch.setattr("exe_builder.controllers.build_controller.threading.Thread",
                        lambda target, **kwargs: SimpleNamespace(start=lambda: jobs.append(target)))
    monkeypatch.setattr("exe_builder.build.desktop_shortcut.create_desktop_shortcut",
                        lambda *args, **kwargs: events.append("shortcut"))
    controller._on_pin_finished()
    assert len(jobs) == 1
    assert app.building
    assert events == []
    jobs.pop()()
    assert events == ["shortcut", "run", "minimize"]
    assert not app.building


def test_installer_shortcut_starts_explorer_in_output_parent(tmp_path, monkeypatch):
    output_root = tmp_path / "output"
    executable = output_root / "Setup" / "Setup.exe"
    executable.parent.mkdir(parents=True)
    executable.touch()
    validator = SimpleNamespace(
        update_build_button=lambda: pytest.fail("Installer shortcut touched the Python build button"),
        update_ui_state=lambda: pytest.fail("Installer shortcut refreshed Python-only UI"))
    app = SimpleNamespace(
        build_mode="installer", create_desktop_shortcut_after_build_enabled=True,
        current_build_paths=[], validation_controller=validator, building=False,
        minimize_after_build_enabled=False, close_after_build_enabled=False,
        run_built_app_after_build_enabled=False,
        _apply_build_mode_button_state=lambda mode: None,
        _sync_build_option_availability=lambda: None,
        installer_panel=SimpleNamespace(_render_validation=lambda: None),
    )
    controller = BuildController(app)
    captured = []
    jobs = []
    monkeypatch.setattr(controller, "_lower_builder_for_pin", lambda: None)
    monkeypatch.setattr(controller, "_restore_builder_after_pin", lambda: None)
    monkeypatch.setattr(controller, "_log_pin_stage", lambda message: None)
    monkeypatch.setattr("exe_builder.controllers.build_controller.threading.Thread",
                        lambda target, **kwargs: SimpleNamespace(start=lambda: jobs.append(target)))
    monkeypatch.setattr("exe_builder.build.desktop_shortcut.create_desktop_shortcut",
                        lambda path, **kwargs: captured.append((path, kwargs["start_folder"])))

    assert controller._create_desktop_shortcut_on_success()
    jobs.pop()()

    assert captured == [(str(executable), str(output_root))]


def test_multiple_outputs_do_not_start_shortcut(monkeypatch):
    controller = BuildController.__new__(BuildController)
    controller.app = SimpleNamespace(
        build_mode="dotnet", create_desktop_shortcut_after_build_enabled=True,
        current_build_paths=["one", "two"],
    )
    assert not controller._create_desktop_shortcut_on_success()
    controller.app.build_mode = "python"
    controller.app.validation_controller = SimpleNamespace(_run_built_app_is_available=lambda: False)
    assert not controller._create_desktop_shortcut_on_success()
