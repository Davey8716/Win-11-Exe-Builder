"""Global options button with a geometrically centered menu icon."""

from PySide6.QtCore import QLineF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QPushButton, QStyle, QStyleOptionButton

from .styles import Colors


class OptionsButton(QPushButton):
    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QPainter(self)
        self.style().drawControl(QStyle.CE_PushButton, option, painter, self)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(Colors.TEXT_LIGHT if self.isEnabled() else Colors.BUILD_DISABLED_TEXT, 2)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        center = self.rect().center()
        for offset in (-6, 0, 6):
            y = center.y() + 0.5 + offset
            painter.drawLine(QLineF(center.x() - 7.5, y, center.x() + 8.5, y))
