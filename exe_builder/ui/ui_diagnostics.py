"""Opt-in UI timings and stack-only freeze reports (no widget values)."""
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback

from PySide6.QtCore import QCoreApplication, QObject, QTimer


class UIDiagnostics(QObject):
    def __init__(self, parent, directory=None):
        super().__init__(parent)
        directory = Path(directory) if directory is not None else Path(__file__).resolve().parents[2] / ".cache" / "ui-diagnostics"
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"ui-{time.time_ns()}-{os.getpid()}.jsonl"
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._heartbeat = time.perf_counter()
        self._section = None
        self._sequence = 0
        self.record("session", python=sys.executable, version=sys.version,
                    debugger=sys.gettrace() is not None, pid=os.getpid())
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.heartbeat)
        self.timer.start()
        stop_event = self._stopped
        self.destroyed.connect(lambda *_: stop_event.set())
        self._thread = threading.Thread(target=self._watch, name="UI freeze diagnostics", daemon=True)
        self._thread.start()
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.stop)
        print(f"UI diagnostics: {self.path}")

    @classmethod
    def from_environment(cls, parent):
        if os.environ.get("EXE_BUILDER_UI_DIAGNOSTICS") != "1":
            return None
        try:
            return cls(parent)
        except OSError as error:
            print(f"Could not start UI diagnostics: {error}")
            return None

    def record(self, event, **fields):
        try:
            with self._lock, self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(dict(event=event, time=time.time(), **fields)) + "\n")
        except OSError:
            self._stopped.set()

    def heartbeat(self):
        self._heartbeat = time.perf_counter()

    def begin_switch(self, index):
        self._section = index
        self._sequence += 1
        token = (self._sequence, index, time.perf_counter())
        self.record("switch_start", switch=token[0], section=index)
        return token

    def end_switch(self, token):
        self._record_duration("switch_handler", token)
        QTimer.singleShot(0, self, lambda: self._record_duration("event_loop_resumed", token))

    def _record_duration(self, event, token):
        sequence, index, started = token
        self.record(event, switch=sequence, section=index,
                    duration_ms=(time.perf_counter() - started) * 1000)

    def begin_mode(self, mode):
        self._sequence += 1
        token = (self._sequence, mode, time.perf_counter())
        self.record("mode_start", switch=token[0], mode=mode)
        return token

    def end_mode(self, token):
        self._record_mode_duration("mode_handler", token)
        QTimer.singleShot(0, self, lambda: self._record_mode_duration("mode_event_loop_resumed", token))

    def _record_mode_duration(self, event, token):
        sequence, mode, started = token
        self.record(event, switch=sequence, mode=mode,
                    duration_ms=(time.perf_counter() - started) * 1000)

    def _watch(self):
        reported = None
        while not self._stopped.wait(0.1):
            heartbeat = self._heartbeat
            elapsed = time.perf_counter() - heartbeat
            if elapsed < 0.5 or heartbeat == reported:
                continue
            reported = heartbeat
            stacks = {}
            for ident, frame in sys._current_frames().items():
                # Frame locations only: source text and local variables may contain secrets.
                stacks[str(ident)] = [
                    dict(file=f.f_code.co_filename, line=line, function=f.f_code.co_name)
                    for f, line in traceback.walk_stack(frame)
                ]
            self.record("ui_stall", section=self._section, duration_ms=elapsed * 1000,
                        threads=stacks)

    def stop(self):
        self.timer.stop()
        self._stopped.set()
        self._thread.join(timeout=1)
