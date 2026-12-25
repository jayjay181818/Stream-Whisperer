"""
MainWindow: Primary GUI interface for Stream Whisperer application.
Modern PySide6 interface with real-time transcript display and controls.
"""

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTextEdit, QLineEdit, QPushButton, QLabel, QStatusBar,
    QProgressBar,
    QSplitter, QMessageBox, QSlider
)
from PySide6.QtCore import QRect, Qt, QSettings, QPropertyAnimation, QEasingCurve, Signal, QObject, QThreadPool, QTimer, Slot
from PySide6.QtGui import QShortcut, QKeySequence, QColor, QTextCharFormat, QTextCursor
import datetime
import os
import re

from gui.style import (
    perf_bar_style, scroll_indicator_style, detached_stylesheet,
    caption_size_style, colored_line, non_english_color, tokens
)
from gui.panels import ConnectionBar, TranscriptPanel, SettingsPanel
from gui.panels.frameless import DragBar, FramelessResizer, reachable_geometry
from core.secret_store import SecretStore, SecretStoreError, SecretStoreUnavailable
from core.stream_source import build_proxy_url, check_proxy_connection, direct_url_proxy_problem
from core.whisper_options import model_note, model_problem

LOAD_EXIT_LIMIT_MS = 120_000  # longest a closed window waits for a model that is still loading

# For captions of unknown language. The first list holds words that other languages don't
# use, the second English words that some do ("was", "is", "in", "on", "for", "a").
_ENGLISH_ONLY_WORDS = frozenset("""
    the and you that this with they their there these those what which who why how when where would could
    should does did doesn't didn't don't isn't aren't wasn't won't can't couldn't wouldn't shouldn't haven't
    i'm i've i'll i'd you're you've you'll he's she's it's that's there's what's let's we're we've we'll
    they're they've your yours our his its from into about because been being were are has going gonna
    know think thank thanks really right very every everyone everything something nothing much many
    other now again good great need look looking make said got before through yes welcome
""".split())
_SHARED_ENGLISH_WORDS = frozenset("""
    a an i is it in on of or to be by at as so up us we he she me my no not do for but if was will have had
    can may might all one two him them back down off go like time day new her over want see come most more
    than then some any here out after while say get just people hello okay please
""".split())
# Common words of other languages that never stand alone in an English sentence.
_NOT_ENGLISH_WORDS = frozenset("""
    der das und ist nicht ich wir sie ein eine einen dem den mit auf auch aber haus
    het een niet ik zijn dat deze maar wij jij ook naar van voor de en
    que el los las una por para como pero con esta este muy porque
    le les des est et dans pour avec nous vous je il elle qui pas sur une du au ce cette mais
    che di della sono non anche questo questa perche gli nel
    nao voce isso uma os da na em
    och att det som jag inte har vi med til ikke jeg og er
    nie jest sie ale ve bir bu ang ng mga yung ini itu yang dan
""".split())


class _ProxyCheck(QObject):
    finished = Signal(bool)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        try:
            ok = check_proxy_connection(self.url)
        except Exception:
            # Do not pass library exceptions containing credentials to the UI.
            ok = False
        finally:
            self.url = None
        self.finished.emit(ok)


def _find_matches(display, text):
    """Qt cursor positions count UTF-16 units, including emoji in earlier captions."""
    matches = []
    if text:
        doc = display.document()
        cursor = doc.find(text)
        while not cursor.isNull():
            matches.append((cursor.selectionStart(), cursor.selectionEnd()))
            cursor = doc.find(text, cursor)
    return matches


def _show_matches(display, matches, current):
    # An extra selection is paint only. Never rewrite the caption's rich text.
    formats = []
    for color in (QColor(255, 255, 0, 180), QColor(255, 165, 0, 200)):
        fmt = QTextCharFormat()
        fmt.setBackground(color)
        fmt.setForeground(QColor("black"))
        formats.append(fmt)
    selections = []
    cursor = QTextCursor(display.document())
    for i, (start, end) in enumerate(matches):
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        selection = QTextEdit.ExtraSelection()
        selection.cursor = cursor
        selection.format = formats[int(i == current)]
        selections.append(selection)
    display.setExtraSelections(selections)
    if 0 <= current < len(selections):
        cursor = selections[current].cursor
        cursor.clearSelection()
        display.setTextCursor(cursor)
        display.ensureCursorVisible()


def _scroll_to_bottom(display):
    bar = display.verticalScrollBar()
    bar.setValue(bar.maximum())


def _at_bottom(display):
    bar = display.verticalScrollBar()
    return bar.maximum() - bar.value() <= 50


def _movable_html(display):
    """Captions as HTML without the display's own font, so they take on the font of where they go."""
    return re.sub(r'<body style="[^"]*">', "<body>", display.toHtml(), count=1)


def _append_caption(display, html):
    follow = _at_bottom(display)
    display.append(html)
    if follow:
        _scroll_to_bottom(display)


