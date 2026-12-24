"""
Open a livestream's audio as 16 kHz mono PCM for Whisper: Streamlink (in-process) -> ffmpeg.

Streamlink resolves the stream once and its stream object is read directly, instead of
resolving it through the Python API and then again by launching the streamlink CLI
(each Twitch resolution takes ~1.2-1.8 s).
"""

import logging
import os
import re
import subprocess
import threading
import time
from urllib.parse import parse_qs, quote, urljoin, urlsplit

import ffmpeg

from core.process_manager import start_with_children
from core.retry_policy import PermanentStreamError, StreamUnavailableError

SAMPLE_RATE = 16000
# A live Direct URL that delivers no audio for this long is treated as dropped. HLS sources
# arrive in bursts of up to ~20 s. Streamlink inputs have their own 60 s read timeout, and
# Twitch ad breaks are legitimately silent, so they don't use this deadline.
DIRECT_STALL_SECONDS = 30
PROBE_TIMEOUT_SECONDS = 10
PLAYLIST_LIMIT_BYTES = 16 * 1024 * 1024
QUALITY_FALLBACKS = ('audio_only', 'audio_mp4a', 'audio_opus', 'best')

# Streamlink logs ad skipping and playlist reloads at info/warning level; keep the
# console as quiet as the CLI subprocess (whose stderr was discarded) used to be.
logging.getLogger('streamlink').setLevel(logging.ERROR)


def is_twitch_url(url):
    """Match Twitch domains, including scheme-less channel and clip URLs."""
    parsed = urlsplit(url if "://" in url else "https://" + url)
    host = (parsed.hostname or "").rstrip(".")
    return parsed.scheme in ("http", "https") and (host == "twitch.tv" or host.endswith(".twitch.tv"))


def streamlink_url(url):
    """Keep video IDs, clips, timestamps and embedded-player parameters intact."""
    if not is_twitch_url(url):
        return url
    parsed = urlsplit(url if "://" in url else "https://" + url)
    if parsed.hostname in ("twitch.tv", "www.twitch.tv", "m.twitch.tv"):
        path = parsed.path.strip("/")
        popout = re.fullmatch(r"popout/([\w-]+)/(?:chat|player)", path)
        if popout:
            return "twitch.tv/" + popout.group(1)
        if re.fullmatch(r"[\w-]+", path):
            return "twitch.tv/" + path
    return url


def _is_stdin(url):
    return url == "-" or url.startswith("pipe:")


def is_recording(url, direct_url=False):
    """
    Guess from the address alone whether an input is finite. An unknown stream is live.

    resolve_recording() replaces the guess with what the server actually delivers. MP3 is not
    listed here because internet radio uses the same extension.
    """
    if direct_url:
        if "://" not in url:
            return not _is_stdin(url)
        parsed = urlsplit(url)
        if parsed.scheme == "file":
            return True
        return parsed.scheme in ("http", "https") and parsed.path.lower().endswith(
            (".mp4", ".m4v", ".mkv", ".webm", ".mov", ".wav", ".m4a", ".flac")
        )
    if not is_twitch_url(url):
        return False
    parsed = urlsplit(url if "://" in url else "https://" + url)
    return (parsed.hostname == "clips.twitch.tv"
            or bool(re.match(r"^/(?:[\w-]+/)?(?:v(?:ideos?)?/\d+|clip/[^/]+)", parsed.path))
            or (parsed.hostname == "player.twitch.tv" and "video" in parse_qs(parsed.query)))


def _finite_response(headers):
    """Radio servers send icy-* headers or no length. A stored file has a known size."""
    names = {name.lower(): value for name, value in headers.items()}
    if any(name.startswith("icy-") for name in names):
        return False
    total = names.get("content-range", "").rpartition("/")[2] or names.get("content-length", "")
    return total.strip().isdigit() and int(total) > 0


