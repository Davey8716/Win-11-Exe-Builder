from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import sys
import time

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
from PySide6.QtTest import QTest

from Tests.test_workflow_improvements import window
from exe_builder.installer.setup_config import SetupConfig
from exe_builder.installer.setup_presets import capture_settings, migrate_settings, restore_settings
from exe_builder.controllers.combined_controller import file_stamp


def wait_for(predicate, seconds=10):
    deadline = time.monotonic() + seconds
    while not predicate():
        QApplication.processEvents()
        if time.monotonic() > deadline:
            diagnostics = [(w.workflow_controller.combined.phase,
                w.workflow_controller.combined.status.text(), w.building,
                w.dotnet_status_label.toPlainText(), w.workflow_controller.pending)
                for w in QApplication.topLevelWidgets() if hasattr(w, "workflow_controller")]
            pytest.fail(f"Combined workflow did not reach the expected state: {diagnostics}")
        QTest.qWait(5)
    QApplication.processEvents()


def test_combined_output_buttons_follow_selected_installer_on_disk(window, tmp_path, monkeypatch):
    from exe_builder.controllers import combined_controller

    launch = Mock()
    monkeypatch.setattr(combined_controller.os, "startfile", launch)
    window.set_build_mode("combined")
    combined = window.workflow_controller.combined
    from PySide6.QtWidgets import QListWidget
    assert not combined.findChildren(QListWidget)
    for button in (combined.run_button, combined.folder_button):
        assert not button.isHidden()
        assert not button.isEnabled()

    installer = tmp_path / "Setup.exe"
    installer.touch()
    combined.add_result("Installer", str(installer))
    assert combined.run_button.isEnabled()
    assert combined.folder_button.isEnabled()
    combined.run_button.click()
    combined.folder_button.click()
    assert [call.args for call in launch.call_args_list] == [(str(installer),), (str(tmp_path),)]

    installer.unlink()
    wait_for(lambda: not combined.run_button.isEnabled() and not combined.folder_button.isEnabled())
    installer.touch()
    wait_for(lambda: combined.run_button.isEnabled() and combined.folder_button.isEnabled())


