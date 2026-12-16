"""Guided installer workflow embedded in the EXE Builder window."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QPlainTextEdit, QTextEdit, QProgressBar, QPushButton, QRadioButton,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
    QSizePolicy, QMessageBox, QMenu,
)

from .theme import installer_stylesheet
from .application_info import ApplicationInfoPage
from .application_folder import ApplicationFolderPage
from .application_files import ApplicationFilesPage
from .application_shortcuts import ApplicationShortcutsPage
from .application_uninstaller import ApplicationUninstallerPage
from .application_documentation import ApplicationDocumentationPage
from .setup_install_mode import SetupInstallModePage
from .compiler_settings import CompilerSettingsPage
from .finish_setup import FinishSetupPage, style_white_dialog
from .source_paths import audit_sources
from .setup_config import SetupConfig
from .validation import PENDING, ValidationCoordinator
from .setup_presets import PresetStore, capture_settings, restore_settings
from .python_config_source import PythonConfigSource
from exe_builder.ui.saved_setup_context_menu import SavedSetupContextMenu
from exe_builder.ui.setup_order import order_saved_setups, saved_setup_label
from exe_builder.ui.styles import (
    Colors, qcolor_name, build_mode_button_font, vertical_scrollbar_style,
    COMBO_BOX_STYLE, button_base,
)


class InstallerPanel(QWidget):
    def __init__(self, host, preset_store=None, navigation_style=""):
        super().__init__()
        self.host = host
        self.preset_store = preset_store or PresetStore()
        self.active_preset_id = None
        self.active_preset_name = ""
        self._saved_preset_settings = None
        self._restoring = False
        self._reachable = 0
        self._section_revision = 0
        self._errors = [""] * 9
        self._validation_pending = True
        self.validation = ValidationCoordinator(self)
        self.validation.completed.connect(self._validation_completed)
        self._build_error = "Checking installer settings..."
        self._source_message = ""
        self._missing_preset_sources = {}
        self._source_pending = False
        self.python_version = ""
        self.setObjectName("installerPanel")
        self.setFont(QFont("Rubik", 11))
        self.setStyleSheet(
            installer_stylesheet(use_runtime_font=False)
            + f"QWidget#installerPanel {{ background: {qcolor_name(Colors.WINDOW)}; }}"
            + f"QPushButton:enabled:hover:!pressed {{ background: {qcolor_name(Colors.SURFACE_SELECTED_HOVER)}; }}"
            + vertical_scrollbar_style("QWidget#installerPanel")
        )
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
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
        shell.addWidget(header)
        outer = QHBoxLayout()
        shell.addLayout(outer, 1)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.sidebar = QWidget()
        self.sidebar.setFixedWidth(205)
        self.sidebar.setStyleSheet("background: #19232d;")
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(10, 8, 10, 8)
        side.setSpacing(4)
        self.mode_selector = QWidget()
        selector = QVBoxLayout(self.mode_selector)
        selector.setContentsMargins(0, 0, 0, 0)
        selector.setSpacing(4)
        self.mode_buttons = []
        for mode, text in (("dotnet", "C# .NET"), ("python", "Python")):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setFont(build_mode_button_font())
            button.setFixedHeight(30)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.clicked.connect(lambda checked=False, mode=mode: host.set_build_mode(mode))
            selector.addWidget(button)
            self.mode_buttons.append((button, mode))
        side.addWidget(self.mode_selector)
        self.installer_button = QPushButton("Installer Builder")
        self.installer_button.setCheckable(True)
        self.installer_button.setFont(build_mode_button_font())
        self.installer_button.setFixedHeight(30)
        self.installer_button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.installer_button.clicked.connect(lambda: host.set_build_mode("installer"))
        self.mode_buttons.append((self.installer_button, "installer"))
        side.addWidget(self.installer_button)
        self.nav = QListWidget()
        # The host's stylesheet is shared with the other modes.
        self.nav.setStyleSheet(navigation_style)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side.addWidget(self.nav, 1)
        outer.addWidget(self.sidebar)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)

        # Preserve section numbers used by validation and the combined workflow.
        # The former Saved Setups wizard page is no longer exposed in navigation.
        saved = QWidget()
        QVBoxLayout(saved)
        self.preset_dropdown = QComboBox()
        self.preset_dropdown.setAccessibleName("Saved installer setups")
        self.preset_dropdown.setFixedHeight(28)
        self.preset_dropdown.setMinimumWidth(0)
        self.preset_dropdown.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.preset_dropdown.setFont(QFont("Rubik", 12, QFont.Bold))
        self.preset_dropdown.setStyleSheet(COMBO_BOX_STYLE + """
            QComboBox { font: bold 12pt 'Rubik'; padding: 0px 3px; }
            QComboBox QAbstractItemView { font: bold 12pt 'Rubik'; }
        """)
        self.preset_dropdown.view().setMinimumWidth(320)
        preset_label = QLabel("Saved installer setups")
        preset_label.setBuddy(self.preset_dropdown)
        preset_label.setWordWrap(True)
        self.build_preset_dropdown = QComboBox()
        self.build_preset_dropdown.setAccessibleName("Installer saved configurations on Build page")
        self.build_preset_dropdown.setModel(self.preset_dropdown.model())
        self.build_preset_dropdown.setFont(self.preset_dropdown.font())
        self.build_preset_dropdown.setStyleSheet(self.preset_dropdown.styleSheet())
        self.build_preset_dropdown.setMinimumWidth(0)
        self.build_preset_dropdown.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.build_preset_dropdown.setFixedHeight(28)
        self.build_preset_dropdown.view().setMinimumWidth(320)
        self.delete_setup_button = QPushButton("Delete")
        self.delete_setup_button.setAccessibleName("Delete saved installer configurations")
        self.delete_setup_button.setFont(QFont("Rubik", 12, QFont.Bold))
        self.delete_setup_button.setFixedSize(110, 28)
        self.delete_setup_button.setStyleSheet(
            button_base() + "QPushButton { font: bold 12pt 'Rubik'; padding: 0px 9px; }")
        self.delete_setup_button.setEnabled(False)
        self.delete_setup_menu = QMenu(self.delete_setup_button)
        self.delete_setup_menu.setFont(QFont("Rubik", 12, QFont.Bold))
        self.delete_setup_menu.setStyleSheet(
            "QMenu { background: #3a4860; color: white; border: 1px solid black; "
            "font: bold 12pt 'Rubik'; }"
            "QMenu::item { padding: 6px 12px; }"
            "QMenu::item:selected { background: #4a6fa8; }"
            "QMenu::item:disabled { color: #aaaaaa; }")
        self.delete_selected_setup_action = self.delete_setup_menu.addAction("Delete selected configuration")
        self.delete_all_setups_action = self.delete_setup_menu.addAction("Delete all configurations")
        self.delete_selected_setup_action.triggered.connect(self.delete_selected_setup)
        self.delete_all_setups_action.triggered.connect(self.delete_all_setups)
        self.delete_setup_button.setMenu(self.delete_setup_menu)
        for dropdown in (self.preset_dropdown, self.build_preset_dropdown):
            dropdown.currentIndexChanged.connect(
                lambda index, source=dropdown: self.sync_preset_selection(source, index))
            dropdown.activated.connect(
                lambda index: self.activate_preset(index) if index > 0 else None)
        self.setup_context_menu = SavedSetupContextMenu(
            self.preset_dropdown,
            lambda row: self.preset_dropdown.itemData(row),
            self.delete_setup,
            lambda: self.finish_page.busy or self.host.building,
        )
        self.preset_warning = QLabel()
        self.preset_warning.setFont(QFont("Rubik", 11, QFont.Bold))
        self.preset_warning.setWordWrap(True)
        self.preset_warning.setTextFormat(Qt.PlainText)
        self.info_page = ApplicationInfoPage()
        self.folder_page = ApplicationFolderPage()
        self.files_page = ApplicationFilesPage()
        self.shortcuts_page = ApplicationShortcutsPage()
        self.uninstaller_page = ApplicationUninstallerPage()
        self.documentation_page = ApplicationDocumentationPage(defer_validation=True)
        self.install_mode_page = SetupInstallModePage()
        self.compiler_page = CompilerSettingsPage(defer_validation=True)
        self.finish_page = FinishSetupPage(self)
        self.python_config_source = PythonConfigSource(self)
        info_layout = self.info_page.layout()
        for index, widget in enumerate((preset_label, self.preset_dropdown, self.preset_warning)):
            info_layout.insertWidget(index, widget)
        self.sections = [
            ("Saved Configurations", saved), ("Application Info", self.info_page),
            ("Application Folder", self.folder_page), ("Application Files", self.files_page),
            ("Shortcuts", self.shortcuts_page), ("Uninstaller", self.uninstaller_page),
            ("Documentation", self.documentation_page), ("Installation Mode", self.install_mode_page),
            ("Compiler Settings", self.compiler_page), ("Build Installer", self.finish_page),
        ]
        self.frames, self.continue_buttons = [], []
        for index, (name, content) in enumerate(self.sections):
            # Match the other build pages without changing sidebar typography.
            content.setFont(QFont("Rubik", 11, QFont.Bold))
            self.nav.addItem(name)
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(20, 20, 20, 20)
            title = QLabel("Installer Builder")
            title.setFont(QFont("Rubik", 18, QFont.Bold))
            page_layout.addWidget(title)
            frame = QFrame()
            frame.setObjectName(f"installerSection{index}")
            frame_layout = QVBoxLayout(frame)
            frame_layout.setContentsMargins(4, 4, 4, 4)
            frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            # Source pages used fixed widths appropriate to a separate window.
            for field in content.findChildren(QLineEdit) + content.findChildren(QComboBox):
                field.setMinimumWidth(0)
                field.setMaximumWidth(16777215)
            if content is self.compiler_page:
                self.compiler_page.apply_compact_field_widths()
            choices = content.findChildren(QCheckBox) + content.findChildren(QRadioButton)
            controls = content.findChildren(QPushButton) + choices
            for kind in (QLineEdit, QComboBox, QListWidget, QPlainTextEdit, QTextEdit, QProgressBar):
                controls.extend(content.findChildren(kind))
            for control in controls:
                if not control.testAttribute(Qt.WA_SetFont):
                    control.setFont(QFont("Rubik", 11, QFont.Bold))
            for label in content.findChildren(QLabel):
                if not label.testAttribute(Qt.WA_SetFont):
                    label.setFont(QFont("Rubik", 11, QFont.Bold))
                label.setWordWrap(True)
                label.setTextFormat(Qt.PlainText)
                label.setMinimumWidth(0)
                label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            for checkbox in choices:
                if not checkbox.toolTip():
                    checkbox.setToolTip(checkbox.text())
                # Qt checkboxes do not wrap; retain the full wording beside the indicator.
                lines = [""]
                for word in checkbox.text().split():
                    candidate = (lines[-1] + " " + word).strip()
                    if checkbox.fontMetrics().horizontalAdvance(candidate) > 450 and lines[-1]:
                        lines.append(word)
                    else:
                        lines[-1] = candidate
                checkbox.setText("\n".join(lines))
            first = content.layout().itemAt(0)
            if first and isinstance(first.widget(), QLabel):
                first.widget().setFont(QFont("Rubik", 14, QFont.Bold))
            content_layout = content.layout()
            content_layout.setContentsMargins(6, 6, 6, 6)
            # Spare height belongs below the form, outside its readiness border.
            while content_layout.count():
                last = content_layout.itemAt(content_layout.count() - 1)
                if last.spacerItem() is None:
                    break
                content_layout.takeAt(content_layout.count() - 1)
            frame_layout.addWidget(content)
            if content is self.finish_page:
                frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            page_layout.addWidget(frame, 1 if content is self.finish_page else 0)
            self.frames.append(frame)
            if index < 9:
                button = QPushButton("Continue" if index else "Load Configuration and Continue")
                button.setFont(QFont("Rubik", 12, QFont.Bold))
                button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                button.clicked.connect(lambda checked=False, index=index: self.advance(index))
                page_layout.addWidget(button, alignment=Qt.AlignLeft | Qt.AlignTop)
                self.continue_buttons.append(button)
            if content is not self.finish_page:
                page_layout.addStretch()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.pages.addWidget(scroll)
        self.nav.item(0).setHidden(True)
        for control in (
            self.finish_page.build_button, self.finish_page.run_button,
            self.finish_page.folder_button, self.finish_page.status,
        ):
            control.setFont(QFont("Rubik", 12, QFont.Bold))

        self.info_page.name_input.textChanged.connect(self.folder_page.set_application_name)
        self.info_page.name_input.textChanged.connect(self.shortcuts_page.set_application_name)
        self.files_page.executable_input.textChanged.connect(self.info_page.set_executable)
        self.files_page.executable_input.textChanged.connect(self.compiler_page.set_executable)
        self.info_page.website_input.textChanged.connect(self.shortcuts_page.website_input.setText)
        self.shortcuts_page.website_input.textChanged.connect(self.info_page.website_input.setText)
        self.default_settings = capture_settings(self)
        self._interpreter_initialized = False
        self.compiler_page.python_input.textChanged.connect(self.save_interpreter)
        self.compiler_page.python_check.clicked.connect(self.refresh)
        self.refresh_presets()
        self.compiler_page.output_folder_committed.connect(self.save_output_folder)
        self.finish_page.busy_changed.connect(self.on_build_busy)
        self.finish_page.completed.connect(self.refresh)
        self.nav.currentRowChanged.connect(self.show_section)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(120)
        self.refresh_timer.timeout.connect(self.refresh)
        for _, content in self.sections[1:9]:
            for field in content.findChildren(QLineEdit):
                field.textChanged.connect(self.settings_changed)
            for field in content.findChildren(QCheckBox) + content.findChildren(QRadioButton):
                field.toggled.connect(self.settings_changed)
            for field in content.findChildren(QComboBox):
                if field is not self.python_config_source.dropdown:
                    field.currentIndexChanged.connect(self.settings_changed)
        model = self.files_page.files_list.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.dataChanged):
            signal.connect(self.settings_changed)
        self._reachable = 1
        self.pages.setCurrentIndex(1)
        self.nav.setCurrentRow(1)
        self.source_audit = ValidationCoordinator(self, validator=audit_sources)
        self.source_audit.completed.connect(self._sources_checked)
        self.source_timer = QTimer(self)
        self.source_timer.setInterval(2000)
        self.source_timer.timeout.connect(self._poll_sources)
        self.source_timer.start()
        self.refresh()
        from exe_builder.ui.ui_diagnostics import UIDiagnostics
        self.diagnostics = UIDiagnostics.from_environment(self)

    def showEvent(self, event):
        super().showEvent(event)
        self.python_config_source.refresh()

    def _installer_state_path(self):
        from pathlib import Path
        controller = getattr(self.host, "state_ctrl", None)
        base = (Path(controller._state_dir()) if controller is not None
                else self.preset_store.root.parent.parent / "EXEBuilder")
        self._interpreter_state_path = base / "installer_exe_builder_state.json"
        return self._interpreter_state_path

    def _read_installer_state(self):
        import json
        try:
            state = json.loads(self._installer_state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) else {}

    def initialize_interpreter(self, seed=True):
        """Seed once from Python mode; subsequent changes are independent."""
        state = self._read_installer_state()
        if "python_interpreter_path" not in state and not seed:
            return
        selected = state.get("python_interpreter_path", getattr(self.host, "python_interpreter_path", ""))
        self.compiler_page.python_input.setText(selected if isinstance(selected, str) else "")
        self._interpreter_initialized = True
        self.save_interpreter()

    def save_interpreter(self):
        if not self._interpreter_initialized:
            return
        try:
            self._update_installer_state(
                python_interpreter_path=self.compiler_page.python_input.text().strip())
        except OSError as error:
            self.compiler_page.python_status.setText(f"Could not save interpreter: {error}")

    def _update_installer_state(self, **changes):
        """Atomically merge installer preferences without replacing other values."""
        import json
        import os
        import tempfile
        state = self._read_installer_state()
        state.update(changes)
        path = self._installer_state_path()
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
                temporary = stream.name
                json.dump(state, stream)
            os.replace(temporary, path)
        finally:
            if temporary and os.path.exists(temporary):
                os.remove(temporary)

    def save_active_setup(self):
        try:
            self._update_installer_state(active_preset_id=self.active_preset_id)
        except OSError as error:
            self.preset_warning.setText(f"Could not remember saved configuration: {error}")
            self.preset_warning.show()

    def restore_active_setup(self):
        preset_id = self._read_installer_state().get("active_preset_id")
        if preset_id is None:
            return
        index = self.preset_dropdown.findData(preset_id) if isinstance(preset_id, str) else -1
        if index > 0:
            self.preset_dropdown.setCurrentIndex(index)
            if self.load_selected_setup():
                return
        self.active_preset_id = None
        self.active_preset_name = ""
        self.preset_dropdown.setCurrentIndex(0)
        self.sync_preset_selection(self.preset_dropdown, 0)
        self.save_active_setup()
        self.preset_warning.setText("The previously open saved configuration could not be found or read. Started a new configuration.")
        self.preset_warning.show()

    def settings_changed(self, *_):
        if not self._restoring:
            if hasattr(self, "source_audit"):
                self.source_audit.invalidate()
                self._source_pending = False
            self.validation.invalidate()
            self._mark_validation_pending()
            self.refresh_timer.start()

    def _mark_validation_pending(self):
        self._validation_pending = True
        self.python_version = ""
        self._build_error = PENDING
        self._render_validation()

    def section_errors(self):
        return self._errors

    def build_error(self):
        return self._build_error

    def _poll_sources(self):
        if not self.isVisible() or self._restoring or self.host.building or self.finish_page.busy:
            return
        self.python_config_source.refresh()
        if not self._source_pending:
            self.check_sources()

    def check_sources(self, purpose=None):
        if self._restoring or self.finish_page.busy or self.host.building:
            return
        self._source_pending = True
        self.source_audit.request(
            (capture_settings(self, normalize=False), str(self.preset_store.root)),
            False, None, purpose)

    def _sources_checked(self, purpose, result):
        if self.finish_page.busy or self.host.building:
            self._source_pending = False
            return
        if not isinstance(result, tuple):
            self._source_pending = False
            self._source_message = "Could not check installer source paths. Try again."
            self.preset_warning.setText(self._source_message)
            self.preset_warning.show()
            self._request_validation()
            return
        snapshot, missing, invalid, errors = result
        if snapshot != capture_settings(self, normalize=False):
            self._source_pending = False
            return
        messages = list(errors)
        unavailable = {}
        for preset, paths in invalid:
            try:
                if self.preset_store.load(preset["id"]) != preset:
                    continue
            except (OSError, ValueError):
                continue
            unavailable[preset["id"]] = paths
        self._missing_preset_sources = unavailable
        self._update_preset_source_warnings()
        if missing:
            self.finish_page.output = None
            self.finish_page.artifact_exists = False
            self.finish_page.outcome = None
        self._source_message = "\n".join(messages)
        self.preset_warning.setText(self._source_message)
        self.preset_warning.setVisible(bool(self._source_message))
        if purpose and purpose[0] == "save":
            if missing or errors:
                self.finish_page.save_status.setText("Could not save configuration: source paths are missing or could not be checked. Review Application Files.")
                self.finish_page.save_status.show()
            else:
                self.finish_page._save_checked_setup()
                if self._validation_pending:
                    self._request_validation()
        if missing:
            validation_purpose = purpose[1] if purpose and purpose[0] == "revalidate" else None
            if validation_purpose and validation_purpose[0] == "build":
                validation_purpose = ("source_removed",)
            self._request_validation(validation_purpose)
        self._source_pending = False

    def _update_preset_source_warnings(self):
        """Annotate saved entries without removing them or changing selection."""
        dropdown = self.preset_dropdown
        for index in range(1, dropdown.count()):
            name = dropdown.itemData(index, Qt.ItemDataRole.UserRole + 1)
            if name is None:
                continue
            paths = self._missing_preset_sources.get(dropdown.itemData(index), [])
            dropdown.setItemText(index, name + (" [missing sources]" if paths else ""))
            dropdown.setItemData(index, "\n".join(paths) if paths else name,
                                 Qt.ItemDataRole.ToolTipRole)
        self.sync_preset_selection(dropdown, dropdown.currentIndex())

    def refresh(self, purpose=None):
        if self._restoring:
            return
        self.refresh_timer.stop()
        self._mark_validation_pending()
        self.check_sources(("revalidate", purpose))
        self._request_validation(purpose)

    def _request_validation(self, purpose=None):
        if self._restoring:
            return
        self.refresh_timer.stop()
        self._mark_validation_pending()
        config = SetupConfig.from_window(self)
        self.validation.request(config, self.compiler_page.needs_password(),
                                self.finish_page.output, purpose)
        diagnostics = getattr(self, "diagnostics", None)
        if diagnostics:
            diagnostics.record("validation_requested")

    def _validation_completed(self, purpose, result):
        self._validation_pending = False
        self._errors = result.errors
        self._build_error = result.build_error
        self.python_version = result.python_version
        self.compiler_page.python_status.setText(getattr(result, "python_error", "") or (
            "" if result.python_version else "Checking dependencies…"))
        if self.nav.currentRow() == 9 and not self.finish_page.busy:
            self.finish_page.update_summary(result.config)
        self.finish_page.artifact_exists = result.artifact_exists
        self.documentation_page.validation_label.setText(self._errors[6])
        self.compiler_page.validation_label.setText(self._errors[8])
        diagnostics = getattr(self, "diagnostics", None)
        if diagnostics:
            diagnostics.record("validation_completed", duration_ms=result.duration_ms)
        if self._reachable or (purpose and purpose[0] == "restore"):
            self._reachable = next((i for i in range(1, 9) if self._errors[i]), 9)
        self._render_validation()
        if purpose and purpose[0] == "restore":
            self.nav.setCurrentRow(self._reachable if purpose[1] else 1)
        elif (purpose and purpose[0] == "advance"
              and purpose[2] == self._section_revision
              and self._can_navigate(purpose[1] + 1)):
            self.nav.setCurrentRow(purpose[1] + 1)
        if purpose and purpose[0] == "build":
            self.finish_page.build_validated(result)
        elif purpose and purpose[0] == "source_removed":
            self.finish_page.status.setText(result.build_error or "Review Application Files before building.")

    def _render_validation(self):
        busy = self.finish_page.busy or self.host.building
        self.update_delete_setup_action()
        build_error = self._build_error
        for i, (name, _) in enumerate(self.sections):
            error = self._errors[i] if i < 9 else build_error
            available = i <= max(1, self._reachable)
            color = Colors.SUCCESS if not error and available else Colors.ERROR if available else Colors.MUTED_BORDER
            # Keep the last validated border during background checks. Changing
            # it to grey and back on every edit makes incomplete sections flash.
            if self._validation_pending:
                color = Colors.MUTED_BORDER
            style = f"QFrame#installerSection{i} {{ border: 2px solid {qcolor_name(color)}; border-radius: 6px; }}"
            current_style = self.frames[i].styleSheet()
            if (not self._validation_pending or not current_style) and current_style != style:
                self.frames[i].setStyleSheet(style)
            item = self.nav.item(i)
            can_navigate = self._can_navigate(i)
            text_color = Colors.WHITE if can_navigate else Colors.BUILD_DISABLED_TEXT
            if item.foreground().color() != text_color:
                item.setForeground(text_color)
            flags = item.flags() | Qt.ItemIsEnabled if can_navigate else item.flags() & ~Qt.ItemIsEnabled
            if item.flags() != flags:
                item.setFlags(flags)
            if i < 9:
                can_continue = (not busy and not error and available
                                and (i == 0 or self._can_navigate(i + 1)))
                self.continue_buttons[i].setEnabled(can_continue)
                self.sections[i][1].setEnabled(not busy)
        self.finish_page.update_actions(build_error=build_error)
        if not busy and self.nav.currentRow() == 9 and self.finish_page.outcome is None:
            self.update_build_status()

    def update_build_status(self):
        status = self.finish_page.status
        text = self._build_error or ""
        color = (Colors.MUTED_BORDER if self._validation_pending else
                 Colors.ERROR if self._build_error else Colors.SUCCESS)
        style = f"color: {qcolor_name(color)};"
        if status.text() != text:
            status.setText(text)
        if status.styleSheet() != style:
            status.setStyleSheet(style)

    def _can_navigate(self, index):
        if not 1 <= index < len(self.sections) or self.finish_page.busy:
            return False
        if self._reachable == 0:
            return index <= 1
        return index <= self._reachable

    def advance(self, index):
        if not 0 <= index < 9 or not self._can_navigate(index + 1):
            return
        if index == 0:
            self.load_selected_setup()
        else:
            self.refresh(purpose=("advance", index, self._section_revision))

    def show_section(self, index):
        current = self.pages.currentIndex()
        if not self._can_navigate(index):
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(current)
            self.nav.blockSignals(False)
            return
        diagnostics = getattr(self, "diagnostics", None)
        if diagnostics is None:
            self._show_section(index)
            return
        token = diagnostics.begin_switch(index)
        try:
            self._show_section(index)
        finally:
            diagnostics.end_switch(token)

    def _show_section(self, index):
        if index != self.pages.currentIndex():
            self._section_revision += 1
        self.pages.setCurrentIndex(index)
        self._render_validation()
        if index == 9 and not self.finish_page.busy:
            self.finish_page.prepare(build_error=self._build_error)
            if self.finish_page.outcome is None:
                self.update_build_status()

    def on_build_busy(self, busy):
        workflow = getattr(self.host, "workflow_controller", None)
        combined = getattr(workflow, "combined", None)
        self.host.building = busy or getattr(combined, "active", False) is True
        self.host._apply_build_mode_button_state(self.host.build_mode)
        self.finish_page.build_button.setText("Cancel Build" if busy else "Build Installer")
        self._render_validation()
        if not busy:
            self.refresh()
        if not busy and getattr(self.host, "_installer_close_pending", False):
            self.host.close()


    def sync_preset_selection(self, source, index):
        for dropdown in (self.preset_dropdown, self.build_preset_dropdown):
            if dropdown is not source:
                previous = dropdown.blockSignals(True)
                dropdown.setCurrentIndex(index)
                dropdown.blockSignals(previous)
            dropdown.setToolTip(source.currentData(Qt.ItemDataRole.ToolTipRole) or source.currentText())
        self.update_delete_setup_action()

    def activate_preset(self, index):
        if self.finish_page.busy or self.host.building:
            return
        self.preset_dropdown.setCurrentIndex(index)
        self.load_selected_setup()

    def update_delete_setup_action(self):
        busy = self.finish_page.busy or self.host.building
        self.python_config_source.dropdown.setEnabled(not busy)
        self.preset_dropdown.setEnabled(not busy)
        self.build_preset_dropdown.setEnabled(not busy)
        self.delete_setup_button.setEnabled(
            self.preset_dropdown.count() > 1
            and not busy)
        self.delete_selected_setup_action.setEnabled(
            bool(self.preset_dropdown.currentData()) and not busy)
        self.delete_all_setups_action.setEnabled(self.preset_dropdown.count() > 1 and not busy)
        self.finish_page.export_setups_button.setEnabled(self.preset_dropdown.count() > 1 and not busy)
        folder_controller = self.host.configuration_menu_btn.folder_controller
        self.finish_page.import_setups_button.setEnabled(
            not busy and bool(folder_controller.import_backups().get("installer")))

    def confirm_delete_setup(self, name, all_setups=False):
        dialog = QMessageBox(self)
        dialog.setOption(QMessageBox.Option.DontUseNativeDialog, True)
        dialog.setWindowTitle("Delete All Saved Configurations" if all_setups else "Delete Saved Configuration")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText("Delete all saved installer configurations?" if all_setups
                       else f"Delete this saved configuration?\n\n{name}")
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        dialog.setEscapeButton(QMessageBox.StandardButton.Cancel)
        style_white_dialog(dialog)
        result = dialog.exec()
        dialog.deleteLater()
        return result == QMessageBox.StandardButton.Yes

    def delete_selected_setup(self):
        self.delete_setup(self.preset_dropdown.currentData())

    def delete_setup(self, preset_id):
        if not preset_id or self.finish_page.busy or self.host.building:
            return
        index = self.preset_dropdown.findData(preset_id)
        if index <= 0:
            return
        if not self.confirm_delete_setup(saved_setup_label(self.preset_dropdown, index)):
            return
        selected_id = self.preset_dropdown.currentData()
        try:
            self.preset_store.delete(preset_id)
        except (OSError, ValueError) as error:
            self.preset_warning.setText(f"Could not delete saved configuration: {error}")
            self.preset_warning.setVisible(True)
            return
        if self.active_preset_id == preset_id:
            self.active_preset_id = None
            self.active_preset_name = ""
        self.refresh_presets(selected_id if selected_id != preset_id else self.active_preset_id)
        self.save_active_setup()

    def delete_all_setups(self):
        if self.finish_page.busy or self.host.building or self.preset_dropdown.count() <= 1:
            return
        if not self.confirm_delete_setup("", all_setups=True):
            return
        try:
            deleted, skipped = self.preset_store.delete_all()
            message = f"Deleted {deleted} saved configuration(s)."
            if skipped:
                message += f" Left {skipped} unreadable file(s) unchanged."
        except (OSError, ValueError) as error:
            message = f"Could not delete all saved configurations: {error}"
        try:
            remaining, _ = self.preset_store.list_presets()
        except OSError as error:
            message += f" Could not refresh saved configurations: {error}"
        else:
            if not any(item["id"] == self.active_preset_id for item in remaining):
                self.active_preset_id = None
                self.active_preset_name = ""
        self.refresh_presets(self.active_preset_id)
        self.save_active_setup()
        self._setup_backup_status(message)

    def _setup_backup_status(self, message):
        if getattr(self.host, "_shared_configuration_feedback", False) is True:
            self.host.configuration_menu_btn.show_result(message)
        self.finish_page.save_status.setText(message)
        self.finish_page.save_status.show()

    def export_setups(self):
        if self.finish_page.busy or self.host.building:
            return
        path = self.host.configuration_menu_btn.folder_controller.export_path("installer")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            exported, skipped = self.preset_store.export_setups(path)
            message = f"Exported {exported} saved configuration(s).\nSaved to: {path}"
            if skipped:
                message += f" Skipped {skipped} unreadable configuration(s)."
        except (OSError, ValueError) as error:
            message = f"Could not export saved configurations: {error}"
        self._setup_backup_status(message)

    def import_setups(self, path=None):
        if self.finish_page.busy or self.host.building:
            return
        path = self.host.configuration_menu_btn.folder_controller.import_path("installer", path)
        if not path:
            return
        selected_id = self.preset_dropdown.currentData()
        try:
            added, skipped = self.preset_store.import_setups(path)
            message = f"Imported {added} saved configuration(s); skipped {skipped} duplicate(s)."
        except (OSError, ValueError) as error:
            message = f"Could not import saved configurations: {error}"
        self.refresh_presets(selected_id)
        self._setup_backup_status(message)

    def refresh_presets(self, selected_id=None):
        self._saved_preset_settings = None
        if self.active_preset_id:
            try:
                self._saved_preset_settings = self.preset_store.load(self.active_preset_id)["settings"]
            except (OSError, ValueError):
                pass
        previous = self.preset_dropdown.blockSignals(True)
        build_previous = self.build_preset_dropdown.blockSignals(True)
        self.preset_dropdown.clear()
        self.preset_dropdown.addItem("Select a saved installer setup…", None)
        self.preset_dropdown.model().item(0).setFlags(Qt.NoItemFlags)
        try:
            presets, errors = self.preset_store.list_presets()
            for preset in presets:
                self.preset_dropdown.addItem(preset["name"], preset["id"])
                self.preset_dropdown.setItemData(self.preset_dropdown.count() - 1, preset["name"],
                                                 Qt.ItemDataRole.UserRole + 1)
            self.preset_warning.setText(
                f"Skipped {len(errors)} unreadable or unsupported saved configuration(s)." if errors else "")
        except OSError as error:
            self.preset_warning.setText(f"Could not read saved configurations: {error}")
        if self._source_message:
            self.preset_warning.setText(self._source_message)
        self.preset_warning.setVisible(bool(self.preset_warning.text()))
        index = self.preset_dropdown.findData(selected_id)
        index = order_saved_setups((self.preset_dropdown, self.build_preset_dropdown), max(0, index))
        self.preset_dropdown.setCurrentIndex(max(0, index))
        self.preset_dropdown.blockSignals(previous)
        self.build_preset_dropdown.blockSignals(build_previous)
        self.sync_preset_selection(self.preset_dropdown, self.preset_dropdown.currentIndex())

        self._update_preset_source_warnings()
        self.finish_page.update_actions()
        if hasattr(self, "source_audit") and not self._source_pending:
            self.check_sources()


    def load_selected_setup(self):
        if self.finish_page.busy or self.host.building:
            return False
        try:
            preset_id = self.preset_dropdown.currentData()
            preset = self.preset_store.load(preset_id) if preset_id else None
            self._restoring = True
            restore_settings(self, preset["settings"] if preset else self.default_settings)
            self.python_config_source.reset()
            self.active_preset_id = preset["id"] if preset else None
            self.active_preset_name = preset["name"] if preset else ""
            self._saved_preset_settings = preset["settings"] if preset else None
        except (OSError, ValueError) as error:
            self._restoring = False
            index = max(0, self.preset_dropdown.findData(self.active_preset_id))
            self.preset_dropdown.setCurrentIndex(index)
            self.sync_preset_selection(self.preset_dropdown, index)
            self.preset_warning.setText(f"Could not load saved configuration: {error}")
            self.preset_warning.setVisible(True)
            return False
        self._restoring = False
        index = order_saved_setups((self.preset_dropdown, self.build_preset_dropdown),
                                   self.preset_dropdown.findData(self.active_preset_id))
        self.sync_preset_selection(self.preset_dropdown, index)
        self._reachable = 1
        self.finish_page.output = None
        self.finish_page.artifact_exists = False
        self.finish_page.outcome = None
        self.refresh(purpose=("restore", bool(preset)))
        self.save_active_setup()
        return True


    def save_output_folder(self):
        if self.active_preset_id is None:
            return
        status = self.compiler_page.output_save_status
        try:
            preset = self.preset_store.load(self.active_preset_id)
            settings = preset["settings"]
            folder = self.compiler_page.output_folder_input.text()
            if settings["compiler_page.output_folder_input"] != folder:
                settings["compiler_page.output_folder_input"] = folder
                self.preset_store.save(preset["name"], settings, preset["id"])
            self._saved_preset_settings = settings
            self.finish_page.update_actions()
            status.clear()
            status.hide()
        except (OSError, ValueError) as error:
            status.setText(f"Output location was not saved: {error}")
            status.show()
