"""Shared configuration backup location and compact themed dialogs."""

import html
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QVBoxLayout,
)

from .styles import (CONFIRMATION_MESSAGE_BOX_STYLE, Colors, apply_native_title_bar_style,
                     button_base, qcolor_name)


class ConfigurationDialog(QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        font = self.font()
        font.setBold(True)
        self.setFont(font)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(500)
        self.setStyleSheet(f"""
            QWidget {{ font-weight: bold; }}
            QDialog {{ background: {qcolor_name(Colors.PANEL_BG)}; }}
            QLabel {{ color: white; }}
            QLineEdit, QListWidget {{ background: {qcolor_name(Colors.WINDOW)};
                color: white; border: 1px solid black; padding: 6px; }}
            QListWidget::item:selected {{ background: {qcolor_name(Colors.TITLE_BG)}; color: white; }}
        """)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 20, 20, 20)
        self.body.setSpacing(12)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {qcolor_name(Colors.WARNING)};")
        self.error.hide()

    def buttons(self, accept_text):
        self.body.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(accept_text)
        for button in buttons.buttons():
            button.setStyleSheet(button_base())
            button.setMinimumSize(90, 32)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.body.addWidget(buttons)
        return buttons

    def show_error(self, message):
        self.error.setText(str(message))
        self.error.show()

    def showEvent(self, event):
        super().showEvent(event)
        apply_native_title_bar_style(self, caption=Colors.PANEL_BG)


class ConfigurationFolderWizard(ConfigurationDialog):
    def __init__(self, controller, reason=""):
        super().__init__(controller.host, "Set up configuration folder")
        self.controller = controller
        description = QLabel("Choose a master folder for your configuration backups. "
                             "Exports will be saved here and imports will come from here.")
        description.setWordWrap(True)
        self.body.addWidget(description)
        self.path_input = QLineEdit(controller.folder)
        self.path_input.setPlaceholderText("Choose a configuration folder…")
        self.path_input.setAccessibleName("Master configuration folder")
        row = QHBoxLayout()
        row.addWidget(self.path_input)
        browse = QPushButton("Browse…")
        browse.setStyleSheet(button_base())
        browse.setMinimumHeight(32)
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        self.body.addLayout(row)
        self.buttons("Save folder")
        if reason:
            self.show_error(reason)

    def browse(self):
        path = QFileDialog.getExistingDirectory(
            self, "Choose master configuration folder", self.path_input.text() or str(Path.home()))
        if path:
            self.path_input.setText(path)

    def accept(self):
        try:
            self.controller.set_folder(self.path_input.text())
        except (OSError, ValueError, RuntimeError) as error:
            self.show_error(error)
            return
        super().accept()


class ConfigurationImportPicker(ConfigurationDialog):
    def __init__(self, controller, builder):
        super().__init__(controller.host, f"Import { {'python': 'Python', 'dotnet': 'C#', 'installer': 'Installer'}[builder]} configurations")
        self.controller = controller
        self.builder = builder
        self.path = None
        location = QLabel(f'<a href="folder" style="color: #7dbbff;">{html.escape(controller.folder)}</a>')
        location.setAccessibleName("Open configuration folder")
        location.setWordWrap(True)
        location.setTextInteractionFlags(Qt.TextBrowserInteraction)
        location.setToolTip("Open the configuration folder in File Explorer")
        location.linkActivated.connect(
            lambda _: QDesktopServices.openUrl(QUrl.fromLocalFile(controller.folder))
        )
        self.body.addWidget(location)
        self.files = QListWidget()
        self.files.setMinimumHeight(210)
        self.files.setAccessibleName("Configuration backups, newest first")
        self.body.addWidget(self.files)
        self.import_buttons = self.buttons("Import")
        self.files.setContextMenuPolicy(Qt.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self.show_context_menu)
        self.files.itemDoubleClicked.connect(lambda _: self.accept())
        self.refresh_files()

    def refresh_files(self):
        self.files.clear()
        paths = self.controller.import_backups().get(self.builder, [])
        for path in paths:
            item = QListWidgetItem(path.name)
            item.setData(Qt.UserRole, str(path))
            self.files.addItem(item)
        self.import_buttons.button(QDialogButtonBox.Save).setEnabled(bool(paths))
        if paths:
            self.files.setCurrentRow(0)
            self.error.hide()
        else:
            self.show_error("No JSON backups found. Copy your configuration backups into this folder first.")

    def show_context_menu(self, position):
        item = self.files.itemAt(position)
        menu = QMenu(self)
        if item is not None:
            self.files.setCurrentItem(item)
            menu.addAction("Delete", lambda: self.delete_backups([item.data(Qt.UserRole)]))
        if self.files.count():
            menu.addAction("Delete all", lambda: self.delete_backups(
                [self.files.item(i).data(Qt.UserRole) for i in range(self.files.count())], all_items=True))
            menu.exec(self.files.viewport().mapToGlobal(position))

    def delete_backups(self, paths, all_items=False):
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Delete configuration backups" if all_items else "Delete configuration backup")
        dialog.setText("Permanently delete all configuration backups shown here?" if all_items
                       else f"Permanently delete configuration backup '{Path(paths[0]).name}'?")
        dialog.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        dialog.setDefaultButton(QMessageBox.No)
        dialog.setIcon(QMessageBox.Warning)
        dialog.setStyleSheet(CONFIRMATION_MESSAGE_BOX_STYLE)
        if dialog.exec() != QMessageBox.Yes:
            return
        errors = []
        for name in paths:
            path = Path(name)
            try:
                if not self.controller.contains(path) or path.suffix.lower() != ".json" or not path.is_file():
                    raise OSError("File is missing or no longer inside the configuration folder")
                path.unlink()
            except OSError as error:
                errors.append(f"{path.name}: {error}")
        self.refresh_files()
        self.controller.host.configuration_menu_btn.refresh_actions()
        if errors:
            self.show_error("Could not delete configuration backup(s):\n" + "\n".join(errors))

    def accept(self):
        item = self.files.currentItem()
        if item is not None:
            self.path = item.data(Qt.UserRole)
            super().accept()


