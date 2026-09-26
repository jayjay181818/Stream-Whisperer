"""
Open a livestream's audio as 16 kHz mono PCM for Whisper: Streamlink (in-process) -> ffmpeg.

Streamlink resolves the stream once and its stream object is read directly, instead of
resolving it through the Python API and then again by launching the streamlink CLI
(each Twitch resolution takes ~1.2-1.8 s).
"""

import logging
import subprocess
import threading

import ffmpeg

from core.retry_policy import StreamUnavailableError

SAMPLE_RATE = 16000
QUALITY_FALLBACKS = ('audio_only', 'audio_mp4a', 'audio_opus', 'best')

# Streamlink logs ad skipping and playlist reloads at info/warning level; keep the
# console as quiet as the CLI subprocess (whose stderr was discarded) used to be.
logging.getLogger('streamlink').setLevel(logging.ERROR)


def _pcm_output(stream_spec):
    return stream_spec.output("pipe:", format="s16le", acodec="pcm_s16le", ac=1, ar=SAMPLE_RATE)


def _pump(stream_fd, ffmpeg_process):
    """Copy the Streamlink stream into ffmpeg's stdin until either side ends."""
    try:
        while ffmpeg_process.poll() is None:
            chunk = stream_fd.read(65536)
            if not chunk:
                break
            ffmpeg_process.stdin.write(chunk)
    except (BrokenPipeError, OSError, ValueError):
        pass
    finally:
        for close in (ffmpeg_process.stdin.close, stream_fd.close):
            try:
                close()
            except Exception:
                pass


class StreamAudio:
    """
    A running stream. `process` is the ffmpeg process whose stdout yields s16le PCM.
    `quality` is the Streamlink quality that was opened (None for direct URLs).
    """

    def __init__(self, process, stream_fd=None, pump_thread=None, quality=None):
        self.process = process
        self.quality = quality
        self._stream_fd = stream_fd
        self._pump_thread = pump_thread

    def close(self, timeout=1.0):
        """Stop reading from Streamlink; the caller still owns terminating `process`."""
        if self._stream_fd is not None:
            try:
                self._stream_fd.close()
            except Exception:
                pass
        if self._pump_thread is not None and self._pump_thread.is_alive():
            self._pump_thread.join(timeout)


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
        proxy_url: Optional proxy URL used for all Streamlink HTTP requests.
        low_latency: Twitch low-latency mode (prefetches segments, live edge 2);
            delivers audio ~5 s sooner but can stutter on poor connections.
        popen: Callable used to start ffmpeg (lets the GUI hide console windows).

    Raises:
        StreamUnavailableError: the URL has no playable streams (e.g. channel offline).
    """
    if direct_url:
        args = ffmpeg.compile(_pcm_output(ffmpeg.input(url, loglevel="panic")))
        return StreamAudio(popen(args, stdout=subprocess.PIPE))

    from streamlink import Streamlink
    from streamlink.options import Options

    session = Streamlink()
    if proxy_url:
        session.set_option('http-proxy', proxy_url)

    plugin_options = {'low-latency': bool(low_latency)}
    if twitch_token:
        plugin_options['api-header'] = [('Authorization', f'OAuth {twitch_token}')]
    streams = session.streams(url, options=Options(plugin_options))
    if not streams:
        raise StreamUnavailableError(f"No playable streams found on this URL: {url}")

    quality = next(
        (q for q in (preferred_quality, *QUALITY_FALLBACKS) if q in streams),
        next(iter(streams)),
    )
    stream_fd = streams[quality].open()

    try:
        # ffmpeg's default 5 s stream analysis waits on Twitch's mostly-empty timed_id3
        # track; with low-latency (real-time) delivery that delayed the first audio by
        # ~3 s. One second is plenty to identify the AAC stream.
        source = ffmpeg.input("pipe:", loglevel="panic", analyzeduration=1_000_000)
        args = ffmpeg.compile(_pcm_output(source))
        process = popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except Exception:
        stream_fd.close()
        raise

    pump = threading.Thread(target=_pump, args=(stream_fd, process), daemon=True,
                            name="stream-audio-pump")
    pump.start()
    return StreamAudio(process, stream_fd, pump, quality)
