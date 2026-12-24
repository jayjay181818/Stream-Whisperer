"""Stop child processes before closing pipes that other threads may be using."""

import logging
import subprocess
import sys
import time

logger = logging.getLogger(__name__)


def start_with_children(popen, args, **options):
    """
    Start a process so that whatever it launches is stopped with it.

    On Windows, Chocolatey's ffmpeg.exe is a launcher that runs the real FFmpeg as a child.
    Stopping only the launcher leaves FFmpeg running and holding the audio pipe, so closing
    that pipe hangs. The process starts suspended: a child launched before the two are
    grouped would escape.
    """
    if sys.platform != "win32":
        return popen(args, **options)
    options["creationflags"] = options.get("creationflags", 0) | 0x4  # CREATE_SUSPENDED
    process = popen(args, **options)
    handle = getattr(process, "_handle", None)
    if isinstance(handle, int):
        try:
            _group_children(process, handle)
        finally:
            _resume(process, handle)
    return process


def _resume(process, handle):
    import ctypes
    from ctypes import wintypes

    resume = ctypes.WinDLL("ntdll").NtResumeProcess
    resume.argtypes, resume.restype = [wintypes.HANDLE], ctypes.c_long
    status = resume(int(handle))
    if status < 0:
        process.kill()
        raise OSError(f"Unable to start {process.args[0]} (status {status & 0xFFFFFFFF:#x})")


def _group_children(process, handle):
    import ctypes
    from ctypes import wintypes

    class ExtendedLimits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD),
                    ("working_set", ctypes.c_size_t * 2), ("process_limit", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("scheduling", wintypes.DWORD), ("io", ctypes.c_uint64 * 6),
                    ("memory", ctypes.c_size_t * 4)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    created = kernel32.CreateJobObjectW(None, None)
    if not created:
        return
    job = subprocess.Handle(created)  # also closed when the process object is discarded
    limits = ExtendedLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel32.AssignProcessToJobObject(job, int(handle))):
        process._child_job = job
    else:
        logger.debug("Unable to group child %s (error %s)", process.pid, ctypes.get_last_error())
        job.Close()


def _stop_children(process):
    job = getattr(process, "_child_job", None)
    if isinstance(job, int):
        job.Close()  # Windows ends every process in the group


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
            _stop_children(proc)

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
