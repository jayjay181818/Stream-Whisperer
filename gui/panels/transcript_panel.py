"""Transcript panel: search/filter toolbar, transcript display, action row."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel,
    QComboBox, QCheckBox, QSpinBox, QTextEdit, QToolButton, QSizePolicy
)
from PySide6.QtCore import Qt

from gui.style import scroll_indicator_style, tokens
from .frameless import DragBar


class TranscriptPanel(QWidget):
    """Left-hand hero panel.

    Dumb widget: builds controls and exposes them as attributes. All signal
    wiring and behavior stay in MainWindow. ``toolbar_widget`` and
    ``action_row_widget`` exist so minimal mode can hide the chrome while
    keeping the transcript visible.
    """

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        # --- Drag strip with a way out, shown only in minimal mode ---
        self.minimal_bar = DragBar()
        self.minimal_bar.setObjectName("minimalBar")
        self.minimal_bar.setVisible(False)
        strip = QHBoxLayout(self.minimal_bar)
        strip.setContentsMargins(12, 4, 4, 4)
        strip.addWidget(QLabel("Drag here to move"))
        strip.addStretch()
        self.exit_minimal_btn = QPushButton("Exit Minimal Mode")
        self.exit_minimal_btn.setCursor(Qt.CursorShape.ArrowCursor)
        self.exit_minimal_btn.setToolTip("Back to the full window (Escape or Ctrl+M)")
        strip.addWidget(self.exit_minimal_btn)
        layout.addWidget(self.minimal_bar)

        # --- Toolbar: search + primary filters + toggles ---
        self.toolbar_widget = QWidget()
        toolbar = QHBoxLayout(self.toolbar_widget)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(6)

        self.main_search_input = QLineEdit()
        self.main_search_input.setAccessibleName("Search captions")
        self.main_search_input.setPlaceholderText("Search transcripts…  (Ctrl+F)")
        self.main_search_input.setFixedHeight(30)
        toolbar.addWidget(self.main_search_input, 1)

        self.main_search_prev_btn = QToolButton()
        self.main_search_prev_btn.setAccessibleName("Previous match")
        self.main_search_prev_btn.setText("↑")
        self.main_search_prev_btn.setAutoRaise(True)
        self.main_search_prev_btn.setFixedSize(28, 28)
        self.main_search_prev_btn.setToolTip("Previous match (Shift+F3)")
        toolbar.addWidget(self.main_search_prev_btn)

        self.main_search_next_btn = QToolButton()
        self.main_search_next_btn.setAccessibleName("Next match")
        self.main_search_next_btn.setText("↓")
        self.main_search_next_btn.setAutoRaise(True)
        self.main_search_next_btn.setFixedSize(28, 28)
        self.main_search_next_btn.setToolTip("Next match (F3)")
        toolbar.addWidget(self.main_search_next_btn)

        self.main_search_results_label = QLabel("0/0")
        self.main_search_results_label.setAccessibleName("Search results")
        self.main_search_results_label.setMinimumWidth(40)
        toolbar.addWidget(self.main_search_results_label)

        self.time_filter_combo = QComboBox()
        self.time_filter_combo.setAccessibleName("Filter by time")
        self.time_filter_combo.addItems([
            "All Time", "Last 5min", "Last 10min", "Last 30min", "Last 1hr", "Last 2hr"
        ])
        self.time_filter_combo.setToolTip("Filter by time range")
        self.time_filter_combo.setFixedHeight(30)
        toolbar.addWidget(self.time_filter_combo)

        self.language_filter_combo = QComboBox()
        self.language_filter_combo.setAccessibleName("Filter by language")
        self.language_filter_combo.addItems([
            "All Languages", "English Only", "Non-English Only", "Detected Language"
        ])
        self.language_filter_combo.setToolTip("Filter by language")
        self.language_filter_combo.setFixedHeight(30)
        toolbar.addWidget(self.language_filter_combo)

        self.show_filters_btn = QToolButton()
        self.show_filters_btn.setAccessibleName("Advanced filters")
        self.show_filters_btn.setText("⚙")
        self.show_filters_btn.setAutoRaise(True)
        self.show_filters_btn.setFixedSize(28, 28)
        self.show_filters_btn.setToolTip("Toggle advanced filters")
        self.show_filters_btn.setCheckable(True)
        toolbar.addWidget(self.show_filters_btn)

        self.show_display_btn = QToolButton()
        self.show_display_btn.setAccessibleName("Display options")
        self.show_display_btn.setText("✦")
        self.show_display_btn.setAutoRaise(True)
        self.show_display_btn.setFixedSize(28, 28)
        self.show_display_btn.setToolTip("Toggle display options (colors, display mode)")
        self.show_display_btn.setCheckable(True)
        toolbar.addWidget(self.show_display_btn)

        layout.addWidget(self.toolbar_widget)

        # --- Advanced filters row (collapsed by default) ---
        self.advanced_filters_widget = QWidget()
        self.advanced_filters_widget.setVisible(False)
        advanced = QHBoxLayout(self.advanced_filters_widget)
        advanced.setContentsMargins(0, 0, 0, 0)
        advanced.setSpacing(6)

        advanced.addWidget(QLabel("Confidence:"))
        self.confidence_filter_combo = QComboBox()
        self.confidence_filter_combo.setAccessibleName("Filter by confidence")
        self.confidence_filter_combo.addItems([
            "All", "High (>90%)", "Medium (>70%)", "Low (>50%)", "Very Low (>30%)"
        ])
        self.confidence_filter_combo.setToolTip("Filter by confidence level")
        advanced.addWidget(self.confidence_filter_combo)

        advanced.addWidget(QLabel("Contains:"))
        self.contains_filter_input = QLineEdit()
        self.contains_filter_input.setAccessibleName("Filter by keywords")
        self.contains_filter_input.setPlaceholderText("Keywords (comma separated)")
        self.contains_filter_input.setMaximumWidth(200)
        advanced.addWidget(self.contains_filter_input)

        self.clear_filters_btn = QPushButton("Clear Filters")
        advanced.addWidget(self.clear_filters_btn)

        advanced.addStretch()
        layout.addWidget(self.advanced_filters_widget)

        # --- Display options row (collapsed by default) ---
        self.display_options_widget = QWidget()
        self.display_options_widget.setVisible(False)
        display = QHBoxLayout(self.display_options_widget)
        display.setContentsMargins(0, 0, 0, 0)
        display.setSpacing(6)

        self.caption_size_spin = QSpinBox()
        self.caption_size_spin.setAccessibleName("Caption text size")
        self.caption_size_spin.setToolTip("Caption text size here and in the overlay")
        self.caption_size_spin.setRange(*tokens.TRANSCRIPT_FONT_PX_RANGE)
        self.caption_size_spin.setValue(tokens.TRANSCRIPT_FONT_PX)
        self.caption_size_spin.setPrefix("Text: ")
        self.caption_size_spin.setSuffix(" px")
        self.caption_size_spin.setFixedWidth(108)
        display.addWidget(self.caption_size_spin)

        display.addWidget(QLabel("Non-English Color:"))
        self.non_english_color_combo = QComboBox()
        self.non_english_color_combo.setAccessibleName("Non-English caption color")
        self.non_english_color_combo.addItems([
            "Default", "Green", "Red", "Blue", "Yellow", "Cyan", "Magenta", "Orange", "Purple"
        ])
        self.non_english_color_combo.setCurrentText("Default")
        display.addWidget(self.non_english_color_combo)

        display.addWidget(QLabel("Display Mode:"))
        self.language_display_combo = QComboBox()
        self.language_display_combo.setAccessibleName("Caption language display")
        self.language_display_combo.addItems([
            "Translated Only", "Both Languages", "Original Only"
        ])
        self.language_display_combo.setCurrentText("Translated Only")
        self.language_display_combo.setToolTip(
            "Choose how to display translations:\n"
            "• Translated Only: Show only English translations\n"
            "• Both Languages: Show both original and translated text\n"
            "• Original Only: Show only original language text"
        )
        display.addWidget(self.language_display_combo)

        self.hide_english_check = QCheckBox("Hide Native English")
        self.hide_english_check.setToolTip(
            "Hide messages that are originally spoken in English. Translated messages "
            "will still be shown. Previously hidden messages will reappear when unchecked."
        )
        display.addWidget(self.hide_english_check)

        display.addStretch()
        layout.addWidget(self.display_options_widget)

        # --- Transcript display (hero) ---
        self.main_transcript_display = QTextEdit()
        self.main_transcript_display.setAccessibleName("Captions")
        self.main_transcript_display.setObjectName("main_transcript_display")
        self.main_transcript_display.setReadOnly(True)
        self.main_transcript_display.setMinimumHeight(150)
        self.main_transcript_display.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.main_transcript_display.setAcceptRichText(True)
        layout.addWidget(self.main_transcript_display, 1)

        # --- Stands in for the transcript while it is detached, so the rows around it stay put ---
        self.detached_notice = QWidget()
        self.detached_notice.setObjectName("detachedNotice")
        self.detached_notice.setVisible(False)
        notice = QVBoxLayout(self.detached_notice)
        notice.setSpacing(8)
        notice.addStretch()
        for text, name in (("Captions are in the overlay window", "noticeTitle"),
                           ("Filters and display options here still apply to it.", "noticeText")):
            label = QLabel(text)
            label.setObjectName(name)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            notice.addWidget(label)
        self.reattach_btn = QPushButton("Bring Captions Back")
        notice.addSpacing(6)
        notice.addWidget(self.reattach_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        notice.addStretch()
        layout.addWidget(self.detached_notice, 1)

        # --- Scroll-paused indicator pill ---
        self.scroll_indicator = QLabel("Scroll paused — scroll to bottom to resume auto-scroll")
        self.scroll_indicator.setObjectName("scroll_indicator")
        self.scroll_indicator.setStyleSheet(scroll_indicator_style())
        self.scroll_indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_indicator.setVisible(False)
        layout.addWidget(self.scroll_indicator)

        # --- Question shown before Clear erases captions (not a dialog, so captions keep arriving) ---
        self.clear_bar = QWidget()
        self.clear_bar.setObjectName("clearBar")
        self.clear_bar.setVisible(False)
        question = QHBoxLayout(self.clear_bar)
        question.setContentsMargins(12, 6, 6, 6)
        question.setSpacing(6)
        self.clear_question_label = QLabel()
        self.clear_question_label.setWordWrap(True)
        question.addWidget(self.clear_question_label, 1)
        self.clear_cancel_btn = QPushButton("Keep Captions")
        question.addWidget(self.clear_cancel_btn)
        self.clear_confirm_btn = QPushButton("Clear Captions")
        self.clear_confirm_btn.setProperty("danger", "true")
        question.addWidget(self.clear_confirm_btn)
        layout.addWidget(self.clear_bar)

        # --- Action row ---
        self.action_row_widget = QWidget()
        actions = QHBoxLayout(self.action_row_widget)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)

        self.format_combo = QComboBox()
        self.format_combo.setAccessibleName("Export format")
        self.format_combo.setFixedHeight(28)
        actions.addWidget(self.format_combo)

        self.export_btn = QPushButton("Export")
        self.export_btn.setFixedHeight(28)
        actions.addWidget(self.export_btn)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setFixedHeight(28)
        actions.addWidget(self.clear_btn)

        self.detach_btn = QPushButton("Detach")
        self.detach_btn.setFixedHeight(28)
        self.detach_btn.setToolTip("Detach transcript to a separate transparent window")
        actions.addWidget(self.detach_btn)

        actions.addStretch()

        self.minimal_mode_btn = QPushButton("Minimal Mode")
        self.minimal_mode_btn.setFixedHeight(28)
        self.minimal_mode_btn.setToolTip(
            "Switch to overlay mode showing only transcript\n"
            "Keyboard: Ctrl+M to toggle, Escape to exit minimal mode"
        )
        actions.addWidget(self.minimal_mode_btn)

        self.always_on_top_btn = QPushButton("Stay On Top")
        self.always_on_top_btn.setFixedHeight(28)
        self.always_on_top_btn.setCheckable(True)
        self.always_on_top_btn.setToolTip("Keep window above all other windows")
        actions.addWidget(self.always_on_top_btn)

        layout.addWidget(self.action_row_widget)
