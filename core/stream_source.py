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
from urllib.parse import parse_qs, quote, urlsplit

import ffmpeg

from core.retry_policy import PermanentStreamError, StreamUnavailableError

SAMPLE_RATE = 16000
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


def is_recording(url, direct_url=False):
    """Identify finite inputs. An unknown network stream keeps the live policy."""
    if direct_url:
        if "://" not in url:
            return url != "-" and not url.startswith("pipe:")
        parsed = urlsplit(url)
        if parsed.scheme == "file":
            return True
        return parsed.scheme in ("http", "https") and parsed.path.lower().endswith(
            (".mp4", ".m4v", ".mkv", ".webm", ".mov", ".wav", ".m4a", ".flac", ".mp3")
        )
    if not is_twitch_url(url):
        return False
    parsed = urlsplit(url if "://" in url else "https://" + url)
    return (parsed.hostname == "clips.twitch.tv"
            or bool(re.match(r"^/(?:[\w-]+/)?(?:v(?:ideos?)?/\d+|clip/[^/]+)", parsed.path))
            or (parsed.hostname == "player.twitch.tv" and "video" in parse_qs(parsed.query)))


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
    options = {"loglevel": "panic"}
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
    args = ffmpeg.compile(_pcm_output(ffmpeg.input(url, **options)))
    return StreamAudio(popen(args, stdout=subprocess.PIPE, **process_options))


def _streamlink_session(proxy_url):
    from streamlink import Streamlink

    session = Streamlink()
    if proxy_url:
        session.set_option("http-proxy", proxy_url)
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


def _pump(stream_fd, ffmpeg_process, read_error):
    """Copy the Streamlink stream into ffmpeg's stdin until either side ends."""
    try:
        while ffmpeg_process.poll() is None:
            chunk = stream_fd.read(65536)
            if not chunk:
                break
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
    """

    def __init__(self, process, stream_fd=None, pump_thread=None, quality=None, session=None):
        self.process = process
        self.quality = quality
        self._stream_fd = stream_fd
        self._pump_thread = pump_thread
        self._session = session
        self._read_error = threading.Event()

    def start_pump(self):
        self._pump_thread = threading.Thread(
            target=_pump, args=(self._stream_fd, self.process, self._read_error),
            daemon=True, name="stream-audio-pump",
        )
        self._pump_thread.start()

    def check_recording(self):
        """Distinguish a clean EOF from a failed decode after partial output."""
        try:
            exit_code = self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            raise PermanentStreamError("FFmpeg did not finish decoding the recording.") from None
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
    try:
        streams = session.streams(streamlink_url(url), options=Options(plugin_options))
        if not streams:
            raise StreamUnavailableError("No playable streams found on this URL")
        quality = next(
            (q for q in (preferred_quality, *QUALITY_FALLBACKS) if q in streams),
            next(iter(streams)),
        )
        stream_fd = streams[quality].open()
    except NoPluginError:
        raise PermanentStreamError("Unsupported stream URL. Check the address or use Direct URL for media.") from None
    except (StreamlinkError, ConnectionError, TimeoutError):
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
        process = popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except BaseException:
        StreamAudio(None, stream_fd, session=session).close()
        raise

    audio = StreamAudio(process, stream_fd, quality=quality, session=session)
    audio.start_pump()
    return audio
