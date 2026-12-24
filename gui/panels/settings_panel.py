"""Settings sidebar: status banner + collapsible sections replacing the old tabs."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLineEdit, QPushButton,
    QLabel, QComboBox, QSpinBox, QCheckBox, QTextEdit, QToolButton,
    QProgressBar, QScrollArea, QSizePolicy
)
from PySide6.QtCore import Qt

from gui.style import perf_bar_style
from .collapsible import CollapsibleSection
from .language_combo import LanguageCombo


def _spin_row(label_text, spin):
    """Build a labelled spinbox row with flat -/+ stepper buttons."""
    row = QHBoxLayout()
    row.setSpacing(6)
    spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    spin.setFixedHeight(26)
    spin.setFixedWidth(60)
    dec = QToolButton(); dec.setText("−"); dec.setFixedSize(26, 26); dec.setAutoRaise(True)
    inc = QToolButton(); inc.setText("+"); inc.setFixedSize(26, 26); inc.setAutoRaise(True)
    name = label_text.rstrip(":").lower()
    dec.setAccessibleName(f"Decrease {name}")
    inc.setAccessibleName(f"Increase {name}")
    dec.clicked.connect(lambda: spin.setValue(max(spin.minimum(), spin.value() - 1)))
    inc.clicked.connect(lambda: spin.setValue(min(spin.maximum(), spin.value() + 1)))
    row.addWidget(QLabel(label_text))
    row.addStretch()
    row.addWidget(dec)
    row.addWidget(spin)
    row.addWidget(inc)
    return row, dec, inc


def _combo_row(label_text, combo):
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(QLabel(label_text))
    row.addStretch()
    row.addWidget(combo)
    return row


class SettingsPanel(QWidget):
    """Right-hand sidebar.

    Dumb widget: builds controls and exposes them as attributes (same names
    the old tab builders set on MainWindow). All signal wiring and behavior
    stay in MainWindow, except the purely-local -/+ stepper buttons.
    """

    def __init__(self, parent=None):
        super().__init__(parent)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        # Status banner at top of the sidebar
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("statusBanner")
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        scroll.setMinimumHeight(200)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(8)

        self.sections = {}
        self._build_transcription_section(layout)
        self._build_reconnection_section(layout)
        self._build_auto_save_section(layout)
        self._build_proxy_twitch_section(layout)
        self._build_performance_section(layout)
        self._build_debug_log_section(layout)

        layout.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _add_section(self, layout, key, title, expanded):
        section = CollapsibleSection(title, expanded=expanded)
        self.sections[key] = section
        layout.addWidget(section)
        return section.content_layout

    # --- Transcription (old Basic Settings tab, merged basic + advanced) ---
    def _build_transcription_section(self, parent_layout):
        body = self._add_section(parent_layout, 'transcription', "Transcription", expanded=True)

        # What the chosen model can't do, such as translate
        self.model_note_label = QLabel()
        self.model_note_label.setObjectName("modelNote")
        self.model_note_label.setWordWrap(True)
        self.model_note_label.hide()
        body.addWidget(self.model_note_label)

        self.language_combo = LanguageCombo()
        self.language_combo.setAccessibleName("Spoken language")
        self.language_combo.lineEdit().setAccessibleName("Spoken language")
        body.addLayout(_combo_row("Language:", self.language_combo))

        self.interval_spin = QSpinBox()
        self.interval_spin.setAccessibleName("Interval in seconds")
        self.interval_spin.setRange(1, 30)
        self.interval_spin.setValue(5)
        self.interval_spin.setSuffix("s")
        row, _, _ = _spin_row("Interval:", self.interval_spin)
        body.addLayout(row)

        self.pause_cut_check = QCheckBox("Cut at natural pauses")
        self.pause_cut_check.setChecked(True)
        self.pause_cut_check.setToolTip(
            "End each chunk in a pause between 0.6 and 1.4 times the Interval, so words\n"
            "aren't split between captions. Turn off to cut exactly every Interval.\n"
            "Not used by Streaming Captions."
        )
        body.addWidget(self.pause_cut_check)

        self.quality_combo = QComboBox()
        self.quality_combo.setAccessibleName("Stream quality")
        self.quality_combo.addItems(['audio_only', 'best', 'worst', 'audio_mp4a', 'audio_opus'])
        body.addLayout(_combo_row("Quality:", self.quality_combo))

        self.beam_spin = QSpinBox()
        self.beam_spin.setAccessibleName("Beam size")
        self.beam_spin.setRange(0, 10)
        self.beam_spin.setValue(5)
        row, _, _ = _spin_row("Beam Size:", self.beam_spin)
        body.addLayout(row)

        self.best_spin = QSpinBox()
        self.best_spin.setAccessibleName("Best of")
        self.best_spin.setRange(1, 10)
        self.best_spin.setValue(5)
        row, _, _ = _spin_row("Best Of:", self.best_spin)
        body.addLayout(row)

        self.vad_check = QCheckBox("Enable VAD")
        self.vad_check.setChecked(True)
        body.addWidget(self.vad_check)

        self.direct_url_check = QCheckBox("Direct URL")
        body.addWidget(self.direct_url_check)

        self.low_latency_check = QCheckBox("Twitch Low Latency")
        self.low_latency_check.setChecked(True)
        self.low_latency_check.setToolTip(
            "Fetch Twitch audio closer to live (about 5 s sooner) by prefetching segments.\n"
            "Turn off if the stream stutters or keeps reconnecting on a slow connection.\n"
            "Takes effect the next time you connect."
        )
        body.addWidget(self.low_latency_check)

        self.dual_processing_check = QCheckBox("Enable Dual Processing")
        self.dual_processing_check.setChecked(True)
        self.dual_processing_check.setToolTip(
            "When translating, also transcribe the original language to show both texts.\n"
            "Only runs while the display mode is 'Both Languages' or 'Original Only'.\n"
            "Roughly doubles model time for non-English speech while active."
        )
        body.addWidget(self.dual_processing_check)

        self.lock_language_check = QCheckBox("Lock Language After Detection")
        self.lock_language_check.setChecked(False)
        self.lock_language_check.setToolTip(
            "With Language set to 'auto': once the same language is detected on 3 chunks in a row,\n"
            "stop auto-detecting for the rest of the session. Detection runs an extra model pass,\n"
            "so this roughly halves CPU time per chunk (~15% on GPU).\n"
            "Leave off for streams that switch between languages."
        )
        body.addWidget(self.lock_language_check)

        self.streaming_mode_check = QCheckBox("Streaming Captions (experimental)")
        self.streaming_mode_check.setChecked(False)
        self.streaming_mode_check.setToolTip(
            "Show words about 1-2 s after they are spoken instead of waiting for each\n"
            "Interval chunk (Faster-Whisper models only; Interval and Dual Processing are ignored).\n"
            "Re-transcribes recent audio twice a second, so it needs a fast GPU:\n"
            "on CPU it is slower than the normal mode."
        )
        body.addWidget(self.streaming_mode_check)

        device_label = QLabel("Device:")
        self.device_combo = QComboBox()
        self.device_combo.setAccessibleName("Device")
        self._detect_devices(device_label)
        device_row = QHBoxLayout()
        device_row.setSpacing(6)
        device_row.addWidget(device_label)
        device_row.addStretch()
        device_row.addWidget(self.device_combo)
        body.addLayout(device_row)

    def _detect_devices(self, device_label):
        """Populate device combo based on available acceleration backends."""
        try:
            import sys
            from core.utils import cuda_device_count

            # Keep native CUDA initialisation out of Qt. The worker verifies
            # driver health and model inference before using the GPU.
            cuda_available = cuda_device_count() > 0
            mps_available = False
            if sys.platform == 'darwin':
                import torch
                mps_available = hasattr(torch.backends, 'mps') and torch.backends.mps.is_available()
            elif not cuda_available and not sys.platform.startswith('win'):
                # Linux with OpenAI Whisper only: torch is needed for inference anyway
                import torch
                cuda_available = torch.cuda.is_available()

            # Check for whisper.cpp with Metal acceleration (macOS only)
            whisper_cpp_available = False
            if sys.platform == 'darwin':
                try:
                    # Try pywhispercpp first (more reliable)
                    from pywhispercpp.model import Model
                    whisper_cpp_available = callable(Model)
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

            if cuda_available:
                self.device_combo.addItems(["auto", "cuda", "cpu"])
                self.device_combo.setCurrentText("auto")
                device_label.setToolTip("NVIDIA GPU detected. CUDA is checked each time you connect.")
            elif mps_available:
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
            device_label.setToolTip("GPU backend not detected - using CPU only")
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

    # --- Auto-Reconnection ---
    def _build_reconnection_section(self, parent_layout):
        body = self._add_section(parent_layout, 'reconnection', "Auto-Reconnection", expanded=True)

        self.auto_reconnect_check = QCheckBox("Enable Auto-Reconnection")
        self.auto_reconnect_check.setChecked(True)
        self.auto_reconnect_check.setToolTip(
            "Retry offline channels every 10 seconds until audio arrives. "
            "Stop after 120 seconds if a connected stream goes offline."
        )
        body.addWidget(self.auto_reconnect_check)

        self.force_reconnect_btn = QPushButton("Force Reconnect")
        self.force_reconnect_btn.setEnabled(False)
        self.force_reconnect_btn.setToolTip(
            "Drop the connection and reconnect now, or start again if auto-reconnection gave up")
        body.addWidget(self.force_reconnect_btn)

    # --- Auto-Save ---
    def _build_auto_save_section(self, parent_layout):
        body = self._add_section(parent_layout, 'auto_save', "Auto-Save", expanded=False)

        self.save_transcripts_check = QCheckBox("Enable automatic transcript saving")
        self.save_transcripts_check.setToolTip("Save transcripts to files automatically during each session")
        body.addWidget(self.save_transcripts_check)

        folder_row = QHBoxLayout()
        folder_row.addWidget(QLabel("Save to:"))
        self.transcript_folder_input = QLineEdit()
        self.transcript_folder_input.setAccessibleName("Transcript folder")
        self.transcript_folder_input.setText("./transcripts")
        self.transcript_folder_input.setPlaceholderText("Enter folder path for transcript files")
        folder_row.addWidget(self.transcript_folder_input)
        self.transcript_folder_btn = QPushButton("Browse")
        self.transcript_folder_btn.setAccessibleName("Browse for transcript folder")
        folder_row.addWidget(self.transcript_folder_btn)
        body.addLayout(folder_row)

        self.transcript_format_combo = QComboBox()
        self.transcript_format_combo.setAccessibleName("Auto-save format")
        self.transcript_format_combo.addItems(['txt', 'srt', 'json', 'csv'])
        self.transcript_format_combo.setCurrentText('txt')
        self.transcript_format_combo.setToolTip("Choose the format for saved transcript files")
        body.addLayout(_combo_row("Format:", self.transcript_format_combo))

        self.save_logs_check = QCheckBox("Enable automatic log file saving")
        self.save_logs_check.setToolTip("Save a new event log per session. Debug includes caption timing without the text.")
        body.addWidget(self.save_logs_check)

        log_folder_row = QHBoxLayout()
        log_folder_row.addWidget(QLabel("Save to:"))
        self.log_folder_input = QLineEdit()
        self.log_folder_input.setAccessibleName("Log folder")
        self.log_folder_input.setText("./logs")
        self.log_folder_input.setPlaceholderText("Enter folder path for log files")
        log_folder_row.addWidget(self.log_folder_input)
        self.log_folder_btn = QPushButton("Browse")
        self.log_folder_btn.setAccessibleName("Browse for log folder")
        log_folder_row.addWidget(self.log_folder_btn)
        body.addLayout(log_folder_row)

        self.log_level_combo = QComboBox()
        self.log_level_combo.setAccessibleName("Log level")
        self.log_level_combo.addItems(['DEBUG', 'INFO', 'WARNING', 'ERROR'])
        self.log_level_combo.setCurrentText('INFO')
        self.log_level_combo.setToolTip("Choose the minimum level of messages to log")
        body.addLayout(_combo_row("Log Level:", self.log_level_combo))

    def show_proxy_field(self, field):
        """Open the proxy section and put the cursor in the field that needs fixing."""
        section = self.sections['proxy_twitch']
        section.set_expanded(True)
        section.layout().activate()
        self.findChild(QScrollArea).ensureWidgetVisible(field)
        field.setFocus()

    # --- Proxy & Twitch ---
    def _build_proxy_twitch_section(self, parent_layout):
        body = self._add_section(parent_layout, 'proxy_twitch', "Proxy && Twitch", expanded=False)

        self.proxy_enabled_check = QCheckBox("Enable Proxy")
        body.addWidget(self.proxy_enabled_check)

        proxy_grid = QGridLayout()
        proxy_grid.setHorizontalSpacing(6)
        proxy_grid.setVerticalSpacing(6)

        proxy_grid.addWidget(QLabel("Type:"), 0, 0)
        self.proxy_type_combo = QComboBox()
        self.proxy_type_combo.setAccessibleName("Proxy type")
        self.proxy_type_combo.addItems(['None', 'HTTP', 'HTTPS', 'SOCKS4', 'SOCKS5'])
        proxy_grid.addWidget(self.proxy_type_combo, 0, 1)

        proxy_grid.addWidget(QLabel("Host:"), 1, 0)
        self.proxy_host_input = QLineEdit()
        self.proxy_host_input.setAccessibleName("Proxy host")
        self.proxy_host_input.setPlaceholderText("e.g., 127.0.0.1 or proxy.example.com")
        proxy_grid.addWidget(self.proxy_host_input, 1, 1)

        proxy_grid.addWidget(QLabel("Port:"), 2, 0)
        self.proxy_port_spin = QSpinBox()
        self.proxy_port_spin.setAccessibleName("Proxy port")
        # Zero stands for a missing port, so that a bad saved value isn't rounded to a real one.
        self.proxy_port_spin.setRange(0, 65535)
        self.proxy_port_spin.setSpecialValueText("Not set")
        self.proxy_port_spin.setValue(8080)
        proxy_grid.addWidget(self.proxy_port_spin, 2, 1)

        proxy_grid.addWidget(QLabel("Username:"), 3, 0)
        self.proxy_username_input = QLineEdit()
        self.proxy_username_input.setAccessibleName("Proxy username")
        proxy_grid.addWidget(self.proxy_username_input, 3, 1)

        proxy_grid.addWidget(QLabel("Password:"), 4, 0)
        self.proxy_password_input = QLineEdit()
        self.proxy_password_input.setAccessibleName("Proxy password")
        self.proxy_password_input.setEchoMode(QLineEdit.EchoMode.Password)
        proxy_grid.addWidget(self.proxy_password_input, 4, 1)

        body.addLayout(proxy_grid)

        self.proxy_test_btn = QPushButton("Test Connection")
        body.addWidget(self.proxy_test_btn)

        self.proxy_status_label = QLabel("Proxy: Not configured")
        self.proxy_status_label.setWordWrap(True)
        body.addWidget(self.proxy_status_label)

        twitch_grid = QGridLayout()
        twitch_grid.setHorizontalSpacing(6)
        twitch_grid.setVerticalSpacing(6)
        twitch_grid.addWidget(QLabel("Auth Token:"), 0, 0)
        self.twitch_token_input = QLineEdit()
        self.twitch_token_input.setAccessibleName("Twitch auth token")
        self.twitch_token_input.setPlaceholderText("Paste your Twitch auth-token value here (optional)")
        self.twitch_token_input.setEchoMode(QLineEdit.EchoMode.Password)
        twitch_grid.addWidget(self.twitch_token_input, 0, 1)
        self.twitch_token_status = QLabel("Status: Not used")
        twitch_grid.addWidget(self.twitch_token_status, 1, 1)
        body.addLayout(twitch_grid)

        twitch_help = QLabel("Used to request ad-free HLS when your account is entitled (Turbo/sub). Stored locally.")
        twitch_help.setWordWrap(True)
        body.addWidget(twitch_help)

    # --- Performance ---
    def _build_performance_section(self, parent_layout):
        body = self._add_section(parent_layout, 'performance', "Performance", expanded=False)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)

        grid.addWidget(QLabel("Current Delay:"), 0, 0)
        self.current_delay_label = QLabel("0.00s")
        grid.addWidget(self.current_delay_label, 0, 1)

        grid.addWidget(QLabel("Delay Score:"), 0, 2)
        self.delay_score_bar = QProgressBar()
        self.delay_score_bar.setAccessibleName("Delay score")
        self.delay_score_bar.setRange(0, 100)
        self.delay_score_bar.setValue(100)
        self.delay_score_bar.setFixedWidth(100)
        self.delay_score_bar.setStyleSheet(perf_bar_style(100))
        grid.addWidget(self.delay_score_bar, 0, 3)

        grid.addWidget(QLabel("Processing Time:"), 1, 0)
        self.processing_time_label = QLabel("0.00s")
        grid.addWidget(self.processing_time_label, 1, 1)

        grid.addWidget(QLabel("Processing Score:"), 1, 2)
        self.processing_score_bar = QProgressBar()
        self.processing_score_bar.setAccessibleName("Processing score")
        self.processing_score_bar.setRange(0, 100)
        self.processing_score_bar.setValue(100)
        self.processing_score_bar.setFixedWidth(100)
        self.processing_score_bar.setStyleSheet(perf_bar_style(100))
        grid.addWidget(self.processing_score_bar, 1, 3)

        grid.addWidget(QLabel("Overall Performance:"), 2, 0)
        self.performance_score_label = QLabel("100%")
        grid.addWidget(self.performance_score_label, 2, 1)

        grid.addWidget(QLabel("Queue Size:"), 3, 0)
        self.queue_size_label = QLabel("0")
        grid.addWidget(self.queue_size_label, 3, 1)

        grid.addWidget(QLabel("Processing Rate:"), 4, 0)
        self.processing_rate_label = QLabel("0.00 chunks/sec")
        grid.addWidget(self.processing_rate_label, 4, 1)

        body.addLayout(grid)

    # --- Debug Log ---
    def _build_debug_log_section(self, parent_layout):
        body = self._add_section(parent_layout, 'debug_log', "Debug Log", expanded=False)

        self.debug_log_view = QTextEdit()
        self.debug_log_view.setAccessibleName("Debug log")
        self.debug_log_view.setObjectName("debug_log_view")
        self.debug_log_view.setReadOnly(True)
        self.debug_log_view.setMinimumHeight(120)
        # The worker logs several lines per chunk; keep only the most recent ones
        self.debug_log_view.document().setMaximumBlockCount(2000)
        body.addWidget(self.debug_log_view)
