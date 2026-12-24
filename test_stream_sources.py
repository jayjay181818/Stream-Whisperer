"""Tell recordings from live streams, recover from silent servers and ignore the keyboard."""

import http.server
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
import unittest.mock
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import stream_source
from core.audio_reader import PcmReader, SAMPLE_RATE
from core.retry_policy import StreamUnavailableError
from gui.audio_worker import AudioWorker
import translator

SECONDS = 100
FORMATS = {"mp3": [], "ogg": ["-c:a", "libvorbis"], "aac": [], "ts": ["-c:a", "aac"], "opus": ["-c:a", "libopus"]}


class SlowModel:
    """Count samples. The delay lets a fast download run far ahead of the model."""

    supported_languages = ["en"]

    def __init__(self):
        self.samples = 0

    def transcribe(self, audio, **kwargs):
        time.sleep(0.05)
        self.samples += len(audio)
        segment = SimpleNamespace(text=f"Caption {self.samples}", start=0, end=1, avg_logprob=-0.1)
        return [segment], SimpleNamespace(language="en")


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        name = self.path.lstrip("/")
        try:
            if name.startswith(("radio", "silent", "chunkless")):
                return self.endless(name)
            if name == "live-ended.m3u8":
                name = "live.m3u8" if not self.server.ended.is_set() else "vod.m3u8"
            path = self.server.folder / name.partition("?")[0]
            if not path.is_file():
                return self.send_error(404)
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data[:len(data) // 2] if "?cut" in self.path else data)
        except OSError:
            pass  # the client closed the connection

    def endless(self, name):
        """Internet radio: no length. It either drops or keeps the connection open in silence."""
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        if not name.startswith("chunkless"):
            self.send_header("icy-name", "Test Radio")
        self.end_headers()
        data = (self.server.folder / "vod.mp3").read_bytes()
        self.wfile.write(data[:len(data) // 5])
        self.wfile.flush()
        if name.startswith("silent"):
            self.server.release.wait(60)


@unittest.skipUnless(shutil.which("ffmpeg"), "Requires FFmpeg on PATH")
class StreamSourceTests(unittest.TestCase):
    def test_protected_video_stops_with_an_explanation(self):
        """Streamlink will never open it, so retrying every ten seconds is pointless."""
        from streamlink.exceptions import PluginError

        error = PluginError("This plugin does not support protected videos, try yt-dlp instead")
        with unittest.mock.patch("streamlink.Streamlink.streams", side_effect=error):
            with self.assertRaisesRegex(stream_source.PermanentStreamError, "protected video"):
                stream_source.open_stream_audio("https://www.youtube.com/watch?v=sample")

    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.directory.cleanup)
        cls.folder = folder = Path(cls.directory.name)

        def encode(*args):
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"sine=frequency=440:sample_rate=48000:duration={SECONDS}", *args],
                           stdin=subprocess.DEVNULL, cwd=folder, check=True)

        for extension, options in FORMATS.items():
            encode(*options, f"vod.{extension}")
        encode("-c:a", "aac", "-hls_time", "10", "-hls_playlist_type", "vod", "-hls_list_size", "0", "vod.m3u8")
        playlist = (folder / "vod.m3u8").read_text()
        (folder / "live.m3u8").write_text(
            playlist.replace("#EXT-X-ENDLIST", "").replace("#EXT-X-PLAYLIST-TYPE:VOD\n", ""))
        for name in ("vod", "live"):
            (folder / f"{name}-master.m3u8").write_text(
                f'#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=64000,CODECS="mp4a.40.2"\n{name}.m3u8\n')

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.daemon_threads = True
        cls.server.folder, cls.server.requests = folder, []
        cls.server.release, cls.server.ended = threading.Event(), threading.Event()
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.addClassCleanup(cls.server.release.set)
        cls.root = f"http://127.0.0.1:{cls.server.server_port}/"

    def play(self, app, name, *, direct, retries=0, limit=20, on_retry=None):
        """Run a whole session. Returns samples heard, retries used and messages shown."""
        model, messages, used = SlowModel(), [], []

        def retry(*args, **kwargs):
            used.append(name)
            if on_retry:
                on_retry()
            return len(used) <= retries

        config = dict(url=self.root + name, direct_url=direct, task="transcribe", interval=5, use_vad=False,
                      preferred_quality="best", faster_whisper_args={"model_id": "tiny"}, save_transcripts=False)
        if app == "cli":
            def session():
                with patch("translator.setup_models", return_value=(model, None)), \
                        patch("translator.TranscriptLogger"), patch("translator.setup_logging"), \
                        patch("translator.close_session_logging"), patch("translator.get_logger") as logger, \
                        patch("translator.wait_for_retry_delay", side_effect=retry):
                    logger.return_value.info.side_effect = lambda text, *a: messages.append(text % a if a else text)
                    translator.main(**config)
        else:
            def session():
                worker = AudioWorker(config)
                worker.stream_status_changed.connect(messages.append)
                worker.error_occurred.connect(messages.append)
                with patch("gui.audio_worker.load_faster_whisper_model", return_value=(model, "cpu")), \
                        patch("gui.audio_worker.wait_for_retry_delay", side_effect=retry):
                    worker.run()

        thread = threading.Thread(target=session, daemon=True)
        thread.start()
        thread.join(limit)
        self.assertFalse(thread.is_alive(), f"{app} never finished {name}: {messages}")
        return model.samples / SAMPLE_RATE, len(used), messages

    def check_recording(self, app, name, direct):
        with self.subTest(app=app, name=name, direct=direct):
            seconds, retries, messages = self.play(app, name, direct=direct)
            self.assertAlmostEqual(seconds, SECONDS, delta=0.5)
            self.assertEqual(retries, 0)
            self.assertIn("Recording finished", messages)

    def test_streamlink_recordings_play_once_in_full(self):
        for app in ("cli", "gui"):
            self.check_recording(app, "vod-master.m3u8", False)
        self.check_recording("cli", "vod.m3u8", False)

    def test_direct_recordings_play_once_in_full(self):
        for name in ("vod.m3u8", "vod-master.m3u8", *(f"vod.{extension}" for extension in FORMATS)):
            self.check_recording("cli", name, True)
        self.check_recording("gui", "vod.m3u8", True)

    def test_recording_cut_short_is_not_reported_as_finished(self):
        for app, name in (("cli", "vod.ogg?cut"), ("gui", "vod.mp3?cut")):
            with self.subTest(app=app, name=name):
                seconds, retries, messages = self.play(app, name, direct=True)
                self.assertGreater(seconds, SECONDS / 4)
                self.assertEqual(retries, 0)
                self.assertNotIn("Recording finished", messages)

    def test_dropped_radio_reconnects(self):
        for app, name in (("cli", "radio.mp3"), ("gui", "radio.mp3"), ("cli", "chunkless.mp3")):
            with self.subTest(app=app, name=name):
                seconds, retries, messages = self.play(app, name, direct=True, retries=1)
                self.assertEqual(retries, 2)
                self.assertGreater(seconds, 0)
                self.assertNotIn("Recording finished", messages)

    def test_silent_direct_server_counts_as_a_drop(self):
        with patch("core.stream_source.DIRECT_STALL_SECONDS", 1.5, create=True):
            for app in ("cli", "gui"):
                with self.subTest(app=app):
                    seconds, retries, _ = self.play(app, "silent.mp3", direct=True, limit=12)
                    self.assertEqual(retries, 1)
                    self.assertGreater(seconds, 0)

    def test_live_broadcast_that_became_a_recording_is_not_replayed(self):
        self.addCleanup(self.server.ended.clear)
        with patch("core.stream_source.DIRECT_STALL_SECONDS", 1.5, create=True):
            for app in ("cli", "gui"):
                with self.subTest(app=app):
                    self.server.ended.clear()
                    seconds, retries, messages = self.play(
                        app, "live-ended.m3u8", direct=True, retries=1, on_retry=self.server.ended.set)
                    self.assertEqual(retries, 2)
                    self.assertGreater(seconds, 0)
                    self.assertLess(seconds, SECONDS)
                    self.assertNotIn("Recording finished", messages)

    def test_stop_is_immediate_while_the_server_is_silent(self):
        worker = AudioWorker(dict(url=self.root + "silent.mp3", direct_url=True, interval=30, use_vad=False,
                                  faster_whisper_args={"model_id": "tiny"}, save_transcripts=False))
        with patch("gui.audio_worker.load_faster_whisper_model", return_value=(SlowModel(), "cpu")):
            thread = threading.Thread(target=worker.run, daemon=True)
            thread.start()
            deadline = time.monotonic() + 10
            while not worker.retry_policy.has_connected and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(worker.retry_policy.has_connected)
            started = time.monotonic()
            worker.stop_processing()
            thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertLess(time.monotonic() - started, 2)

    def evidence(self, name, direct):
        source = stream_source.open_stream_audio(self.root + name, "best", direct_url=direct)
        try:
            return source.wait_for_evidence()
        finally:
            source.process.kill()
            source.process.wait()
            source.process.stdout.close()
            if source.process.stderr is not None:
                source.process.stderr.close()
            source.close()

    def test_evidence_decides_and_unknown_inputs_keep_the_guess(self):
        for name, direct, expected in (
            ("vod.m3u8", False, True), ("live.m3u8", False, False), ("live-master.m3u8", False, False),
            ("live.m3u8", True, False), ("live-master.m3u8", True, False), ("radio.mp3", True, False),
            ("vod.mp3", True, True), ("missing.mp3", True, None),
        ):
            with self.subTest(name=name, direct=direct):
                self.assertIs(self.evidence(name, direct), expected)
        for guess in (True, False):
            self.assertIs(stream_source.resolve_recording(stream_source.StreamAudio(None), guess), guess)

    def test_streamlink_file_download_is_a_recording_and_radio_is_live(self):
        for name, expected in (("vod.mp3", True), ("radio.mp3", False), ("chunkless.mp3", False)):
            with self.subTest(name=name):
                url, self.root = self.root, "httpstream://" + self.root
                try:
                    self.assertIs(self.evidence(name, False), expected)
                finally:
                    self.root = url

    def test_dash_manifest_and_muxed_streams(self):
        vod, live = (SimpleNamespace(mpd=SimpleNamespace(type=kind)) for kind in ("static", "dynamic"))
        reader = SimpleNamespace(streams=[None, None])
        for parts, expected in (((vod, vod), True), ((vod, live), False)):
            muxed = SimpleNamespace(substreams=parts)
            self.assertIs(stream_source._streamlink_evidence(muxed, reader, []), expected)

    def test_recording_never_times_out_but_live_does(self):
        for recording in (True, False):
            with self.subTest(recording=recording):
                read, write = os.pipe()
                with open(read, "rb", buffering=0) as pipe, open(write, "wb", buffering=0) as sender:
                    reader = PcmReader(pipe, recording=recording, stall_seconds=0.3)
                    sender.write(bytes(SAMPLE_RATE * 2))
                    self.assertTrue(reader.wait_for_audio())
                    deadline = time.monotonic() + 1.5
                    chunk = reader.read_chunk(5 * SAMPLE_RATE, 5 * SAMPLE_RATE,
                                              should_stop=lambda: time.monotonic() > deadline)
                    if recording:
                        self.assertIsNone(chunk)
                        self.assertEqual(reader.buffered_seconds, 1)
                    else:
                        # The audio heard before the stall is still delivered.
                        self.assertEqual(len(chunk.audio), SAMPLE_RATE)
                    reader.close()
                    sender.close()
                    reader._thread.join(2)

    def test_keyboard_input_does_not_reach_ffmpeg(self):
        script = ("import sys, time\n"
                  "from core.stream_source import open_stream_audio\n"
                  "source = open_stream_audio(sys.argv[1], direct_url=True)\n"
                  "time.sleep(0.5)\n"
                  "sys.stdout.write(str(len(source.process.stdout.read())))\n")
        result = subprocess.run([sys.executable, "-c", script, str(self.folder / "vod.ogg")],
                                input=b"q" * 64, capture_output=True, timeout=30,
                                cwd=Path(__file__).resolve().parent)
        self.assertAlmostEqual(int(result.stdout) / 2 / SAMPLE_RATE, SECONDS, delta=0.5)

    def test_media_piped_on_standard_input_still_works(self):
        with patch("subprocess.Popen") as popen:
            stream_source.open_stream_audio("pipe:0", direct_url=True, popen=popen)
        self.assertNotIn("stdin", popen.call_args.kwargs)
        self.assertNotIn("-nostdin", popen.call_args.args[0])

    def test_ended_broadcast_waits_for_its_return(self):
        source = stream_source.StreamAudio(None, evidence=lambda: True)
        source.start_probe()
        self.assertTrue(stream_source.resolve_recording(source, False))
        self.assertTrue(stream_source.resolve_recording(source, True, connected=True))
        with self.assertRaises(StreamUnavailableError):
            stream_source.resolve_recording(source, False, connected=True)


if __name__ == "__main__":
    unittest.main()
