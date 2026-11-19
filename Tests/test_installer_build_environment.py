import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

from exe_builder.installer import build_environment as environment
from exe_builder.installer.setup_config import SetupConfig
from exe_builder.installer.validation import validate_snapshot


def fake_probe(monkeypatch, version=(3, 14, 10), missing=(), returncode=0):
    process = Mock(returncode=returncode)
    process.communicate.return_value = (json.dumps(dict(version=version, missing=missing)).encode(), b"")
    launch = Mock(return_value=process)
    monkeypatch.setattr(environment.subprocess, "Popen", launch)
    return launch


def test_probe_uses_selected_python_and_reports_version(monkeypatch, tmp_path):
    python = tmp_path / "Python With Spaces" / "python.exe"
    python.parent.mkdir()
    python.touch()
    launch = fake_probe(monkeypatch)
    assert environment.probe_python(str(python)) == "3.14.10"
    assert launch.call_args.args[0][:3] == [str(python), "-I", "-c"]


@pytest.mark.parametrize("version,missing,message", [
    ((3, 10, 0), [], "3.11 or newer"),
    ((3, 14, 0), ["cryptography"], "Install cryptography in the selected Python"),
])
def test_probe_actionable_failures(monkeypatch, version, missing, message):
    fake_probe(monkeypatch, version, missing)
    with pytest.raises(ValueError, match=message):
        environment.probe_python(sys.executable)


def test_no_terminal_fallback():
    with pytest.raises(ValueError, match="Select a Python interpreter"):
        environment.probe_python("")


def test_probe_timeout_terminates_child(monkeypatch):
    launch = fake_probe(monkeypatch)
    process = launch.return_value
    process.communicate.side_effect = [environment.subprocess.TimeoutExpired("python", 15), (b"", b"")]
    with pytest.raises(ValueError, match="did not respond"):
        environment.probe_python(sys.executable)
    process.kill.assert_called_once()


def test_frozen_resources_and_missing_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert environment.runtime_root() == tmp_path / "exe_builder" / "installer"
    with pytest.raises(ValueError, match="Rebuild EXE Builder"):
        environment.validate_resources()


def test_packaging_includes_runtime_dependencies_and_icons():
    project = Path(__file__).resolve().parents[1]
    args = environment.builder_resource_args(project)
    for name in environment.RUNTIME_FILES + environment.ICON_FILES:
        assert any(name in arg for arg in args)
    assert environment.builder_resource_args(project / "Tests") == []


def test_frozen_validation_checks_selected_python(monkeypatch, tmp_path):
    exe = tmp_path / "App.exe"
    exe.write_bytes(b"MZfixture")
    config = SetupConfig("App", "1", str(exe), build_python=sys.executable,
                         shortcuts=dict(no_folder=True))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    probe = Mock(return_value="3.14.10")
    monkeypatch.setattr("exe_builder.installer.validation.probe_python", probe)
    result = validate_snapshot(config, False, None, lambda: None)
    assert result.build_error == ""
    assert result.python_version == "3.14.10"
    probe.assert_called_once_with(sys.executable)
    assert "build_python" not in config.manifest()


def test_compilers_use_captured_interpreter(monkeypatch, tmp_path):
    from exe_builder.installer.build_setup import BuildThread

    exe = tmp_path / "App.exe"
    exe.write_bytes(b"MZfixture")
    selected = str(tmp_path / "Python With Spaces" / "python.exe")
    config = SetupConfig("App", "1", str(exe), build_python=selected, output_folder=str(tmp_path))
    monkeypatch.setattr("exe_builder.installer.build_setup.probe_python", lambda python: "3.14.10")
    worker = BuildThread(config)
    commands = []

    def compile_fixture(command, work, log_file):
        commands.append(command)
        output = Path(command[command.index("--distpath") + 1])
        output.mkdir(exist_ok=True)
        name = command[command.index("--name") + 1]
        (output / (name + ".exe")).write_bytes(b"MZfixture")

    monkeypatch.setattr(worker, "run_compiler", compile_fixture)
    worker.build()
    assert len(commands) == 2
    assert all(command[:3] == [selected, "-m", "PyInstaller"] for command in commands)
    assert config.output.read_bytes() == b"MZfixture"
