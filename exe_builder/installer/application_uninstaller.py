from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QVBoxLayout, QWidget


class ApplicationUninstallerPage(QWidget):
    def __init__(self, shortcuts_page):
        super().__init__()
        self.shortcuts_page = shortcuts_page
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
        self.uninstall_shortcut = QCheckBox("Create an uninstall shortcut in the Start Menu folder")
        for control in (self.create_uninstaller, self.register_app, self.uninstall_shortcut):
            layout.addWidget(control)
        self.shortcut_hint = QLabel()
        self.shortcut_hint.setWordWrap(True)
        layout.addWidget(self.shortcut_hint)
        help_text = QLabel("Uninstall removes installed files and shortcuts. Files you added or changed will be kept.")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        layout.addStretch()
        self.create_uninstaller.toggled.connect(self.update_controls)
        shortcuts_page.no_start_menu_folder.toggled.connect(self.update_controls)
        self.update_controls()

    def update_controls(self):
        enabled = self.create_uninstaller.isChecked()
        has_folder = not self.shortcuts_page.no_start_menu_folder.isChecked()
        self.register_app.setEnabled(enabled)
        self.uninstall_shortcut.setEnabled(enabled and has_folder)
        if not enabled:
            hint = "Enable Create an uninstaller to configure uninstall options."
        elif not has_folder:
            hint = ('Requires a Start Menu folder. On Application Shortcuts, clear '
                    '"Create a Start Menu shortcut without a folder" and enter a folder name.')
        else:
            hint = "The uninstall shortcut is omitted if the user skips the Start Menu folder."
        self.shortcut_hint.setText(hint)
