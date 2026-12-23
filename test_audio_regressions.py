"""Exercise audio and connection handling with local PCM and scripted model responses."""

import io
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import unquote, urlsplit

import numpy as np

import translator
from core.audio_reader import AudioChunk, SAMPLE_RATE
from core.retry_policy import OfflineRetryPolicy
from core.stream_source import build_proxy_url, is_twitch_url, streamlink_url
from core.streaming import StreamingTranscriber, Word
from gui.audio_worker import AudioWorker


def segment(text):
    word = SimpleNamespace(start=0, end=0.4, word=text)
    result = SimpleNamespace(start=0, end=0.5, avg_logprob=-0.1, text=text, words=[word])
    return iter([result]), SimpleNamespace(language="en")


def worker_for(data=b"", **options):
    config = dict(url="twitch.tv/sample", faster_whisper_args={"model_id": "tiny"},
                  interval=1, use_vad=False, task="transcribe", max_merged_intervals=1)
    config.update(options)
    worker = AudioWorker(config)
    worker.model = Mock()
    worker.open_stream_with_proxy = Mock(return_value=(SimpleNamespace(stdout=io.BytesIO(data)), None))
    assert worker._establish_connection()
    return worker


class AudioTests(unittest.TestCase):
    def test_channel_cleanup_preserves_video_and_player_parameters(self):
        for url in ("https://www.twitch.tv/videos/123?t=1m", "https://twitch.tv/user/clip/Foo",
                    "https://clips.twitch.tv/Example", "https://player.twitch.tv/?video=123",
                    "https://example.test/twitch.tv/user", "https://nottwitch.tv/user"):
            self.assertEqual(streamlink_url(url), url)
        self.assertEqual(streamlink_url("https://www.twitch.tv/name/?ref=test"), "twitch.tv/name")
        self.assertEqual(streamlink_url("https://www.twitch.tv/popout/name/chat"), "twitch.tv/name")
        self.assertFalse(is_twitch_url("https://nottwitch.tv/user"))
        self.assertFalse(is_twitch_url("https://example.test/twitch.tv/name"))
        self.assertTrue(is_twitch_url("twitch.tv/name"))

    def test_proxy_round_trip_and_safe_errors(self):
        user, password = "name:/?#@", " fake/#?@:% "
        url = build_proxy_url("HTTP", "localhost", 8080, user, password)
        parts = urlsplit(url)
        self.assertEqual(unquote(parts.username), user)
        self.assertEqual(unquote(parts.password), password)
        self.assertEqual(parts.hostname, "localhost")
        self.assertEqual(build_proxy_url("https", "::1", 80), "https://[::1]:80")
        with self.assertRaises(ValueError):
            build_proxy_url("http", "name:password@host", 80)
        worker = AudioWorker({"url": "twitch.tv/sample"})
        messages = []
        worker.stream_status_changed.connect(messages.append)
        worker.debug_log.connect(messages.append)
        with patch("gui.audio_worker.open_stream_audio", side_effect=RuntimeError(url)) as opened:
            with self.assertRaises(ConnectionError) as raised:
                worker.open_stream_with_proxy("twitch.tv/sample", False, "best", {
                    "host": "localhost", "port": 8080, "username": user, "password": password,
                })
        self.assertEqual(opened.call_args.kwargs["proxy_url"], url)
        self.assertNotIn("fake", " ".join(messages + [str(raised.exception)]))

    def test_first_audio_controls_offline_clock_in_both_apps(self):
        worker = worker_for()
        self.assertFalse(worker.retry_policy.has_connected)
        worker._process_audio_stream()
        self.assertFalse(worker.retry_policy.has_connected)
        now = [1.0]
        worker.retry_policy = OfflineRetryPolicy(clock=lambda: now[0])
        worker.retry_policy.mark_connected()
        worker.retry_policy.mark_offline()
        for attempt in range(1, 13):
            now[0] += 10
            self.assertTrue(worker._establish_connection())
            worker._process_audio_stream()
            self.assertEqual(worker.retry_policy.should_stop_after_timeout(), attempt == 12)
        callback = Mock()
        for data in (b"", bytes(2 * SAMPLE_RATE)):
            translator.handle_audio_stream(SimpleNamespace(stdout=io.BytesIO(data)), None,
                                           SimpleNamespace(no_speech=lambda audio: True),
                                           worker.processing_config, {}, on_audio=callback)
        callback.assert_called_once()

    def test_chosen_language_is_used_for_both_passes_and_auto_save(self):
        worker = worker_for(bytes(2 * SAMPLE_RATE), language="ja", task="translate")
        worker.model.transcribe.side_effect = [segment("hello"), segment("こんにちは")]
        worker.auto_save_manager = Mock(transcript_entries=[])
        events = []
        worker.transcript_ready.connect(lambda *args: events.append(args))
        worker._process_audio_stream()
        self.assertEqual(events[0][2:5], ("ja", "こんにちは", "hello"))
        calls = worker.model.transcribe.call_args_list
        self.assertEqual([(c.kwargs["language"], c.kwargs["task"]) for c in calls],
                         [("ja", "translate"), ("ja", "transcribe")])
        self.assertEqual(worker.auto_save_manager.add_transcript_entry.call_args.args[2], "ja")

    def test_success_resets_error_count(self):
        worker = worker_for(bytes(20 * SAMPLE_RATE))
        worker.model.transcribe.side_effect = [
            item for _ in range(5) for item in (ValueError("bad chunk"), segment("ok"))]
        events = []
        worker.transcript_ready.connect(lambda *args: events.append(args))
        with patch("gui.audio_worker.time.sleep"):
            worker._process_audio_stream()
        self.assertEqual(len(events), 5)

    def test_model_cached_with_vad_disabled(self):
        worker = AudioWorker(dict(url="twitch.tv/sample", use_vad=False, device="cpu",
                                  faster_whisper_args={"model_id": "tiny"}))
        worker.open_stream_with_proxy = Mock(return_value=(object(), None))
        with patch("gui.audio_worker.import_faster_whisper") as backend:
            self.assertTrue(worker._establish_connection())
            worker.is_reconnecting = True
            self.assertTrue(worker._establish_connection())
            backend.return_value.WhisperModel.assert_called_once()

    def test_mps_load_failure_uses_cpu_and_retains_fallback(self):
        worker = AudioWorker(dict(url="twitch.tv/sample", use_vad=False, device="mps"))
        worker.open_stream_with_proxy = Mock(return_value=(object(), None))
        cpu = object()
        whisper = SimpleNamespace(load_model=Mock(side_effect=[RuntimeError("SparseMPS"), cpu]))
        with patch.dict(sys.modules, {"whisper": whisper, "whispercpp": None, "torch": Mock()}), \
                patch("gui.audio_worker.sys.platform", "darwin"):
            self.assertTrue(worker._establish_connection())
            self.assertTrue(worker._establish_connection())
        self.assertIs(worker.model, cpu)
        self.assertEqual(worker.current_device, "cpu")
        self.assertEqual(whisper.load_model.call_count, 2)

    def test_streaming_keeps_separate_repetitions(self):
        streamer = StreamingTranscriber(None)
        streamer.committed = [Word(0, 0.6, "Yes.")]
        for start in (0.6, 1, 60):
            repeat = Word(start, start + 0.4, "Yes.")
            self.assertEqual(streamer._new_words([repeat]), [repeat])
        self.assertEqual(streamer._new_words([Word(0.55, 0.73, "Yes.")]), [])

    def test_streaming_flushes_each_side_of_a_gap(self):
        worker = worker_for(language="es", streaming_mode=True)
        worker.model.transcribe.side_effect = [segment("antes"), segment("después")]
        audio = np.zeros(SAMPLE_RATE, np.float32)
        reader = Mock()
        reader.read_chunk.side_effect = [
            AudioChunk(audio, 0, SAMPLE_RATE, 0, 0, 0),
            AudioChunk(audio, 4 * SAMPLE_RATE, 5 * SAMPLE_RATE, 0, 0, 3 * SAMPLE_RATE), None]
        events = []
        worker.transcript_ready.connect(lambda *args: events.append((args[0], args[2])))
        worker._process_audio_streaming(reader, "es", False, {})
        self.assertEqual(events, [("antes", "es"), ("después", "es")])

    def test_streaming_looks_for_speech_in_the_whole_merged_chunk(self):
        worker = worker_for(streaming_mode=True)
        audio = np.zeros(4 * SAMPLE_RATE, np.float32)
        audio[:SAMPLE_RATE] = 0.5
        reader = Mock()
        reader.read_chunk.side_effect = [AudioChunk(audio, 0, len(audio), 0, 0, 0), None]
        worker.vad = SimpleNamespace(no_speech=lambda samples: not samples.any())
        worker.model.transcribe.return_value = segment("heard")
        worker._process_audio_streaming(reader, None, True, {})
        worker.model.transcribe.assert_called_once()

    def test_repetition_follows_ring_order(self):
        buffer = translator.RingBuffer(3)
        for value in ["old", "a", "b", "b"]:
            buffer.append(value)
        self.assertTrue(buffer.has_repetition())
        buffer.clear()
        for value in ["old", "a", "b", "a"]:
            buffer.append(value)
        self.assertFalse(buffer.has_repetition())


if __name__ == "__main__":
    unittest.main()
