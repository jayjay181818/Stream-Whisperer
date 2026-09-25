#!/usr/bin/env python3
"""Focused runtime smoke tests for backend selection, rendering, and exports."""

import os
import sys
import tempfile

from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def test_model_config_large_v3():
    from core.config import ModelConfig

    ModelConfig(name="large-v3")


def test_cli_faster_whisper_config():
    import translator

    config = translator.build_faster_whisper_args("large-v3", device="auto")
    assert config["model_id"] == "large-v3"
    assert config["device"] == "auto"
    assert "model_path" not in config


def test_html_escaping(app):
    from gui.main_window import MainWindow

    window = MainWindow()
    window.non_english_color_combo.setCurrentText("green")
    rendered = window.get_colored_text("<b>alert</b>", "es")
    window.close()
    assert "&lt;b&gt;alert&lt;/b&gt;" in rendered
    assert "<b>alert</b>" not in rendered


def test_srt_timestamps():
    from gui.export_manager import ExportManager

    manager = ExportManager()
    entries = [
        {"timestamp": "00:12:34", "language": "en", "text": "First"},
        {"timestamp": "00:12:40", "language": "en", "text": "Second"},
    ]
    with tempfile.NamedTemporaryFile(delete=False, suffix=".srt") as handle:
        path = handle.name
    try:
        manager._export_srt(entries, path)
        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read()
        assert "00:12:34,000 --> 00:12:40,000" in content
        assert "00:00:12:34" not in content
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    tests = [
        test_model_config_large_v3,
        test_cli_faster_whisper_config,
        lambda: test_html_escaping(app),
        test_srt_timestamps,
    ]

    failures = 0
    for test in tests:
        try:
            test()
            print(f"PASS: {getattr(test, '__name__', 'html_escaping')}")
        except Exception as e:
            failures += 1
            print(f"FAIL: {getattr(test, '__name__', 'html_escaping')}: {e}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