def configure(window, tmp_path, monkeypatch, mode="python", batch=False, fail_application=False):
    window.close_after_build.setChecked(False)
    from exe_builder.controllers import build_controller, dotnet_publish_controller, combined_controller
    from exe_builder.installer.build_setup import BuildThread
    monkeypatch.setattr("exe_builder.installer.validation.probe_python", lambda path: "3.14.0")
    monkeypatch.setattr(combined_controller.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr=""))
    project = tmp_path / "project"
    project.mkdir()
    output = tmp_path / "applications"
    output.mkdir()
    source = project / ("main.py" if mode == "python" else "App.csproj")
    source.write_text("print('test')" if mode == "python" else '<Project Sdk="Microsoft.NET.Sdk"/>')
    window.set_build_mode(mode)
    if mode == "python":
        window.python_interpreter_path = sys.executable
        window.python_entry_input.set_display_path(sys.executable)
        window.script_path_input.set_display_path(str(source))
        window.entry_script = str(source)
        window.project_root = str(project)
        window.output_path_input.set_display_path(str(output))
        window.python_automatic_name.setChecked(False)
        window.exe_name_input.setText("App")
        dropdown = window.date_time_dropdown
    else:
        window.dotnet_project_input.set_display_path(str(source))
        window.dotnet_output_input.set_display_path(str(output))
        window.dotnet_automatic_name.setChecked(False)
        window.dotnet_name_input.setText("App")
        dropdown = window.dotnet_date_time_dropdown
    if batch:
        from exe_builder.build.datetime_build_options import ISO_MASS_DATETIME_BUILD_SENTINEL
        dropdown.setCurrentIndex(dropdown.findData(ISO_MASS_DATETIME_BUILD_SENTINEL))
    panel = window.installer_panel
    panel.compiler_page.python_input.setText(sys.executable)
    panel.info_page.name_input.setText("My product")
    panel.info_page.version_input.setText("1.2")
    panel.compiler_page.output_folder_input.setText(str(tmp_path))
    panel.compiler_page.filename_input.setText("AppSetup")
    events = []

    def create_application(target):
        target.mkdir(parents=True, exist_ok=True)
        (target / (target.name + ".exe")).write_bytes(b"MZapplication")
        (target / "_internal").mkdir()
        (target / "_internal" / "dependency.dll").write_bytes(b"dependency")
        events.append(("application", str(target)))

    def python_build(worker):
        args = dict(arg[2:].split("=", 1) for arg in worker.cmd if arg.startswith("--") and "=" in arg)
        create_application(Path(args["distpath"]) / args["name"])
        worker.finished.emit(1 if fail_application else 0, "", "simulated failure" if fail_application else "")

    def dotnet_build(worker):
        create_application(Path(worker.command[worker.command.index("-o") + 1]))
        worker.finished.emit(1 if fail_application else 0, "simulated failure" if fail_application else "")

    def installer_build(worker):
        worker.config.validate()
        if worker.output_guard:
            worker.output_guard()
        destinations = {destination for _, destination in worker.config.collect_files()}
        assert "_internal/dependency.dll" in destinations
        events.append(("installer", worker.config))
        worker.config.output.parent.mkdir(parents=True, exist_ok=True)
        worker.config.output.write_bytes(b"MZsetup")
        return worker.config.output

    monkeypatch.setattr(build_controller.BuildWorker, "run", python_build)
    monkeypatch.setattr(dotnet_publish_controller.DotnetPublishWorker, "run", dotnet_build)
    monkeypatch.setattr(BuildThread, "build", installer_build)
    window.set_build_mode("combined")
    combined = window.workflow_controller.combined
    combined.refresh()
    wait_for(lambda: not combined.pending_check)
    assert combined.checked == combined.context, combined.failure
    assert combined.start.isEnabled()
    return combined, events


@pytest.mark.parametrize("mode", ["python", "dotnet"])
@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("after_build", ["none", "close", "minimize"])
def test_build_both_compiles_application_then_every_installer(window, tmp_path, monkeypatch, mode, batch, after_build):
    combined, events = configure(window, tmp_path, monkeypatch, mode, batch)
    close_after = after_build == "close"
    window.close_after_build.setChecked(close_after)
    window.minimize_after_build.setChecked(after_build == "minimize")
    closes = []
    minimizes = []
    original_close_app = window.close_app
    original_minimize = window.showMinimized

    def minimize():
        assert not combined.active
        assert not window.building
        assert not window.installer_panel.finish_page.busy
        assert len(combined.outputs) == (2 if batch else 1)
        minimizes.append(True)
        original_minimize()

    def close_app():
        assert not combined.active
        assert not window.building
        assert not window.installer_panel.finish_page.busy
        assert len(combined.outputs) == (2 if batch else 1)
        closes.append(True)
        original_close_app()

    monkeypatch.setattr(window, "close_app", close_app)
    monkeypatch.setattr(window, "showMinimized", minimize)
    monkeypatch.setattr(window, "_confirm_manual_close", lambda: pytest.fail("Automatic close prompted for confirmation"))
    combined.start_or_cancel()
    assert all(frame.isHidden() for frame in combined.configuration_cards)
    assert not combined.details.isHidden()
    assert combined.details.maximumHeight() > 110
    wait_for(lambda: not combined.active)
    assert combined.status.text().startswith("Complete"), combined.status.text()
    expected = 2 if batch else 1
    assert len(combined.outputs) == expected
    assert [kind for kind, _ in events] == ["application"] * expected + ["installer"] * expected
    assert len(set(combined.outputs)) == expected
    assert all(Path(path).read_bytes() == b"MZsetup" for path in combined.outputs)
    for kind, config in events:
        if kind == "installer":
            application_folder = Path(config.executable).parent
            assert config.output.parent.parent == application_folder.with_name(application_folder.name + " Installer")
            assert config.output.parent.name == config.filename
    assert window.installer_panel.compiler_page.output_folder_input.text() == str(tmp_path)
    assert window.build_mode == "combined"
    assert window._is_closing == close_after
    assert not window.building
    assert len(closes) == int(close_after)
    assert len(minimizes) == int(after_build == "minimize")
    assert window.isMinimized() == (after_build == "minimize")
    assert all(config.name == "My product" and config.version == "1.2" for kind, config in events if kind == "installer")
    assert not hasattr(window.installer_panel.files_page, "use_combined_build")


