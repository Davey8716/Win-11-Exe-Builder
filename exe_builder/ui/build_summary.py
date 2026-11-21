"""Shared labelled rows for build configuration reviews."""
from html import escape
import re
import ntpath

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QTextDocument
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from .clickable_path_label import ClickablePathLabel


class SummaryPathRow(str):
    """Formatted review text with a separate, absolute filesystem click target."""

    def __new__(cls, text, path=""):
        row = super().__new__(cls, text)
        target = str(path or "")
        row.path = target if ntpath.isabs(target) and "<username>" not in target else ""
        return row


class BuildSummary(QScrollArea):
    """Scrollable review with aligned labels and independently wrapping values."""

    pathActivated = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(80)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFrameShape(QFrame.NoFrame)
        self.viewport().setAutoFillBackground(False)
        self._document = QTextDocument(self)
        self._html = ""
        self._sections = None
        self._path_targets = None
        self._scroll_position = 0
        self.rows = []
        self.section_headings = []

    def document(self):
        return self._document

    def toHtml(self):
        return self._html

    def toPlainText(self):
        return self._document.toPlainText()

    def set_sections(self, sections, html):
        targets = tuple(getattr(row, "path", "") for _, rows in sections for row in rows)
        if sections == self._sections and targets == self._path_targets:
            for _, value in self.rows:
                if isinstance(value, ClickablePathLabel):
                    value.set_path(value.path())
            return
        self._sections = sections
        self._path_targets = targets
        self._scroll_position = self.verticalScrollBar().value()
        self._html = html
        self._document.setHtml(html)
        content = QWidget()
        content.setMinimumWidth(0)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(5)
        self.rows = []
        self.section_headings = []
        from .styles import Colors, qcolor_name
        for title, rows in sections:
            if title:
                heading = QLabel(title)
                heading.setFont(QFont("Rubik", 12, QFont.Bold))
                layout.addSpacing(7)
                layout.addWidget(heading)
                self.section_headings.append(heading)
            for text in rows:
                label_html, separator, value_html = text.partition(":")
                if not separator:
                    label_html, value_html = "Notes", text
                if not value_html.strip():
                    value_html = "None selected"
                label_doc = QTextDocument()
                label_doc.setHtml(label_html)
                label = QLabel(label_doc.toPlainText())
                label.setTextFormat(Qt.PlainText)
                label.setFixedWidth(205)
                label.setWordWrap(True)
                rendered_value = value_html.strip().removeprefix("<br>")
                # Add wrap points to displayed paths without changing review/export data.
                rendered_value = "".join(
                    part if part.startswith("<") else re.sub(r"([/\\])", r"\1" + "\u200b", part)
                    for part in re.split(r"(<[^>]*>)", rendered_value)
                )
                if isinstance(text, SummaryPathRow):
                    value = ClickablePathLabel()
                    value.set_path(text.path)
                    value.pathActivated.connect(self.pathActivated)
                    value.setText(rendered_value)
                else:
                    value = QLabel(rendered_value)
                value.setTextFormat(Qt.RichText)
                value.setWordWrap(True)
                value.setMinimumWidth(0)
                value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                value.setStyleSheet(
                    f"QLabel {{ color: white; background-color: {qcolor_name(Colors.DISABLED_BG)}; "
                    f"border: 1px solid {qcolor_name(Colors.BORDER_DARK)}; padding: 2px 4px; }}"
                )
                for widget in (label, value):
                    widget.setFont(QFont("Rubik", 11, QFont.Bold))
                    widget.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    widget.setTextInteractionFlags(Qt.NoTextInteraction)
                    widget.setFocusPolicy(Qt.NoFocus)
                value.setMinimumHeight(value.fontMetrics().lineSpacing() * 2 + 2)
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(8)
                row.addWidget(label)
                row.addWidget(value, 1)
                layout.addLayout(row)
                self.rows.append((label, value))
        layout.addStretch()
        previous = self.takeWidget()
        self.setWidget(content)
        content.setAutoFillBackground(False)
        if previous is not None:
            previous.deleteLater()
        self._restore_scroll_position()
        QTimer.singleShot(0, self._restore_scroll_position)

    def _restore_scroll_position(self):
        self.verticalScrollBar().setValue(self._scroll_position)

    def reset_scroll(self):
        self._scroll_position = 0
        self._restore_scroll_position()

    def setPlainText(self, text):
        self.set_sections([("Summary unavailable", ["Details: " + escape(str(text))])], escape(str(text)))


