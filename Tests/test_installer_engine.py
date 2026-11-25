r"""Core tests plus opt-in Windows packaging and isolated installation checks.

Run: python -m pytest Tests/test_installer_engine.py
Integration: python -m Tests.test_installer_engine --integration
Integration files and shortcuts stay in test-temp/ii. A unique HKCU uninstall
entry is created and removed; no application is launched and no UAC is requested.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import zipfile
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QStandardPaths

from exe_builder.installer.build_setup import BuildCancelled, BuildThread
import exe_builder.installer.installer_runtime as runtime
from exe_builder.installer.payload import decode_payload, encode_payload
from exe_builder.installer.setup_config import SetupConfig, safe_relative


ROOT = Path(__file__).resolve().parents[1] / "exe_builder" / "installer"
APP = QApplication.instance() or QApplication([])


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.exe = self.root / "App.exe"
        self.exe.write_bytes(b"MZfixture")
        self.config = SetupConfig("Fixture", "1.0", str(self.exe), folder="Fixture")

    def test_setup_mutex_is_per_product_and_duplicate_handle_is_closed(self):
        kernel = MagicMock()
        kernel.CreateMutexW.side_effect = [101, 202, 303]
        with patch.object(runtime.ctypes, "WinDLL", return_value=kernel), \
                patch.object(runtime.ctypes, "get_last_error", side_effect=[0, 183, 0]):
            first = runtime.acquire_single_instance("product-one")
            duplicate = runtime.acquire_single_instance("product-one")
            other_product = runtime.acquire_single_instance("product-two")

        self.assertEqual(first, 101)
        self.assertIsNone(duplicate)
        self.assertEqual(other_product, 303)
        first_name = kernel.CreateMutexW.call_args_list[0].args[2]
        duplicate_name = kernel.CreateMutexW.call_args_list[1].args[2]
        other_name = kernel.CreateMutexW.call_args_list[2].args[2]
        self.assertEqual(first_name, duplicate_name)
        self.assertNotEqual(first_name, other_name)
        kernel.CloseHandle.assert_called_once_with(202)

    def test_duplicate_setup_exits_before_creating_qt_application(self):
        with patch.object(Path, "read_text", return_value='{"app_id":"fixture"}'), \
                patch.object(runtime, "acquire_single_instance", return_value=None), \
                patch.object(runtime, "QApplication") as application, \
                patch.object(runtime, "InstallerWizard") as wizard:
            self.assertEqual(runtime.main(), 0)
        application.assert_not_called()
        wizard.assert_not_called()

    def test_setup_mutex_is_released_after_event_loop(self):
        handle = 999
        fake_app = MagicMock()
        fake_app.exec.return_value = 0
        with patch.object(Path, "read_text", return_value='{"app_id":"fixture"}'), \
                patch.object(runtime, "acquire_single_instance", return_value=handle), \
                patch.object(runtime, "release_single_instance") as release, \
                patch.object(runtime, "QApplication", return_value=fake_app), \
                patch.object(runtime, "configure_installer_theme"), \
                patch.object(runtime, "InstallerWizard") as wizard:
            self.assertEqual(runtime.main(), 0)
        wizard.assert_called_once_with({"app_id": "fixture"})
        release.assert_called_once_with(handle)
        self.assertIsNone(runtime.INSTANCE_MUTEX)

    def test_worker_result_file_exists_before_launch_and_is_reset_on_retry(self):
        script = self.root / "worker.ps1"
        script.write_text("# fixture", encoding="utf-8")
        result = self.root / "result.json"
        job = {"result": str(result)}

        def complete(*args, **kwargs):
            self.assertTrue(result.is_file())
            self.assertEqual(result.read_bytes(), b"")
            result.write_text('{"success":true}', encoding="utf-8")
            return subprocess.CompletedProcess(args, 0)

        with patch.object(runtime.subprocess, "run", side_effect=complete):
            runtime.run_worker(script, job, self.root, False)
            runtime.run_worker(script, job, self.root, False)

    def test_worker_result_failures(self):
        script = self.root / "worker.ps1"
        script.write_text("# fixture", encoding="utf-8")
        result = self.root / "result.json"
        cases = [
            ("", 0, "No result was returned"),
            ("", 1, "PowerShell failed"),
            ('{"success":false,"error":"Copy failed"}', 0, "Copy failed"),
            ("broken json", 0, "invalid result"),
            ('{"success":"true"}', 0, "invalid result"),
            ('{"success":false}', 0, "invalid result"),
            ("[]", 0, "invalid result"),
        ]
        for contents, code, message in cases:
            with self.subTest(contents=contents, code=code):
                def complete(*args, **kwargs):
                    result.write_text(contents, encoding="utf-8")
                    return subprocess.CompletedProcess(args, code, stderr=b"PowerShell failed")

                with patch.object(runtime.subprocess, "run", side_effect=complete):
                    with self.assertRaisesRegex(RuntimeError, message):
                        runtime.run_worker(script, {"result": str(result)}, self.root, False)

    def test_worker_progress_is_readable_during_elevation_and_reset_on_retry(self):
        import threading
        script = self.root / "worker.ps1"
        script.write_text("# fixture", encoding="utf-8")
        job = {"result": str(self.root / "result.json")}
        for admin in (False, True):
            values = []
            observed = threading.Event()

            def progress(value):
                values.append(value)
                if value == 60:
                    observed.set()

            def complete(script, snapshot, directory, elevated):
                self.assertEqual(elevated, admin)
                path = Path(snapshot["progress"])
                self.assertEqual(path.read_text(), "20")
                path.write_text("60")
                self.assertTrue(observed.wait(2), "Progress was not reported while installing")
                path.write_text("98")

            with patch.object(runtime, "_run_worker", side_effect=complete):
                runtime.run_worker(script, job, self.root, admin, progress)
            self.assertEqual(values[-1], 98)
            self.assertEqual(values, sorted(set(values)))
            self.assertNotIn(100, values)

    def test_install_worker_reports_progress_for_real_file_installation(self):
        # Redirect metadata and registry checks to this temporary fixture, and
        # disable shortcuts and uninstall registration. No system changes.
        metadata = self.root / "metadata"
        script = (ROOT / "install_worker.ps1").read_text(encoding="utf-8")
        script = script.replace(
            "Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'EXE Setup Builder'",
            runtime.ps_quote(metadata))
        script = script.replace(
            '"HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\EXESetup-$id"',
            runtime.ps_quote(self.root / "unused-registry"))
        script_path = self.root / "worker.ps1"
        script_path.write_text(script, encoding="utf-8")
        manifest = self.config.manifest()
        manifest.update(uninstaller=dict(enabled=False, register=False, shortcut=False),
                        shortcuts=dict(no_folder=False, desktop=False),
                        files={"App.exe": hashlib.sha256(self.exe.read_bytes()).hexdigest()})
        archive = self.root / "files.zip"
        with zipfile.ZipFile(archive, "w") as package:
            package.write(self.exe, "App.exe")
        destination = self.root / "installed"
        job = dict(manifest=manifest, destination=str(destination), mode="lowest",
                   skip_start=True, desktop=False, user_programs=str(self.root / "menu"),
                   archive=str(archive), archive_hash=hashlib.sha256(archive.read_bytes()).hexdigest(),
                   result=str(self.root / "result.json"))
        values = []
        runtime.run_worker(script_path, job, self.root, False, values.append)
        self.assertEqual((destination / "App.exe").read_bytes(), self.exe.read_bytes())
        self.assertEqual(values, sorted(set(values)))
        self.assertEqual(values[-1], 98)

        # Ask the real worker to stop after it has written the replacement and record.
        import threading
        cancellation = threading.Event()
        previous = b"previous application"
        (destination / "App.exe").write_bytes(previous)
        manifest["app_id"] = str(uuid.uuid4())
        script_path.write_text(script.replace(
            "Report-Progress 98",
            "Report-Progress 98\n"
            "    for ($i = 0; $i -lt 50; $i++) { Check-Cancellation; Start-Sleep -Milliseconds 100 }"),
            encoding="utf-8")

        def cancel_at_commit(value):
            if value == 98:
                cancellation.set()

        with self.assertRaises(runtime.InstallationCancelled):
            runtime.run_worker(script_path, job, self.root, False, cancel_at_commit, cancellation=cancellation)
        self.assertEqual((destination / "App.exe").read_bytes(), previous)
        self.assertFalse((metadata / manifest["app_id"] / "install.json").exists())

    def test_file_mapping_conflicts_links_and_output_protection(self):
        assets = self.root / "assets"
        assets.mkdir()
        (assets / "hello.txt").write_text("hello")
        self.config.files = [("file", str(self.exe)), ("folder", str(assets))]
        self.assertEqual([p for _, p in self.config.collect_files()], ["App.exe", "assets/hello.txt"])
        other = self.root / "other"
        other.mkdir()
        (other / "app.EXE").write_bytes(b"other")
        self.config.files.append(("file", str(other / "app.EXE")))
        with self.assertRaisesRegex(ValueError, "Two files"):
            self.config.validate()
        self.config.files = []
        self.config.output_folder = str(self.root)
        self.config.filename = "App"
        self.config.output.parent.mkdir(parents=True, exist_ok=True)
        self.exe = self.config.output
        self.exe.write_bytes(b"MZfixture")
        self.config.executable = str(self.exe)
        with self.assertRaisesRegex(ValueError, "replace"):
            self.config.validate()

    def test_invalid_paths_and_names(self):
        for path in ("../escape", "C:/escape", "a/../../escape", "file:stream", "CON", "a./b", "/absolute"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_relative(path)
        self.config.folder = ".."
        with self.assertRaises(ValueError):
            self.config.validate()
        self.config.folder = "Fixture"
        self.config.location = 2
        self.config.custom_location = "relative"
        with self.assertRaises(ValueError):
            self.config.validate()

    def test_payload_password_encryption_and_tampering(self):
        original = b"application bytes" * 500
        for encrypted in (False, True):
            data, security = encode_payload(original, " pass word ", encrypted)
            self.assertEqual(decode_payload(data, security, " pass word "), original)
            self.assertNotIn("pass word", json.dumps(security))
            with self.assertRaises(ValueError):
                decode_payload(data, security, "wrong")
            if encrypted:
                with self.assertRaises(ValueError):
                    decode_payload(data[:-1] + bytes([data[-1] ^ 1]), security, " pass word ")
        data, security = encode_payload(original)
        self.assertEqual(decode_payload(data, security), original)

    def test_archive_rejects_traversal_duplicates_and_corruption(self):
        def archive(entries):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as z:
                for name, contents in entries:
                    z.writestr(name, contents)
            return stream.getvalue()
        manifest = {"files": {"App.exe": hashlib.sha256(b"data").hexdigest()}}
        runtime.validate_archive(archive([("App.exe", b"data")]), manifest)
        for entries in ([('../escape', b'data')], [('App.exe', b'wrong')],
                        [('App.exe', b'data'), ('APP.EXE', b'data')], []):
            with self.assertRaises(ValueError):
                runtime.validate_archive(archive(entries), manifest)


    def test_cancel_before_packaging_does_not_publish(self):
        worker = BuildThread(self.config)
        worker.cancel()
        with self.assertRaises(BuildCancelled):
            worker.build()
        self.assertFalse(self.config.output.exists())

    def test_build_progress_tracks_both_compilers_and_successful_publish(self):
        self.config.output_folder = str(self.root)
        for include_uninstaller in (False, True):
            with self.subTest(uninstaller=include_uninstaller):
                self.config.uninstaller["enabled"] = include_uninstaller
                worker = BuildThread(self.config)
                values = []
                worker.progress.connect(values.append)

                def compile_fixture(command, work, log_file):
                    for message in ("Running Analysis", "Building PYZ", "Building PKG", "Building EXE"):
                        worker.report_compiler_output(message)
                    # Repeated or late log messages must not move backwards.
                    worker.report_compiler_output("Running Analysis")
                    self.assertLess(values[-1], 100)
                    output = Path(command[command.index("--distpath") + 1])
                    output.mkdir(exist_ok=True)
                    name = command[command.index("--name") + 1]
                    (output / (name + ".exe")).write_bytes(b"MZfixture")

                def progress(value):
                    if value == 100:
                        self.assertEqual(self.config.output.read_bytes(), b"MZfixture")

                worker.progress.connect(progress)
                with patch("importlib.util.find_spec", return_value=object()), patch.object(
                        worker, "run_compiler", side_effect=compile_fixture):
                    worker.build()
                self.assertEqual(values, sorted(set(values)))
                self.assertEqual(values[-1], 100)
                self.assertTrue(any(20 < value < 55 for value in values))
                self.assertTrue(any(55 < value < 95 for value in values))

    def test_failure_or_cancellation_preserves_existing_setup(self):
        self.config.output_folder = str(self.root)
        self.config.output.parent.mkdir(parents=True, exist_ok=True)
        self.config.output.write_bytes(b"MZprevious setup")
        for error in (BuildCancelled(), RuntimeError("compiler failure")):
            worker = BuildThread(self.config)
            with patch.object(worker, "run_compiler", side_effect=error):
                with self.assertRaises(type(error)):
                    worker.build()
            self.assertEqual(self.config.output.read_bytes(), b"MZprevious setup")

    def test_runtime_option_screens(self):
        manifest = self.config.manifest()
        manifest.update(security={}, documents={}, files={})
        manifest["ask_mode"] = True
        wizard = runtime.InstallerWizard(manifest)
        wizard.mode_input.setCurrentIndex(1)
        wizard.destination.initializePage()
        self.assertEqual(wizard.mode, "lowest")
        self.assertIn("Programs", wizard.destination.folder.text())
        self.assertFalse(wizard.desktop.isVisible())
        wizard.close()

    def test_install_page_shows_live_percentage_and_completes_at_100(self):
        import threading
        manifest = self.config.manifest()
        manifest.update(security={}, documents={}, files={}, mode="lowest")
        wizard = runtime.InstallerWizard(manifest)
        release = threading.Event()

        def action(progress):
            progress(60)
            if not release.wait(5):
                raise RuntimeError("Test did not release installation")

        wizard.install_action = lambda: action
        page = wizard.install_page
        try:
            page.initializePage()
            deadline = time.monotonic() + 3
            while page.progress.value() != 60 and time.monotonic() < deadline:
                APP.processEvents()
                time.sleep(0.01)
            self.assertEqual((page.progress.minimum(), page.progress.maximum()), (0, 100))
            self.assertEqual(page.progress.value(), 60)
            self.assertTrue(page.progress.isTextVisible())
            self.assertFalse(page.done)
            release.set()
            page.task.wait(5000)
            APP.processEvents()
            self.assertTrue(page.done)
            self.assertEqual(page.progress.value(), 100)
        finally:
            release.set()
            if page.task:
                page.task.wait(5000)
            wizard.close()

    def test_shared_theme_resolves_standalone_and_builder_assets(self):
        from exe_builder.installer.theme import asset_path
        from exe_builder.ui.styles import Colors, qcolor_name
        from exe_builder.installer import theme
        self.assertEqual(theme.WINDOW, qcolor_name(Colors.WINDOW))
        self.assertEqual(theme.PANEL, qcolor_name(Colors.PANEL_BG))
        self.assertEqual(theme.BUTTON, qcolor_name(Colors.TITLE_BG))
        self.assertEqual(theme.SUCCESS, qcolor_name(Colors.SUCCESS))
        self.assertTrue(Path(asset_path("check_black.svg")).is_file())
        with patch.object(sys, "_MEIPASS", str(self.root), create=True):
            (self.root / "Icons").mkdir()
            self.assertEqual(asset_path("check_black.svg"), (self.root / "Icons/check_black.svg").as_posix())
            (self.root / "theme_assets").mkdir()
            self.assertEqual(asset_path("check_black.svg"), (self.root / "theme_assets/check_black.svg").as_posix())

    def test_installer_dark_theme_applies_on_every_page(self):
        from PySide6.QtGui import QColor, QPalette
        from PySide6.QtWidgets import QCheckBox, QWidget, QWizard

        previous_palette = APP.palette()
        previous_style = APP.style().objectName()
        previous_sheet = APP.styleSheet()
        previous_font = APP.font()
        hints = APP.styleHints()
        previous_scheme = hints.colorScheme()

        def restore_theme():
            APP.setStyleSheet("")
            APP.setStyle(previous_style)
            APP.setPalette(previous_palette)
            APP.setFont(previous_font)
            if hasattr(hints, "setColorScheme"):
                hints.setColorScheme(previous_scheme)
            APP.setStyleSheet(previous_sheet)

        self.addCleanup(restore_theme)
        dark = QPalette(previous_palette)
        for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base, QPalette.ColorRole.Button):
            dark.setColor(role, QColor("#202020"))
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
            dark.setColor(role, QColor("#ffffff"))
        APP.setPalette(dark)
        runtime.configure_installer_theme(APP)

        document = self.root / "information.txt"
        document.write_text("Readable installer information", encoding="utf-8")
        manifest = self.config.manifest()
        manifest.update(security={}, files={}, ask_mode=True,
                        documents={kind: str(document) for kind in ("license", "before", "after")},
                        shortcuts=dict(no_folder=False, folder="Fixture", change=True, skip=True, desktop=True))
        wizard = runtime.InstallerWizard(manifest)
        self.addCleanup(wizard.close)
        wizard.install_action = lambda: lambda progress: progress(50)
        # Include password controls without starting a password worker.
        password_page = runtime.PasswordPage(wizard)
        wizard.addPage(password_page)
        password_page.ready = True
        wizard.show()
        visited = set()
        while wizard.currentId() not in visited:
            visited.add(wizard.currentId())
            APP.processEvents()
            if wizard.currentPage() is wizard.install_page:
                deadline = time.monotonic() + 5
                while not wizard.install_page.done and time.monotonic() < deadline:
                    APP.processEvents()
                    time.sleep(0.01)
                self.assertTrue(wizard.install_page.done)
                wizard.install_page.task.wait(5000)
            for widget in [wizard, *wizard.findChildren(QWidget)]:
                palette = widget.palette()
                for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive,
                              QPalette.ColorGroup.Disabled):
                    for background, foreground in ((QPalette.ColorRole.Window, QPalette.ColorRole.WindowText),
                                                   (QPalette.ColorRole.Base, QPalette.ColorRole.Text),
                                                   (QPalette.ColorRole.Button, QPalette.ColorRole.ButtonText)):
                        self.assertLess(palette.color(group, background).lightness(), 160)
                        self.assertGreaterEqual(palette.color(group, foreground).lightness(), 170)
            for checkbox in wizard.currentPage().findChildren(QCheckBox):
                checkbox.setChecked(True)
            if wizard.nextId() == -1:
                break
            wizard.next()
        self.assertEqual(len(visited), len(wizard.pageIds()))
        self.assertTrue(wizard.button(QWizard.WizardButton.FinishButton).isEnabled())
        # Startup errors must also receive the theme, before any wizard exists.
        with patch.object(runtime, "QApplication", return_value=APP), \
                patch.object(runtime.json, "loads", side_effect=ValueError("broken manifest")), \
                patch.object(Path, "read_text", return_value="{}"), \
                patch.object(runtime.QMessageBox, "critical") as critical:
            self.assertEqual(runtime.main(), 1)
            critical.assert_called_once()

    def test_rtf_viewer_displays_document_and_keeps_formatting(self):
        import ctypes
        from ctypes import wintypes
        path = self.root / "license.rtf"
        path.write_bytes(br'{\rtf1\ansi A \b formatted\b0  license.}')
        viewer = runtime.document_widget(path)
        user = ctypes.WinDLL("user32")
        user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_void_p]
        buffer = ctypes.create_unicode_buffer(1024)
        user.SendMessageW(viewer.handle, 13, 1024, buffer)  # WM_GETTEXT
        self.assertEqual(buffer.value, "A formatted license.")
        viewer.close()

    def test_install_failure_allows_back_and_retry(self):
        from PySide6.QtWidgets import QWizard
        manifest = self.config.manifest()
        manifest.update(security={}, documents={}, files={}, mode="lowest")
        wizard = runtime.InstallerWizard(manifest)

        def fail(progress):
            raise ValueError("simulated install failure")

        wizard.install_action = lambda: fail
        wizard.show()
        wizard.next()
        wizard.next()
        wizard.next()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and "simulated" not in wizard.install_page.status.text():
            APP.processEvents()
            time.sleep(0.01)
        APP.processEvents()
        self.assertIn("simulated install failure", wizard.install_page.status.text())
        self.assertTrue(wizard.button(QWizard.WizardButton.BackButton).isEnabled())
        self.assertTrue(wizard.install_page.retry.isEnabled())
        wizard.install_action = lambda: lambda progress: None
        wizard.install_page.retry.click()
        self.assertTrue(wizard.install_page.task.wait(5000))
        APP.processEvents()
        self.assertTrue(wizard.install_page.done)
        self.assertTrue(wizard.install_page.retry.isHidden())
        self.assertIs(wizard.currentPage(), wizard.install_page)
        wizard.close()

    def test_cancel_button_requests_install_cancellation(self):
        from PySide6.QtWidgets import QWizard
        manifest = self.config.manifest()
        manifest.update(security={}, documents={}, files={}, mode="lowest")
        wizard = runtime.InstallerWizard(manifest)
        page = wizard.install_page

        def action(progress):
            if page.cancel_requested.wait(5):
                raise runtime.InstallationCancelled()
            raise RuntimeError("Cancel was not requested")

        wizard.install_action = lambda: action
        wizard.show()
        try:
            for _ in range(3):
                wizard.next()
            self.assertIs(wizard.currentPage(), page)
            cancel = wizard.button(QWizard.WizardButton.CancelButton)
            self.assertTrue(cancel.isEnabled())
            running_task = page.task
            page.initializePage()
            self.assertIs(page.task, running_task)
            cancel.click()
            self.assertTrue(page.cancel_requested.is_set())
            self.assertTrue(page.task.wait(5000))
            APP.processEvents()
            self.assertIn("Installation cancelled", page.status.text())
            self.assertTrue(wizard.button(QWizard.WizardButton.BackButton).isEnabled())
            self.assertTrue(page.retry.isEnabled())
            old_cancellation = page.cancel_requested
            wizard.install_action = lambda: lambda progress: None
            page.retry.click()
            self.assertIsNot(page.cancel_requested, old_cancellation)
            self.assertFalse(page.cancel_requested.is_set())
            self.assertTrue(page.task.wait(5000))
            APP.processEvents()
            self.assertTrue(page.done)
            self.assertIs(wizard.currentPage(), page)
        finally:
            if page.task and page.task.isRunning():
                page.cancel_requested.set()
                page.task.wait(5000)
            APP.processEvents()
            wizard.close()


    def test_install_preparation_failure_can_retry_on_same_page(self):
        manifest = self.config.manifest()
        manifest.update(security={}, documents={}, files={}, mode="lowest")
        wizard = runtime.InstallerWizard(manifest)
        page = wizard.install_page
        try:
            with patch.object(wizard, "install_action", side_effect=ValueError("preparation failed")):
                page.initializePage()
            self.assertFalse(wizard.installing)
            self.assertTrue(page.retry.isEnabled())
            self.assertIsNone(page.task)
            wizard.install_action = lambda: lambda progress: None
            page.retry.click()
            self.assertTrue(page.task.wait(5000))
            APP.processEvents()
            self.assertTrue(page.done)
        finally:
            wizard.close()


def integration():
    artifacts = ROOT.parents[1] / "test-temp" / "ii"
    artifacts.mkdir(parents=True, exist_ok=True)
    name = "EXEFixture-" + uuid.uuid4().hex[:8]
    root = artifacts / name
    root.mkdir()
    exe = root / "Fixture.exe"
    shutil.copyfile(sys.executable, exe)
    assets = root / "assets"
    assets.mkdir()
    (assets / "Unicode \u00a3.txt").write_text("Hello from nested assets", encoding="utf-8")
    license = root / "license.txt"
    license.write_text("Fixture license")
    config = SetupConfig(name, "2.3.4", str(exe), publisher="EXE Setup tests", folder=name,
                         mode="lowest", location=1, password="test password", encrypt=True,
                         files=[("folder", str(assets))], output_folder=str(root), filename="FixtureSetup",
                         uninstaller=dict(enabled=True, register=True, shortcut=True),
                         documents={"license": str(license)},
                         shortcuts=dict(no_folder=False, folder=name, desktop=True, website=True,
                                        change=True, skip=True), website="https://example.com")
    worker = BuildThread(config)
    worker.stage.connect(print)
    worker.log.connect(lambda text: print(text) if "ERROR" in text else None)
    output = worker.build()
    print("BUILT", output, output.stat().st_size)
    from PyInstaller.archive.readers import CArchiveReader
    setup_archive = CArchiveReader(str(output))
    uninstall_entry = next(name for name in setup_archive.toc if name.replace("\\", "/") == "bundle/Uninstall.exe")
    built_uninstaller = root / "BuiltUninstall.exe"
    built_uninstaller.write_bytes(setup_archive.extract(uninstall_entry))
    assert built_uninstaller.read_bytes()[:2] == b"MZ"
    assert not any(name.lower().endswith("uninstall.ps1") for name in setup_archive.toc)
    # A standalone offscreen launch verifies bootloader, bundled imports and Qt plugins.
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    process = subprocess.Popen([str(output)], env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pass
        if process.poll() is not None:
            raise AssertionError(f"Generated installer exited unexpectedly: {process.returncode}")
        print("Standalone installer UI stayed running without a console.")
    finally:
        # PowerShell can stop this test's process tree under the workspace sandbox;
        # taskkill may report success while leaving the PyInstaller child alive.
        subprocess.run([runtime.powershell(), "-NoProfile", "-Command",
                        f"Get-Process -Name FixtureSetup -ErrorAction SilentlyContinue | "
                        f"Where-Object {{ $_.Path -eq {runtime.ps_quote(output)} }} | Stop-Process -Force"],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)

    # Exercise real copy/shortcuts/registry/rollback/uninstall logic, but redirect all
    # filesystem locations to this workspace. Use a uniquely named HKCU entry.
    isolated = root / "isolated"
    isolated.mkdir()
    metadata_root = isolated / "metadata"
    script = (ROOT / "install_worker.ps1").read_text(encoding="utf-8")
    script = script.replace("Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'EXE Setup Builder'",
                            runtime.ps_quote(metadata_root))
    script_path = isolated / "worker.ps1"
    script_path.write_text(script, encoding="utf-8")
    manifest = config.manifest()
    payload_path = isolated / "files.zip"
    with zipfile.ZipFile(payload_path, "w") as archive:
        for source, destination in config.collect_files():
            archive.write(source, destination)
    manifest["files"] = {destination: hashlib.sha256(source.read_bytes()).hexdigest()
                         for source, destination in config.collect_files()}
    destination = isolated / "installed"
    destination.mkdir()
    (destination / "unrelated.txt").write_text("keep")
    job = dict(manifest=manifest, destination=str(destination), mode="lowest", shortcut_folder=name,
               skip_start=False, desktop=True, archive=str(payload_path),
               archive_hash=hashlib.sha256(payload_path.read_bytes()).hexdigest(),
               uninstaller_path=str(built_uninstaller), uninstaller_hash=hashlib.sha256(built_uninstaller.read_bytes()).hexdigest(),
               result=str(isolated / "result.json"), user_programs=str(isolated / "menu"),
               user_desktop=str(isolated / "desktop"))
    runtime.run_worker(script_path, job, isolated, False)
    assert (destination / "Fixture.exe").read_bytes() == exe.read_bytes()
    assert (destination / "assets/Unicode \u00a3.txt").is_file()
    assert (isolated / "menu" / name / (name + ".lnk")).is_file()
    assert (isolated / "desktop" / (name + ".lnk")).is_file()
    record = metadata_root / config.app_id / "install.json"
    assert record.is_file()
    assert (record.parent / "Uninstall.exe").read_bytes() == built_uninstaller.read_bytes()
    assert (destination / "Fixture Uninstall.exe").read_bytes() == built_uninstaller.read_bytes()
    import winreg
    key_path = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\EXESetup-" + config.app_id
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        assert winreg.QueryValueEx(key, "UninstallString")[0] == '"' + str(destination / "Fixture Uninstall.exe") + '"'
    print("Installation, nested Unicode files, shortcuts and uninstall registration passed.")

    # Reinstall updates files and retains the original resource record.
    runtime.run_worker(script_path, job, isolated, False)
    print("Reinstall passed.")
    # Migrate the old public filename, preserving unrelated replacements.
    old_public = destination / "Uninstall.exe"
    old_public.write_bytes(built_uninstaller.read_bytes())
    old_install = json.loads(record.read_text(encoding="utf-8-sig"))
    old_install.pop("uninstaller_filename")
    record.write_text(json.dumps(old_install))
    runtime.run_worker(script_path, job, isolated, False)
    assert not old_public.exists()
    assert json.loads(record.read_text(encoding="utf-8-sig"))["uninstaller_filename"] == "Fixture Uninstall.exe"
    old_public.write_bytes(b"unrelated executable")
    record.write_text(json.dumps(old_install))
    runtime.run_worker(script_path, job, isolated, False)
    assert old_public.read_bytes() == b"unrelated executable"
    print("Legacy uninstaller filename migration and unrelated-file preservation passed.")
    # Upgrade a script-based installation and ensure disabling removal cannot orphan it.
    legacy_script = record.parent / "uninstall.ps1"
    legacy_script.write_text("legacy fixture")
    runtime.run_worker(script_path, job, isolated, False)
    assert not legacy_script.exists()
    job["manifest"]["uninstaller"]["enabled"] = False
    try:
        runtime.run_worker(script_path, job, isolated, False)
        raise AssertionError("Expected existing-install uninstall-disable rejection")
    except RuntimeError as error:
        assert "before disabling" in str(error), str(error)
    finally:
        job["manifest"]["uninstaller"]["enabled"] = True
    assert record.exists()
    print("Legacy upgrade and disabling-uninstall protection passed.")
    # Force a failure after writes, and verify originals and registration are restored.
    failing = script.replace("$record = @{schema_version", "throw 'Deliberate rollback test'\n    $record = @{schema_version")
    failing_path = isolated / "fail-worker.ps1"
    failing_path.write_text(failing, encoding="utf-8")
    old_record = record.read_bytes()
    runtime.run_worker(script_path, job, isolated, False)
    old_record = record.read_bytes()
    with zipfile.ZipFile(payload_path, "w") as archive:
        archive.writestr("Fixture.exe", b"changed fixture")
        archive.writestr("assets/Unicode \u00a3.txt", b"changed asset")
    job["archive_hash"] = hashlib.sha256(payload_path.read_bytes()).hexdigest()
    job["manifest"]["files"] = {"Fixture.exe": hashlib.sha256(b"changed fixture").hexdigest(),
                                  "assets/Unicode \u00a3.txt": hashlib.sha256(b"changed asset").hexdigest()}
    Path(job["result"]).unlink(missing_ok=True)
    try:
        runtime.run_worker(failing_path, job, isolated, False)
        raise AssertionError("Expected rollback test failure")
    except RuntimeError as error:
        assert "Deliberate rollback test" in str(error), str(error)
    assert (destination / "Fixture.exe").read_bytes() == exe.read_bytes()
    assert record.read_bytes() == old_record
    print("Failure rollback restored files and uninstall state.")

    # A changed installed file is preserved by uninstall, as are unrelated files.
    (destination / "assets/Unicode \u00a3.txt").write_text("user changed this")
    from exe_builder.installer.uninstaller_runtime import read_record, remove_application, unregister
    installed_record = read_record(record, enforce_location=False)
    remove_application(installed_record, roots=[isolated / "menu", isolated / "desktop"])
    unregister(installed_record)
    record.unlink()
    (record.parent / "Uninstall.exe").unlink()
    (destination / "Fixture Uninstall.exe").unlink()
    assert not (destination / "Fixture.exe").exists()
    assert (destination / "unrelated.txt").read_text() == "keep"
    assert (destination / "assets/Unicode \u00a3.txt").read_text() == "user changed this"
    assert not record.exists()
    assert not (isolated / "desktop" / (name + ".lnk")).exists()
    print("Uninstall removed recorded files and shortcuts, preserving unrelated and changed files.")
    job["manifest"]["uninstaller"]["enabled"] = False
    job["destination"] = str(isolated / "no-uninstaller")
    job["desktop"] = False
    job["skip_start"] = True
    runtime.run_worker(script_path, job, isolated, False)
    assert not (record.parent / "Uninstall.exe").exists()
    assert not (Path(job["destination"]) / "Fixture Uninstall.exe").exists()
    with contextlib.suppress(FileNotFoundError):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path):
            raise AssertionError("Disabled uninstall must not register Installed apps")
    print("Fresh install with uninstaller disabled omitted the EXE and registration.")


if __name__ == "__main__":
    if "--integration" in sys.argv:
        integration()
    else:
        unittest.main()
