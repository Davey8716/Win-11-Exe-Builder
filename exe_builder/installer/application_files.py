from pathlib import Path

from exe_builder.ui.start_aligned_line_edit import StartAlignedLineEdit

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QPushButton, QVBoxLayout, QWidget,
)


class ApplicationFilesPage(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("applicationFilesPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 24, 36, 16)
        layout.setSpacing(8)
        heading = QLabel("Application Files")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Select the application EXE and any additional files or folders to include."))
        layout.addSpacing(6)
        self.use_combined_build = QCheckBox("Use the application created by 'Build Both'")
        self.use_combined_build.setToolTip("Configure the installer now; Build Both supplies the fresh EXE and all supporting files.")
        layout.addWidget(self.use_combined_build)

        label = QLabel("Main application EXE (required when building only the installer)")
        layout.addWidget(label)
        executable_row = QHBoxLayout()
        self.executable_input = StartAlignedLineEdit()
        self.executable_input.setReadOnly(True)
        label.setBuddy(self.executable_input)
        self.executable_input.setPlaceholderText("Select your application's EXE")
        executable_row.addWidget(self.executable_input)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self.browse_executable)
        executable_row.addWidget(browse)
        layout.addLayout(executable_row)

        self.launch_after_install = QCheckBox("Offer to launch the application after installation")
        self.launch_after_install.setChecked(True)
        layout.addWidget(self.launch_after_install)
        layout.addWidget(QLabel("Additional files and folders"))
        files_row = QHBoxLayout()
        self.files_list = QListWidget()
        self.files_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        files_row.addWidget(self.files_list, 1)
        buttons = QVBoxLayout()
        add_files = QPushButton("Add Files...")
        add_files.clicked.connect(self.add_files)
        buttons.addWidget(add_files)
        add_folder = QPushButton("Add Folder...")
        add_folder.setToolTip("Selected folders include their contents and subfolders.")
        add_folder.clicked.connect(self.add_folder)
        buttons.addWidget(add_folder)
        self.remove_button = QPushButton("Remove")
        self.remove_button.setEnabled(False)
        self.remove_button.clicked.connect(self.remove_selected)
        self.files_list.itemSelectionChanged.connect(
            lambda: self.remove_button.setEnabled(bool(self.files_list.selectedItems()))
        )
        buttons.addWidget(self.remove_button)
        buttons.addStretch()
        files_row.addLayout(buttons)
        layout.addLayout(files_row, 1)
        self._manual_controls = (self.executable_input, browse, self.files_list, add_files, add_folder)
        self.use_combined_build.toggled.connect(self.update_source)

    def update_source(self):
        manual = not self.use_combined_build.isChecked()
        for control in self._manual_controls:
            control.setEnabled(manual)
        self.remove_button.setEnabled(manual and bool(self.files_list.selectedItems()))
        self.executable_input.setPlaceholderText("Select your application's EXE" if manual else "Application supplied by Build Both")

    def browse_executable(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select application executable", "", "Executable files (*.exe)")
        if path:
            self.executable_input.setText(path)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add application files")
        self.add_paths(paths, "file")

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Add application folder")
        if path:
            self.add_paths([path], "folder")

    def add_paths(self, paths, kind):
        existing = {self.files_list.item(i).data(Qt.ItemDataRole.UserRole)[1].casefold()
                    for i in range(self.files_list.count())}
        for path in paths:
            if path.casefold() not in existing:
                self.files_list.addItem(path)
                self.files_list.item(self.files_list.count() - 1).setData(Qt.ItemDataRole.UserRole, (kind, path))
                existing.add(path.casefold())

    def remove_selected(self):
        for item in self.files_list.selectedItems():
            self.files_list.takeItem(self.files_list.row(item))

    def has_valid_executable(self):
        path = Path(self.executable_input.text().strip())
        return path.suffix.lower() == ".exe" and path.is_file()

    def selected_entries(self):
        return [self.files_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.files_list.count())]
