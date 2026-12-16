"""Shared configuration backup menu and file drop target."""

import json

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QFont, QPainterPath, QRegion
from PySide6.QtWidgets import QMenu, QMessageBox, QPushButton

from exe_builder.ui.styles import (
    CONFIRMATION_MESSAGE_BOX_STYLE, Colors, WINDOW_CORNER_RADIUS, button_base, qcolor_name,
)
from exe_builder.ui.configuration_folder import ConfigurationFolderController


class RoundedConfigurationMenu(QMenu):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), WINDOW_CORNER_RADIUS, WINDOW_CORNER_RADIUS)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))


class ConfigurationMenu(QPushButton):
    def __init__(self, host):
        super().__init__("Configurations")
        self.host = host
        self.folder_controller = ConfigurationFolderController(host)
        self.setObjectName("configurationMenuButton")
        self.setAccessibleName("Configuration import and export")
        self.setToolTip("Import or export saved configurations. Drop a Python or Installer JSON backup here to import it.")
        self.setFixedSize(155, 34)
        self.setStyleSheet(button_base())
        font = self.font()
        font.setBold(True)
        self.setFont(font)
        self.setAcceptDrops(True)
        self.backup_menu = RoundedConfigurationMenu(self)
        self.backup_menu.setAttribute(Qt.WA_TranslucentBackground)
        menu_font = QFont("Rubik", 12, QFont.Bold)
        self.backup_menu.setFont(menu_font)
        self.backup_menu.setStyleSheet(
            f"QMenu {{ background: {qcolor_name(Colors.WINDOW)}; color: white; border: 3px solid black; border-radius: {WINDOW_CORNER_RADIUS}px; padding: 4px 0; }}"
            "QMenu::item { padding: 6px 12px; }"
            f"QMenu::item:selected:enabled {{ background: {qcolor_name(Colors.SELECTION_BG)}; }}"
            f"QMenu::item:disabled {{ color: {qcolor_name(Colors.BUILD_DISABLED_TEXT)}; }}"
        )
        self.actions_by_builder = {}
        for builder, label in (("python", "Python"), ("installer", "Installer")):
            for operation in ("import", "export"):
                action = self.backup_menu.addAction(f"{operation.title()} {label} configurations")
                action.setFont(menu_font)
                action.triggered.connect(
                    lambda checked=False, b=builder, op=operation: self.run_operation(b, op)
                )
                self.actions_by_builder[builder, operation] = action
            if builder == "python":
                self.backup_menu.addSeparator()
        self.backup_menu.addSeparator()
        self.open_folder_action = self.backup_menu.addAction("Open configuration folder")
        self.change_folder_action = self.backup_menu.addAction("Change configuration folder…")
        self.open_folder_action.setFont(menu_font)
        self.change_folder_action.setFont(menu_font)
        self.open_folder_action.triggered.connect(self.folder_controller.open_folder)
        self.change_folder_action.triggered.connect(lambda: self.folder_controller.configure())
        self.setMenu(self.backup_menu)
        self.backup_menu.aboutToShow.connect(self.refresh_actions)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(150)
        self.refresh_timer.timeout.connect(self.refresh_actions)
        self.refresh_timer.start()

    def busy(self):
        panel = getattr(self.host, "installer_panel", None)
        workflow = getattr(self.host, "workflow_controller", None)
        return bool(self.host.building or (panel and panel.finish_page.busy)
                    or (workflow and workflow.combined.active))

    def refresh_actions(self):
        busy = self.busy()
        self.setEnabled(not busy)
        self.open_folder_action.setEnabled(not busy)
        self.change_folder_action.setEnabled(not busy)
        folder = self.folder_controller.folder or "Not configured"
        self.setToolTip(f"Import or export saved configurations.\nMaster folder: {folder}")
        panel = getattr(self.host, "installer_panel", None)
        backups = self.folder_controller.import_backups() if not busy else {}
        for (builder, operation), action in self.actions_by_builder.items():
            available = bool(panel) if builder == "installer" else True
            if operation == "export":
                available = (panel.preset_dropdown.count() > 1 if builder == "installer" and panel
                             else bool(self.host.saved_build_setups) if builder == "python" else False)
            else:
                available = available and bool(backups.get(builder))
            action.setEnabled(available and not busy)
        python_import = getattr(self.host, "import_python_build_setups_btn", None)
        if python_import is not None:
            python_import.setEnabled(self.actions_by_builder["python", "import"].isEnabled()
                                     and not self.host.environment_sync_controller.is_running)
        installer_import = getattr(panel.finish_page, "import_setups_button", None) if panel else None
        if installer_import is not None:
            installer_import.setEnabled(self.actions_by_builder["installer", "import"].isEnabled())

    def show_result(self, message):
        dialog = QMessageBox(self.host)
        dialog.setWindowTitle("Configuration backup")
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText(message)
        dialog.setIcon(QMessageBox.Information)
        dialog.setStandardButtons(QMessageBox.Ok)
        dialog.setFont(QFont("Rubik", 11, QFont.Bold))
        dialog.setStyleSheet(CONFIRMATION_MESSAGE_BOX_STYLE)
        dialog.exec()

    def run_operation(self, builder, operation, path=None):
        self.refresh_actions()
        if not self.actions_by_builder[builder, operation].isEnabled() and (
                path is None or operation != "import" or self.busy()):
            return
        self.host._shared_configuration_feedback = True
        try:
            if builder == "installer":
                if operation == "import":
                    self.host.installer_panel.import_setups(path)
                else:
                    self.host.installer_panel.export_setups()
            elif operation == "import":
                self.host._import_saved_build_setups("python", path)
            else:
                self.host._export_saved_build_setups("python")
        finally:
            self.host._shared_configuration_feedback = False
            self.refresh_actions()

    def dragEnterEvent(self, event):
        if not self.busy() and event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        if self.busy():
            event.ignore()
            return
        urls = event.mimeData().urls()
        if len(urls) != 1 or not urls[0].isLocalFile() or not urls[0].toLocalFile().lower().endswith(".json"):
            self.show_result("Drop one local JSON configuration backup at a time.")
            event.ignore()
            return
        path = urls[0].toLocalFile()
        try:
            with open(path, encoding="utf-8") as stream:
                payload = json.load(stream)
            if (not isinstance(payload, dict)
                    or payload.get("format") != "win11-exe-builder-saved-setups"
                    or payload.get("builder") not in ("python", "installer")):
                raise ValueError("Choose a Python or Installer configuration backup.")
        except (OSError, UnicodeError, ValueError) as error:
            self.show_result(f"Could not import configurations: {error}")
            event.ignore()
            return
        self.run_operation(payload["builder"], "import", path)
        event.acceptProposedAction()
