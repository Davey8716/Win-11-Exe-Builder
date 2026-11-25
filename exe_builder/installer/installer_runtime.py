"""Our standalone installer UI. Packaged by build_setup.py, never by Inno Setup."""
import base64
import ctypes
from ctypes import wintypes
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import tempfile
import threading
import zipfile

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QTextBrowser,
    QVBoxLayout, QWidget, QWizard, QWizardPage,
)

if __package__:
    from .theme import configure_installer_theme, apply_title_bar_theme
    from .payload import decode_payload
else:
    from theme import configure_installer_theme, apply_title_bar_theme
    from payload import decode_payload
if __package__:
    from .setup_config import safe_relative, windows_name
else:
    from setup_config import safe_relative, windows_name


BUNDLE = Path(__file__).resolve().parent / "bundle"
INSTANCE_MUTEX = None


def acquire_single_instance(app_id):
    """Return a mutex handle, or None if this product's setup is already open."""
    identity = hashlib.sha256(str(app_id).encode("utf-8")).hexdigest()
    name = "Local\\EXESetup-" + identity
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle(handle)
        return None
    return handle


def release_single_instance(handle):
    if handle:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        kernel.CloseHandle(handle)


class InstallationCancelled(Exception):
    pass


def powershell():
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe")


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def verified_script(path, data):
    """The elevated process reads once, verifies, and executes those exact bytes."""
    digest = hashlib.sha256(data).hexdigest()
    return (f"$b=[IO.File]::ReadAllBytes({ps_quote(path)});"
            "$h=([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($b))).Replace('-','').ToLower();"
            f"if($h -ne '{digest}'){{throw 'Installer staging was changed. Run setup again.'}};"
            "& ([ScriptBlock]::Create([Text.Encoding]::UTF8.GetString($b)))")


def run_worker(script, job, directory, admin, progress=None, *, cancellation=None):
    if progress is None and cancellation is None:
        return _run_worker(script, job, directory, admin)
    # Pre-create with the UI user's permissions so progress remains readable
    # when the installation worker runs under an elevated account.
    path = directory / "progress.txt"
    path.write_text("20", encoding="utf-8")
    job = dict(job, progress=str(path))
    cancel_marker = directory / "cancel.requested"
    if cancellation is not None:
        job["cancel_marker"] = str(cancel_marker)
    stopped = threading.Event()
    last = 19

    def read_progress():
        nonlocal last
        try:
            value = int(path.read_text(encoding="utf-8-sig").strip())
        except (OSError, ValueError):
            return  # The worker may be in the middle of updating the file.
        if last < value <= 99:
            last = value
            if progress is not None:
                progress(value)

    def monitor():
        sent_cancel = False
        while not stopped.wait(0.1):
            if not sent_cancel and cancellation is not None and cancellation.is_set():
                try:
                    cancel_marker.touch()
                except OSError:
                    pass
                else:
                    sent_cancel = True
            read_progress()

    watcher = threading.Thread(target=monitor, name="install-progress", daemon=True)
    watcher.start()
    try:
        return _run_worker(script, job, directory, admin)
    finally:
        stopped.set()
        watcher.join()
        read_progress()


