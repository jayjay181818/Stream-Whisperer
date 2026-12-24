"""
Application stylesheet for Stream Whisperer.

A single QSS string built from gui.style.tokens, applied once at startup via
``app.setStyleSheet(build_stylesheet())``. Per-widget helpers exist only for
the few widgets whose style must change at runtime (performance bars) or that
live inside a window with its own stylesheet (the detached transcript window).
"""

from pathlib import Path

from . import tokens as t

_ASSETS = (Path(__file__).parent / "assets").as_posix()


def build_stylesheet() -> str:
    """Return the complete application QSS."""
    return f"""
/* ===== Base ===== */
QWidget {{
    background-color: {t.BG_WINDOW};
    color: {t.TEXT};
    font-family: {t.FONT_FAMILY};
    font-size: {t.FONT_SIZE};
}}

QMainWindow {{
    background-color: {t.BG_WINDOW};
}}

QLabel {{
    background: transparent;
    color: {t.TEXT_SECONDARY};
}}

QToolTip {{
    background-color: {t.BG_RAISED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER_STRONG};
    border-radius: {t.RADIUS_SM}px;
    padding: 4px 8px;
}}

/* ===== Group boxes ===== */
QGroupBox {{
    background-color: {t.BG_SURFACE};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
    margin-top: 14px;
    padding-top: 6px;
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    color: {t.TEXT_SECONDARY};
    background-color: transparent;
}}

/* ===== Buttons ===== */
QPushButton {{
    background-color: {t.BG_RAISED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER};
    border-radius: {t.RADIUS}px;
    padding: 5px 14px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {t.BG_HOVER};
    border-color: {t.BORDER_STRONG};
}}

QPushButton:pressed {{
    background-color: {t.BG_PRESSED};
}}

QPushButton:disabled {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT_DISABLED};
    border-color: {t.BORDER_SUBTLE};
}}

QPushButton:checked {{
    background-color: {t.ACCENT_MUTED};
    color: {t.ACCENT_HOVER};
    border-color: {t.ACCENT_PRESSED};
}}

QPushButton[accent="true"] {{
    background-color: {t.ACCENT_FILL};
    color: {t.TEXT_ON_ACCENT};
    border: none;
    font-weight: 600;
}}

QPushButton[accent="true"]:hover {{
    background-color: {t.ACCENT_FILL_HOVER};
}}

QPushButton[accent="true"]:pressed {{
    background-color: {t.ACCENT_FILL_PRESSED};
}}

QPushButton[accent="true"]:disabled {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT_DISABLED};
}}

QPushButton[danger="true"] {{
    background-color: {t.ERROR_FILL};
    color: {t.TEXT_ON_ACCENT};
    border: none;
    font-weight: 600;
}}

QPushButton[danger="true"]:hover {{
    background-color: {t.ERROR_FILL_HOVER};
}}

QPushButton[danger="true"]:pressed {{
    background-color: {t.ERROR_FILL_PRESSED};
}}

QPushButton[danger="true"]:disabled {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT_DISABLED};
}}

QToolButton {{
    background-color: transparent;
    color: {t.TEXT_SECONDARY};
    border: none;
    border-radius: {t.RADIUS_SM}px;
    padding: 2px;
}}

QToolButton:hover {{
    background-color: {t.BG_HOVER};
    color: {t.TEXT};
}}

QToolButton:pressed {{
    background-color: {t.BG_PRESSED};
}}

QToolButton:checked {{
    background-color: {t.ACCENT_MUTED};
    color: {t.ACCENT_HOVER};
}}

QToolButton:disabled {{
    color: {t.TEXT_DISABLED};
}}

/* ===== Inputs ===== */
QLineEdit {{
    background-color: {t.BG_RAISED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER};
    border-radius: {t.RADIUS}px;
    padding: 4px 8px;
    placeholder-text-color: {t.TEXT_MUTED};
    selection-background-color: {t.ACCENT_PRESSED};
    selection-color: {t.TEXT_ON_ACCENT};
}}

QLineEdit:focus {{
    border-color: {t.ACCENT};
}}

QLineEdit:disabled {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT_DISABLED};
}}

QComboBox {{
    background-color: {t.BG_RAISED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER};
    border-radius: {t.RADIUS}px;
    padding: 4px 8px;
    min-height: 18px;
}}

QComboBox:hover {{
    border-color: {t.BORDER_STRONG};
}}

QComboBox:focus {{
    border-color: {t.ACCENT};
}}

QComboBox:disabled {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT_DISABLED};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox::down-arrow {{
    image: url("{_ASSETS}/chevron-down.svg");
    width: 10px;
    height: 6px;
}}

/* The popup container is a child widget of the combo box; keep it (and the
   item view inside it) fully opaque so list items never bleed through. */
QComboBoxPrivateContainer {{
    background-color: {t.BG_RAISED};
    border: 1px solid {t.BORDER_STRONG};
}}

QComboBox QAbstractItemView {{
    background-color: {t.BG_RAISED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER_STRONG};
    selection-background-color: {t.ACCENT_MUTED};
    selection-color: {t.TEXT};
    outline: none;
    padding: 2px;
}}

QComboBox QAbstractItemView::item {{
    background-color: {t.BG_RAISED};
    padding: 3px 6px;
}}

QComboBox QAbstractItemView::item:selected {{
    background-color: {t.ACCENT_MUTED};
    color: {t.TEXT};
}}

QSpinBox {{
    background-color: {t.BG_RAISED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER};
    border-radius: {t.RADIUS}px;
    padding: 3px 6px;
    selection-background-color: {t.ACCENT_PRESSED};
}}

QSpinBox:focus {{
    border-color: {t.ACCENT};
}}

QSpinBox:disabled {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT_DISABLED};
}}

QSpinBox::up-button, QSpinBox::down-button {{
    background-color: transparent;
    border: none;
    width: 16px;
}}

QSpinBox::up-arrow {{
    image: url("{_ASSETS}/chevron-up.svg");
    width: 8px;
    height: 5px;
}}

QSpinBox::down-arrow {{
    image: url("{_ASSETS}/chevron-down.svg");
    width: 8px;
    height: 5px;
}}

QCheckBox {{
    background: transparent;
    color: {t.TEXT};
    spacing: 8px;
}}

QCheckBox:disabled {{
    color: {t.TEXT_DISABLED};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {t.BORDER_STRONG};
    border-radius: {t.RADIUS_SM}px;
    background-color: {t.BG_RAISED};
}}

QCheckBox::indicator:hover {{
    border-color: {t.ACCENT};
}}

QCheckBox::indicator:checked {{
    background-color: {t.ACCENT};
    border-color: {t.ACCENT};
    image: url("{_ASSETS}/check.svg");
}}

QCheckBox::indicator:disabled {{
    background-color: {t.BG_SURFACE};
    border-color: {t.BORDER_SUBTLE};
}}

QSlider::groove:horizontal {{
    background-color: {t.BG_RAISED};
    height: 4px;
    border-radius: 2px;
}}

QSlider::sub-page:horizontal {{
    background-color: {t.ACCENT};
    border-radius: 2px;
}}

QSlider::handle:horizontal {{
    background-color: {t.TEXT};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}

QSlider::handle:horizontal:hover {{
    background-color: {t.ACCENT_HOVER};
}}

/* ===== Text areas ===== */
QTextEdit {{
    background-color: {t.BG_RAISED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER};
    border-radius: {t.RADIUS}px;
    selection-background-color: {t.ACCENT_PRESSED};
    selection-color: {t.TEXT_ON_ACCENT};
}}

QTextEdit#main_transcript_display {{
    background-color: {t.BG_TRANSCRIPT};
    color: {t.TRANSCRIPT_TEXT};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
    padding: 10px;
    font-size: {t.TRANSCRIPT_FONT_SIZE};
}}

QTextEdit#debug_log_view {{
    background-color: {t.BG_TRANSCRIPT};
    color: {t.TEXT_SECONDARY};
    font-family: {t.FONT_MONO};
    font-size: {t.DEBUG_LOG_FONT_SIZE};
}}

/* ===== Scrollbars ===== */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background-color: {t.BORDER};
    border-radius: 3px;
    min-height: 30px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: {t.BORDER_STRONG};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background-color: {t.BORDER};
    border-radius: 3px;
    min-width: 30px;
}}

QScrollBar::handle:horizontal:hover {{
    background-color: {t.BORDER_STRONG};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}

QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

/* ===== Progress bars ===== */
QProgressBar {{
    background-color: {t.BG_RAISED};
    border: none;
    border-radius: {t.RADIUS_SM}px;
    text-align: center;
    color: {t.TEXT};
    font-size: {t.FONT_SIZE_SMALL};
}}

QProgressBar::chunk {{
    background-color: {t.ACCENT};
    border-radius: {t.RADIUS_SM}px;
}}

/* ===== Tabs ===== */
QTabWidget::pane {{
    background-color: {t.BG_SURFACE};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
    top: -1px;
}}

QTabBar {{
    background: transparent;
}}

QTabBar::tab {{
    background: transparent;
    color: {t.TEXT_SECONDARY};
    border: none;
    padding: 7px 16px;
    margin-right: 2px;
    border-bottom: 2px solid transparent;
}}

QTabBar::tab:hover {{
    color: {t.TEXT};
}}

QTabBar::tab:selected {{
    color: {t.TEXT};
    border-bottom: 2px solid {t.ACCENT};
}}

/* ===== Splitter ===== */
QSplitter::handle {{
    background-color: {t.BG_WINDOW};
}}

QSplitter::handle:hover {{
    background-color: {t.ACCENT_MUTED};
}}

/* ===== Status bar ===== */
QStatusBar {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT_SECONDARY};
    border-top: 1px solid {t.BORDER_SUBTLE};
}}

QStatusBar QLabel {{
    background: transparent;
    color: {t.TEXT_SECONDARY};
    font-size: {t.FONT_SIZE_SMALL};
}}

QStatusBar::item {{
    border: none;
}}

/* ===== Scroll areas ===== */
QScrollArea {{
    background: transparent;
    border: none;
}}

/* ===== Dialogs ===== */
QMessageBox {{
    background-color: {t.BG_SURFACE};
}}

/* ===== Connection header bar ===== */
QWidget#connectionBar {{
    background-color: {t.BG_SURFACE};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
}}

QWidget#connectionBar QLabel {{
    background: transparent;
    color: {t.TEXT_MUTED};
}}

/* ===== Shown in place of a detached transcript ===== */
QWidget#detachedNotice {{
    background-color: {t.BG_TRANSCRIPT};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
}}

QLabel#noticeTitle {{
    color: {t.TEXT};
    font-size: 16px;
    font-weight: 600;
}}

/* ===== Minimal mode drag strip ===== */
QWidget#minimalBar {{
    background-color: {t.BG_SURFACE};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
}}

QWidget#minimalBar QLabel {{
    color: {t.TEXT_MUTED};
}}

/* ===== Question before clearing captions ===== */
QWidget#clearBar {{
    background-color: {t.BG_SURFACE};
    border: 1px solid {t.BORDER_STRONG};
    border-radius: {t.RADIUS_LG}px;
}}

QWidget#clearBar QLabel {{
    color: {t.TEXT};
}}

/* ===== Settings sidebar sections ===== */
QPushButton#sectionHeader {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
    padding: 8px 12px;
    font-weight: 600;
    text-align: left;
}}

QPushButton#sectionHeader:hover {{
    background-color: {t.BG_HOVER};
    border-color: {t.BORDER};
}}

QPushButton#sectionHeader:checked {{
    background-color: {t.BG_SURFACE};
    color: {t.TEXT};
    border: 1px solid {t.BORDER_SUBTLE};
    border-bottom: none;
    border-bottom-left-radius: 0;
    border-bottom-right-radius: 0;
}}

QFrame#sectionBody {{
    background-color: {t.BG_SURFACE};
    border: 1px solid {t.BORDER_SUBTLE};
    border-top: none;
    border-bottom-left-radius: {t.RADIUS_LG}px;
    border-bottom-right-radius: {t.RADIUS_LG}px;
}}

/* ===== Status banner ===== */
QLabel#statusBanner {{
    background-color: {t.ACCENT_MUTED};
    color: {t.TEXT};
    border: 1px solid {t.BORDER_SUBTLE};
    border-radius: {t.RADIUS_LG}px;
    padding: 7px 12px;
    font-weight: 600;
}}
"""


