"""Copy Python saved build settings into an independent installer draft."""

from datetime import datetime
from pathlib import Path
import re

from PySide6.QtCore import QObject, QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QInputDialog, QLabel, QSizePolicy

from exe_builder.build.build_settings import normalize_setup
from exe_builder.build.datetime_build_options import (
    DATETIME_FORMAT_REGIONS, MASS_DATETIME_BUILD_SENTINEL,
    ISO_MASS_DATETIME_BUILD_SENTINEL, UK_MASS_DATETIME_BUILD_SENTINEL,
    USA_MASS_DATETIME_BUILD_SENTINEL,
)
from exe_builder.build.output_name import executable_name_error, python_version_suffix
from exe_builder.ui.styles import COMBO_BOX_STYLE


def matching_builds(setup):
    """Find published onedir builds matching this config's complete name pattern."""
    setup = normalize_setup(setup, "python")
    name = setup.get("name", "")
    output = setup.get("output", "")
    if not output or executable_name_error(name):
        return []
    selection = setup.get("datetime_format")
    regions = {
        MASS_DATETIME_BUILD_SENTINEL: None,
        ISO_MASS_DATETIME_BUILD_SENTINEL: "ISO",
        UK_MASS_DATETIME_BUILD_SENTINEL: "UK",
        USA_MASS_DATETIME_BUILD_SENTINEL: "USA",
    }
    if selection in regions:
        formats = [fmt for fmt, region in DATETIME_FORMAT_REGIONS.items()
                   if regions[selection] is None or region == regions[selection]]
        if selection == MASS_DATETIME_BUILD_SENTINEL:
            formats.append(None)
    else:
        formats = [selection]
    suffix = ("_" + python_version_suffix(setup.get("interpreter", ""))
              if setup.get("append_py_version") else "")
    patterns = []
    for fmt in formats:
        if fmt is None:
            patterns.append((re.compile(re.escape(name + suffix), re.IGNORECASE), None))
        elif fmt in DATETIME_FORMAT_REGIONS:
            stamp = re.escape(fmt)
            for token, pattern in (("%Y", r"\d{4}"), ("%m", r"\d{2}"),
                                   ("%d", r"\d{2}"), ("%H", r"\d{2}"), ("%M", r"\d{2}")):
                stamp = stamp.replace(token, pattern)
            prefix = name + "_" + DATETIME_FORMAT_REGIONS[fmt] + "_"
            patterns.append((re.compile(re.escape(prefix) + "(" + stamp + ")"
                                        + re.escape(suffix), re.IGNORECASE), fmt))
    candidates = []
    root = Path(output)
    if not root.is_dir():
        return []
    for directory in sorted(root.iterdir(), key=lambda path: path.name.casefold()):
        if directory.name.casefold().startswith(".exe-builder-"):
            continue
        for pattern, fmt in patterns:
            match = pattern.fullmatch(directory.name)
            if not match:
                continue
            if fmt:
                try:
                    datetime.strptime(match.group(1), fmt)
                except ValueError:
                    continue
            executable = directory / (directory.name + ".exe")
            if directory.is_dir() and not directory.is_symlink() and executable.is_file():
                candidates.append(executable)
            break
    return candidates


