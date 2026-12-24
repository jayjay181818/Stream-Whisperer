"""Check the installer's honesty, the pinned versions, CSV encoding and the CI workflow."""

import csv
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import install_gui
from core.auto_save import AutoSaveManager
from core.config import AutoSaveConfig
from gui.export_manager import ExportManager

ROOT = Path(__file__).resolve().parent
BOM = b"\xef\xbb\xbf"
CAPTION = "こんにちは、世界"


class InstallerTests(unittest.TestCase):
    """No test may start a real process: every subprocess call goes to a fake."""

    def run_installer(self, answers, *, fail=(), gpu=True, missing=("streamlink",), platform="win32"):
        """Run the installer. Any command containing a `fail` string exits with an error."""
        self.commands = []

        def result(command, **_kwargs):
            line = " ".join(map(str, command))
            self.commands.append(line)
            return SimpleNamespace(returncode=int(any(text in line for text in fail)),
                                   stdout="GPU 0: test", stderr="simulated failure")

        def check_call(command, **kwargs):
            if result(command, **kwargs).returncode:
                raise subprocess.CalledProcessError(1, command)
            return 0

        output = io.StringIO()
        with patch.object(install_gui.subprocess, "run", side_effect=result), \
                patch.object(install_gui.subprocess, "check_call", side_effect=check_call), \
                patch.object(install_gui, "check_dependencies", return_value=list(missing)), \
                patch.object(install_gui, "check_system_requirements", return_value=True), \
                patch.object(install_gui, "detect_nvidia_gpu", return_value=gpu), \
                patch.object(install_gui, "detect_apple_silicon", return_value=platform == "darwin"), \
                patch.object(install_gui.sys, "platform", platform), \
                patch.object(install_gui, "create_desktop_shortcut") as self.shortcut, \
                patch("builtins.input", side_effect=answers), redirect_stdout(output):
            try:
                code = install_gui.main()
            except SystemExit as exc:
                code = exc.code
            except KeyboardInterrupt:
                # Left alone, this would end the whole test run.
                raise AssertionError("Ctrl+C escaped from the installer") from None
        self.output = output.getvalue()
        self.pip = [line for line in self.commands if " -m pip " in line]
        return code or 0

    def assert_failed(self, code):
        self.assertNotEqual(code, 0)
        self.assertNotIn("completed successfully", self.output)
        self.assertNotIn("Ready!", self.output)

    def test_ctrl_c_or_closed_input_at_any_prompt_installs_nothing(self):
        for signal in (KeyboardInterrupt, EOFError):
            for answers in ([signal], ["y", signal]):
                with self.subTest(signal=signal.__name__, answers=len(answers)):
                    self.assert_failed(self.run_installer(answers))
                    self.assertEqual(self.pip, [])
                    self.assertIn("cancelled", self.output)

    def test_ctrl_c_during_pip_is_reported_as_cancelled(self):
        with patch.object(install_gui, "run_pip", side_effect=KeyboardInterrupt):
            self.assert_failed(self.run_installer(["y", "cpu"]))
        self.assertIn("cancelled", self.output)

    def test_declining_installs_nothing(self):
        self.assert_failed(self.run_installer(["n"]))
        self.assertEqual(self.pip, [])

    def test_every_failed_step_is_reported(self):
        for fail, choice, step in (
            ("requirements-gui.txt", "cpu", "requirements-gui.txt"),
            ("--force-reinstall torch", "cpu", "PyTorch"),
            ("import PySide6", "cpu", "Loading the installed packages"),
            ("cu128", "cuda", "PyTorch with CUDA support"),
            ("torch.cuda.is_available", "cuda", "CUDA check"),
        ):
            with self.subTest(fail=fail):
                self.assert_failed(self.run_installer(["y", choice], fail=[fail]))
                self.assertIn(step, self.output.split("These steps failed:")[1])

    def test_failed_metal_install_is_reported(self):
        code = self.run_installer(["y", "metal", "n"], fail=["pywhispercpp"], gpu=False, platform="darwin")
        self.assert_failed(code)
        self.assertIn("Metal acceleration (pywhispercpp)", self.output)

    def test_failed_cuda_build_still_installs_the_cpu_version(self):
        self.run_installer(["y", "cuda"], fail=["cu128"])
        self.assertTrue(any("--force-reinstall torch" in line and "cu128" not in line for line in self.pip))
        self.assertTrue(self.pip[-1].endswith("requirements-gui.txt"))

    def test_success_uses_the_pinned_versions(self):
        for choice, ready in (("cuda", "CUDA Acceleration Ready"), ("cpu", "CPU Mode Configured")):
            with self.subTest(choice=choice):
                self.assertEqual(self.run_installer(["y", choice]), 0)
                self.assertIn("completed successfully", self.output)
                self.assertIn(ready, self.output)
                # The requirements come last, so nothing can move past a pin afterwards.
                self.assertTrue(self.pip[-1].endswith("requirements-gui.txt"))
                self.assertFalse([line for line in self.pip if "faster-whisper" in line or "git+" in line])

    def test_cancelling_the_shortcut_keeps_the_finished_installation(self):
        self.assertEqual(self.run_installer(["y", "cpu", KeyboardInterrupt], gpu=False, platform="linux"), 0)
        self.shortcut.assert_not_called()
        self.assertIn("completed successfully", self.output)


