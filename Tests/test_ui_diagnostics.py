import json
import time

from PySide6.QtCore import QCoreApplication, QObject

from exe_builder.ui.ui_diagnostics import UIDiagnostics


def test_disabled_diagnostics_create_nothing(monkeypatch, tmp_path):
    monkeypatch.delenv("EXE_BUILDER_UI_DIAGNOSTICS", raising=False)
    monkeypatch.chdir(tmp_path)
    assert UIDiagnostics.from_environment(QObject()) is None
    assert list(tmp_path.iterdir()) == []


def test_stalled_event_loop_records_timings_and_stack_locations(tmp_path):
    app = QCoreApplication.instance() or QCoreApplication([])
    parent = QObject()
    diagnostics = UIDiagnostics(parent, directory=tmp_path)
    try:
        diagnostics.heartbeat()
        token = diagnostics.begin_switch(3)
        private_value = "password-must-not-appear-in-report"
        time.sleep(0.75)  # Simulate blocking the UI thread while the watchdog runs.
        diagnostics.end_switch(token)
        app.processEvents()
        records = [json.loads(line) for line in diagnostics.path.read_text().splitlines()]
        assert records[0]["event"] == "session"
        stall = next(row for row in records if row["event"] == "ui_stall")
        assert stall["duration_ms"] >= 500
        assert stall["section"] == 3
        assert any(frame["function"] == "test_stalled_event_loop_records_timings_and_stack_locations"
                   for stack in stall["threads"].values() for frame in stack)
        for event in ("switch_handler", "event_loop_resumed"):
            row = next(row for row in records if row["event"] == event)
            assert row["duration_ms"] >= 700
            assert row["section"] == 3
        assert private_value not in diagnostics.path.read_text()
    finally:
        diagnostics.stop()
    assert not diagnostics._thread.is_alive()


def test_healthy_event_loop_does_not_report_stall(tmp_path):
    app = QCoreApplication.instance() or QCoreApplication([])
    parent = QObject()
    diagnostics = UIDiagnostics(parent, directory=tmp_path)
    try:
        deadline = time.perf_counter() + 0.65
        while time.perf_counter() < deadline:
            app.processEvents()
            time.sleep(0.02)
    finally:
        diagnostics.stop()
    records = [json.loads(line) for line in diagnostics.path.read_text().splitlines()]
    assert not any(row["event"] == "ui_stall" for row in records)
