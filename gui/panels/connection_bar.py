"""Connection header bar: stream URL, model/task selection, connect/stop."""

from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLineEdit, QPushButton, QComboBox, QLabel
)


class ConnectionBar(QWidget):
    """Flat header bar across the top of the main window.

    Dumb widget: builds controls and exposes them as attributes. All signal
    wiring and behavior stay in MainWindow.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("connectionBar")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self.url_input = QLineEdit()
        self.url_input.setAccessibleName("Stream URL")
        self.url_input.setPlaceholderText(
            "Enter stream URL (e.g., https://twitch.tv/channel or twitch.tv/channel)"
        )
        self.url_input.setMinimumHeight(32)
        layout.addWidget(self.url_input, 1)

        layout.addWidget(QLabel("Model"))
        self.model_combo = QComboBox()
        self.model_combo.setAccessibleName("Model")
        self.model_combo.addItems(['small (Whisper)'])  # Populated by ModelManager
        self.model_combo.setMinimumHeight(32)
        self.model_combo.setMinimumWidth(160)
        layout.addWidget(self.model_combo)

        layout.addWidget(QLabel("Task"))
        self.task_combo = QComboBox()
        self.task_combo.setAccessibleName("Task")
        self.task_combo.addItems(['translate', 'transcribe'])
        self.task_combo.setMinimumHeight(32)
        layout.addWidget(self.task_combo)

        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setProperty("accent", "true")
        self.connect_btn.setMinimumHeight(32)
        self.connect_btn.setMinimumWidth(96)
        layout.addWidget(self.connect_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setProperty("danger", "true")
        self.stop_btn.setMinimumHeight(32)
        self.stop_btn.setMinimumWidth(72)
        self.stop_btn.setEnabled(False)
        layout.addWidget(self.stop_btn)
