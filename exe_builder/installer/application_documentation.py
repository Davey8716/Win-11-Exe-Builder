from pathlib import Path
from exe_builder.ui.optional_status_label import OptionalStatusLabel

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)


class ApplicationDocumentationPage(QWidget):
    def __init__(self, defer_validation=False):
        super().__init__()
        self.defer_validation = defer_validation
        self.setObjectName("applicationDocumentationPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 24, 36, 16)
        layout.setSpacing(6)
        heading = QLabel("Application Documentation")
        layout.addWidget(heading)
        intro = QLabel("Select optional documents to display during installation. Leave a field empty to skip that document.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.license_input = self.add_document(layout, "Licence agreement file")
        self.before_input = self.add_document(layout, "Information file shown before installation")
        self.after_input = self.add_document(layout, "Information file shown after installation")
        self.validation_label = OptionalStatusLabel()
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)
        layout.addStretch()

    def add_document(self, layout, title):
        label = QLabel(title)
        layout.addWidget(label)
        row = QHBoxLayout()
        field = QLineEdit()
        field.setReadOnly(True)
        format_help = "Use a plain text (.txt) or Rich Text Format (.rtf) document."
        field.setToolTip(format_help)
        field.setFixedWidth(450)
        label.setBuddy(field)
        field.setPlaceholderText("Optional")
        field.textChanged.connect(self.update_validation)
        row.addWidget(field, 1)
        browse = QPushButton("Browse...")
        browse.setToolTip(format_help)
        browse.clicked.connect(lambda: self.browse_document(field, title))
        row.addWidget(browse)
        clear = QPushButton("Clear")
        clear.clicked.connect(field.clear)
        row.addWidget(clear)
        row.addStretch()
        layout.addLayout(row)
        return field

    def browse_document(self, field, title):
        path, _ = QFileDialog.getOpenFileName(self, title, "", "Documents (*.txt *.rtf)")
        if path:
            field.setText(path)

    def is_complete(self):
        return all(not field.text().strip() or (
            Path(field.text().strip()).is_file()
            and Path(field.text().strip()).suffix.lower() in (".txt", ".rtf")
        ) for field in (self.license_input, self.before_input, self.after_input))

    def update_validation(self):
        if self.defer_validation:
            self.validation_label.setText("Checking installer settings...")
            return
        self.validation_label.setText("" if self.is_complete() else
                                      "Choose an existing .txt or .rtf file, or clear the field to skip it.")