@pytest.mark.parametrize("mode", ["python", "dotnet"])
def test_combined_readiness_does_not_create_installer_folder(window, tmp_path, monkeypatch, mode):
    combined, _ = configure(window, tmp_path, monkeypatch, mode)
    plans = combined.plan_outputs(combined.context, __import__("datetime").datetime.now())
    assert all(not config.output.parent.exists() for _, _, config in plans)


def test_combined_readiness_probes_existing_ancestor_for_nested_installer_output(
        window, tmp_path, monkeypatch):
    from exe_builder.controllers import combined_controller

    combined, _ = configure(window, tmp_path, monkeypatch)
    plans = combined.plan_outputs(combined.context, __import__("datetime").datetime.now())
    planned_parent = plans[0][2].output.parent
    assert not planned_parent.exists()
    assert not planned_parent.parent.exists()

    # Readiness must probe the existing application output root without
    # creating the planned installer folder or its setup-name subfolder.
    combined.refresh()
    wait_for(lambda: not combined.pending_check)
    assert combined.checked == combined.context, combined.failure
    assert not planned_parent.exists()
    assert not planned_parent.parent.exists()


def test_combined_installer_readiness_error_is_shown_once(window, tmp_path, monkeypatch):
    combined, _ = configure(window, tmp_path, monkeypatch)
    message = "No such file or directory: missing installer temp path"
    combined.failure = message
    combined.checked = None
    combined.refresh()
    assert combined.installer_status.text() == message
    assert message not in combined.status.text()


@pytest.mark.parametrize("mode", ["python", "dotnet"])
def test_combined_rejects_file_at_installer_folder(window, tmp_path, monkeypatch, mode):
    combined, _ = configure(window, tmp_path, monkeypatch, mode)
    folder = combined.plan_outputs(combined.context, __import__("datetime").datetime.now())[0][2].output.parent
    folder.parent.mkdir(parents=True)
    folder.write_bytes(b"keep this file")
    combined.context = None
    combined.refresh()
    wait_for(lambda: not combined.pending_check)
    assert not combined.start.isEnabled()
    assert folder.read_bytes() == b"keep this file"


def test_combined_reuses_installer_folder_and_opens_it(window, tmp_path, monkeypatch):
    from exe_builder.controllers import combined_controller
    combined, _ = configure(window, tmp_path, monkeypatch)
    output = combined.plan_outputs(combined.context, __import__("datetime").datetime.now())[0][2].output
    output.parent.mkdir(parents=True)
    unrelated = output.parent / "notes.txt"
    unrelated.write_text("keep")
    output.write_bytes(b"old setup")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    launch = Mock()
    monkeypatch.setattr(combined_controller.os, "startfile", launch)
    combined.start_or_cancel()
    wait_for(lambda: not combined.active)
    assert combined.status.text().startswith("Complete"), combined.status.text()
    assert output.read_bytes() == b"MZsetup"
    assert unrelated.read_text() == "keep"
    combined.folder_button.click()
    combined.run_button.click()
    assert [call.args for call in launch.call_args_list] == [(str(output.parent),), (str(output),)]