def _run_worker(script, job, directory, admin):
    # Create the file with the UI user's permissions before elevation. The
    # worker overwrites it in place so the UI can read and clean it up afterward.
    result_path = Path(job["result"])
    result_path.write_bytes(b"")
    script_bytes = script.read_bytes()
    job_bytes = json.dumps(job, ensure_ascii=False).encode("utf-8")
    job_path = directory / "job.json"
    job_path.write_bytes(job_bytes)
    command = (f"$j=[IO.File]::ReadAllBytes({ps_quote(job_path)});"
               "$h=([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($j))).Replace('-','').ToLower();"
               f"if($h -ne '{hashlib.sha256(job_bytes).hexdigest()}'){{throw 'Installer job was changed'}};"
               "$global:InstallJob=[Text.Encoding]::UTF8.GetString($j)|ConvertFrom-Json;" +
               verified_script(script, script_bytes))
    encoded = base64.b64encode(command.encode("utf-16-le")).decode()
    args = ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]
    if admin:
        class SHELLEXECUTEINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                        ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                        ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                        ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR),
                        ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                        ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
        info = SHELLEXECUTEINFO()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = 0x40 | 0x400  # NOCLOSEPROCESS, NO_UI
        info.lpVerb = "runas"
        info.lpFile = powershell()
        info.lpParameters = subprocess.list2cmdline(args)
        info.nShow = 0
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        shell.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFO)]
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            code = ctypes.get_last_error()
            raise RuntimeError("Administrator permission was cancelled. Click Retry to try again." if code == 1223
                               else f"Could not start installation (Windows error {code}).")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        kernel.CloseHandle(info.hProcess)
    else:
        result = subprocess.run([powershell(), *args], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode and (not result_path.is_file() or not result_path.stat().st_size):
            raise RuntimeError(result.stderr.decode(errors="replace")[-2000:] or "Installation worker failed.")
    if not result_path.is_file():
        raise RuntimeError("Installation did not complete. No result was returned by the installation worker.")
    result_text = result_path.read_text(encoding="utf-8-sig")
    if not result_text.strip():
        raise RuntimeError("Installation did not complete. No result was returned by the installation worker.")
    try:
        status = json.loads(result_text)
        if not isinstance(status, dict) or type(status.get("success")) is not bool:
            raise ValueError("Invalid success status")
        if not status["success"] and not isinstance(status.get("error"), str):
            raise ValueError("Missing error message")
    except ValueError as error:
        raise RuntimeError("Installation worker returned an invalid result.") from error
    if not status["success"]:
        if status.get("cancelled") is True:
            raise InstallationCancelled()
        raise RuntimeError(status["error"])


def validate_archive(data, manifest):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        seen = set()
        for entry in archive.infolist():
            name = safe_relative(entry.filename)
            if name != entry.filename or name.casefold() in seen or entry.is_dir():
                raise ValueError("The installer contains an invalid or duplicate application path.")
            seen.add(name.casefold())
            if name not in manifest["files"] or hashlib.sha256(archive.read(entry)).hexdigest() != manifest["files"][name]:
                raise ValueError("The installer files are damaged.")
        if len(seen) != len(manifest["files"]):
            raise ValueError("The installer is missing application files.")


class Task(QThread):
    success = Signal(object)
    failure = Signal(str)
    cancelled = Signal()
    progress = Signal(int)

    def __init__(self, action, parent=None, *, report_progress=False):
        super().__init__(parent)
        self.action = action
        self.report_progress = report_progress

    def run(self):
        try:
            result = self.action(self.progress.emit) if self.report_progress else self.action()
            self.success.emit(result)
        except InstallationCancelled:
            self.cancelled.emit()
        except Exception as error:
            self.failure.emit(str(error))


class RichDocument(QWidget):
    """Native read-only Rich Edit renders RTF, including formatting and Unicode."""
    def __init__(self, path):
        super().__init__()
        self.setMinimumHeight(180)
        ctypes.WinDLL("Msftedit.dll")
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.CreateWindowExW.restype = wintypes.HWND
        user.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                         wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                         wintypes.HINSTANCE, ctypes.c_void_p]
        self.handle = user.CreateWindowExW(0x200, "RICHEDIT50W", "", 0x50000000 | 0x200000 | 0x4 | 0x800,
                                           0, 0, 640, 200, int(self.winId()), None, None, None)
        if not self.handle:
            raise RuntimeError("Windows could not open the RTF document viewer.")
        user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_void_p]
        # Preserve authored RTF colours on a light document surface.
        user.SendMessageW(self.handle, 0x443, 0, ctypes.c_void_p(0x00FFFFFF))  # EM_SETBKGNDCOLOR
        data = io.BytesIO(path.read_bytes())
        callback_type = ctypes.WINFUNCTYPE(wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p,
                                          ctypes.c_long, ctypes.POINTER(ctypes.c_long))

        @callback_type
        def callback(cookie, buffer, length, transferred):
            chunk = data.read(length)
            ctypes.memmove(buffer, chunk, len(chunk))
            transferred[0] = len(chunk)
            return 0

        class EDITSTREAM(ctypes.Structure):
            _pack_ = 4  # richedit.h uses four-byte packing, including on Windows x64.
            _fields_ = [("cookie", ctypes.c_size_t), ("error", wintypes.DWORD), ("callback", callback_type)]
        stream = EDITSTREAM(0, 0, callback)
        user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_void_p]
        user.SendMessageW(self.handle, 0x449, 2, ctypes.byref(stream))  # EM_STREAMIN, SF_RTF
        if stream.error:
            raise ValueError("The RTF document could not be displayed.")

    def resizeEvent(self, event):
        user = ctypes.WinDLL("user32")
        user.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL]
        user.MoveWindow(self.handle, 0, 0, self.width(), self.height(), True)
        super().resizeEvent(event)


