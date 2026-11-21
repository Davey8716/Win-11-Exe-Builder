"""Build naming controls and an explicit, reviewable installer handoff."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
    QPushButton,
)

from ..build.output_name import output_folder_name
from ..installer.setup_presets import capture_settings, restore_settings
from ..installer.finish_setup import style_white_dialog
from ..ui.styles import button_base, build_disabled_button, COMBO_BOX_STYLE


@dataclass(frozen=True)
class BuildArtifact:
    mode: str
    source: str
    name: str
    executable: str
    directory: str
    icon: str
    completed_at: datetime


class WorkflowController:
    def __init__(self, app):
        self.app = app
        self.artifacts = {"python": [], "dotnet": []}
        self.run_artifacts = {"python": [], "dotnet": []}
        self.pending = None
        self._buttons = {}
        name_rows = {}
        for mode, field, frame in (
            ("python", app.exe_name_input, app.output_frame),
            ("dotnet", app.dotnet_name_input, app.dotnet_output_input.parentWidget()),
        ):
            automatic = QCheckBox("Use output folder name")
            automatic.setChecked(True)
            automatic.setFont(QFont("Rubik", 11, QFont.Weight.Bold))
            automatic.setToolTip("Turn off to enter an application name independent of the output folder.")
            row = QHBoxLayout()
            row.addWidget(automatic)
            row.addStretch()
            frame.layout().addLayout(row)
            name_rows[mode] = row
            setattr(app, f"{mode}_automatic_name", automatic)
            automatic.toggled.connect(lambda checked, m=mode: self.change_name_mode(m, checked))
        self.console_combo = QComboBox()
        self.console_combo.addItem("Windowed", "windowed")
        self.console_combo.addItem("Console", "console")
        self.console_combo.setStyleSheet(COMBO_BOX_STYLE)
        self.console_combo.setFont(QFont("Rubik", 12, QFont.Weight.Bold))
        self.console_combo.setToolTip("Console keeps terminal input and output available; Windowed hides the console.")
        application_type_label = QLabel("Application type")
        application_type_label.setFont(self.console_combo.font())
        name_rows["python"].addWidget(application_type_label)
        name_rows["python"].addWidget(self.console_combo)
        app.output_frame.setFixedHeight(app.output_frame.sizeHint().height())
        python_panel = app.build_btn.parentWidget()
        self.console_combo.currentIndexChanged.connect(self.change_console)
        python_panel.setFixedHeight(python_panel.sizeHint().height())
        from .combined_controller import CombinedController
        self.combined = CombinedController(app, self)
        app.build_mode_stack.addWidget(self.combined)
        self.combined_buttons = []
        from ..ui.styles import build_mode_button_font
        for sidebar in (app.python_navigation_sidebar, app.dotnet_navigation_sidebar,
                        app.installer_panel.nav.parentWidget()):
            button = QPushButton("Build EXE + Installer")
            button.setCheckable(True)
            button.setFont(build_mode_button_font())
            button.setMinimumHeight(30)
            button.clicked.connect(lambda: app.set_build_mode("combined"))
            sidebar.layout().insertWidget(2, button)
            self.combined_buttons.append(button)
        self.timer = QTimer(app)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def restore_controls(self):
        app = self.app
        for mode, field, name_mode in (
            ("python", app.exe_name_input, getattr(app, "name_mode", "folder")),
            ("dotnet", app.dotnet_name_input, getattr(app, "dotnet_name_mode", "folder")),
        ):
            checkbox = getattr(app, f"{mode}_automatic_name")
            blocker = QSignalBlocker(checkbox)
            checkbox.setChecked(name_mode == "folder")
            field.setReadOnly(name_mode == "folder")
            del blocker
        blocker = QSignalBlocker(self.console_combo)
        self.console_combo.setCurrentIndex(max(0, self.console_combo.findData(app.console_mode)))
        del blocker
        blocker = QSignalBlocker(self.combined.source)
        self.combined.source.setCurrentIndex(1 if getattr(app, "combined_source_mode", "python") == "dotnet" else 0)
        del blocker

    def change_name_mode(self, mode, automatic):
        app = self.app
        setattr(app, "name_mode" if mode == "python" else "dotnet_name_mode", "folder" if automatic else "custom")
        field = app.exe_name_input if mode == "python" else app.dotnet_name_input
        output = app.output_path_input if mode == "python" else app.dotnet_output_input
        field.setReadOnly(automatic)
        if automatic:
            field.setText(output_folder_name(output.text()))
        if not app._loading_state:
            if mode == "python":
                app.exe_name = field.text().strip()
                app._update_build_summary()
                app.state_ctrl.save_python_state()
            else:
                app._on_dotnet_settings_changed()

    def change_console(self):
        self.app.console_mode = self.console_combo.currentData()
        if not self.app._loading_state:
            self.app._update_build_summary()
            self.app.state_ctrl.save_python_state()

    def refresh(self):
        app = self.app
        busy = app.building or app.installer_panel.finish_page.busy or self.combined.active
        for mode, (combined, handoff) in self._buttons.items():
            primary = app.build_btn if mode == "python" else app.dotnet_publish_btn
            combined.setEnabled(not busy and primary.isEnabled())
            handoff.setEnabled(not busy and bool(self.artifacts[mode]))
            for button in (combined, handoff):
                style = button_base() if button.isEnabled() else build_disabled_button()
                if button.styleSheet() != style:
                    button.setStyleSheet(style)
            if self.artifacts[mode]:
                last = self.artifacts[mode][-1]
                handoff.setToolTip(f"Last successful build: {last.directory}\nCompleted: {last.completed_at:%Y-%m-%d %H:%M:%S}\nPackage this EXE and its supporting files.")
            getattr(app, f"{mode}_automatic_name").setEnabled(not busy)
        self.console_combo.setEnabled(not busy)
        for mode in ("python", "dotnet"):
            getattr(app, f"{mode}_automatic_name").setEnabled(not busy)
        self.combined.refresh()

    def begin_run(self, mode):
        self.run_artifacts[mode] = []

    def record(self, mode, source, name, directory, icon):
        directory = str(Path(directory).absolute())
        executable = str(Path(directory) / (Path(directory).name + ".exe"))
        if not Path(executable).is_file():
            return
        artifact = BuildArtifact(mode, source, name, executable, directory, icon, datetime.now())
        self.run_artifacts[mode].append(artifact)
        self.artifacts[mode] = list(self.run_artifacts[mode])
        self.refresh()

    def choose_action(self):
        dialog = QMessageBox(self.app)
        dialog.setWindowTitle("Create installer from build")
        dialog.setText("Start a new installer configuration, or reuse the current installer settings? Application files and the icon will be replaced.")
        new = dialog.addButton("New configuration", QMessageBox.ButtonRole.AcceptRole)
        reuse = dialog.addButton("Reuse current settings", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton(QMessageBox.StandardButton.Cancel)
        style_white_dialog(dialog)
        dialog.exec()
        result = "new" if dialog.clickedButton() is new else "reuse" if dialog.clickedButton() is reuse else None
        dialog.deleteLater()
        if result == "new" and not self.confirm_discard():
            return None
        return result

    def confirm_discard(self):
        panel = self.app.installer_panel
        current = capture_settings(panel)
        baseline = panel.default_settings
        if panel.active_preset_id:
            try:
                baseline = panel.preset_store.load(panel.active_preset_id)["settings"]
            except (ValueError, OSError):
                pass
        if current == baseline and not panel.compiler_page.password_input.text():
            return True
        return QMessageBox.question(
            self.app, "Discard unsaved installer changes?",
            "Start a new configuration and discard unsaved changes to the current installer draft?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def start_combined(self, mode):
        action = self.choose_action()
        if action is None:
            return
        self.pending = (mode, action)
        if mode == "python":
            self.app.build_controller.build_exe()
        else:
            self.app.dotnet_publish_controller.publish()
        if not self.app.building:
            self.pending = None

    def suppress_post_build(self):
        return self.pending is not None

    @property
    def timestamp(self):
        return self.combined.timestamp if self.combined.active else None

    def finished(self, mode, success):
        if self.combined.active:
            return self.combined.application_finished(mode, success)
        if not self.pending or self.pending[0] != mode:
            return False
        _, action = self.pending
        self.pending = None
        if success:
            self.handoff(mode, action=action)
        return True

    def handoff(self, mode, action=None):
        if self.app.building or self.app.installer_panel.finish_page.busy:
            return
        artifacts = self.artifacts[mode]
        if not artifacts:
            return
        artifact = artifacts[-1]
        if len(artifacts) > 1:
            labels = [f"{a.completed_at:%H:%M:%S} — {a.directory}" for a in artifacts]
            label, accepted = QInputDialog.getItem(self.app, "Choose build", "Application to package:", labels, len(labels) - 1, False)
            if not accepted:
                return
            artifact = artifacts[labels.index(label)]
        action = action or self.choose_action()
        if action is None:
            return
        try:
            self.apply_artifact(artifact, action)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.app, "Could not create installer draft", str(error))

    def apply_artifact(self, artifact, action):
        if not Path(artifact.executable).is_file():
            raise ValueError("This completed build no longer exists. Rebuild it before creating an installer.")
        entries = [("folder" if child.is_dir() else "file", str(child))
                   for child in sorted(Path(artifact.directory).iterdir())
                   if child != Path(artifact.executable)]
        panel = self.app.installer_panel
        panel._restoring = True
        try:
            if action == "new":
                restore_settings(panel, panel.default_settings)
                panel.active_preset_id = None
                panel.active_preset_name = ""
                panel.refresh_presets()
                panel.save_active_setup()
            panel.files_page.executable_input.setText(artifact.executable)
            panel.python_config_source.reset()
            panel.files_page.files_list.clear()
            for kind, path in entries:
                panel.files_page.add_paths([path], kind)
            panel.compiler_page.icon_input.setText(artifact.icon if artifact.icon and Path(artifact.icon).is_file() else "")
            panel.info_page.set_executable(artifact.executable)
            panel.compiler_page.set_executable(artifact.executable)
            if action == "new":
                panel.info_page.name_input.setText(artifact.name)
            panel.finish_page.output = None
            panel.finish_page.artifact_exists = False
            panel.finish_page.outcome = None
            panel._reachable = 1
        finally:
            panel._restoring = False
        panel.settings_changed()
        self.app.set_build_mode("installer")
        panel._show_section(1)