class DetachableTranscriptWindow(QMainWindow):
    """Detachable transcript window with transparency control"""

    closed = Signal()
    caption_size_stepped = Signal(int)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)
    
    def __init__(self, parent=None):
        super().__init__(None)  # No parent - completely independent window
        self.setWindowTitle("Stream Transcript - Detached")
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.FramelessWindowHint | 
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(360, 220)
        self.setGeometry(100, 100, 600, 400)
        
        # Create main widget and layout
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(8, 8, 8, 8)
        
        # Add draggable header area
        self.header_widget = DragBar()
        self.header_widget.setObjectName("draggable_header")
        self.header_widget.setToolTip("Drag to move. Drag an edge or corner to resize.")
        self.header_widget.setMinimumHeight(40)  # Bigger draggable area
        self.header_widget.setMaximumHeight(40)
        header_layout = QHBoxLayout(self.header_widget)
        header_layout.setContentsMargins(10, 8, 10, 8)
        
        # Empty header for clean look - just draggable space
        header_layout.addStretch()
        
        # Close button in header
        self.close_btn = QPushButton("✕")
        self.close_btn.setAccessibleName("Close overlay")
        self.close_btn.setFixedSize(26, 26)
        self.close_btn.setToolTip("Close detached window")
        self.close_btn.setCursor(Qt.CursorShape.ArrowCursor)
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
        self.search_input.setAccessibleName("Search captions")
        self.search_input.setPlaceholderText("Search transcripts…")
        self.search_input.textChanged.connect(self.on_search_changed)
        search_layout.addWidget(self.search_input)

        # Search controls
        self.search_prev_btn = QPushButton("↑")
        self.search_prev_btn.setAccessibleName("Previous match")
        self.search_prev_btn.setFixedSize(26, 26)
        self.search_prev_btn.setToolTip("Previous match")
        self.search_prev_btn.clicked.connect(self.search_previous)
        search_layout.addWidget(self.search_prev_btn)

        self.search_next_btn = QPushButton("↓")
        self.search_next_btn.setAccessibleName("Next match")
        self.search_next_btn.setFixedSize(26, 26)
        self.search_next_btn.setToolTip("Next match")
        self.search_next_btn.clicked.connect(self.search_next)
        search_layout.addWidget(self.search_next_btn)

        self.search_results_label = QLabel("0/0")
        self.search_results_label.setAccessibleName("Search results")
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
        self.search_animation.finished.connect(self._search_animation_finished)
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
        self.transparency_slider.setAccessibleName("Background opacity")
        self.transparency_slider.setRange(0, 100)
        self.transparency_slider.setValue(100)
        self.transparency_slider.valueChanged.connect(self.on_transparency_changed)
        controls_layout.addWidget(self.transparency_slider)
        
        self.transparency_label = QLabel("100%")
        controls_layout.addWidget(self.transparency_label)
        
        # Caption size
        self.caption_px = tokens.TRANSCRIPT_FONT_PX
        for text, step, name in (("A−", -2, "Smaller captions"), ("A+", 2, "Larger captions")):
            button = QPushButton(text)
            button.setFixedSize(36, 26)
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.clicked.connect(lambda _=False, step=step: self.caption_size_stepped.emit(step))
            controls_layout.addWidget(button)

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
        self.transcript_display.setAccessibleName("Captions")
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
        
        self.resizer = FramelessResizer(self, central_widget)

        # Initialize with full opacity styling
        self.on_transparency_changed(100)
        
    def on_transparency_changed(self, value):
        """Handle transparency slider changes - ONLY affects backgrounds, NOT text"""
        self.transparency_label.setText(f"{value}%")
        # Pure CSS transparency - NO setWindowOpacity to avoid affecting text
        self.setStyleSheet(detached_stylesheet(value, self.caption_px))

    def set_caption_px(self, pixels):
        follow = _at_bottom(self.transcript_display)
        self.caption_px = pixels
        self.on_transparency_changed(self.transparency_slider.value())
        if follow:
            _scroll_to_bottom(self.transcript_display)
        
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
        _append_caption(self.transcript_display, text)

    def _on_scroll_changed(self):
        self.scroll_indicator.setVisible(not _at_bottom(self.transcript_display))

    def clear_text(self):
        """Clear transcript display"""
        self.transcript_display.clear()
        
    def set_transcript_text(self, text):
        """Set the complete transcript text"""
        self.transcript_display.setHtml(text)
        if self.is_search_visible:
            self.on_search_changed(self.search_input.text())
    
    def toggle_search(self):
        """Animate from the current height, including when reversing mid-animation."""
        self.search_animation.stop()
        self.is_search_visible = not self.is_search_visible
        self.search_toggle_btn.setChecked(self.is_search_visible)
        self.search_animation.setStartValue(self.search_widget.maximumHeight())
        self.search_animation.setEndValue(35 if self.is_search_visible else 0)
        if not self.is_search_visible:
            self.clear_search_highlighting()
        self.search_animation.start()

    def _search_animation_finished(self):
        if self.is_search_visible:
            self.search_input.setFocus()
            self.on_search_changed(self.search_input.text())

    def on_search_changed(self, text):
        self.search_matches = _find_matches(self.transcript_display, text)
        total = len(self.search_matches)
        self.current_match_index = 0 if total else -1
        self.search_results_label.setText(f"1/{total}" if total else "0/0")
        self.scroll_to_current_match()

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
        _show_matches(self.transcript_display, self.search_matches if search_text else [],
                      self.current_match_index)

    def clear_search_highlighting(self):
        self.transcript_display.setExtraSelections([])

    def scroll_to_current_match(self):
        self.highlight_search_matches(self.search_input.text())

from .audio_worker import AudioWorker
from .model_manager import ModelManager
from .export_manager import ExportManager


