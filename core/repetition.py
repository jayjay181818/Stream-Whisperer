"""Tell real repeated speech from Whisper's repetition loops (shared by the CLI and GUI)."""

import unicodedata

# Whisper's own limits for a decode that went into a loop, or that heard no speech.
_LOOP_COMPRESSION_RATIO = 2.4
_NO_SPEECH_PROB = 0.6
# Fast speech stays under about 25 characters a second. A copy above this was never spoken.
_MAX_CHARACTERS_PER_SECOND = 40
# People do repeat "No." or "Let's go!" several times, but rarely a whole sentence.
_SHORT_WORDS = 3
_SHORT_CHARACTERS = 20
_SHORT_LIMITS = (10, 6)  # copies that count as a loop: normally, and when the text also compresses too well
_LONG_LIMITS = (4, 3)


def _characters(text):
    """Text length, counting Chinese, Japanese and Korean characters as two."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _normalized(segment):
    return " ".join(segment.text.split()).casefold()


def _is_false_copy(segment, previous):
    """True when a segment repeats the text of the previous one without any new speech behind it."""
    if (getattr(segment, "no_speech_prob", None) or 0) >= _NO_SPEECH_PROB:
        return True
    duration = segment.end - segment.start
    if duration * _MAX_CHARACTERS_PER_SECOND < _characters(_normalized(segment)):
        return True
    overlap = min(segment.end, previous.end) - max(segment.start, previous.start)
    return overlap > 0.5 * min(duration, previous.end - previous.start)


def _is_loop(copies):
    text = _normalized(copies[0])
    short = len(text.split()) <= _SHORT_WORDS and _characters(text) <= _SHORT_CHARACTERS
    normal, compressed = _SHORT_LIMITS if short else _LONG_LIMITS
    ratio = max(getattr(segment, "compression_ratio", None) or 0 for segment in copies)
    return len(copies) >= (compressed if ratio > _LOOP_COMPRESSION_RATIO else normal)


def drop_false_repeats(segments):
    """
    Return the segments without the copies that Whisper made up.

    Consecutive segments with the same text are kept when each has its own time in the audio,
    so "No. No. No. Stop." survives. A copy is dropped when it covers the same audio as the
    one before, is too short to have been spoken, or was decoded from silence. A run that is
    too long to be real speech is a loop and is reduced to one segment.
    """
    runs = []
    for segment in segments:
        if runs and _normalized(segment) == _normalized(runs[-1][-1]):
            if not _is_false_copy(segment, runs[-1][-1]):
                runs[-1].append(segment)
        else:
            runs.append([segment])
    return [segment for run in runs for segment in (run[:1] if _is_loop(run) else run)]
