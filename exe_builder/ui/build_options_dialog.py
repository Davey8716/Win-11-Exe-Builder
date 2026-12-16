"""Global build options dialog with a themed, draggable title bar."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QWidget

from .styles import Colors, WINDOW_CORNER_RADIUS


class BuildOptionsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._drag_offset = None
        self.title_bar = QWidget(self)
        self.title_bar.setObjectName("buildOptionsTitleBar")
        self.title_bar.setFixedHeight(28)
        self.title_bar.installEventFilter(self)
        layout = QHBoxLayout(self.title_bar)
        layout.setContentsMargins(0, 0, 0, 0)
        self.title_label = QLabel("Global Build Options", self.title_bar)
        self.title_label.setFont(QFont("Rubik", 12, QFont.Bold))
        self.title_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(self.title_label, 1)
        close = QPushButton("×", self.title_bar)
        close.setAccessibleName("Close")
        close.setFixedSize(28, 28)
        close.clicked.connect(self.reject)
        layout.addWidget(close)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(Colors.BLACK, 3))
        painter.setBrush(Colors.WINDOW)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5),
                                WINDOW_CORNER_RADIUS, WINDOW_CORNER_RADIUS)

    def eventFilter(self, watched, event):
        if watched is self.title_bar:
            if event.type() == event.Type.MouseButtonPress and event.button() == Qt.LeftButton:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True
            if event.type() == event.Type.MouseMove and self._drag_offset is not None:
                self.move(event.globalPosition().toPoint() - self._drag_offset)
                return True
            if event.type() == event.Type.MouseButtonRelease and event.button() == Qt.LeftButton:
                self._drag_offset = None
                return True
        return super().eventFilter(watched, event)
