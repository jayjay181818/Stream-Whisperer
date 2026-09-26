"""
MainWindow: Primary GUI interface for Stream Whisperer application.
Modern PySide6 interface with real-time transcript display and controls.
"""

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTextEdit, QLineEdit, QPushButton, QLabel, QStatusBar,
    QProgressBar,
    QSplitter, QMessageBox, QSlider
)
from PySide6.QtCore import Qt, QSettings, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QShortcut, QKeySequence, QColor, QTextCharFormat, QTextCursor
import re
import datetime

from gui.style import (
    perf_bar_style, scroll_indicator_style, detached_stylesheet,
    colored_line, non_english_color, tokens
)
from gui.panels import ConnectionBar, TranscriptPanel, SettingsPanel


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
        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedSize(26, 26)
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
        self.search_input.setPlaceholderText("Search transcripts…")
        self.search_input.textChanged.connect(self.on_search_changed)
        search_layout.addWidget(self.search_input)

        # Search controls
        self.search_prev_btn = QPushButton("↑")
        self.search_prev_btn.setFixedSize(26, 26)
        self.search_prev_btn.setToolTip("Previous match")
        self.search_prev_btn.clicked.connect(self.search_previous)
        search_layout.addWidget(self.search_prev_btn)

        self.search_next_btn = QPushButton("↓")
        self.search_next_btn.setFixedSize(26, 26)
        self.search_next_btn.setToolTip("Next match")
        self.search_next_btn.clicked.connect(self.search_next)
        search_layout.addWidget(self.search_next_btn)

        self.search_results_label = QLabel("0/0")
        self.search_results_label.setMinimumWidth(40)
        search_layout.addWidget(self.search_results_label)

        self.search_toggle_btn = QPushButton("Find")
        self.search_toggle_btn.setFixedSize(48, 26)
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
        self.always_on_top_btn = QPushButton("Pinned")
        self.always_on_top_btn.setCheckable(True)
        self.always_on_top_btn.setChecked(True)
        self.always_on_top_btn.setToolTip("Keep this window above all others")
        self.always_on_top_btn.clicked.connect(self.toggle_always_on_top)
        controls_layout.addWidget(self.always_on_top_btn)

        # Attach button
        self.attach_btn = QPushButton("Attach")
        controls_layout.addWidget(self.attach_btn)
        
        main_layout.addLayout(controls_layout)
        
        # Create transcript display - this text stays fully opaque
        self.transcript_display = QTextEdit()
        self.transcript_display.setObjectName("detached_transcript_display")
        self.transcript_display.setReadOnly(True)
        # Font comes from the window stylesheet (detached_stylesheet)
        # Enable HTML formatting for colored text
        self.transcript_display.setAcceptRichText(True)
        main_layout.addWidget(self.transcript_display)
        
        # Add scroll position indicator for detached window
        self.scroll_indicator = QLabel("📌 Scroll paused - scroll to bottom to resume auto-scroll")
        self.scroll_indicator.setObjectName("scroll_indicator_detached")
        self.scroll_indicator.setStyleSheet(scroll_indicator_style())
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
        self.transparency_label.setText(f"{value}%")
        # Pure CSS transparency - NO setWindowOpacity to avoid affecting text
        self.setStyleSheet(detached_stylesheet(value))
        
    def toggle_always_on_top(self, checked):
        """Toggle always on top behavior"""
        if checked:
            flags = (Qt.WindowType.Window |
                    Qt.WindowType.FramelessWindowHint |
                    Qt.WindowType.WindowStaysOnTopHint)
            self.always_on_top_btn.setText("Pinned")
        else:
            flags = (Qt.WindowType.Window |
                    Qt.WindowType.FramelessWindowHint)
            self.always_on_top_btn.setText("Pin")
        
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
        default_format.setForeground(QColor(tokens.TRANSCRIPT_TEXT))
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
        
        # Created lazily: constructing a frameless/translucent window that is never shown
        # crashed Windows on exit ("QThread: Destroyed while thread is still running").
        self._detached_window = None
        self.is_transcript_detached = False

        self.setWindowTitle("Stream Whisperer - GUI")
        # Set initial size to fit 1080p screens - increased height to prevent element cutoff
        self.setGeometry(100, 100, 1200, 750)
        # Set minimum size based on panel minimums (400 + 300 + margins)
        self.setMinimumSize(720, 550)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.init_ui()
        self.setup_model_manager()
        self.setup_export_manager()
        self.setup_shortcuts()
        self.load_settings()
        # Theme is now applied globally by theme_manager in gui_translator.py
        # Note: debug log connections are set when worker is created
    
    @property
    def detached_window(self):
        """Lazy initialization of detached window"""
        if self._detached_window is None:
            self._detached_window = DetachableTranscriptWindow()
        return self._detached_window

    def init_ui(self):
        """Initialize the user interface"""
        central_widget = QWidget()
        central_widget.setObjectName("central_widget")
        self.setCentralWidget(central_widget)

        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(6)

        # Connection header bar
        self.connection_bar = ConnectionBar()
        root_layout.addWidget(self.connection_bar)

        # Thin model-loading progress bar under the header
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(3)
        self.progress_bar.setVisible(False)
        root_layout.addWidget(self.progress_bar)

        # Splitter: transcript hero (left) / settings sidebar (right)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(3)
        root_layout.addWidget(self.splitter, 1)

        self.transcript_panel = TranscriptPanel()
        self.transcript_panel.setMinimumWidth(400)
        self.splitter.addWidget(self.transcript_panel)

        self.settings_panel = SettingsPanel()
        self.settings_panel.setMinimumWidth(300)
        self.splitter.addWidget(self.settings_panel)

        self.splitter.setSizes([760, 440])
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)

        # Expose every panel widget as a MainWindow attribute so signal
        # handlers, settings persistence, and tests keep their contracts.
        self._alias_panel_widgets()

        # Populate export formats (requires export_manager from __init__)
        self.format_combo.addItems(self.export_manager.get_available_formats())

        # Search and filter state
        self.main_search_matches = []
        self.main_current_match_index = -1
        self.filtered_transcript_entries = []

        # Compatibility alias used by transcript handlers
        self.transcript_display = self.main_transcript_display

        # Status bar
        self.create_status_bar()

        # Wire panel widgets to handlers
        self.connect_ui_signals()

        # Initialize proxy controls state
        self.on_proxy_enabled_changed(False)

    def _alias_panel_widgets(self):
        """Re-export panel widgets under their historical MainWindow names."""
        bar = self.connection_bar
        self.url_input = bar.url_input
        self.connect_btn = bar.connect_btn
        self.stop_btn = bar.stop_btn
        self.model_combo = bar.model_combo
        self.task_combo = bar.task_combo

        tp = self.transcript_panel
        self.main_search_input = tp.main_search_input
        self.main_search_prev_btn = tp.main_search_prev_btn
        self.main_search_next_btn = tp.main_search_next_btn
        self.main_search_results_label = tp.main_search_results_label
        self.time_filter_combo = tp.time_filter_combo
        self.language_filter_combo = tp.language_filter_combo
        self.show_filters_btn = tp.show_filters_btn
        self.show_display_btn = tp.show_display_btn
        self.advanced_filters_widget = tp.advanced_filters_widget
        self.confidence_filter_combo = tp.confidence_filter_combo
        self.contains_filter_input = tp.contains_filter_input
        self.clear_filters_btn = tp.clear_filters_btn
        self.display_options_widget = tp.display_options_widget
        self.non_english_color_combo = tp.non_english_color_combo
        self.language_display_combo = tp.language_display_combo
        self.hide_english_check = tp.hide_english_check
        self.main_transcript_display = tp.main_transcript_display
        self.scroll_indicator = tp.scroll_indicator
        self.format_combo = tp.format_combo
        self.export_btn = tp.export_btn
        self.clear_btn = tp.clear_btn
        self.detach_btn = tp.detach_btn
        self.minimal_mode_btn = tp.minimal_mode_btn
        self.always_on_top_btn = tp.always_on_top_btn

        sp = self.settings_panel
        self.status_label = sp.status_label
        self.language_combo = sp.language_combo
        self.interval_spin = sp.interval_spin
        self.quality_combo = sp.quality_combo
        self.beam_spin = sp.beam_spin
        self.best_spin = sp.best_spin
        self.vad_check = sp.vad_check
        self.direct_url_check = sp.direct_url_check
        self.dual_processing_check = sp.dual_processing_check
        self.device_combo = sp.device_combo
        self.auto_reconnect_check = sp.auto_reconnect_check
        self.max_attempts_spin = sp.max_attempts_spin
        self.reconnect_delay_spin = sp.reconnect_delay_spin
        self.exponential_backoff_check = sp.exponential_backoff_check
        self.force_reconnect_btn = sp.force_reconnect_btn
        self.save_transcripts_check = sp.save_transcripts_check
        self.transcript_folder_input = sp.transcript_folder_input
        self.transcript_folder_btn = sp.transcript_folder_btn
        self.transcript_format_combo = sp.transcript_format_combo
        self.save_logs_check = sp.save_logs_check
        self.log_folder_input = sp.log_folder_input
        self.log_folder_btn = sp.log_folder_btn
        self.log_level_combo = sp.log_level_combo
        self.proxy_enabled_check = sp.proxy_enabled_check
        self.proxy_type_combo = sp.proxy_type_combo
        self.proxy_host_input = sp.proxy_host_input
        self.proxy_port_spin = sp.proxy_port_spin
        self.proxy_username_input = sp.proxy_username_input
        self.proxy_password_input = sp.proxy_password_input
        self.proxy_test_btn = sp.proxy_test_btn
        self.proxy_status_label = sp.proxy_status_label
        self.twitch_token_input = sp.twitch_token_input
        self.twitch_token_status = sp.twitch_token_status
        self.debug_log_view = sp.debug_log_view
        self.current_delay_label = sp.current_delay_label
        self.delay_score_bar = sp.delay_score_bar
        self.processing_time_label = sp.processing_time_label
        self.processing_score_bar = sp.processing_score_bar
        self.performance_score_label = sp.performance_score_label
        self.queue_size_label = sp.queue_size_label
        self.processing_rate_label = sp.processing_rate_label

    def connect_ui_signals(self):
        """Connect panel widgets to MainWindow handlers (panels stay dumb)."""
        # Connection bar
        self.connect_btn.clicked.connect(self.start_transcription)
        self.stop_btn.clicked.connect(self.stop_transcription)

        # Transcript toolbar
        self.main_search_input.textChanged.connect(self.on_main_search_changed)
        self.main_search_prev_btn.clicked.connect(self.main_search_previous)
        self.main_search_next_btn.clicked.connect(self.main_search_next)
        self.time_filter_combo.currentTextChanged.connect(self.apply_filters)
        self.language_filter_combo.currentTextChanged.connect(self.apply_filters)
        self.show_filters_btn.clicked.connect(self.toggle_advanced_filters)
        self.show_display_btn.clicked.connect(self.toggle_display_options)
        self.confidence_filter_combo.currentTextChanged.connect(self.apply_filters)
        self.contains_filter_input.textChanged.connect(self.apply_filters)
        self.clear_filters_btn.clicked.connect(self.clear_all_filters)

        # Transcript display + actions
        self.transcript_display.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        self.export_btn.clicked.connect(self.export_transcript)
        self.clear_btn.clicked.connect(self.clear_transcript)
        self.detach_btn.clicked.connect(self.toggle_detach_transcript)
        self.minimal_mode_btn.clicked.connect(self.toggle_minimal_mode)
        self.always_on_top_btn.clicked.connect(self.toggle_always_on_top)
        self.detached_window.attach_btn.clicked.connect(self.toggle_detach_transcript)

        # Display options
        self.hide_english_check.toggled.connect(self.on_language_filter_changed)
        self.language_display_combo.currentTextChanged.connect(self.on_language_filter_changed)
        self.language_display_combo.currentTextChanged.connect(self._update_worker_dual_processing)
        self.dual_processing_check.toggled.connect(self._update_worker_dual_processing)

        # Reconnection settings
        self.auto_reconnect_check.toggled.connect(self.on_reconnect_settings_changed)
        self.max_attempts_spin.valueChanged.connect(self.on_reconnect_settings_changed)
        self.reconnect_delay_spin.valueChanged.connect(self.on_reconnect_settings_changed)
        self.exponential_backoff_check.toggled.connect(self.on_reconnect_settings_changed)
        self.force_reconnect_btn.clicked.connect(self.force_reconnect)

        # Auto-save settings
        self.save_transcripts_check.toggled.connect(self.on_auto_save_settings_changed)
        self.transcript_folder_input.textChanged.connect(self.on_auto_save_settings_changed)
        self.transcript_format_combo.currentTextChanged.connect(self.on_auto_save_settings_changed)
        self.save_logs_check.toggled.connect(self.on_auto_save_settings_changed)
        self.log_folder_input.textChanged.connect(self.on_auto_save_settings_changed)
        self.log_level_combo.currentTextChanged.connect(self.on_auto_save_settings_changed)
        self.transcript_folder_btn.clicked.connect(self.browse_transcript_folder)
        self.log_folder_btn.clicked.connect(self.browse_log_folder)

        # Proxy settings
        self.proxy_enabled_check.toggled.connect(self.on_proxy_enabled_changed)
        self.proxy_type_combo.currentTextChanged.connect(self.on_proxy_type_changed)
        self.proxy_host_input.textChanged.connect(self.update_proxy_status)
        self.proxy_port_spin.valueChanged.connect(self.update_proxy_status)
        self.proxy_test_btn.clicked.connect(self.test_proxy_connection)

    def toggle_display_options(self):
        """Toggle the display-options row (colors, display mode, hide English)."""
        self.display_options_widget.setVisible(self.show_display_btn.isChecked())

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
        self.performance_bar.setStyleSheet(perf_bar_style(100))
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
            'enable_dual_processing': self._dual_processing_needed(),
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
                'max_reconnect_attempts': 0,
                'reconnect_delay': 10,
                'exponential_backoff': False,
            }
            config.update(reconnect_config)
        else:
            # Default values if UI not yet initialized
            config.update({
                'auto_reconnect_enabled': True,
                'max_reconnect_attempts': 0,
                'reconnect_delay': 10,
                'exponential_backoff': False,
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

    def _dual_processing_needed(self):
        """
        Dual processing re-transcribes every non-English chunk in its original language,
        doubling model time. Only the 'Both Languages' and 'Original Only' views show
        that text, so skip it in 'Translated Only'.
        """
        return (self.dual_processing_check.isChecked()
                and self.language_display_combo.currentText() != "Translated Only")

    def _update_worker_dual_processing(self, *_):
        """Apply display-mode changes to a running session."""
        if self.audio_worker:
            self.audio_worker.enable_dual_processing = self._dual_processing_needed()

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
            worker = self.audio_worker
            worker.stop_processing()
            if not worker.wait(5000):
                self.status_bar.showMessage("Stopping transcription is still in progress...")
                worker.requestInterruption()
                if not worker.wait(2000):
                    print("Warning: Audio worker did not stop within timeout")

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
                colored_text = self.get_colored_text(display_text, language)
                if self.is_transcript_detached:
                    self.detached_window.append_text(colored_text)
                else:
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
        color_name = self.non_english_color_combo.currentText()

        # Default selection, undetected language, or English: standard color
        if color_name == "Default" or not language or language.lower() == 'en':
            return colored_line(text, tokens.TRANSCRIPT_TEXT)

        return colored_line(text, non_english_color(color_name))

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
                # Plain newline: colored_line() converts it to <br> after escaping
                return f"{original_line}\n{translated_line}"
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
        if max_attempts <= 0:
            self.status_label.setText(f"Reconnecting... (attempt {attempt})")
            self.status_bar.showMessage(f"Reconnection attempt {attempt} (unlimited)")
        else:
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
                           f"{error_msg}\n\n"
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
            self.performance_bar.setStyleSheet(perf_bar_style(performance_score))
            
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
                self.delay_score_bar.setStyleSheet(perf_bar_style(delay_score))
                    
            # Update processing time score bar
            if hasattr(self, 'processing_score_bar'):
                processing_score = metrics.get('processing_time_score', 100)
                self.processing_score_bar.setValue(processing_score)
                self.processing_score_bar.setStyleSheet(perf_bar_style(processing_score))
            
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
        default_format.setForeground(QColor(tokens.TRANSCRIPT_TEXT))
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
            text = f"[{entry.get('timestamp', '')}] {entry.get('text') or entry.get('original_text', '')}"
            language = None if entry.get('is_english', True) else entry.get('language')
            self.transcript_display.append(self.get_colored_text(text, language))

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
            if color_name == "Default":
                return tokens.TRANSCRIPT_TEXT
            return non_english_color(color_name)
        return tokens.TRANSCRIPT_TEXT
    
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
            
            self.detach_btn.setText("Detach")
            self.detach_btn.setToolTip("Detach transcript to a separate transparent window")
            self.is_transcript_detached = False
        else:
            # Detach: copy content to detached window and hide main
            content = self.transcript_display.toHtml()
            self.detached_window.set_transcript_text(content)
            self.detached_window.show()
            self.detached_window.raise_()
            self.transcript_display.hide()
            
            self.detach_btn.setText("Attach")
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
            self.max_attempts_spin.setValue(5)
            self.reconnect_delay_spin.setValue(10)
            self.exponential_backoff_check.setChecked(False)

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
            self.settings.setValue('max_reconnect_attempts', 0)
            self.settings.setValue('reconnect_delay', 10)
            self.settings.setValue('exponential_backoff', False)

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
                if not self.audio_worker.wait(5000):
                    print("Warning: Audio worker did not stop gracefully; requesting interruption...")
                    self.audio_worker.requestInterruption()
                    if not self.audio_worker.wait(2000):
                        print("Warning: Audio worker still running; terminating as last-resort close fallback...")
                        self.audio_worker.terminate()
                        if not self.audio_worker.wait(1000):
                            print("Warning: Audio worker did not terminate before close")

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
            self.proxy_status_label.setText("Proxy: ❌ Connection failed")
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
                self.always_on_top_btn.setText("On Top")
            else:
                self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)
                self.always_on_top_btn.setText("Stay On Top")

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
            self.minimal_mode_btn.setText("Full Mode")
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
            self.minimal_mode_btn.setText("Full Mode")
            self.is_minimal_mode = True

    def exit_minimal_mode(self):
        """Exit minimal mode and restore full interface"""
        try:
            # Update state first
            self.is_minimal_mode = False
            self.minimal_mode_btn.setText("Minimal Mode")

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
            self.minimal_mode_btn.setText("Minimal Mode")
            self.is_minimal_mode = False

    def hide_non_essential_ui(self, hide):
        """Hide or show non-essential UI elements for minimal mode.

        Keeps only the transcript display (and its scroll-paused indicator)
        visible; everything else is chrome.
        """
        visible = not hide

        self.connection_bar.setVisible(visible)
        self.settings_panel.setVisible(visible)

        tp = self.transcript_panel
        tp.toolbar_widget.setVisible(visible)
        tp.action_row_widget.setVisible(visible)
        # Collapsible rows: restore per their toggle state, never force-show
        tp.advanced_filters_widget.setVisible(visible and self.show_filters_btn.isChecked())
        tp.display_options_widget.setVisible(visible and self.show_display_btn.isChecked())

        # Always hide status bar and menu bar in minimal mode
        if self.statusBar():
            self.statusBar().setVisible(visible)
        if self.menuBar():
            self.menuBar().setVisible(visible)
