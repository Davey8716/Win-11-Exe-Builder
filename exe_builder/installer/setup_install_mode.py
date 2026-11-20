from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QLabel, QRadioButton, QVBoxLayout, QWidget,
)


class SetupInstallModePage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("setupInstallModePage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 24, 36, 16)
        layout.setSpacing(12)
        heading = QLabel("Installation Mode")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Choose who can use the installed application."))
        layout.addSpacing(8)
        label = QLabel("Installation mode")
        layout.addWidget(label)
        self.administrative_mode = QRadioButton("Install for all users (requires administrator permission)")
        self.current_user_mode = QRadioButton("Install for the current user only")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.administrative_mode)
        self.mode_group.addButton(self.current_user_mode)
        self.administrative_mode.setChecked(True)
        layout.addWidget(self.administrative_mode)
        layout.addWidget(self.current_user_mode)
        self.mode_help = QLabel()
        self.mode_help.setWordWrap(True)
        layout.addWidget(self.mode_help)
        layout.addSpacing(4)
        self.allow_command_line_override = QCheckBox("Allow the installation mode to be changed using command-line options")
        self.ask_at_startup = QCheckBox("Ask the user to choose the installation mode when the installer starts")
        layout.addWidget(self.allow_command_line_override)
        layout.addWidget(self.ask_at_startup)
        self.ask_at_startup.setToolTip("The selected mode is the default. The installer can ask the user to choose between all users and the current user.")
        layout.addStretch()
        self.administrative_mode.toggled.connect(self.update_mode_help)
        self.update_mode_help()

    def selected_mode(self):
        return "admin" if self.administrative_mode.isChecked() else "lowest"

    def update_mode_help(self):
        self.mode_help.setText(
            "Installing for all users requires administrator permission."
            if self.administrative_mode.isChecked() else
            "Installing for the current user does not request administrator permission. Choose an installation folder that this user can write to."
        )
