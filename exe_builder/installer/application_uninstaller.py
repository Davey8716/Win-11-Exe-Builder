from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QVBoxLayout, QWidget


class ApplicationUninstallerPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("applicationUninstallerPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 24, 36, 16)
        layout.setSpacing(14)
        heading = QLabel("Application Uninstaller")
        layout.addWidget(heading)
        intro = QLabel("Choose how people can uninstall your application.")
        layout.addWidget(intro)
        self.create_uninstaller = QCheckBox("Create an uninstaller")
        self.create_uninstaller.setChecked(True)
        self.register_app = QCheckBox("Show in Windows Installed apps")
        self.register_app.setChecked(True)
        for control in (self.create_uninstaller, self.register_app):
            layout.addWidget(control)
        help_text = QLabel("Uninstall removes installed files and shortcuts. Files you added or changed will be kept.")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        layout.addStretch()
        self.create_uninstaller.toggled.connect(self.update_controls)
        self.update_controls()

    def update_controls(self):
        enabled = self.create_uninstaller.isChecked()
        self.register_app.setEnabled(enabled)
