# Stream Whisperer test results

## v1.1.3 · Windows · 23 December 2026

Run the standalone scripts listed in [AGENTS.md](../../AGENTS.md) from the activated virtual
environment. Use temporary settings for every test window. Only the FFmpeg recording fixture
needs the external decoder. The language detection and device diagnostics print information
for inspection. Native Metal checks are skipped outside macOS.

| Check | Result |
| --- | --- |
| Busy worker shutdown | Three sessions with an 8.3-second blocked operation kept the GUI responsive. Connect stayed disabled until the worker finished. |
| Reconnect | A local HTTP feed returned 503, audio, 503 and audio. Force Reconnect skipped one wait. Normal retries took about ten seconds. One model load and one transcript covered both segments. |
| Finite media | The CLI and GUI each delivered the ten-minute WAV plus a 1,234-sample tail to the counting model in order. No skipped samples or restarts. |
| Save failure | A partial replacement left a 62,000-byte file intact. Simulated flush and replacement failures preserved TXT, SRT, CSV and JSON. Retried captions appeared once. |
| CLI interruption | An interrupt during processing or the retry delay recovered a pending Japanese caption, closed the log and restored the previous handler. |
| Inference | Local speech worked with faster-whisper on CPU and CUDA. A deliberately missing CUDA library produced two successful CPU transcriptions. |
| Bilingual output | A temporary Windows CPU installation of pywhispercpp produced separate Spanish and English text with the language set to Spanish and with automatic detection. The test checked language routing and export fields. |
| Launchers | Python, Windows batch and Git Bash opened the offscreen application with temporary settings. All three reported a simulated failure through their exit status. |

A Windows process exited once with an access violation during development. A later trace
showed an intermittent native fault in CUDA driver initialisation. It also reproduced in a
standalone process. The exact cause of the first exit remains unknown. Device listing now
uses NVIDIA's inventory tool on Windows when available. The driver check runs separately
before GPU use. The session fell back to CPU during a driver fault. Twelve new GUI runs
used CUDA successfully after the driver recovered.

The standalone test suite completed in the live checkout and an exported source tree. All 12
test scripts exited successfully. Both device diagnostics ran with temporary GUI settings. The
diagnostic reports when a failing CUDA check makes the GPU tensor test unavailable.

The verification used generated audio and a local feed. Live services, native macOS and Linux,
and a continuous four-hour broadcast were outside this run. A separate four-hour transcript
fixture checked persistence of all 7,200 captions.