def document_widget(path):
    if path.suffix.lower() == ".rtf":
        return RichDocument(path)
    text = QTextBrowser()
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        content = data.decode("utf-16")
    else:
        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = data.decode("cp1252", errors="replace")
    text.setPlainText(content)
    return text


def make_page(title, text=""):
    page = QWizardPage()
    page.setTitle(title)
    layout = QVBoxLayout(page)
    if text:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(label)
    return page, layout


class PasswordPage(QWizardPage):
    def __init__(self, wizard):
        super().__init__()
        self.owner = wizard
        self.ready = False
        self.task = None
        self.setTitle("Setup password")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Enter the password provided with this setup EXE."))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self.password)
        self.unlock = QPushButton("Unlock Setup")
        self.unlock.clicked.connect(self.decode)
        layout.addWidget(self.unlock)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        layout.addStretch()
        self.password.textChanged.connect(self.reset_ready)

    def reset_ready(self):
        self.ready = False
        self.owner.archive = None
        self.completeChanged.emit()

    def decode(self):
        password = self.password.text()
        self.password.setEnabled(False)
        self.unlock.setEnabled(False)
        self.status.setText("Checking password...")
        self.task = Task(lambda: self.owner.read_payload(password), self)
        self.task.success.connect(self.unlocked)
        self.task.failure.connect(self.status.setText)
        self.task.finished.connect(lambda: self.unlock.setEnabled(True))
        self.task.finished.connect(lambda: self.password.setEnabled(True))
        self.task.start()

    def unlocked(self, archive):
        self.owner.archive = archive
        self.ready = True
        self.status.setText("Setup unlocked. Click Next to continue.")
        self.completeChanged.emit()

    def isComplete(self):
        return self.ready


class DestinationPage(QWizardPage):
    def __init__(self, wizard):
        super().__init__()
        self.owner = wizard
        self.setTitle("Installation folder")
        layout = QVBoxLayout(self)
        self.folder = QLineEdit()
        row = QHBoxLayout()
        row.addWidget(self.folder)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        layout.addLayout(row)
        self.folder.setEnabled(wizard.manifest["allow_folder_change"])
        browse.setEnabled(wizard.manifest["allow_folder_change"])
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.folder.textChanged.connect(self.completeChanged)
        layout.addStretch()
        self.last_mode = None

    def initializePage(self):
        m = self.owner.manifest
        if self.last_mode != self.owner.mode:
            if m["location"] == 0:
                base = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                if self.owner.mode == "lowest":
                    base = Path(os.environ["LOCALAPPDATA"]) / "Programs"
            elif m["location"] == 1:
                base = Path(os.environ["LOCALAPPDATA"]) / "Programs"
            else:
                base = Path(m["custom_location"])
            self.folder.setText(str(base / m["folder"]))
            self.last_mode = self.owner.mode
        self.status.setText("Installing for all users will request administrator permission."
                            if self.owner.mode == "admin" else "Installing for your Windows account only.")

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "Choose installation folder", self.folder.text())
        if path:
            self.folder.setText(path)

    def isComplete(self):
        path = PureWindowsPath(self.folder.text().strip())
        return path.is_absolute() and len(path.parts) > 1 and all(windows_name(p) for p in path.parts[1:])

    def validatePage(self):
        path = Path(self.folder.text().strip()).resolve()
        forbidden = [Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve(),
                     Path(os.environ.get("ProgramFiles", r"C:\Program Files")).resolve(),
                     Path(os.environ.get("ProgramData", r"C:\ProgramData")).resolve(), Path.home().resolve()]
        if path in forbidden or forbidden[0] in path.parents:
            self.status.setText("Choose a dedicated application folder outside Windows system folders.")
            return False
        return True


