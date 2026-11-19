"""Freeze this entry point with builder resources to check external compilation.

Run the resulting EXE with: <selected python.exe> <workspace root>.
The existing integration scenario confines installations to test-temp/ii and
cleans up its unique HKCU uninstall registration.
"""
from pathlib import Path
import sys

from exe_builder.installer.setup_config import SetupConfig
from Tests import test_installer_engine as engine


def main():
    assert getattr(sys, "frozen", False), "This check must run as a packaged EXE."
    selected_python, workspace = sys.argv[1:3]
    original = SetupConfig

    def config(*args, **kwargs):
        kwargs["build_python"] = selected_python
        return original(*args, **kwargs)

    engine.SetupConfig = config
    engine.ROOT = Path(workspace) / "exe_builder" / "installer"
    engine.integration()
    print("Frozen builder external-Python integration passed.")


if __name__ == "__main__":
    main()
