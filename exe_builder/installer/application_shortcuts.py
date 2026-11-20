from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QRadioButton, QVBoxLayout, QWidget
from .setup_config import normalize_website_address


class _LocationChoice(QRadioButton):
    def nextCheckState(self):
        # A selected location stays selected when clicked again.
        self.setChecked(True)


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
        layout.addWidget(QLabel("Application shortcut location"))
        self.use_start_menu_folder = _LocationChoice("In a Start Menu folder")
        self.no_start_menu_folder = _LocationChoice("Directly in the Start Menu (no folder)")
        # Keep the existing persisted boolean authoritative, including when presets
        # restore it with signals blocked. Synchronize the inverse choice below.
        self.use_start_menu_folder.setAutoExclusive(False)
        self.no_start_menu_folder.setAutoExclusive(False)
        self.no_start_menu_folder.setChecked(True)
        layout.addWidget(self.no_start_menu_folder)
        layout.addWidget(self.use_start_menu_folder)
        self.location_help = QLabel()
        self.location_help.setWordWrap(True)
        layout.addWidget(self.location_help)
        self.folder_label = QLabel("Start Menu folder name")
        layout.addWidget(self.folder_label)
        self.folder_input = QLineEdit()
        self.folder_input.setFixedWidth(450)
        self.folder_label.setBuddy(self.folder_input)
        layout.addWidget(self.folder_input)
        self.allow_folder_change = QCheckBox("Allow the user to rename the Start Menu folder")
        self.allow_folder_change.setChecked(True)
        self.allow_no_folder = QCheckBox("Allow the user to skip creating the Start Menu folder")
        self.website_shortcut = QCheckBox("Create a website shortcut in the Start Menu folder")
        for control in (self.allow_folder_change, self.allow_no_folder,
                        self.website_shortcut):
            layout.addWidget(control)
        self.website_label = QLabel("Website address")
        self.website_input = QLineEdit()
        self.website_input.setFixedWidth(450)
        self.website_input.setFixedHeight(32)
        self.website_input.setPlaceholderText("www.example.com or https://example.com")
        self.website_label.setBuddy(self.website_input)
        layout.addWidget(self.website_label)
        layout.addWidget(self.website_input)
        self.website_help = QLabel()
        self.website_help.setWordWrap(True)
        layout.addWidget(self.website_help)
        self.website_input.setToolTip("This address is also used as the website in Application Information.")
        self.desktop_shortcut = QCheckBox("Offer to create a desktop shortcut")
        self.desktop_shortcut.setChecked(True)
        layout.addWidget(self.desktop_shortcut)
        layout.addStretch()
        self.folder_edited = False
        self.folder_input.textEdited.connect(self.mark_folder_edited)
        self.no_start_menu_folder.toggled.connect(self.update_folder_controls)
        self.use_start_menu_folder.toggled.connect(
            lambda checked: self.no_start_menu_folder.setChecked(not checked))
        self.website_shortcut.toggled.connect(self.update_folder_controls)
        self.website_input.textChanged.connect(self.update_website_help)
        self.website_input.editingFinished.connect(self.normalize_website)
        self.update_folder_controls()

    def mark_folder_edited(self, text):
        self.folder_edited = True

    def set_application_name(self, name):
        if not self.folder_edited:
            self.folder_input.setText(name.strip())

    def update_folder_controls(self):
        enabled = not self.no_start_menu_folder.isChecked()
        blocker = QSignalBlocker(self.use_start_menu_folder)
        self.use_start_menu_folder.setChecked(enabled)
        del blocker
        self.location_help.setText(
            "Folder settings below apply to the Start Menu folder."
            if enabled else
            "No Start Menu folder will be created. Folder settings and the website "
            "shortcut below do not apply. Select 'In a Start Menu folder' to use them.")
        for control in (self.folder_label, self.folder_input, self.allow_folder_change,
                        self.allow_no_folder, self.website_shortcut):
            control.setEnabled(enabled)
        for control in (self.website_label, self.website_input):
            control.setEnabled(enabled and self.website_shortcut.isChecked())
        self.update_website_help()

    def update_website_help(self):
        required = not self.no_start_menu_folder.isChecked() and self.website_shortcut.isChecked()
        self.website_label.setText("Website address (required)" if required else "Website address")
        valid = normalize_website_address(self.website_input.text()).lower().startswith(("http://", "https://"))
        self.website_help.setText(
            "Enter a website address, such as www.example.com, before continuing, "
            "or untick 'Create a website shortcut'." if required and not valid else "")
        self.website_help.setVisible(required and not valid)

    def normalize_website(self):
        self.website_input.setText(normalize_website_address(self.website_input.text()))

    def is_complete(self):
        return self.no_start_menu_folder.isChecked() or (
            bool(self.folder_input.text().strip()) and (
                not self.website_shortcut.isChecked() or
                normalize_website_address(self.website_input.text()).lower().startswith(("http://", "https://"))))
