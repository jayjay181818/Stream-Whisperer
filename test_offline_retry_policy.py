#!/usr/bin/env python3
"""Focused tests for fixed offline retry behavior."""

import sys
import types

from core.retry_policy import (
    OFFLINE_RETRY_INTERVAL_SECONDS,
    POST_CONNECT_OFFLINE_TIMEOUT_SECONDS,
    OfflineRetryPolicy,
    wait_for_retry_delay,
)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_initial_offline_retries_forever():
    clock = FakeClock()
    policy = OfflineRetryPolicy(clock=clock)

    for _ in range(20):
        policy.mark_offline()
        assert not policy.should_stop_after_timeout()
        clock.sleep(OFFLINE_RETRY_INTERVAL_SECONDS)

    assert not policy.has_connected
    assert policy.offline_since is None


def test_post_connection_stops_after_120_seconds():
    clock = FakeClock()
    policy = OfflineRetryPolicy(clock=clock)

    policy.mark_connected()
    policy.mark_offline()
    clock.sleep(POST_CONNECT_OFFLINE_TIMEOUT_SECONDS - 0.1)
    assert not policy.should_stop_after_timeout()

    clock.sleep(0.1)
    assert policy.should_stop_after_timeout()
    assert policy.offline_remaining() == 0.0


def test_reconnect_resets_offline_timer():
    clock = FakeClock()
    policy = OfflineRetryPolicy(clock=clock)

    policy.mark_connected()
    policy.mark_offline()
    clock.sleep(POST_CONNECT_OFFLINE_TIMEOUT_SECONDS - 1)
    assert not policy.should_stop_after_timeout()

    policy.mark_connected()
    assert policy.offline_since is None
    assert not policy.should_stop_after_timeout()

    policy.mark_offline()
    clock.sleep(POST_CONNECT_OFFLINE_TIMEOUT_SECONDS - 1)
    assert not policy.should_stop_after_timeout()


def test_wait_loop_cancels_promptly():
    clock = FakeClock()

    waited = wait_for_retry_delay(
        OFFLINE_RETRY_INTERVAL_SECONDS,
        should_cancel=lambda: clock.now >= 0.3,
        sleep=clock.sleep,
        clock=clock,
        poll_seconds=0.1,
    )

    assert not waited
    assert clock.now < 1.0


def test_wait_loop_stops_on_post_connect_timeout():
    clock = FakeClock()
    policy = OfflineRetryPolicy(clock=clock)

    policy.mark_connected()
    policy.mark_offline()
    clock.sleep(POST_CONNECT_OFFLINE_TIMEOUT_SECONDS - 0.2)

    waited = wait_for_retry_delay(
        OFFLINE_RETRY_INTERVAL_SECONDS,
        should_cancel=lambda: False,
        should_stop=policy.should_stop_after_timeout,
        sleep=clock.sleep,
        clock=clock,
        poll_seconds=0.1,
    )

    assert not waited
    assert policy.should_stop_after_timeout()
    assert clock.now < POST_CONNECT_OFFLINE_TIMEOUT_SECONDS + 1


def test_cli_open_stream_raises_for_offline_stream():
    class OfflineSession:
        def set_option(self, key, value):
            pass

        def streams(self, url, options=None):
            return {}

    sentinel = object()
    names = ("streamlink", "streamlink.options", "streamlink.exceptions")
    originals = {name: sys.modules.get(name, sentinel) for name in names}
    sys.modules["streamlink"] = types.SimpleNamespace(Streamlink=OfflineSession)
    sys.modules["streamlink.options"] = types.SimpleNamespace(Options=dict)
    sys.modules["streamlink.exceptions"] = types.SimpleNamespace(
        NoPluginError=type("NoPluginError", (Exception,), {}),
        StreamlinkError=type("StreamlinkError", (Exception,), {}),
    )

    try:
        import translator

        try:
            translator.open_stream("twitch.tv/offline-channel", False, "best")
        except Exception as exc:
            assert exc.__class__.__name__ == "StreamUnavailableError"
            assert "No playable streams" in str(exc)
        else:
            raise AssertionError("open_stream should raise StreamUnavailableError for empty stream options")
    finally:
        for name, original in originals.items():
            if original is sentinel:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original


def main():
    tests = [
        test_initial_offline_retries_forever,
        test_post_connection_stops_after_120_seconds,
        test_reconnect_resets_offline_timer,
        test_wait_loop_cancels_promptly,
        test_wait_loop_stops_on_post_connect_timeout,
        test_cli_open_stream_raises_for_offline_stream,
    ]
    failures = 0
    for test in tests:
        try:
            test()
            print(f"PASS: {test.__name__}")
        except Exception as exc:
            failures += 1
            print(f"FAIL: {test.__name__}: {exc}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