class InstallPage(QWizardPage):
    def __init__(self, wizard):
        super().__init__()
        self.owner = wizard
        self.setTitle("Installing application")
        self.done = False
        self.task = None
        layout = QVBoxLayout(self)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        layout.addWidget(self.progress)
        self.retry = QPushButton("Retry")
        self.retry.hide()
        self.retry.clicked.connect(self.initializePage)
        layout.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addStretch()

    def initializePage(self):
        if self.owner.installing or (self.task is not None and self.task.isRunning()):
            return
        self.task = None
        self.done = False
        self.retry.hide()
        self.retry.setEnabled(False)
        self.completeChanged.emit()
        self.cancel_requested = threading.Event()
        self.progress.setValue(0)
        try:
            action = self.owner.install_action()
        except Exception as error:
            self.failure(str(error))
            self.stopped()
            return
        self.owner.installing = True
        self.owner.button(QWizard.WizardButton.BackButton).setEnabled(False)
        self.owner.button(QWizard.WizardButton.CancelButton).setEnabled(True)
        self.status.setText("Installing files, shortcuts, and uninstall information...")
        self.task = Task(action, self, report_progress=True)
        self.task.progress.connect(self.progress.setValue)
        self.task.success.connect(self.success)
        self.task.failure.connect(self.failure)
        self.task.cancelled.connect(self.cancelled)
        self.task.finished.connect(self.stopped)
        self.task.start()

    def isComplete(self):
        return self.done

    def success(self, _):
        self.done = True
        self.progress.setValue(100)
        self.status.setText("Installation complete. Click Next to continue.")
        self.completeChanged.emit()

    def failure(self, message):
        self.progress.setValue(0)
        self.status.setText("Installation failed: " + message + "\nClick Retry to try again, or go Back to change settings.")

    def request_cancel(self):
        if not self.cancel_requested.is_set():
            self.cancel_requested.set()
            self.owner.button(QWizard.WizardButton.CancelButton).setEnabled(False)
            self.status.setText("Cancelling installation and restoring files…")

    def cancelled(self):
        self.progress.setValue(0)
        self.status.setText("Installation cancelled. Changes were rolled back. Click Retry to try again.")

    def stopped(self):
        self.owner.installing = False
        self.owner.button(QWizard.WizardButton.CancelButton).setEnabled(True)
        self.owner.button(QWizard.WizardButton.BackButton).setEnabled(not self.done)
        self.retry.setVisible(not self.done)
        self.retry.setEnabled(not self.done)


