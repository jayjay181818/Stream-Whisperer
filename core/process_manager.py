"""Stop child processes before closing pipes that other threads may be using."""

import logging
import subprocess
import time

logger = logging.getLogger(__name__)


class ProcessManager:
    """Manage only the subprocesses explicitly registered by this session."""

    def __init__(self, timeout: float = 10):
        self.timeout = max(0.0, timeout)
        self.processes: list[subprocess.Popen] = []

    def register_process(self, process: subprocess.Popen):
        if process is not None and process not in self.processes:
            self.processes.append(process)

    def cleanup_all(self, force_termination: bool = True):
        """Use a single time budget for all children, reserving time to reap after kill."""
        start = time.monotonic()
        deadline = start + self.timeout
        grace = deadline - min(1.0, self.timeout / 4) if force_termination else deadline
        pending = list(self.processes)
        for proc in pending:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError as exc:
                    logger.warning("Unable to stop child %s: %s", proc.pid, exc)

        self._wait_until(pending, grace)
        if force_termination:
            for proc in pending:
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError as exc:
                        logger.warning("Unable to kill child %s: %s", proc.pid, exc)
            self._wait_until(pending, deadline)

        for proc in pending:
            if proc.poll() is None:
                # Closing a buffered pipe while its reader is blocked can wait forever.
                logger.warning("Child %s did not exit within the cleanup timeout", proc.pid)
                continue
            for name in ("stdin", "stdout", "stderr"):
                pipe = getattr(proc, name, None)
                if pipe is not None and not pipe.closed:
                    try:
                        pipe.close()
                    except (OSError, ValueError) as exc:
                        logger.debug("Closing %s on %s: %s", name, proc.pid, exc)
            self.processes.remove(proc)

    @staticmethod
    def _wait_until(processes, deadline):
        for proc in processes:
            if proc.poll() is None:
                try:
                    proc.wait(timeout=max(0.0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    continue
