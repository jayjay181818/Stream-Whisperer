"""Exercise audio and connection handling with local PCM and scripted model responses."""

import io
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import unquote, urlsplit

import numpy as np

import translator
from core.captions import RingBuffer
from core.audio_reader import AudioChunk, SAMPLE_RATE
from core.retry_policy import OfflineRetryPolicy, StreamUnavailableError
from core.stream_source import build_proxy_url, is_twitch_url, streamlink_url
from core.streaming import StreamingTranscriber, Word
from core.whisper_cpp import transcribe_whisper_cpp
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
        with self.assertRaises(StreamUnavailableError):
            worker._process_audio_stream()
        self.assertFalse(worker.retry_policy.has_connected)
        now = [1.0]
        worker.retry_policy = OfflineRetryPolicy(clock=lambda: now[0])
        worker.retry_policy.mark_connected()
        worker.retry_policy.mark_offline()
        for attempt in range(1, 13):
            now[0] += 10
            self.assertTrue(worker._establish_connection())
            with self.assertRaises(StreamUnavailableError):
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
        self.assertEqual(events[0][-2:], (0.0, 1.0))
        self.assertEqual(worker.auto_save_manager.add_transcript_entry.call_args.kwargs["original_text"], "こんにちは")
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
        worker._process_audio_stream()
        self.assertEqual(len(events), 5)

    def test_english_only_model_rejects_incompatible_source_before_opening_stream(self):
        worker = AudioWorker({"url": "twitch.tv/example", "model": "small.en", "language": "ja"})
        with patch.object(worker, "_load_model") as load, patch.object(worker, "open_stream_with_proxy") as opened:
            with self.assertRaisesRegex(ValueError, "multilingual"):
                worker._establish_connection()
            load.assert_not_called()
            opened.assert_not_called()

    def test_model_cached_with_vad_disabled(self):
        worker = AudioWorker(dict(url="twitch.tv/sample", use_vad=False, device="cpu",
                                  faster_whisper_args={"model_id": "tiny"}))
        worker.open_stream_with_proxy = Mock(return_value=(object(), None))
        with patch("core.utils.import_faster_whisper") as backend:
            self.assertTrue(worker._establish_connection())
            worker.is_reconnecting = True
            self.assertTrue(worker._establish_connection())
            backend.return_value.WhisperModel.assert_called_once()

    def test_device_probe_survives_crash_timeout_and_malformed_output(self):
        from core.utils import cuda_device_count
        self.addCleanup(cuda_device_count.cache_clear)
        for outcome, expected in [
            (SimpleNamespace(returncode=0xC0000005, stdout=b"1"), 0),
            (subprocess.TimeoutExpired("probe", 3), 0),
            (SimpleNamespace(returncode=0, stdout=b"invalid"), 0),
            (SimpleNamespace(returncode=0, stdout=b"2"), 2),
        ]:
            cuda_device_count.cache_clear()
            with patch("core.utils.sys.platform", "win32"), \
                    patch("core.utils._windows_gpu_count", return_value=None), \
                    patch("core.utils.subprocess.run", side_effect=[outcome]) as run:
                self.assertEqual(cuda_device_count(), expected)
                self.assertEqual(cuda_device_count(), expected)
                run.assert_called_once()
                self.assertTrue(run.call_args.args[0][-1].endswith("cuda_probe.py"))
                self.assertGreater(run.call_args.kwargs["timeout"], 0)

    def test_driver_fault_preserves_gpu_menu_and_isolated_cpu_fallback(self):
        from core.utils import cuda_device_count, load_faster_whisper_model
        cuda_device_count.cache_clear()
        self.addCleanup(cuda_device_count.cache_clear)
        with patch("core.utils.sys.platform", "win32"), \
                patch("core.utils._windows_gpu_count", return_value=1), \
                patch("core.utils._probe_cuda_driver", return_value=None) as probe, \
                patch("core.utils.ctranslate2_cuda_available") as native, \
                patch("core.utils.import_faster_whisper") as backend:
            self.assertEqual(cuda_device_count(), 1)
            probe.assert_not_called()
            warnings = []
            for requested in ("cuda", "auto"):
                _, device = load_faster_whisper_model("base", requested, report=warnings.append)
                self.assertEqual(device, "cpu")
                self.assertEqual(backend.return_value.WhisperModel.call_args.kwargs["device"], "cpu")
            native.assert_not_called()
            self.assertEqual(len(warnings), 2)
            self.assertEqual(cuda_device_count(), 1)

    def test_failed_windows_probe_prevents_direct_torch_cuda_initialization(self):
        from core.utils import torch_cuda_available
        torch = Mock()
        with patch("core.utils.sys.platform", "win32"), patch("core.utils._probe_cuda_driver", return_value=None):
            self.assertFalse(torch_cuda_available(torch))
            torch.cuda.is_available.assert_not_called()

    def test_failed_lazy_cuda_encode_is_never_retried(self):
        from core.utils import load_faster_whisper_model
        attempts = []
        gpu = Mock()
        cpu = Mock()

        def fail_on_iteration():
            attempts.append("first encode")
            raise RuntimeError("missing CUDA library")
            yield

        gpu.transcribe.return_value = (fail_on_iteration(), None)
        with patch("core.utils.import_faster_whisper") as backend, patch("core.utils._probe_cuda_driver", return_value=1):
            factory = backend.return_value.WhisperModel
            factory.side_effect = [gpu, cpu]
            messages = []
            model, device = load_faster_whisper_model("small", "cuda", report=messages.append)
        self.assertIs(model, cpu)
        self.assertEqual(device, "cpu")
        self.assertEqual(attempts, ["first encode"])
        self.assertEqual(gpu.transcribe.call_count, 1)
        self.assertEqual(factory.call_args.kwargs, {"device": "cpu", "compute_type": "int8"})
        self.assertIn("CPU", messages[0])

    def test_mps_load_failure_uses_cpu_and_retains_fallback(self):
        worker = AudioWorker(dict(url="twitch.tv/sample", use_vad=False, device="mps"))
        worker.open_stream_with_proxy = Mock(return_value=(object(), None))
        cpu = object()
        whisper = SimpleNamespace(load_model=Mock(side_effect=[RuntimeError("SparseMPS"), cpu]))
        with patch.dict(sys.modules, {"whisper": whisper, "whispercpp": None, "pywhispercpp.model": None, "torch": Mock()}), \
                patch("gui.audio_worker.sys.platform", "darwin"):
            self.assertTrue(worker._establish_connection())
            self.assertTrue(worker._establish_connection())
        self.assertIs(worker.model, cpu)
        self.assertEqual(worker.current_device, "cpu")
        self.assertEqual(whisper.load_model.call_count, 2)

    def test_pywhispercpp_uses_source_language_and_resets_translate_between_passes(self):
        for language in (None, "es"):
            with self.subTest(language=language):
                worker = worker_for(bytes(2 * SAMPLE_RATE), language=language, task="translate",
                                    faster_whisper_args=None, whisper_cpp_args={"model_name": "tiny"})
                worker.model.auto_detect_language.return_value = (("es", 0.96), {})
                worker.model.transcribe.side_effect = [[SimpleNamespace(text="Hello")], [SimpleNamespace(text="Hola")]]
                entries = []
                worker.transcript_ready.connect(lambda *args: entries.append(args))
                worker._process_audio_stream()
                self.assertEqual(entries[0][2:5], ("es", "Hola", "Hello"))
                self.assertEqual([c.kwargs for c in worker.model.transcribe.call_args_list],
                                 [{"language": "es", "translate": True}, {"language": "es", "translate": False}])
                self.assertEqual(worker.model.auto_detect_language.call_count, 0 if language else 1)

    def test_whispercpp_params_and_string_output(self):
        params = Mock()
        params.with_language.return_value = params
        params.with_translate.return_value = params
        params.build.return_value = params
        context = SimpleNamespace(full_lang_id=Mock(return_value=3), lang_id_to_str=Mock(return_value="es"))
        model = SimpleNamespace(params=params, context=context, transcribe=Mock(return_value=" Hello "))
        self.assertEqual(transcribe_whisper_cpp(model, b"", None, True), {"text": "Hello", "language": "es"})
        params.with_language.assert_called_once_with("auto")
        params.with_translate.assert_called_once_with(True)
        model.transcribe.assert_called_once_with(b"")

    def test_mps_runtime_fallback_persists_through_reconnect(self):
        worker = worker_for(bytes(4 * SAMPLE_RATE), task="translate", language="es",
                            faster_whisper_args=None, enable_dual_processing=False)
        worker.current_device = "mps"
        worker.model.transcribe.side_effect = NotImplementedError("unsupported MPS operator")
        cpp = Mock()
        cpp.transcribe.return_value = [SimpleNamespace(text="Hello")]
        with patch("gui.audio_worker.sys.platform", "darwin"), \
                patch("gui.audio_worker.load_whisper_cpp", return_value=cpp) as load:
            worker._process_audio_stream()
            worker._establish_connection()
            self.assertIs(worker.model, cpp)
            self.assertTrue(worker.processing_config["whisper_cpp_args"])
            self.assertEqual(cpp.transcribe.call_count, 2)
            self.assertEqual(cpp.transcribe.call_args.kwargs, {"language": "es", "translate": True})
            load.assert_called_once()

    def test_streaming_history_keeps_prompt_and_overlap_bounded(self):
        streamer = StreamingTranscriber(None, prompt_chars=30)
        words = [Word(i, i + 1, f" word-{i}") for i in range(10000)]
        streamer.committed = words.copy()
        streamer.offset = 9990
        prompt = streamer._prompt()
        streamer._prune_history()
        self.assertEqual(prompt, streamer._prompt())
        self.assertEqual(streamer.committed[-10:], words[-10:])
        self.assertLess(len(streamer.committed), 16)
        streamer.offset = 10000
        streamer._prune_history()
        self.assertEqual(streamer.committed, words[-5:])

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
        buffer = RingBuffer(3)
        for value in ["old", "a", "b", "b"]:
            buffer.append(value)
        self.assertTrue(buffer.has_repetition())
        buffer.clear()
        for value in ["old", "a", "b", "a"]:
            buffer.append(value)
        self.assertFalse(buffer.has_repetition())


if __name__ == "__main__":
    unittest.main()
