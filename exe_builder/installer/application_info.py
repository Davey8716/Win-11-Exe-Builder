from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QVBoxLayout, QWidget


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
        description = QLabel("Enter some basic information about your application.")
        layout.addWidget(description)
        layout.addSpacing(16)

        self.name_input = self.add_field(layout, "Application name (required)")
        self.version_input = self.add_field(layout, "Application version (required)")
        self.publisher_input = self.add_field(layout, "Application publisher")
        self.website_input = self.add_field(layout, "Application website")
        layout.addStretch()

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
