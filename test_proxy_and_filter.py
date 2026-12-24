#!/usr/bin/env python3
"""Proxy settings must never fall back to a direct connection, and the English filter must not hide other languages."""

import base64
import io
import os
import socket
import threading
import unittest
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from gui_test_support import temporary_settings
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

import core.stream_source as stream_source
from core.retry_policy import PermanentStreamError
from core.stream_source import build_proxy_url, check_proxy_connection, open_stream_audio
from gui.audio_worker import AudioWorker
from gui.main_window import MainWindow

APP = QApplication.instance() or QApplication([])
PASSWORD = "s3cret/#?@:%"

# (language, text). No line is English.
FOREIGN = [
    ("de", "Was ist das in dem Haus?"),
    ("de", "Ich war in Berlin, was will man do?"),
    ("de", "Das Problem was an der Tür"),
    ("nl", "Wat is dat in de kamer?"),
    ("nl", "We had een probleem, is it nou goed of niet"),
    ("nl", "Hij is op weg to be or of for me"),
    ("pt", "Eu do Brasil para a cidade a pé"),
    ("pt", "O filme do ano, a melhor do Brasil"),
    ("es", "Voy a la casa a ver a mi madre"),
    ("es", "He sido a veces a favor"),
    ("fr", "Il y a on ne sait pas"),
    ("fr", "On a un but, on a or et argent"),
    ("it", "I ragazzi a scuola, i libri a casa"),
    ("it", "Come va? I miei amici a Roma"),
    ("sv", "Vi var i Stockholm i dag"),
    ("sv", "Jag kan i alla fall"),
    ("da", "I have at være i for lang tid"),
    ("no", "For en dag, i will at"),
    ("pl", "To do domu, a on to be"),
    ("ro", "A fost a mea or a ta"),
    ("tr", "Her on dakikada bir"),
    ("ja", "これは日本語の字幕です"),
    ("ru", "Это русский текст"),
    ("ko", "안녕하세요 여러분"),
]
ENGLISH = [
    "Thank you.",
    "What is that in the house?",
    "I don't know what you are talking about.",
    "This is the best game that I've played with you guys.",
    "They were going to the store, and it’s closed now.",
    "Welcome back to the stream everyone!",
]


def wav_bytes(seconds=1):
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x01\x10" * 16000 * seconds)
    return data.getvalue()