def test_standalone_installer_automatic_close_runs_normal_shutdown(window, monkeypatch):
    window.set_build_mode("installer")
    window.close_after_build.setChecked(True)
    window.suppress_exit_dialogue_enabled = False
    monkeypatch.setattr(window, "_confirm_manual_close",
                        lambda: pytest.fail("Automatic close prompted for confirmation"))
    page = window.installer_panel.finish_page
    page.worker = Mock()
    page.worker.isRunning.return_value = True
    window.installer_panel.on_build_busy(True)
    page.on_success("Setup.exe")
    assert not window._is_closing
    page.worker.isRunning.return_value = False
    page.on_stopped()
    assert window._is_closing
    assert not window.building
    assert not window.installer_panel.refresh_timer.isActive()
    assert not window.workflow_controller.timer.isActive()


def test_standalone_installer_minimizes_only_after_worker_stops(window, monkeypatch):
    window.set_build_mode("installer")
    window.minimize_after_build.setChecked(True)
    page = window.installer_panel.finish_page
    page.worker = Mock()
    page.worker.isRunning.return_value = True
    window.installer_panel.on_build_busy(True)
    page.on_success("Setup.exe")
    assert not window.isMinimized()
    monkeypatch.setattr(window, "close_app", lambda: pytest.fail("Minimize closed the app"))
    page.worker.isRunning.return_value = False
    page.on_stopped()
    assert window.isMinimized()
    assert not window.building
    assert not window._is_closing


def test_loading_conflicting_window_actions_matches_visible_toggle(window):
    window.state_ctrl._write(window.state_ctrl.preferences_file_path(), {
        "build_mode": "installer",
        "close_after_build_enabled": True,
        "minimize_after_build_enabled": True,
    })
    window.state_ctrl.load_state()
    assert window.close_after_build.isChecked()
    assert not window.minimize_after_build.isChecked()
    assert not window.minimize_after_build_enabled
    window.close_after_build.setChecked(False)
    assert not window.minimize_after_build_enabled


@pytest.mark.parametrize("closing_flag", ["_installer_close_pending", "_is_closing"])
def test_combined_does_not_minimize_during_close(window, monkeypatch, closing_flag):
    window.set_build_mode("combined")
    window.minimize_after_build.setChecked(True)
    monkeypatch.setattr(window, "showMinimized", lambda: pytest.fail("Closing app minimized"))
    setattr(window, closing_flag, True)
    try:
        window.workflow_controller.combined.complete("Complete", success=True)
    finally:
        setattr(window, closing_flag, False)


@pytest.mark.parametrize("custom_folders", [False, True])
def test_build_both_resolves_pending_application_and_folder_names(window, tmp_path, monkeypatch, custom_folders):
    combined, events = configure(window, tmp_path, monkeypatch, batch=True)
    panel = window.installer_panel
    panel.info_page.sync_exe_name.setChecked(True)
    panel.compiler_page.sync_exe_name.setChecked(True)
    panel.shortcuts_page.no_start_menu_folder.setChecked(False)
    if custom_folders:
        for page in (panel.folder_page, panel.shortcuts_page):
            page.folder_input.setText("Custom Folder")
            page.mark_folder_edited("Custom Folder")
    assert not panel.info_page.name_input.text()
    combined.refresh()
    wait_for(lambda: combined.start.isEnabled())
    combined.start_or_cancel()
    wait_for(lambda: not combined.active)
    assert combined.status.text().startswith("Complete"), combined.status.text()
    configs = [config for kind, config in events if kind == "installer"]
    assert len(configs) == 2
    assert panel.info_page.name_input.text() == Path(configs[-1].executable).stem
    assert not panel.info_page.name_input.placeholderText()
    for config in configs:
        name = Path(config.executable).stem
        assert config.name == name
        assert config.folder == ("Custom Folder" if custom_folders else name)
        assert config.shortcuts["folder"] == ("Custom Folder" if custom_folders else name)
        assert config.filename == name + "_Setup"
        assert config.manifest()["name"] == name


