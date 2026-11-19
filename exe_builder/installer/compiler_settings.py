from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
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
        layout.setSpacing(10)
        heading = QLabel("Compiler Settings")
        layout.addWidget(heading)
        intro = QLabel(
            "Choose where to save the installer EXE, its filename and icon, and whether it requires a password. "
            "Running the installer EXE installs your application on the person's computer."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(6)

        self.output_folder_input = self.add_field(
            layout, "Save setup EXE in", "Leave empty to save the installer EXE to your Desktop",
            self.browse_output_folder, self.revert_output_folder,
        )
        self.output_folder_input.editingFinished.connect(self.output_folder_committed.emit)
        self.output_save_status = QLabel()
        self.output_save_status.setWordWrap(True)
        self.output_save_status.setTextFormat(Qt.TextFormat.PlainText)
        self.output_save_status.hide()
        layout.addWidget(self.output_save_status)
        self.filename_input = self.add_field(
            layout, "Setup EXE filename (without .exe)", "Example: MyAppSetup",
        )
        self.filename_input.setText("mysetup")
        self.icon_input = self.add_field(
            layout, "Setup EXE icon (optional .ico file)", "Leave empty to use the default setup icon",
            self.browse_icon,
        )
        self.password_input = self.add_field(
            layout, "Password required to run setup (optional)", "Leave empty for no password",
        )
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.apply_compact_field_widths()
        self.saved_password_required = False
        self.encrypt_preference = True
        self.encrypt_files = QCheckBox("Also use this password to encrypt the packaged application files")
        self.encrypt_files.setEnabled(False)
        self.encrypt_files.toggled.connect(self.remember_encryption_preference)
        self.password_input.textChanged.connect(self.update_password_state)
        layout.addWidget(self.encrypt_files)
        self.remove_password_requirement = QCheckBox("Remove the saved setup's password requirement")
        self.remove_password_requirement.setVisible(False)
        self.remove_password_requirement.toggled.connect(self.update_password_state)
        layout.addWidget(self.remove_password_requirement)
        self.validation_label = QLabel()
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)
        layout.addStretch()
        for field in (self.output_folder_input, self.filename_input, self.icon_input, self.password_input):
            field.textChanged.connect(self.update_validation)

    def needs_password(self):
        return (self.saved_password_required and not self.remove_password_requirement.isChecked()
                and not self.password_input.text())

    def update_password_state(self):
        has_password = bool(self.password_input.text())
        blocker = QSignalBlocker(self.encrypt_files)
        self.encrypt_files.setChecked(has_password and self.encrypt_preference)
        self.encrypt_files.setEnabled(has_password)
        del blocker
        self.remove_password_requirement.setVisible(self.saved_password_required)
        self.update_validation()

    def remember_encryption_preference(self, checked):
        if self.password_input.text():
            self.encrypt_preference = checked

    def apply_compact_field_widths(self):
        for field in (self.filename_input, self.password_input):
            field.setMinimumWidth(0)
            field.setMaximumWidth(300)

    def add_field(self, layout, title, placeholder, browse_action=None, revert_action=None):
        group = QVBoxLayout()
        group.setSpacing(4)
        label = QLabel(title)
        group.addWidget(label)
        row = QHBoxLayout()
        field = QLineEdit()
        field.setFixedWidth(450)
        field.setPlaceholderText(placeholder)
        label.setBuddy(field)
        row.addWidget(field, 1)
        if browse_action:
            browse = QPushButton("Browse...")
            browse.clicked.connect(browse_action)
            row.addWidget(browse)
        if revert_action:
            revert = QPushButton("Revert")
            revert.setToolTip("Reset output folder to Desktop.")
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
        path = QFileDialog.getExistingDirectory(self, "Choose where to save the setup EXE")
        if path:
            self.output_folder_input.setText(path)
            self.output_folder_committed.emit()

    def browse_icon(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose setup EXE icon", "", "Icon files (*.ico)")
        if path:
            self.icon_input.setText(path)

    def validation_message(self):
        if self.needs_password():
            return "Re-enter the saved setup's password, or remove its password requirement."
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
        self.validation_label.setText("Checking installer settings..." if self.defer_validation else self.validation_message())
