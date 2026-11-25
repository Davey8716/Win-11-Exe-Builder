from pathlib import Path, PureWindowsPath
from exe_builder.ui.start_aligned_line_edit import StartAlignedLineEdit
from exe_builder.ui.optional_status_label import OptionalStatusLabel
from .setup_config import windows_name

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QWidget,
)


class CompilerSettingsPage(QWidget):
    output_folder_committed = Signal()

    def __init__(self, defer_validation=False):
        super().__init__()
        self.defer_validation = defer_validation
        self.setObjectName("compilerSettingsPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 20, 36, 12)
        layout.setSpacing(8)
        heading = QLabel("Compiler Settings")
        layout.addWidget(heading)
        intro = QLabel(
            "Choose where to save the installer EXE, set its filename and icon, "
            "and optionally require a password to run it."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.python_input = StartAlignedLineEdit()
        self.python_input.setReadOnly(True)
        self.python_input.setPlaceholderText("No installer Python selected")
        self.python_input.setMaximumWidth(450)
        layout.addWidget(self.python_input)
        python_actions = QHBoxLayout()
        self.python_browse = QPushButton("Select Python…")
        self.python_check = QPushButton("Check Dependencies")
        self.python_copy = QPushButton("Copy Install Command")
        self.python_copy.setToolTip("Copy the PowerShell command to install the Python build dependencies.")
        for button in (self.python_browse, self.python_check, self.python_copy):
            button.setFont(QFont("Rubik", 11, QFont.Bold))
            button.setMinimumWidth(180)
            button.setStyleSheet("QPushButton { font: bold 11pt 'Rubik', 'Segoe UI'; padding: 4px; }")
            python_actions.addWidget(button)
        python_actions.addStretch()
        layout.addLayout(python_actions)
        self.python_status = OptionalStatusLabel()
        self.python_status.setWordWrap(True)
        self.python_status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.python_status)
        self.python_browse.clicked.connect(self.browse_python)
        self.python_copy.clicked.connect(self.copy_install_command)

        self.output_folder_input = self.add_field(
            layout, "Installer output folder", "Leave empty to use Desktop",
            self.browse_output_folder, self.revert_output_folder,
        )
        self.output_folder_input.setToolTip(
            "The installer EXE is saved inside a subfolder named after its filename.")
        self.output_folder_input.editingFinished.connect(self.output_folder_committed.emit)
        self.output_save_status = QLabel()
        self.output_save_status.setWordWrap(True)
        self.output_save_status.setTextFormat(Qt.TextFormat.PlainText)
        self.output_save_status.hide()
        layout.addWidget(self.output_save_status)
        self.filename_input = self.add_field(
            layout, "Installer filename (without .exe)", "Example: MyAppSetup",
            start_aligned=True,
        )
        self.filename_input.setText("mysetup")
        self.sync_exe_name = QCheckBox("Use the application EXE filename")
        layout.addWidget(self.sync_exe_name)
        filename_help = (
            "Manual filenames get _setup appended when editing finishes. "
            "Using the application EXE filename removes its .exe extension and appends _Setup. This names the installer file only."
        )
        self.filename_input.setToolTip(filename_help)
        self.sync_exe_name.setToolTip(filename_help)
        self.sync_hint = QLabel("Select an application EXE on Application Files to fill this filename.")
        self.sync_hint.setWordWrap(True)
        self.sync_hint.hide()
        layout.addWidget(self.sync_hint)
        self._executable = ""
        self.sync_exe_name.toggled.connect(self.filename_sync_toggled)
        self.filename_input.editingFinished.connect(self.normalize_filename)
        self.icon_input = self.add_field(
            layout, "Installer icon (.ico, optional)", "Leave empty to use the default installer icon",
            self.browse_icon,
        )
        self.password_visibility_button = QPushButton()
        self.password_visibility_button.setCheckable(True)
        self.password_visibility_button.setFixedWidth(36)
        self.password_visibility_button.setIconSize(QSize(20, 20))
        self.password_visibility_button.toggled.connect(self.set_password_visible)
        self.password_input = self.add_field(
            layout, "Installer password", "Enter a password",
            trailing_widget=self.password_visibility_button,
        )
        self.set_password_visible(False)
        self.apply_compact_field_widths()
        self.saved_password_required = False
        self.encrypt_preference = False
        self.encrypt_files = QCheckBox("Require an installer password and encrypt packaged application files")
        self.encrypt_files.toggled.connect(self.remember_encryption_preference)
        self.password_input.textChanged.connect(self.update_password_state)
        layout.addWidget(self.encrypt_files)
        self.remove_password_requirement = QCheckBox("Remove the saved configuration's password requirement")
        self.remove_password_requirement.setVisible(False)
        self.remove_password_requirement.toggled.connect(self.update_password_state)
        layout.addWidget(self.remove_password_requirement)
        self.validation_label = OptionalStatusLabel()
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)
        layout.addStretch()
        for field in (self.output_folder_input, self.filename_input, self.icon_input, self.password_input):
            field.textChanged.connect(self.update_validation)
        self.update_password_state()

    def browse_python(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select installer Python", "", "Python interpreter (python.exe)")
        if path:
            self.python_input.setText(path)

    def copy_install_command(self):
        from PySide6.QtWidgets import QApplication
        python = self.python_input.text().strip()
        if python:
            quoted = python.replace("'", "''")
            QApplication.clipboard().setText(f"& '{quoted}' -m pip install PySide6 PyInstaller cryptography")
            self.python_status.setText("Install command copied. Run it in PowerShell, then check dependencies again.")

    def set_executable(self, executable):
        self._executable = executable.strip()
        self.update_filename_sync()

    def filename_sync_toggled(self, synced):
        if not synced:
            self.filename_input.clear()
        self.update_filename_sync()

    def update_filename_sync(self):
        synced = self.sync_exe_name.isChecked()
        self.filename_input.setReadOnly(synced)
        path = PureWindowsPath(self._executable)
        has_exe = bool(self._executable) and path.suffix.lower() == ".exe"
        self.sync_hint.setVisible(synced and not has_exe)
        if synced:
            self.filename_input.setText(path.stem + "_Setup" if has_exe else "")

    def effective_filename(self):
        name = self.filename_input.text().strip()
        if (not self.sync_exe_name.isChecked() and windows_name(name)
                and not name.lower().endswith((".exe", "_setup"))):
            name += "_setup"
        return name

    def normalize_filename(self):
        self.filename_input.setText(self.effective_filename())

    def needs_password(self):
        required = self.encrypt_files.isChecked() or (
            self.saved_password_required and not self.remove_password_requirement.isChecked()
        )
        return required and not self.password_input.text()

    def set_password_visible(self, visible):
        self.password_input.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
        label = "Hide password" if visible else "Show password"
        self.password_visibility_button.setToolTip(label)
        self.password_visibility_button.setAccessibleName(label)
        slash = '<path d="M3 3l18 18"/>' if visible else ""
        pixmap = QPixmap()
        pixmap.loadFromData((
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
            'viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/>'
            '<circle cx="12" cy="12" r="3"/>' + slash + '</svg>'
        ).encode("utf-8"), "SVG")
        self.password_visibility_button.setIcon(QIcon(pixmap))

    def update_password_state(self):
        enabled = self.encrypt_files.isChecked()
        self.password_input.setEnabled(enabled)
        self.password_visibility_button.setEnabled(enabled)
        if not enabled:
            self.password_input.clear()
            self.password_visibility_button.setChecked(False)
            self.set_password_visible(False)
        self.remove_password_requirement.setVisible(self.saved_password_required)
        self.update_validation()

    def remember_encryption_preference(self, checked):
        self.encrypt_preference = checked
        if not checked and self.saved_password_required:
            self.remove_password_requirement.setChecked(True)
        self.update_password_state()

    def apply_compact_field_widths(self):
        for field in (self.filename_input, self.password_input):
            field.setMinimumWidth(0)
            field.setMaximumWidth(300)

    def add_field(self, layout, title, placeholder, browse_action=None, revert_action=None,
                  trailing_widget=None, start_aligned=False):
        group = QVBoxLayout()
        group.setSpacing(4)
        label = QLabel(title)
        group.addWidget(label)
        row = QHBoxLayout()
        field = StartAlignedLineEdit() if start_aligned or browse_action else QLineEdit()
        field.setFixedWidth(450)
        field.setPlaceholderText(placeholder)
        label.setBuddy(field)
        row.addWidget(field, 1)
        if trailing_widget is not None:
            row.addWidget(trailing_widget)
        if browse_action:
            field.setReadOnly(True)
            browse = QPushButton("Browse...")
            browse.clicked.connect(browse_action)
            row.addWidget(browse)
            if not revert_action:
                clear = QPushButton("Clear")
                clear.clicked.connect(field.clear)
                row.addWidget(clear)
        if revert_action:
            revert = QPushButton("Reset to Desktop")
            revert.setToolTip("Reset the output folder to your Desktop.")
            revert.clicked.connect(revert_action)
            row.addWidget(revert)
        row.addStretch()
        group.addLayout(row)
        layout.addLayout(group)
        return field

    def revert_output_folder(self):
        self.output_folder_input.clear()
        self.output_folder_committed.emit()

    def browse_output_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose where to save the installer EXE")
        if path:
            self.output_folder_input.setText(path)
            self.output_folder_committed.emit()

    def browse_icon(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose installer icon", "", "Icon files (*.ico)")
        if path:
            self.icon_input.setText(path)

    def validation_message(self):
        if self.needs_password():
            return "Enter an installer password or remove the password requirement."
        folder = self.output_folder_input.text().strip()
        if folder and not Path(folder).is_dir():
            return "Choose an existing output folder, or leave it empty for the default."
        name = self.filename_input.text().strip()
        if (not name or any(char in '<>:"/\\|?*' or ord(char) < 32 for char in name)
                or name.endswith((".", " ")) or name.lower().endswith(".exe")
                or name.split(".")[0].upper() in {
                    "CON", "PRN", "AUX", "NUL",
                    *(f"COM{i}" for i in range(1, 10)),
                    *(f"LPT{i}" for i in range(1, 10)),
                }):
            return "Enter a valid Windows filename without a folder path or the .exe extension."
        icon = self.icon_input.text().strip()
        if icon and (not Path(icon).is_file() or Path(icon).suffix.lower() != ".ico"):
            return "Choose an existing .ico file, or leave it empty for the default icon."
        return ""

    def is_complete(self):
        return not self.validation_message()

    def update_validation(self):
        if not self.defer_validation:
            self.validation_label.setText(self.validation_message())