def _probe_direct_url(url, proxy_url=None, depth=0):
    """
    Ask the server whether a media URL ends: True, False, or None when there is no evidence.

    The request matches the one FFmpeg makes, so the server answers both the same way.
    It goes through the session's proxy, and never around it.
    """
    if urlsplit(url).scheme not in ("http", "https"):
        return None
    import requests

    http = requests.Session()
    if proxy_url:
        # Inherited settings such as NO_PROXY could otherwise send the request direct.
        http.trust_env = False
        http.proxies = {"http": proxy_url, "https": proxy_url}
    try:
        with http, http.get(url, stream=True, timeout=PROBE_TIMEOUT_SECONDS,
                          headers={"User-Agent": "Lavf/61", "Accept": "*/*", "Icy-MetaData": "1"}) as response:
            if not response.ok:
                return None
            kind = response.headers.get("Content-Type", "").lower()
            paths = [urlsplit(address).path.lower() for address in (url, response.url)]
            hls = "mpegurl" in kind or any(path.endswith(".m3u8") for path in paths)
            dash = "dash+xml" in kind or any(path.endswith(".mpd") for path in paths)
            if not hls and not dash:
                return _finite_response(response.headers)
            body = bytearray()
            for block in response.iter_content(65536):
                body += block
                if len(body) > PLAYLIST_LIMIT_BYTES:
                    return None
            text, base = body.decode("utf-8", "replace"), response.url
    except (requests.RequestException, ValueError) as exc:
        # Old SHOUTcast servers answer "ICY 200 OK", which isn't valid HTTP.
        return False if "ICY 200" in str(exc) else None

    if dash:
        manifest = re.search(r"<MPD\b[^>]*>", text)
        return None if manifest is None else not re.search(r"""\btype\s*=\s*["']dynamic["']""", manifest[0])
    if "#EXT-X-STREAM-INF" in text:
        variant = re.search(r"#EXT-X-STREAM-INF[^\n]*\n(?:\s*(?:#[^\n]*)?\n)*[ \t]*([^#\s][^\r\n]*)", text)
        return _probe_direct_url(urljoin(base, variant[1].strip()), proxy_url, depth + 1) if variant and depth < 2 else None
    if "#EXTINF" not in text:
        return None
    return re.search(r"^#EXT-X-ENDLIST\s*$", text, re.MULTILINE) is not None


def _streamlink_evidence(stream, stream_fd, responses):
    """
    Read what Streamlink resolved once data is flowing: the HLS end marker, the DASH
    manifest type, or the HTTP headers. None means no evidence either way.
    """
    if hasattr(stream, "substreams"):
        found = [_streamlink_evidence(part, fd, responses)
                 for part, fd in zip(stream.substreams, getattr(stream_fd, "streams", ()))]
        if False in found:
            return False
        return True if found and all(found) else None
    worker = getattr(stream_fd, "worker", None)
    if hasattr(worker, "playlist_end"):
        return worker.playlist_end is not None
    manifest = getattr(stream, "mpd", None)
    if manifest is not None:
        return getattr(manifest, "type", None) == "static"
    final = [r for r in responses if not r.is_redirect]
    return all(_finite_response(r.headers) for r in final) if final else None


def resolve_recording(source, guess, connected=False, should_stop=None):
    """
    Decide whether an opened source is a finished recording, preferring evidence to `guess`.

    `connected` means this session has already played audio. If it was live and now
    reopens as a finished file, the broadcast ended. Wait for it to return instead of
    replaying it from the start.
    """
    if not isinstance(source, StreamAudio):
        return guess
    found = source.wait_for_evidence(should_stop)
    if found is None:
        return guess
    if found and connected and not guess:
        raise StreamUnavailableError("The live broadcast has ended")
    return found


def build_proxy_url(scheme, host, port, username=None, password=None):
    """Build a proxy URL for the HTTP client only. Never display this value."""
    scheme = scheme.lower()
    if scheme not in {"http", "https", "socks4", "socks5"}:
        raise ValueError("Unsupported proxy type")
    host = host.strip()
    if not host or any(c in host for c in "/?#@\\") or any(c.isspace() for c in host):
        raise ValueError("Enter a proxy host without a scheme, path or credentials")
    if ":" in host:
        from ipaddress import IPv6Address
        try:
            host = f"[{IPv6Address(host.strip('[]'))}]"
        except ValueError:
            raise ValueError("Enter the proxy port in the port field") from None
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Enter a proxy port between 1 and 65535")
    auth = ""
    if username:
        auth = f"{quote(username, safe='')}:{quote(password or '', safe='')}@"
    return f"{scheme}://{auth}{host}:{port}"


