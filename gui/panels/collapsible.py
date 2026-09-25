"""Collapsible section widget for the settings sidebar."""

from PySide6.QtWidgets import QWidget, QVBoxLayout, QPushButton, QFrame
from PySide6.QtCore import Qt


class CollapsibleSection(QWidget):
    """A titled section with a clickable header that expands/collapses its body.

    The body layout is exposed as ``content_layout``; add widgets to it after
    construction. The expansion arrow is rendered in the header text to avoid
    relying on style-drawn arrow glyphs.
    """

    def __init__(self, title, expanded=False, parent=None):
        super().__init__(parent)
        self._title = title

        self.toggle_btn = QPushButton()
        self.toggle_btn.setObjectName("sectionHeader")
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setChecked(expanded)
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(self._on_toggled)

        self.content = QFrame()
        self.content.setObjectName("sectionBody")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(10, 8, 10, 10)
        self.content_layout.setSpacing(6)
        self.content.setVisible(expanded)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.toggle_btn)
        layout.addWidget(self.content)

        self._update_header()

    def _on_toggled(self, checked):
        self.content.setVisible(checked)
        self._update_header()

    def _update_header(self):
        arrow = "▾" if self.toggle_btn.isChecked() else "▸"
        self.toggle_btn.setText(f"{arrow}  {self._title}")

    def set_expanded(self, expanded):
        self.toggle_btn.setChecked(expanded)
        self._on_toggled(expanded)
