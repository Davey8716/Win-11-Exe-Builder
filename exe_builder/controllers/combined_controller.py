"""The explicit configure-two-pages, build-both workflow."""
from dataclasses import dataclass, replace
from datetime import datetime
from html import escape
from pathlib import Path
import os
import subprocess
import tempfile

from PySide6.QtCore import QFileSystemWatcher, QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QVBoxLayout, QWidget, QScrollArea)

from ..build.datetime_build_options import DATETIME_FORMAT_REGIONS
from ..build.external_python import external_python_environment
from ..build.self_update import is_frozen_self_target, path_is_within
from ..installer.setup_config import SetupConfig
from ..installer.validation import ValidationCoordinator, validate_snapshot
from ..ui.build_summary import BuildSummary, SummaryPathRow
from ..installer.summary_paths import installation_folder, start_menu_folder
from ..ui.styles import (BUILD_ACTION_BUTTON_SIZE, Colors, MAIN_FRAME_STYLE,
                         button_base, build_disabled_button, build_mode_button_font, filled_button,
                         COMBO_BOX_STYLE, qcolor_name)
from .dotnet_publish_controller import DOTNET_BUILD_ALL_SEQUENCES, dotnet_output_name


@dataclass
class CombinedCheck(SetupConfig):
    application_mode: str = ""
    application_python: str = ""
    application_project: str = ""
    application_outputs: tuple = ()
    installer_outputs: tuple = ()


def file_stamp(path):
    try:
        stat = Path(path).stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns
    except FileNotFoundError:
        return None


def validate_combined(config, password, artifact, check):
    # Planned sibling folders are created only when their installer stage starts.
    folder = Path(config.output_folder)
    validation_config = replace(config, output_folder=str(folder.parent)) if not folder.exists() else config
    result = validate_snapshot(validation_config, password, artifact, check)
    result.config = config
    result.output_path = str(config.output)
    result.output_exists = config.output.exists()
    if result.build_error:
        return result
    try:
        check()
        if getattr(config, "application_mode", ""):
            command = ([config.application_python, "-m", "PyInstaller", "--version"]
                       if config.application_mode == "python" else ["dotnet", "--version"])
            with external_python_environment() as env:
                probe = subprocess.run(command, capture_output=True, timeout=20, env=env,
                    cwd=str(Path(config.application_project).parent), creationflags=0x08000000)
            if probe.returncode:
                raise ValueError("The selected application compiler is unavailable. Configure the EXE builder first.")
            for target in config.application_outputs:
                if path_is_within(config.application_project, target):
                    raise ValueError("Application output would replace the source project.")
                if is_frozen_self_target(target):
                    raise ValueError("Choose a separate application output folder when building this running builder.")
            for output in config.installer_outputs:
                folder = Path(output).parent
                if folder.exists() and not folder.is_dir():
                    raise ValueError(f"Installer folder destination is a file: {folder}")
                if len(folder.name) > 255:
                    raise ValueError("Installer folder name is too long. Choose a shorter EXE name.")
                if len(Path(output).name) > 255:
                    raise ValueError("Installer filename is too long. Choose a shorter setup filename.")
                if Path(output).exists() and not Path(output).is_file():
                    raise ValueError("An installer destination is a directory. Choose another installer filename.")
                if any(path_is_within(output, target) for target in config.application_outputs):
                    raise ValueError("Save installers outside the generated application folders.")
            for parent in {str(Path(p).parent) for p in (*config.application_outputs, *config.installer_outputs)}:
                check()
                probe_parent = Path(parent)
                # Combined installer folders are deliberately created only
                # after the EXE succeeds. Probe the nearest existing ancestor
                # when the planned output path has multiple missing levels.
                while not probe_parent.exists() and probe_parent != probe_parent.parent:
                    probe_parent = probe_parent.parent
                if not probe_parent.is_dir():
                    raise ValueError(f"Output folder parent is not a directory: {probe_parent}")
                with tempfile.TemporaryFile(dir=probe_parent):
                    pass
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        result.build_error = str(error)
    return result


