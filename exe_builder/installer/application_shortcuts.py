from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QVBoxLayout, QWidget


class ApplicationShortcutsPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("applicationShortcutsPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 24, 36, 16)
        layout.setSpacing(10)
        heading = QLabel("Application Shortcuts")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Choose which shortcuts the installer should create."))
        layout.addSpacing(6)
        self.no_start_menu_folder = QCheckBox("Create a Start Menu shortcut without a folder")
        self.no_start_menu_folder.setChecked(True)
        layout.addWidget(self.no_start_menu_folder)
        self.folder_label = QLabel("Application Start Menu folder name")
        layout.addWidget(self.folder_label)
        self.folder_input = QLineEdit()
        self.folder_input.setFixedWidth(450)
        self.folder_label.setBuddy(self.folder_input)
        layout.addWidget(self.folder_input)
        self.allow_folder_change = QCheckBox("Allow the user to change the Start Menu folder name")
        self.allow_folder_change.setChecked(True)
        self.allow_no_folder = QCheckBox("Allow the user to skip Start Menu folder creation")
        self.website_shortcut = QCheckBox("Create a website shortcut in the Start Menu folder")
        for control in (self.allow_folder_change, self.allow_no_folder,
                        self.website_shortcut):
            layout.addWidget(control)
        self.website_label = QLabel("Website address")
        self.website_input = QLineEdit()
        self.website_input.setFixedWidth(450)
        self.website_input.setFixedHeight(32)
        self.website_input.setPlaceholderText("https://example.com")
        self.website_label.setBuddy(self.website_input)
        layout.addWidget(self.website_label)
        layout.addWidget(self.website_input)
        self.website_hint = QLabel("This address is also used as the Application website in Application Information.")
        self.website_hint.setWordWrap(True)
        layout.addWidget(self.website_hint)
        self.desktop_shortcut = QCheckBox("Allow the user to create a desktop shortcut")
        self.desktop_shortcut.setChecked(True)
        layout.addWidget(self.desktop_shortcut)
        layout.addStretch()
        self.folder_edited = False
        self.folder_input.textEdited.connect(self.mark_folder_edited)
        self.no_start_menu_folder.toggled.connect(self.update_folder_controls)
        self.website_shortcut.toggled.connect(self.update_folder_controls)
        self.update_folder_controls()

    def mark_folder_edited(self, text):
        self.folder_edited = True

    def set_application_name(self, name):
        if not self.folder_edited:
            self.folder_input.setText(name.strip())

    def update_folder_controls(self):
        enabled = not self.no_start_menu_folder.isChecked()
        for control in (self.folder_label, self.folder_input, self.allow_folder_change,
                        self.allow_no_folder, self.website_shortcut,
                        self.website_hint):
            control.setEnabled(enabled)
        for control in (self.website_label, self.website_input):
            control.setEnabled(enabled and self.website_shortcut.isChecked())

    def is_complete(self):
        return self.no_start_menu_folder.isChecked() or bool(self.folder_input.text().strip())
