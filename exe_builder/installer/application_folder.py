from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget


class ApplicationFolderPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("applicationFolderPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 24, 36, 16)
        layout.setSpacing(6)
        heading = QLabel("Application Folder")
        layout.addWidget(heading)
        intro = QLabel("Choose where your application will be installed on the user's computer. You'll select the application files on the next page.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(6)
        layout.addWidget(QLabel("Installation location"))
        self.location_input = QComboBox()
        self.location_input.setFixedWidth(450)
        self.location_input.addItems(["Program Files", "Current user's application folder", "Custom location"])
        layout.addWidget(self.location_input)
        self.location_help = QLabel()
        self.location_help.setWordWrap(True)
        layout.addWidget(self.location_help)
        self.custom_label = QLabel("Custom location on the user's computer")
        self.custom_input = QLineEdit()
        self.custom_input.setFixedWidth(450)
        self.custom_input.setPlaceholderText("For example: D:\\Applications")
        layout.addWidget(self.custom_label)
        self.custom_change = self.add_change_field(layout, self.custom_input, "Custom location")
        layout.addWidget(QLabel("Application folder name"))
        self.folder_input = QLineEdit()
        self.folder_input.setFixedWidth(450)
        self.add_change_field(layout, self.folder_input, "Application folder name", folder_name=True)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.preview)
        self.allow_change = QCheckBox("Allow the user to choose a different installation folder")
        self.allow_change.setChecked(True)
        layout.addWidget(self.allow_change)
        layout.addStretch()

        self.folder_edited = False
        self.folder_input.textEdited.connect(self.mark_folder_edited)
        self.folder_input.textChanged.connect(self.update_preview)
        self.custom_input.textChanged.connect(self.update_preview)
        self.location_input.currentIndexChanged.connect(self.update_location)
        self.update_location()

    def add_change_field(self, layout, field, title, folder_name=False):
        field.setReadOnly(True)
        row = QHBoxLayout()
        row.addWidget(field)
        change = QPushButton("Change...")
        def edit():
            text, accepted = QInputDialog.getText(self, title, title, text=field.text())
            if accepted:
                if folder_name:
                    self.folder_edited = True
                field.setText(text)
        change.clicked.connect(edit)
        row.addWidget(change)
        row.addStretch()
        layout.addLayout(row)
        return change

    def mark_folder_edited(self, text):
        self.folder_edited = True

    def set_application_name(self, name):
        if not self.folder_edited:
            self.folder_input.setText(name.strip())

    def update_location(self):
        index = self.location_input.currentIndex()
        self.custom_label.setVisible(index == 2)
        self.custom_input.setVisible(index == 2)
        self.custom_change.setVisible(index == 2)
        self.location_help.setText([
            "Installs in Program Files. Administrator permission is usually required.",
            "Installs for the current Windows user. This normally allows installation without administrator permission.",
            "Choose Change to enter a location on the user's computer. Administrator permission may be needed depending on the location.",
        ][index])
        self.update_preview()

    def update_preview(self):
        index = self.location_input.currentIndex()
        base = ["C:\\Program Files", "C:\\Users\\<username>\\AppData\\Local\\Programs", self.custom_input.text().strip()][index]
        folder = self.folder_input.text().strip() or "My App"
        path = base.rstrip("\\/") + "\\" + folder if base else "Enter a custom location above."
        self.preview.setText("Example installation path: " + path + ("\n<username> represents the Windows username." if index == 1 else ""))