class CombinedController(QWidget):
    def __init__(self, app, workflow):
        super().__init__()
        self.setFont(QFont("Rubik", 11))
        self.app, self.workflow = app, workflow
        self.active = False
        self.phase = "idle"
        self.timestamp = None
        self.context = None
        self.checked = None
        self.pending_check = False
        self.template = None
        self.plans = []
        self.queue = []
        self.outputs = []
        self.cancelled = False
        self.failure = ""
        self.validation = ValidationCoordinator(self, validator=validate_combined)
        self.validation.completed.connect(self.validated)
        self.navigation_buttons = []
        self.configuration_cards = []
        self._showing_build_logs = False
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        header = QWidget()
        header.setFixedHeight(44)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(5, 0, 0, 0)
        self.title_options_slot = QWidget()
        self.title_options_slot.setFixedSize(195, 34)
        self.title_options_layout = QHBoxLayout(self.title_options_slot)
        self.title_options_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.addWidget(self.title_options_slot, alignment=Qt.AlignLeft | Qt.AlignVCenter)
        header_layout.addStretch()
        root.addWidget(header)
        shell = QHBoxLayout()
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        root.addLayout(shell, 1)
        sidebar = QWidget()
        sidebar.setFixedWidth(205)
        sidebar.setStyleSheet("background: #19232d;")
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(10, 8, 10, 8)
        nav.setSpacing(4)
        for label, mode in (("C# .NET", "dotnet"), ("Python", "python"),
                            ("Installer Builder", "installer"), ("Build EXE + Installer", "combined")):
            button = QPushButton(label)
            button.setFont(build_mode_button_font())
            button.setCheckable(True)
            button.setMinimumHeight(30)
            button.clicked.connect(lambda _, m=mode: app.set_build_mode(m))
            nav.addWidget(button)
            self.navigation_buttons.append((button, mode))
        nav.addStretch()
        shell.addWidget(sidebar)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 16, 28, 16)
        title_layout = QHBoxLayout()
        title = QLabel("Build EXE + Installer")
        title.setFont(QFont("Rubik", 18, QFont.Bold))
        title_layout.addWidget(title)
        title_layout.addStretch()
        layout.addLayout(title_layout)
        source_row = QHBoxLayout()
        source_label = QLabel("EXE builder")
        source_label.setFont(QFont("Rubik", 11, QFont.Bold))
        source_row.addWidget(source_label)
        self.source = QComboBox()
        self.source.addItem("Python", "python")
        self.source.addItem("C# .NET", "dotnet")
        self.source.setFont(QFont("Rubik", 12))
        self.source.setStyleSheet(COMBO_BOX_STYLE)
        source_row.addWidget(self.source)
        source_row.addStretch()
        layout.addLayout(source_row)
        self.application_summary, self.application_status, self.configure_exe = self.card(layout, "EXE", "Configure EXE")
        self.installer_summary, self.installer_status, self.configure_installer = self.card(layout, "Installer", "Configure Installer")
        self.configure_exe.clicked.connect(self.open_application)
        self.configure_installer.clicked.connect(self.open_installer)
        self.status = QLabel("Configure the EXE and installer to begin.")
        self.status.setFont(QFont("Rubik", 12, QFont.Bold))
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setFont(QFont("Rubik", 11, QFont.Bold))
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.application_progress_timer = QTimer(self)
        self.application_progress_timer.timeout.connect(self.advance_application_progress)
        layout.addWidget(self.progress)
        self.start = QPushButton("Build Both")
        self.start.setFont(QFont("Rubik", 12, QFont.Bold))
        self.start.setFixedSize(*BUILD_ACTION_BUTTON_SIZE)
        self.start.setToolTip("Build the EXE, then build its installer.")
        self.start.clicked.connect(self.start_or_cancel)
        self.run_button = QPushButton("Run Installer")
        self.folder_button = QPushButton("Open Output Folder")
        for button in (self.run_button, self.folder_button):
            button.setFont(QFont("Rubik", 12, QFont.Bold))
            button.setFixedSize(*BUILD_ACTION_BUTTON_SIZE)
            button.setEnabled(False)
            button.setStyleSheet(build_disabled_button())
        self.run_button.setToolTip("Run the most recently completed installer.")
        self.run_button.clicked.connect(self.run_setup)
        self.folder_button.setToolTip("Open the folder containing the most recently completed output.")
        self.folder_button.clicked.connect(self.open_folder)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.start)
        actions.addWidget(self.run_button)
        actions.addWidget(self.folder_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.latest_result = None
        self.result_watcher = QFileSystemWatcher(self)
        self.result_watcher.fileChanged.connect(self.update_result_actions)
        self.result_watcher.directoryChanged.connect(self.update_result_actions)
        self.details = QPlainTextEdit()
        self.details.setFont(QFont("Rubik", 12, QFont.Bold))
        self.details.setReadOnly(True)
        self.details.setMaximumBlockCount(2000)
        self.details.setMinimumHeight(110)
        self.details.hide()
        layout.addWidget(self.details, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        shell.addWidget(scroll, 1)
        self.setStyleSheet("QLabel { color: white; } QPlainTextEdit, QListWidget { background: #263342; color: white; }"
            "QPushButton { background: #4a6fa8; color: white; border: 2px solid black; border-radius: 4px; padding: 4px; }"
            "QPushButton:disabled { background: #3c3c3c; color: #aaaaaa; }"
            "QProgressBar { background: #19232d; color: white; border: 1px solid black; text-align: center; }"
            f"QProgressBar::chunk {{ background: {qcolor_name(Colors.SUCCESS)}; }}")
        self.source.currentIndexChanged.connect(self.source_changed)

    def card(self, layout, heading, action):
        frame = QFrame()
        frame.setObjectName("configurationFrame")
        frame.setProperty("buildReady", False)
        frame.setStyleSheet(MAIN_FRAME_STYLE + f"""
            QFrame#configurationFrame {{
                border: 2px solid {qcolor_name(Colors.SUCCESS)};
            }}
            QFrame#configurationFrame[buildReady="false"] {{
                border-color: {qcolor_name(Colors.ERROR)};
            }}
        """)
        content = QVBoxLayout(frame)
        title = QLabel(heading)
        title.setFont(QFont("Rubik", 14, QFont.Bold))
        summary, status, button = BuildSummary(), QLabel(), QPushButton(action)
        summary.pathActivated.connect(self.app.ui_handlers.open_summary_path_in_explorer)
        button.setFont(QFont("Rubik", 12, QFont.Bold))
        button.setFixedSize(*BUILD_ACTION_BUTTON_SIZE)
        status.setFont(QFont("Rubik", 11, QFont.Bold))
        status.setWordWrap(True)
        status.setTextFormat(Qt.PlainText)
        content.addWidget(title)
        content.addWidget(summary, 1)
        content.addWidget(status)
        content.addWidget(button, alignment=Qt.AlignHCenter)
        button.setStyleSheet(button_base())
        layout.addWidget(frame, 1)
        self.configuration_cards.append(frame)
        return summary, status, button

    @property
    def mode(self):
        return self.source.currentData()

    def source_changed(self):
        self.show_configuration()
        self.context = None
        if not getattr(self.app, "_loading_state", True):
            self.app.combined_source_mode = self.mode
            self.app.state_ctrl.save_preferences()

    def show_configuration(self):
        self._showing_build_logs = False
        for frame in self.configuration_cards:
            frame.show()
        self.details.hide()

    def show_build_logs(self):
        self._showing_build_logs = True
        for frame in self.configuration_cards:
            frame.hide()
        self.details.show()

    def open_application(self):
        self.app.set_build_mode(self.mode)
        if self.mode == "python":
            self.app.restore_python_guided_workflow()
        else:
            self.app.restore_dotnet_guided_workflow()

    def open_installer(self):
        self.app.set_build_mode("installer")
        panel = self.app.installer_panel
        section = next((i for i in range(1, 9) if panel._errors[i]), 9)
        panel._reachable = max(panel._reachable, section)
        panel._show_section(section)

    def configuration(self):
        app, panel = self.app, self.app.installer_panel
        config = SetupConfig.from_window(panel)
        config = replace(config, application_from_combined=True, executable="", files=[])
        if self.mode == "python":
            values = app._current_build_setup()
            error = "" if app.validation_controller.inputs_are_valid() else "Configure the Python interpreter, entry script, output folder and EXE name."
            source = values["script"]
        else:
            values = app._current_dotnet_build_setup()
            error = app.dotnet_publish_controller.validation_error()
            source = values["project"]
        config = replace(config, icon=values["icon"])
        sync = (panel.info_page.sync_exe_name.isChecked(), panel.compiler_page.sync_exe_name.isChecked())
        context = (self.mode, values, config, panel.compiler_page.needs_password(), sync)
        return context, source, error

    def plan_outputs(self, context, timestamp):
        mode, values, config, _, sync = context
        selection = values.get("datetime_format")
        sequence = DOTNET_BUILD_ALL_SEQUENCES.get(selection, [("", selection)])
        plans = []
        for _, date_format in sequence:
            name = dotnet_output_name(values["name"], date_format, timestamp)
            if mode == "python" and values.get("append_py_version"):
                name += "_" + self.app.build_controller._get_python_version_suffix()
            target = Path(values["output"]) / name
            base = name + "_Setup" if sync[1] else config.filename
            filename = base if len(sequence) == 1 or sync[1] else base + "_" + name
            plans.append((name, str(target), replace(config.with_executable_name(name),
                filename=filename, output_folder=str(target.with_name(name + " Installer")))))
        return plans

    def update_summary(self, context, source):
        mode, values, config, _, _ = context
        yes_no = lambda value: "Yes" if value else "No"
        def text(value):
            return escape(str(value))

        def path_value(value):
            return f'<span style="color: {qcolor_name(Colors.SUCCESS)};">{text(value)}</span>'

        def path_row(label, value, placeholder="Not configured", target=None):
            rendered = f"{text(label)}:<br>{path_value(value)}" if value else f"{text(label)}: {text(placeholder)}"
            return SummaryPathRow(rendered, value if target is None else target)

        def render(rows):
            return '<div style="color: white;">' + "<br><br>".join(rows) + "</div>"

        application = [path_row("Entry script" if mode == "python" else "Project", source),
                       path_row("Icon", values.get("icon"), "Default")]
        if mode == "python":
            application.extend([
                path_row("Python interpreter", values.get("interpreter")),
                f"Console: {'Hidden' if values.get('console_mode') == 'windowed' else 'Visible'}",
                f"Include Python version: {yes_no(values.get('append_py_version'))}"])
        else:
            application.extend([f"Runtime: {text(values.get('runtime') or 'Not configured')}",
                f"Self-contained: {yes_no(values.get('self_contained'))}",
                f"Single file: {yes_no(values.get('single_file'))}",
                f"Trim: {yes_no(values.get('trim'))}"])
        dropdown = self.app.date_time_dropdown if mode == "python" else self.app.dotnet_date_time_dropdown
        application.append(f"Date/time naming: {text(dropdown.currentText())}")
        plans = []
        if values.get("output") and values.get("name"):
            try:
                plans = self.plan_outputs(context, datetime.now())
            except (KeyError, ValueError, OSError):
                pass
        application.append(f"EXE outputs ({len(plans)}, preview): See below" if plans else "EXE output: Not configured")
        application.extend(path_row(f"Output {index}", Path(target) / (name + ".exe"))
                           for index, (name, target, _) in enumerate(plans, 1))
        resolved = plans[0][2] if plans else config
        if config.location in (0, 1):
            location = text(("Program Files", "Current user's application folder")[config.location])
            location += " / " + path_value(resolved.folder) if resolved.folder else ""
            location = SummaryPathRow("Install location:<br>" + location, installation_folder(resolved))
        elif config.location == 2:
            destination = str(Path(config.custom_location) / resolved.folder) if config.custom_location else ""
            location = path_row("Install location", destination)
        else:
            location = "Install location: Not configured"
        installer = [f"Application: {text(resolved.name or 'Not configured')}",
                     f"Version: {text(config.version or 'Not configured')}",
                     f"Publisher: {text(config.publisher or 'Not set')}",
                     location,
                     f"Install mode: {'Administrator' if config.mode == 'admin' else 'Current user'}",
                     f"Prompt for install mode: {yes_no(config.ask_mode)}",
                     f"Allow folder changes: {yes_no(config.allow_folder_change)}",
                     f"Desktop shortcut: {yes_no(config.shortcuts.get('desktop'))}",
                     path_row("Start Menu folder", resolved.shortcuts.get("folder") if not config.shortcuts.get("no_folder", True) else "", "None", target=start_menu_folder(resolved)),
                     f"Uninstaller: {yes_no(config.uninstaller.get('enabled', True))}",
                     f"Launch after installation: {yes_no(config.launch)}",
                     path_row("License", config.documents.get("license"), "None"),
                     f"Payload: Newly built EXE and all files in its output folder",
                     path_row("Installer Python", config.build_python),
                     f"Password protection: {yes_no(bool(config.password))}",
                     f"Encryption: {yes_no(config.encrypt)}",
                     f"Installer outputs ({len(plans) or 1}, preview): See below"]
        installer.extend(path_row(f"Output {index}", plan[2].output) for index, plan in enumerate(plans, 1))
        if not plans:
            installer.append(path_row("Output 1", config.output))
        self.application_summary.set_sections([("", application)], render(application))
        self.installer_summary.set_sections([("", installer)], render(installer))

    def refresh(self):
        if getattr(self.app, "_loading_state", True):
            return
        busy = self.active or self.app.building
        self.app.build_options_btn.setEnabled(not busy)
        self.source.setEnabled(not busy)
        self.configure_exe.setEnabled(not busy)
        self.configure_installer.setEnabled(not busy)
        self.update_result_actions()
        if self.active:
            self.start.setEnabled(True)
            self.start.setStyleSheet(button_base())
            return
        if self.app.build_mode != "combined":
            return
        panel = self.app.installer_panel
        if not panel._interpreter_initialized:
            panel.initialize_interpreter()
        context, source, error = self.configuration()
        values, config = context[1], context[2]
        self.update_summary(context, source)
        self.application_status.setText(error or "EXE ready to build")
        if context != self.context:
            if self._showing_build_logs and self.phase == "result":
                self.show_configuration()
            self.context = context
            self.checked = None
            self.pending_check = False
            self.validation.invalidate()
            if not error:
                try:
                    plans = self.plan_outputs(context, datetime.now())
                    self.application_summary.setToolTip("\n".join(p[1] for p in plans))
                    self.installer_summary.setToolTip("\n".join(str(p[2].output) for p in plans))
                    check_config = CombinedCheck(**vars(plans[0][2]), application_mode=self.mode,
                        application_python=values.get("interpreter", ""), application_project=source,
                        application_outputs=tuple(p[1] for p in plans), installer_outputs=tuple(str(p[2].output) for p in plans))
                    self.pending_check = True
                    self.validation.request(check_config, context[3], None, ("ready", context))
                except (KeyError, ValueError, OSError) as failure:
                    self.failure = str(failure)
        ready = not error and self.checked == context
        for frame, can_build in zip(self.configuration_cards, (not error, ready)):
            if frame.property("buildReady") != can_build:
                frame.setProperty("buildReady", can_build)
                frame.style().unpolish(frame)
                frame.style().polish(frame)
                frame.update()
        self.installer_status.setText("Checking installer settings…" if self.pending_check else
                                      "Installer ready to build" if ready else self.failure or "Configure the installer.")
        if self.phase == "idle":
            self.status.setText("Ready to build the EXE, then its installer." if ready else
                                "Checking build settings…" if self.pending_check else
                                error or ("Review the Installer card for its configuration error."
                                          if self.failure else "Configure the EXE and installer to begin."))
        self.start.setEnabled(ready and not busy)
        self.start.setStyleSheet(
            filled_button(Colors.SUCCESS) if self.start.isEnabled() else build_disabled_button())

    def validated(self, purpose, result):
        if purpose[0] == "ready":
            if purpose[1] != self.context:
                return
            self.pending_check = False
            self.failure = result.build_error
            self.checked = self.context if not result.build_error else None
            self.refresh()
        elif purpose[0] == "payload" and self.active and not self.cancelled:
            if result.build_error:
                self.complete("Installer validation failed: " + result.build_error)
                return
            try:
                self.guard_output(result.config.output)
                finish = self.app.installer_panel.finish_page
                finish.start_config(result.config, lambda p=result.config.output: self.guard_output(p))
                finish.worker.stage.connect(lambda text: self.status.setText(
                    f"Creating installer {len(self.outputs) + 1}/{len(self.plans)}: {text}"))
                finish.worker.log.connect(self.details.appendPlainText)
                finish.worker.progress.connect(self.progress.setValue)
                finish.worker.finished.connect(self.installer_stopped)
            except (ValueError, OSError) as error:
                self.complete(str(error))

    def start_or_cancel(self):
        if self.active:
            self.cancel()
            return
        context, _, error = self.configuration()
        if error or self.checked != context or self.app.building:
            self.context = None
            self.refresh()
            return
        self.timestamp = datetime.now()
        try:
            self.plans = self.plan_outputs(context, self.timestamp)
            self.approvals = {str(p[2].output): file_stamp(p[2].output) for p in self.plans}
            existing = [p for p, stamp in self.approvals.items() if stamp is not None]
            if existing and QMessageBox.question(self, "Replace installer files?",
                    "Replace these installers only after their new builds succeed?\n\n" + "\n".join(existing),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            if context != self.configuration()[0]:
                self.context = None
                self.refresh()
                return
            self.snapshot = context
            self.template = context[2]
            self.outputs = []
            self.latest_result = None
            self.update_result_actions()
            self.details.clear()
            self.show_build_logs()
            self.cancelled = False
            self.active = True
            self.phase = "application"
            self.workflow.pending = (self.mode, "combined")
            self.start.setText("Cancel")
            self.start.setStyleSheet(button_base())
            self.status.setText("Building application…")
            self.progress.setRange(0, 100)
            self.progress.setValue(0)
            self.progress.setFormat("%p% (estimated)")
            self.application_progress_timer.start(1000)
            if self.mode == "python":
                self.app.build_controller.build_exe()
            else:
                self.app.dotnet_publish_controller.publish()
            log = getattr(self.app, "debug_log_path", "")
            if log:
                self.details.appendPlainText("Application build log: " + log)
            if self.active and not self.app.building:
                self.complete("Application build could not start. Check the EXE builder's status and log.")
        except (OSError, ValueError, KeyError) as error:
            self.complete(str(error))

    def advance_application_progress(self):
        if not self.active or self.phase != "application" or self.cancelled:
            self.application_progress_timer.stop()
            return
        value = self.progress.value()
        if value < 95:
            self.progress.setValue(value + 1)
            self.application_progress_timer.setInterval(1000 + (value + 1) * 100)
        else:
            self.application_progress_timer.stop()

    def application_finished(self, mode, success):
        if not self.active or self.phase != "application" or mode != self.snapshot[0]:
            return False
        self.application_progress_timer.stop()
        log = getattr(self.app, "debug_log_path", "")
        if log:
            self.details.appendPlainText("Application build log: " + log)
        if not success or self.cancelled:
            self.complete("Build cancelled. Completed outputs are kept." if self.cancelled else "Application build failed. No installers were built; see the application build log.")
        else:
            artifacts = self.workflow.run_artifacts[mode]
            actual = {Path(a.directory).name: a for a in artifacts}
            if set(actual) != {p[0] for p in self.plans}:
                self.complete("Application outputs do not match the approved build plan. No installers were built.")
                return True
            self.queue = [(actual[name], config) for name, _, config in self.plans]
            for artifact in artifacts:
                self.add_result("Application", artifact.executable)
            self.phase = "installer"
            self.app.building = True
            self.progress.setRange(0, 100)
            self.progress.setFormat("%p%")
            self.progress.setValue(0)
            QTimer.singleShot(0, self.next_installer)
        return True

    def guard_output(self, path):
        if file_stamp(path) != self.approvals[str(path)]:
            raise ValueError(f"Installer destination changed after approval. Previous output is preserved: {path}")

    def next_installer(self):
        if not self.active or getattr(self.app, "_is_closing", False):
            return
        if self.cancelled:
            self.complete("Build cancelled. Completed outputs are kept.")
            return
        if not self.queue:
            count = len(self.outputs)
            self.complete(f"Complete — created {count} installer{'s' if count != 1 else ''}.", success=True)
            return
        artifact, template = self.queue.pop(0)
        try:
            if not Path(artifact.executable).is_file():
                raise ValueError("The completed application no longer exists.")
            files = [("folder" if p.is_dir() else "file", str(p))
                     for p in sorted(Path(artifact.directory).iterdir()) if p != Path(artifact.executable)]
            template = template.with_executable_name(Path(artifact.executable).stem)
            self.app.installer_panel.info_page.set_built_executable(artifact.executable)
            config = replace(template, executable=artifact.executable, files=files,
                application_from_combined=False, icon=artifact.icon,
                name=Path(artifact.executable).stem if self.snapshot[4][0] else template.name)
            self.current_output = str(config.output)
            self.guard_output(config.output)
            Path(config.output_folder).mkdir(exist_ok=True)
            self.status.setText(f"Creating installer {len(self.outputs) + 1}/{len(self.plans)}…")
            self.validation.request(config, False, None, ("payload",))
        except (OSError, ValueError) as error:
            self.complete(str(error))

    def installer_stopped(self):
        if not self.active:
            return
        finish = self.app.installer_panel.finish_page
        if finish.outcome == "success":
            self.outputs.append(self.current_output)
            self.add_result("Installer", self.current_output)
        if self.cancelled or finish.outcome != "success":
            self.complete("Build cancelled. Completed outputs are kept." if self.cancelled else finish.status.text())
        else:
            QTimer.singleShot(0, self.next_installer)

    def cancel(self):
        self.cancelled = True
        self.application_progress_timer.stop()
        self.status.setText("Cancelling; previous and completed outputs will be kept…")
        if self.phase == "application":
            if self.snapshot[0] == "python":
                self.app.build_cancellation.cancel_build()
            else:
                self.app.dotnet_publish_controller.cancel()
        elif self.app.installer_panel.finish_page.busy:
            self.app.installer_panel.finish_page.cancel_build()
        else:
            self.validation.invalidate()
            self.complete("Build cancelled. Completed outputs are kept.")

    def complete(self, message, *, success=False):
        self.application_progress_timer.stop()
        self.active = False
        self.phase = "result"
        self.workflow.pending = None
        self.timestamp = None
        self.app.building = False
        self.start.setText("Build Both")
        self.status.setText(message)
        self.progress.setRange(0, 100)
        self.progress.setFormat("%p%")
        self.progress.setValue(100 if success else 0)
        self.app._apply_build_mode_button_state(self.app.build_mode)
        self.refresh()
        if (success and not self.cancelled
                and not getattr(self.app, "_installer_close_pending", False)
                and not getattr(self.app, "_is_closing", False)):
            if getattr(self.app, "close_after_build_enabled", False):
                self.app.close_app()
            elif getattr(self.app, "minimize_after_build_enabled", False):
                self.app.showMinimized()

    def add_result(self, kind, path):
        self.latest_result = (kind, path)
        self.update_result_actions()

    def selected_result(self):
        return self.latest_result

    @staticmethod
    def result_exists(path):
        try:
            return Path(path).is_file()
        except OSError:
            return False

    def update_result_actions(self):
        data = self.selected_result()
        exists = bool(data and self.result_exists(data[1]))
        watching = set(self.result_watcher.files() + self.result_watcher.directories())
        paths = set()
        if data:
            paths.add(str(Path(data[1]).parent))
            if exists:
                paths.add(str(data[1]))
        if watching - paths:
            self.result_watcher.removePaths(list(watching - paths))
        if paths - watching:
            self.result_watcher.addPaths(list(paths - watching))
        available = exists and not self.active and not self.app.building
        self.folder_button.setEnabled(available)
        self.run_button.setEnabled(available and data[0] == "Installer")
        run_style = filled_button(Colors.SUCCESS) if self.run_button.isEnabled() else build_disabled_button()
        if self.run_button.styleSheet() != run_style:
            self.run_button.setStyleSheet(run_style)
        folder_style = button_base() if self.folder_button.isEnabled() else build_disabled_button()
        if self.folder_button.styleSheet() != folder_style:
            self.folder_button.setStyleSheet(folder_style)

    def open_folder(self):
        self.update_result_actions()
        if self.folder_button.isEnabled():
            try:
                os.startfile(str(Path(self.selected_result()[1]).parent))
            except OSError as error:
                self.status.setText(f"Could not open folder: {error}")

    def run_setup(self):
        self.update_result_actions()
        if self.run_button.isEnabled():
            try:
                os.startfile(self.selected_result()[1])
            except OSError as error:
                self.status.setText(f"Could not run setup: {error}")