class RequirementTests(unittest.TestCase):
    def test_pins_and_security_minimums(self):
        lines = {line.strip() for line in (ROOT / "requirements.txt").read_text("utf-8").splitlines()}
        for line in ("faster-whisper==1.2.1", "ctranslate2==4.9.4", "streamlink==8.6.3", "urllib3>=2.8.1",
                     "requests>=2.34.2", "certifi>=2026.11.20", "idna>=3.22", "lxml>=6.2.1"):
            self.assertIn(line, lines)
        self.assertIn("-r requirements.txt", (ROOT / "requirements-gui.txt").read_text("utf-8"))


class WorkflowTests(unittest.TestCase):
    def test_workflow_picks_up_new_scripts_and_limits_itself(self):
        text = (ROOT / ".github" / "workflows" / "tests.yml").read_text("utf-8")
        for part in ("for script in test_*.py", "contents: read", "timeout-minutes:", "cancel-in-progress: true",
                     "QT_QPA_PLATFORM: offscreen", "windows-latest", "ubuntu-latest", "whl/cpu"):
            self.assertIn(part, text)


class CsvTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.entry = {"timestamp": "00:00:01", "language": "ja", "text": CAPTION}

    def check_csv(self, path, column, expected):
        data = path.read_bytes()
        self.assertTrue(data.startswith(BOM), path.name)
        self.assertEqual(data.count(BOM), 1, path.name)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([row[column] for row in rows], expected)

    def manager(self, fmt):
        return AutoSaveManager(AutoSaveConfig(save_transcripts=True, save_logs=False, transcript_format=fmt,
                                              transcript_folder=str(self.root)))

    def test_auto_save_rewrites_keep_one_mark(self):
        manager = self.manager("csv")
        captions = [CAPTION, "Café", "- Hello = hi"]
        for count, text in enumerate(captions, 1):
            manager.add_transcript_entry(text, "00:00:01", "ja")
            self.check_csv(manager.transcript_path, "text", captions[:count])
        manager.finalize_session()
        self.check_csv(manager.transcript_path, "text", captions)

    def test_manual_export_has_one_mark(self):
        path = self.root / "manual.csv"
        for _ in range(2):
            self.assertTrue(ExportManager().export_transcript([self.entry], "csv", str(path)))
            self.check_csv(path, "Text", [CAPTION])

    def test_real_time_export_appends_without_a_second_mark(self):
        path = self.root / "live.csv"
        exporter = ExportManager()
        self.assertTrue(exporter.start_real_time_export("csv", str(path)))
        for _ in range(3):
            self.assertTrue(exporter.append_to_real_time_export(self.entry))
        self.check_csv(path, "Text", [CAPTION] * 3)
        # The file was removed while captions were still arriving.
        path.unlink()
        for _ in range(2):
            self.assertTrue(exporter.append_to_real_time_export(self.entry))
        self.assertTrue(path.read_bytes().startswith(BOM))
        self.assertEqual(path.read_bytes().count(BOM), 1)

    def test_other_formats_have_no_mark(self):
        for fmt in ("txt", "srt", "json", "jsonl"):
            path = self.root / f"manual.{fmt}"
            self.assertTrue(ExportManager().export_transcript([self.entry], fmt, str(path)))
            self.assertNotIn(BOM, path.read_bytes(), fmt)
            self.assertIn(CAPTION, path.read_text("utf-8"))
        for fmt in ("txt", "srt", "json"):
            manager = self.manager(fmt)
            manager.add_transcript_entry(CAPTION, "00:00:01", "ja")
            self.assertNotIn(BOM, manager.transcript_path.read_bytes(), fmt)


if __name__ == "__main__":
    unittest.main()
