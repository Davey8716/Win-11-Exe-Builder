from PySide6.QtWidgets import QLabel


class OptionalStatusLabel(QLabel):
    """Reserve form space only while a status message is present."""

    def __init__(self):
        super().__init__()
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self):
        self.setText("")