class PythonConfigSource(QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.dropdown = QComboBox()
        self.dropdown.setAccessibleName("Application source")
        self.dropdown.setStyleSheet(COMBO_BOX_STYLE)
        self.dropdown.setMinimumWidth(0)
        self.dropdown.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.dropdown.view().setMinimumWidth(450)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        self.status.hide()
        label = QLabel("Application source")
        label.setBuddy(self.dropdown)
        layout = panel.info_page.layout()
        for index, widget in enumerate((label, self.dropdown, self.status)):
            layout.insertWidget(index, widget)
        self.dropdown.activated.connect(self.activate)
        self.refresh()

    def refresh(self):
        if self.dropdown.view().isVisible():
            return
        eligible = []
        setups = getattr(self.panel.host, "saved_build_setups", [])
        for setup in setups if isinstance(setups, list) else []:
            if (not isinstance(setup, dict) or not all(isinstance(setup.get(key), str)
                    for key in ("name", "output", "script", "interpreter", "icon"))):
                continue
            try:
                if not matching_builds(setup):
                    continue
            except OSError:
                continue
            eligible.append(setup)
        current = [self.dropdown.itemData(row) for row in range(2, self.dropdown.count())]
        if self.dropdown.count() and eligible == current:
            return
        previous = self.dropdown.currentData()
        blocker = QSignalBlocker(self.dropdown)
        self.dropdown.clear()
        self.dropdown.addItem("New setup (manual)")
        if eligible:
            self.dropdown.addItem("Python builds")
            self.dropdown.model().item(1).setFlags(Qt.NoItemFlags)
        for setup in eligible:
            output = Path(setup["output"])
            label = " / ".join(part for part in
                               (output.parent.name, output.name, setup["name"]) if part)
            self.dropdown.addItem(label, dict(setup))
            row = self.dropdown.count() - 1
            self.dropdown.setItemData(row, label + "\n" + "\n".join(
                setup[key] for key in ("interpreter", "script", "output", "icon")), Qt.ToolTipRole)
            if setup == previous:
                self.dropdown.setCurrentIndex(row)
        del blocker
        if previous is not None and self.dropdown.currentIndex() == 0:
            self.status.clear()
            self.status.hide()
        self.dropdown.setEnabled(not (self.panel.host.building or self.panel.finish_page.busy))

    def reset(self):
        blocker = QSignalBlocker(self.dropdown)
        self.dropdown.setCurrentIndex(0)
        del blocker
        self.status.clear()
        self.status.hide()

    def activate(self, index):
        panel = self.panel
        if panel.host.building or panel.finish_page.busy or panel._restoring:
            return
        if index == 0:
            panel.activate_preset(0)
            return
        setup = self.dropdown.itemData(index)
        if not isinstance(setup, dict):
            return
        setup = normalize_setup(setup, "python")
        messages = []
        executable = None
        entries = []
        try:
            builds = matching_builds(setup)
            if len(builds) == 1:
                executable = builds[0]
            elif builds:
                labels = [str(path) for path in builds]
                selected, accepted = QInputDialog.getItem(
                    panel, "Choose application build", "Application EXE to package:", labels, 0, False)
                if accepted:
                    executable = builds[labels.index(selected)]
            if executable is not None:
                if not executable.is_file():
                    raise ValueError("The selected application build no longer exists.")
                entries = [("folder" if child.is_dir() else "file", str(child))
                           for child in sorted(executable.parent.iterdir()) if child != executable]
        except (OSError, ValueError) as error:
            executable = None
            entries = []
            messages.append(f"Could not use the application build: {error}")
        if executable is None:
            messages.append("Select an EXE on Application Files, or build this configuration in the Python tab and select it again.")
        for key, title in (("script", "Python script"), ("interpreter", "Python interpreter"),
                           ("icon", "Icon")):
            if setup[key] and not Path(setup[key]).is_file():
                messages.append(f"{title} is missing: {setup[key]}. Select a replacement or update the Python configuration.")
        panel._restoring = True
        try:
            # This selection supplies explicit defaults, including when no EXE exists yet.
            panel.info_page.sync_exe_name.setChecked(False)
            panel.compiler_page.sync_exe_name.setChecked(False)
            panel.files_page.executable_input.setText(str(executable) if executable else "")
            panel.files_page.files_list.clear()
            for kind, path in entries:
                panel.files_page.add_paths([path], kind)
            panel.info_page.name_input.setText(setup["name"])
            panel.compiler_page.python_input.setText(setup["interpreter"])
            panel._interpreter_initialized = True
            panel.compiler_page.icon_input.setText(setup["icon"])
            panel.compiler_page.output_folder_input.setText(setup["output"])
            panel.compiler_page.filename_input.setText(
                (executable.stem if executable else setup["name"]) + "_Setup")
            panel.compiler_page.output_save_status.clear()
            panel.compiler_page.output_save_status.hide()
            panel.finish_page.output = None
            panel.finish_page.artifact_exists = False
            panel.finish_page.outcome = None
            panel._reachable = 1
        finally:
            panel._restoring = False
        panel.save_interpreter()
        self.status.setText("\n".join(messages) if messages else
                            "Python configuration applied. Review the installer pages before building.")
        self.status.show()
        panel.settings_changed()