def direct_url_proxy_problem(url, proxy_type):
    """
    Say why FFmpeg can't open a Direct URL through this proxy, or return None.

    FFmpeg uses proxies only for http(s) media, and only http:// proxies. It ignores
    any other combination and connects directly, so the caller must refuse instead.
    """
    protocol = _ffmpeg_protocol(url)
    if not protocol:
        return None  # Local file: no network connection to protect.
    if protocol not in ("http", "https"):
        return ("Direct URL can only use a proxy for http and https addresses. "
                "Use another address or turn off the proxy.")
    if proxy_type.lower() != "http":
        return (f"Direct URL can't use a proxy of type {proxy_type.upper()}. "
                "Choose an HTTP proxy, or turn off Direct URL or the proxy.")
    return None


def _ffmpeg_protocol(url):
    """Read the protocol the way FFmpeg does. Local files return an empty string."""
    if url.startswith("subfile,"):
        return "subfile"
    match = re.match(r"([A-Za-z0-9+.-]+):", url)
    protocol = match.group(1).lower() if match else ""
    # One letter is a Windows drive.
    return "" if len(protocol) == 1 or protocol in ("file", "pipe") else protocol


def _open_direct_url(url, proxy_url, popen):
    remote = urlsplit(url).scheme.lower() in ("http", "https")
    options = {"loglevel": "error" if remote else "panic"}
    process_options = {}
    if proxy_url:
        problem = direct_url_proxy_problem(url, urlsplit(proxy_url).scheme)
        if problem:
            raise PermanentStreamError(problem)
        if _ffmpeg_protocol(url):
            # Playlists may only lead to protocols that FFmpeg sends through the proxy.
            options["protocol_whitelist"] = "http,https,httpproxy,tls,tcp,crypto,data"
        # The environment also covers playlist segments, and keeps the password out of
        # the command line. An inherited no_proxy would make FFmpeg skip the proxy.
        env = {k: v for k, v in os.environ.items()
               if k.lower() not in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")}
        env["http_proxy"] = proxy_url
        process_options["env"] = env
    output = _pcm_output(ffmpeg.input(url, **options))
    if _is_stdin(url):
        # The media itself arrives on standard input, and reopening it can't help.
        return StreamAudio(start_with_children(popen, ffmpeg.compile(output), stdout=subprocess.PIPE, **process_options))
    if remote:
        process_options["stderr"] = subprocess.PIPE
    # FFmpeg reads commands such as "q" from an inherited terminal.
    args = ffmpeg.compile(output.global_args("-nostdin"))
    audio = StreamAudio(start_with_children(popen, args, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, **process_options),
                        evidence=lambda: _probe_direct_url(url, proxy_url), stall_seconds=DIRECT_STALL_SECONDS)
    if remote:
        audio.watch_errors()
    audio.start_probe()
    return audio


def _streamlink_session(proxy_url):
    from streamlink import Streamlink

    session = Streamlink()
    if proxy_url:
        session.set_option("http-proxy", proxy_url)
        # Since Streamlink 8.6, HTTP_PROXY and NO_PROXY would otherwise override this choice.
        session.set_option("http-trust-env", False)
        # The Twitch and Kick plugins can start a browser, which would not use the proxy.
        session.set_option("webbrowser", False)
    return session


def _close_session(session):
    try:
        session.http.close()
    except Exception:
        logging.getLogger(__name__).debug("Could not close Streamlink HTTP session")


def check_proxy_connection(proxy_url):
    """Use playback's HTTP transport, including its SOCKS support."""
    session = _streamlink_session(proxy_url)
    with session.http as http:
        with http.get("https://httpbin.org/ip", timeout=10, stream=True, allow_redirects=False) as response:
            return response.status_code == 200


def _pcm_output(stream_spec):
    return stream_spec.output("pipe:", format="s16le", acodec="pcm_s16le", ac=1, ar=SAMPLE_RATE)


def _pump(stream_fd, ffmpeg_process, read_error, on_data):
    """Copy the Streamlink stream into ffmpeg's stdin until either side ends."""
    try:
        while ffmpeg_process.poll() is None:
            chunk = stream_fd.read(65536)
            if not chunk:
                break
            on_data()
            ffmpeg_process.stdin.write(chunk)
            ffmpeg_process.stdin.flush()
    except Exception:
        # A plugin can include a signed URL in its exception. Report only the outcome.
        read_error.set()
    finally:
        try:
            ffmpeg_process.stdin.close()
        except (OSError, ValueError):
            pass


class StreamAudio:
    """
    A running stream. `process` is the ffmpeg process whose stdout yields s16le PCM.
    `quality` is the Streamlink quality that was opened (None for direct URLs).
    `stall_seconds` is how long a live source may stay silent before it counts as dropped.
    `evidence` returns whether the source is finite (True, False or None). It runs in the
    background because it may need the network.
    """

    def __init__(self, process, stream_fd=None, pump_thread=None, quality=None, session=None,
                 evidence=None, stall_seconds=None):
        self.process = process
        self.quality = quality
        self.stall_seconds = stall_seconds
        self._evidence = evidence
        self._finite = None
        self._evidence_ready = threading.Event()
        if evidence is None:
            self._evidence_ready.set()
        self._error_thread = None
        self._stream_fd = stream_fd
        self._pump_thread = pump_thread
        self._session = session
        self._read_error = threading.Event()

    def start_pump(self):
        def run(stream_fd):
            try:
                _pump(stream_fd, self.process, self._read_error, self._collect_evidence)
            finally:
                self._evidence_ready.set()

        self._pump_thread = threading.Thread(
            target=run, args=(self._stream_fd,), daemon=True, name="stream-audio-pump",
        )
        self._pump_thread.start()

    def _collect_evidence(self):
        if self._evidence_ready.is_set():
            return
        try:
            self._finite = self._evidence()
        except Exception as exc:
            logging.getLogger(__name__).debug("Could not identify the stream type (%s)", type(exc).__name__)
        finally:
            self._evidence_ready.set()

    def watch_errors(self):
        """FFmpeg exits 0 when a download is cut short, so look for the error it prints."""
        def run(pipe):
            try:
                for line in pipe:
                    # The text can include a signed URL. Keep only the outcome.
                    if b"ends prematurely" in line or b"Error during demuxing" in line:
                        self._read_error.set()
            except (OSError, ValueError):
                pass  # pipe closed while stopping

        self._error_thread = threading.Thread(
            target=run, args=(self.process.stderr,), daemon=True, name="stream-audio-errors")
        self._error_thread.start()

    def start_probe(self):
        threading.Thread(target=self._collect_evidence, daemon=True, name="stream-audio-probe").start()

    def wait_for_evidence(self, should_stop=None):
        """Return True for a finished recording, False for a live stream, None if unknown."""
        while not self._evidence_ready.wait(0.1):
            if should_stop and should_stop():
                return None
        return self._finite

    def check_recording(self):
        """Distinguish a clean EOF from a failed decode after partial output."""
        try:
            exit_code = self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            raise PermanentStreamError("FFmpeg did not finish decoding the recording.") from None
        if self._error_thread is not None:
            self._error_thread.join(1)
        if exit_code or self._read_error.is_set():
            raise PermanentStreamError("Recording interrupted. The transcript may be incomplete.")

    def close(self, timeout=1.0):
        """Cancel network reads without waiting indefinitely on a Streamlink plugin."""
        if self._stream_fd is None:
            return
        stream, self._stream_fd = self._stream_fd, None
        session, self._session = self._session, None
        deadline = time.monotonic() + timeout

        def close_reader():
            try:
                stream.close()
            except Exception:
                logging.getLogger(__name__).warning("Could not close Streamlink reader")
            finally:
                if session is not None:
                    _close_session(session)

        closer = threading.Thread(target=close_reader, daemon=True, name="stream-audio-close")
        closer.start()
        for thread in (closer, self._pump_thread):
            if thread is not None and thread.is_alive():
                thread.join(max(0, deadline - time.monotonic()))


def open_stream_audio(url, preferred_quality='audio_only', *, direct_url=False,
                      twitch_token=None, proxy_url=None, low_latency=True,
                      popen=subprocess.Popen):
    """
    Start decoding a stream to PCM.

    Args:
        url: Stream page URL (e.g. twitch.tv/channel), or a media URL when direct_url is True.
        preferred_quality: Streamlink quality to try first; falls back to audio-only
            qualities, then 'best', then whatever is available.
        twitch_token: Optional Twitch OAuth token sent as an API header.
        proxy_url: Optional proxy URL used for all Streamlink HTTP requests. With
            direct_url, a proxy that FFmpeg can't use raises PermanentStreamError.
        low_latency: Twitch low-latency mode (prefetches segments, live edge 2);
            delivers audio ~5 s sooner but can stutter on poor connections.
        popen: Callable used to start ffmpeg (lets the GUI hide console windows).

    Raises:
        StreamUnavailableError: the URL has no playable streams (e.g. channel offline).
    """
    if direct_url:
        return _open_direct_url(url, proxy_url, popen)

    from streamlink.exceptions import NoPluginError, StreamlinkError
    from streamlink.options import Options

    session = _streamlink_session(proxy_url)
    plugin_options = {'low-latency': bool(low_latency)}
    if twitch_token:
        plugin_options['api-header'] = [('Authorization', f'OAuth {twitch_token}')]
    stream_fd = None
    twitch = is_twitch_url(url)  # its addresses already tell recordings from channels
    responses = []
    try:
        streams = session.streams(streamlink_url(url), options=Options(plugin_options))
        if not streams:
            raise StreamUnavailableError("No playable streams found on this URL")
        quality = next(
            (q for q in (preferred_quality, *QUALITY_FALLBACKS) if q in streams),
            next(iter(streams)),
        )
        opened = streams[quality]
        opener = threading.get_ident()

        def remember(response, **_):
            if threading.get_ident() == opener:
                responses.append(response)

        # Streamlink's HTTP reader hides the response, so note its headers while it opens.
        hooks = getattr(session.http, "hooks", {}).setdefault("response", []) if not twitch else []
        hooks.append(remember)
        try:
            stream_fd = opened.open()
        finally:
            hooks.remove(remember)
    except NoPluginError:
        raise PermanentStreamError("Unsupported stream URL. Check the address or use Direct URL for media.") from None
    except (StreamlinkError, ConnectionError, TimeoutError) as exc:
        if "protected videos" in str(exc):
            # Streamlink opens YouTube live streams but refuses many finished videos. Retrying can't help.
            raise PermanentStreamError(
                "Streamlink can't open this protected video. Download it, then open the file with Direct URL.") from None
        # Do not include signed URLs, proxy credentials or auth headers in diagnostics.
        raise StreamUnavailableError("Streamlink could not reach or open the stream.") from None
    finally:
        if stream_fd is None:
            _close_session(session)

    try:
        # ffmpeg's default 5 s stream analysis waits on Twitch's mostly-empty timed_id3
        # track; with low-latency (real-time) delivery that delayed the first audio by
        # ~3 s. One second is plenty to identify the AAC stream.
        source = ffmpeg.input("pipe:", loglevel="panic", analyzeduration=1_000_000)
        args = ffmpeg.compile(_pcm_output(source))
        process = start_with_children(popen, args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except BaseException:
        StreamAudio(None, stream_fd, session=session).close()
        raise

    audio = StreamAudio(
        process, stream_fd, quality=quality, session=session,
        evidence=None if twitch else lambda: _streamlink_evidence(opened, stream_fd, responses))
    audio.start_pump()
    return audio