def test_build_both_overrides_manual_application_selection(window, tmp_path, monkeypatch):
    combined, events = configure(window, tmp_path, monkeypatch)
    panel = window.installer_panel
    manual = str(tmp_path / "old-application.exe")
    panel.files_page.executable_input.setText(manual)
    panel.files_page.add_paths([str(tmp_path / "old-supporting-file.dll")], "file")
    combined.refresh()
    wait_for(lambda: combined.start.isEnabled())
    combined.start_or_cancel()
    wait_for(lambda: not combined.active)
    assert combined.status.text().startswith("Complete"), combined.status.text()
    configs = [config for kind, config in events if kind == "installer"]
    assert len(configs) == 1
    assert configs[0].executable != manual
    assert Path(configs[0].executable).is_file()
    assert all("old-supporting-file" not in path for _, path in configs[0].files)
    assert panel.files_page.executable_input.text() == manual


def test_missing_configuration_disables_build_both(window):
    window.set_build_mode("combined")
    page = window.workflow_controller.combined
    page.refresh()
    assert not page.start.isEnabled()
    assert "Configure" in page.application_status.text()
    for mode_page in (window.python_mode_page, window.dotnet_mode_page):
        assert not any("Create Installer" in button.text() for button in mode_page.findChildren(QPushButton))


@pytest.mark.parametrize("mode", ["python", "dotnet"])
def test_combined_summary_shows_planned_outputs_and_settings(window, tmp_path, monkeypatch, mode):
    combined, _ = configure(window, tmp_path, monkeypatch, mode, batch=True)
    plans = combined.plan_outputs(combined.context, __import__("datetime").datetime.now())
    application = combined.application_summary.toHtml()
    installer = combined.installer_summary.toHtml()
    from html import escape
    from exe_builder.ui.styles import Colors, qcolor_name
    for name, target, config in plans:
        for path, summary in ((Path(target) / (name + ".exe"), application), (config.output, installer)):
            assert f'<span style="color: {qcolor_name(Colors.SUCCESS)};">{escape(str(path))}</span>' in summary
    assert "EXE outputs (2, preview):" in application
    assert ("Python interpreter:" if mode == "python" else "Runtime:") in application
    assert "Install location:" in installer
    assert "Version: 1.2" in installer
    assert "Newly built EXE and all files" in installer
    assert combined.status.text() == "Ready to build the EXE, then its installer."


@pytest.mark.parametrize("location", [0, 1, 2])
def test_summary_path_colours_and_literal_text(window, tmp_path, location):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextDocument
    from exe_builder.ui.styles import Colors

    combined = window.workflow_controller.combined
    source = str(tmp_path / "Long folder & <source>" / "main.py")
    icon = str(tmp_path / "Icon & <app>.ico")
    license_path = str(tmp_path / "Terms & <conditions>.txt")
    config = SetupConfig(name="Product & <name>", version="1.0", executable="",
        publisher="Publisher & <company>", location=location,
        custom_location=str(tmp_path / "Install & <custom>"), folder="App & <folder>",
        documents={"license": license_path}, build_python=sys.executable,
        output_folder=str(tmp_path), filename="Setup & <preview>",
        shortcuts={"no_folder": False, "folder": "Menu & <folder>"})
    values = {"icon": icon, "interpreter": sys.executable}
    combined.update_summary(("python", values, config, None, None), source)

    def check(label, green, white):
        from PySide6.QtWidgets import QScrollArea
        assert isinstance(label, QScrollArea)
        assert label.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
        doc = label.document()
        for value, colour in [(v, Colors.SUCCESS) for v in green] + [(v, Colors.WHITE) for v in white]:
            cursor = doc.find(value)
            assert not cursor.isNull(), (value, doc.toPlainText())
            assert cursor.charFormat().foreground().color() == colour, value
        return doc.toPlainText()

    plain = check(combined.application_summary,
        [source, icon, sys.executable], ["Entry script:", "Console: Visible", "EXE output: Not configured"])
    assert "Entry script:\n" + source in plain
    destination = str(Path(config.custom_location) / config.folder) if location == 2 else config.folder
    check(combined.installer_summary,
        [destination, license_path, sys.executable, str(config.output), "Menu & <folder>"],
        ["Application: Product & <name>", "Publisher: Publisher & <company>", "Install location:"]
        + (["Program Files" if location == 0 else "Current user's application folder"] if location != 2 else []))
    combined.update_summary(("python", {}, replace(config, documents={}, build_python=""), None, None), "")
    check(combined.application_summary, [], ["Entry script: Not configured", "Icon: Default", "Python interpreter: Not configured"])
    check(combined.installer_summary, [], ["License: None", "Installer Python: Not configured"])


