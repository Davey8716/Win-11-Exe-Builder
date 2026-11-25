"""Snapshot validation without widget access or filesystem work on the UI thread."""
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from queue import Queue
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .setup_config import SetupConfig, windows_name
from .build_environment import probe_python, validate_resources


PENDING = "Checking installer settings..."


class ValidationCancelled(Exception):
    pass


def compiler_error(config, needs_password):
    if needs_password:
        return "Enter an installer password or remove the password requirement."
    if config.output_folder and not Path(config.output_folder).is_dir():
        return "Choose an existing output folder, or leave it empty for the default."
    if config.output.parent.exists() and not config.output.parent.is_dir():
        return "The installer output folder path is occupied by a file."
    if not windows_name(config.filename) or config.filename.lower().endswith(".exe"):
        return "Enter a valid Windows filename without a folder path or the .exe extension."
    if config.icon and (not Path(config.icon).is_file() or Path(config.icon).suffix.lower() != ".ico"):
        return "Choose an existing .ico file, or leave it empty for the default icon."
    return ""


@dataclass
class ValidationResult:
    config: SetupConfig = field(repr=False)
    errors: list
    build_error: str
    artifact_exists: bool = False
    output_exists: bool = False
    duration_ms: float = 0
    output_path: str = ""
    python_version: str = ""
    python_error: str = ""


def validate_snapshot(config, needs_password, artifact, check_cancelled):
    started = time.perf_counter()
    errors = [""] * 9
    pending_name = config.name_from_executable and not config.name
    if (not config.name and not pending_name) or not config.version:
        errors[1] = "Enter the application name and version."
    if not windows_name(config.folder) and not (pending_name and config.folder_from_name):
        errors[2] = "Enter a valid application folder name."
    elif config.location == 2 and not PureWindowsPath(config.custom_location).is_absolute():
        errors[2] = "Enter an absolute custom installation location."
    check_cancelled()
    try:
        if not config.application_from_combined and (Path(config.executable).suffix.lower() != ".exe" or not Path(config.executable).is_file()):
            raise ValueError("Select an existing application EXE.")
        if not config.application_from_combined:
            config.collect_files(check_cancelled=check_cancelled)
    except (ValueError, OSError) as error:
        errors[3] = str(error)
    if not config.shortcuts["no_folder"]:
        if not windows_name(config.shortcuts["folder"]) and not (pending_name and config.shortcuts_from_name):
            errors[4] = "Enter a valid Start Menu folder name."
        elif config.shortcuts["website"] and not config.website.lower().startswith(("http://", "https://")):
            errors[4] = "Enter an http:// or https:// application website for the shortcut."
    if any(path and (not Path(path).is_file() or Path(path).suffix.lower() not in (".txt", ".rtf"))
           for path in config.documents.values()):
        errors[6] = "Choose existing .txt or .rtf documents, or clear the optional paths."
    errors[8] = compiler_error(config, needs_password)
    check_cancelled()
    try:
        if needs_password:
            raise ValueError("Enter an installer password in Compiler Settings or remove the password requirement.")
        config.validate(collect=False)
        if errors[3]:
            raise ValueError(errors[3])
        build_error = ""
    except (ValueError, OSError) as error:
        build_error = str(error)
    python_version = ""
    python_error = ""
    try:
        validate_resources()
        python_version = probe_python(config.build_python)
    except ValueError as error:
        python_error = str(error)
        errors[8] = errors[8] or python_error
        if not build_error:
            build_error = python_error
    check_cancelled()
    output = config.output
    result = ValidationResult(config, errors, build_error,
                              bool(artifact and Path(artifact).is_file()), output.exists())
    result.duration_ms = (time.perf_counter() - started) * 1000
    result.output_path = str(output)
    result.python_version = python_version
    result.python_error = python_error
    return result


def _run(request, results, cancelled, shutdown, validator=validate_snapshot):
    revision, config, password, artifact, purpose = request

    def check():
        if cancelled.is_set() or shutdown.is_set():
            raise ValidationCancelled()

    try:
        result = validator(config, password, artifact, check)
        check()
    except ValidationCancelled:
        result = None
    except Exception:
        # Never include exception representations that might expose snapshot values.
        message = "Could not validate installer settings. Check the selected paths and try again."
        result = ValidationResult(config, [""] + [message] * 8, message)
    results.put((revision, purpose, result))


class ValidationCoordinator(QObject):
    completed = Signal(object, object)

    def __init__(self, parent, validator=None):
        super().__init__(parent)
        self.validator = validator
        self._revision = 0
        self._thread = None
        self._pending = None
        self._cancelled = threading.Event()
        self._shutdown = threading.Event()
        self._results = Queue()
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._poll)
        shutdown = self._shutdown
        self.destroyed.connect(lambda *_: shutdown.set())

    def invalidate(self):
        self._revision += 1
        self._cancelled.set()
        self._pending = None

    def request(self, config, password, artifact, purpose=None):
        self.invalidate()
        if self._shutdown.is_set():
            return
        self._pending = (self._revision, config, password, artifact, purpose)
        self.timer.start()
        self._poll()

    def _poll(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = None
        while not self._results.empty():
            revision, purpose, result = self._results.get_nowait()
            if revision == self._revision and result is not None and not self._shutdown.is_set():
                self.completed.emit(purpose, result)
        if self._pending is not None and not self._shutdown.is_set():
            request, self._pending = self._pending, None
            self._cancelled = threading.Event()
            # The worker owns only plain snapshots, Events and a Queue. Closing the
            # UI never destroys a QThread or waits for a blocked network filesystem.
            self._thread = threading.Thread(target=_run,
                args=(request, self._results, self._cancelled, self._shutdown, self.validator or validate_snapshot),
                name="Installer validation", daemon=True)
            self._thread.start()
        elif self._thread is None:
            self.timer.stop()

    def stop(self):
        self.invalidate()
        self._shutdown.set()
        self.timer.stop()
