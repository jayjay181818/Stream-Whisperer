"""
MainWindow: Primary GUI interface for Stream Whisperer application.
Modern PySide6 interface with real-time transcript display and controls.
"""

import os
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTextEdit, QLineEdit, QPushButton, QLabel, QStatusBar,
    QGroupBox, QComboBox, QSpinBox, QCheckBox, QProgressBar,
    QSplitter, QMessageBox, QTabWidget, QGridLayout, QSlider,
    QSizePolicy, QSpacerItem, QFormLayout, QDialogButtonBox, QFrame,
    QToolButton, QButtonGroup
)
from PySide6.QtCore import Qt, QSettings, QRect, QTimer, QPropertyAnimation, QEasingCurve, Signal
from PySide6.QtGui import QFont, QShortcut, QKeySequence, QPainter, QColor, QTextCharFormat, QTextCursor
import re
import datetime


class DetachableTranscriptWindow(QMainWindow):
    """Detachable transcript window with transparency control"""
    
    def __init__(self, parent=None):
        super().__init__(None)  # No parent - completely independent window
        self.setWindowTitle("Stream Transcript - Detached")
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.FramelessWindowHint | 
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(100, 100, 600, 400)
        
        # Create main widget and layout
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(8, 8, 8, 8)
        
        # Add draggable header area
        self.header_widget = QWidget()
        self.header_widget.setObjectName("draggable_header")
        self.header_widget.setMinimumHeight(40)  # Bigger draggable area
        self.header_widget.setMaximumHeight(40)
        header_layout = QHBoxLayout(self.header_widget)
        header_layout.setContentsMargins(10, 8, 10, 8)
        
        # Empty header for clean look - just draggable space
        header_layout.addStretch()
        
        # Close button in header
        self.close_btn = QPushButton("❌")
        self.close_btn.setFixedSize(25, 25)
        self.close_btn.setToolTip("Close detached window")
        self.close_btn.clicked.connect(self.close)
        header_layout.addWidget(self.close_btn)
        
        main_layout.addWidget(self.header_widget)
        
        # Add search bar with slide animation
        self.search_widget = QWidget()
        self.search_widget.setMaximumHeight(0)  # Start collapsed
        search_layout = QHBoxLayout(self.search_widget)
        search_layout.setContentsMargins(5, 0, 5, 0)
        
        # Search input
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Search transcripts...")
        self.search_input.textChanged.connect(self.on_search_changed)
        search_layout.addWidget(self.search_input)
        
        # Search controls
        self.search_prev_btn = QPushButton("⬆")
        self.search_prev_btn.setFixedSize(25, 25)
        self.search_prev_btn.setToolTip("Previous match")
        self.search_prev_btn.clicked.connect(self.search_previous)
        search_layout.addWidget(self.search_prev_btn)
        
        self.search_next_btn = QPushButton("⬇")
        self.search_next_btn.setFixedSize(25, 25)
        self.search_next_btn.setToolTip("Next match")
        self.search_next_btn.clicked.connect(self.search_next)
        search_layout.addWidget(self.search_next_btn)
        
        self.search_results_label = QLabel("0/0")
        self.search_results_label.setMinimumWidth(40)
        search_layout.addWidget(self.search_results_label)
        
        self.search_toggle_btn = QPushButton("🔍")
        self.search_toggle_btn.setFixedSize(25, 25)
        self.search_toggle_btn.setToolTip("Toggle search")
        self.search_toggle_btn.setCheckable(True)
        self.search_toggle_btn.clicked.connect(self.toggle_search)
        
        # Add search animation
        self.search_animation = QPropertyAnimation(self.search_widget, b"maximumHeight")
        self.search_animation.setDuration(200)
        self.search_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        
        # Search state
        self.search_matches = []
        self.current_match_index = -1
        self.is_search_visible = False
        
        main_layout.addWidget(self.search_widget)
        
        # Add transparency controls below header
        controls_layout = QHBoxLayout()
        
        # Add search toggle to controls
        controls_layout.addWidget(self.search_toggle_btn)
        
        # Transparency slider
        controls_layout.addWidget(QLabel("Transparency:"))
        self.transparency_slider = QSlider(Qt.Orientation.Horizontal)
        self.transparency_slider.setRange(0, 100)
        self.transparency_slider.setValue(100)
        self.transparency_slider.valueChanged.connect(self.on_transparency_changed)
        controls_layout.addWidget(self.transparency_slider)
        
        self.transparency_label = QLabel("100%")
        controls_layout.addWidget(self.transparency_label)
        
        # Always on top toggle
        self.always_on_top_btn = QPushButton("📌 Stay On Top")
        self.always_on_top_btn.setCheckable(True)
        self.always_on_top_btn.setChecked(True)
        self.always_on_top_btn.clicked.connect(self.toggle_always_on_top)
        controls_layout.addWidget(self.always_on_top_btn)
        
        # Attach button
        self.attach_btn = QPushButton("🔗 Attach")
        controls_layout.addWidget(self.attach_btn)
        
        main_layout.addLayout(controls_layout)
        
        # Create transcript display - this text stays fully opaque
        self.transcript_display = QTextEdit()
        self.transcript_display.setObjectName("detached_transcript_display")
        self.transcript_display.setReadOnly(True)
        self.transcript_display.setFont(QFont("Courier", 12))
        # Enable HTML formatting for colored text
        self.transcript_display.setAcceptRichText(True)
        main_layout.addWidget(self.transcript_display)
        
        # Add scroll position indicator for detached window
        self.scroll_indicator = QLabel("📌 Scroll paused - scroll to bottom to resume auto-scroll")
        self.scroll_indicator.setObjectName("scroll_indicator_detached")
        self.scroll_indicator.setStyleSheet("""
            QLabel#scroll_indicator_detached {
                background-color: rgba(255, 165, 0, 200);
                color: black;
                padding: 4px 8px;
                border-radius: 3px;
                font-weight: bold;
                font-size: 10px;
            }
        """)
        self.scroll_indicator.setVisible(False)
        main_layout.addWidget(self.scroll_indicator)
        
        # Connect scroll bar to monitor scrolling
        self.transcript_display.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        
        # Initialize drag functionality
        self.drag_position = None
        
        # Initialize with full opacity styling
        self.on_transparency_changed(100)
        
    def mousePressEvent(self, event):
        """Handle mouse press for window dragging"""
        if event.button() == Qt.MouseButton.LeftButton:
            # Check if click was in header area
            header_rect = self.header_widget.geometry()
            if header_rect.contains(event.position().toPoint()):
                self.drag_position = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
        
    def mouseMoveEvent(self, event):
        """Handle mouse move for window dragging"""
        if event.buttons() == Qt.MouseButton.LeftButton and self.drag_position is not None:
            self.move(event.globalPosition().toPoint() - self.drag_position)
            event.accept()
            
    def mouseReleaseEvent(self, event):
        """Handle mouse release to stop dragging"""
        self.drag_position = None
        
    def on_transparency_changed(self, value):
        """Handle transparency slider changes - ONLY affects backgrounds, NOT text"""
        opacity = value / 100.0
        self.transparency_label.setText(f"{value}%")
        
        # Use PURE CSS transparency - NO setWindowOpacity to avoid affecting text
        background_alpha = int(255 * opacity)
        
        # Keep important UI elements visible at low opacity
        slider_alpha = max(200, int(255 * opacity))  # Keep slider highly visible
        button_text_alpha = max(180, int(255 * opacity))  # Keep button text/emojis visible
        controls_alpha = max(50, int(255 * opacity))  # Keep other controls slightly visible
        
        self.setStyleSheet(f"""
            QMainWindow {{
                background-color: rgba(43, 43, 43, {background_alpha});
            }}
            QWidget {{
                background-color: rgba(43, 43, 43, {background_alpha});
                color: rgba(255, 255, 255, {controls_alpha});
            }}
            QWidget#draggable_header {{
                background-color: rgba(35, 35, 35, {background_alpha});
                border: none;
                border-radius: 6px 6px 0px 0px;
            }}
            QWidget#draggable_header:hover {{
                background-color: rgba(45, 45, 45, {min(255, int(background_alpha * 1.1))});
            }}
            QPushButton {{
                background-color: rgba(60, 60, 60, {controls_alpha});
                border: none;
                padding: 6px 12px;
                border-radius: 4px;
                color: rgba(255, 255, 255, {button_text_alpha});
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: rgba(70, 70, 70, {min(255, int(controls_alpha * 1.2))});
            }}
            QPushButton:checked {{
                background-color: rgba(0, 120, 215, {controls_alpha});
            }}
            QSlider::groove:horizontal {{
                background-color: rgba(60, 60, 60, {controls_alpha});
                height: 6px;
                border-radius: 3px;
                border: none;
            }}
            QSlider::handle:horizontal {{
                background-color: rgba(0, 120, 215, {slider_alpha});
                width: 18px;
                height: 18px;
                border-radius: 9px;
                margin-top: -6px;
                margin-bottom: -6px;
                border: none;
            }}
            QTextEdit#detached_transcript_display {{
                background-color: rgba(30, 30, 30, {background_alpha});
                color: rgba(255, 255, 255, 255);
                font-weight: 600;
                padding: 12px;
                border: none;
                border-radius: 4px;
            }}
            /* CRITICAL: Force transcript text to be COMPLETELY immune to transparency */
            QTextEdit#detached_transcript_display {{
                color: rgba(255, 255, 255, 255) !important;
            }}
            /* Allow colored text to show through while keeping default text white */
            QTextEdit#detached_transcript_display span {{
                color: inherit !important;
            }}
            /* Make sure text selection stays visible */
            QTextEdit#detached_transcript_display::selection {{
                background-color: rgba(0, 120, 215, 255);
                color: rgba(255, 255, 255, 255);
            }}
            QLabel {{
                color: rgba(255, 255, 255, {controls_alpha});
            }}
        """)
        
    def toggle_always_on_top(self, checked):
        """Toggle always on top behavior"""
        if checked:
            flags = (Qt.WindowType.Window |
                    Qt.WindowType.FramelessWindowHint | 
                    Qt.WindowType.WindowStaysOnTopHint)
            self.always_on_top_btn.setText("📌 Stay On Top")
        else:
            flags = (Qt.WindowType.Window |
                    Qt.WindowType.FramelessWindowHint)
            self.always_on_top_btn.setText("📌 Normal")
        
        self.setWindowFlags(flags)
        self.show()  # Reshow after changing window flags
        # Reapply current transparency settings after window flag change
        current_value = self.transparency_slider.value()
        self.on_transparency_changed(current_value)
        
    def append_text(self, text):
        """Add text to transcript display"""
        # Always append text on a new line (all text is HTML formatted now)
        self.transcript_display.append(text)
        
        # Smart auto-scroll - only scroll if user is already at bottom
        self._smart_auto_scroll()
    
    def _should_auto_scroll(self):
        """
        Check if we should auto-scroll to bottom based on current scroll position.
        Only auto-scroll if user is already at or near the bottom.
        """
        scrollbar = self.transcript_display.verticalScrollBar()
        # Check if we're within 50 pixels of the bottom (allows for some tolerance)
        max_value = scrollbar.maximum()
        current_value = scrollbar.value()
        return max_value - current_value <= 50
    
    def _smart_auto_scroll(self):
        """
        Intelligently auto-scroll to bottom only if user is already at bottom.
        This prevents disrupting the user when they're reading earlier messages.
        """
        if self._should_auto_scroll():
            cursor = self.transcript_display.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.transcript_display.setTextCursor(cursor)
            # Hide scroll indicator when auto-scrolling
            if hasattr(self, 'scroll_indicator'):
                self.scroll_indicator.setVisible(False)
    
    def _on_scroll_changed(self):
        """Handle scroll position changes to show/hide scroll indicator"""
        if hasattr(self, 'scroll_indicator'):
            # Show indicator when user is not at bottom (auto-scroll is paused)
            at_bottom = self._should_auto_scroll()
            self.scroll_indicator.setVisible(not at_bottom)
        
    def clear_text(self):
        """Clear transcript display"""
        self.transcript_display.clear()
        
    def set_transcript_text(self, text):
        """Set the complete transcript text"""
        self.transcript_display.setHtml(text)
    
    def toggle_search(self):
        """Toggle search bar visibility with smooth animation"""
        if self.is_search_visible:
            # Hide search
            self.search_animation.setStartValue(self.search_widget.maximumHeight())
            self.search_animation.setEndValue(0)
            self.search_animation.finished.connect(lambda: setattr(self.search_widget, 'maximumHeight', 0))
            self.search_toggle_btn.setChecked(False)
            self.is_search_visible = False
            self.clear_search_highlighting()
        else:
            # Show search
            self.search_animation.setStartValue(0)
            self.search_animation.setEndValue(35)  # Height for search bar
            self.search_widget.setMaximumHeight(16777215)  # Remove constraint temporarily
            self.search_toggle_btn.setChecked(True)
            self.is_search_visible = True
            # Focus on search input after animation
            self.search_animation.finished.connect(lambda: self.search_input.setFocus())
            
        self.search_animation.start()
    
    def on_search_changed(self, text):
        """Handle search text changes"""
        if not text:
            self.clear_search_highlighting()
            self.search_results_label.setText("0/0")
            return
            
        self.search_matches = []
        self.current_match_index = -1
        
        # Search in plain text to get accurate positions
        plain_text = self.transcript_display.toPlainText()
        pattern = re.escape(text)
        
        # Find all matches (case insensitive)
        for match in re.finditer(pattern, plain_text, re.IGNORECASE):
            self.search_matches.append((match.start(), match.end()))
        
        # Update UI
        total_matches = len(self.search_matches)
        if total_matches > 0:
            self.current_match_index = 0
            self.search_results_label.setText(f"1/{total_matches}")
            self.highlight_search_matches(text)
            self.scroll_to_current_match()
        else:
            self.search_results_label.setText("0/0")
            self.clear_search_highlighting()
    
    def search_next(self):
        """Navigate to next search match"""
        if not self.search_matches:
            return
            
        self.current_match_index = (self.current_match_index + 1) % len(self.search_matches)
        self.search_results_label.setText(f"{self.current_match_index + 1}/{len(self.search_matches)}")
        self.scroll_to_current_match()
    
    def search_previous(self):
        """Navigate to previous search match"""
        if not self.search_matches:
            return
            
        self.current_match_index = (self.current_match_index - 1) % len(self.search_matches)
        self.search_results_label.setText(f"{self.current_match_index + 1}/{len(self.search_matches)}")
        self.scroll_to_current_match()
    
    def highlight_search_matches(self, search_text):
        """Highlight all search matches in the transcript"""
        if not search_text:
            return
            
        cursor = self.transcript_display.textCursor()
        cursor.setPosition(0)
        
        # Create highlight format
        highlight_format = QTextCharFormat()
        highlight_format.setBackground(QColor(255, 255, 0, 180))  # Yellow highlight
        highlight_format.setForeground(QColor(0, 0, 0))  # Black text
        
        current_match_format = QTextCharFormat()
        current_match_format.setBackground(QColor(255, 165, 0, 200))  # Orange for current
        current_match_format.setForeground(QColor(0, 0, 0))
        
        # Clear previous highlighting
        self.clear_search_highlighting()
        
        # Apply highlighting to all matches
        for i, (start, end) in enumerate(self.search_matches):
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            
            # Use different color for current match
            if i == self.current_match_index:
                cursor.setCharFormat(current_match_format)
            else:
                cursor.setCharFormat(highlight_format)
    
    def clear_search_highlighting(self):
        """Clear all search highlighting"""
        cursor = self.transcript_display.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        
        # Reset format to default
        default_format = QTextCharFormat()
        default_format.setBackground(QColor(0, 0, 0, 0))  # Transparent
        default_format.setForeground(QColor(255, 255, 255))  # White text
        cursor.setCharFormat(default_format)
        
        # Move cursor to beginning
        cursor.setPosition(0)
        self.transcript_display.setTextCursor(cursor)
    
    def scroll_to_current_match(self):
        """Scroll to the current search match with smooth animation"""
        if self.current_match_index < 0 or not self.search_matches:
            return
            
        start, end = self.search_matches[self.current_match_index]
        
        # Move cursor to match
        cursor = self.transcript_display.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.transcript_display.setTextCursor(cursor)
        
        # Ensure the match is visible
        self.transcript_display.ensureCursorVisible()
        
        # Re-apply highlighting after cursor movement
        search_text = self.search_input.text()
        if search_text:
            self.highlight_search_matches(search_text)


