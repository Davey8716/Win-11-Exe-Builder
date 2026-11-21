"""Graphical uninstaller with an application entry point and protected helper."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import winreg

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget

if __package__:
    from .theme import configure_installer_theme, apply_title_bar_theme
    from .setup_config import safe_relative, windows_name
else:
    from theme import configure_installer_theme, apply_title_bar_theme
    from setup_config import safe_relative, windows_name


def public_uninstaller_name(record):
    name = record.get("uninstaller_filename", "Uninstall.exe")
    if not isinstance(name, str) or not windows_name(name) or not name.lower().endswith("uninstall.exe"):
        raise ValueError("Unexpected uninstall executable name.")
    return name


def assert_no_links(path):
    path = Path(path).absolute()
    for item in (path, *path.parents):
        if item.is_symlink() or (item.exists() and item.stat().st_file_attributes & 0x400):
            raise ValueError(f"Cannot uninstall through a link or junction: {item}")


def within(path, root):
    return path != root and path.is_relative_to(root)


def shortcut_roots():
    def folder(identifier):
        buffer = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, identifier, None, 0, buffer):
            raise OSError("Windows could not locate the shortcut folder.")
        return Path(buffer.value).absolute()
    return [folder(i) for i in (0x02, 0x17, 0x10, 0x19)]


def metadata_roots():
    buffer = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x26, None, 0, buffer):
        raise OSError("Windows could not locate Program Files.")
    return {
        "admin": Path(buffer.value) / "EXE Setup Builder/Installations",
        "lowest": Path(os.environ["LOCALAPPDATA"]) / "EXE Setup Builder",
    }


def locate_record(executable=None):
    executable = Path(executable or sys.executable).absolute()
    # Support existing internal helper entry points as well as new application EXEs.
    legacy = executable.parent / "install.json"
    if legacy.is_file():
        try:
            read_record(legacy)
            return legacy
        except ValueError:
            pass
    identity = json.loads((Path(__file__).parent / "uninstall_identity.json").read_text(encoding="utf-8"))
    app_id = str(uuid.UUID(identity["app_id"]))
    for root in metadata_roots().values():
        path = root / app_id / "install.json"
        if path.is_file():
            record = read_record(path)
            if executable == Path(record["destination"]) / public_uninstaller_name(record):
                return path
    raise ValueError("No installation record matches this application's installation folder.")


def read_record(path, enforce_location=True):
    path = Path(path).absolute()
    assert_no_links(path)
    record = json.loads(path.read_text(encoding="utf-8-sig"))
    if record.get("schema_version") != 1 or record.get("mode") not in ("lowest", "admin"):
        raise ValueError("Unsupported installation record.")
    app_id = str(uuid.UUID(record["app_id"]))
    if enforce_location:
        root = metadata_roots()[record["mode"]]
        if path != root / app_id / "install.json":
            raise ValueError("The installation record is outside its managed location.")
    if not isinstance(record.get("name"), str) or not record["name"].strip():
        raise ValueError("The installation record has no application name.")
    public_uninstaller_name(record)
    return record


def removal_plan(record, roots=None):
    destination = Path(record["destination"])
    if not destination.is_absolute() or destination == Path(destination.anchor):
        raise ValueError("Unsafe installation folder.")
    destination = destination.absolute()
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows")).absolute()
    if destination == windows or within(destination, windows):
        raise ValueError("Cannot uninstall inside Windows.")
    roots = shortcut_roots() if roots is None else roots
    roots = [Path(root).absolute() for root in roots]
    files = []
    for relative, digest in record["files"].items():
        relative = safe_relative(relative)
        target = (destination / relative).absolute()
        if not within(target, destination):
            raise ValueError("Unsafe installation file path.")
        files.append((target, digest))
    for name, digest in record["shortcuts"].items():
        target = Path(name).absolute()
        if target.suffix.lower() not in (".lnk", ".url") or not any(within(target, root) for root in roots):
            raise ValueError("Unsafe shortcut path in installation record.")
        files.append((target, digest))
    # Only recorded directories that lead to recorded files may be removed.
    allowed_dirs = set()
    for target, digest in files:
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid file hash in installation record.")
        assert_no_links(target)
        boundaries = [destination] if within(target, destination) else roots
        for parent in target.parents:
            if parent in boundaries:
                if parent == destination:
                    allowed_dirs.add(parent)
                break
            allowed_dirs.add(parent)
    directories = []
    for name in record["directories"]:
        target = Path(name).absolute()
        if target not in allowed_dirs:
            # Legacy records also list metadata/shortcut ancestors. Never delete those.
            continue
        assert_no_links(target)
        directories.append(target)
    return files, sorted(set(directories), key=lambda p: len(p.parts), reverse=True)


class RemovalCancelled(Exception):
    pass


def remove_application(record, progress=lambda value: None, roots=None, *, check_cancelled=lambda: None):
    check_cancelled()
    files, directories = removal_plan(record, roots)
    preserved = []
    for index, (path, digest) in enumerate(files):
        check_cancelled()
        assert_no_links(path)
        if path.exists():
            if not path.is_file():
                raise ValueError(f"A folder blocks removal of {path}")
            actual = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    check_cancelled()
                    actual.update(chunk)
            check_cancelled()
            if actual.hexdigest() == digest:
                path.unlink()
            else:
                preserved.append(str(path))
        progress(int((index + 1) * 100 / max(1, len(files))))
    for directory in directories:
        check_cancelled()
        assert_no_links(directory)
        if directory.exists() and not any(directory.iterdir()):
            directory.rmdir()
    check_cancelled()
    return preserved


def unregister(record):
    hive = winreg.HKEY_LOCAL_MACHINE if record["mode"] == "admin" else winreg.HKEY_CURRENT_USER
    key = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\EXESetup-" + str(uuid.UUID(record["app_id"]))
    try:
        winreg.DeleteKey(hive, key)
    except FileNotFoundError:
        pass


def cleanup_script(metadata, application_exe=None, remove_application_folder=False):
    """Fixed paths only; Windows Script Host deletes the locked EXE after exit."""
    metadata = Path(metadata).absolute()
    assert_no_links(metadata)
    def literal(path):
        return '"' + str(path).replace('"', '""') + '"'
    (metadata / "cleanup.ready").unlink(missing_ok=True)
    script = metadata / "cleanup.vbs"
    exe = metadata / "Uninstall.exe"
    application_exe = Path(application_exe).absolute() if application_exe else exe
    if not windows_name(application_exe.name) or not application_exe.name.lower().endswith("uninstall.exe"):
        raise ValueError("Unexpected uninstall executable name.")
    assert_no_links(application_exe)
    targets = list(dict.fromkeys([application_exe, exe]))
    delete_lines = [f'  fs.DeleteFile {literal(target)}, True' for target in targets]
    gone = " And ".join(f'Not fs.FileExists({literal(target)})' for target in targets)
    folder_lines = []
    if remove_application_folder and application_exe.parent != metadata:
        folder_lines = [f'  Set appFolder = fs.GetFolder({literal(application_exe.parent)})',
                        '  If appFolder.Files.Count = 0 And appFolder.SubFolders.Count = 0 Then appFolder.Delete']
    # Keep install.json until the EXE has actually been removed, for retryability.
    script.write_text("\n".join([
        'On Error Resume Next', 'Set fs = CreateObject("Scripting.FileSystemObject")',
        f'Do While Not fs.FileExists({literal(metadata / "cleanup.ready")})',
        '  WScript.Sleep 500', 'Loop',
        'For attempt = 1 To 120', '  WScript.Sleep 500',
        *delete_lines,
        f'  If {gone} Then Exit For', 'Next',
        f'If {gone} Then',
        *folder_lines,
        f'  fs.DeleteFile {literal(metadata / "install.json")}, True',
        f'  fs.DeleteFile {literal(metadata / "cleanup.ready")}, True',
        f'  fs.DeleteFile {literal(script)}, True',
        f'  Set folder = fs.GetFolder({literal(metadata)})',
        '  If folder.Files.Count = 0 And folder.SubFolders.Count = 0 Then folder.Delete',
        'End If',
    ]), encoding="utf-16")
    return script


class RemovalTask(QThread):
    progress = Signal(int)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, record, parent):
        super().__init__(parent)
        self.record = record

    def run(self):
        def check_cancelled():
            if self.isInterruptionRequested():
                raise RemovalCancelled()

        try:
            self.succeeded.emit(remove_application(self.record, self.progress.emit, check_cancelled=check_cancelled))
        except RemovalCancelled:
            self.cancelled.emit()
        except Exception as error:
            self.failed.emit(str(error))


class UninstallerWindow(QWidget):
    def __init__(self, record_path):
        super().__init__()
        self.record_path = Path(record_path)
        self.record = read_record(record_path)
        self.busy = False
        self.complete = False
        self.cleanup_signalled = False
        self.task = None
        self.close_timer = QTimer(self)
        self.close_timer.setSingleShot(True)
        self.close_timer.setInterval(3000)
        self.close_timer.timeout.connect(self.close)
        self.setWindowTitle("Uninstall " + self.record["name"])
        self.setMinimumSize(700, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        self.heading = QLabel("Uninstall " + self.record["name"] + "?")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        self.heading.setObjectName("installerHeading")
        layout.addWidget(self.heading)
        self.message = QLabel("This will remove the application and its shortcuts. Files you added or changed will be kept.\n\nClose the application before continuing.")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        layout.addStretch()
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.cancel_or_close)
        buttons.addWidget(self.cancel)
        self.action = QPushButton("Uninstall")
        self.action.clicked.connect(self.start)
        buttons.addWidget(self.action)
        layout.addLayout(buttons)

    def showEvent(self, event):
        super().showEvent(event)
        apply_title_bar_theme(self)

    def start(self):
        if self.complete:
            self.close()
            return
        if self.record["mode"] == "admin" and not ctypes.windll.shell32.IsUserAnAdmin():
            shell = ctypes.windll.shell32
            shell.ShellExecuteW.restype = ctypes.c_void_p
            shell.ShellExecuteW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                           ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int]
            result = shell.ShellExecuteW(None, "runas", str(self.record_path.parent / "Uninstall.exe"),
                                        "--confirmed-uninstall", None, 1) or 0
            if result <= 32:
                self.message.setText("Administrator permission was declined or the uninstaller could not start. Click Uninstall to retry.")
            else:
                self.close()
            return
        try:
            self.record = read_record(self.record_path)
            removal_plan(self.record)
            destination = Path(self.record["destination"]).absolute()
            self.script = cleanup_script(self.record_path.parent, destination / public_uninstaller_name(self.record),
                                         remove_application_folder=True)
            self.wscript = Path(os.environ["SystemRoot"]) / "System32/wscript.exe"
            if not self.wscript.is_file():
                raise RuntimeError("Windows Script Host is required to finish uninstall cleanup.")
        except Exception as error:
            self.failed(str(error))
            return
        self.busy = True
        self.heading.setText("Uninstalling " + self.record["name"])
        self.message.setText("Removing installed files and shortcuts…")
        self.action.setEnabled(False)
        self.progress.setValue(0)
        self.progress.show()
        self.task = RemovalTask(self.record, self)
        self.task.progress.connect(self.progress.setValue)
        self.task.succeeded.connect(self.succeeded)
        self.task.failed.connect(self.failed)
        self.task.cancelled.connect(self.cancelled)
        self.task.start()

    def cancel_or_close(self):
        if not self.busy:
            self.close()
        elif self.cancel.isEnabled():
            self.cancel.setEnabled(False)
            self.message.setText("Stopping removal…")
            self.task.requestInterruption()

    def cancelled(self):
        self.busy = False
        self.heading.setText("Uninstall cancelled")
        self.message.setText("Files already removed will stay removed. Click Retry to finish uninstalling.")
        self.cancel.setEnabled(True)
        self.action.setText("Retry")
        self.action.setEnabled(True)

    def succeeded(self, preserved):
        try:
            # Start the helper before removing registration, so launch failure remains retryable.
            # It waits for the installed EXE to exit before deleting the record.
            self.cleanup = subprocess.Popen([str(self.wscript), "//B", "//Nologo", str(self.script)],
                                            creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                self.cleanup.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
            else:
                raise RuntimeError("Windows blocked uninstall cleanup. Enable Windows Script Host and retry.")
            unregister(self.record)
        except Exception as error:
            if hasattr(self, "cleanup") and self.cleanup.poll() is None:
                self.cleanup.terminate()
                self.cleanup.wait()
            self.failed(str(error))
            return
        self.busy = False
        self.complete = True
        self.heading.setText("Uninstall complete")
        self.message.setText("The application was removed. Files you added or changed were kept."
                             + (f"\n\n{len(preserved)} modified file(s) were preserved." if preserved else ""))
        self.progress.setValue(100)
        self.cancel.hide()
        self.action.hide()
        self.close_timer.start()

    def failed(self, message):
        self.busy = False
        self.heading.setText("Uninstall could not finish")
        self.message.setText(message + "\n\nClose the application if it is running, then click Retry.")
        self.cancel.setEnabled(True)
        self.action.setText("Retry")
        self.action.setEnabled(True)

    def closeEvent(self, event):
        if self.busy:
            self.cancel_or_close()
            event.ignore()
        else:
            if self.complete and not self.cleanup_signalled:
                try:
                    (self.record_path.parent / "cleanup.ready").write_text("ready", encoding="ascii")
                    self.cleanup_signalled = True
                except OSError as error:
                    QMessageBox.critical(self, "Cleanup could not finish", str(error))
                    event.ignore()
                    return
            self.close_timer.stop()
            event.accept()


def main():
    app = QApplication(sys.argv)
    configure_installer_theme(app)
    try:
        window = UninstallerWindow(locate_record())
        window.show()
        if ("--confirmed-uninstall" in sys.argv[1:]
                and window.record["mode"] == "admin"
                and ctypes.windll.shell32.IsUserAnAdmin()):
            QTimer.singleShot(0, window.start)
    except Exception as error:
        QMessageBox.critical(None, "Uninstall could not start", str(error))
        return 1
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