@pytest.mark.parametrize("after_build", ["close", "minimize"])
def test_application_failure_never_starts_installer(window, tmp_path, monkeypatch, after_build):
    combined, events = configure(window, tmp_path, monkeypatch, fail_application=True)
    window.close_after_build.setChecked(after_build == "close")
    window.minimize_after_build.setChecked(after_build == "minimize")
    closes = []
    monkeypatch.setattr(window, "close_app", lambda: closes.append(True))
    monkeypatch.setattr(window, "showMinimized", lambda: pytest.fail("Failed build minimized"))
    combined.start_or_cancel()
    wait_for(lambda: not combined.active)
    assert "failed" in combined.status.text().lower()
    assert not combined.outputs
    assert not closes
    assert not any(kind == "installer" for kind, _ in events)


def test_upfront_overwrite_cancellation_does_not_compile(window, tmp_path, monkeypatch):
    combined, events = configure(window, tmp_path, monkeypatch)
    target = combined.plan_outputs(combined.context, __import__("datetime").datetime.now())[0][2].output
    target.parent.mkdir(parents=True)
    target.write_bytes(b"previous installer")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
    combined.start_or_cancel()
    assert not combined.active
    assert not events
    assert target.read_bytes() == b"previous installer"


def test_output_guard_detects_changed_destination(window, tmp_path, monkeypatch):
    combined, _ = configure(window, tmp_path, monkeypatch)
    output = tmp_path / "setup.exe"
    combined.approvals = {str(output): file_stamp(output)}
    output.write_bytes(b"someone else's output")
    with pytest.raises(ValueError, match="changed after approval"):
        combined.guard_output(output)
    assert output.read_bytes() == b"someone else's output"


def test_future_application_configuration_is_not_a_standalone_build(window):
    panel = window.installer_panel
    settings = capture_settings(panel)
    assert "files_page.use_combined_build" not in settings
    for legacy_value in (False, True):
        legacy = dict(settings, **{"files_page.use_combined_build": legacy_value})
        assert "files_page.use_combined_build" not in migrate_settings(legacy)
        restore_settings(panel, legacy)
        assert not SetupConfig.from_window(panel).application_from_combined
        assert panel.files_page.executable_input.isEnabled()
    config = replace(SetupConfig.from_window(panel), application_from_combined=True)
    from exe_builder.installer.build_setup import BuildThread
    with pytest.raises(ValueError, match="Build Both"):
        BuildThread(config).build()


def test_combined_page_and_language_are_restored(window):
    window.set_build_mode("dotnet")
    window.set_build_mode("combined")
    reopened = type(window)()
    try:
        assert reopened.build_mode == "combined"
        assert reopened.workflow_controller.combined.mode == "dotnet"
    finally:
        reopened.suppress_exit_dialogue_enabled = True
        reopened.close()