class MainWindow(QMainWindow):
    """Main application window with transcript display and controls"""

    def __init__(self, *, settings=None):
        super().__init__()
        self.audio_worker = None
        self._stopping = False
        self._close_when_finished = False
        self._leaving = False  # already saved and hidden, waiting for a model load to end
        self._session_task = None
        self._export_offset = 0.0
        self._session_error = None
        self._save_warning = ""
        self._prior_save_warning = ""
        self._loading_settings = False
        self._proxy_check = None
        # Align with application identifiers set in gui_translator.py
        self.settings = settings if settings is not None else QSettings('StreamWhisperer', 'Stream Whisperer')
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
        self._setup_settings_saving()
        self.load_settings()
        self._apply_caption_size(self.settings.value('caption_font_px', tokens.TRANSCRIPT_FONT_PX, type=int))
        # Theme is now applied globally by theme_manager in gui_translator.py
        # Note: debug log connections are set when worker is created
    
    @property
    def detached_window(self):
        """Lazy initialization of detached window"""
        if self._detached_window is None:
            self._detached_window = DetachableTranscriptWindow()
            self._detached_window.attach_btn.clicked.connect(self.toggle_detach_transcript)
            self._detached_window.closed.connect(self._on_overlay_closed)
            transparency = self.settings.value('transparency', 100, type=int)
            self._detached_window.transparency_slider.setValue(transparency)
            self._detached_window.on_transparency_changed(transparency)
            self._detached_window.transparency_slider.valueChanged.connect(self._schedule_save)
            self._detached_window.set_caption_px(self.caption_px)
            self._detached_window.caption_size_stepped.connect(
                lambda step: self.set_caption_size(self.caption_px + step))
            geometry = self.settings.value('overlay_geometry')
            if isinstance(geometry, QRect) and geometry.isValid():
                self._detached_window.setGeometry(reachable_geometry(geometry))
        return self._detached_window

    def _apply_caption_size(self, pixels):
        smallest, largest = tokens.TRANSCRIPT_FONT_PX_RANGE
        self.caption_px = max(smallest, min(largest, pixels))
        follow = _at_bottom(self.transcript_display)
        self.transcript_display.setStyleSheet(caption_size_style(self.caption_px))
        if follow:
            _scroll_to_bottom(self.transcript_display)
        spin = self.transcript_panel.caption_size_spin
        spin.blockSignals(True)
        spin.setValue(self.caption_px)
        spin.blockSignals(False)
        if self._detached_window is not None:
            self._detached_window.set_caption_px(self.caption_px)

    def set_caption_size(self, pixels):
        """One caption size for the main transcript and the overlay, kept between runs."""
        self._apply_caption_size(pixels)
        self.settings.setValue('caption_font_px', self.caption_px)

    def _save_overlay_geometry(self):
        if self._detached_window is not None:
            self.settings.setValue('overlay_geometry', self._detached_window.geometry())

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

        # Minimal mode has no system frame to resize with
        self._minimal_resizer = FramelessResizer(self, central_widget, enabled=False)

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
        self.clear_bar = tp.clear_bar
        self.detach_btn = tp.detach_btn
        self.minimal_mode_btn = tp.minimal_mode_btn
        self.always_on_top_btn = tp.always_on_top_btn

        sp = self.settings_panel
        self.status_label = sp.status_label
        self.language_combo = sp.language_combo
        self.model_note_label = sp.model_note_label
        self.interval_spin = sp.interval_spin
        self.quality_combo = sp.quality_combo
        self.beam_spin = sp.beam_spin
        self.best_spin = sp.best_spin
        self.pause_cut_check = sp.pause_cut_check
        self.vad_check = sp.vad_check
        self.direct_url_check = sp.direct_url_check
        self.low_latency_check = sp.low_latency_check
        self.lock_language_check = sp.lock_language_check
        self.streaming_mode_check = sp.streaming_mode_check
        self.dual_processing_check = sp.dual_processing_check
        self.device_combo = sp.device_combo
        self.auto_reconnect_check = sp.auto_reconnect_check
        self.force_reconnect_btn = sp.force_reconnect_btn
        self.save_transcripts_check = sp.save_transcripts_check
        self.transcript_folder_input = sp.transcript_folder_input
        self.transcript_folder_btn = sp.transcript_folder_btn
        self.transcript_format_combo = sp.transcript_format_combo
        self.save_logs_check = sp.save_logs_check
        self._save_logs_caption = self.save_logs_check.text()
        self._save_logs_tip = self.save_logs_check.toolTip()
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
        self.clear_btn.clicked.connect(self.request_clear)
        self.transcript_panel.clear_cancel_btn.clicked.connect(self.clear_bar.hide)
        self.transcript_panel.clear_confirm_btn.clicked.connect(self._discard_transcript)
        self.detach_btn.clicked.connect(self.toggle_detach_transcript)
        self.transcript_panel.reattach_btn.clicked.connect(self.toggle_detach_transcript)
        self.minimal_mode_btn.clicked.connect(self.toggle_minimal_mode)
        self.transcript_panel.exit_minimal_btn.clicked.connect(self.exit_minimal_mode)
        self.always_on_top_btn.clicked.connect(self.toggle_always_on_top)

        # Display options
        self.transcript_panel.caption_size_spin.valueChanged.connect(self.set_caption_size)
        self.non_english_color_combo.currentTextChanged.connect(self.on_language_filter_changed)
        self.hide_english_check.toggled.connect(self.on_language_filter_changed)
        self.language_display_combo.currentTextChanged.connect(self.on_language_filter_changed)
        self.language_display_combo.currentTextChanged.connect(self._update_worker_dual_processing)
        self.dual_processing_check.toggled.connect(self._update_worker_dual_processing)

        # Reconnection settings
        self.auto_reconnect_check.toggled.connect(self.on_reconnect_settings_changed)
        self.force_reconnect_btn.clicked.connect(self.force_reconnect)

        # Auto-save settings
        self.save_transcripts_check.toggled.connect(self.on_auto_save_settings_changed)
        self.transcript_folder_input.editingFinished.connect(self.on_auto_save_settings_changed)
        self.transcript_format_combo.currentTextChanged.connect(self.on_auto_save_settings_changed)
        self.save_logs_check.toggled.connect(self.on_auto_save_settings_changed)
        self.log_folder_input.editingFinished.connect(self.on_auto_save_settings_changed)
        self.log_level_combo.currentTextChanged.connect(self.on_auto_save_settings_changed)
        self.transcript_folder_btn.clicked.connect(self.browse_transcript_folder)
        self.log_folder_btn.clicked.connect(self.browse_log_folder)

        # Proxy settings
        self.proxy_enabled_check.toggled.connect(self.on_proxy_enabled_changed)
        self.proxy_type_combo.currentTextChanged.connect(self.on_proxy_type_changed)
        self.proxy_host_input.textChanged.connect(self.update_proxy_status)
        self.proxy_username_input.textChanged.connect(self.update_proxy_status)
        self.proxy_password_input.textChanged.connect(self.update_proxy_status)
        self.proxy_port_spin.valueChanged.connect(self.update_proxy_status)
        self.proxy_test_btn.clicked.connect(self.test_proxy_connection)
        self.direct_url_check.toggled.connect(self.update_proxy_status)
        self.url_input.textChanged.connect(self.update_proxy_status)

        for control in (self.model_combo, self.task_combo, self.language_combo, self.quality_combo,
                        self.device_combo, self.proxy_type_combo):
            control.currentTextChanged.connect(self._next_session_hint)
        for control in (self.model_combo, self.task_combo, self.language_combo):
            control.currentTextChanged.connect(self._update_model_note)
        for control in (self.interval_spin, self.beam_spin, self.best_spin, self.proxy_port_spin):
            control.valueChanged.connect(self._next_session_hint)
        for control in (self.vad_check, self.direct_url_check, self.lock_language_check, self.low_latency_check,
                        self.streaming_mode_check, self.pause_cut_check, self.proxy_enabled_check):
            control.toggled.connect(self._next_session_hint)
        for control in (self.url_input, self.proxy_host_input, self.proxy_username_input, self.proxy_password_input):
            control.textEdited.connect(self._next_session_hint)

    def _update_model_note(self, *_):
        """Say what the chosen model can't do before the session starts."""
        model, _backend = self.model_manager.parse_model_selection(self.model_combo.currentText())
        task = self.task_combo.currentText()
        note = model_problem(model, task, self.language_combo.language()) or model_note(model, task) or ""
        self.model_note_label.setText(note)
        self.model_note_label.setVisible(bool(note))
        self.model_combo.setToolTip(note)

    def _next_session_hint(self, *_):
        if self.audio_worker is not None and not self._stopping:
            self.status_bar.showMessage("This change takes effect the next time you start a session.", 6000)

    def toggle_display_options(self):
        """Toggle the display-options row (colors, display mode, hide English)."""
        self.display_options_widget.setVisible(self.show_display_btn.isChecked())

    def _on_scroll_changed(self):
        self.scroll_indicator.setVisible(not _at_bottom(self.transcript_display))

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
        self.performance_bar.setAccessibleName("Performance score")
        self.performance_bar.setVisible(True)
        self.performance_bar.setRange(0, 100)
        self.performance_bar.setValue(100)
        self.performance_bar.setFixedWidth(100)
        self.performance_bar.setStyleSheet(perf_bar_style(100))
        self.performance_bar.setToolTip("Performance indicator: 100 = real-time, lower = falling behind")
        
        # Add performance bar to status bar
        self.status_bar.addPermanentWidget(QLabel("Performance:"))
        self.status_bar.addPermanentWidget(self.performance_bar)
        
        self.save_warning_label = QLabel("Auto-save failed — export to keep captions")
        self.save_warning_label.setStyleSheet(scroll_indicator_style())
        self.save_warning_label.hide()
        self.transcript_panel.layout().insertWidget(0, self.save_warning_label)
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
        else:
            self.clear_bar.hide()
        # In full mode, escape never closes the window

    def export_transcript(self):
        """Export current transcript data"""
        if not self.transcript_data:
            QMessageBox.information(self, "Export", "No transcript data to export")
            return

        # Get selected format
        format_selection = self.format_combo.currentText()
        format_type = self.export_manager.parse_format_selection(format_selection)

        return self.export_manager.export_transcript(self.transcript_data, format_type)

    def on_export_completed(self, file_path):
        """Handle successful export"""
        if self.audio_worker is None:
            self.on_save_warning("")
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
            'language': None if self.language_combo.language() == 'auto' else self.language_combo.language(),
            'interval': self.interval_spin.value(),
            'preferred_quality': self.quality_combo.currentText(),
            'beam_size': None if self.beam_spin.value() == 0 else self.beam_spin.value(),
            'best_of': self.best_spin.value(),
            'cut_at_pauses': self.pause_cut_check.isChecked(),
            'use_vad': self.vad_check.isChecked(),
            'direct_url': self.direct_url_check.isChecked(),
            'twitch_low_latency': self.low_latency_check.isChecked(),
            'lock_language': self.lock_language_check.isChecked(),
            'streaming_mode': self.streaming_mode_check.isChecked(),
            'enable_dual_processing': self._dual_processing_needed(),
            'device': self.device_combo.currentText() if hasattr(self, 'device_combo') else 'auto',
            'history_buffer_size': 0,  # Start with 0 for simplicity
        }

        # Add proxy configuration
        proxy_type = self.proxy_type_combo.currentText() if hasattr(self, 'proxy_type_combo') else 'None'
        if hasattr(self, 'proxy_enabled_check') and self.proxy_enabled_check.isChecked():
            # Pass on incomplete settings too. The worker refuses them instead of going direct.
            proxy_config = {
                'proxy_enabled': True,
                'proxy_type': proxy_type.lower(),
                'proxy_host': self.proxy_host_input.text().strip(),
                'proxy_port': self.proxy_port_spin.value(),
                'proxy_username': self.proxy_username_input.text().strip() or None,
                'proxy_password': self.proxy_password_input.text() or None,
            }
            config.update(proxy_config)
        else:
            config['proxy_enabled'] = False

        # Add auto-reconnection configuration
        if hasattr(self, 'auto_reconnect_check'):
            reconnect_config = {
                'auto_reconnect_enabled': self.auto_reconnect_check.isChecked(),
            }
            config.update(reconnect_config)
        else:
            # Default values if UI not yet initialized
            config.update({
                'auto_reconnect_enabled': True,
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
        """Only the finished handler can release an active session."""
        if self.audio_worker is not None or self._close_when_finished:
            return
        try:
            config = self.get_config()
            if not config["url"]:
                QMessageBox.warning(self, "Error", "Please enter a stream URL")
                return
            proxy_problem = self._proxy_problem()
            if proxy_problem:
                message, field = proxy_problem
                self.on_status_changed(f"Not connected. {message}")
                QMessageBox.warning(self, "Proxy Settings", (
                    f"{message}\n\nNothing was connected. To connect without a proxy, untick Enable Proxy."))
                self.settings_panel.show_proxy_field(field)
                return
            problem = model_problem(config["model"], config["task"], config["language"])
            if problem:
                QMessageBox.warning(self, "Model", problem)
                return
            self._prior_save_warning = self._save_warning
            self.save_logs_check.setText(self._save_logs_caption)
            self.save_logs_check.setToolTip(self._save_logs_tip)
            self._session_task = config["task"]
            # Manual exports include all sessions since Clear. Keep their timelines sequential.
            self._export_offset = (self.transcript_data[-1].get("end_seconds") or 0.0) if self.transcript_data else 0.0
            self._session_error = None
            self._stopping = False
            self.connect_btn.setEnabled(False)
            self.stop_btn.setEnabled(True)
            self.force_reconnect_btn.setEnabled(True)
            self.progress_bar.setVisible(True)
            self.progress_bar.setValue(0)
            self.audio_worker = AudioWorker(config)
            self.connect_worker_signals()
            self.audio_worker.start()
        except Exception as exc:
            self.on_error(f"Failed to start transcription: {exc}")
            if self.audio_worker is None or not self.audio_worker.isRunning():
                self._release_worker()
            else:
                self.stop_transcription()

    def stop_transcription(self):
        """Request cancellation without waiting on the GUI thread."""
        if self.audio_worker is None or self._stopping:
            return
        self._stopping = True
        self.stop_btn.setEnabled(False)
        self.force_reconnect_btn.setEnabled(False)
        self.on_status_changed("Stopping after the current operation…")
        self.audio_worker.stop_processing()

    @Slot()
    def _worker_finished(self):
        if self.audio_worker is not None and self.sender() is self.audio_worker:
            self._release_worker()

    def _release_worker(self):
        worker = self.audio_worker
        # Qt can emit finished before thread-local destructors have returned.
        if worker is not None and not worker.wait(0):
            QTimer.singleShot(20, self._release_worker)
            return
        self.audio_worker = None
        self._session_task = None
        self.connect_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.progress_bar.hide()
        self.force_reconnect_btn.setEnabled(bool(self._session_error))
        if self._session_error:
            self.on_status_changed(self._session_error)
        elif self._stopping:
            self.on_status_changed("Stopped")
        elif self.status_label.text().startswith(("Connecting", "Connected", "Waiting", "Reconnecting")):
            self.on_status_changed("Session ended")
        self._stopping = False
        if self._close_when_finished:
            self._close_when_finished = False
            if self._save_warning and not self._leaving:
                # Keep the unsaved captions available for a manual export.
                if self.is_minimal_mode:
                    self.exit_minimal_mode()
                self.on_status_changed("Auto-save failed. Export the transcript before closing.")
            else:
                self.close()

    @Slot(str)
    def on_log_warning(self, message):
        self.on_debug_log(message)
        self.status_bar.showMessage(message)
        self.save_logs_check.setToolTip(message)
        self.save_logs_check.setText("Save logs (write failed)")

    @Slot(str)
    def on_save_warning(self, message):
        if not message and self.audio_worker is not None:
            message = self._prior_save_warning
        self._save_warning = message
        self.save_warning_label.setToolTip(message)
        follow = _at_bottom(self.transcript_display)
        self.save_warning_label.setVisible(bool(message))
        if follow:
            self.transcript_panel.layout().activate()
            _scroll_to_bottom(self.transcript_display)
        if message:
            self.status_bar.showMessage(message)

    def connect_worker_signals(self):
        """Deliver all session events on the GUI thread, in emission order."""
        if self.audio_worker:
            self.audio_worker.finished.connect(self._worker_finished, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.save_warning.connect(self.on_save_warning, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.log_warning.connect(self.on_log_warning, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.transcript_ready.connect(self.on_transcript_ready, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.stream_status_changed.connect(self.on_status_changed, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.error_occurred.connect(self.on_error, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.model_loading_progress.connect(self.on_progress, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.performance_metrics.connect(self.on_performance_metrics, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.device_changed.connect(self.on_device_changed, Qt.ConnectionType.QueuedConnection)
            
            # Connect auto-reconnection signals
            self.audio_worker.connection_lost.connect(self.on_connection_lost, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.reconnection_attempt.connect(self.on_reconnection_attempt, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.reconnection_success.connect(self.on_reconnection_success, Qt.ConnectionType.QueuedConnection)
            self.audio_worker.reconnection_failed.connect(self.on_reconnection_failed, Qt.ConnectionType.QueuedConnection)
            # Connect debug log if Advanced tab is present
            if hasattr(self, 'debug_log_view'):
                self.audio_worker.debug_log.connect(self.on_debug_log, Qt.ConnectionType.QueuedConnection)
            # Twitch token status updates
            if hasattr(self, 'twitch_token_status'):
                self.audio_worker.twitch_status_changed.connect(self.on_twitch_status_changed, Qt.ConnectionType.QueuedConnection)

    @Slot(str, str, str, str, str, float, float, float)
    def on_transcript_ready(self, text, timestamp, language, original_text="", translated_text="",
                            confidence=-1.0, start_seconds=None, end_seconds=None):
        """Handle new transcript text (confidence is 0-1, or -1 when the backend has none)"""
        if text.strip():  # Only add non-empty transcripts
            # Create transcript entry with current task mode
            task_mode = self._session_task or self.task_combo.currentText()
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
                
            # Add timestamp object for time filtering
            entry['timestamp_obj'] = datetime.datetime.now()
            entry['confidence'] = confidence
            # Store all entries (including those that might be filtered out)
            self.all_transcript_entries.append(entry)

            # Check just the new entry against the filters instead of rebuilding the view
            if self._entry_passes_filters(entry):
                self.filtered_transcript_entries.append(entry)
                if self._should_display_entry(entry):
                    colored_text = self._render_entry(entry)
                    if self.is_transcript_detached:
                        self.detached_window.append_text(colored_text)
                    else:
                        _append_caption(self.transcript_display, colored_text)

            source = original_text or (text if task_mode == "transcribe" or language == "en" else "")
            self.transcript_data.append({
                "timestamp": timestamp, "language": language, "text": text,
                "original_text": source, "translated_text": entry.get("translated_text") or "",
                "confidence": confidence,
                "start_seconds": None if start_seconds is None else self._export_offset + start_seconds,
                "end_seconds": None if end_seconds is None else self._export_offset + end_seconds,
            })

    def get_colored_text(self, text, language):
        """Apply color formatting to text based on language"""
        color_name = self.non_english_color_combo.currentText()

        # Default selection, undetected language, or English: standard color
        if color_name == "Default" or not language or language.lower() == 'en':
            return colored_line(text, tokens.TRANSCRIPT_TEXT)

        return colored_line(text, non_english_color(color_name))

    def _seems_english(self, text):
        """
        Guess from the words alone, for captions whose language is unknown.

        Hiding a foreign caption is worse than showing an English one, so any doubt
        counts as not English.
        """
        words = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)*", text.lower().replace("\u2019", "'"))
        if any(not word.isascii() for word in words) or any(word in _NOT_ENGLISH_WORDS for word in words):
            return False
        # Require two different words that only English uses, and enough of them overall.
        if len(_ENGLISH_ONLY_WORDS.intersection(words)) < 2:
            return False
        english_count = sum(word in _ENGLISH_ONLY_WORDS or word in _SHARED_ENGLISH_WORDS for word in words)
        return english_count >= len(words) * 0.4

    def _is_native_english(self, entry):
        """Trust the detected or selected language. Guess from the text only without one."""
        language = (entry['language'] or '').strip().lower().replace('_', '-')
        if language not in ('', 'auto', 'none', 'unknown', 'und'):
            return language == 'english' or language.split('-')[0] == 'en'
        if entry.get('task_mode', 'transcribe') == 'translate':
            # The caption is English whatever was spoken. Only the original text can tell.
            return self._seems_english(entry.get('original_non_english_text') or '')
        return self._seems_english(entry['original_text'])

    def _should_display_entry(self, entry):
        """Determine if an entry should be displayed based on current filters"""
        return not (self.hide_english_check.isChecked() and self._is_native_english(entry))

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
        if self._loading_settings:
            return
        # Rebuild the entire transcript display based on current filters
        self._rebuild_transcript_display()
        
        # Save the new filter settings
        self.save_settings()

    def _render_entry(self, entry):
        """HTML line for an entry in the current display mode and colours."""
        return self.get_colored_text(self._format_display_text(entry), entry['language'])

    def _rebuild_transcript_display(self):
        """Rebuild the transcript display from all entries using the display options and filters"""
        # Clear both displays
        self.transcript_display.clear()
        if self._detached_window is not None:
            self._detached_window.clear_text()

        now = datetime.datetime.now()
        self.filtered_transcript_entries = [
            entry for entry in self.all_transcript_entries if self._entry_passes_filters(entry, now)
        ]
        for entry in self.filtered_transcript_entries:
            if self._should_display_entry(entry):
                colored_text = self._render_entry(entry)
                if self.is_transcript_detached:
                    self.detached_window.append_text(colored_text)
                else:
                    _append_caption(self.transcript_display, colored_text)

        if self.is_transcript_detached:
            overlay = self.detached_window
            overlay.on_search_changed(overlay.search_input.text() if overlay.is_search_visible else "")
        else:
            self.on_main_search_changed(self.main_search_input.text())

    @Slot(str)
    def on_status_changed(self, status):
        """Handle status updates"""
        if self._stopping and self.audio_worker is not None:
            status = "Stopping after the current operation…"
        self.status_label.setText(status)
        self.status_bar.showMessage(status)

    @Slot(str)
    def on_error(self, error_msg):
        """Report terminal failures. The worker owns retries and resource cleanup."""
        self._session_error = f"Error: {error_msg}"
        self.on_status_changed(self._session_error)
        self.on_debug_log(self._session_error)

    @Slot(int)
    def on_progress(self, value):
        self.progress_bar.setValue(value)

    @Slot()
    def on_connection_lost(self):
        if not self._stopping:
            self.on_status_changed("Connection lost")

    @Slot(int, int)
    def on_reconnection_attempt(self, attempt, max_attempts):
        if not self._stopping:
            self.force_reconnect_btn.setEnabled(True)
            self.on_status_changed(f"Reconnecting (attempt {attempt})…")

    @Slot()
    def on_reconnection_success(self):
        if not self._stopping:
            self.force_reconnect_btn.setEnabled(True)
            self.on_status_changed("Reconnected")

    @Slot(str)
    def on_reconnection_failed(self, error_msg):
        self._session_error = error_msg
        self.on_status_changed(error_msg)

    @Slot(dict)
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
    
    @Slot(str)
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
        self.main_search_matches = _find_matches(self.transcript_display, text)
        total = len(self.main_search_matches)
        self.main_current_match_index = 0 if total else -1
        self.main_search_results_label.setText(f"1/{total}" if total else "0/0")
        self.scroll_to_main_match()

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
        _show_matches(self.transcript_display, self.main_search_matches if search_text else [],
                      self.main_current_match_index)

    def clear_main_search_highlighting(self):
        self.transcript_display.setExtraSelections([])

    def scroll_to_main_match(self):
        self.highlight_main_search_matches(self.main_search_input.text())

    def toggle_advanced_filters(self):
        panel = self.advanced_filters_widget
        if not hasattr(self, "filter_animation"):
            self.filter_animation = QPropertyAnimation(panel, b"maximumHeight", self)
            self.filter_animation.setDuration(250)
            self.filter_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            self.filter_animation.finished.connect(self._filters_animation_finished)
        self.filter_animation.stop()
        self.filter_animation.setStartValue(0 if panel.isHidden() else panel.height())
        self.filter_animation.setEndValue(panel.sizeHint().height() if self.show_filters_btn.isChecked() else 0)
        panel.show()
        self.filter_animation.start()

    def _filters_animation_finished(self):
        visible = self.show_filters_btn.isChecked() and not self.is_minimal_mode
        self.advanced_filters_widget.setVisible(visible)

    def apply_filters(self):
        """Re-render the transcript after a filter-bar change"""
        self._rebuild_transcript_display()

    def _entry_passes_filters(self, entry, now=None):
        """Whether an entry passes the time, language, confidence and keyword filters"""
        time_filter = self.time_filter_combo.currentText()
        minutes = {
            "Last 5min": 5, "Last 10min": 10, "Last 30min": 30,
            "Last 1hr": 60, "Last 2hr": 120
        }.get(time_filter)
        if minutes:
            cutoff = (now or datetime.datetime.now()) - datetime.timedelta(minutes=minutes)
            if entry.get('timestamp_obj', cutoff) < cutoff:
                return False

        language_filter = self.language_filter_combo.currentText()
        is_english = (entry.get('language') or 'en').startswith('en')
        if language_filter == "Detected Language" and not entry.get("language"):
            return False
        if language_filter == "English Only" and not is_english:
            return False
        if language_filter == "Non-English Only" and is_english:
            return False

        threshold = {
            "High (>90%)": 0.9, "Medium (>70%)": 0.7,
            "Low (>50%)": 0.5, "Very Low (>30%)": 0.3
        }.get(self.confidence_filter_combo.currentText())
        # Entries without a confidence (backend doesn't report one) are kept
        confidence = entry.get('confidence', -1.0)
        if threshold and confidence >= 0 and confidence < threshold:
            return False

        contains_text = self.contains_filter_input.text().strip()
        keywords = [kw.strip().lower() for kw in contains_text.split(',') if kw.strip()]
        if keywords:
            haystack = " ".join(
                entry.get(key) or "" for key in
                ('original_text', 'translated_text', 'original_non_english_text')
            ).lower()
            if not any(keyword in haystack for keyword in keywords):
                return False

        return True

    def clear_all_filters(self):
        """Clear all active filters"""
        self.time_filter_combo.setCurrentText("All Time")
        self.language_filter_combo.setCurrentText("All Languages")
        self.confidence_filter_combo.setCurrentText("All")
        self.contains_filter_input.clear()
        self.main_search_input.clear()
        self._rebuild_transcript_display()
    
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
    

    def on_reconnect_settings_changed(self):
        """Handle changes to reconnection settings"""
        # Update the worker settings if it's running
        if self.audio_worker and self.audio_worker.isRunning():
            self.audio_worker.enable_auto_reconnect(self.auto_reconnect_check.isChecked())
    
    def force_reconnect(self):
        if self._stopping or self._close_when_finished:
            return
        if self.audio_worker is None:
            self.start_transcription()
        elif self.audio_worker.isRunning():
            self.status_bar.showMessage("Reconnecting now…")
            self.audio_worker.force_reconnect()

    def browse_transcript_folder(self):
        """Browse for transcript save folder"""
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, "Select Transcript Save Folder", 
            self.transcript_folder_input.text()
        )
        if folder:
            self.transcript_folder_input.setText(folder)
            self.save_settings()
    
    def browse_log_folder(self):
        """Browse for log save folder"""
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, "Select Log Save Folder", 
            self.log_folder_input.text()
        )
        if folder:
            self.log_folder_input.setText(folder)
            self.save_settings()
    
    def on_auto_save_settings_changed(self):
        # The save manager creates the selected directory when the session starts.
        # Merely restoring or editing a path must never create a directory.
        self.save_settings()
        self._next_session_hint()

    def _can_discard_transcript(self):
        if not self._save_warning or not self.transcript_data:
            return True
        button = QMessageBox.StandardButton
        choice = QMessageBox.warning(
            self, "Unsaved captions",
            "Auto-save failed. Save the current transcript before discarding it?",
            button.Save | button.Discard | button.Cancel, button.Cancel,
        )
        if choice == button.Save:
            count = len(self.transcript_data)
            return self.export_transcript() and len(self.transcript_data) == count
        return choice == button.Discard

    def request_clear(self):
        """Ask in the window before erasing captions. A dialog would block a live session."""
        if not self.transcript_data and not self.all_transcript_entries:
            self._discard_transcript()
            return
        self.transcript_panel.clear_question_label.setText(
            "Auto-save failed, so these captions are not in a file. Export them first, or clear them anyway?"
            if self._save_warning else "Clear all captions? You can't undo this."
        )
        self.clear_bar.show()
        self.transcript_panel.clear_cancel_btn.setFocus()

    def clear_transcript(self):
        """Clear transcript display"""
        if self._can_discard_transcript():
            self._discard_transcript()

    def _discard_transcript(self):
        self.clear_bar.hide()
        # Clear main transcript display
        self.transcript_display.clear()
        # Clear detached window if it exists
        if self._detached_window is not None:
            self._detached_window.clear_text()
        # Clear transcript data
        self.transcript_data.clear()
        self._prior_save_warning = ""
        if self.audio_worker is None:
            self.on_save_warning("")
        self._export_offset = 0.0
        # Clear all entries storage
        self.all_transcript_entries.clear()
        # Clear filtered entries
        self.filtered_transcript_entries.clear()
        self.on_main_search_changed("")
        if self._detached_window is not None:
            self._detached_window.on_search_changed("")
        
        
    def _on_overlay_closed(self):
        if self.is_transcript_detached:
            self.toggle_detach_transcript()

    def toggle_detach_transcript(self):
        """Toggle between attached and detached transcript window"""
        if self.is_transcript_detached:
            # Attach: copy content back and hide detached window
            content = _movable_html(self.detached_window.transcript_display)
            self.transcript_display.setHtml(content)
            self._save_overlay_geometry()
            self.detached_window.hide()
            self.transcript_panel.detached_notice.hide()
            self.transcript_display.show()
            self.on_main_search_changed(self.main_search_input.text())
            _scroll_to_bottom(self.transcript_display)
            
            self.detach_btn.setText("Detach")
            self.detach_btn.setToolTip("Detach transcript to a separate transparent window")
            self.is_transcript_detached = False
        else:
            # Detach: copy content to detached window and hide main
            content = _movable_html(self.transcript_display)
            self.detached_window.set_transcript_text(content)
            self.detached_window.show()
            self.detached_window.raise_()
            _scroll_to_bottom(self.detached_window.transcript_display)
            self.transcript_display.hide()
            self.scroll_indicator.hide()
            self.transcript_panel.detached_notice.show()

            self.detach_btn.setText("Attach")
            self.detach_btn.setToolTip("Attach transcript back to main window")
            self.is_transcript_detached = True

    def _setup_settings_saving(self):
        """Save shortly after any change, so a crash doesn't lose it."""
        self._secret_store = SecretStore()
        self._secret_fields = {
            'proxy_password': ("proxy password", self.proxy_password_input),
            'twitch_auth_token': ("Twitch token", self.twitch_token_input),
        }
        self._handled_secrets = {}  # field text already loaded, stored, or tried
        self._secret_problems = {}  # key -> message for the user
        self._unsaved_secrets = set()  # the user's changes that the store refused
        self._secret_notice = QLabel()
        self._secret_notice.setVisible(False)
        self._secret_notice.setMinimumWidth(1)  # long text must not widen the window
        self.status_bar.addPermanentWidget(self._secret_notice)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(1000)
        self._save_timer.timeout.connect(self.save_settings)
        for combo in (self.model_combo, self.language_combo, self.task_combo, self.quality_combo, self.device_combo,
                      self.proxy_type_combo, self.transcript_format_combo, self.log_level_combo,
                      self.non_english_color_combo, self.language_display_combo):
            combo.currentTextChanged.connect(self._schedule_save)
        for spin in (self.interval_spin, self.beam_spin, self.best_spin, self.proxy_port_spin):
            spin.valueChanged.connect(self._schedule_save)
        for button in (self.vad_check, self.direct_url_check, self.proxy_enabled_check, self.always_on_top_btn,
                       self.save_transcripts_check, self.save_logs_check, self.hide_english_check,
                       self.auto_reconnect_check, self.dual_processing_check, self.low_latency_check,
                       self.lock_language_check, self.streaming_mode_check, self.pause_cut_check):
            button.toggled.connect(self._schedule_save)
        for field in (self.url_input, self.proxy_host_input, self.proxy_username_input, self.proxy_password_input,
                      self.twitch_token_input, self.transcript_folder_input, self.log_folder_input):
            field.textChanged.connect(self._schedule_save)

    def _schedule_save(self, *_):
        if not self._loading_settings:
            self._save_timer.start()

    def _load_secret(self, key):
        """Fill in a secret, moving a plain-text value from older versions to the credential store."""
        name, field = self._secret_fields[key]
        old_value = self.settings.value(key, '', type=str)
        value = old_value
        try:
            if old_value:
                self._secret_store.set(key, old_value)  # verified by reading it back
                self._forget_plain_text(key, stored=True)
            else:
                value = self._secret_store.get(key) or ''
                if self.settings.contains(key):
                    self.settings.remove(key)
        except SecretStoreError as exc:
            if old_value:
                self._secret_problems[key] = self._still_plain_text(name, exc)
            elif self.settings.value(f'{key}_stored', False, type=bool):
                self._secret_problems[key] = (
                    f"Your saved {name} could not be loaded, because {exc}. Enter it again to use it now.")
        field.setText(value)
        self._handled_secrets[key] = value

    @staticmethod
    def _still_plain_text(name, exc):
        return (f"Your {name} is still saved as plain text in this app's settings, because {exc}. "
                "It still works, and the move is tried again at the next start.")

    def _forget_plain_text(self, key, *, stored):
        """Drop the plain-text value. The flag only says that a secret should exist."""
        if stored:
            self.settings.setValue(f'{key}_stored', True)
        else:
            self.settings.remove(f'{key}_stored')
        self.settings.remove(key)
        self.settings.sync()

    def _save_secrets(self, retry=False):
        """Update the credential store for secrets that changed. Never writes them to settings."""
        for key, (name, field) in self._secret_fields.items():
            value = field.text()
            if value == self._handled_secrets.get(key) and not (retry and key in self._unsaved_secrets):
                continue
            self._handled_secrets[key] = value
            try:
                if value:
                    self._secret_store.set(key, value)
                    self._forget_plain_text(key, stored=True)
                else:
                    self.settings.remove(key)  # Cleared by the user, so it goes even if the store fails.
                    self._secret_store.delete(key)
                    self._forget_plain_text(key, stored=False)
                self._secret_problems.pop(key, None)
                self._unsaved_secrets.discard(key)
            except SecretStoreError as exc:
                self._unsaved_secrets.add(key)
                if value and value == self.settings.value(key, '', type=str):
                    self._secret_problems[key] = self._still_plain_text(name, exc)
                elif value:
                    self._secret_problems[key] = (
                        f"Your {name} was not saved, because {exc}. It works until you close the app.")
                elif (isinstance(exc, SecretStoreUnavailable)
                      and not self.settings.value(f'{key}_stored', False, type=bool)):
                    self._secret_problems.pop(key, None)  # It was never in the credential store.
                    self._unsaved_secrets.discard(key)
                else:
                    self._secret_problems[key] = f"Your saved {name} could not be deleted, because {exc}."
        self._show_secret_problems()

    def _show_secret_problems(self):
        text = "\n".join(self._secret_problems.values())
        if text == self._secret_notice.toolTip():
            return
        names = " and ".join(self._secret_fields[key][0] for key in self._secret_problems)
        self._secret_notice.setText(f"⚠ Problem with {names} (hover for details)" if names else "")
        self._secret_notice.setToolTip(text)
        self._secret_notice.setVisible(bool(text))
        if text:
            self.status_bar.showMessage(text.replace("\n", " "), 20000)

    def load_settings(self):
        """Restoring a widget can synchronously trigger a save of all the others."""
        self._loading_settings = True
        try:
            self._restore_settings()
        finally:
            self._loading_settings = False
        self._show_secret_problems()

    def _restore_settings(self):
        self.url_input.setText(self.settings.value('url', ''))
        self.model_combo.setCurrentText(self.settings.value('model', 'small'))
        self.language_combo.set_language(self.settings.value('language', 'auto'))

        self.task_combo.setCurrentText(self.settings.value("task", self.task_combo.currentText()))
        self.interval_spin.setValue(self.settings.value("interval", self.interval_spin.value(), type=int))
        self.quality_combo.setCurrentText(self.settings.value("preferred_quality", self.quality_combo.currentText()))
        self.beam_spin.setValue(self.settings.value("beam_size", self.beam_spin.value(), type=int))
        self.best_spin.setValue(self.settings.value("best_of", self.best_spin.value(), type=int))
        self.vad_check.setChecked(self.settings.value("use_vad", True, type=bool))
        self.direct_url_check.setChecked(self.settings.value("direct_url", False, type=bool))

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
            self.proxy_port_spin.setValue(self._saved_proxy_port())
            self.proxy_username_input.setText(self.settings.value('proxy_username', ''))
            self._load_secret('proxy_password')

            # Update proxy status after loading settings
            self.on_proxy_enabled_changed(self.proxy_enabled_check.isChecked())

        # Load Twitch auth token
        if hasattr(self, 'twitch_token_input'):
            self._load_secret('twitch_auth_token')

        # Overlay transparency is restored when the detached window is first created

        if hasattr(self, 'always_on_top_btn'):
            always_on_top = self.settings.value('always_on_top', False, type=bool)
            self.always_on_top_btn.setChecked(always_on_top)
            if always_on_top:
                self.toggle_always_on_top(always_on_top)

        # Load auto-reconnection settings
        if hasattr(self, 'auto_reconnect_check'):
            self.auto_reconnect_check.setChecked(self.settings.value('auto_reconnect_enabled', True, type=bool))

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
        if hasattr(self, 'low_latency_check'):
            self.low_latency_check.setChecked(self.settings.value('twitch_low_latency', True, type=bool))
        if hasattr(self, 'lock_language_check'):
            self.lock_language_check.setChecked(self.settings.value('lock_language', False, type=bool))
        if hasattr(self, 'streaming_mode_check'):
            self.streaming_mode_check.setChecked(self.settings.value('streaming_mode', False, type=bool))
        if hasattr(self, 'pause_cut_check'):
            self.pause_cut_check.setChecked(self.settings.value('cut_at_pauses', True, type=bool))
        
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
        if self._loading_settings:
            return
        self._save_timer.stop()
        self.settings.setValue('url', self.url_input.text())
        self.settings.setValue('model', self.model_combo.currentText())
        self.settings.setValue('language', self.language_combo.language())

        self.settings.setValue("task", self.task_combo.currentText())
        self.settings.setValue("interval", self.interval_spin.value())
        self.settings.setValue("preferred_quality", self.quality_combo.currentText())
        self.settings.setValue("beam_size", self.beam_spin.value())
        self.settings.setValue("best_of", self.best_spin.value())
        self.settings.setValue("use_vad", self.vad_check.isChecked())
        self.settings.setValue("direct_url", self.direct_url_check.isChecked())

        # Save proxy settings
        if hasattr(self, 'proxy_enabled_check'):
            self.settings.setValue('proxy_enabled', self.proxy_enabled_check.isChecked())
            self.settings.setValue('proxy_type', self.proxy_type_combo.currentText())
            self.settings.setValue('proxy_host', self.proxy_host_input.text())
            self.settings.setValue('proxy_port', self.proxy_port_spin.value())
            self.settings.setValue('proxy_username', self.proxy_username_input.text())

        # Save overlay settings
        if self._detached_window is not None:
            self.settings.setValue('transparency', self._detached_window.transparency_slider.value())
            self._save_overlay_geometry()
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
            for legacy_key in ('max_reconnect_attempts', 'reconnect_delay', 'exponential_backoff'):
                self.settings.remove(legacy_key)  # settings from before the fixed retry policy

        # Save device preference
        if hasattr(self, 'device_combo'):
            self.settings.setValue('device', self.device_combo.currentText())
        
        # Save dual processing preference
        if hasattr(self, 'dual_processing_check'):
            self.settings.setValue('enable_dual_processing', self.dual_processing_check.isChecked())
        if hasattr(self, 'low_latency_check'):
            self.settings.setValue('twitch_low_latency', self.low_latency_check.isChecked())
        if hasattr(self, 'lock_language_check'):
            self.settings.setValue('lock_language', self.lock_language_check.isChecked())
        if hasattr(self, 'streaming_mode_check'):
            self.settings.setValue('streaming_mode', self.streaming_mode_check.isChecked())
        if hasattr(self, 'pause_cut_check'):
            self.settings.setValue('cut_at_pauses', self.pause_cut_check.isChecked())
        self.settings.sync()
        self._save_secrets()

    def closeEvent(self, event):
        """Keep this window and its worker alive until pending saves are complete."""
        if self.audio_worker is not None:
            event.ignore()
            if self.audio_worker.loading_model and not self._leaving:
                # A model under construction can't be interrupted safely. Save and leave the
                # screen now, and exit when it finishes.
                if not self._can_discard_transcript():
                    return
                self._save_before_closing()
                self._leaving = True
                self.hide()
                if self._detached_window is not None:
                    self._detached_window.hide()
                # Nothing is left to save, so don't stay hidden forever behind a stuck driver.
                QTimer.singleShot(LOAD_EXIT_LIMIT_MS, self, lambda: os._exit(0))
                if self.audio_worker is None:  # the session ended while a question was open
                    QTimer.singleShot(0, self, self.close)
                    return
            self._close_when_finished = True
            self.stop_transcription()
            return
        if not self._leaving:
            if not self._can_discard_transcript():
                event.ignore()
                return
            self._save_before_closing()
        self.is_transcript_detached = False
        if self._detached_window is not None:
            self._detached_window.close()
        super().closeEvent(event)
        if self._leaving and QApplication.quitOnLastWindowClosed():
            # Qt doesn't count closing an already hidden window as closing the last one.
            QApplication.exit(0)

    def _save_before_closing(self):
        already_shown = self._secret_notice.toolTip()
        self.save_settings()
        self._save_secrets(retry=True)
        if self._secret_problems and self._secret_notice.toolTip() != already_shown:
            # The status bar is about to disappear, so this is the last chance to say it.
            QMessageBox.warning(self, "Not saved", self._secret_notice.toolTip())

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

    def _saved_proxy_port(self):
        """Return 0 (not set) for a damaged value instead of the nearest valid port."""
        try:
            port = int(self.settings.value('proxy_port', 8080))
        except (TypeError, ValueError):
            return 0
        return port if 1 <= port <= 65535 else 0

    def _proxy_problem(self):
        """Return (message, field to fix) if the enabled proxy can't be used, or None."""
        if not self.proxy_enabled_check.isChecked():
            return None
        proxy_type = self.proxy_type_combo.currentText()
        host = self.proxy_host_input.text().strip()
        if proxy_type == 'None':
            return "The proxy is enabled but has no type. Choose a proxy type.", self.proxy_type_combo
        if not host:
            return "The proxy is enabled but has no host. Enter the proxy host.", self.proxy_host_input
        if not self.proxy_port_spin.hasAcceptableInput() or not self.proxy_port_spin.value():
            return ("The proxy is enabled but has no port. Enter a proxy port between 1 and 65535.",
                    self.proxy_port_spin)
        try:
            build_proxy_url(proxy_type, host, self.proxy_port_spin.value())
        except ValueError as exc:
            return f"The proxy settings are not valid. {exc}.", self.proxy_host_input
        if self.direct_url_check.isChecked():
            url = self.url_input.text().strip()
            problem = direct_url_proxy_problem(url, proxy_type)
            if problem:
                # Another proxy type only helps if the address itself can use a proxy.
                return problem, self.url_input if direct_url_proxy_problem(url, 'http') else self.proxy_type_combo
        return None

    def update_proxy_status(self):
        """Update proxy status label based on current settings"""
        if not hasattr(self, 'proxy_enabled_check'):
            return

        self._proxy_check = None  # Ignore results for a previous configuration.
        enabled = self.proxy_enabled_check.isChecked()
        self.proxy_test_btn.setEnabled(enabled)
        proxy_type = self.proxy_type_combo.currentText() if hasattr(self, 'proxy_type_combo') else 'None'

        if not enabled:
            self.proxy_status_label.setText("Proxy: Disabled")
            return
        problem = self._proxy_problem()
        if problem:
            self.proxy_status_label.setText(f"Proxy: {problem[0]}")
        else:
            host = self.proxy_host_input.text().strip()
            self.proxy_status_label.setText(f"Proxy: {proxy_type} - {host}:{self.proxy_port_spin.value()}")

    @Slot(str)
    def on_debug_log(self, message: str):
        """Append debug message to the Advanced tab log window"""
        try:
            if hasattr(self, 'debug_log_view'):
                self.debug_log_view.append(message)
        except Exception:
            pass

    @Slot(str)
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
        proxy_password = self.proxy_password_input.text()

        try:
            proxy_url = build_proxy_url(proxy_type, proxy_host, proxy_port, proxy_username, proxy_password)
        except ValueError as exc:
            QMessageBox.warning(self, "Proxy Test", str(exc))
            return

        self.proxy_status_label.setText("Proxy: Testing connection...")
        self.proxy_test_btn.setEnabled(False)

        self._proxy_check = _ProxyCheck(proxy_url)
        self._proxy_check.finished.connect(self._on_proxy_checked)
        QThreadPool.globalInstance().start(self._proxy_check.run)

    def _on_proxy_checked(self, ok):
        if self._proxy_check is None or self.sender() is not self._proxy_check:
            return
        self._proxy_check = None
        self.proxy_test_btn.setEnabled(True)
        message = "Connection successful" if ok else "Connection failed. Check the address and credentials."
        self.proxy_status_label.setText("Proxy: " + message)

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
        # Both are overlays: with the captions detached, this window would have nothing to show.
        if self.is_transcript_detached:
            self.toggle_detach_transcript()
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
                        Qt.WindowType.Window)

            self.setWindowFlags(new_flags)
            self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, True)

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
            self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, True)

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
        tp.minimal_bar.setVisible(hide)
        # The full window's minimum is far larger than an overlay should have to be
        tp.setMinimumWidth(280 if hide else 400)
        self.setMinimumSize(*((320, 200) if hide else (720, 550)))
        self._minimal_resizer.set_enabled(hide)
        tp.toolbar_widget.setVisible(visible)
        tp.action_row_widget.setVisible(visible)
        tp.clear_bar.hide()
        # Collapsible rows: restore per their toggle state, never force-show
        tp.advanced_filters_widget.setVisible(visible and self.show_filters_btn.isChecked())
        tp.display_options_widget.setVisible(visible and self.show_display_btn.isChecked())

        # Always hide status bar and menu bar in minimal mode
        if self.statusBar():
            self.statusBar().setVisible(visible)
        if self.menuBar():
            self.menuBar().setVisible(visible)
