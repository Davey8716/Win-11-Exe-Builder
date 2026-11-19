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
        heading = QLabel("Setup Install Mode")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Choose who can use the installed application."))
        layout.addSpacing(8)
        label = QLabel("Install mode")
        layout.addWidget(label)
        self.administrative_mode = QRadioButton("Administrative install mode (install for all users)")
        self.current_user_mode = QRadioButton("Non-administrative install mode (install for the current user only)")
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
        self.allow_command_line_override = QCheckBox("Allow the user to override the install mode via the command line")
        self.ask_at_startup = QCheckBox("Ask the user to choose the install mode at startup")
        layout.addWidget(self.allow_command_line_override)
        layout.addWidget(self.ask_at_startup)
        note = QLabel("The selected mode is the default. Asking at startup lets the person installing choose between all users and the current user.")
        note.setWordWrap(True)
        layout.addWidget(note)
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
