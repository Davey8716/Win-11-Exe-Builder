"""External compiler checks and the resources shipped with the builder."""
import json
from pathlib import Path
import subprocess
import sys

from exe_builder.build.external_python import external_python_environment

RUNTIME_FILES = ("installer_runtime.py", "uninstaller_runtime.py", "theme.py",
                 "payload.py", "setup_config.py", "install_worker.ps1")
ICON_FILES = ("check_black.svg", "check_disabled.svg", "scroll_up_white.svg", "scroll_down_white.svg")


def resource_root():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def runtime_root():
    return resource_root() / "exe_builder" / "installer"


def validate_resources():
    missing = [name for name in RUNTIME_FILES if not (runtime_root() / name).is_file()]
    missing += [name for name in ICON_FILES if not (resource_root() / "Icons" / name).is_file()]
    if missing:
        raise ValueError("Installer build resources are missing: " + ", ".join(missing)
                         + ". Rebuild EXE Builder with installer resources included.")


def probe_python(python):
    if not python:
        raise ValueError("Select a Python interpreter in Python EXE Builder, then return to Installer Builder.")
    if not Path(python).is_file():
        raise ValueError("The selected Python interpreter no longer exists. Select it again in Python EXE Builder.")
    script = (
        "import sys,json,importlib.util; "
        "print(json.dumps({'version':list(sys.version_info[:3]),"
        "'missing':[n for n in ('PySide6','PyInstaller','cryptography') "
        "if importlib.util.find_spec(n) is None]}))"
    )
    try:
        with external_python_environment() as env:
            process = subprocess.Popen([python, "-I", "-c", script], env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            stdout, _ = process.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise ValueError("The selected Python did not respond. Check its path and try again.") from None
        if process.returncode:
            raise ValueError("Could not run the selected Python interpreter. Select a working python.exe.")
        result = json.loads(stdout)
        version = result["version"]
        if tuple(version) < (3, 11):
            raise ValueError("Installer builds require Python 3.11 or newer. Select it in Python EXE Builder.")
        if result["missing"]:
            raise ValueError("Install " + ", ".join(result["missing"]) + " in the selected Python: "
                             + python + " (use -m pip install -r requirements-installer.txt).")
        return ".".join(map(str, version))
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        raise ValueError("Could not inspect the selected Python interpreter. Select a working python.exe.") from None


def builder_resource_args(project_root):
    """Only collect compiler sources when packaging this builder itself."""
    import os
    root = Path(project_root)
    package = root if root.name == "exe_builder" else root / "exe_builder"
    if not (package / "installer" / "build_environment.py").is_file():
        return []
    args = []
    for name in RUNTIME_FILES:
        source = package / "installer" / name
        if not source.is_file():
            raise ValueError(f"Missing installer build resource: {source}")
        args.append(f"--add-data={source}{os.pathsep}exe_builder/installer")
    for name in ICON_FILES:
        source = package.parent / "Icons" / name
        if not source.is_file():
            raise ValueError(f"Missing installer icon: {source}")
        args.append(f"--add-data={source}{os.pathsep}Icons")
    return args
