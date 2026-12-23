# Auto-Reconnection

Stream Whisperer reconnects automatically when a stream goes offline or the connection drops,
using a fixed policy shared by the GUI and CLI (`core/retry_policy.py`). The loaded model is kept
between reconnections.

## Retry policy

| Situation | Behaviour |
|-----------|-----------|
| Channel offline when you start | Retry every 10 seconds until it goes live (no limit) |
| Stream drops after it was connected | Retry every 10 seconds; stop if it stays offline for 120 seconds |
| Audio resumes | The 120-second timer resets when FFmpeg delivers decoded samples |
| Missing FFmpeg, invalid settings, unsupported address or failed model load | End the session with an error |
| Local file, recognised direct media URL, Twitch video or clip | Process once and stop at the end |

Starting FFmpeg by itself never counts as a successful connection. A temporary connection failure
is shown in the status area without a modal dialog. One transcript session and one model are
kept across reconnects. Each attempt releases its own FFmpeg process and Streamlink reader.

**Stop** cancels a retry delay promptly. If a library call is already running, the app waits for
it to return before finalising the transcript. The window remains responsive. The offline
deadline is checked between attempts and while waiting for the first audio of a retry.
A blocking network request can take the elapsed time past the deadline.

## GUI

In **Settings → Auto-Reconnection**:

- **Enable Auto-Reconnection** (on by default): turn the retry policy on or off.
- **Force Reconnect**: drop the current connection and reconnect immediately (skipping the
  10-second wait), or start a new session if auto-reconnection already gave up.

Status messages show the retry count and time remaining. **Force Reconnect** skips a pending
wait. **Connect** stays disabled until the worker finishes. If a final write fails during Close,
the app keeps the captions available for manual export.

## CLI

Ctrl+C interrupts playback or a retry and runs session cleanup. The CLI returns a non-zero
exit status on invalid arguments, terminal setup errors or an unsuccessful final save.

```bash
# Auto-reconnection is on by default
python translator.py twitch.tv/channel

# Disable it
python translator.py twitch.tv/channel --disable_auto_reconnect
```

`--max_reconnect_attempts`, `--reconnect_delay` and `--disable_exponential_backoff` from older
versions are still accepted so existing scripts keep working, but they are ignored (a note is
printed).