class ConfigurationFolderController:
    def import_backups(self):
        """List nonempty backups by builder, reusing metadata for unchanged files."""
        previous = getattr(self, "_backup_metadata", {})
        metadata = self._backup_metadata = {}
        backups = {}
        if not self.folder:
            return backups
        try:
            paths = list(Path(self.folder).iterdir())
        except OSError:
            return backups
        for path in paths:
            if path.suffix.lower() != ".json" or not self.contains(path):
                continue
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
                stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
                cached_stamp, builder = previous.get(path, (None, None))
                if stamp != cached_stamp:
                    builder = None
                    try:
                        payload = json.loads(path.read_text(encoding="utf-8"))
                    except ValueError:
                        payload = None
                    if (isinstance(payload, dict)
                            and payload.get("format") == "win11-exe-builder-saved-setups"
                            and isinstance(payload.get("saved_setups"), list)
                            and payload["saved_setups"]):
                        mode = payload.get("builder")
                        if mode in ("python", "installer", "dotnet") and (
                                payload.get("version") == 2 or
                                (mode != "installer" and payload.get("version") == 1)):
                            builder = mode
                metadata[path] = (stamp, builder)
                if builder:
                    backups.setdefault(builder, []).append(path)
            except OSError:
                continue
        for paths in backups.values():
            paths.sort(key=lambda path: (metadata[path][0][0], path.name), reverse=True)
        return backups

    def __init__(self, host):
        self.host = host

    @property
    def folder(self):
        value = getattr(self.host, "configuration_master_folder", "")
        return value if isinstance(value, str) else ""

    def busy(self):
        return self.host.configuration_menu_btn.busy()

    @staticmethod
    def validate_folder(value):
        if not value.strip():
            raise ValueError("Choose a folder to continue.")
        root = Path(value).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Choose an existing folder.")
        # Test actual access, including ACL and disconnected-drive failures.
        with os.scandir(root) as entries:
            next(entries, None)
        with tempfile.TemporaryFile(dir=root) as stream:
            stream.write(b"\0")
            stream.flush()
        return root

    def set_folder(self, value):
        root = self.validate_folder(value)
        state = self.host.state_ctrl
        preferences = state._read(state.preferences_file_path())
        preferences["configuration_master_folder"] = str(root)
        # Unlike the general state writer, report failures before closing setup.
        destination = Path(state.preferences_file_path())
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                             delete=False, suffix=".tmp") as stream:
                temporary = Path(stream.name)
                json.dump(preferences, stream, indent=4)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self.host.configuration_master_folder = str(root)
        self.host.configuration_menu_btn.refresh_actions()

    def configure(self, reason=""):
        if self.busy():
            return False
        wizard = ConfigurationFolderWizard(self, reason)
        try:
            return wizard.exec() == QDialog.Accepted
        finally:
            wizard.deleteLater()

    def ensure_folder(self):
        if self.busy():
            return False
        if not self.folder:
            return self.configure()
        try:
            self.validate_folder(self.folder)
            return True
        except (OSError, ValueError, RuntimeError) as error:
            return self.configure(f"The configuration folder is unavailable: {error}")

    def contains(self, path):
        try:
            return bool(self.folder) and Path(path).resolve(strict=True).parent == Path(self.folder).resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            return False

    def import_path(self, builder, path=None):
        if not self.ensure_folder():
            return None
        if path is None:
            try:
                picker = ConfigurationImportPicker(self, builder)
                try:
                    if picker.exec() != QDialog.Accepted:
                        return None
                    path = picker.path
                finally:
                    picker.deleteLater()
            except OSError as error:
                self.host.configuration_menu_btn.show_result(f"Could not list configuration backups: {error}")
                return None
        if not path or not self.contains(path) or Path(path).suffix.lower() != ".json" or not Path(path).is_file():
            self.host.configuration_menu_btn.show_result(
                "Choose a JSON backup directly inside the master configuration folder. "
                "Copy backups from other locations into that folder first.")
            return None
        return str(path)

    def export_path(self, builder):
        if not self.ensure_folder():
            return None
        stem = f"{builder}_configurations_{datetime.now():%Y-%m-%d_%H%M%S}"
        path = Path(self.folder) / f"{stem}.json"
        suffix = 2
        while os.path.lexists(path):
            path = Path(self.folder) / f"{stem}_{suffix}.json"
            suffix += 1
        return str(path)

    def open_folder(self):
        if self.ensure_folder():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder))
