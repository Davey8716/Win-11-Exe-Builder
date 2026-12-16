"""A mouse-transparent rounded frame for the main window."""

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from .styles import Colors, WINDOW_CORNER_RADIUS


class WindowTitleBar(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(30)
        self._drag_offset = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 2, 6, 0)
        icon = QLabel(self)
        icon.setPixmap(parent.windowIcon().pixmap(16, 16))
        icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(icon)
        layout.addStretch()
        for text, name, action in (("−", "Minimize", parent.showMinimized),
                                   ("×", "Close", parent.close)):
            button = QPushButton(text, self)
            button.setAccessibleName(name)
            button.setFixedSize(32, 24)
            button.setStyleSheet("QPushButton { color: white; background: transparent; border: none; font-size: 18px; } QPushButton:hover { background: #4a6fa8; }")
            button.clicked.connect(action)
            layout.addWidget(button)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None:
            self.window().move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_offset = None
            event.accept()


class WindowBorder(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TranslucentBackground)
        parent.installEventFilter(self)
        self._sync_shape(parent)
        self.show()
        self.raise_()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() in (QEvent.Resize, QEvent.Show):
            self._sync_shape(watched)
            self.raise_()
        return super().eventFilter(watched, event)

    def _sync_shape(self, window):
        self.setGeometry(window.rect())
        path = QPainterPath()
        path.addRoundedRect(QRectF(window.rect()), WINDOW_CORNER_RADIUS, WINDOW_CORNER_RADIUS)
        window.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(Colors.BLACK, 3))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5),
                                WINDOW_CORNER_RADIUS, WINDOW_CORNER_RADIUS)