from .audio_worker import AudioWorker
from .model_manager import ModelManager
from .export_manager import ExportManager


class MainWindow(QMainWindow):
    """Main application window with transcript display and controls"""

    def __init__(self):
        super().__init__()
        self.audio_worker = None
        # Align with application identifiers set in gui_translator.py
        self.settings = QSettings('StreamWhisperer', 'Stream Whisperer')
        self.transcript_data = []  # Store for export
        self.all_transcript_entries = []  # Store all entries including hidden ones
        self.model_manager = ModelManager()
        self.export_manager = ExportManager(self)

        # Minimal mode state
        self.is_minimal_mode = False
        self.full_geometry = None
        self.full_splitter_sizes = None
        
        # Detachable transcript window
        self.detached_window = DetachableTranscriptWindow()  # No parent for independence
        self.is_transcript_detached = False

        self.setWindowTitle("Stream Whisperer - GUI")
        self.setGeometry(100, 100, 1200, 800)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.init_ui()
        self.setup_model_manager()
        self.setup_export_manager()
        self.setup_shortcuts()
        self.load_settings()
        self.apply_dark_theme()
        # Note: debug log connections are set when worker is created

    def init_ui(self):
        """Initialize the user interface"""
        # Central widget and main layout
        central_widget = QWidget()
        central_widget.setObjectName("central_widget")  # For CSS styling
        self.setCentralWidget(central_widget)

        # Create splitter for resizable panels
        splitter = QSplitter(Qt.Horizontal)
        central_widget.setLayout(QHBoxLayout())
        central_widget.layout().addWidget(splitter)

        # Left panel - main content
        left_panel = self.create_main_panel()
        splitter.addWidget(left_panel)

        # Right panel - configuration
        right_panel = self.create_config_panel()
        splitter.addWidget(right_panel)

        # Set splitter proportions (70% left, 30% right)
        splitter.setSizes([700, 300])

        # Status bar
        self.create_status_bar()

    def create_main_panel(self):
        """Create the main content panel with transcript display and controls"""
        panel = QWidget()
        layout = QVBoxLayout(panel)

        # Stream URL input section
        url_group = QGroupBox("Stream Connection")
        url_layout = QVBoxLayout(url_group)

        # URL input row
        url_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Enter stream URL (e.g., https://twitch.tv/channel or twitch.tv/channel)")
        self.connect_btn = QPushButton("Connect")
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)

        url_row.addWidget(QLabel("URL:"))
        url_row.addWidget(self.url_input)
        url_row.addWidget(self.connect_btn)
        url_row.addWidget(self.stop_btn)
        url_layout.addLayout(url_row)

        # Quick settings row
        quick_row = QHBoxLayout()
        self.model_combo = QComboBox()
        # Models will be populated by ModelManager
        self.model_combo.addItems(['small (Whisper)'])  # Default item

        self.task_combo = QComboBox()
        self.task_combo.addItems(['translate', 'transcribe'])

        quick_row.addWidget(QLabel("Model:"))
        quick_row.addWidget(self.model_combo)
        quick_row.addWidget(QLabel("Task:"))
        quick_row.addWidget(self.task_combo)
        quick_row.addStretch()
        url_layout.addLayout(quick_row)

        layout.addWidget(url_group)

        # Progress bar for loading
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        # Transcript display - dual system (main window + overlay)
        transcript_group = QGroupBox("Live Transcript")
        transcript_layout = QVBoxLayout(transcript_group)
        
        # Search and filter bar
        search_filter_widget = QWidget()
        search_filter_layout = QHBoxLayout(search_filter_widget)
        search_filter_layout.setContentsMargins(0, 0, 0, 0)
        
        # Search controls
        self.main_search_input = QLineEdit()
        self.main_search_input.setPlaceholderText("🔍 Search transcripts...")
        self.main_search_input.textChanged.connect(self.on_main_search_changed)
        search_filter_layout.addWidget(self.main_search_input)
        
        self.main_search_prev_btn = QPushButton("⬆")
        self.main_search_prev_btn.setFixedSize(30, 25)
        self.main_search_prev_btn.setToolTip("Previous match (Shift+F3)")
        self.main_search_prev_btn.clicked.connect(self.main_search_previous)
        search_filter_layout.addWidget(self.main_search_prev_btn)
        
        self.main_search_next_btn = QPushButton("⬇")
        self.main_search_next_btn.setFixedSize(30, 25)
        self.main_search_next_btn.setToolTip("Next match (F3)")
        self.main_search_next_btn.clicked.connect(self.main_search_next)
        search_filter_layout.addWidget(self.main_search_next_btn)
        
        self.main_search_results_label = QLabel("0/0")
        self.main_search_results_label.setMinimumWidth(50)
        search_filter_layout.addWidget(self.main_search_results_label)
        
        # Filter controls
        search_filter_layout.addWidget(QLabel("| Filter:"))
        
        self.time_filter_combo = QComboBox()
        self.time_filter_combo.addItems([
            "All Time", "Last 5min", "Last 10min", "Last 30min", "Last 1hr", "Last 2hr"
        ])
        self.time_filter_combo.setToolTip("Filter by time range")
        self.time_filter_combo.currentTextChanged.connect(self.apply_filters)
        search_filter_layout.addWidget(self.time_filter_combo)
        
        self.language_filter_combo = QComboBox()
        self.language_filter_combo.addItems([
            "All Languages", "English Only", "Non-English Only", "Detected Language"
        ])
        self.language_filter_combo.setToolTip("Filter by language")
        self.language_filter_combo.currentTextChanged.connect(self.apply_filters)
        search_filter_layout.addWidget(self.language_filter_combo)
        
        # Filter toggle
        self.show_filters_btn = QPushButton("🔧")
        self.show_filters_btn.setFixedSize(30, 25)
        self.show_filters_btn.setToolTip("Toggle advanced filters")
        self.show_filters_btn.setCheckable(True)
        self.show_filters_btn.clicked.connect(self.toggle_advanced_filters)
        search_filter_layout.addWidget(self.show_filters_btn)
        
        search_filter_layout.addStretch()
        transcript_layout.addWidget(search_filter_widget)
        
        # Advanced filters (initially hidden)
        self.advanced_filters_widget = QWidget()
        self.advanced_filters_widget.setVisible(False)
        advanced_layout = QHBoxLayout(self.advanced_filters_widget)
        advanced_layout.setContentsMargins(20, 0, 0, 0)
        
        # Confidence filter
        advanced_layout.addWidget(QLabel("Confidence:"))
        self.confidence_filter_combo = QComboBox()
        self.confidence_filter_combo.addItems([
            "All", "High (>90%)", "Medium (>70%)", "Low (>50%)", "Very Low (>30%)"
        ])
        self.confidence_filter_combo.setToolTip("Filter by confidence level")
        self.confidence_filter_combo.currentTextChanged.connect(self.apply_filters)
        advanced_layout.addWidget(self.confidence_filter_combo)
        
        # Contains filter
        advanced_layout.addWidget(QLabel("Contains:"))
        self.contains_filter_input = QLineEdit()
        self.contains_filter_input.setPlaceholderText("Keywords (comma separated)")
        self.contains_filter_input.setMaximumWidth(200)
        self.contains_filter_input.textChanged.connect(self.apply_filters)
        advanced_layout.addWidget(self.contains_filter_input)
        
        # Clear filters button
        self.clear_filters_btn = QPushButton("Clear Filters")
        self.clear_filters_btn.clicked.connect(self.clear_all_filters)
        advanced_layout.addWidget(self.clear_filters_btn)
        
        advanced_layout.addStretch()
        transcript_layout.addWidget(self.advanced_filters_widget)
        
        # Initialize search state for main window
        self.main_search_matches = []
        self.main_current_match_index = -1
        
        # Initialize filtered entries list
        self.filtered_transcript_entries = []

        # Create main window transcript display (used at 100% opacity)
        self.main_transcript_display = QTextEdit()
        self.main_transcript_display.setObjectName("main_transcript_display")
        self.main_transcript_display.setReadOnly(True)
        self.main_transcript_display.setFont(QFont("Courier", 10))
        self.main_transcript_display.setMinimumHeight(300)
        # Enable HTML formatting for colored text
        self.main_transcript_display.setAcceptRichText(True)
        
        transcript_layout.addWidget(self.main_transcript_display)
        
        # For compatibility, use main display as primary transcript display
        self.transcript_display = self.main_transcript_display
        
        # Add scroll position indicator
        self.scroll_indicator = QLabel("📌 Scroll paused - scroll to bottom to resume auto-scroll")
        self.scroll_indicator.setObjectName("scroll_indicator")
        self.scroll_indicator.setStyleSheet("""
            QLabel#scroll_indicator {
                background-color: rgba(255, 165, 0, 200);
                color: black;
                padding: 4px 8px;
                border-radius: 3px;
                font-weight: bold;
                font-size: 10px;
            }
        """)
        self.scroll_indicator.setVisible(False)
        transcript_layout.addWidget(self.scroll_indicator)
        
        # Connect scroll bar to monitor scrolling
        self.transcript_display.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

        # Export and transcript controls
        export_row = QHBoxLayout()
        
        # Export controls
        self.export_btn = QPushButton("📁 Export")
        self.format_combo = QComboBox()
        self.format_combo.addItems(self.export_manager.get_available_formats())
        self.clear_btn = QPushButton("🗑️ Clear")
        
        # Detach/Attach button
        self.detach_btn = QPushButton("🔗 Detach")
        self.detach_btn.setToolTip("Detach transcript to a separate transparent window")
        
        export_row.addWidget(QLabel("Format:"))
        export_row.addWidget(self.format_combo)
        export_row.addWidget(self.export_btn)
        export_row.addWidget(self.clear_btn)
        export_row.addWidget(self.detach_btn)
        export_row.addStretch()
        transcript_layout.addLayout(export_row)

        # Color selection for non-English messages
        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Non-English Color:"))
        self.non_english_color_combo = QComboBox()
        self.non_english_color_combo.addItems([
            "Default", "Green", "Red", "Blue", "Yellow", "Cyan", "Magenta", "Orange", "Purple"
        ])
        self.non_english_color_combo.setCurrentText("Default")  # Default to no coloring
        color_row.addWidget(self.non_english_color_combo)
        color_row.addStretch()
        transcript_layout.addLayout(color_row)

        # Language filtering options
        filter_row = QHBoxLayout()
        
        # Hide native English messages toggle
        self.hide_english_check = QCheckBox("Hide Native English Messages")
        self.hide_english_check.setToolTip("Hide messages that are originally spoken in English. Translated messages will still be shown. Previously hidden messages will reappear when unchecked.")
        filter_row.addWidget(self.hide_english_check)
        
        # Language display mode dropdown
        filter_row.addWidget(QLabel("Display Mode:"))
        self.language_display_combo = QComboBox()
        self.language_display_combo.addItems([
            "Translated Only",      # Show only translated text (default)
            "Both Languages",       # Show both original and translated
            "Original Only"         # Show only original language text
        ])
        self.language_display_combo.setCurrentText("Translated Only")
        self.language_display_combo.setToolTip("Choose how to display translations:\n"
                                             "• Translated Only: Show only English translations\n"
                                             "• Both Languages: Show both original and translated text\n"
                                             "• Original Only: Show only original language text")
        filter_row.addWidget(self.language_display_combo)
        
        filter_row.addStretch()
        transcript_layout.addLayout(filter_row)

        # Window controls
        controls_row = QHBoxLayout()

        # Minimal mode toggle
        self.minimal_mode_btn = QPushButton("📺 Minimal Mode")
        self.minimal_mode_btn.setToolTip("Switch to overlay mode showing only transcript\nKeyboard: Ctrl+M to toggle, Escape to exit minimal mode")
        controls_row.addWidget(self.minimal_mode_btn)

        # Always on top toggle
        self.always_on_top_btn = QPushButton("📌 Stay On Top")
        self.always_on_top_btn.setCheckable(True)
        self.always_on_top_btn.setToolTip("Keep window above all other windows")
        controls_row.addWidget(self.always_on_top_btn)

        controls_row.addStretch()
        transcript_layout.addLayout(controls_row)

        layout.addWidget(transcript_group, 1)  # Give transcript most space

        # Connect signals
        self.connect_btn.clicked.connect(self.start_transcription)
        self.stop_btn.clicked.connect(self.stop_transcription)
        self.export_btn.clicked.connect(self.export_transcript)
        self.clear_btn.clicked.connect(self.clear_transcript)
        self.detach_btn.clicked.connect(self.toggle_detach_transcript)
        
        # Window controls signals
        self.minimal_mode_btn.clicked.connect(self.toggle_minimal_mode)
        self.always_on_top_btn.clicked.connect(self.toggle_always_on_top)
        
        # Connect detachable window signals
        self.detached_window.attach_btn.clicked.connect(self.toggle_detach_transcript)
        
        # Connect language filter signals
        self.hide_english_check.toggled.connect(self.on_language_filter_changed)
        self.language_display_combo.currentTextChanged.connect(self.on_language_filter_changed)

        return panel
    
    def _should_auto_scroll(self, text_edit):
        """
        Check if we should auto-scroll to bottom based on current scroll position.
        Only auto-scroll if user is already at or near the bottom.
        """
        scrollbar = text_edit.verticalScrollBar()
        # Check if we're within 50 pixels of the bottom (allows for some tolerance)
        # This prevents auto-scroll when user has manually scrolled up to read earlier messages
        max_value = scrollbar.maximum()
        current_value = scrollbar.value()
        return max_value - current_value <= 50
    
    def _smart_auto_scroll(self, text_edit):
        """
        Intelligently auto-scroll to bottom only if user is already at bottom.
        This prevents disrupting the user when they're reading earlier messages.
        """
        if self._should_auto_scroll(text_edit):
            cursor = text_edit.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            text_edit.setTextCursor(cursor)
            # Hide scroll indicator when auto-scrolling
            if hasattr(self, 'scroll_indicator'):
                self.scroll_indicator.setVisible(False)
    
    def _on_scroll_changed(self):
        """Handle scroll position changes to show/hide scroll indicator"""
        if hasattr(self, 'scroll_indicator'):
            # Show indicator when user is not at bottom (auto-scroll is paused)
            at_bottom = self._should_auto_scroll(self.transcript_display)
            self.scroll_indicator.setVisible(not at_bottom)

    def create_config_panel(self):
        """Create the configuration panel"""
        panel = QWidget()
        layout = QVBoxLayout(panel)

        # Create tab widget for different configuration sections
        self.config_tabs = QTabWidget()

        # Create tabs
        basic_tab = self.create_basic_settings_tab()
        auto_save_tab = self.create_auto_save_tab()
        advanced_tab = self.create_advanced_tab()

        # Add tabs to widget
        self.config_tabs.addTab(basic_tab, "Basic Settings")
        self.config_tabs.addTab(auto_save_tab, "Auto-Save")
        self.config_tabs.addTab(advanced_tab, "Advanced")

        layout.addWidget(self.config_tabs)

        # Status display
        status_group = QGroupBox("Status")
        status_layout = QVBoxLayout(status_group)

        self.status_label = QLabel("Ready")
        self.status_label.setWordWrap(True)
        status_layout.addWidget(self.status_label)

        layout.addWidget(status_group)

        return panel

    def create_basic_settings_tab(self):
        """Create the basic settings tab"""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # Basic settings group
        basic_group = QGroupBox("Basic Settings")
        basic_layout = QVBoxLayout(basic_group)

        # Language selection
        lang_row = QHBoxLayout()
        self.language_combo = QComboBox()
        self.language_combo.addItems(['auto', 'en', 'es', 'fr', 'de', 'it', 'pt', 'ru', 'ja', 'ko'])
        lang_row.addWidget(QLabel("Language:"))
        lang_row.addWidget(self.language_combo)
        basic_layout.addLayout(lang_row)

        # Interval setting
        interval_row = QHBoxLayout()
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 30)
        self.interval_spin.setValue(5)
        self.interval_spin.setSuffix("s")
        interval_row.addWidget(QLabel("Interval:"))
        interval_row.addWidget(self.interval_spin)
        basic_layout.addLayout(interval_row)

        # Quality setting
        quality_row = QHBoxLayout()
        self.quality_combo = QComboBox()
        self.quality_combo.addItems(['audio_only', 'best', 'worst', 'audio_mp4a', 'audio_opus'])
        quality_row.addWidget(QLabel("Quality:"))
        quality_row.addWidget(self.quality_combo)
        basic_layout.addLayout(quality_row)

        layout.addWidget(basic_group)

        # Advanced settings
        advanced_group = QGroupBox("Advanced Settings")
        advanced_layout = QVBoxLayout(advanced_group)

        # Beam size
        beam_row = QHBoxLayout()
        self.beam_spin = QSpinBox()
        self.beam_spin.setRange(0, 10)
        self.beam_spin.setValue(5)
        beam_row.addWidget(QLabel("Beam Size:"))
        beam_row.addWidget(self.beam_spin)
        advanced_layout.addLayout(beam_row)

        # Best of
        best_row = QHBoxLayout()
        self.best_spin = QSpinBox()
        self.best_spin.setRange(1, 10)
        self.best_spin.setValue(5)
        best_row.addWidget(QLabel("Best Of:"))
        best_row.addWidget(self.best_spin)
        advanced_layout.addLayout(best_row)

        # Checkboxes
        self.vad_check = QCheckBox("Enable VAD")
        self.vad_check.setChecked(True)
        advanced_layout.addWidget(self.vad_check)

        self.direct_url_check = QCheckBox("Direct URL")
        advanced_layout.addWidget(self.direct_url_check)

        self.dual_processing_check = QCheckBox("Enable Dual Processing")
        self.dual_processing_check.setChecked(True)
        self.dual_processing_check.setToolTip("When translating, also transcribe the original language to show both texts.\n"
                                            "Provides better support for 'Both Languages' and 'Original Only' display modes.\n"
                                            "Slightly slower but gives access to both original and translated text.")
        advanced_layout.addWidget(self.dual_processing_check)

        # Device selection for GPU acceleration
        device_layout = QHBoxLayout()
        device_label = QLabel("Device:")
        self.device_combo = QComboBox()
        
        # Detect available devices
        try:
            import torch
            import sys
            
            # Check for whisper.cpp with Metal acceleration (macOS only)
            whisper_cpp_available = False
            if sys.platform == 'darwin':
                try:
                    # Try pywhispercpp first (more reliable)
                    from pywhispercpp.model import Model
                    whisper_cpp_available = True
                except ImportError:
                    # Fallback to whispercpp
                    try:
                        import importlib.util
                        if importlib.util.find_spec('whispercpp') is not None:
                            import whispercpp
                            if hasattr(whispercpp, 'Whisper') and hasattr(whispercpp.Whisper, 'from_pretrained'):
                                whisper_cpp_available = True
                    except (ImportError, Exception):
                        pass
            
            if torch.cuda.is_available():
                self.device_combo.addItems(["auto", "cuda", "cpu"])
                self.device_combo.setCurrentText("auto")
                device_label.setToolTip(f"CUDA GPU detected: {torch.cuda.get_device_name(0)} - 'auto' will use GPU when available")
            elif hasattr(torch.backends, 'mps') and torch.backends.mps.is_available():
                # Always show metal option on macOS, regardless of whisper.cpp availability
                if sys.platform == 'darwin':
                    self.device_combo.addItems(["auto", "mps", "metal", "cpu"])
                    if whisper_cpp_available:
                        device_label.setToolTip("Apple MPS + whisper.cpp Metal available - 'auto' uses MPS, 'metal' forces whisper.cpp Metal acceleration")
                    else:
                        device_label.setToolTip("Apple MPS available + Metal option (will install whisper.cpp if selected) - 'auto' uses MPS, 'metal' attempts whisper.cpp Metal")
                else:
                    self.device_combo.addItems(["auto", "mps", "cpu"])
                    device_label.setToolTip("Apple MPS detected - 'auto' will use MPS acceleration when available")
                    self.device_combo.addItems(["auto", "mps", "cpu"])
                    device_label.setToolTip("Apple Metal Performance Shaders (MPS) detected - 'auto' will use MPS when available")
                self.device_combo.setCurrentText("auto")
            elif whisper_cpp_available:
                self.device_combo.addItems(["auto", "metal", "cpu"])
                self.device_combo.setCurrentText("auto")
                device_label.setToolTip("whisper.cpp with Metal acceleration available - 'auto' will use Metal when possible")
            else:
                self.device_combo.addItems(["cpu"])
                self.device_combo.setCurrentText("cpu")
                device_label.setToolTip("No GPU acceleration detected - using CPU only")
        except ImportError:
            self.device_combo.addItems(["cpu"])
            self.device_combo.setCurrentText("cpu")
            device_label.setToolTip("PyTorch not detected - using CPU only")
        except Exception as e:
            self.device_combo.addItems(["cpu"])
            self.device_combo.setCurrentText("cpu")
            device_label.setToolTip(f"Device detection error: {e}")

        # Experimental note for Windows users selecting CUDA with Faster mode
        try:
            import sys as _sys
            if _sys.platform.startswith('win'):
                self.device_combo.setToolTip("CUDA with Faster-Whisper is experimental on Windows and may require a local CUDA Toolkit + cuDNN installation.")
        except Exception:
            pass
        
        device_layout.addWidget(device_label)
        device_layout.addWidget(self.device_combo)
        advanced_layout.addLayout(device_layout)

        layout.addWidget(advanced_group)

        # Auto-reconnection settings
        reconnect_group = QGroupBox("Auto-Reconnection")
        reconnect_layout = QVBoxLayout(reconnect_group)

        # Enable auto-reconnection
        self.auto_reconnect_check = QCheckBox("Enable Auto-Reconnection")
        self.auto_reconnect_check.setChecked(True)
        self.auto_reconnect_check.setToolTip("Automatically attempt to reconnect when stream connection is lost")
        reconnect_layout.addWidget(self.auto_reconnect_check)

        # Max attempts
        attempts_row = QHBoxLayout()
        self.max_attempts_spin = QSpinBox()
        self.max_attempts_spin.setRange(1, 20)
        self.max_attempts_spin.setValue(5)
        attempts_row.addWidget(QLabel("Max Attempts:"))
        attempts_row.addWidget(self.max_attempts_spin)
        attempts_row.addStretch()
        reconnect_layout.addLayout(attempts_row)

        # Delay between attempts
        delay_row = QHBoxLayout()
        self.reconnect_delay_spin = QSpinBox()
        self.reconnect_delay_spin.setRange(5, 300)
        self.reconnect_delay_spin.setValue(10)
        self.reconnect_delay_spin.setSuffix("s")
        delay_row.addWidget(QLabel("Retry Delay:"))
        delay_row.addWidget(self.reconnect_delay_spin)
        delay_row.addStretch()
        reconnect_layout.addLayout(delay_row)

        # Exponential backoff
        self.exponential_backoff_check = QCheckBox("Exponential Backoff")
        self.exponential_backoff_check.setChecked(True)
        self.exponential_backoff_check.setToolTip("Increase delay between attempts (recommended for stability)")
        reconnect_layout.addWidget(self.exponential_backoff_check)

        # Force reconnect button
        self.force_reconnect_btn = QPushButton("🔄 Force Reconnect")
        self.force_reconnect_btn.setEnabled(False)
        self.force_reconnect_btn.setToolTip("Force an immediate reconnection attempt")
        self.force_reconnect_btn.clicked.connect(self.force_reconnect)
        reconnect_layout.addWidget(self.force_reconnect_btn)

        # Connect settings change signals
        self.auto_reconnect_check.toggled.connect(self.on_reconnect_settings_changed)
        self.max_attempts_spin.valueChanged.connect(self.on_reconnect_settings_changed)
        self.reconnect_delay_spin.valueChanged.connect(self.on_reconnect_settings_changed)
        self.exponential_backoff_check.toggled.connect(self.on_reconnect_settings_changed)

        layout.addWidget(reconnect_group)
        layout.addStretch()  # Push everything to top

        return tab

    def create_auto_save_tab(self):
        """Create the auto-save settings tab"""
        tab = QWidget()
        layout = QVBoxLayout(tab)
        
        # Transcript auto-save group
        transcript_group = QGroupBox("Transcript Auto-Save")
        transcript_layout = QVBoxLayout(transcript_group)
        
        # Enable transcript saving
        self.save_transcripts_check = QCheckBox("Enable automatic transcript saving")
        self.save_transcripts_check.setToolTip("Save transcripts to files automatically during each session")
        transcript_layout.addWidget(self.save_transcripts_check)
        
        # Transcript folder selection
        folder_row = QHBoxLayout()
        folder_row.addWidget(QLabel("Save to:"))
        self.transcript_folder_input = QLineEdit()
        self.transcript_folder_input.setText("./transcripts")
        self.transcript_folder_input.setPlaceholderText("Enter folder path for transcript files")
        folder_row.addWidget(self.transcript_folder_input)
        
        self.transcript_folder_btn = QPushButton("📁 Browse")
        self.transcript_folder_btn.clicked.connect(self.browse_transcript_folder)
        folder_row.addWidget(self.transcript_folder_btn)
        transcript_layout.addLayout(folder_row)
        
        # Transcript format selection
        format_row = QHBoxLayout()
        format_row.addWidget(QLabel("Format:"))
        self.transcript_format_combo = QComboBox()
        self.transcript_format_combo.addItems(['txt', 'srt', 'json', 'csv'])
        self.transcript_format_combo.setCurrentText('txt')
        self.transcript_format_combo.setToolTip("Choose the format for saved transcript files")
        format_row.addWidget(self.transcript_format_combo)
        format_row.addStretch()
        transcript_layout.addLayout(format_row)
        
        layout.addWidget(transcript_group)
        
        # Log file auto-save group  
        log_group = QGroupBox("Log File Management")
        log_layout = QVBoxLayout(log_group)
        
        # Enable log saving
        self.save_logs_check = QCheckBox("Enable automatic log file saving")
        self.save_logs_check.setToolTip("Save application logs to files (new file created on each app launch)")
        log_layout.addWidget(self.save_logs_check)
        
        # Log folder selection
        log_folder_row = QHBoxLayout()
        log_folder_row.addWidget(QLabel("Save to:"))
        self.log_folder_input = QLineEdit()
        self.log_folder_input.setText("./logs")
        self.log_folder_input.setPlaceholderText("Enter folder path for log files")
        log_folder_row.addWidget(self.log_folder_input)
        
        self.log_folder_btn = QPushButton("📁 Browse")
        self.log_folder_btn.clicked.connect(self.browse_log_folder)
        log_folder_row.addWidget(self.log_folder_btn)
        log_layout.addLayout(log_folder_row)
        
        # Log level selection
        log_level_row = QHBoxLayout()
        log_level_row.addWidget(QLabel("Log Level:"))
        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(['DEBUG', 'INFO', 'WARNING', 'ERROR'])
        self.log_level_combo.setCurrentText('INFO')
        self.log_level_combo.setToolTip("Choose the minimum level of messages to log")
        log_level_row.addWidget(self.log_level_combo)
        log_level_row.addStretch()
        log_layout.addLayout(log_level_row)
        
        layout.addWidget(log_group)
        
        # Connect signals
        self.save_transcripts_check.toggled.connect(self.on_auto_save_settings_changed)
        self.transcript_folder_input.textChanged.connect(self.on_auto_save_settings_changed)
        self.transcript_format_combo.currentTextChanged.connect(self.on_auto_save_settings_changed)
        self.save_logs_check.toggled.connect(self.on_auto_save_settings_changed)
        self.log_folder_input.textChanged.connect(self.on_auto_save_settings_changed)
        self.log_level_combo.currentTextChanged.connect(self.on_auto_save_settings_changed)
        
        layout.addStretch()  # Push everything to top
        return tab

    def create_advanced_tab(self):
        """Create the advanced settings tab including Proxy, Twitch token, and Debug Log"""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # Proxy configuration group
        proxy_group = QGroupBox("Proxy Configuration")
        proxy_layout = QGridLayout(proxy_group)

        # Enable proxy checkbox
        self.proxy_enabled_check = QCheckBox("Enable Proxy")
        proxy_layout.addWidget(self.proxy_enabled_check, 0, 0, 1, 2)

        # Proxy type
        proxy_layout.addWidget(QLabel("Type:"), 1, 0)
        self.proxy_type_combo = QComboBox()
        self.proxy_type_combo.addItems(['None', 'HTTP', 'HTTPS', 'SOCKS4', 'SOCKS5'])
        proxy_layout.addWidget(self.proxy_type_combo, 1, 1)

        # Proxy host
        proxy_layout.addWidget(QLabel("Host:"), 2, 0)
        self.proxy_host_input = QLineEdit()
        self.proxy_host_input.setPlaceholderText("e.g., 127.0.0.1 or proxy.example.com")
        proxy_layout.addWidget(self.proxy_host_input, 2, 1)

        # Proxy port
        proxy_layout.addWidget(QLabel("Port:"), 3, 0)
        self.proxy_port_spin = QSpinBox()
        self.proxy_port_spin.setRange(1, 65535)
        self.proxy_port_spin.setValue(8080)
        proxy_layout.addWidget(self.proxy_port_spin, 3, 1)

        # Authentication section
        auth_group = QGroupBox("Authentication (Optional)")
        auth_layout = QGridLayout(auth_group)

        # Username
        auth_layout.addWidget(QLabel("Username:"), 0, 0)
        self.proxy_username_input = QLineEdit()
        auth_layout.addWidget(self.proxy_username_input, 0, 1)

        # Password
        auth_layout.addWidget(QLabel("Password:"), 1, 0)
        self.proxy_password_input = QLineEdit()
        self.proxy_password_input.setEchoMode(QLineEdit.EchoMode.Password)
        auth_layout.addWidget(self.proxy_password_input, 1, 1)

        # Test connection button
        self.proxy_test_btn = QPushButton("Test Connection")

        # Proxy status label
        self.proxy_status_label = QLabel("Proxy: Not configured")
        self.proxy_status_label.setWordWrap(True)

        # Twitch Token group
        twitch_group = QGroupBox("Twitch Authentication")
        twitch_layout = QGridLayout(twitch_group)
        twitch_layout.addWidget(QLabel("Auth Token:"), 0, 0)
        self.twitch_token_input = QLineEdit()
        self.twitch_token_input.setPlaceholderText("Paste your Twitch auth-token value here (optional)")
        self.twitch_token_input.setEchoMode(QLineEdit.EchoMode.Password)
        twitch_layout.addWidget(self.twitch_token_input, 0, 1)
        # Inline status indicator
        self.twitch_token_status = QLabel("Status: Not used")
        twitch_layout.addWidget(self.twitch_token_status, 0, 2)
        twitch_help = QLabel("Used to request ad-free HLS when your account is entitled (Turbo/sub). Stored locally.")
        twitch_help.setWordWrap(True)
        twitch_layout.addWidget(twitch_help, 1, 0, 1, 2)

        # Debug Log group (not transcript)
        log_group = QGroupBox("Debug Log")
        log_layout = QVBoxLayout(log_group)
        self.debug_log_view = QTextEdit()
        self.debug_log_view.setReadOnly(True)
        self.debug_log_view.setMinimumHeight(120)
        log_layout.addWidget(self.debug_log_view)

        # Performance Metrics group
        perf_group = QGroupBox("Performance Metrics")
        perf_layout = QGridLayout(perf_group)
        
        # Current delay
        perf_layout.addWidget(QLabel("Current Delay:"), 0, 0)
        self.current_delay_label = QLabel("0.00s")
        perf_layout.addWidget(self.current_delay_label, 0, 1)
        
        # Delay score
        perf_layout.addWidget(QLabel("Delay Score:"), 0, 2)
        self.delay_score_bar = QProgressBar()
        self.delay_score_bar.setRange(0, 100)
        self.delay_score_bar.setValue(100)
        self.delay_score_bar.setFixedWidth(100)
        self.delay_score_bar.setStyleSheet(
            "QProgressBar::chunk { background-color: #4CAF50; }"
            "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
        )
        perf_layout.addWidget(self.delay_score_bar, 0, 3)
        
        # Average processing time
        perf_layout.addWidget(QLabel("Processing Time:"), 1, 0)
        self.processing_time_label = QLabel("0.00s")
        perf_layout.addWidget(self.processing_time_label, 1, 1)
        
        # Processing time score
        perf_layout.addWidget(QLabel("Processing Score:"), 1, 2)
        self.processing_score_bar = QProgressBar()
        self.processing_score_bar.setRange(0, 100)
        self.processing_score_bar.setValue(100)
        self.processing_score_bar.setFixedWidth(100)
        self.processing_score_bar.setStyleSheet(
            "QProgressBar::chunk { background-color: #4CAF50; }"
            "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
        )
        perf_layout.addWidget(self.processing_score_bar, 1, 3)
        
        # Overall performance
        perf_layout.addWidget(QLabel("Overall Performance:"), 2, 0)
        self.performance_score_label = QLabel("100%")
        perf_layout.addWidget(self.performance_score_label, 2, 1)
        
        # Queue size
        perf_layout.addWidget(QLabel("Queue Size:"), 3, 0)
        self.queue_size_label = QLabel("0")
        perf_layout.addWidget(self.queue_size_label, 3, 1)
        
        # Processing rate
        perf_layout.addWidget(QLabel("Processing Rate:"), 4, 0)
        self.processing_rate_label = QLabel("0.00 chunks/sec")
        perf_layout.addWidget(self.processing_rate_label, 4, 1)

        # Add widgets to layout
        layout.addWidget(proxy_group)
        layout.addWidget(auth_group)
        layout.addWidget(self.proxy_test_btn)
        layout.addWidget(self.proxy_status_label)
        layout.addWidget(twitch_group)
        layout.addWidget(log_group)
        layout.addWidget(perf_group)
        layout.addStretch()

        # Connect signals
        self.proxy_enabled_check.toggled.connect(self.on_proxy_enabled_changed)
        self.proxy_type_combo.currentTextChanged.connect(self.on_proxy_type_changed)
        self.proxy_host_input.textChanged.connect(self.update_proxy_status)
        self.proxy_port_spin.valueChanged.connect(self.update_proxy_status)
        self.proxy_test_btn.clicked.connect(self.test_proxy_connection)

        # Hook worker debug signal later when worker is created

        # Initialize proxy controls state
        self.on_proxy_enabled_changed(False)

        return tab

    def create_status_bar(self):
        """Create status bar"""
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        
        # Add performance metrics labels to status bar
        self.status_device_label = QLabel("Device: —")
        self.status_delay_label = QLabel("Delay: 0ms")
        self.status_processing_time_label = QLabel("Processing: 0ms")
        self.status_queue_size_label = QLabel("Queue: 0")
        self.status_processing_rate_label = QLabel("Rate: 0.00/sec")
        
        # Set fixed widths for consistent sizing (increased widths to accommodate larger values)
        self.status_device_label.setFixedWidth(120)
        self.status_delay_label.setFixedWidth(100)
        self.status_processing_time_label.setFixedWidth(120)
        self.status_queue_size_label.setFixedWidth(80)
        self.status_processing_rate_label.setFixedWidth(100)
        
        # Add metrics labels to status bar
        self.status_bar.addPermanentWidget(self.status_device_label)
        self.status_bar.addPermanentWidget(self.status_delay_label)
        self.status_bar.addPermanentWidget(self.status_processing_time_label)
        self.status_bar.addPermanentWidget(self.status_queue_size_label)
        self.status_bar.addPermanentWidget(self.status_processing_rate_label)
        
        # Add performance bar to status bar
        self.performance_bar = QProgressBar()
        self.performance_bar.setVisible(True)
        self.performance_bar.setRange(0, 100)
        self.performance_bar.setValue(100)
        self.performance_bar.setFixedWidth(100)
        self.performance_bar.setStyleSheet(
            "QProgressBar::chunk { background-color: #4CAF50; }"
            "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
        )
        self.performance_bar.setToolTip("Performance indicator: 100 = real-time, lower = falling behind")
        
        # Add performance bar to status bar
        self.status_bar.addPermanentWidget(QLabel("Performance:"))
        self.status_bar.addPermanentWidget(self.performance_bar)
        
        self.status_bar.showMessage("Ready")

    def setup_model_manager(self):
        """Setup model manager and populate model list"""
        # Connect model manager signals
        self.model_manager.models_detected.connect(self.on_models_detected)
        self.model_manager.model_loading_progress.connect(self.on_progress)
        self.model_manager.model_error.connect(self.on_model_error)

        # Detect available models
        self.model_manager.detect_available_models()

    def on_models_detected(self, models_dict):
        """Handle detected models from ModelManager"""
        available_models = self.model_manager.get_available_model_list()

        if available_models:
            self.model_combo.clear()
            self.model_combo.addItems(available_models)

            # Set default to small if available
            for i, model in enumerate(available_models):
                if 'small' in model.lower():
                    self.model_combo.setCurrentIndex(i)
                    break
        else:
            # Fallback if no models detected
            self.model_combo.clear()
            self.model_combo.addItems(['small (Whisper)', 'medium (Whisper)', 'large (Whisper)'])

    def on_model_error(self, error_msg):
        """Handle model loading errors"""
        QMessageBox.warning(self, "Model Error", f"Model loading failed: {error_msg}")

    def setup_export_manager(self):
        """Setup export manager and connect signals"""
        # Connect export manager signals
        self.export_manager.export_completed.connect(self.on_export_completed)
        self.export_manager.export_error.connect(self.on_export_error)
        self.export_manager.export_progress.connect(self.on_progress)

    def setup_shortcuts(self):
        """Setup keyboard shortcuts"""
        # Close application shortcut (especially useful in frameless mode)
        close_shortcut = QShortcut(QKeySequence("Ctrl+Q"), self)
        close_shortcut.activated.connect(self.close)

        # Escape to exit minimal mode
        escape_shortcut = QShortcut(QKeySequence("Escape"), self)
        escape_shortcut.activated.connect(self.on_escape_pressed)

        # Toggle minimal mode shortcut
        minimal_shortcut = QShortcut(QKeySequence("Ctrl+M"), self)
        minimal_shortcut.activated.connect(self.toggle_minimal_mode)
        
        # Search shortcuts
        search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        search_shortcut.activated.connect(self.focus_search)
        
        search_next_shortcut = QShortcut(QKeySequence("F3"), self)
        search_next_shortcut.activated.connect(self.main_search_next)
        
        search_prev_shortcut = QShortcut(QKeySequence("Shift+F3"), self)
        search_prev_shortcut.activated.connect(self.main_search_previous)
        
        # Clear filters shortcut
        clear_filters_shortcut = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        clear_filters_shortcut.activated.connect(self.clear_all_filters)

    def on_escape_pressed(self):
        """Handle escape key press"""
        if self.is_minimal_mode:
            self.exit_minimal_mode()
        # In full mode, escape does nothing to avoid accidental closes

    def export_transcript(self):
        """Export current transcript data"""
        if not self.transcript_data:
            QMessageBox.information(self, "Export", "No transcript data to export")
            return

        # Get selected format
        format_selection = self.format_combo.currentText()
        format_type = self.export_manager.parse_format_selection(format_selection)

        # Start export
        success = self.export_manager.export_transcript(
            self.transcript_data,
            format_type
        )

        if success:
            self.status_bar.showMessage("Exporting...")

    def on_export_completed(self, file_path):
        """Handle successful export"""
        self.status_bar.showMessage(f"Export completed: {file_path}")
        QMessageBox.information(self, "Export Complete", f"Transcript exported to:\n{file_path}")

    def on_export_error(self, error_msg):
        """Handle export errors"""
        self.status_bar.showMessage(f"Export failed: {error_msg}")
        QMessageBox.critical(self, "Export Error", f"Export failed: {error_msg}")

    def get_config(self):
        """Get current configuration from UI"""
        # Parse model selection
        model_text = self.model_combo.currentText()
        model_name, model_type = self.model_manager.parse_model_selection(model_text)
        
        # Get device selection for Metal handling
        selected_device = self.device_combo.currentText() if hasattr(self, 'device_combo') else 'auto'

        # Get model-specific config (pass device for Metal handling)
        model_config = self.model_manager.get_model_config(model_name, model_type, selected_device)

        config = {
            'url': self.url_input.text().strip(),
            'model': model_name,
            'task': self.task_combo.currentText(),
            'language': None if self.language_combo.currentText() == 'auto' else self.language_combo.currentText(),
            'interval': self.interval_spin.value(),
            'preferred_quality': self.quality_combo.currentText(),
            'beam_size': None if self.beam_spin.value() == 0 else self.beam_spin.value(),
            'best_of': self.best_spin.value(),
            'use_vad': self.vad_check.isChecked(),
            'direct_url': self.direct_url_check.isChecked(),
            'enable_dual_processing': self.dual_processing_check.isChecked(),
            'device': self.device_combo.currentText() if hasattr(self, 'device_combo') else 'auto',
            'history_buffer_size': 0,  # Start with 0 for simplicity
        }

        # Add proxy configuration
        proxy_type = self.proxy_type_combo.currentText() if hasattr(self, 'proxy_type_combo') else 'None'
        proxy_enabled = (hasattr(self, 'proxy_enabled_check') and
                        self.proxy_enabled_check.isChecked() and
                        proxy_type != 'None' and
                        self.proxy_host_input.text().strip())

        if proxy_enabled:
            proxy_config = {
                'proxy_enabled': True,
                'proxy_type': proxy_type.lower(),
                'proxy_host': self.proxy_host_input.text().strip(),
                'proxy_port': self.proxy_port_spin.value(),
                'proxy_username': self.proxy_username_input.text().strip() or None,
                'proxy_password': self.proxy_password_input.text().strip() or None,
            }
            config.update(proxy_config)
        else:
            config['proxy_enabled'] = False

        # Add auto-reconnection configuration
        if hasattr(self, 'auto_reconnect_check'):
            reconnect_config = {
                'auto_reconnect_enabled': self.auto_reconnect_check.isChecked(),
                'max_reconnect_attempts': self.max_attempts_spin.value(),
                'reconnect_delay': self.reconnect_delay_spin.value(),
                'exponential_backoff': self.exponential_backoff_check.isChecked(),
            }
            config.update(reconnect_config)
        else:
            # Default values if UI not yet initialized
            config.update({
                'auto_reconnect_enabled': True,
                'max_reconnect_attempts': 5,
                'reconnect_delay': 10,
                'exponential_backoff': True,
            })

        # Add model-specific configuration
        if model_config:
            config.update(model_config)

        # Add auto-save configuration
        if hasattr(self, 'save_transcripts_check'):
            auto_save_config = {
                'save_transcripts': self.save_transcripts_check.isChecked(),
                'transcript_folder': self.transcript_folder_input.text().strip() or './transcripts',
                'transcript_format': self.transcript_format_combo.currentText(),
                'save_logs': self.save_logs_check.isChecked(),
                'log_folder': self.log_folder_input.text().strip() or './logs',
                'log_level': self.log_level_combo.currentText(),
            }
            config.update(auto_save_config)
        else:
            # Default values if UI not yet initialized
            config.update({
                'save_transcripts': False,
                'transcript_folder': './transcripts',
                'transcript_format': 'txt',
                'save_logs': False,
                'log_folder': './logs',
                'log_level': 'INFO',
            })

        # Add Twitch auth token (optional, stored locally)
        if hasattr(self, 'twitch_token_input'):
            token_val = self.twitch_token_input.text().strip()
            if token_val:
                config['twitch_auth_token'] = token_val

        return config

    def start_transcription(self):
        """Start transcription process"""
        try:
            config = self.get_config()

            if not config['url']:
                QMessageBox.warning(self, "Error", "Please enter a stream URL")
                return

            # Disable controls
            self.connect_btn.setEnabled(False)
            self.stop_btn.setEnabled(True)
            self.progress_bar.setVisible(True)
            self.progress_bar.setValue(0)

            # Create and start worker
            self.audio_worker = AudioWorker(config)
            self.connect_worker_signals()
            self.audio_worker.start()

        except Exception as e:
            self.on_error(f"Failed to start transcription: {str(e)}")
            self.stop_transcription()

    def stop_transcription(self):
        """Stop transcription process"""
        if self.audio_worker:
            self.audio_worker.stop_processing()
            self.audio_worker.wait()

        # Reset UI
        self.connect_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.progress_bar.setVisible(False)
        self.status_label.setText("Stopped")
        self.status_bar.showMessage("Stopped")
        
        # Disable force reconnect button
        if hasattr(self, 'force_reconnect_btn'):
            self.force_reconnect_btn.setEnabled(False)

    def connect_worker_signals(self):
        """Connect audio worker signals to UI slots"""
        if self.audio_worker:
            self.audio_worker.transcript_ready.connect(self.on_transcript_ready)
            self.audio_worker.stream_status_changed.connect(self.on_status_changed)
            self.audio_worker.error_occurred.connect(self.on_error)
            self.audio_worker.model_loading_progress.connect(self.on_progress)
            self.audio_worker.performance_metrics.connect(self.on_performance_metrics)
            self.audio_worker.device_changed.connect(self.on_device_changed)
            
            # Connect auto-reconnection signals
            self.audio_worker.connection_lost.connect(self.on_connection_lost)
            self.audio_worker.reconnection_attempt.connect(self.on_reconnection_attempt)
            self.audio_worker.reconnection_success.connect(self.on_reconnection_success)
            self.audio_worker.reconnection_failed.connect(self.on_reconnection_failed)
            # Connect debug log if Advanced tab is present
            if hasattr(self, 'debug_log_view'):
                self.audio_worker.debug_log.connect(self.on_debug_log)
            # Twitch token status updates
            if hasattr(self, 'twitch_token_status'):
                self.audio_worker.twitch_status_changed.connect(self.on_twitch_status_changed)

    def on_transcript_ready(self, text, timestamp, language, original_text="", translated_text=""):
        """Handle new transcript text"""
        print(f"🔍 DEBUG: GUI on_transcript_ready - language: '{language}', text: '{text[:50]}...', task_mode: '{self.task_combo.currentText()}'")
        
        if text.strip():  # Only add non-empty transcripts
            # Create transcript entry with current task mode
            task_mode = self.task_combo.currentText()
            entry = {
                'timestamp': timestamp,
                'language': language,
                'original_text': text,
                'translated_text': translated_text if translated_text else None,
                'original_non_english_text': original_text if original_text else None,
                'task_mode': task_mode  # Store the mode when this entry was created
            }
            
            # Determine if this is a translation or original text
            # If task is 'translate', this text is a translation to English
            if task_mode == 'translate':
                entry['translated_text'] = text
                # If we have original_text from dual processing, use it
                if original_text:
                    entry['original_non_english_text'] = original_text
                
            # Store all entries (including those that might be filtered out)
            self.all_transcript_entries.append(entry)
            # Add timestamp object for time filtering
            entry['timestamp_obj'] = datetime.datetime.now()
            
            # Update filtered entries if no active filters, or reapply all filters
            if self._has_active_filters():
                self.apply_filters()
            else:
                self.filtered_transcript_entries = self.all_transcript_entries.copy()
            
            # Check if this entry should be displayed based on current filters  
            if self._should_display_entry(entry):
                display_text = self._format_display_text(entry)
                
                # Add to appropriate display based on detached state
                if self.is_transcript_detached:
                    colored_text = self.get_colored_text(display_text, language)
                    self.detached_window.append_text(colored_text)
                else:
                    colored_text = self.get_colored_text(display_text, language)
                    self.transcript_display.append(colored_text)

            # Store for export (always store, regardless of display filters)
            self.transcript_data.append({
                'timestamp': timestamp,
                'language': language,
                'text': text
            })

            # Smart auto-scroll to bottom (for main window when not detached)
            if not self.is_transcript_detached:
                self._smart_auto_scroll(self.transcript_display)

    def get_colored_text(self, text, language):
        """Apply color formatting to text based on language"""
        print(f"🔍 DEBUG: get_colored_text - language: '{language}', color_setting: '{self.non_english_color_combo.currentText()}'")
        
        # Check if user wants default coloring (no special coloring)
        color_name = self.non_english_color_combo.currentText()
        if color_name == "Default":
            print(f"🔍 DEBUG: Using default coloring (white) for all text")
            # Even for default, wrap in span to maintain consistent formatting
            return f'<span style="color: white;">{text}</span>'

        # If no language detected or English, return white text
        if not language or language.lower() == 'en':
            print(f"🔍 DEBUG: Returning WHITE for language '{language}'")
            return f'<span style="color: white;">{text}</span>'
        
        print(f"🔍 DEBUG: Returning {color_name.upper()} for non-English language '{language}'")

        # Get selected color for non-English text
        color_map = {
            "green": "green",
            "red": "red",
            "blue": "blue",
            "yellow": "yellow",
            "cyan": "cyan",
            "magenta": "magenta",
            "orange": "orange",
            "purple": "purple"
        }
        
        color = color_map.get(color_name.lower(), "green")  # Default to green
        return f'<span style="color: {color};">{text}</span>'

    def _seems_english(self, text):
        """Simple heuristic to determine if text appears to be in English"""
        # This is a basic heuristic - in a production system you might want more sophisticated detection
        english_words = {'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could', 'should', 'may', 'might', 'can', 'this', 'that', 'these', 'those', 'i', 'you', 'he', 'she', 'it', 'we', 'they'}
        words = text.lower().split()
        if not words:
            return False
        english_count = sum(1 for word in words[:10] if word.strip('.,!?";:()[]{}') in english_words)  # Check first 10 words
        return english_count >= len(words[:10]) * 0.3  # If 30% or more are common English words

    def _should_display_entry(self, entry):
        """Determine if an entry should be displayed based on current filters"""
        if not self.hide_english_check.isChecked():
            return True  # Show all if not hiding native English
            
        # Only hide if this is NATIVE English
        entry_task_mode = entry.get('task_mode', 'transcribe')  # Default to transcribe for older entries
        
        if entry_task_mode == 'translate':
            # In translate mode, hide if it's likely native English that didn't need translation
            # This happens when Whisper detects English language but we're in translate mode
            is_likely_native_english = (
                (entry['language'] and entry['language'].lower() == 'en') or
                (not entry['language'] and self._seems_english(entry['original_text']))
            )
            return not is_likely_native_english
        else:
            # In transcribe mode, hide if the original content is English
            is_native_english = (not entry['language'] or 
                               entry['language'].lower() == 'en' or 
                               self._seems_english(entry['original_text']))
            return not is_native_english

    def _format_display_text(self, entry):
        """Format the display text based on current settings"""
        timestamp = entry['timestamp']
        language = entry['language']
        original_text = entry['original_text']
        translated_text = entry.get('translated_text')
        entry_task_mode = entry.get('task_mode', 'transcribe')
        
        # Get display mode
        display_mode = self.language_display_combo.currentText()
        
        # Clean language tag - only show if non-English and meaningful
        lang_tag = ""
        if language and language.lower() not in ['en', 'english', '']:
            lang_tag = f"({language.upper()}) "
        
        if display_mode == "Both Languages" and entry_task_mode == 'translate' and language and language.lower() != 'en':
            # Show both original and translated as separate lines
            original_non_english = entry.get('original_non_english_text')
            if translated_text and original_non_english:
                # If we have both original and translated text
                original_line = f"[{timestamp}] {lang_tag}{original_non_english}"
                translated_line = f"[{timestamp}] {translated_text if translated_text else original_text}"
                return f"{original_line}<br>{translated_line}"
            else:
                # For now, show what we have
                return f"[{timestamp}] {original_text}"
                
        elif display_mode == "Original Only" and entry_task_mode == 'translate':
            # Show only original language text (if we have it)
            original_non_english = entry.get('original_non_english_text')
            if original_non_english:
                return f"[{timestamp}] {lang_tag}{original_non_english}"
            else:
                # If we don't have original, show what we have
                return f"[{timestamp}] {original_text}"
                
        else:
            # Default: Clean display without extra annotations
            return f"[{timestamp}] {original_text}"

    def on_language_filter_changed(self):
        """Handle changes to language filter settings"""
        # Rebuild the entire transcript display based on current filters
        self._rebuild_transcript_display()
        
        # Save the new filter settings
        self.save_settings()

    def _rebuild_transcript_display(self):
        """Rebuild the entire transcript display based on current filter settings"""
        # Clear both displays
        self.transcript_display.clear()
        if hasattr(self, 'detached_window'):
            self.detached_window.clear_text()
        
        # Re-add all entries that should be displayed
        for entry in self.all_transcript_entries:
            if self._should_display_entry(entry):
                display_text = self._format_display_text(entry)
                colored_text = self.get_colored_text(display_text, entry['language'])
                
                if self.is_transcript_detached:
                    self.detached_window.append_text(colored_text)
                else:
                    self.transcript_display.append(colored_text)
        
        # Smart auto-scroll to bottom
        if not self.is_transcript_detached:
            self._smart_auto_scroll(self.transcript_display)

    def on_status_changed(self, status):
        """Handle status updates"""
        self.status_label.setText(status)
        self.status_bar.showMessage(status)

    def on_error(self, error_msg):
        """Handle errors"""
        self.status_label.setText(f"Error: {error_msg}")
        self.status_bar.showMessage(f"Error: {error_msg}")
        QMessageBox.critical(self, "Error", error_msg)
        self.stop_transcription()

    def on_progress(self, value):
        """Handle progress updates"""
        self.progress_bar.setValue(value)
    
    def on_connection_lost(self):
        """Handle connection lost signal"""
        self.status_label.setText("Connection lost")
        self.status_bar.showMessage("Connection lost - attempting to reconnect...")
        # Enable force reconnect button
        if hasattr(self, 'force_reconnect_btn'):
            self.force_reconnect_btn.setEnabled(True)
    
    def on_reconnection_attempt(self, attempt, max_attempts):
        """Handle reconnection attempt signal"""
        self.status_label.setText(f"Reconnecting... ({attempt}/{max_attempts})")
        self.status_bar.showMessage(f"Reconnection attempt {attempt} of {max_attempts}")
        
    def on_reconnection_success(self):
        """Handle successful reconnection"""
        self.status_label.setText("Reconnected successfully")
        self.status_bar.showMessage("Successfully reconnected to stream")
        # Disable force reconnect button
        if hasattr(self, 'force_reconnect_btn'):
            self.force_reconnect_btn.setEnabled(False)
        
        # Show notification if not in minimal mode
        if not self.is_minimal_mode:
            QMessageBox.information(self, "Reconnection Success", 
                                  "Successfully reconnected to the stream!")
    
    def on_reconnection_failed(self, error_msg):
        """Handle final reconnection failure"""
        self.status_label.setText("Reconnection failed")
        self.status_bar.showMessage(f"Reconnection failed: {error_msg}")
        # Enable force reconnect button for manual retry
        if hasattr(self, 'force_reconnect_btn'):
            self.force_reconnect_btn.setEnabled(True)
        
        # Show error dialog
        QMessageBox.critical(self, "Reconnection Failed", 
                           f"Failed to reconnect after multiple attempts:\n{error_msg}\n\n"
                           "You can try to reconnect manually using the 'Force Reconnect' button.")
    
    def on_performance_metrics(self, metrics):
        """Handle performance metrics updates"""
        if hasattr(self, 'performance_bar'):
            # Update performance bar (100 = real-time, lower = falling behind)
            performance_score = metrics.get('performance_score', 100)
            self.performance_bar.setValue(performance_score)
            
            # Update tooltip with detailed metrics
            tooltip = (
                f"Overall Performance: {performance_score}%\n"
                f"Delay Score: {metrics.get('delay_score', 100)}%\n"
                f"Processing Score: {metrics.get('processing_time_score', 100)}%\n"
                f"Current Delay: {metrics.get('current_delay', 0):.2f}s\n"
                f"Average Processing Time: {metrics.get('average_processing_time', 0):.2f}s\n"
                f"Queue Size: {metrics.get('queue_size', 0)}\n"
                f"Processing Rate: {metrics.get('processing_rate', 0):.2f} chunks/sec"
            )
            self.performance_bar.setToolTip(tooltip)
            
            # Change color based on performance
            if performance_score >= 80:
                # Green for good performance
                self.performance_bar.setStyleSheet(
                    "QProgressBar::chunk { background-color: #4CAF50; }"
                    "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                )
            elif performance_score >= 50:
                # Yellow for moderate performance
                self.performance_bar.setStyleSheet(
                    "QProgressBar::chunk { background-color: #FFC107; }"
                    "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                )
            else:
                # Red for poor performance
                self.performance_bar.setStyleSheet(
                    "QProgressBar::chunk { background-color: #F44336; }"
                    "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                )
            
            # Update detailed metrics in Advanced tab if available
            if hasattr(self, 'current_delay_label'):
                delay = metrics.get('current_delay', 0)
                # Format as milliseconds if under 1 second, otherwise as seconds with 1 decimal
                if delay < 1.0:
                    self.current_delay_label.setText(f"{delay*1000:.0f}ms")
                else:
                    self.current_delay_label.setText(f"{delay:.1f}s")
            
            if hasattr(self, 'processing_time_label'):
                # Use direct processing time from metrics
                processing_time = metrics.get('average_processing_time', 0)
                # Format as milliseconds if under 1 second, otherwise as seconds with 1 decimal
                if processing_time < 1.0:
                    self.processing_time_label.setText(f"{processing_time*1000:.0f}ms")
                else:
                    self.processing_time_label.setText(f"{processing_time:.1f}s")
            
            if hasattr(self, 'queue_size_label'):
                self.queue_size_label.setText(str(metrics.get('queue_size', 0)))
                
            if hasattr(self, 'processing_rate_label'):
                self.processing_rate_label.setText(f"{metrics.get('processing_rate', 0):.2f} chunks/sec")
                
            if hasattr(self, 'performance_score_label'):
                self.performance_score_label.setText(f"{performance_score}%")
                
            # Update delay score bar
            if hasattr(self, 'delay_score_bar'):
                delay_score = metrics.get('delay_score', 100)
                self.delay_score_bar.setValue(delay_score)
                # Change color based on delay score
                if delay_score >= 80:
                    self.delay_score_bar.setStyleSheet(
                        "QProgressBar::chunk { background-color: #4CAF50; }"
                        "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                    )
                elif delay_score >= 50:
                    self.delay_score_bar.setStyleSheet(
                        "QProgressBar::chunk { background-color: #FFC107; }"
                        "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                    )
                else:
                    self.delay_score_bar.setStyleSheet(
                        "QProgressBar::chunk { background-color: #F44336; }"
                        "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                    )
                    
            # Update processing time score bar
            if hasattr(self, 'processing_score_bar'):
                processing_score = metrics.get('processing_time_score', 100)
                self.processing_score_bar.setValue(processing_score)
                # Change color based on processing score
                if processing_score >= 80:
                    self.processing_score_bar.setStyleSheet(
                        "QProgressBar::chunk { background-color: #4CAF50; }"
                        "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                    )
                elif processing_score >= 50:
                    self.processing_score_bar.setStyleSheet(
                        "QProgressBar::chunk { background-color: #FFC107; }"
                        "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                    )
                else:
                    self.processing_score_bar.setStyleSheet(
                        "QProgressBar::chunk { background-color: #F44336; }"
                        "QProgressBar { text-align: center; border: 1px solid #555; border-radius: 3px; }"
                    )
            
            # Update status bar metrics labels
            if hasattr(self, 'status_delay_label'):
                delay = metrics.get('current_delay', 0)
                # Format as milliseconds if under 1 second, otherwise as seconds with 1 decimal
                if delay < 1.0:
                    self.status_delay_label.setText(f"Delay: {delay*1000:.0f}ms")
                else:
                    self.status_delay_label.setText(f"Delay: {delay:.1f}s")
                    
            if hasattr(self, 'status_processing_time_label'):
                # Use direct processing time from metrics
                processing_time = metrics.get('average_processing_time', 0)
                # Format as milliseconds if under 1 second, otherwise as seconds with 1 decimal
                if processing_time < 1.0:
                    self.status_processing_time_label.setText(f"Processing: {processing_time*1000:.0f}ms")
                else:
                    self.status_processing_time_label.setText(f"Processing: {processing_time:.1f}s")
                    
            if hasattr(self, 'status_queue_size_label'):
                self.status_queue_size_label.setText(f"Queue: {metrics.get('queue_size', 0)}")
                
            if hasattr(self, 'status_processing_rate_label'):
                self.status_processing_rate_label.setText(f"Rate: {metrics.get('processing_rate', 0):.2f}/sec")
    
    def on_device_changed(self, device):
        """Handle device status updates from audio worker"""
        if hasattr(self, 'status_device_label'):
            # Format device display with appropriate icon
            device_display = device.upper()
            if device == 'cuda':
                device_display = "🎮 CUDA"
            elif device == 'mps':
                device_display = "⚡ MPS"
            elif device == 'cpu':
                device_display = "🖥️ CPU"
            
            self.status_device_label.setText(f"Device: {device_display}")
    
    # Search and Filter Methods
    def on_main_search_changed(self, text):
        """Handle search text changes for main transcript"""
        if not text:
            self.clear_main_search_highlighting()
            self.main_search_results_label.setText("0/0")
            return
            
        self.main_search_matches = []
        self.main_current_match_index = -1
        
        # Search in plain text to get accurate positions
        plain_text = self.transcript_display.toPlainText()
        pattern = re.escape(text)
        
        # Find all matches (case insensitive)
        for match in re.finditer(pattern, plain_text, re.IGNORECASE):
            self.main_search_matches.append((match.start(), match.end()))
        
        # Update UI
        total_matches = len(self.main_search_matches)
        if total_matches > 0:
            self.main_current_match_index = 0
            self.main_search_results_label.setText(f"1/{total_matches}")
            self.highlight_main_search_matches(text)
            self.scroll_to_main_match()
        else:
            self.main_search_results_label.setText("0/0")
            self.clear_main_search_highlighting()
    
    def main_search_next(self):
        """Navigate to next search match in main transcript"""
        if not self.main_search_matches:
            return
            
        self.main_current_match_index = (self.main_current_match_index + 1) % len(self.main_search_matches)
        self.main_search_results_label.setText(f"{self.main_current_match_index + 1}/{len(self.main_search_matches)}")
        self.scroll_to_main_match()
    
    def main_search_previous(self):
        """Navigate to previous search match in main transcript"""
        if not self.main_search_matches:
            return
            
        self.main_current_match_index = (self.main_current_match_index - 1) % len(self.main_search_matches)
        self.main_search_results_label.setText(f"{self.main_current_match_index + 1}/{len(self.main_search_matches)}")
        self.scroll_to_main_match()
    
    def highlight_main_search_matches(self, search_text):
        """Highlight all search matches in the main transcript"""
        if not search_text:
            return
            
        cursor = self.transcript_display.textCursor()
        cursor.setPosition(0)
        
        # Create highlight format
        highlight_format = QTextCharFormat()
        highlight_format.setBackground(QColor(255, 255, 0, 180))  # Yellow highlight
        highlight_format.setForeground(QColor(0, 0, 0))  # Black text
        
        current_match_format = QTextCharFormat()
        current_match_format.setBackground(QColor(255, 165, 0, 200))  # Orange for current
        current_match_format.setForeground(QColor(0, 0, 0))
        
        # Clear previous highlighting
        self.clear_main_search_highlighting()
        
        # Apply highlighting to all matches
        for i, (start, end) in enumerate(self.main_search_matches):
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            
            # Use different color for current match
            if i == self.main_current_match_index:
                cursor.setCharFormat(current_match_format)
            else:
                cursor.setCharFormat(highlight_format)
    
    def clear_main_search_highlighting(self):
        """Clear all search highlighting from main transcript"""
        cursor = self.transcript_display.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        
        # Reset format to default
        default_format = QTextCharFormat()
        default_format.setBackground(QColor(0, 0, 0, 0))  # Transparent
        default_format.setForeground(QColor(255, 255, 255))  # White text
        cursor.setCharFormat(default_format)
        
        # Move cursor to beginning
        cursor.setPosition(0)
        self.transcript_display.setTextCursor(cursor)
    
    def scroll_to_main_match(self):
        """Scroll to the current search match in main transcript"""
        if self.main_current_match_index < 0 or not self.main_search_matches:
            return
            
        start, end = self.main_search_matches[self.main_current_match_index]
        
        # Move cursor to match
        cursor = self.transcript_display.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.transcript_display.setTextCursor(cursor)
        
        # Ensure the match is visible
        self.transcript_display.ensureCursorVisible()
        
        # Re-apply highlighting after cursor movement
        search_text = self.main_search_input.text()
        if search_text:
            self.highlight_main_search_matches(search_text)
    
    def toggle_advanced_filters(self):
        """Toggle advanced filters visibility with smooth animation"""
        if self.show_filters_btn.isChecked():
            # Show advanced filters
            self.advanced_filters_widget.setVisible(True)
            # Add slide down animation
            if not hasattr(self, 'filter_animation'):
                self.filter_animation = QPropertyAnimation(self.advanced_filters_widget, b"maximumHeight")
                self.filter_animation.setDuration(250)
                self.filter_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            
            self.filter_animation.setStartValue(0)
            self.filter_animation.setEndValue(50)
            self.advanced_filters_widget.setMaximumHeight(16777215)
            self.filter_animation.start()
        else:
            # Hide advanced filters
            if hasattr(self, 'filter_animation'):
                self.filter_animation.setStartValue(self.advanced_filters_widget.height())
                self.filter_animation.setEndValue(0)
                self.filter_animation.finished.connect(
                    lambda: self.advanced_filters_widget.setVisible(False)
                )
                self.filter_animation.start()
    
    def apply_filters(self):
        """Apply all active filters to transcript entries"""        
        # Start with all entries
        self.filtered_transcript_entries = self.all_transcript_entries.copy()
        
        # Time filter
        time_filter = self.time_filter_combo.currentText()
        if time_filter != "All Time":
            minutes_map = {
                "Last 5min": 5, "Last 10min": 10, "Last 30min": 30,
                "Last 1hr": 60, "Last 2hr": 120
            }
            if time_filter in minutes_map:
                cutoff_time = datetime.datetime.now() - datetime.timedelta(minutes=minutes_map[time_filter])
                self.filtered_transcript_entries = [
                    entry for entry in self.filtered_transcript_entries
                    if entry.get('timestamp_obj', datetime.datetime.now()) >= cutoff_time
                ]
        
        # Language filter
        language_filter = self.language_filter_combo.currentText()
        if language_filter != "All Languages":
            if language_filter == "English Only":
                self.filtered_transcript_entries = [
                    entry for entry in self.filtered_transcript_entries
                    if entry.get('language', 'en').startswith('en')
                ]
            elif language_filter == "Non-English Only":
                self.filtered_transcript_entries = [
                    entry for entry in self.filtered_transcript_entries
                    if not entry.get('language', 'en').startswith('en')
                ]
        
        # Confidence filter
        confidence_filter = self.confidence_filter_combo.currentText()
        if confidence_filter != "All":
            confidence_thresholds = {
                "High (>90%)": 0.9, "Medium (>70%)": 0.7,
                "Low (>50%)": 0.5, "Very Low (>30%)": 0.3
            }
            if confidence_filter in confidence_thresholds:
                threshold = confidence_thresholds[confidence_filter]
                self.filtered_transcript_entries = [
                    entry for entry in self.filtered_transcript_entries
                    if entry.get('avg_logprob', 0) >= threshold
                ]
        
        # Contains filter
        contains_text = self.contains_filter_input.text().strip()
        if contains_text:
            keywords = [kw.strip().lower() for kw in contains_text.split(',') if kw.strip()]
            if keywords:
                self.filtered_transcript_entries = [
                    entry for entry in self.filtered_transcript_entries
                    if any(keyword in entry.get('text', '').lower() for keyword in keywords)
                ]
        
        # Rebuild transcript display with filtered entries
        self._rebuild_filtered_transcript_display()
    
    def _rebuild_filtered_transcript_display(self):
        """Rebuild transcript display with filtered entries"""
        self.transcript_display.clear()
        
        for entry in self.filtered_transcript_entries:
            # Use existing coloring logic
            if entry.get('is_english', True):
                colored_text = f"<span style='color: white;'>[{entry.get('timestamp', '')}] {entry.get('text', '')}</span>"
            else:
                color = self._get_non_english_color()
                colored_text = f"<span style='color: {color};'>[{entry.get('timestamp', '')}] {entry.get('text', '')}</span>"
            
            self.transcript_display.append(colored_text)
        
        # Maintain smart auto-scroll behavior
        if self._should_auto_scroll(self.transcript_display):
            self._smart_auto_scroll(self.transcript_display)
    
    def clear_all_filters(self):
        """Clear all active filters"""
        self.time_filter_combo.setCurrentText("All Time")
        self.language_filter_combo.setCurrentText("All Languages")
        self.confidence_filter_combo.setCurrentText("All")
        self.contains_filter_input.clear()
        self.main_search_input.clear()
        
        # Reset to show all entries
        self.filtered_transcript_entries = self.all_transcript_entries.copy()
        self._rebuild_filtered_transcript_display()
    
    def focus_search(self):
        """Focus on the search input field"""
        self.main_search_input.setFocus()
        self.main_search_input.selectAll()
    
    def _get_non_english_color(self):
        """Get color for non-English text based on UI selection"""
        if hasattr(self, 'non_english_color_combo'):
            color_name = self.non_english_color_combo.currentText()
            color_map = {
                "Default": "white",
                "Green": "#4CAF50",
                "Red": "#F44336", 
                "Blue": "#2196F3",
                "Yellow": "#FFEB3B",
                "Cyan": "#00BCD4",
                "Magenta": "#E91E63",
                "Orange": "#FF9800",
                "Purple": "#9C27B0"
            }
            return color_map.get(color_name, "white")
        return "white"
    
    def _has_active_filters(self):
        """Check if any filters are currently active"""
        # Check if any UI filters are set
        if (hasattr(self, 'time_filter_combo') and 
            self.time_filter_combo.currentText() != "All Time"):
            return True
        if (hasattr(self, 'language_filter_combo') and 
            self.language_filter_combo.currentText() != "All Languages"):
            return True
        if (hasattr(self, 'confidence_filter_combo') and 
            self.confidence_filter_combo.currentText() != "All"):
            return True
        if (hasattr(self, 'contains_filter_input') and 
            self.contains_filter_input.text().strip()):
            return True
        if (hasattr(self, 'main_search_input') and 
            self.main_search_input.text().strip()):
            return True
        return False

    def on_reconnect_settings_changed(self):
        """Handle changes to reconnection settings"""
        # Update the worker settings if it's running
        if self.audio_worker and self.audio_worker.isRunning():
            self.audio_worker.set_reconnection_settings(
                max_attempts=self.max_attempts_spin.value(),
                delay=self.reconnect_delay_spin.value(),
                exponential_backoff=self.exponential_backoff_check.isChecked()
            )
            self.audio_worker.enable_auto_reconnect(self.auto_reconnect_check.isChecked())
    
    def force_reconnect(self):
        """Force an immediate reconnection attempt"""
        if self.audio_worker and self.audio_worker.isRunning():
            self.status_bar.showMessage("Forcing reconnection...")
            self.audio_worker.force_reconnect()
            # Disable button temporarily
            self.force_reconnect_btn.setEnabled(False)

    def browse_transcript_folder(self):
        """Browse for transcript save folder"""
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, "Select Transcript Save Folder", 
            self.transcript_folder_input.text()
        )
        if folder:
            self.transcript_folder_input.setText(folder)
    
    def browse_log_folder(self):
        """Browse for log save folder"""
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, "Select Log Save Folder", 
            self.log_folder_input.text()
        )
        if folder:
            self.log_folder_input.setText(folder)
    
    def on_auto_save_settings_changed(self):
        """Handle changes to auto-save settings"""
        # Validate folder paths if auto-save is enabled
        if self.save_transcripts_check.isChecked():
            folder = self.transcript_folder_input.text().strip()
            if not folder:
                self.transcript_folder_input.setText("./transcripts")
            else:
                # Test if the folder path is valid
                try:
                    from pathlib import Path
                    test_path = Path(folder).resolve()
                    # Try to create the directory to validate the path
                    test_path.mkdir(parents=True, exist_ok=True)
                except Exception as e:
                    # Show warning but don't block the setting
                    from PySide6.QtWidgets import QMessageBox
                    QMessageBox.warning(self, "Auto-Save Path Warning", 
                                      f"The transcript save path '{folder}' may not be valid:\n{str(e)}\n\nPlease check the path or use a different location.")
        
        if self.save_logs_check.isChecked():
            folder = self.log_folder_input.text().strip()
            if not folder:
                self.log_folder_input.setText("./logs")
            else:
                # Test if the folder path is valid
                try:
                    from pathlib import Path
                    test_path = Path(folder).resolve()
                    test_path.mkdir(parents=True, exist_ok=True)
                except Exception as e:
                    from PySide6.QtWidgets import QMessageBox
                    QMessageBox.warning(self, "Auto-Save Path Warning", 
                                      f"The log save path '{folder}' may not be valid:\n{str(e)}\n\nPlease check the path or use a different location.")
        
        # Save settings
        self.save_settings()

    def clear_transcript(self):
        """Clear transcript display"""
        # Clear main transcript display
        self.transcript_display.clear()
        # Clear detached window if it exists
        if hasattr(self, 'detached_window'):
            self.detached_window.clear_text()
        # Clear transcript data
        self.transcript_data.clear()
        # Clear all entries storage
        self.all_transcript_entries.clear()
        # Clear filtered entries
        self.filtered_transcript_entries.clear()
        # Clear search state
        if hasattr(self, 'main_search_matches'):
            self.main_search_matches.clear()
            self.main_current_match_index = -1
        
        # Emit debug message to confirm clear
        print("🗑️ Transcript cleared - ready for fresh Metal language detection!")
        
    def toggle_detach_transcript(self):
        """Toggle between attached and detached transcript window"""
        if self.is_transcript_detached:
            # Attach: copy content back and hide detached window
            content = self.detached_window.transcript_display.toHtml()
            self.transcript_display.setHtml(content)
            self.detached_window.hide()
            self.transcript_display.show()
            
            self.detach_btn.setText("🔗 Detach")
            self.detach_btn.setToolTip("Detach transcript to a separate transparent window")
            self.is_transcript_detached = False
        else:
            # Detach: copy content to detached window and hide main
            content = self.transcript_display.toHtml()
            self.detached_window.set_transcript_text(content)
            self.detached_window.show()
            self.detached_window.raise_()
            self.transcript_display.hide()
            
            self.detach_btn.setText("🔗 Attach")
            self.detach_btn.setToolTip("Attach transcript back to main window")
            self.is_transcript_detached = True

    def load_settings(self):
        """Load saved settings"""
        self.url_input.setText(self.settings.value('url', ''))
        self.model_combo.setCurrentText(self.settings.value('model', 'small'))
        self.language_combo.setCurrentText(self.settings.value('language', 'auto'))

        # Load proxy settings
        if hasattr(self, 'proxy_enabled_check'):
            self.proxy_enabled_check.setChecked(self.settings.value('proxy_enabled', False, type=bool))
            saved_proxy_type = self.settings.value('proxy_type', 'None')
            # Ensure the saved proxy type exists in the dropdown, fallback to 'None'
            if saved_proxy_type.upper() in ['NONE', 'HTTP', 'HTTPS', 'SOCKS4', 'SOCKS5']:
                self.proxy_type_combo.setCurrentText(saved_proxy_type.upper())
            else:
                self.proxy_type_combo.setCurrentText('None')
            self.proxy_host_input.setText(self.settings.value('proxy_host', ''))
            self.proxy_port_spin.setValue(self.settings.value('proxy_port', 8080, type=int))
            self.proxy_username_input.setText(self.settings.value('proxy_username', ''))
            self.proxy_password_input.setText(self.settings.value('proxy_password', ''))

            # Update proxy status after loading settings
            self.on_proxy_enabled_changed(self.proxy_enabled_check.isChecked())

        # Load Twitch auth token
        if hasattr(self, 'twitch_token_input'):
            self.twitch_token_input.setText(self.settings.value('twitch_auth_token', ''))

        # Load overlay settings
        # Save/restore transparency on the detached window slider
        if hasattr(self, 'detached_window') and hasattr(self.detached_window, 'transparency_slider'):
            transparency = self.settings.value('transparency', 100, type=int)
            self.detached_window.transparency_slider.setValue(transparency)
            self.detached_window.on_transparency_changed(transparency)

        if hasattr(self, 'always_on_top_btn'):
            always_on_top = self.settings.value('always_on_top', False, type=bool)
            self.always_on_top_btn.setChecked(always_on_top)
            if always_on_top:
                self.toggle_always_on_top(always_on_top)

        # Load auto-reconnection settings
        if hasattr(self, 'auto_reconnect_check'):
            self.auto_reconnect_check.setChecked(self.settings.value('auto_reconnect_enabled', True, type=bool))
            self.max_attempts_spin.setValue(self.settings.value('max_reconnect_attempts', 5, type=int))
            self.reconnect_delay_spin.setValue(self.settings.value('reconnect_delay', 10, type=int))
            self.exponential_backoff_check.setChecked(self.settings.value('exponential_backoff', True, type=bool))

        # Load Non-English color preference
        if hasattr(self, 'non_english_color_combo'):
            saved_color = self.settings.value('non_english_color', 'Default', type=str)
            index = self.non_english_color_combo.findText(saved_color)
            if index >= 0:
                self.non_english_color_combo.setCurrentIndex(index)

        # Load language filter preferences
        if hasattr(self, 'hide_english_check'):
            self.hide_english_check.setChecked(self.settings.value('hide_native_english_messages', False, type=bool))
        if hasattr(self, 'language_display_combo'):
            saved_mode = self.settings.value('language_display_mode', 'Translated Only', type=str)
            index = self.language_display_combo.findText(saved_mode)
            if index >= 0:
                self.language_display_combo.setCurrentIndex(index)

        # Load device preference
        if hasattr(self, 'device_combo'):
            saved_device = self.settings.value('device', 'auto', type=str)
            index = self.device_combo.findText(saved_device)
            if index >= 0:
                self.device_combo.setCurrentIndex(index)
        
        # Load dual processing preference
        if hasattr(self, 'dual_processing_check'):
            self.dual_processing_check.setChecked(self.settings.value('enable_dual_processing', True, type=bool))
        
        # Load auto-save settings
        if hasattr(self, 'save_transcripts_check'):
            self.save_transcripts_check.setChecked(self.settings.value('save_transcripts', False, type=bool))
            self.transcript_folder_input.setText(self.settings.value('transcript_folder', './transcripts'))
            self.transcript_format_combo.setCurrentText(self.settings.value('transcript_format', 'txt'))
            self.save_logs_check.setChecked(self.settings.value('save_logs', False, type=bool))
            self.log_folder_input.setText(self.settings.value('log_folder', './logs'))
            self.log_level_combo.setCurrentText(self.settings.value('log_level', 'INFO'))

    def save_settings(self):
        """Save current settings"""
        self.settings.setValue('url', self.url_input.text())
        self.settings.setValue('model', self.model_combo.currentText())
        self.settings.setValue('language', self.language_combo.currentText())

        # Save proxy settings
        if hasattr(self, 'proxy_enabled_check'):
            self.settings.setValue('proxy_enabled', self.proxy_enabled_check.isChecked())
            self.settings.setValue('proxy_type', self.proxy_type_combo.currentText())
            self.settings.setValue('proxy_host', self.proxy_host_input.text())
            self.settings.setValue('proxy_port', self.proxy_port_spin.value())
            self.settings.setValue('proxy_username', self.proxy_username_input.text())
            self.settings.setValue('proxy_password', self.proxy_password_input.text())

        # Save overlay settings
        if hasattr(self, 'detached_window') and hasattr(self.detached_window, 'transparency_slider'):
            self.settings.setValue('transparency', self.detached_window.transparency_slider.value())
        if hasattr(self, 'always_on_top_btn'):
            self.settings.setValue('always_on_top', self.always_on_top_btn.isChecked())
        # Save auto-save settings
        if hasattr(self, 'save_transcripts_check'):
            self.settings.setValue('save_transcripts', self.save_transcripts_check.isChecked())
            self.settings.setValue('transcript_folder', self.transcript_folder_input.text())
            self.settings.setValue('transcript_format', self.transcript_format_combo.currentText())
            self.settings.setValue('save_logs', self.save_logs_check.isChecked())
            self.settings.setValue('log_folder', self.log_folder_input.text())
            self.settings.setValue('log_level', self.log_level_combo.currentText())
        
        # Save Twitch token
        if hasattr(self, 'twitch_token_input'):
            self.settings.setValue('twitch_auth_token', self.twitch_token_input.text())
        # Save Non-English color preference
        if hasattr(self, 'non_english_color_combo'):
            self.settings.setValue('non_english_color', self.non_english_color_combo.currentText())

        # Save language filter preferences
        if hasattr(self, 'hide_english_check'):
            self.settings.setValue('hide_native_english_messages', self.hide_english_check.isChecked())
        if hasattr(self, 'language_display_combo'):
            self.settings.setValue('language_display_mode', self.language_display_combo.currentText())

        # Save auto-reconnection settings
        if hasattr(self, 'auto_reconnect_check'):
            self.settings.setValue('auto_reconnect_enabled', self.auto_reconnect_check.isChecked())
            self.settings.setValue('max_reconnect_attempts', self.max_attempts_spin.value())
            self.settings.setValue('reconnect_delay', self.reconnect_delay_spin.value())
            self.settings.setValue('exponential_backoff', self.exponential_backoff_check.isChecked())

        # Save device preference
        if hasattr(self, 'device_combo'):
            self.settings.setValue('device', self.device_combo.currentText())
        
        # Save dual processing preference
        if hasattr(self, 'dual_processing_check'):
            self.settings.setValue('enable_dual_processing', self.dual_processing_check.isChecked())

    def closeEvent(self, event):
        """Handle window close"""
        try:
            # Stop audio worker with timeout
            if self.audio_worker and self.audio_worker.isRunning():
                self.audio_worker.stop_processing()

                # Wait with timeout to prevent hanging
                if not self.audio_worker.wait(3000):  # 3 second timeout
                    print("Warning: Audio worker did not stop gracefully, terminating...")
                    self.audio_worker.terminate()
                    if not self.audio_worker.wait(1000):  # 1 second timeout for terminate
                        print("Warning: Audio worker did not terminate, forcing quit...")

            # Save settings
            self.save_settings()

            # Ensure we exit minimal mode cleanly
            if self.is_minimal_mode:
                self.is_minimal_mode = False

            # Close detached window
            if hasattr(self, 'detached_window'):
                self.detached_window.close()

        except Exception as e:
            print(f"Error during close: {e}")
        finally:
            # Always accept the close event
            event.accept()

    def apply_dark_theme(self):
        """Apply dark theme styling"""
        try:
            # Get path to stylesheet
            current_dir = os.path.dirname(os.path.abspath(__file__))
            style_path = os.path.join(current_dir, 'styles', 'dark_theme.qss')

            if os.path.exists(style_path):
                with open(style_path, 'r', encoding='utf-8') as f:
                    self.setStyleSheet(f.read())
                    
                # Dark theme applied successfully
        except Exception as e:
            print(f"Could not load dark theme: {e}")

    def on_proxy_enabled_changed(self, enabled):
        """Handle proxy enabled state change"""
        # Enable/disable proxy controls based on checkbox
        controls = [
            self.proxy_type_combo, self.proxy_host_input, self.proxy_port_spin,
            self.proxy_username_input, self.proxy_password_input, self.proxy_test_btn
        ]

        for control in controls:
            control.setEnabled(enabled)

        # Update status based on both enabled state and proxy type
        self.update_proxy_status()

    def on_proxy_type_changed(self, proxy_type):
        """Handle proxy type selection change"""
        # Update status when proxy type changes
        self.update_proxy_status()

        # If "None" is selected, disable the enable checkbox
        if proxy_type == 'None':
            self.proxy_enabled_check.setChecked(False)

    def update_proxy_status(self):
        """Update proxy status label based on current settings"""
        if not hasattr(self, 'proxy_enabled_check'):
            return

        enabled = self.proxy_enabled_check.isChecked()
        proxy_type = self.proxy_type_combo.currentText() if hasattr(self, 'proxy_type_combo') else 'None'

        if not enabled or proxy_type == 'None':
            self.proxy_status_label.setText("Proxy: Disabled")
        elif not self.proxy_host_input.text().strip():
            self.proxy_status_label.setText("Proxy: Enabled - Enter host address")
        else:
            host = self.proxy_host_input.text().strip()
            port = self.proxy_port_spin.value()
            self.proxy_status_label.setText(f"Proxy: {proxy_type} - {host}:{port}")

    def on_debug_log(self, message: str):
        """Append debug message to the Advanced tab log window"""
        try:
            if hasattr(self, 'debug_log_view'):
                self.debug_log_view.append(message)
        except Exception:
            pass

    def on_twitch_status_changed(self, message: str):
        """Update Twitch token inline status label"""
        try:
            if hasattr(self, 'twitch_token_status') and self.twitch_token_status is not None:
                self.twitch_token_status.setText(f"Status: {message}")
        except Exception:
            pass

    def test_proxy_connection(self):
        """Test proxy connection"""
        if not self.proxy_enabled_check.isChecked():
            QMessageBox.information(self, "Proxy Test", "Enable proxy first before testing")
            return

        proxy_type = self.proxy_type_combo.currentText()
        if proxy_type == 'None':
            QMessageBox.information(self, "Proxy Test", "Select a proxy type other than 'None' before testing")
            return

        proxy_host = self.proxy_host_input.text().strip()
        if not proxy_host:
            QMessageBox.warning(self, "Proxy Test", "Please enter proxy host")
            return

        # Build proxy URL for testing
        proxy_type = self.proxy_type_combo.currentText().lower()
        proxy_port = self.proxy_port_spin.value()
        proxy_username = self.proxy_username_input.text().strip()
        proxy_password = self.proxy_password_input.text().strip()

        # Create proxy URL
        if proxy_username and proxy_password:
            proxy_url = f"{proxy_type}://{proxy_username}:{proxy_password}@{proxy_host}:{proxy_port}"
        else:
            proxy_url = f"{proxy_type}://{proxy_host}:{proxy_port}"

        self.proxy_status_label.setText("Proxy: Testing connection...")
        self.proxy_test_btn.setEnabled(False)

        try:
            # Test connection using a simple HTTP request
            import urllib.request
            import urllib.error
            import socket

            # Set a short timeout for testing
            proxy_handler = urllib.request.ProxyHandler({
                'http': proxy_url,
                'https': proxy_url
            })
            opener = urllib.request.build_opener(proxy_handler)
            opener.addheaders = [('User-Agent', 'StreamWhisperer-ProxyTest/1.0')]

            # Test with a simple request
            request = urllib.request.Request('http://httpbin.org/ip', headers={'User-Agent': 'StreamWhisperer-ProxyTest/1.0'})

            with opener.open(request, timeout=10) as response:
                data = response.read()
                if response.status == 200:
                    self.proxy_status_label.setText("Proxy: ✅ Connection successful")
                    QMessageBox.information(self, "Proxy Test", "Proxy connection successful!")
                else:
                    self.proxy_status_label.setText(f"Proxy: ❌ HTTP {response.status}")
                    QMessageBox.warning(self, "Proxy Test", f"Proxy returned HTTP {response.status}")

        except urllib.error.URLError as e:
            error_msg = str(e.reason) if hasattr(e, 'reason') else str(e)
            self.proxy_status_label.setText(f"Proxy: ❌ Connection failed")
            QMessageBox.critical(self, "Proxy Test", f"Connection failed: {error_msg}")
        except socket.timeout:
            self.proxy_status_label.setText("Proxy: ❌ Connection timeout")
            QMessageBox.critical(self, "Proxy Test", "Connection timeout - check proxy settings")
        except Exception as e:
            self.proxy_status_label.setText("Proxy: ❌ Test failed")
            QMessageBox.critical(self, "Proxy Test", f"Test failed: {str(e)}")
        finally:
            self.proxy_test_btn.setEnabled(True)


    def toggle_always_on_top(self, checked=None):
        """Toggle always on top window flag"""
        if checked is None:
            checked = self.always_on_top_btn.isChecked()

        try:
            current_geometry = self.geometry()  # Store geometry before flag change

            if checked:
                self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
                self.always_on_top_btn.setText("📌 On Top")
            else:
                self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)
                self.always_on_top_btn.setText("📌 Stay On Top")

            # Restore geometry and show
            self.setGeometry(current_geometry)
            self.show()  # Required after changing window flags
        except Exception as e:
            print(f"Error toggling always on top: {e}")

    def toggle_minimal_mode(self):
        """Toggle between full interface and minimal overlay mode"""
        if not self.is_minimal_mode:
            self.enter_minimal_mode()
        else:
            self.exit_minimal_mode()

    def enter_minimal_mode(self):
        """Enter minimal overlay mode - show only transcript"""
        try:
            # Store current state
            self.full_geometry = self.geometry()
            if hasattr(self, 'splitter'):
                self.full_splitter_sizes = self.splitter.sizes()

            # Hide all UI elements except transcript
            self.hide_non_essential_ui(True)

            # Update button text and state
            self.minimal_mode_btn.setText("🖥️ Full Mode")
            self.is_minimal_mode = True

            # Make window frameless for true overlay experience
            new_flags = (Qt.WindowType.FramelessWindowHint |
                        Qt.WindowType.WindowStaysOnTopHint |
                        Qt.WindowType.Tool)

            self.setWindowFlags(new_flags)

            # Resize to a smaller overlay window and show
            self.resize(600, 400)
            self.show()

        except Exception as e:
            print(f"Error entering minimal mode: {e}")
            # Fallback: just hide UI elements without changing flags
            self.hide_non_essential_ui(True)
            self.minimal_mode_btn.setText("🖥️ Full Mode")
            self.is_minimal_mode = True

    def exit_minimal_mode(self):
        """Exit minimal mode and restore full interface"""
        try:
            # Update state first
            self.is_minimal_mode = False
            self.minimal_mode_btn.setText("📺 Minimal Mode")

            # Restore window flags
            new_flags = Qt.WindowType.Window
            if hasattr(self, 'always_on_top_btn') and self.always_on_top_btn.isChecked():
                new_flags |= Qt.WindowType.WindowStaysOnTopHint

            self.setWindowFlags(new_flags)

            # Show all UI elements
            self.hide_non_essential_ui(False)

            # Restore geometry if we have it
            if self.full_geometry:
                self.setGeometry(self.full_geometry)
            else:
                self.resize(1200, 800)

            if hasattr(self, 'splitter') and self.full_splitter_sizes:
                self.splitter.setSizes(self.full_splitter_sizes)

            self.show()

        except Exception as e:
            print(f"Error exiting minimal mode: {e}")
            # Fallback: just show UI elements
            self.hide_non_essential_ui(False)
            self.minimal_mode_btn.setText("📺 Minimal Mode")
            self.is_minimal_mode = False

    def hide_non_essential_ui(self, hide):
        """Hide or show non-essential UI elements for minimal mode"""
        # Get the central widget and main splitter
        central_widget = self.centralWidget()
        if not central_widget:
            return

        # Find the splitter
        splitter = None
        for child in central_widget.findChildren(QSplitter):
            splitter = child
            break

        if not splitter:
            return

        self.splitter = splitter  # Store reference for later use

        # Hide/show the right panel (configuration panel)
        if splitter.count() >= 2:
            right_panel = splitter.widget(1)
            if right_panel:
                right_panel.setVisible(not hide)

        # Hide/show parts of the left panel except transcript
        if splitter.count() >= 1:
            left_panel = splitter.widget(0)
            if left_panel:
                # Find all child widgets and hide non-transcript elements
                for child in left_panel.findChildren(QWidget):
                    if isinstance(child, QGroupBox):
                        if "Live Transcript" not in child.title():
                            child.setVisible(not hide)
                        else:
                            # For the transcript group, hide controls but keep the transcript
                            transcript_group = child
                            for group_child in transcript_group.findChildren(QWidget):
                                if isinstance(group_child, (QPushButton, QComboBox, QLabel, QSlider)):
                                    # Hide overlay controls in minimal mode too
                                    parent_layout = group_child.parent()
                                    if parent_layout and hasattr(parent_layout, 'parent'):
                                        layout_parent = parent_layout.parent()
                                        if layout_parent == transcript_group:
                                            group_child.setVisible(not hide)

        # Always hide status bar and menu bar in minimal mode
        if hide:
            if self.statusBar():
                self.statusBar().hide()
            if self.menuBar():
                self.menuBar().hide()
        else:
            if self.statusBar():
                self.statusBar().show()
            if self.menuBar():
                self.menuBar().show()