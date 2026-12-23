"""Exercise complete file snapshots, interrupted writes and matching subtitle clocks."""

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.auto_save import AutoSaveManager
from core.config import AutoSaveConfig
from core.transcript_io import atomic_text
from gui.audio_worker import AudioWorker
from gui.export_manager import ExportManager


class SaveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def manager(self, fmt):
        return AutoSaveManager(AutoSaveConfig(save_transcripts=True, transcript_folder=str(self.root),
                                              transcript_format=fmt))

    def test_partial_write_never_replaces_the_destination(self):
        path = self.root / "working.txt"
        path.write_bytes(b"safe" * 15500)
        with self.assertRaises(OSError):
            with atomic_text(path) as handle:
                handle.write("partial replacement")
                raise OSError("disk full")
        self.assertEqual(path.read_bytes(), b"safe" * 15500)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_failed_flush_or_replace_retries_complete_snapshot(self):
        for fmt in ("txt", "json", "csv", "srt"):
            for failing in ("fsync", "replace"):
                with self.subTest(fmt=fmt, failing=failing):
                    manager = self.manager(fmt)
                    manager.start_new_session()
                    manager.add_transcript_entry("first", "23:59:59", start_seconds=0, end_seconds=2)
                    path = manager.transcript_path
                    good = path.read_bytes()
                    with patch(f"core.transcript_io.os.{failing}", side_effect=OSError("disk full")):
                        with self.assertRaises(OSError):
                            manager.add_transcript_entry("最後", "00:00:03", start_seconds=4, end_seconds=6)
                        self.assertEqual(path.read_bytes(), good)
                        self.assertEqual(len(manager.transcript_entries), 2)
                        self.assertFalse(list(self.root.glob("*.tmp")))
                        with self.assertRaises(OSError):
                            manager.finalize_session()
                    self.assertEqual(manager.finalize_session(), str(path))
                    saved = path.read_text("utf-8")
                    self.assertEqual(saved.count("first"), 1)
                    self.assertEqual(saved.count("最後"), 1)
                    manager.start_new_session()
                    self.assertNotEqual(manager.transcript_path, path)

    def test_unavailable_folder_can_recover_without_losing_the_first_caption(self):
        folder = self.root / "pending"
        worker = AudioWorker({"url": "twitch.tv/example", "save_transcripts": True,
                              "transcript_folder": str(folder)})
        warnings = []
        worker.save_warning.connect(warnings.append)
        worker._prepare_output()
        with patch.object(AutoSaveManager, "_ensure_directory_exists", side_effect=OSError("offline")):
            worker._publish_caption("first", "en", 1, 0, 1)
        self.assertIn("offline", warnings[0])
        worker._publish_caption("second", "en", 1, 1, 2)
        self.assertEqual(warnings[-1], "")
        text = worker.auto_save_manager.transcript_path.read_text("utf-8")
        self.assertEqual(text.count("first"), 1)
        self.assertEqual(text.count("second"), 1)

    def test_gui_signals_failure_then_recovers(self):
        worker = AudioWorker({"url": "twitch.tv/sample", "task": "translate",
                              "save_transcripts": True, "transcript_folder": str(self.root)})
        warnings = []
        worker.save_warning.connect(warnings.append)
        worker._prepare_output()
        with patch("core.transcript_io.os.replace", side_effect=PermissionError("blocked")):
            worker._publish_caption("first", "es", 0.9, 0, 2, "uno")
            self.assertIn("blocked", warnings[0])
        worker._publish_caption("second", "es", 0.9, 2, 4, "dos")
        self.assertEqual(warnings[-1], "")
        worker._finalize_output()
        saved = worker.auto_save_manager.transcript_path.read_text("utf-8")
        self.assertIn("first", saved)
        self.assertIn("second", saved)

    def test_session_logs_obey_threshold_and_omit_private_data(self):
        earlier = set()
        for level in ("DEBUG", "INFO", "WARNING", "ERROR"):
            worker = AudioWorker({"url": "https://example.test/secret-link", "save_logs": True,
                                  "log_folder": str(self.root), "log_level": level,
                                  "proxy_password": "secret-password", "twitch_auth_token": "secret-token"})

            def attempt():
                worker._connected()
                worker._publish_caption("secret-caption", "en", 1.0, 0, 2)
                worker._report_backend("secret-diagnostic")
                raise ValueError("secret-error")

            with patch("gui.audio_worker.shutil.which", return_value="ffmpeg"), \
                    patch.object(worker, "_establish_connection", attempt):
                worker.run()
            self.assertIsNone(worker._session_log)
            files = set(self.root.glob("*.log"))
            self.assertEqual(len(files - earlier), 1)
            log = next(iter(files - earlier)).read_text("utf-8")
            earlier = files
            self.assertIn("Session failed (ValueError)", log)
            self.assertEqual("Caption at" in log, level == "DEBUG")
            self.assertEqual("Session started" in log, level in ("DEBUG", "INFO"))
            self.assertEqual("Switching model backend" in log, level != "ERROR")
            self.assertNotIn("secret", log)

    def test_unwritable_log_does_not_disable_transcript(self):
        worker = AudioWorker({"url": "twitch.tv/example", "save_logs": True, "log_folder": str(self.root),
                              "save_transcripts": True, "transcript_folder": str(self.root)})
        warnings = []
        worker.log_warning.connect(warnings.append)
        with patch("gui.audio_worker.SessionLog.write", side_effect=OSError("disk full")):
            worker._prepare_output()
        self.assertEqual(len(warnings), 1)
        self.assertIsNone(worker._session_log)
        worker._publish_caption("still here", "en", 1.0, 0, 1)
        worker._finalize_output()
        self.assertIn("still here", worker.auto_save_manager.transcript_path.read_text("utf-8"))

    def test_auto_and_manual_subtitles_use_media_time(self):
        manager = self.manager("srt")
        manager.add_transcript_entry("one", "23:59:59", start_seconds=0.125, end_seconds=0.9996)
        manager.add_transcript_entry("two", "00:00:04", start_seconds=5.75, end_seconds=8.0)
        entries = [vars(item) for item in manager.transcript_entries]
        path = self.root / "manual.srt"
        self.assertTrue(ExportManager().export_transcript(entries, "srt", str(path)))
        self.assertEqual(path.read_bytes(), manager.transcript_path.read_bytes())
        self.assertEqual(path.read_text("utf-8"),
                         "1\n00:00:00,125 --> 00:00:01,000\none\n\n"
                         "2\n00:00:05,750 --> 00:00:08,000\ntwo\n\n")

    def test_bilingual_export_and_autosave_keep_metadata(self):
        for fmt in ("json", "csv"):
            manager = self.manager(fmt)
            manager.add_transcript_entry("hello", "09:32:10", "ja", 0.87, original_text="こんにちは",
                                         translated_text="hello", start_seconds=2.5, end_seconds=3.5)
            expected = vars(manager.transcript_entries[0])
            path = self.root / ("manual." + fmt)
            self.assertTrue(ExportManager().export_transcript([expected], fmt, str(path)))
            if fmt == "json":
                self.assertEqual(json.loads(path.read_text("utf-8"))["transcript"], [expected])
                self.assertEqual(json.loads(manager.transcript_path.read_text("utf-8"))["entries"], [expected])
                lines = self.root / "out.jsonl"
                self.assertTrue(ExportManager().export_transcript([expected], "jsonl", str(lines)))
                row = json.loads(lines.read_text("utf-8"))
                self.assertEqual(row["original_text"], "こんにちは")
                self.assertEqual(row["confidence"], 0.87)
            else:
                for output in (path, manager.transcript_path):
                    with output.open(encoding="utf-8", newline="") as handle:
                        row = list(csv.reader(handle))[1]
                    self.assertIn("こんにちは", row)
                    self.assertIn("0.87", row)


if __name__ == "__main__":
    unittest.main()
