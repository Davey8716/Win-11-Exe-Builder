import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, MagicMock
import uuid

from PySide6.QtWidgets import QApplication
from exe_builder.installer.setup_presets import PresetStore, capture_settings, restore_settings
from exe_builder.installer.setup_config import SetupConfig
from exe_builder.installer.uninstaller_runtime import read_record, removal_plan, remove_application, cleanup_script, locate_record, UninstallerWindow


APP = QApplication.instance() or QApplication([])


class UninstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.destination = self.root / "app"
        self.destination.mkdir()
        self.menu = self.root / "menu"
        self.menu.mkdir()
        (self.destination / "app.exe").write_bytes(b"installed")
        (self.destination / "modified.txt").write_bytes(b"changed")
        (self.destination / "user.txt").write_bytes(b"keep")
        self.shortcut = self.menu / "app.lnk"
        self.shortcut.write_bytes(b"shortcut")
        digest = lambda data: hashlib.sha256(data).hexdigest()
        self.record = dict(schema_version=1, app_id=str(uuid.uuid4()), mode="lowest", name="Example",
                           destination=str(self.destination),
                           files={"app.exe": digest(b"installed"), "modified.txt": digest(b"original")},
                           shortcuts={str(self.shortcut): digest(b"shortcut")},
                           directories=[str(self.destination), str(self.menu), str(self.root)])

    def test_removal_preserves_user_files_and_bounded_directories(self):
        preserved = remove_application(self.record, roots=[self.menu])
        self.assertEqual(preserved, [str(self.destination / "modified.txt")])
        self.assertFalse((self.destination / "app.exe").exists())
        self.assertFalse(self.shortcut.exists())
        self.assertTrue((self.destination / "user.txt").exists())
        self.assertTrue(self.menu.exists())
        self.assertTrue(self.root.exists())
        remove_application(self.record, roots=[self.menu])  # Retry after partial or completed removal.

    def test_unsafe_record_rejected_before_any_removal(self):
        for bad in ("../escape", "C:/escape", "app.exe:stream"):
            record = copy.deepcopy(self.record)
            record["files"][bad] = "0" * 64
            with self.assertRaises(ValueError):
                remove_application(record, roots=[self.menu])
            self.assertTrue((self.destination / "app.exe").exists())
        record = copy.deepcopy(self.record)
        record["shortcuts"] = {str(self.root / "unrelated.lnk"): "0" * 64}
        with self.assertRaises(ValueError):
            removal_plan(record, roots=[self.menu])

    def test_failure_does_not_remove_record_or_registration(self):
        path = self.root / "install.json"
        path.write_text(json.dumps(self.record))
        with patch("pathlib.Path.unlink", side_effect=PermissionError("File is in use")):
            with self.assertRaises(PermissionError):
                remove_application(self.record, roots=[self.menu])
        self.assertTrue(path.exists())
        self.assertEqual(read_record(path, enforce_location=False), self.record)
        with self.assertRaises(ValueError):
            read_record(path)

    def test_cancelled_uninstall_stops_removing_files_and_can_retry(self):
        from exe_builder.installer.uninstaller_runtime import RemovalCancelled

        cancelled = False

        def cancel_after_first_file(_):
            nonlocal cancelled
            cancelled = True

        def check_cancelled():
            if cancelled:
                raise RemovalCancelled()

        with self.assertRaises(RemovalCancelled):
            remove_application(self.record, cancel_after_first_file, roots=[self.menu],
                               check_cancelled=check_cancelled)
        self.assertFalse((self.destination / "app.exe").exists())
        self.assertTrue(self.shortcut.exists())
        remove_application(self.record, roots=[self.menu])
        self.assertFalse(self.shortcut.exists())

    def test_locked_file_remains_retryable(self):
        path = self.destination / "app.exe"
        with path.open("rb"):
            with self.assertRaises(PermissionError):
                remove_application(self.record, roots=[self.menu])
        self.assertTrue(path.exists())
        remove_application(self.record, roots=[self.menu])
        self.assertFalse(path.exists())

    def test_cleanup_waits_for_close_and_uses_fixed_paths(self):
        script = cleanup_script(self.root)
        text = script.read_text(encoding="utf-16")
        self.assertIn("cleanup.ready", text)
        self.assertIn(str(self.root / "Uninstall.exe"), text)
        self.assertNotIn("DeleteFolder", text)

    def test_hidden_cleanup_removes_only_its_fixed_files_after_close(self):
        metadata = self.root / "metadata"
        metadata.mkdir()
        (metadata / "Uninstall.exe").write_bytes(b"fixture")
        (metadata / "install.json").write_text("{}")
        keep = metadata / "user.txt"
        keep.write_text("keep")
        script = cleanup_script(metadata)
        process = subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "System32/wscript.exe"),
                                    "//B", "//Nologo", str(script)], creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            time.sleep(0.7)
            self.assertTrue((metadata / "Uninstall.exe").exists())
            (metadata / "cleanup.ready").write_text("ready")
            self.assertEqual(process.wait(timeout=10), 0)
            self.assertFalse((metadata / "Uninstall.exe").exists())
            self.assertFalse((metadata / "install.json").exists())
            self.assertFalse(script.exists())
            self.assertEqual(keep.read_text(), "keep")
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()

    def test_application_entry_point_finds_only_its_own_managed_record(self):
        metadata = self.root / "managed" / self.record["app_id"]
        metadata.mkdir(parents=True)
        record_path = metadata / "install.json"
        record_path.write_text(json.dumps(self.record))
        (self.root / "uninstall_identity.json").write_text(json.dumps({"app_id": self.record["app_id"]}))
        roots = {"lowest": metadata.parent, "admin": self.root / "protected"}
        with patch("exe_builder.installer.uninstaller_runtime.metadata_roots", return_value=roots), patch(
            "exe_builder.installer.uninstaller_runtime.__file__", str(self.root / "exe_builder.installer.uninstaller_runtime.py")
        ):
            self.assertEqual(locate_record(self.destination / "Uninstall.exe"), record_path)
            self.assertEqual(locate_record(metadata / "Uninstall.exe"), record_path)
            with self.assertRaises(ValueError):
                locate_record(self.root / "elsewhere" / "Uninstall.exe")

    def test_named_entry_point_and_legacy_fallback(self):
        self.test_application_entry_point_finds_only_its_own_managed_record()
        self.record["uninstaller_filename"] = "Example.1 Uninstall.exe"
        metadata = self.root / "managed" / self.record["app_id"]
        record_path = metadata / "install.json"
        record_path.write_text(json.dumps(self.record))
        roots = {"lowest": metadata.parent, "admin": self.root / "protected"}
        with patch("exe_builder.installer.uninstaller_runtime.metadata_roots", return_value=roots), patch(
            "exe_builder.installer.uninstaller_runtime.__file__", str(self.root / "exe_builder.installer.uninstaller_runtime.py")
        ):
            self.assertEqual(locate_record(self.destination / "Example.1 Uninstall.exe"), record_path)
            with self.assertRaises(ValueError):
                locate_record(self.destination / "Uninstall.exe")
        for unsafe in ("../Other Uninstall.exe", "C:/Uninstall.exe", "app.exe"):
            self.record["uninstaller_filename"] = unsafe
            record_path.write_text(json.dumps(self.record))
            with self.assertRaises(ValueError):
                read_record(record_path, enforce_location=False)

    def test_uninstaller_name_uses_executable_stem(self):
        for filename in ("Example.exe", "Example with spaces.EXE", "Example.1.2.exe"):
            config = SetupConfig("Display name", "1.0", str(self.root / filename))
            self.assertEqual(config.uninstaller_filename, Path(filename).stem + " Uninstall.exe")

    def test_generated_uninstaller_cannot_overwrite_an_application_file(self):
        conflicting = self.root / (Path(sys.executable).stem.upper() + " UNINSTALL.EXE")
        conflicting.write_bytes(b"application resource")
        config = SetupConfig("Example", "1.0", sys.executable, files=[("file", str(conflicting))])
        with self.assertRaisesRegex(ValueError, "reserved"):
            config.collect_files()
        config.uninstaller["enabled"] = False
        self.assertTrue(any(destination == conflicting.name for _, destination in config.collect_files()))

    def test_cleanup_removes_both_uninstall_exes_and_empty_application_folder(self):
        metadata = self.root / "managed"
        metadata.mkdir()
        application = self.root / "installed"
        application.mkdir()
        (metadata / "Uninstall.exe").write_bytes(b"fixture")
        (application / "Example Uninstall.exe").write_bytes(b"fixture")
        (metadata / "install.json").write_text("{}")
        script = cleanup_script(metadata, application / "Example Uninstall.exe", True)
        process = subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "System32/wscript.exe"),
                                    "//B", "//Nologo", str(script)], creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            (metadata / "cleanup.ready").write_text("ready")
            self.assertEqual(process.wait(timeout=10), 0)
            self.assertFalse(application.exists())
            self.assertFalse(metadata.exists())
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()


    def test_theme_covers_confirmation_progress_failure_and_startup_errors(self):
        from PySide6.QtGui import QPalette
        from exe_builder.installer import uninstaller_runtime as runtime
        from exe_builder.installer.theme import configure_installer_theme
        palette, font, sheet = APP.palette(), APP.font(), APP.styleSheet()
        style = APP.style().objectName()
        hints = APP.styleHints()
        scheme = hints.colorScheme()

        def restore():
            APP.setStyleSheet("")
            APP.setStyle(style)
            APP.setPalette(palette)
            APP.setFont(font)
            if hasattr(hints, "setColorScheme"):
                hints.setColorScheme(scheme)
            APP.setStyleSheet(sheet)

        self.addCleanup(restore)
        configure_installer_theme(APP)
        with patch.object(runtime, "read_record", return_value=self.record):
            window = UninstallerWindow(self.root / "install.json")
        self.addCleanup(window.close)
        window.show()
        APP.processEvents()
        for control in (window, window.message, window.action, window.progress):
            self.assertLess(control.palette().color(QPalette.ColorRole.Window).lightness(), 160)
            self.assertEqual(control.palette().color(QPalette.ColorRole.WindowText).name(), "#ffffff")
        window.progress.show()
        window.progress.setValue(50)
        window.action.setEnabled(False)
        APP.processEvents()
        self.assertEqual(window.progress.value(), 50)
        self.assertEqual(window.action.palette().color(QPalette.ColorGroup.Disabled,
                         QPalette.ColorRole.ButtonText).name(), "#aaaaaa")
        window.failed("Example error")
        self.assertEqual(window.action.text(), "Retry")
        self.assertTrue(window.action.isEnabled())
        self.assertIn("Example error", window.message.text())
        with patch.object(runtime, "QApplication", return_value=APP), \
                patch.object(runtime.sys, "argv", ["Uninstall.exe", "--confirmed-uninstall"]), \
                patch.object(runtime, "locate_record", side_effect=ValueError("missing record")), \
                patch.object(runtime.QTimer, "singleShot") as schedule, \
                patch.object(runtime.QMessageBox, "critical") as critical:
            self.assertEqual(runtime.main(), 1)
            critical.assert_called_once()
            schedule.assert_not_called()
            self.assertEqual(APP.palette().color(QPalette.ColorRole.Window).name(), "#282832")

    def test_declined_elevation_leaves_files_and_window_retryable(self):
        record = dict(self.record, mode="admin")
        with patch("exe_builder.installer.uninstaller_runtime.read_record", return_value=record):
            window = UninstallerWindow(self.root / "install.json")
        self.addCleanup(window.close)
        shell = MagicMock()
        shell.IsUserAnAdmin.return_value = False
        shell.ShellExecuteW.return_value = 5
        with patch("exe_builder.installer.uninstaller_runtime.ctypes.windll.shell32", shell):
            window.start()
        self.assertIn("permission was declined", window.message.text())
        self.assertIsNone(window.task)
        self.assertEqual(shell.ShellExecuteW.call_args.args[2], str(self.root / "Uninstall.exe"))
        self.assertEqual(shell.ShellExecuteW.call_args.args[3], "--confirmed-uninstall")
        self.assertTrue((self.destination / "app.exe").exists())

    def test_accepted_elevation_passes_confirmation_to_helper(self):
        record = dict(self.record, mode="admin")
        with patch("exe_builder.installer.uninstaller_runtime.read_record", return_value=record):
            window = UninstallerWindow(self.root / "install.json")
        self.addCleanup(window.close)
        shell = MagicMock()
        shell.IsUserAnAdmin.return_value = False
        shell.ShellExecuteW.return_value = 33
        with patch("exe_builder.installer.uninstaller_runtime.ctypes.windll.shell32", shell), \
                patch.object(window, "close") as close:
            window.start()
        self.assertEqual(shell.ShellExecuteW.call_args.args[3], "--confirmed-uninstall")
        close.assert_called_once()
        self.assertIsNone(window.task)
        self.assertTrue((self.destination / "app.exe").exists())

    def test_only_confirmed_elevated_admin_launch_starts_automatically(self):
        from exe_builder.installer import uninstaller_runtime as runtime

        cases = [
            ("admin", True, ["Uninstall.exe", "--confirmed-uninstall"], True),
            ("admin", True, ["Uninstall.exe"], False),
            ("admin", False, ["Uninstall.exe", "--confirmed-uninstall"], False),
            ("lowest", True, ["Uninstall.exe", "--confirmed-uninstall"], False),
            ("lowest", False, ["Uninstall.exe"], False),
        ]
        for mode, elevated, argv, automatic in cases:
            with self.subTest(mode=mode, elevated=elevated, argv=argv):
                with patch.object(runtime, "read_record", return_value=dict(self.record, mode=mode)):
                    window = UninstallerWindow(self.root / "install.json")
                self.addCleanup(window.close)
                application = MagicMock()

                def run_events():
                    APP.processEvents()
                    APP.processEvents()
                    return 0

                application.exec.side_effect = run_events
                with patch.object(runtime, "QApplication", return_value=application), \
                        patch.object(runtime, "configure_installer_theme"), \
                        patch.object(runtime, "locate_record", return_value=window.record_path), \
                        patch.object(runtime, "UninstallerWindow", return_value=window), \
                        patch.object(runtime.sys, "argv", argv), \
                        patch.object(runtime.ctypes.windll.shell32, "IsUserAnAdmin", return_value=elevated), \
                        patch.object(window, "start") as start:
                    self.assertEqual(runtime.main(), 0)
                    self.assertEqual(start.call_count, int(automatic))
                window.close()

    def test_unsuccessful_uninstall_stays_open_for_retry(self):
        for outcome in ("cancelled", "failed"):
            with self.subTest(outcome=outcome):
                with patch("exe_builder.installer.uninstaller_runtime.read_record", return_value=self.record):
                    window = UninstallerWindow(self.root / "install.json")
                try:
                    window.show()
                    if outcome == "cancelled":
                        window.cancelled()
                    else:
                        window.failed("fixture failure")
                    APP.processEvents()
                    self.assertFalse(window.close_timer.isActive())
                    self.assertTrue(window.isVisible())
                    self.assertEqual(window.action.text(), "Retry")
                    self.assertTrue(window.action.isEnabled())
                    self.assertFalse(window.complete)
                finally:
                    window.close()

    def test_completion_starts_cleanup_and_close_finishes_it(self):
        metadata = self.root / "completed"
        metadata.mkdir()
        (metadata / "Uninstall.exe").write_bytes(b"fixture")
        (metadata / "install.json").write_text("{}")
        with patch("exe_builder.installer.uninstaller_runtime.read_record", return_value=self.record):
            window = UninstallerWindow(metadata / "install.json")
        window.script = cleanup_script(metadata)
        window.wscript = Path(os.environ["SystemRoot"]) / "System32/wscript.exe"
        try:
            window.show()
            with patch("exe_builder.installer.uninstaller_runtime.unregister") as unregister:
                window.succeeded(["changed.txt"])
            self.assertTrue(window.complete)
            unregister.assert_called_once()
            self.assertIn("1 modified file", window.message.text())
            self.assertTrue(window.action.isHidden())
            self.assertTrue(window.cancel.isHidden())
            self.assertEqual(window.progress.value(), 100)
            self.assertTrue(window.close_timer.isActive())
            self.assertEqual(window.close_timer.interval(), 3000)
            self.assertTrue((metadata / "install.json").exists())
            APP.processEvents()
            self.assertTrue(window.isVisible())
            deadline = time.monotonic() + 5
            while window.isVisible() and time.monotonic() < deadline:
                APP.processEvents()
                time.sleep(.01)
            self.assertFalse(window.isVisible())
            self.assertTrue(window.cleanup_signalled)
            self.assertEqual(window.cleanup.wait(timeout=10), 0)
            self.assertFalse(metadata.exists())
        finally:
            window.close()
            if hasattr(window, "cleanup") and window.cleanup.poll() is None:
                window.cleanup.terminate()
                window.cleanup.wait()


if __name__ == "__main__":
    unittest.main()
