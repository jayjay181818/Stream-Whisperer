"""
Design tokens for Stream Whisperer's dark UI.

Pure constants, no Qt imports. Every color, font, and size used by the
application stylesheet and the transcript HTML rendering lives here so the
look of the app can be tuned from a single file.
"""

# Backgrounds (layered; the transcript is the darkest so it reads as the hero)
BG_WINDOW = "#0D1117"      # main window backdrop
BG_SURFACE = "#151B23"     # header bar, sidebar, footer
BG_RAISED = "#1C242E"      # inputs, buttons, combo boxes
BG_HOVER = "#232C38"       # hover state for raised controls
BG_PRESSED = "#2A3441"     # pressed state
BG_TRANSCRIPT = "#0A0E14"  # transcript viewport

# Borders
BORDER_SUBTLE = "#1F2630"
BORDER = "#2A323D"
BORDER_STRONG = "#3A4450"

# Accent — Twitch-adjacent purple
ACCENT = "#A970FF"
ACCENT_HOVER = "#B888FF"
ACCENT_PRESSED = "#8F4FF0"
ACCENT_MUTED = "#3D2E5C"          # accent-tinted fill for subtle highlights
FOCUS_RING = "rgba(169, 112, 255, 0.45)"

# Semantic
SUCCESS = "#3FB950"
WARNING = "#D29922"
ERROR = "#F85149"
ERROR_HOVER = "#FF6B64"
ERROR_PRESSED = "#DA3633"
INFO = "#58A6FF"

# Text hierarchy
TEXT = "#E6EDF3"
TEXT_SECONDARY = "#99A3AE"
TEXT_MUTED = "#6B7480"
TEXT_DISABLED = "#4A5260"
TEXT_ON_ACCENT = "#FFFFFF"

# Transcript rendering (used by HTML generation, not QSS)
TRANSCRIPT_TEXT = "#DCE3EA"
TRANSCRIPT_TIMESTAMP = "#6B7480"
LANG_BADGE_BG = "#1C2733"
LANG_BADGE_TEXT = "#79C0FF"

# Single source of truth for the user-selectable non-English text colors.
# Keys match the items in non_english_color_combo.
NON_ENGLISH_COLORS = {
    "Default": TRANSCRIPT_TEXT,
    "Green": "#56D364",
    "Red": "#FF7B72",
    "Blue": "#79C0FF",
    "Yellow": "#E3B341",
    "Cyan": "#39C5CF",
    "Magenta": "#FF7BC6",
    "Orange": "#F0883E",
    "Purple": "#BC8CFF",
}

# Search highlights (QTextCharFormat RGBA tuples — black-on-yellow/orange
# stays deliberately high-contrast for readability)
SEARCH_MATCH_BG = (255, 255, 0, 180)
SEARCH_CURRENT_BG = (255, 165, 0, 200)
SEARCH_TEXT = (0, 0, 0)

# Performance score thresholds -> colors
PERF_GOOD = SUCCESS    # score >= 80
PERF_WARN = WARNING    # score >= 50
PERF_BAD = ERROR       # score < 50

# Typography
FONT_FAMILY = '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif'
FONT_MONO = '"Cascadia Mono", "Consolas", monospace'
FONT_SIZE = "13px"             # base UI
FONT_SIZE_SMALL = "11px"
TRANSCRIPT_FONT_SIZE = "14px"  # hero text, larger than the chrome
DEBUG_LOG_FONT_SIZE = "12px"

# Shape
RADIUS_SM = 4
RADIUS = 6
RADIUS_LG = 8


def perf_color(score: int) -> str:
    """Map a 0-100 performance score to its indicator color."""
    if score >= 80:
        return PERF_GOOD
    if score >= 50:
        return PERF_WARN
    return PERF_BAD
