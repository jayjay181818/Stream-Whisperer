# Stream Whisperer v1.0.9 Release Notes

> Never released on its own: these changes shipped in v1.1.0 (see `v1.1.0_CHANGELOG.MD`).
> Parts of the Streamlink notes below were superseded: v1.1.0 runs Streamlink in-process.

Release date: 2026-05-09

## Summary

This release restores Twitch stream connection support after Twitch API changes caused Streamlink failures with `Error: PersistedQueryNotFound`. It also adds verified Kick and YouTube Live support through Streamlink, improves Windows runtime stability with Faster-Whisper, adds a custom app icon, tightens token/proxy redaction, fixes shutdown hangs, and strengthens validation scripts so failures are reported honestly.

## Added

### Kick and YouTube Live Support

- Verified Streamlink `8.4.0` includes native `kick` and `youtube` plugins in the project virtual environment.
- Verified `https://kick.com/xtasia` resolves repeatedly through Streamlink and produces playable HLS stream URLs.
- Verified `https://www.youtube.com/watch?v=MXXEwEubQ58` resolves through Streamlink's YouTube plugin.
- Verified short FFmpeg audio extraction for both Kick and YouTube Live streams using 16 kHz mono PCM output.
- The app can pass Kick and YouTube Live URLs through the existing generic Streamlink path.

### App Icon

- Added a Stream Whisperer app icon under `assets/`.
- Added a transparent-corner PNG so the rounded app tile no longer sits inside a black square.
- Added a multi-size `.ico` for Windows window/taskbar use.
- `gui_translator.py` now sets the Qt app/window icon at runtime.
- Windows now receives an explicit AppUserModelID so Python-launched GUI windows group under the app identity more reliably.

## Fixed

### Twitch Streamlink Compatibility

- Updated Streamlink from `7.4.0` to `8.4.0` in `requirements.txt`.
- Verified Streamlink `8.4.0` can resolve the affected Twitch stream qualities:
  - `audio_only`
  - `160p`
  - `360p`
  - `480p`
  - `720p`
  - `1080p`
  - `worst`
  - `best`
- Resolves the Twitch connection failure:

```text
Error: PersistedQueryNotFound
```

### Twitch Auth Token Flow

- The GUI still stores the Twitch auth token locally through Qt `QSettings`.
- The Twitch token is now applied to the Python Streamlink preflight call used to fetch stream metadata.
- The same token is still passed to the Streamlink subprocess through `--twitch-api-header`.
- Streamlink launch messages now redact the Twitch token before writing to the GUI debug log.

### Windows Child Process Windows

- Streamlink and FFmpeg subprocesses are now launched with hidden-window flags on Windows.
- This prevents extra black console windows from appearing while transcription is running.
- The direct-URL FFmpeg path also uses the hidden subprocess launch path.

### Faster-Whisper Runtime Fallback

- The CLI now falls back to Faster-Whisper automatically when OpenAI Whisper is not installed.
- Faster-Whisper now defaults to the selected model ID when no local CTranslate2 model path is provided.
- The default Faster-Whisper device is now `auto` instead of forcing CUDA.
- GUI model-load failures now report actionable backend errors instead of falling through into a missing `whisper` import.
- Removed runtime imports of `whisper.audio.SAMPLE_RATE`; runtime paths now use the existing 16 kHz constant.

### Stream Manager Import Path

- Repaired `core.stream_manager` so it no longer imports the missing `core.resource_manager`.
- Replaced broken managed-subprocess calls with the existing `core.process_manager.ProcessManager`.
- Removed stale runtime dependency on OpenAI Whisper from the stream manager.

### Shutdown and Reconnection

- GUI stop handling now uses bounded waits instead of blocking indefinitely.
- Worker cleanup is idempotent and avoids `QThread.terminate()` except as a last-resort close fallback.
- CLI reconnection delay is now applied consistently across FFmpeg, network, subprocess, filesystem, and generic connection errors.

### Transcript Rendering and Logging

- Transcript text is HTML-escaped before being wrapped in colored spans.
- Transcript-bearing debug `print()` calls were removed or routed through the GUI debug log without exposing transcript text.
- Streamlink debug output now redacts Twitch tokens and proxy credentials before display.

### Export Correctness

- SRT export now writes valid `HH:MM:SS,mmm` timestamps instead of malformed `00:HH:MM:SS` values.
- Real-time JSON append no longer overwrites prior entries when existing JSON cannot be parsed.
- JSONL is now the preferred real-time export format.

## Changed

### Streamlink Flags

- Removed the deprecated `--twitch-disable-ads` flag.
- Streamlink 8.x handles Twitch ad filtering behavior internally, so the explicit flag is no longer needed.

### GUI Launcher

- `start_gui.py` now prepends `.venv/Scripts` to `PATH` before launching the GUI.
- This ensures the GUI subprocesses use the project virtual environment's `streamlink.exe` instead of another Streamlink installation elsewhere on the system.
- CLI, GUI worker, and stream manager now also prefer the Streamlink executable installed beside the currently running Python interpreter.

### Test Scripts

- `test_minimal_gui.py` now reuses a single `QApplication` and exits nonzero on failure.
- `test_search_filters.py` now fails if expected sample transcript matches are not found.
- `test_whisper_cpp_integration.py` now uses current `MainWindow` and `ModelManager` APIs and safely skips Metal-only checks on Windows.
- Added focused runtime smoke checks for SRT timestamp formatting, HTML escaping, `large-v3` model config, and CLI Faster-Whisper fallback config.

## Verification

The following checks were run:

```text
STREAMLINK_PY_VERSION=8.4.0
PY_SESSION_STREAMS_OK=True
VENV_CLI_VERSION=streamlink 8.4.0
VENV_CLI_RC=0
KICK_PLUGIN_AVAILABLE=True
KICK_XTASIA_RESOLVE_ATTEMPTS=3
KICK_XTASIA_RESOLVE_RC=0
KICK_AUDIO_SMOKE_BYTES=64000
YOUTUBE_LIVE_RESOLVE_RC=0
YOUTUBE_LIVE_AUDIO_SMOKE_BYTES=64000
```

Python syntax checks:

```powershell
.\.venv\Scripts\python.exe -m py_compile gui\audio_worker.py gui_translator.py start_gui.py
.\.venv\Scripts\python.exe -m compileall -q -x "\.venv|__pycache__" .
```

Import and GUI/offscreen checks:

```powershell
.\.venv\Scripts\python.exe -B -c "import translator, gui.main_window, gui.audio_worker, gui.model_manager, core.config, core.process_manager, core.auto_save, core.stream_manager"
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe test_minimal_gui.py
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe test_search_filters.py
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe quick_gui_test.py
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe test_runtime_smoke.py
.\.venv\Scripts\python.exe test_metal_language_detection.py
.\.venv\Scripts\python.exe test_whisper_cpp_integration.py
```

## Upgrade Notes

After pulling this release, update the local environment:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade streamlink==8.4.0
```

If launching with `python start_gui.py`, the launcher now selects the virtual environment's Streamlink automatically.

For Kick and YouTube Live URLs, use the normal stream URL field. Known-good examples from verification:

```text
https://kick.com/xtasia
https://www.youtube.com/watch?v=MXXEwEubQ58
```