def perf_bar_style(score: int) -> str:
    """Complete per-widget QProgressBar rule set colored by performance score.

    Must be self-contained: a widget-level setStyleSheet detaches the widget
    from the application QSS, so every visual property is restated here.
    """
    return (
        f"QProgressBar {{ background-color: {t.BG_RAISED}; border: none;"
        f" border-radius: {t.RADIUS_SM}px; text-align: center;"
        f" color: {t.TEXT}; font-size: {t.FONT_SIZE_SMALL}; }}"
        f"QProgressBar::chunk {{ background-color: {t.perf_color(score)};"
        f" border-radius: {t.RADIUS_SM}px; }}"
    )


def _rgb(hex_color: str):
    """'#RRGGBB' -> 'r, g, b' for use inside rgba()."""
    h = hex_color.lstrip('#')
    return f"{int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}"


def caption_size_style(pixels: int) -> str:
    """Widget-level rule that puts the chosen caption size on top of the application QSS."""
    return f"QTextEdit#main_transcript_display {{ font-size: {pixels}px; }}"


def detached_stylesheet(value: int, caption_px: int = t.TRANSCRIPT_FONT_PX) -> str:
    """Window-level stylesheet for the detached transcript at a given opacity and caption size.

    Only backgrounds fade with the slider; the transcript text stays fully
    opaque, and the slider/buttons keep a minimum visibility so the window
    can always be controlled even at 0%.
    """
    opacity = value / 100.0
    background_alpha = int(255 * opacity)
    slider_alpha = max(200, int(255 * opacity))
    button_text_alpha = max(180, int(255 * opacity))
    controls_alpha = max(50, int(255 * opacity))

    window_rgb = _rgb(t.BG_WINDOW)
    surface_rgb = _rgb(t.BG_SURFACE)
    raised_rgb = _rgb(t.BG_RAISED)
    transcript_rgb = _rgb(t.BG_TRANSCRIPT)
    accent_rgb = _rgb(t.ACCENT)
    fill_rgb = _rgb(t.ACCENT_FILL)
    text_rgb = _rgb(t.TEXT)
    transcript_text_rgb = _rgb(t.TRANSCRIPT_TEXT)

    return f"""
        QMainWindow {{
            background-color: rgba({window_rgb}, {background_alpha});
        }}
        QWidget {{
            background-color: rgba({window_rgb}, {background_alpha});
            color: rgba({text_rgb}, {controls_alpha});
            font-family: {t.FONT_FAMILY};
            font-size: {t.FONT_SIZE};
        }}
        /* Windows passes clicks through fully transparent pixels; the header must stay draggable */
        QWidget#draggable_header {{
            background-color: rgba({surface_rgb}, {max(1, background_alpha)});
            border: none;
            border-radius: {t.RADIUS_LG}px;
        }}
        QWidget#draggable_header:hover {{
            background-color: rgba({raised_rgb}, {max(1, min(255, int(background_alpha * 1.1)))});
        }}
        QPushButton {{
            background-color: rgba({raised_rgb}, {controls_alpha});
            border: none;
            padding: 4px 10px;
            border-radius: {t.RADIUS}px;
            color: rgba({text_rgb}, {button_text_alpha});
            font-weight: 600;
        }}
        QPushButton:hover {{
            background-color: rgba({_rgb(t.BG_HOVER)}, {min(255, int(controls_alpha * 1.2))});
        }}
        QPushButton:checked {{
            background-color: rgba({fill_rgb}, {max(200, controls_alpha)});
            color: rgba(255, 255, 255, 255);
        }}
        QLineEdit {{
            background-color: rgba({raised_rgb}, {max(120, controls_alpha)});
            color: rgba({text_rgb}, 255);
            border: 1px solid rgba({_rgb(t.BORDER)}, {controls_alpha});
            border-radius: {t.RADIUS}px;
            placeholder-text-color: {t.TEXT_MUTED};
            padding: 3px 8px;
        }}
        QSlider {{
            background: transparent;
        }}
        QSlider::groove:horizontal {{
            background-color: rgba({raised_rgb}, {controls_alpha});
            height: 4px;
            border-radius: 2px;
            border: none;
        }}
        QSlider::sub-page:horizontal {{
            background-color: rgba({accent_rgb}, {slider_alpha});
            border-radius: 2px;
        }}
        QSlider::handle:horizontal {{
            background-color: rgba({accent_rgb}, {slider_alpha});
            width: 14px;
            height: 14px;
            border-radius: 7px;
            margin-top: -5px;
            margin-bottom: -5px;
            border: none;
        }}
        QTextEdit#detached_transcript_display {{
            background-color: rgba({transcript_rgb}, {background_alpha});
            color: rgba({transcript_text_rgb}, 255);
            font-size: {caption_px}px;
            font-weight: 600;
            padding: 10px;
            border: none;
            border-radius: {t.RADIUS_LG}px;
        }}
        /* CRITICAL: transcript text stays completely immune to transparency */
        QTextEdit#detached_transcript_display {{
            color: rgba({transcript_text_rgb}, 255) !important;
        }}
        /* Allow colored text spans through while keeping the default opaque */
        QTextEdit#detached_transcript_display span {{
            color: inherit !important;
        }}
        QTextEdit#detached_transcript_display::selection {{
            background-color: rgba({fill_rgb}, 255);
            color: rgba(255, 255, 255, 255);
        }}
        QLabel {{
            background: transparent;
            color: rgba({text_rgb}, {button_text_alpha});
        }}
    """


def scroll_indicator_style() -> str:
    """Amber pill style for the 'scroll paused' indicator labels.

    Applied per-widget because the detached window carries its own
    window-level stylesheet which would otherwise override an app-level rule.
    """
    return (
        f"QLabel {{ background-color: {t.WARNING}; color: #1F1300;"
        f" padding: 4px 10px; border-radius: 10px; font-weight: 600;"
        f" font-size: {t.FONT_SIZE_SMALL}; }}"
    )
