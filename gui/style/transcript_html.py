"""HTML formatting for transcript lines shown in the QTextEdit displays."""

import html
import re

from . import tokens as t

# Font lists for inline style attributes (double quotes would break the attr)
_MONO_HTML = "'Cascadia Mono', Consolas, monospace"

# "[HH:MM:SS] " at the start of the line or after a <br>
_TIMESTAMP_RE = re.compile(r'(^|<br>)\[(\d{1,2}:\d{2}:\d{2})\]\s*')
# "(ES) " language tag immediately after the timestamp span
_LANG_TAG_RE = re.compile(r'(</span> )\(([A-Z]{2,3})\)\s')


def colored_line(text, color):
    """Escape ``text`` and wrap it in a colored span with styled metadata.

    Timestamps are rendered muted and monospace; an uppercase language tag
    such as ``(ES)`` directly after the timestamp becomes a small badge-like
    span. The outer span carries the per-language text color, so search
    highlighting and the display's default color behave exactly as before.
    """
    safe_text = html.escape(text).replace("\n", "<br>")

    safe_text = _TIMESTAMP_RE.sub(
        lambda m: (
            f'{m.group(1)}<span style="color: {t.TRANSCRIPT_TIMESTAMP};'
            f" font-family: {_MONO_HTML}; font-size: 12px;\">[{m.group(2)}]</span> "
        ),
        safe_text,
    )
    safe_text = _LANG_TAG_RE.sub(
        lambda m: (
            f'{m.group(1)}<span style="color: {t.LANG_BADGE_TEXT};'
            f' font-size: 11px; font-weight: 600;">{m.group(2)}</span> '
        ),
        safe_text,
    )

    return f'<span style="color: {color};">{safe_text}</span>'


def non_english_color(color_name):
    """Resolve a combo selection (case-insensitive) to its hex color."""
    for name, value in t.NON_ENGLISH_COLORS.items():
        if name.lower() == color_name.lower():
            return value
    return t.NON_ENGLISH_COLORS["Green"]
