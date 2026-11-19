"""Guided installer workflow embedded in the EXE Builder window."""
import importlib.util
from pathlib import PureWindowsPath
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QPushButton, QRadioButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
    QSizePolicy,
)

from .application_info import ApplicationInfoPage
from .application_folder import ApplicationFolderPage
from .application_files import ApplicationFilesPage
from .application_shortcuts import ApplicationShortcutsPage
from .application_uninstaller import ApplicationUninstallerPage
from .application_documentation import ApplicationDocumentationPage
from .setup_install_mode import SetupInstallModePage
from .compiler_settings import CompilerSettingsPage
from .finish_setup import FinishSetupPage
from .setup_config import SetupConfig, windows_name
from .setup_presets import PresetStore, capture_settings, restore_settings
from exe_builder.ui.styles import (
    Colors, qcolor_name, build_mode_button_font, CHECKBOX_CHECK_BLACK_ICON,
    CHECKBOX_CHECK_DISABLED_ICON, vertical_scrollbar_style,
)


class InstallerPanel(QWidget):
    def __init__(self, host, preset_store=None, navigation_style=""):
        super().__init__()
        self.host = host
        self.preset_store = preset_store or PresetStore()
        self.active_preset_id = None
        self.active_preset_name = ""
        self._restoring = False
        self._reachable = 0
        self._errors = []
        self.setObjectName("installerPanel")
        self.setStyleSheet(f"""
            QWidget {{ background: {qcolor_name(Colors.WINDOW)}; color: white;
                       font: 10pt 'Rubik UI'; }}
            QLabel, QCheckBox {{ background: transparent; }}
            QLineEdit, QComboBox, QListWidget, QPlainTextEdit {{
                background: {qcolor_name(Colors.PANEL_BG)}; color: white;
                border: 2px solid black; border-radius: 4px; padding: 5px; }}
            QPushButton {{ background: {qcolor_name(Colors.TITLE_BG)}; color: white;
                border: 2px solid black; border-radius: 4px; padding: 6px 9px; }}
            QPushButton:hover {{ background: {qcolor_name(Colors.SURFACE_HOVER)}; }}
            QPushButton:disabled {{ background: #3c3c3c; color: #aaaaaa; }}
            QCheckBox:disabled {{ color: #aaaaaa; }}
            QCheckBox::indicator {{ width: 14px; height: 14px; border: 2px solid #aaaaaa;
                border-radius: 3px; background: {qcolor_name(Colors.PANEL_BG)}; }}
            QCheckBox::indicator:checked {{ background: {qcolor_name(Colors.SUCCESS)};
                image: url({CHECKBOX_CHECK_BLACK_ICON}); }}
            QCheckBox::indicator:disabled {{ background: #3c3c3c; }}
            QCheckBox::indicator:checked:disabled {{ image: url({CHECKBOX_CHECK_DISABLED_ICON}); }}
            QRadioButton::indicator {{ width: 14px; height: 14px; border: 2px solid #aaaaaa;
                border-radius: 8px; background: {qcolor_name(Colors.PANEL_BG)}; }}
            QRadioButton::indicator:checked {{ background: {qcolor_name(Colors.SUCCESS)}; }}
            QProgressBar {{ border: 1px solid black; background: #3c3c3c; }}
            QProgressBar::chunk {{ background: {qcolor_name(Colors.SUCCESS)}; }}
            QScrollArea {{ border: 0; }}
        """ + vertical_scrollbar_style("QWidget#installerPanel"))
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        header = QWidget()
        header.setFixedHeight(44)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(5, 0, 0, 0)
        self.title_options_slot = QWidget()
        self.title_options_slot.setFixedSize(34, 34)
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
        selector = QHBoxLayout(self.mode_selector)
        selector.setContentsMargins(0, 0, 0, 0)
        selector.setSpacing(2)
        self.mode_buttons = []
        for mode, text in (("python", "Python"), ("dotnet", "C# .NET")):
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
        self.nav.setStyleSheet(navigation_style.replace("12pt", "10pt"))
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side.addWidget(self.nav, 1)
        outer.addWidget(self.sidebar)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)

        saved = QWidget()
        layout = QVBoxLayout(saved)
        heading = QLabel("Saved Setups")
        heading.setStyleSheet("font-size: 21px; font-weight: 700;")
        layout.addWidget(heading)
        intro = QLabel("Choose a saved setup or start a new installer for an existing application EXE.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.preset_dropdown = QComboBox()
        layout.addWidget(self.preset_dropdown)
        self.preset_warning = QLabel()
        self.preset_warning.setWordWrap(True)
        layout.addWidget(self.preset_warning)
        layout.addStretch()
        self.info_page = ApplicationInfoPage()
        self.folder_page = ApplicationFolderPage()
        self.files_page = ApplicationFilesPage()
        self.shortcuts_page = ApplicationShortcutsPage()
        self.uninstaller_page = ApplicationUninstallerPage(self.shortcuts_page)
        self.documentation_page = ApplicationDocumentationPage()
        self.install_mode_page = SetupInstallModePage()
        self.compiler_page = CompilerSettingsPage()
        self.finish_page = FinishSetupPage(self)
        self.sections = [
            ("Saved Setups", saved), ("Application Info", self.info_page),
            ("Application Folder", self.folder_page), ("Application Files", self.files_page),
            ("Shortcuts", self.shortcuts_page), ("Uninstaller", self.uninstaller_page),
            ("Documentation", self.documentation_page), ("Install Mode", self.install_mode_page),
            ("Compiler Settings", self.compiler_page), ("Build", self.finish_page),
        ]
        self.frames, self.statuses, self.continue_buttons = [], [], []
        for index, (name, content) in enumerate(self.sections):
            self.nav.addItem(name)
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(20, 20, 20, 20)
            title = QLabel("Installer Builder")
            title.setStyleSheet("font-size: 21px; font-weight: 700;")
            page_layout.addWidget(title)
            frame = QFrame()
            frame.setObjectName(f"installerSection{index}")
            frame_layout = QVBoxLayout(frame)
            frame_layout.setContentsMargins(8, 8, 8, 8)
            # Source pages used fixed widths appropriate to a separate window.
            for field in content.findChildren(QLineEdit) + content.findChildren(QComboBox):
                field.setMinimumWidth(0)
                field.setMaximumWidth(16777215)
            for label in content.findChildren(QLabel):
                label.setWordWrap(True)
                label.setTextFormat(Qt.PlainText)
                label.setMinimumWidth(0)
                label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            for checkbox in content.findChildren(QCheckBox) + content.findChildren(QRadioButton):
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
                first.widget().setStyleSheet("font-size: 21px; font-weight: 700;")
            content.layout().setContentsMargins(10, 10, 10, 10)
            frame_layout.addWidget(content)
            status = QLabel()
            status.setWordWrap(True)
            status.setTextFormat(Qt.PlainText)
            frame_layout.addWidget(status)
            page_layout.addWidget(frame, 1)
            self.frames.append(frame)
            self.statuses.append(status)
            if index < 9:
                button = QPushButton("Continue" if index else "Load setup and continue")
                button.clicked.connect(lambda checked=False, index=index: self.advance(index))
                page_layout.addWidget(button)
                self.continue_buttons.append(button)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.pages.addWidget(scroll)

        self.cancel_button = QPushButton("Cancel Build")
        self.cancel_button.clicked.connect(self.finish_page.cancel_build)
        self.finish_page.layout().addWidget(self.cancel_button)
        self.cancel_button.hide()
        self.info_page.name_input.textChanged.connect(self.folder_page.set_application_name)
        self.info_page.name_input.textChanged.connect(self.shortcuts_page.set_application_name)
        self.default_settings = capture_settings(self)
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
                field.currentIndexChanged.connect(self.settings_changed)
        model = self.files_page.files_list.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.dataChanged):
            signal.connect(self.settings_changed)
        self.nav.setCurrentRow(0)
        self.refresh()

    def settings_changed(self, *_):
        if not self._restoring:
            self.finish_page.build_button.setEnabled(False)
            self.refresh_timer.start()

    def section_errors(self):
        c = SetupConfig.from_window(self)
        errors = ["", "", "", "", "", "", "", "", ""]
        if not c.name or not c.version:
            errors[1] = "Enter the application name and version."
        if not windows_name(c.folder):
            errors[2] = "Enter a valid application folder name."
        elif c.location == 2 and not PureWindowsPath(c.custom_location).is_absolute():
            errors[2] = "Enter an absolute custom installation location."
        try:
            if not self.files_page.has_valid_executable():
                raise ValueError("Select an existing application EXE.")
            c.collect_files()
        except (ValueError, OSError) as error:
            errors[3] = str(error)
        if not c.shortcuts["no_folder"]:
            if not windows_name(c.shortcuts["folder"]):
                errors[4] = "Enter a valid Start Menu folder name."
            elif c.shortcuts["website"] and not c.website.lower().startswith(("http://", "https://")):
                errors[4] = "Enter an http:// or https:// application website for the shortcut."
        if not self.documentation_page.is_complete():
            errors[6] = "Choose existing .txt or .rtf documents, or clear the optional paths."
        errors[8] = self.compiler_page.validation_message()
        return errors

    def build_error(self):
        try:
            if self.compiler_page.needs_password():
                return "Re-enter the saved setup password on Compiler Settings, or remove its requirement."
            SetupConfig.from_window(self).validate()
        except (ValueError, OSError) as error:
            return str(error)
        if getattr(sys, "frozen", False):
            return "Installer builds require running EXE Builder from Python source."
        missing = [name for name in ("PyInstaller", "cryptography") if importlib.util.find_spec(name) is None]
        if missing:
            return "Install " + ", ".join(missing) + " in the Python environment running EXE Builder."
        return ""

    def refresh(self):
        if self._restoring:
            return
        self._errors = self.section_errors()
        busy = self.finish_page.busy
        build_error = self.build_error()
        for i, (name, _) in enumerate(self.sections):
            error = self._errors[i] if i < 9 else build_error
            available = i <= self._reachable
            color = Colors.SUCCESS if not error and available else Colors.ERROR if available else Colors.MUTED_BORDER
            self.frames[i].setStyleSheet(
                f"QFrame#installerSection{i} {{ border: 2px solid {qcolor_name(color)}; border-radius: 6px; }}")
            self.statuses[i].setText(error if available and error else f"{name} ready" if available else "Complete the earlier tabs to continue.")
            self.statuses[i].setStyleSheet(f"color: {qcolor_name(color) if available else '#aaaaaa'};")
            self.nav.item(i).setForeground(QColor(qcolor_name(color)) if available else QColor("#71808c"))
            self.nav.item(i).setFlags(self.nav.item(i).flags() | Qt.ItemIsEnabled if available and not busy
                                      else self.nav.item(i).flags() & ~Qt.ItemIsEnabled)
            if i < 9:
                self.continue_buttons[i].setEnabled(not busy and not error and available)
                self.sections[i][1].setEnabled(not busy)
        self.finish_page.update_actions()
        if not busy and self.nav.currentRow() == 9 and self.finish_page.outcome is None:
            self.finish_page.status.setText(build_error or "Ready to build installer.")
            self.finish_page.status.setStyleSheet(f"color: {qcolor_name(Colors.ERROR if build_error else Colors.SUCCESS)};")

    def advance(self, index):
        if self.finish_page.busy:
            return
        if index == 0:
            if not self.load_selected_setup():
                return
        self.refresh()
        if self._errors[index]:
            return
        self._reachable = max(self._reachable, index + 1)
        self.refresh()
        self.nav.setCurrentRow(index + 1)

    def show_section(self, index):
        if index < 0:
            return
        self.pages.setCurrentIndex(index)
        if index == 9 and not self.finish_page.busy:
            self.finish_page.prepare()
        self.refresh()

    def on_build_busy(self, busy):
        self.host.building = busy
        self.host._apply_build_mode_button_state(self.host.build_mode)
        self.finish_page.build_button.setText("Cancel Build" if busy else "Build Setup")
        # Cancellation remains available while the other build actions are locked.
        self.cancel_button.setVisible(busy)
        self.refresh()
        if not busy and getattr(self.host, "_installer_close_pending", False):
            self.host.close()


    def refresh_presets(self, selected_id=None):
        self.preset_dropdown.clear()
        self.preset_dropdown.addItem("New setup", None)
        try:
            presets, errors = self.preset_store.list_presets()
            for preset in presets:
                self.preset_dropdown.addItem(preset["name"], preset["id"])
            self.preset_warning.setText(
                f"Skipped {len(errors)} unreadable or unsupported saved setup(s)." if errors else "")
        except OSError as error:
            self.preset_warning.setText(f"Could not read saved setups: {error}")
        self.preset_warning.setVisible(bool(self.preset_warning.text()))
        index = self.preset_dropdown.findData(selected_id)
        self.preset_dropdown.setCurrentIndex(max(0, index))


    def load_selected_setup(self):
        try:
            preset_id = self.preset_dropdown.currentData()
            preset = self.preset_store.load(preset_id) if preset_id else None
            self._restoring = True
            restore_settings(self, preset["settings"] if preset else self.default_settings)
            self.active_preset_id = preset["id"] if preset else None
            self.active_preset_name = preset["name"] if preset else ""
        except (OSError, ValueError) as error:
            self._restoring = False
            self.preset_warning.setText(f"Could not load saved setup: {error}")
            self.preset_warning.setVisible(True)
            return False
        self._restoring = False
        errors = self.section_errors()
        self._reachable = next((i for i in range(1, 9) if errors[i]), 9) if preset else 1
        self.finish_page.output = None
        self.finish_page.outcome = None
        self.refresh()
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
            status.clear()
            status.hide()
        except (OSError, ValueError) as error:
            status.setText(f"Output location was not saved: {error}")
            status.show()
