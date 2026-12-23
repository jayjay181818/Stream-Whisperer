"""Shared offline retry policy for GUI and CLI stream loops."""

from __future__ import annotations

import time
from typing import Callable, Optional


OFFLINE_RETRY_INTERVAL_SECONDS = 10
POST_CONNECT_OFFLINE_TIMEOUT_SECONDS = 120
RETRY_WAIT_POLL_SECONDS = 0.1


class PermanentStreamError(RuntimeError):
    """Local setup or an unsupported input requires the user to change something."""


class StreamUnavailableError(RuntimeError):
    """Raised when Streamlink cannot find a playable stream."""


class OfflineRetryPolicy:
    """Track fixed offline retry behavior for one stream run."""

    def __init__(
        self,
        retry_interval: float = OFFLINE_RETRY_INTERVAL_SECONDS,
        post_connect_timeout: float = POST_CONNECT_OFFLINE_TIMEOUT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.retry_interval = retry_interval
        self.post_connect_timeout = post_connect_timeout
        self._clock = clock
        self.has_connected = False
        self.offline_since: Optional[float] = None

    def mark_connected(self) -> None:
        """Record a successful stream connection and clear offline timing."""
        self.has_connected = True
        self.offline_since = None

    def mark_offline(self) -> None:
        """Record an offline/disconnected state without timing initial failures."""
        if self.has_connected and self.offline_since is None:
            self.offline_since = self._clock()

    def reset(self) -> None:
        """Reset all state for a new stream run."""
        self.has_connected = False
        self.offline_since = None

    def offline_elapsed(self) -> float:
        if self.offline_since is None:
            return 0.0
        return max(0.0, self._clock() - self.offline_since)

    def offline_remaining(self) -> float:
        if not self.has_connected or self.offline_since is None:
            return self.post_connect_timeout
        return max(0.0, self.post_connect_timeout - self.offline_elapsed())

    def should_stop_after_timeout(self) -> bool:
        if not self.has_connected or self.offline_since is None:
            return False
        return self.offline_elapsed() >= self.post_connect_timeout


def wait_for_retry_delay(
    delay_seconds: float,
    should_cancel: Callable[[], bool],
    should_stop: Optional[Callable[[], bool]] = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    poll_seconds: float = RETRY_WAIT_POLL_SECONDS,
) -> bool:
    """Wait for a retry delay while polling cancellation and stop conditions."""
    deadline = clock() + delay_seconds

    while True:
        if should_cancel():
            return False
        if should_stop and should_stop():
            return False

        remaining = deadline - clock()
        if remaining <= 0:
            return True

        sleep(min(poll_seconds, remaining))