@pytest.mark.parametrize("mode", ["python", "dotnet"])
@pytest.mark.parametrize("after_build", ["close", "minimize"])
def test_cancel_during_application_never_builds_installer(window, tmp_path, monkeypatch, mode, after_build):
    import time
    from exe_builder.controllers.build_controller import BuildWorker
    from exe_builder.controllers.dotnet_publish_controller import DotnetPublishWorker
    combined, events = configure(window, tmp_path, monkeypatch, mode)
    window.close_after_build.setChecked(after_build == "close")
    window.minimize_after_build.setChecked(after_build == "minimize")
    closes = []
    monkeypatch.setattr(window, "close_app", lambda: closes.append(True))
    monkeypatch.setattr(window, "showMinimized", lambda: pytest.fail("Cancelled build minimized"))

    def wait_for_cancel(worker):
        while not worker.cancel_requested.is_set():
            time.sleep(.005)
        if isinstance(worker, BuildWorker):
            worker.finished.emit(-1, "", "Cancelled")
        else:
            worker.finished.emit(-1, "Cancelled")

    monkeypatch.setattr(BuildWorker if mode == "python" else DotnetPublishWorker, "run", wait_for_cancel)
    combined.start_or_cancel()
    try:
        assert combined.progress.maximum() == 100
        assert combined.application_progress_timer.isActive()
        assert "estimated" in combined.progress.format()
        combined.advance_application_progress()
        assert combined.progress.value() == 1
        for _ in range(100):
            combined.advance_application_progress()
        assert combined.progress.value() == 95
        assert not combined.application_progress_timer.isActive()
    finally:
        combined.cancel()
    wait_for(lambda: not combined.active)
    assert not combined.application_progress_timer.isActive()
    assert combined.progress.format() == "%p%"
    assert "cancelled" in combined.status.text().lower()
    assert not events
    assert not window.building
    assert not closes


@pytest.mark.parametrize("after_build", ["close", "minimize"])
def test_cancel_during_installer_keeps_previous_setup(window, tmp_path, monkeypatch, after_build):
    from exe_builder.installer.build_setup import BuildThread, BuildCancelled
    combined, _ = configure(window, tmp_path, monkeypatch)
    window.close_after_build.setChecked(after_build == "close")
    window.minimize_after_build.setChecked(after_build == "minimize")
    closes = []
    monkeypatch.setattr(window, "close_app", lambda: closes.append(True))
    monkeypatch.setattr(window, "showMinimized", lambda: pytest.fail("Cancelled installer minimized"))
    target = combined.plan_outputs(combined.context, __import__("datetime").datetime.now())[0][2].output
    target.parent.mkdir(parents=True)
    target.write_bytes(b"previous installer")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)

    def wait_for_cancel(worker):
        while not worker.stop_requested.is_set():
            time.sleep(.005)
        raise BuildCancelled()

    monkeypatch.setattr(BuildThread, "build", wait_for_cancel)
    combined.start_or_cancel()
    wait_for(lambda: window.installer_panel.finish_page.busy)
    combined.cancel()
    wait_for(lambda: not combined.active)
    assert target.read_bytes() == b"previous installer"
    assert "cancelled" in combined.status.text().lower()
    assert not closes


@pytest.mark.parametrize("after_build", ["close", "minimize"])
def test_later_installer_failure_preserves_completed_outputs(window, tmp_path, monkeypatch, after_build):
    from exe_builder.installer.build_setup import BuildThread
    combined, events = configure(window, tmp_path, monkeypatch, batch=True)
    window.close_after_build.setChecked(after_build == "close")
    window.minimize_after_build.setChecked(after_build == "minimize")
    closes = []
    monkeypatch.setattr(window, "close_app", lambda: closes.append(True))
    monkeypatch.setattr(window, "showMinimized", lambda: pytest.fail("Failed installer minimized"))
    original = BuildThread.build
    attempts = []

    def fail_second(worker):
        attempts.append(worker.config.output)
        if len(attempts) == 2:
            raise ValueError("Simulated installer failure")
        return original(worker)

    monkeypatch.setattr(BuildThread, "build", fail_second)
    combined.start_or_cancel()
    wait_for(lambda: not combined.active)
    assert "failure" in combined.status.text().lower()
    assert len(combined.outputs) == 1
    assert not closes
    assert Path(combined.outputs[0]).read_bytes() == b"MZsetup"
    assert len([kind for kind, _ in events if kind == "application"]) == 2