class InstallerWizard(QWizard):
    def __init__(self, manifest):
        super().__init__()
        # The builder is also topmost; setup must be able to appear above it.
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.manifest = manifest
        if manifest["schema_version"] != 1:
            raise ValueError("This setup format is not supported.")
        self.archive = None
        self.installing = False
        self.mode = manifest["mode"]
        args = {arg.upper() for arg in sys.argv[1:]}
        if manifest["override_mode"]:
            if {"/ALLUSERS", "/CURRENTUSER"} <= args:
                raise ValueError("Choose only one install mode override.")
            if "/ALLUSERS" in args:
                self.mode = "admin"
            if "/CURRENTUSER" in args:
                self.mode = "lowest"
        self.setWindowTitle(manifest["name"] + " Setup")
        self.setMinimumSize(700, 480)
        self.setWizardStyle(QWizard.WizardStyle.ModernStyle)
        # ModernStyle fills its header and page container using the Base role.
        # Match the window while keeping input backgrounds in the shared theme.
        palette = self.palette()
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive,
                      QPalette.ColorGroup.Disabled):
            palette.setColor(group, QPalette.ColorRole.Base,
                             palette.color(group, QPalette.ColorRole.Window))
        self.setPalette(palette)
        self.setStyleSheet("QWizardPage { background: transparent; border: 0; border-radius: 0; }")
        # Qt's Windows Aero helper can leave an unused arrow over the page
        # header after switching to ModernStyle. Keep only the footer buttons.
        for button in self.findChildren(
                QAbstractButton, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if type(button) is QAbstractButton:
                button.hide()
        self.setOption(QWizard.WizardOption.NoBackButtonOnLastPage)
        self.setButtonText(QWizard.WizardButton.CommitButton, "Install")
        page, layout = make_page("Welcome to " + manifest["name"] + " Setup",
                                 f"This will install {manifest['name']} {manifest['version']} on your computer.")
        if manifest["ask_mode"] and not (manifest["override_mode"] and args & {"/ALLUSERS", "/CURRENTUSER"}):
            self.mode_input = QComboBox()
            self.mode_input.addItems(["All users (administrator permission required)", "Only my Windows account"])
            self.mode_input.setCurrentIndex(0 if self.mode == "admin" else 1)
            self.mode_input.currentIndexChanged.connect(lambda index: setattr(self, "mode", "admin" if index == 0 else "lowest"))
            layout.addWidget(self.mode_input)
        layout.addStretch()
        self.addPage(page)
        if manifest["security"]:
            self.password_page = PasswordPage(self)
            self.addPage(self.password_page)
        for kind, title in (("license", "License agreement"), ("before", "Before you install")):
            if kind in manifest["documents"]:
                page, layout = make_page(title)
                layout.addWidget(document_widget(BUNDLE / manifest["documents"][kind]))
                if kind == "license":
                    accepted = QCheckBox("I accept the license agreement")
                    layout.addWidget(accepted)
                    page.registerField("licenseAccepted*", accepted)
                self.addPage(page)
        self.destination = DestinationPage(self)
        self.addPage(self.destination)
        page, layout = make_page("Ready to install", "Choose your shortcuts, then click Install.")
        self.shortcut_folder = QLineEdit(manifest["shortcuts"].get("folder", ""))
        self.skip_start = QCheckBox("Do not create a Start Menu folder")
        self.desktop = QCheckBox("Create a desktop shortcut")
        s = manifest["shortcuts"]
        if not s.get("no_folder", True):
            layout.addWidget(QLabel("Start Menu folder name"))
            layout.addWidget(self.shortcut_folder)
            self.shortcut_folder.setEnabled(s.get("change", False))
            if s.get("skip"):
                layout.addWidget(self.skip_start)
                self.skip_start.toggled.connect(lambda checked: self.shortcut_folder.setEnabled(not checked and s.get("change", False)))
        if s.get("desktop"):
            self.desktop.setChecked(True)
            layout.addWidget(self.desktop)
        page.setCommitPage(True)
        layout.addStretch()
        self.addPage(page)
        self.install_page = InstallPage(self)
        self.addPage(self.install_page)
        if "after" in manifest["documents"]:
            page, layout = make_page("After installation")
            layout.addWidget(document_widget(BUNDLE / manifest["documents"]["after"]))
            self.addPage(page)
        page, layout = make_page("Installation complete", manifest["name"] + " has been installed successfully.")
        self.launch = QCheckBox("Start " + manifest["name"])
        self.launch.setChecked(True)
        if manifest["launch"]:
            layout.addWidget(self.launch)
        layout.addStretch()
        self.addPage(page)
        for page_id in self.pageIds():
            page = self.page(page_id)
            page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            page.layout().setContentsMargins(16, 16, 16, 16)
        self.setTitleFormat(Qt.TextFormat.PlainText)
        self.currentIdChanged.connect(self.style_page_header)
        self.button(QWizard.WizardButton.FinishButton).clicked.connect(self.launch_app)

    def style_page_header(self, _page_id=None):
        for widget in self.findChildren(QWidget):
            if type(widget) in (QWidget, QFrame) and widget.autoFillBackground():
                widget.setPalette(self.palette())
        page = self.currentPage()
        if page is not None:
            container = page.parentWidget()
            if isinstance(container, QFrame):
                container.setFrameShape(QFrame.Shape.NoFrame)
            for label in self.findChildren(QLabel):
                if label.text() == page.title() and not page.isAncestorOf(label):
                    label.setStyleSheet("font-size: 14pt; font-weight: 700;")

    def showEvent(self, event):
        super().showEvent(event)
        self.style_page_header()
        apply_title_bar_theme(self)

    def read_payload(self, password=""):
        data = decode_payload((BUNDLE / "payload.bin").read_bytes(), self.manifest["security"], password)
        validate_archive(data, self.manifest)
        return data

    def install_action(self):
        # Snapshot widgets on the GUI thread; workers only handle immutable data.
        folder = self.shortcut_folder.text().strip()
        if not self.manifest["shortcuts"].get("no_folder", True) and not self.skip_start.isChecked() and not windows_name(folder):
            raise ValueError("Enter a valid Start Menu folder name.")
        job = dict(manifest=self.manifest, destination=self.destination.folder.text().strip(),
                   mode=self.mode, shortcut_folder=folder, skip_start=self.skip_start.isChecked(),
                   desktop=self.desktop.isChecked(),
                   user_programs=str(Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"),
                   user_desktop=self.user_desktop())

        cancellation = self.install_page.cancel_requested

        def action(progress=lambda value: None):
            if cancellation.is_set():
                raise InstallationCancelled()
            progress(1)
            if self.archive is None:
                self.archive = self.read_payload()
            progress(10)
            with tempfile.TemporaryDirectory(prefix="exe-setup-install-") as temporary:
                directory = Path(temporary)
                archive = directory / "files.zip"
                archive.write_bytes(self.archive)
                job.update(archive=str(archive), archive_hash=hashlib.sha256(self.archive).hexdigest(),
                           uninstaller_path=str(BUNDLE / "Uninstall.exe"),
                           uninstaller_hash=(hashlib.sha256((BUNDLE / "Uninstall.exe").read_bytes()).hexdigest()
                                             if self.manifest.get("uninstaller", {}).get("enabled", True) else ""),
                           result=str(directory / "result.json"))
                progress(20)
                if cancellation.is_set():
                    raise InstallationCancelled()
                run_worker(BUNDLE / "install_worker.ps1", job, directory, job["mode"] == "admin", progress,
                           cancellation=cancellation)

        return action

    @staticmethod
    def user_desktop():
        buffer = ctypes.create_unicode_buffer(32768)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buffer)
        return buffer.value

    def launch_app(self):
        if self.manifest["launch"] and self.launch.isChecked() and self.install_page.done:
            executable = Path(self.destination.folder.text().strip()) / self.manifest["executable"]
            try:
                subprocess.Popen([str(executable)], cwd=executable.parent)
            except OSError as error:
                QMessageBox.warning(self, "Could not start application", str(error))

    def reject(self):
        if self.installing:
            self.install_page.request_cancel()
            return
        task = getattr(getattr(self, "password_page", None), "task", None)
        if not self.installing and not (task and task.isRunning()):
            super().reject()

    def closeEvent(self, event):
        task = getattr(getattr(self, "password_page", None), "task", None)
        if self.installing or (task and task.isRunning()):
            if self.installing:
                self.install_page.request_cancel()
            event.ignore()
        else:
            super().closeEvent(event)


def main():
    global INSTANCE_MUTEX
    try:
        manifest = json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8"))
        INSTANCE_MUTEX = acquire_single_instance(manifest["app_id"])
        if INSTANCE_MUTEX is None:
            return 0
        app = QApplication(sys.argv)
        configure_installer_theme(app)
        wizard = InstallerWizard(manifest)
        wizard.show()
        wizard.raise_()
        wizard.activateWindow()
        return app.exec()
    except Exception as error:
        app = QApplication.instance() or QApplication(sys.argv)
        configure_installer_theme(app)
        QMessageBox.critical(None, "Setup could not start", str(error))
        return 1
    finally:
        if INSTANCE_MUTEX:
            release_single_instance(INSTANCE_MUTEX)
            INSTANCE_MUTEX = None


if __name__ == "__main__":
    sys.exit(main())
