"""Shared, crash-safe transcript snapshots and SubRip formatting."""

import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


# Excel reads a CSV as the local code page unless it starts with a byte order mark.
CSV_ENCODING = "utf-8-sig"


@contextmanager
def atomic_text(path, encoding="utf-8"):
    """Place a fully written file alongside its destination before replacing it."""
    target = Path(path)
    temporary = NamedTemporaryFile(
        mode="w", encoding=encoding, newline="", dir=target.parent,
        prefix=f".{target.name}.", suffix=".tmp", delete=False,
    )
    try:
        with temporary as handle:
            yield handle
            handle.flush()
            os.fsync(handle.fileno())
        # On Windows both handles must be closed before the rename.
        os.replace(temporary.name, target)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def _legacy_seconds(timestamp):
    """Read historical exports which stored only HH:MM:SS or MM:SS."""
    try:
        fields = [int(field) for field in str(timestamp).split(":")]
    except ValueError:
        return 0
    if len(fields) == 2:
        fields.insert(0, 0)
    if len(fields) != 3:
        return 0
    hours, minutes, seconds = fields
    return hours * 3600 + minutes * 60 + seconds


def srt_timestamp(milliseconds):
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def write_srt(handle, entries):
    """Use decoded media time, preserving silent gaps and subsecond boundaries."""
    count = 0
    for index, entry in enumerate(entries):
        text = entry["text"].strip()
        if not text:
            continue
        start = entry.get("start_seconds")
        if start is None:
            start = _legacy_seconds(entry.get("timestamp"))
        end = entry.get("end_seconds")
        if end is None:
            following = entries[index + 1] if index + 1 < len(entries) else {}
            end = following.get("start_seconds")
            if end is None:
                end = _legacy_seconds(following.get("timestamp"))
            if end <= start:
                end = start + 3
        start_ms = max(0, round(start * 1000))
        end_ms = max(start_ms + 1, round(end * 1000))
        count += 1
        handle.write(f"{count}\n{srt_timestamp(start_ms)} --> {srt_timestamp(end_ms)}\n{text}\n\n")