def test_combined_logs_fill_space_and_configuration_can_return(window, tmp_path, monkeypatch):
    combined, _ = configure(window, tmp_path, monkeypatch)
    window.show()
    combined.show_build_logs()
    combined.details.appendPlainText("Building application...")
    QApplication.processEvents()
    assert all(frame.isHidden() for frame in combined.configuration_cards)
    assert combined.details.height() > 200
    combined.grab().save(str(tmp_path / "combined-build-logs.png"))
    combined.show_configuration()
    QApplication.processEvents()
    assert all(not frame.isHidden() for frame in combined.configuration_cards)
    assert combined.details.isHidden()


@pytest.mark.parametrize("mode", ["python", "dotnet"])
def test_combined_summary_frames_scroll_with_actions_visible(window, tmp_path, monkeypatch, mode):
    from PySide6.QtGui import QTextDocument

    combined, _ = configure(window, tmp_path, monkeypatch, mode, batch=True)
    window.show()
    QApplication.processEvents()
    for summary in (combined.application_summary, combined.installer_summary):
        assert summary.verticalScrollBar().maximum() > 0
        assert summary.horizontalScrollBar().maximum() == 0
        assert all(label.width() == 205 for label, _ in summary.rows)
        assert all("background-color:" in value.styleSheet() for _, value in summary.rows)
        output = next(value for label, value in summary.rows if label.text() == "Output 1")
        document = QTextDocument()
        document.setHtml(output.text())
        assert document.toPlainText().endswith(".exe")
        summary.verticalScrollBar().setValue(50)
    combined.refresh()
    QApplication.processEvents()
    assert combined.application_summary.verticalScrollBar().value() == 50
    assert combined.installer_summary.verticalScrollBar().value() == 50
    for button in (combined.configure_exe, combined.configure_installer, combined.start):
        assert button.isVisible()
        assert combined.rect().contains(button.mapTo(combined, button.rect().bottomRight()))
    combined.grab().save(str(tmp_path / "combined-summary-rows.png"))


@pytest.mark.parametrize("mode", ["python", "dotnet"])
def test_combined_path_clicks_open_explorer_for_each_output(window, tmp_path, monkeypatch, mode):
    from PySide6.QtCore import Qt
    from exe_builder.controllers import ui_handlers
    from exe_builder.ui.clickable_path_label import ClickablePathLabel

    combined, _ = configure(window, tmp_path, monkeypatch, mode, batch=True)
    outputs = [value for summary in (combined.application_summary, combined.installer_summary)
               for label, value in summary.rows if label.text().startswith("Output ")]
    assert len(outputs) == 4
    for value in outputs:
        assert isinstance(value, ClickablePathLabel)
        path = Path(value.path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZ")
    combined.update_summary(combined.context, combined.configuration()[1])
    commands = []
    with monkeypatch.context() as click:
        click.setattr(ui_handlers.subprocess, "Popen", lambda command: commands.append(command))
        click.setattr(ui_handlers, "QTimer", SimpleNamespace(singleShot=lambda *args: None))
        for summary in (combined.application_summary, combined.installer_summary):
            for label, value in summary.rows:
                if label.text().startswith("Output "):
                    assert value.cursor().shape() == Qt.PointingHandCursor
                    QTest.mouseClick(value, Qt.LeftButton)
    assert commands == [["explorer.exe", "/select,", value.path()] for value in outputs]
