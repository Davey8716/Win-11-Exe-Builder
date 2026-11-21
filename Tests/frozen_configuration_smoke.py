"""Run with a frozen bundle sharing the production executable's PYZ archive."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from exe_builder.main import EXEBuilderApp
from exe_builder.controllers.activation_controller import ActivationController
from exe_builder.installer.setup_presets import capture_settings
from exe_builder.installer.build_environment import validate_resources


def verify():
    assert getattr(sys, "frozen", False)
    validate_resources()
    ActivationController.listen_for_activation = lambda self: None
    with tempfile.TemporaryDirectory(prefix="configuration-import-smoke-") as temporary:
        os.environ["LOCALAPPDATA"] = temporary
        root = Path(temporary)
        app = QApplication.instance() or QApplication([])
        window = EXEBuilderApp()
        window.show()
        app.processEvents()
        button = window.configuration_menu_btn
        button.folder_controller.set_folder(temporary)
        messages = []
        button.show_result = messages.append

        def settle(panel):
            deadline = time.monotonic() + 15
            while panel._source_pending or panel._validation_pending:
                app.processEvents()
                assert time.monotonic() < deadline, "Source checks timed out"
                QTest.qWait(10)

        try:
            setup = dict(name="Missing Python sources", interpreter=str(root / "python.exe"),
                         script=str(root / "main.py"), icon="", output=str(root / "output"),
                         datetime_format=None, append_py_version=False)
            backup = root / "python.json"
            payload = dict(format="win11-exe-builder-saved-setups", version=2,
                           builder="python", saved_setups=[setup])
            backup.write_text(json.dumps(payload), encoding="utf-8")
            button.run_operation("python", "import", str(backup))
            assert "Imported 1" in messages[-1], messages
            assert window.saved_build_setups[0]["script"] == setup["script"]
            before = list(window.saved_build_setups)
            payload["saved_setups"].append({"name": "Malformed"})
            backup.write_text(json.dumps(payload), encoding="utf-8")
            button.run_operation("python", "import", str(backup))
            assert "Could not import" in messages[-1]
            assert window.saved_build_setups == before

            panel = window.installer_panel
            settings = capture_settings(panel)
            settings["files_page.executable_input"] = str(root / "Old dated build" / "App.exe")
            settings["files"] = [["folder", str(root / "Old dated build" / "_internal")]]
            saved = panel.preset_store.save("Missing installer sources", settings)
            backup = root / "installer.json"
            panel.preset_store.export_setups(backup)
            panel.preset_store.delete(saved["id"])
            panel.refresh_presets()
            button.run_operation("installer", "import", str(backup))
            assert "Imported 1" in messages[-1], messages
            assert panel.preset_dropdown.count() == 2
            panel.activate_preset(1)
            settle(panel)
            panel.check_sources()
            settle(panel)
            assert panel.files_page.executable_input.text() == settings["files_page.executable_input"]
            assert panel.files_page.selected_entries() == [tuple(settings["files"][0])]
            assert "missing sources" in panel.preset_dropdown.itemText(1)
            assert not panel.finish_page.build_button.isEnabled()
            before, errors = panel.preset_store.list_presets()
            assert not errors
            payload = json.loads(backup.read_text(encoding="utf-8"))
            payload["saved_setups"].append({"name": "Malformed"})
            backup.write_text(json.dumps(payload), encoding="utf-8")
            button.run_operation("installer", "import", str(backup))
            assert "Could not import" in messages[-1]
            assert panel.preset_store.list_presets() == (before, [])
        finally:
            window.suppress_exit_dialogue.setChecked(True)
            window.close()
            window.deleteLater()
            app.processEvents()
    return "PASS: frozen window launched; Python and Installer missing-source imports, preserved paths, malformed backups, installer build blocking, and packaged resources verified."


if __name__ == "__main__":
    report = Path(sys.argv[1])
    try:
        result = verify()
    except BaseException:
        report.write_text(traceback.format_exc(), encoding="utf-8")
        raise
    report.write_text(result, encoding="utf-8")