class Server:
    """A localhost origin or proxy that records what reaches it."""

    def __init__(self, proxy=False, auth=None):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_CONNECT(self):
                outer.requests.append("CONNECT " + self.path)
                self.send_error(403)  # Nothing leaves this machine.

            def do_GET(self):
                if proxy and auth and self.headers.get("Proxy-Authorization") != auth:
                    self.send_response(407)
                    self.send_header("Proxy-Authenticate", 'Basic realm="test"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                outer.requests.append(self.path)
                if proxy and not self.path.startswith("http://127.0.0.1:"):
                    return self.send_error(403)
                if proxy:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    request = urllib.request.Request(self.path, headers={"X-Via-Proxy": "1"})
                    with opener.open(request, timeout=5) as reply:
                        body, kind = reply.read(), reply.headers["Content-Type"]
                else:
                    if not self.headers.get("X-Via-Proxy"):
                        outer.requests.append("DIRECT")
                    if self.path.endswith(".m3u8"):
                        kind = "application/vnd.apple.mpegurl"
                        body = (b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n"
                                b"http://127.0.0.1:%d/seg.ts\n#EXT-X-ENDLIST\n" % outer.port)
                    else:
                        kind, body = "audio/wav", wav_bytes()
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def closed_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class ProxyNetworkTests(unittest.TestCase):
    def setUp(self):
        self.origin = Server()
        self.addCleanup(self.origin.close)
        self.media = f"http://127.0.0.1:{self.origin.port}/audio.wav"

    def proxy(self, **kwargs):
        server = Server(proxy=True, **kwargs)
        self.addCleanup(server.close)
        return server

    def worker(self, url, **config):
        worker = AudioWorker({"url": url, "auto_reconnect_enabled": False, "save_transcripts": False,
                              "save_logs": False, "proxy_enabled": True, **config})
        self.errors, self.messages = [], []
        worker.error_occurred.connect(self.errors.append)
        for signal in (worker.stream_status_changed, worker.debug_log, worker.twitch_status_changed):
            signal.connect(self.messages.append)
        return worker

    def test_direct_url_goes_through_http_proxy(self):
        user = "user@example"
        auth = "Basic " + base64.b64encode(f"{user}:{PASSWORD}".encode()).decode()
        proxy = self.proxy(auth=auth)
        commands = []
        real_popen = stream_source.subprocess.Popen

        def popen(args, **kwargs):
            commands.append(" ".join(args))
            return real_popen(args, **kwargs)

        worker = self.worker(self.media)
        with patch("gui.audio_worker._popen_hidden", popen), patch.dict(os.environ, {"NO_PROXY": "*"}):
            process, _ = worker.open_stream_with_proxy(self.media, True, "best", {
                "type": "http", "host": "127.0.0.1", "port": proxy.port, "username": user, "password": PASSWORD})
            audio = process.communicate(timeout=15)[0]
        self.assertGreater(len(audio), 16000)
        self.assertEqual(set(proxy.requests), {self.media})
        self.assertNotIn("DIRECT", self.origin.requests)
        shown = " ".join(self.messages + commands)
        self.assertNotIn(PASSWORD, shown)
        self.assertNotIn("s3cret", shown)

    def test_direct_playlist_segments_use_the_proxy(self):
        proxy = self.proxy()
        url = f"http://127.0.0.1:{self.origin.port}/list.m3u8"
        audio = open_stream_audio(url, direct_url=True, proxy_url=build_proxy_url("http", "127.0.0.1", proxy.port))
        audio.process.communicate(timeout=15)
        self.assertTrue(any(path.endswith("seg.ts") for path in proxy.requests), proxy.requests)
        self.assertNotIn("DIRECT", self.origin.requests)

    def test_recording_check_uses_the_proxy(self):
        """Asking the server whether a Direct URL ends must not bypass the proxy either."""
        proxy = self.proxy()
        for name in ("audio.wav", "list.m3u8"):
            url = f"http://127.0.0.1:{self.origin.port}/{name}"
            with self.subTest(name=name), patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*"}):
                before = len(proxy.requests)
                finite = stream_source._probe_direct_url(url, build_proxy_url("http", "127.0.0.1", proxy.port))
                self.assertTrue(finite)
                self.assertEqual(proxy.requests[before:], [url])
        self.assertNotIn("DIRECT", self.origin.requests)
        # With the proxy down there is no evidence, and still no direct request.
        seen = list(self.origin.requests)
        self.assertIsNone(stream_source._probe_direct_url(self.media, build_proxy_url("http", "127.0.0.1", closed_port())))
        self.assertEqual(self.origin.requests, seen)

    def test_direct_url_refuses_what_ffmpeg_cannot_proxy(self):
        cases = [(kind, self.media) for kind in ("https", "socks4", "socks5")]
        cases += [("http", url) for url in ("rtmp://127.0.0.1/live", "tcp:127.0.0.1:9", "concat:http://127.0.0.1/a",
                                            "subfile,,start,0,end,9,,:http://127.0.0.1/a", "hls+http://127.0.0.1/a")]
        for kind, url in cases:
            with self.subTest(kind=kind, url=url), patch("gui.audio_worker._popen_hidden") as popen:
                worker = self.worker(url)
                with self.assertRaises(PermanentStreamError) as raised:
                    worker.open_stream_with_proxy(url, True, "best", {
                        "type": kind, "host": "127.0.0.1", "port": 9, "username": "u", "password": PASSWORD})
                popen.assert_not_called()
                self.assertIn("proxy", str(raised.exception))
                self.assertNotIn("s3cret", str(raised.exception))
        self.assertEqual(self.origin.requests, [])

    def test_streamlink_prefers_the_chosen_proxy_over_the_environment(self):
        chosen, other = self.proxy(), self.proxy()
        environment = {name: f"http://127.0.0.1:{other.port}" for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")}
        with patch.dict(os.environ, environment):
            audio = open_stream_audio("httpstream://" + self.media,
                                      proxy_url=build_proxy_url("http", "127.0.0.1", chosen.port))
            data = audio.process.stdout.read()
            audio.close()
            self.assertFalse(check_quietly(build_proxy_url("http", "127.0.0.1", chosen.port)))
        audio.process.wait(timeout=5)
        self.assertGreater(len(data), 16000)
        self.assertIn(self.media, chosen.requests)
        self.assertIn("CONNECT httpbin.org:443", chosen.requests)
        self.assertEqual(other.requests, [])
        self.assertNotIn("DIRECT", self.origin.requests)

    def test_plugins_cannot_start_a_browser_outside_the_proxy(self):
        for proxy_url, allowed in (("http://127.0.0.1:9", False), (None, True)):
            session = stream_source._streamlink_session(proxy_url)
            self.assertEqual(session.get_option("webbrowser"), allowed)
            session.http.close()

    def test_unreachable_proxy_of_any_type_does_not_go_direct(self):
        for kind in ("http", "https", "socks4", "socks5"):
            with self.subTest(kind=kind):
                with self.assertRaises(Exception):
                    open_stream_audio("httpstream://" + self.media,
                                      proxy_url=build_proxy_url(kind, "127.0.0.1", closed_port()))
        self.assertEqual(self.origin.requests, [])

    def test_twitch_check_and_playback_only_contact_the_proxy(self):
        proxy = self.proxy()
        worker = self.worker("twitch.tv/sample", proxy_type="http", proxy_host="127.0.0.1", proxy_port=proxy.port,
                             proxy_password=PASSWORD, twitch_auth_token="synthetic-token")
        with patch.object(worker, "_load_model", side_effect=lambda *a: setattr(worker, "model", object())), \
                patch.object(worker, "_active_backend", (None, None), create=True), \
                patch.object(worker, "_validate_twitch_token") as check:
            worker.run()
        check.assert_not_called()
        self.assertTrue(proxy.requests)
        self.assertTrue(all(path.startswith("CONNECT ") and "twitch.tv" in path for path in proxy.requests),
                        proxy.requests)
        self.assertEqual(len(self.errors), 1)

    def test_worker_refuses_incomplete_proxy_before_loading_or_connecting(self):
        good = {"proxy_type": "http", "proxy_host": "127.0.0.1", "proxy_port": 8080,
                "proxy_username": "user", "proxy_password": PASSWORD}
        broken = [{"proxy_host": ""}, {"proxy_host": None}, {"proxy_type": "none"}, {"proxy_type": None},
                  {"proxy_type": "ftp"}, {"proxy_port": None}, {"proxy_port": 0}, {"proxy_port": 70000}]
        for change in broken:
            for direct in (False, True):
                with self.subTest(change=change, direct=direct):
                    worker = self.worker(self.media, direct_url=direct, **{**good, **change})
                    with patch.object(worker, "_load_model") as load, \
                            patch("gui.audio_worker.open_stream_audio",
                                  side_effect=PermanentStreamError("Proxy ignored")) as opened:
                        worker.run()
                    load.assert_not_called()
                    opened.assert_not_called()
                    self.assertEqual(len(self.errors), 1)
                    self.assertIn("Proxy", self.errors[0])
                    self.assertNotIn("s3cret", " ".join(self.errors + self.messages))


def check_quietly(url):
    try:
        return check_proxy_connection(url)
    except Exception:
        return False


class WindowTests(unittest.TestCase):
    def window(self, **values):
        settings = temporary_settings()
        self.assertEqual(settings.format(), QSettings.Format.IniFormat)
        for key, value in values.items():
            settings.setValue(key, value)
        window = MainWindow(settings=settings)
        window.show()
        APP.processEvents()

        def release():
            window.close()
            window.deleteLater()
            APP.processEvents()
        self.addCleanup(release)
        return window

    def connect(self, window):
        """Press Connect. Returns (worker config or None, warning text)."""
        with patch("gui.main_window.AudioWorker", side_effect=RuntimeError("stop here")) as worker, \
                patch("gui.main_window.QMessageBox.warning") as warning:
            window.start_transcription()
        config = worker.call_args.args[0] if worker.called else None
        return config, " ".join(warning.call_args.args[1:]) if warning.called else ""

    def proxy_window(self, **changes):
        values = {"proxy_enabled": True, "proxy_type": "HTTP", "proxy_host": "127.0.0.1", "proxy_port": 8080,
                  "proxy_username": "user", "proxy_password": PASSWORD, "direct_url": False, **changes}
        window = self.window(**values)
        window.url_input.setText("http://127.0.0.1:9/live.mp3")
        return window

    def test_connect_refuses_and_points_at_the_field(self):
        cases = [
            ({"proxy_host": ""}, "host", "proxy_host_input"),
            ({"proxy_host": "   "}, "host", "proxy_host_input"),
            ({"proxy_host": "http://127.0.0.1"}, "host", "proxy_host_input"),
            ({"proxy_host": "127.0.0.1:8080"}, "port field", "proxy_host_input"),
            ({"proxy_type": "None"}, "type", "proxy_type_combo"),
            ({"proxy_type": "FTP"}, "type", "proxy_type_combo"),
            ({"proxy_port": 0}, "port", "proxy_port_spin"),
            ({"proxy_port": 99999}, "port", "proxy_port_spin"),
            ({"proxy_port": "junk"}, "port", "proxy_port_spin"),
            ({"proxy_type": "SOCKS5", "direct_url": True}, "SOCKS5", "proxy_type_combo"),
            ({"proxy_type": "HTTPS", "direct_url": True}, "HTTPS", "proxy_type_combo"),
        ]
        for changes, expected, field in cases:
            with self.subTest(changes=changes):
                window = self.proxy_window(**changes)
                self.assertTrue(window.proxy_enabled_check.isChecked())
                config, warning = self.connect(window)
                self.assertIsNone(config)
                self.assertIn(expected, warning)
                self.assertNotIn("s3cret", warning + window.status_label.text() + window.proxy_status_label.text())
                self.assertIn(expected, window.proxy_status_label.text())
                self.assertIs(window.focusWidget(), getattr(window, field))
                self.assertTrue(getattr(window, field).isVisible())
                self.assertTrue(window.connect_btn.isEnabled())

    def test_address_that_cannot_use_a_proxy_points_at_the_url(self):
        window = self.proxy_window(direct_url=True)
        window.url_input.setText("rtmp://127.0.0.1/live")
        config, warning = self.connect(window)
        self.assertIsNone(config)
        self.assertIn("http and https addresses", warning)
        self.assertIs(window.focusWidget(), window.url_input)

    def test_cleared_port_is_refused(self):
        window = self.proxy_window()
        window.proxy_port_spin.lineEdit().clear()
        config, warning = self.connect(window)
        self.assertIsNone(config)
        self.assertIn("port", warning)

    def test_ticking_enable_without_a_type_is_refused(self):
        window = self.window()
        window.url_input.setText("twitch.tv/sample")
        window.proxy_enabled_check.setChecked(True)
        self.assertNotIn("Disabled", window.proxy_status_label.text())
        self.assertIsNone(self.connect(window)[0])

    def test_complete_and_disabled_proxies_connect(self):
        for changes in ({}, {"proxy_type": "SOCKS5"}, {"direct_url": True}):
            with self.subTest(changes=changes):
                config, warning = self.connect(self.proxy_window(**changes))
                self.assertEqual(warning, "")
                self.assertTrue(config["proxy_enabled"])
                self.assertEqual((config["proxy_host"], config["proxy_port"], config["proxy_password"]),
                                 ("127.0.0.1", 8080, PASSWORD))
        config, warning = self.connect(self.proxy_window(proxy_enabled=False, proxy_host="", proxy_type="None"))
        self.assertEqual(warning, "")
        self.assertFalse(config["proxy_enabled"])

    def shown(self, window, text, language, task="transcribe", original=""):
        window._session_task = task
        window.transcript_display.clear()
        window.on_transcript_ready(text, "00:00:01", language, original)
        return bool(window.transcript_display.toPlainText().strip())

    def filter_window(self):
        window = self.window(hide_native_english_messages=True, language_display_mode="Both Languages")
        self.assertTrue(window.hide_english_check.isChecked())
        return window

    def test_other_languages_stay_visible_in_transcribe_mode(self):
        window = self.filter_window()
        self.assertGreaterEqual(len(FOREIGN), 20)
        self.assertGreaterEqual(len({language for language, _ in FOREIGN}), 8)
        for language, text in FOREIGN:
            for known in (language, "", "unknown"):
                with self.subTest(text=text, language=known):
                    self.assertTrue(self.shown(window, text, known))

    def test_known_language_wins_over_the_text(self):
        window = self.filter_window()
        self.assertTrue(self.shown(window, "This is the one that you want", "de"))
        self.assertFalse(self.shown(window, "Was ist das in dem Haus?", "en"))

    def test_english_is_hidden(self):
        window = self.filter_window()
        for text in ENGLISH:
            for language in ("en", "EN", "english", "en-US", ""):
                with self.subTest(text=text, language=language):
                    self.assertFalse(self.shown(window, text, language))
        window.hide_english_check.setChecked(False)
        self.assertTrue(self.shown(window, ENGLISH[0], "en"))

    def test_translate_mode_and_dual_processing(self):
        window = self.filter_window()
        translation = "What is that in the house?"
        for language, text in FOREIGN:
            with self.subTest(text=text):
                self.assertTrue(self.shown(window, translation, language, "translate"))
                self.assertTrue(self.shown(window, translation, language, "translate", text))
                self.assertIn(text, window.transcript_display.toPlainText())
                self.assertTrue(self.shown(window, translation, "", "translate", text))
        # Without a language, an English translation says nothing about what was spoken.
        self.assertTrue(self.shown(window, translation, "", "translate"))
        self.assertFalse(self.shown(window, translation, "", "translate", translation))
        self.assertFalse(self.shown(window, translation, "en", "translate"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
