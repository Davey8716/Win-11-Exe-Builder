from pathlib import PureWindowsPath

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QVBoxLayout, QWidget


class ApplicationInfoPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("applicationInfoPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 24)
        layout.setSpacing(5)

        heading = QLabel("Application Information")
        layout.addWidget(heading)
        description = QLabel("Enter the basic details of your application.")
        layout.addWidget(description)
        layout.addSpacing(16)

        self.name_input = self.add_field(layout, "Application name (required)")
        self.sync_exe_name = QCheckBox("Use the application EXE filename")
        layout.addWidget(self.sync_exe_name)
        self.name_input.setToolTip(
            "This name is used in the installer, desktop shortcut, and default installation folder. "
            "Installation and Start Menu folder names can be customised separately. "
            "The original EXE filename stays unchanged."
        )
        self.sync_hint = QLabel("Select an application EXE on Application Files to fill this name.")
        self.sync_hint.setWordWrap(True)
        self.sync_hint.setMaximumWidth(450)
        self.sync_hint.hide()
        layout.addWidget(self.sync_hint)
        self._executable = ""
        self._combined_source = False
        self.sync_exe_name.toggled.connect(self.update_name_sync)
        self.version_input = self.add_field(layout, "Application version (required)")
        self.publisher_input = self.add_field(layout, "Publisher (optional)")
        self.website_input = self.add_field(layout, "Website (optional)")
        layout.addStretch()

    def set_executable(self, executable):
        self._executable = executable.strip()
        self.update_name_sync()

    def set_combined_source(self, combined):
        self._combined_source = combined
        self.update_name_sync()

    def set_built_executable(self, executable):
        if self._combined_source and self.sync_exe_name.isChecked():
            self.name_input.setText(PureWindowsPath(executable).stem)
            self.name_input.setPlaceholderText("")
            self.sync_hint.hide()

    def update_name_sync(self):
        synced = self.sync_exe_name.isChecked()
        self.name_input.setReadOnly(synced)
        path = PureWindowsPath(self._executable)
        has_exe = not self._combined_source and bool(self._executable) and path.suffix.lower() == ".exe"
        self.sync_hint.setVisible(synced and not has_exe)
        message = "Filled automatically when you select an EXE on Application Files."
        if self._combined_source:
            message = "Filled automatically when Build Both creates the application EXE."
        self.name_input.setPlaceholderText(message if synced and not has_exe else "")
        self.sync_hint.setText(message)
        if synced:
            self.name_input.setText(path.stem if has_exe else "")

    def add_field(self, layout, label_text):
        label = QLabel(label_text)
        field = QLineEdit()
        field.setFixedWidth(450)
        field.setFixedHeight(32)
        label.setBuddy(field)
        layout.addWidget(label)
        layout.addWidget(field)
        layout.addSpacing(6)
        return field
