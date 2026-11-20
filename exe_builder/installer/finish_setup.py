from pathlib import Path
from html import escape
import os
from queue import Queue
import threading
import time

from PySide6.QtCore import Signal, Qt, QTimer
from PySide6.QtGui import QFont, QTextDocument
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QFrame, QSizePolicy, QVBoxLayout, QWidget,
)

from .build_setup import BuildThread
from .setup_config import SetupConfig
from .setup_presets import capture_settings


def style_white_dialog(dialog):
    from exe_builder.ui.styles import CONFIRMATION_MESSAGE_BOX_STYLE
    dialog.setStyleSheet(CONFIRMATION_MESSAGE_BOX_STYLE)


def prompt_setup_name(parent, text):
    dialog = QInputDialog(parent)
    dialog.setWindowTitle("Save configuration")
    dialog.setLabelText("Saved configuration name:")
    dialog.setTextValue(text)
    style_white_dialog(dialog)
    accepted = bool(dialog.exec())
    name = dialog.textValue()
    dialog.deleteLater()
    return name, accepted


class InstallerSummary(QScrollArea):
    """Scrollable review with aligned labels and independently wrapping values."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(80)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFrameShape(QFrame.NoFrame)
        self._document = QTextDocument(self)
        self._sections = None
        self._scroll_position = 0
        self.rows = []
        self.section_headings = []

    def document(self):
        return self._document

    def toPlainText(self):
        return self._document.toPlainText()

    def set_sections(self, sections, html):
        if sections == self._sections:
            return
        self._sections = sections
        self._scroll_position = self.verticalScrollBar().value()
        self._document.setHtml(html)
        content = QWidget()
        content.setMinimumWidth(0)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(5)
        self.rows = []
        self.section_headings = []
        from exe_builder.ui.styles import Colors, qcolor_name
        for title, rows in sections:
            heading = QLabel(title)
            heading.setFont(QFont("Rubik", 12, QFont.Bold))
            layout.addSpacing(7)
            layout.addWidget(heading)
            self.section_headings.append(heading)
            for text in rows:
                label_html, separator, value_html = text.partition(":")
                if not separator:
                    label_html, value_html = "Notes", text
                if not value_html.strip():
                    value_html = "None selected"
                label_doc = QTextDocument()
                label_doc.setHtml(label_html)
                label = QLabel(label_doc.toPlainText())
                label.setTextFormat(Qt.PlainText)
                label.setFixedWidth(205)
                label.setWordWrap(True)
                value = QLabel(value_html.strip().removeprefix("<br>"))
                value.setTextFormat(Qt.RichText)
                value.setWordWrap(True)
                value.setMinimumWidth(0)
                value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                value.setStyleSheet(
                    f"QLabel {{ color: white; background-color: {qcolor_name(Colors.DISABLED_BG)}; "
                    f"border: 1px solid {qcolor_name(Colors.BORDER_DARK)}; padding: 2px 4px; }}"
                )
                for widget in (label, value):
                    widget.setFont(QFont("Rubik", 11, QFont.Bold))
                    widget.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    widget.setTextInteractionFlags(Qt.NoTextInteraction)
                    widget.setFocusPolicy(Qt.NoFocus)
                value.setMinimumHeight(value.fontMetrics().lineSpacing() * 2 + 2)
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(8)
                row.addWidget(label)
                row.addWidget(value, 1)
                layout.addLayout(row)
                self.rows.append((label, value))
        layout.addStretch()
        previous = self.takeWidget()
        self.setWidget(content)
        if previous is not None:
            previous.deleteLater()
        self._restore_scroll_position()
        QTimer.singleShot(0, self._restore_scroll_position)

    def _restore_scroll_position(self):
        self.verticalScrollBar().setValue(self._scroll_position)

    def reset_scroll(self):
        self._scroll_position = 0
        self._restore_scroll_position()

    def setPlainText(self, text):
        self.set_sections([("Summary unavailable", ["Details: " + escape(str(text))])], escape(str(text)))


class FinishSetupPage(QWidget):
    busy_changed = Signal(bool)
    completed = Signal()

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.worker = None
        self.output = None
        self.artifact_exists = False
        self.outcome = None
        self._cancelling = False
        self._artifact_revision = 0
        self._artifact_thread = None
        self._artifact_results = Queue()
        self._artifact_next_check = 0
        self._artifact_action = None
        self.setObjectName("finishSetupPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 24, 36, 16)
        layout.setSpacing(12)
        heading = QLabel("Build Summary")
        layout.addWidget(heading)
        intro = QLabel("Review your settings, then build the installer EXE. You can share it or run it to install your application.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.summary = InstallerSummary()
        layout.addWidget(self.summary, 1)
        self.status = QLabel("Ready to build.")
        self.status.setFont(QFont("Rubik", 12, QFont.Bold))
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setFormat("%p%")
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Save configuration")
        self.save_button.setAccessibleName("Save current installer configuration")
        self.save_button.setFont(QFont("Rubik", 12, QFont.Bold))
        self.save_button.setFixedSize(205, 28)
        self.save_button.clicked.connect(self.save_setup)
        self.build_button = QPushButton("Build Installer")
        self.build_button.clicked.connect(self.build)
        self.run_button = QPushButton("Run Installer")
        self.run_button.clicked.connect(self.run_setup)
        self.folder_button = QPushButton("Open Output Folder")
        self.folder_button.clicked.connect(self.open_folder)
        for button in (self.build_button, self.run_button, self.folder_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.saved_setups_section = QWidget()
        saved_layout = QVBoxLayout(self.saved_setups_section)
        saved_layout.setContentsMargins(0, 0, 0, 0)
        saved_layout.setSpacing(16)
        self.saved_setups_label = QLabel("Saved configurations")
        from exe_builder.ui.styles import button_base
        self.saved_setups_label.setFont(QFont("Rubik", 12, QFont.Bold))
        self.saved_setups_label.setAlignment(Qt.AlignCenter)
        saved_layout.addWidget(self.saved_setups_label)
        self.save_button.setStyleSheet(
            button_base() + "QPushButton { padding: 0px 9px; }"
            "QPushButton:disabled { background: #3c3c3c; color: #aaaaaa; }"
        )
        saved_controls = QHBoxLayout()
        saved_controls.setContentsMargins(0, 0, 0, 0)
        saved_controls.setSpacing(8)
        saved_controls.addWidget(self.save_button)
        saved_controls.addWidget(window.build_preset_dropdown, 1)
        saved_controls.addWidget(window.delete_setup_button)
        saved_layout.addLayout(saved_controls)
        layout.addWidget(self.saved_setups_section)
        self.backup_section = QWidget()
        backup_layout = QVBoxLayout(self.backup_section)
        backup_layout.setContentsMargins(0, 0, 0, 0)
        backup_layout.setSpacing(16)
        backup_label = QLabel("Configuration backup")
        backup_label.setFont(self.saved_setups_label.font())
        backup_label.setAlignment(Qt.AlignCenter)
        backup_layout.addWidget(backup_label)
        backup_controls = QHBoxLayout()
        backup_controls.setSpacing(8)
        backup_controls.addStretch()
        self.export_setups_button = QPushButton("Export configurations")
        self.import_setups_button = QPushButton("Import configurations")
        for button in (self.export_setups_button, self.import_setups_button):
            button.setFixedSize(225, 28)
            button.setFont(self.save_button.font())
            button.setStyleSheet(button_base() + "QPushButton { padding: 0px 9px; }")
            backup_controls.addWidget(button)
        backup_controls.addStretch()
        backup_layout.addLayout(backup_controls)
        layout.addWidget(self.backup_section)
        self.export_setups_button.setToolTip("Back up all saved installer configurations to JSON. Source files and passwords are excluded.")
        self.import_setups_button.setToolTip("Merge installer configurations from a JSON backup into your saved configurations.")
        self.export_setups_button.clicked.connect(window.export_setups)
        self.import_setups_button.clicked.connect(lambda: window.import_setups())
        self.save_status = QLabel()
        self.save_status.setTextFormat(Qt.TextFormat.PlainText)
        self.save_status.setWordWrap(True)
        self.save_status.setVisible(False)
        layout.addWidget(self.save_status)
        self.details_toggle = QCheckBox("Show build details")
        layout.addWidget(self.details_toggle)
        self.details = QPlainTextEdit()
        self.details.setFont(QFont("Rubik", 12, QFont.Bold))
        self.details.setReadOnly(True)
        self.details.setMaximumBlockCount(2000)
        self.details.setVisible(False)
        self.details_toggle.toggled.connect(self.show_build_details)
        layout.addWidget(self.details, 1)
        self.update_actions()
        self.artifact_timer = QTimer(self)
        self.artifact_timer.setInterval(100)
        self.artifact_timer.timeout.connect(self.check_artifact)
        self.artifact_timer.start()

    def check_artifact(self):
        """Poll plain worker results without blocking Qt on filesystem access."""
        while not self._artifact_results.empty():
            output, revision, exists = self._artifact_results.get_nowait()
            if (output, revision) != (self.output, self._artifact_revision):
                continue
            self.artifact_exists = exists
            self.update_actions()
            action, self._artifact_action = self._artifact_action, None
            if exists and action and action[1:] == (output, revision) and not self.busy:
                action = action[0]
                try:
                    target = output if action == "run" else Path(output).parent
                    os.startfile(str(target))
                except OSError as error:
                    self.status.setText(f"Could not {'run installer' if action == 'run' else 'open folder'}: {error}")
        if self._artifact_thread is not None and self._artifact_thread.is_alive():
            return
        if self.busy or not self.output:
            self._artifact_action = None
            return
        if time.monotonic() < self._artifact_next_check:
            return
        output, revision = self.output, self._artifact_revision
        results = self._artifact_results

        def probe():
            try:
                exists = Path(output).is_file()
            except OSError:
                exists = False
            results.put((output, revision, exists))

        self._artifact_next_check = time.monotonic() + 2
        self._artifact_thread = threading.Thread(target=probe, daemon=True,
                                                 name="Installer output check")
        self._artifact_thread.start()

    def request_artifact_action(self, action):
        if self.busy or not self.output:
            return
        # Invalidate an in-flight periodic check; clicks require a fresh probe.
        self._artifact_revision += 1
        self._artifact_action = (action, self.output, self._artifact_revision)
        self._artifact_next_check = 0
        self.check_artifact()

    def show_build_details(self, visible):
        self.summary.setVisible(not visible)
        self.saved_setups_section.setVisible(not visible)
        self.backup_section.setVisible(not visible)
        self.details.setVisible(visible)

    @property
    def busy(self):
        return self.worker is not None and self.worker.isRunning()

    def prepare(self, build_error=None):
        try:
            config = SetupConfig.from_window(self.window)
            self.update_summary(config)
        except Exception as error:
            self.summary.setPlainText(str(error))
        self.summary.reset_scroll()
        if self.outcome is None:
            self.status.setText("Ready to build. Click Build Installer to create your installer.")
            self.progress.setRange(0, 100)
            self.progress.setValue(0)
        self.build_button.setText("Build Again" if self.output else "Build Installer")
        self.update_actions(build_error=build_error)

    def summary_text(self, config):
        """Return the review as plain text for callers that do not need colours."""
        document = QTextDocument()
        document.setHtml(self.summary_html(config))
        return document.toPlainText()

    def summary_sections(self, config):
        # Display paths without resolving them on a potentially slow filesystem.
        from PySide6.QtCore import QStandardPaths
        output_folder = Path(config.output_folder or QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DesktopLocation))
        output = output_folder / (config.filename + ".exe")

        def value(text):
            return escape(str(text or "Not specified"))

        def yes_no(checked):
            return "Yes" if checked else "No"

        from .theme import SUCCESS

        def path_row(label, path, placeholder="Not specified", note=""):
            label = escape(label)
            rendered = (f'<br><span style="color: {SUCCESS};">{escape(str(path))}</span>'
                        if path else " " + escape(placeholder))
            return label + ":" + rendered + escape(note)

        preview, _, preview_note = self.window.folder_page.preview.text().partition("\n")
        _, _, preview_path = preview.partition(": ")
        preview_row = path_row("Example installation path", preview_path) if config.location != 2 or config.custom_location else "Example installation path: Enter a custom location above."
        if preview_note:
            preview_row += "<br>" + escape(preview_note)

        shortcuts = config.shortcuts
        inactive = " (inactive without a Start Menu folder)" if shortcuts["no_folder"] else ""
        sections = [
            ("Application Information", [
                f"Name: {value(config.name)}",
                f"Version: {value(config.version)}",
                f"Publisher: {value(config.publisher)}",
                f"Website: {value(config.website)}",
            ]),
            ("Application Folder", [
                f"Installation location: {escape(self.window.folder_page.location_input.currentText())}",
                path_row("Custom location", config.custom_location, note=" (inactive)" if config.location != 2 else ""),
                path_row("Application folder", config.folder),
                preview_row,
                f"Allow installation folder changes: {yes_no(config.allow_folder_change)}",
            ]),
            ("Application Files", [
                path_row("Main executable", config.executable),
                f"Launch after installation: {yes_no(config.launch)}",
                "Additional files and folders: " + ("See below" if config.files else "None selected"),
                *[path_row(kind.capitalize(), path) for kind, path in config.files],
            ]),
            ("Application Shortcuts", [
                f"Shortcut directly in the Start Menu: {yes_no(shortcuts['no_folder'])}",
                path_row("Start Menu folder", shortcuts["folder"], note=inactive),
                f"Allow Start Menu folder name changes: {yes_no(shortcuts['change'])}{inactive}",
                f"Allow skipping Start Menu folder creation: {yes_no(shortcuts['skip'])}{inactive}",
                f"Website shortcut: {yes_no(shortcuts['website'])}{inactive}",
                f"Desktop shortcut: {yes_no(shortcuts['desktop'])}",
            ]),
            ("Application Uninstaller", [
                f"Create uninstaller: {yes_no(config.uninstaller['enabled'])}",
                f"Show in Windows Settings &gt; Installed apps: {yes_no(config.uninstaller['enabled'] and config.uninstaller['register'])}",
                "Files added or changed by the user will be kept.",
            ]),
            ("Application Documentation", [
                path_row("Licence agreement file", config.documents["license"]),
                path_row("Information before installation", config.documents["before"]),
                path_row("Information after installation", config.documents["after"]),
            ]),
            ("Installation Mode", [
                "Default installation mode: " + ("All users (requires administrator permission)" if config.mode == "admin"
                                           else "Current user only"),
                f"Allow command-line installation mode changes: {yes_no(config.override_mode)}",
                f"Prompt for install mode: {yes_no(config.ask_mode)}",
            ]),
            ("Compiler Settings", [
                path_row("Python interpreter", config.build_python, "Not selected"),
                f"Python version: {escape(self.window.python_version or 'Not checked')}",
                path_row("Output folder", output_folder, note=" (default)" if not config.output_folder else ""),
                path_row("Installer filename", config.filename + ".exe"),
                path_row("Installer EXE", output),
                path_row("Installer icon", config.icon, "Default installer icon"),
                "Installer password: " + ("Set (hidden)" if config.password else
                                      "Re-entry required" if self.window.compiler_page.needs_password()
                                      else "Not set"),
                "Encrypt packaged files: " + (
                    "Yes (after password re-entry)" if self.window.compiler_page.needs_password()
                    and self.window.compiler_page.encrypt_preference else yes_no(config.encrypt)),
            ]),
        ]
        return sections

    def update_summary(self, config):
        sections = self.summary_sections(config)
        self.summary.set_sections(sections, self._summary_html(sections))

    def summary_html(self, config):
        return self._summary_html(self.summary_sections(config))

    @staticmethod
    def _summary_html(sections):
        return '<div style="color: white;">' + "".join(
            f'<p style="margin-top: 12px; margin-bottom: 6px;"><b>{escape(title)}</b></p>'
            + "".join(f'<p style="margin-top: 0px; margin-bottom: 8px;">{row}</p>' for row in rows)
            for title, rows in sections) + "</div>"

    def update_actions(self, build_error=None):
        valid = self.output is not None and self.artifact_exists
        self.run_button.setEnabled(valid and not self.busy)
        self.folder_button.setEnabled(valid and not self.busy)
        if build_error is None:
            build_error = self.window.build_error()
        ready = not self.busy and not build_error
        self.build_button.setEnabled(self.busy or ready)
        from exe_builder.ui.styles import Colors, filled_button, build_disabled_button
        run_style = filled_button(Colors.SUCCESS) if self.run_button.isEnabled() else build_disabled_button()
        if self.run_button.styleSheet() != run_style:
            self.run_button.setStyleSheet(run_style)
        style = filled_button(Colors.TITLE_BG if self.busy else Colors.SUCCESS) if self.busy or ready else build_disabled_button()
        if self.build_button.styleSheet() != style:
            self.build_button.setStyleSheet(style)
        self.save_button.setEnabled(
            not self.busy and not self.window.host.building
            and (not self.window.active_preset_id
                 or self.window._saved_preset_settings is None
                 or capture_settings(self.window, normalize=False)
                 != self.window._saved_preset_settings)
        )

    def save_setup(self):
        if self.busy or self.window.host.building:
            return
        self.window.refresh_timer.stop()
        self.window.check_sources(("save",))

    def _save_checked_setup(self):
        if self.busy or self.window.host.building:
            return
        preset_id = self.window.active_preset_id
        name = self.window.active_preset_name
        if not preset_id:
            name, accepted = prompt_setup_name(
                self, self.window.info_page.name_input.text().strip())
            if not accepted:
                return
        try:
            if not preset_id:
                presets, _ = self.window.preset_store.list_presets()
                existing = next((item for item in presets if item["name"].casefold() == name.strip().casefold()), None)
                preset_id = existing["id"] if existing else None
            saved = self.window.preset_store.save(name, capture_settings(self.window), preset_id)
            self.window.active_preset_id = saved["id"]
            self.window.active_preset_name = saved["name"]
            self.window.refresh_presets(saved["id"])
            self.window.save_active_setup()
            self.save_status.clear()
            self.save_status.hide()
        except (OSError, ValueError) as error:
            self.save_status.setText(f"Could not save configuration: {error}")
            self.save_status.setVisible(True)

    def build(self):
        if self.busy:
            self.cancel_build()
            return
        self.window.compiler_page.normalize_filename()
        self.status.setText("Checking installer settings...")
        self.window.refresh(purpose=("build",))

    def build_validated(self, result):
        if self.busy or self.window.host.build_mode != "installer":
            return
        try:
            error = result.build_error
            if error:
                raise ValueError(error)
            config = result.config
            if config.application_from_combined:
                raise ValueError("Use the Build EXE + Installer page to build both outputs.")
            if result.output_exists and QMessageBox.question(
                self, "Replace installer EXE?", f"Replace the existing installer EXE?\n{result.output_path}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            # The confirmation dialog runs a nested event loop. Edits or mode
            # changes during it must not start a build of an obsolete snapshot.
            if (self.window._validation_pending or self.window.host.build_mode != "installer"
                    or SetupConfig.from_window(self.window) != config):
                return
        except Exception as error:
            self.status.setText(str(error))
            return
        self.start_config(config)

    def start_config(self, config, output_guard=None):
        """Compile a checked snapshot for either manual or combined builds."""
        if self.busy:
            raise ValueError("An installer build is already running.")
        self._artifact_revision += 1
        self._artifact_action = None
        self.outcome = None
        self._cancelling = False
        self.status.setStyleSheet("color: white;")
        self.details.clear()
        self.details_toggle.setChecked(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.worker = BuildThread(config, self)
        self.worker.output_guard = output_guard
        self.worker.progress.connect(self.update_progress)
        self.worker.stage.connect(self.status.setText)
        self.worker.log.connect(self.append_build_log)
        self.worker.succeeded.connect(self.on_success)
        self.worker.failed.connect(self.on_failure)
        self.worker.cancelled.connect(self.on_cancelled)
        self.worker.finished.connect(self.on_stopped)
        self.worker.start()
        self.busy_changed.emit(True)
        self.update_actions()

    def append_build_log(self, text):
        if text and not self._cancelling:
            self.details.appendPlainText(text)

    def update_progress(self, value):
        if not self._cancelling:
            self.progress.setValue(value)

    def on_success(self, output):
        self._artifact_revision += 1
        self._artifact_next_check = 0
        self.output = output
        self.artifact_exists = True
        self.outcome = "success"
        from exe_builder.ui.styles import Colors, qcolor_name
        self.status.setStyleSheet(f"color: {qcolor_name(Colors.SUCCESS)};")
        self.status.setText("Your installer EXE is ready. Run Installer to install this application, or Open Output Folder to share the EXE.")
        self.completed.emit()

    def on_failure(self, message):
        self.outcome = "failure"
        from exe_builder.ui.styles import Colors, qcolor_name
        self.status.setStyleSheet(f"color: {qcolor_name(Colors.ERROR)};")
        self.status.setText("Build failed: " + message)
        self.details_toggle.setChecked(True)

    def on_cancelled(self):
        self._cancelling = True
        self.details.clear()
        self.outcome = "cancelled"
        self.status.setText("Build cancelled. Your settings are preserved.")

    def on_stopped(self):
        self.progress.setValue(100 if self.outcome == "success" else 0)
        self.build_button.setText("Build Again" if self.output else "Retry Build")
        self.busy_changed.emit(False)
        self.update_actions()

    def cancel_build(self):
        if self.busy:
            self._cancelling = True
            self.details.clear()
            self.status.setText("Cancelling build and cleaning temporary files...")
            self.worker.cancel()

    def run_setup(self):
        self.request_artifact_action("run")

    def open_folder(self):
        self.request_artifact_action("folder")
