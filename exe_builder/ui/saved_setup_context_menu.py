"""Delete saved dropdown entries without activating or loading them."""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QMenu


class SavedSetupContextMenu(QObject):
    def __init__(self, dropdown, target_at, delete_target, is_busy, menu_style=""):
        super().__init__(dropdown)
        self.dropdown = dropdown
        self.target_at = target_at
        self.delete_target = delete_target
        self.is_busy = is_busy
        self.menu_style = menu_style
        dropdown.installEventFilter(self)
        dropdown.view().viewport().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.RightButton:
            return True
        if event.type() == QEvent.ContextMenu:
            return True
        if event.type() != QEvent.MouseButtonPress or event.button() != Qt.RightButton:
            return False
        if self.is_busy() or not self.dropdown.isEnabled():
            return True
        if watched is self.dropdown:
            row = self.dropdown.currentIndex()
        else:
            index = self.dropdown.view().indexAt(event.position().toPoint())
            row = index.row() if index.isValid() else -1
        target = self.target_at(row) if row > 0 else None
        if target is None:
            return True
        # Keep the captured identity independent of popup selection and refreshes.
        self.dropdown.hidePopup()
        menu = QMenu(self.dropdown)
        menu.setFont(self.dropdown.font())
        if self.menu_style:
            menu.setStyleSheet(self.menu_style)
        action = menu.addAction("Delete configuration")
        action.triggered.connect(lambda: self.delete_target(target))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(event.globalPosition().toPoint())
        return True
