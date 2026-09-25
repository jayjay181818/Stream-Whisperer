"""
Stream connection management for Stream Whisperer.
Handles streamlink and ffmpeg processes with proper resource management.
"""

import subprocess
import threading
import sys
from pathlib import Path
from typing import Optional, Dict, Any, Callable
from contextlib import contextmanager
import logging
import ffmpeg

from core.config import ProxyConfig
from core.process_manager import ProcessManager

logger = logging.getLogger(__name__)
SAMPLE_RATE = 16000


def get_streamlink_command_base():
    """Prefer the Streamlink executable installed beside the current Python runtime."""
    scripts_dir = Path(sys.executable).resolve().parent
    for executable_name in ("streamlink.exe", "streamlink"):
        candidate = scripts_dir / executable_name
        if candidate.exists():
            return [str(candidate)]
    return ["streamlink"]


class StreamConnectionError(Exception):
    """Exception raised when stream connection fails."""
    pass


class StreamConnectionManager:
    """
    Manages stream connections, proxy configuration, and subprocess lifecycle.
    Separates stream handling from audio processing logic.
    """
    
    def __init__(self, proxy_config: Optional[ProxyConfig] = None):
        """
        Initialize stream connection manager.
        
        Args:
            proxy_config: Optional proxy configuration
        """
        self.proxy_config = proxy_config
        self.ffmpeg_process: Optional[subprocess.Popen] = None
        self.streamlink_process: Optional[subprocess.Popen] = None
        self._writer_thread: Optional[threading.Thread] = None
        self._should_stop = False
        self.process_manager = ProcessManager(timeout=5)
        
        # Callbacks for status updates
        self.on_status_change: Optional[Callable[[str], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None
        
    def set_callbacks(self, on_status_change: Optional[Callable[[str], None]] = None,
                     on_error: Optional[Callable[[str], None]] = None):
        """Set callback functions for status updates and errors."""
        self.on_status_change = on_status_change
        self.on_error = on_error
        
    def _emit_status(self, message: str):
        """Emit status change message."""
        logger.info(message)
        if self.on_status_change:
            self.on_status_change(message)
            
    def _emit_error(self, message: str):
        """Emit error message."""
        logger.error(message)
        if self.on_error:
            self.on_error(message)
    
    def _sanitize_url(self, url: str) -> str:
        """
        Sanitize URL to prevent command injection.
        
        Args:
            url: Stream URL to sanitize
            
        Returns:
            Sanitized URL safe for subprocess
        """
        # Basic URL validation and sanitization
        url = url.strip()
        
        # Check for basic URL format
        if not (url.startswith('http://') or url.startswith('https://') or 
                url.startswith('rtmp://') or url.startswith('rtmps://') or
                '.' in url):  # Allow domain names without protocol
            raise StreamConnectionError(f"Invalid URL format: {url}")
            
        # Remove any shell metacharacters that could be dangerous
        dangerous_chars = [';', '&', '|', '`', '$', '(', ')', '<', '>', '\n', '\r']
        for char in dangerous_chars:
            if char in url:
                raise StreamConnectionError(f"URL contains dangerous character '{char}': {url}")
                
        return url
    
    def _build_proxy_args(self) -> list:
        """
        Build proxy arguments for streamlink command.
        
        Returns:
            List of command arguments for proxy configuration
        """
        if not self.proxy_config or not self.proxy_config.enabled or not self.proxy_config.host:
            return []
            
        args = []
        proxy_type = self.proxy_config.proxy_type.lower()
        
        # Build proxy URL - use environment variable for credentials security
        if self.proxy_config.username and self.proxy_config.password:
            # Set credentials via environment variables for security
            import os
            os.environ['STREAMLINK_HTTP_PROXY_USERNAME'] = self.proxy_config.username
            os.environ['STREAMLINK_HTTP_PROXY_PASSWORD'] = self.proxy_config.password
            proxy_url = f"{proxy_type}://{self.proxy_config.host}:{self.proxy_config.port}"
        else:
            proxy_url = f"{proxy_type}://{self.proxy_config.host}:{self.proxy_config.port}"
        
        # Add proxy arguments
        args.extend(['--http-proxy', proxy_url])
        if proxy_type in ['https']:
            args.extend(['--https-proxy', proxy_url])
            
        return args
    
    def _build_streamlink_command(self, stream_url: str, quality: str, twitch_token: Optional[str] = None) -> list:
        """
        Build streamlink command with proper sanitization.
        
        Args:
            stream_url: Stream URL (will be sanitized)
            quality: Stream quality to request
            twitch_token: Optional Twitch authentication token
            
        Returns:
            Command list for subprocess
        """
        # Sanitize the URL first
        safe_url = self._sanitize_url(stream_url)
        
        # Build base command - use list format to prevent shell injection
        # Place output option before URL to comply with argparse
        cmd = [*get_streamlink_command_base(), '-O']
        
        # Add proxy configuration
        cmd.extend(self._build_proxy_args())
        
        # Add Twitch-specific options
        if 'twitch.tv/' in safe_url.lower():
            if twitch_token:
                # Use API header form for compatibility across Streamlink versions
                cmd.extend(['--twitch-api-header', f'Authorization=OAuth {twitch_token}'])
        
        # Add stream URL and quality (already sanitized)
        cmd.extend([safe_url, quality])
        
        return cmd

    def _redact_command(self, cmd: list) -> list:
        """Redact credentials and token values before logging command arguments."""
        redacted = []
        redact_next = False
        for arg in cmd:
            if redact_next:
                redacted.append("<redacted>")
                redact_next = False
                continue
            if arg in {"--twitch-api-header"}:
                redacted.append(arg)
                redact_next = True
            elif arg.startswith("Authorization=OAuth "):
                redacted.append("Authorization=OAuth <redacted>")
            else:
                redacted.append(arg)
        return redacted

    def _resolve_quality(self, stream_url: str, requested_quality: str) -> str:
        """
        Query available qualities via Streamlink's Python API and choose a valid quality.

        Preference order: requested -> audio_only -> audio_opus -> audio_mp4a -> best -> worst -> first available.
        """
        try:
            import streamlink
        except Exception as e:
            # If streamlink module is unavailable, fall back to the requested quality
            logger.debug(f"Streamlink Python API unavailable, using requested quality: {requested_quality} ({e})")
            return requested_quality

        try:
            # Configure session (honor proxy if provided)
            session = streamlink.Streamlink()
            if self.proxy_config and self.proxy_config.enabled and self.proxy_config.host:
                proxy_url = f"{self.proxy_config.proxy_type.lower()}://{self.proxy_config.host}:{self.proxy_config.port}"
                session.set_option('http-proxy', proxy_url)
                session.set_option('https-proxy', proxy_url)

            streams = session.streams(stream_url)
        except Exception as e:
            logger.debug(f"Failed to query stream qualities via Streamlink API: {e}")
            # Fall back to the requested quality; the CLI will error if invalid
            return requested_quality

        if not streams:
            logger.debug("No streams available from Streamlink API; using requested quality")
            return requested_quality

        preferences = [requested_quality, 'audio_only', 'audio_opus', 'audio_mp4a', 'best', 'worst']
        for q in preferences:
            if q in streams:
                return q

        # Final fallback: first available key
        try:
            return next(iter(streams.keys()))
        except Exception:
            return requested_quality
    
    @contextmanager
    def _stream_connection(self, stream_url: str, quality: str = "audio_only", 
                          direct_url: bool = False, twitch_token: Optional[str] = None):
        """
        Context manager for stream connection with automatic cleanup.
        
        Args:
            stream_url: Stream URL to connect to
            quality: Preferred stream quality
            direct_url: Whether to skip streamlink processing
            twitch_token: Optional Twitch authentication token
            
        Yields:
            FFmpeg process with audio stream
        """
        try:
            if direct_url:
                # Direct FFmpeg connection
                self._emit_status(f"Connecting directly to: {stream_url}")
                safe_url = self._sanitize_url(stream_url)
                
                self.ffmpeg_process = (
                    ffmpeg.input(safe_url, loglevel="panic")
                    .output("pipe:", format="s16le", acodec="pcm_s16le", ac=1, ar=SAMPLE_RATE)
                    .run_async(pipe_stdout=True)
                )
                self.process_manager.register_process(self.ffmpeg_process)
                
                yield self.ffmpeg_process
            else:
                # Streamlink + FFmpeg pipeline (using subprocess approach like original)
                self._emit_status(f"Opening stream: {stream_url}")
                
                # Resolve quality via Streamlink API with fallback order
                resolved_quality = self._resolve_quality(stream_url, quality)
                if resolved_quality != quality:
                    self._emit_status(f"Using quality: {resolved_quality} (requested: {quality})")
                else:
                    self._emit_status(f"Using quality: {resolved_quality}")
                
                # Build and execute streamlink command
                streamlink_cmd = self._build_streamlink_command(stream_url, resolved_quality, twitch_token)
                
                # Log command without token values.
                logger.debug(f"Streamlink command: {' '.join(self._redact_command(streamlink_cmd))}")

                self.streamlink_process = subprocess.Popen(
                    streamlink_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                self.process_manager.register_process(self.streamlink_process)

                try:
                    self.streamlink_process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass

                if self.streamlink_process.poll() is not None:
                    _, stderr = self.streamlink_process.communicate(timeout=1)
                    err_text = stderr.decode(errors='ignore') if stderr else ''
                    err_preview = err_text[-800:].strip() if err_text else ""
                    error_msg = err_preview or "Streamlink process ended unexpectedly"
                    raise StreamConnectionError(f"Streamlink failed: {error_msg}")

                # Create FFmpeg process with management.
                try:
                    ffmpeg_proc = (
                        ffmpeg.input("pipe:", loglevel="panic")
                        .output("pipe:", format="s16le", acodec="pcm_s16le", ac=1, ar=SAMPLE_RATE)
                        .run_async(pipe_stdin=True, pipe_stdout=True)
                    )
                    self.process_manager.register_process(ffmpeg_proc)
                    self.ffmpeg_process = ffmpeg_proc
                except ffmpeg.Error as e:
                    raise StreamConnectionError(f"Failed to start FFmpeg: {e}") from e

                self._should_stop = False
                self._writer_thread = threading.Thread(
                    target=self._stream_writer,
                    name=f"stream_writer_{id(self)}",
                    args=(self.streamlink_process, self.ffmpeg_process),
                    daemon=True,
                )
                self._writer_thread.start()
                
                yield self.ffmpeg_process
                
        finally:
            self._cleanup_connection()
    
    def _stream_writer(self, streamlink_proc: subprocess.Popen, ffmpeg_proc: subprocess.Popen):
        """
        Writer thread to pipe streamlink output to ffmpeg input.
        Handles backpressure and proper cleanup.
        """
        try:
            while not self._should_stop and streamlink_proc.poll() is None and ffmpeg_proc.poll() is None:
                try:
                    # Read with timeout to allow periodic checking
                    chunk = streamlink_proc.stdout.read(65536)
                    if not chunk:
                        break
                    
                    if ffmpeg_proc.stdin:
                        ffmpeg_proc.stdin.write(chunk)
                        
                except (BrokenPipeError, OSError) as e:
                    logger.debug(f"Stream writer pipe error (expected during shutdown): {e}")
                    break
                except Exception as e:
                    logger.error(f"Stream writer error: {e}")
                    break
                    
        finally:
            # Clean up pipes
            try:
                if ffmpeg_proc.stdin:
                    ffmpeg_proc.stdin.close()
            except Exception:
                pass
            
            try:
                if streamlink_proc.stdout:
                    streamlink_proc.stdout.close()
            except Exception:
                pass
    
    def _cleanup_connection(self):
        """Clean up all processes and threads."""
        self._should_stop = True
        
        # Stop writer thread
        if self._writer_thread and self._writer_thread.is_alive():
            self._writer_thread.join(timeout=2.0)
        
        try:
            self.process_manager.cleanup_all(force_termination=True)
        except Exception as e:
            logger.error(f"Error cleaning up stream processes: {e}")
        
        # Reset state
        self.ffmpeg_process = None
        self.streamlink_process = None
        self._writer_thread = None
    
    def connect_stream(self, stream_url: str, quality: str = "audio_only", 
                      direct_url: bool = False, twitch_token: Optional[str] = None):
        """
        Connect to stream and return context manager for audio processing.
        
        Args:
            stream_url: Stream URL to connect to
            quality: Preferred stream quality
            direct_url: Whether to skip streamlink processing
            twitch_token: Optional Twitch authentication token
            
        Returns:
            Context manager yielding FFmpeg process
        """
        return self._stream_connection(stream_url, quality, direct_url, twitch_token)
    
    def is_connected(self) -> bool:
        """Check if stream is currently connected."""
        return (self.ffmpeg_process is not None and 
                self.ffmpeg_process.poll() is None)
    
    def disconnect(self):
        """Disconnect from current stream."""
        self._cleanup_connection()
        self._emit_status("Disconnected from stream")


class ReconnectionPolicy:
    """
    Manages reconnection attempts with configurable strategies.
    Separated from connection logic for better testability.
    """
    
    def __init__(self, max_attempts: int = 5, base_delay: int = 10, 
                 exponential_backoff: bool = True):
        """
        Initialize reconnection policy.
        
        Args:
            max_attempts: Maximum number of reconnection attempts
            base_delay: Base delay between attempts in seconds
            exponential_backoff: Whether to use exponential backoff
        """
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.exponential_backoff = exponential_backoff
        self.current_attempt = 0
        
    def should_attempt_reconnection(self) -> bool:
        """Check if should attempt reconnection."""
        return self.current_attempt < self.max_attempts
    
    def get_delay(self) -> float:
        """Get delay for current attempt."""
        if self.exponential_backoff:
            delay = self.base_delay * (2 ** self.current_attempt)
            return min(delay, 120.0)  # Cap at 2 minutes
        else:
            return float(self.base_delay)
    
    def record_attempt(self):
        """Record a reconnection attempt."""
        self.current_attempt += 1
    
    def reset(self):
        """Reset attempt counter after successful connection."""
        self.current_attempt = 0
    
    def get_status(self) -> Dict[str, Any]:
        """Get current reconnection status."""
        return {
            'attempt': self.current_attempt,
            'max_attempts': self.max_attempts,
            'next_delay': self.get_delay() if self.should_attempt_reconnection() else None,
            'can_reconnect': self.should_attempt_reconnection()
        }
