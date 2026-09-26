# Auto-Reconnection

Stream Whisperer reconnects automatically when a stream goes offline or the connection drops,
using a fixed policy shared by the GUI and CLI (`core/retry_policy.py`). The loaded model is kept
between reconnections.

## Retry policy

| Situation | Behaviour |
|-----------|-----------|
| Channel offline when you start | Retry every 10 seconds until it goes live (no limit) |
| Stream drops after it was connected | Retry every 10 seconds; stop if it stays offline for 120 seconds |
| Stream comes back | The 120-second timer resets |

Retries are cancelled promptly when you press Stop.

## GUI

In **Settings → Auto-Reconnection**:

- **Enable Auto-Reconnection** (on by default): turn the retry policy on or off.
- **Force Reconnect**: drop the current connection and reconnect immediately (skipping the
  10-second wait), or start a new session if auto-reconnection already gave up.

Status messages show how long the stream has been offline and when the app will stop trying.

## CLI

```bash
# Auto-reconnection is on by default
python translator.py twitch.tv/channel

# Disable it
python translator.py twitch.tv/channel --disable_auto_reconnect
```

`--max_reconnect_attempts`, `--reconnect_delay` and `--disable_exponential_backoff` from older
versions are still accepted so existing scripts keep working, but they are ignored (a note is
printed).
