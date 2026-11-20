from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit


class StartAlignedLineEdit(QLineEdit):
    """Keep the beginning of long values visible when the field is idle."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

    def setText(self, text):
        super().setText(text)
        self.home(False)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.home(False)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.hasFocus():
            self.home(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.hasFocus():
            self.home(False)
