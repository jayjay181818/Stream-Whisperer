"""Download models in a child process, so progress is visible and a cancel can't hurt the app.

The parent calls fetch_faster_whisper() or fetch_openai_whisper() before it builds a model. The child
holds no GPU state, so killing it is safe. Partial data stays under a temporary name and resumes later.
"""

import fnmatch
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from core.retry_policy import PermanentStreamError

# The files faster_whisper.utils.download_model fetches
HF_PATTERNS = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]
PENDING = ".stream-whisperer-pending"  # exists from the start of a download until every file is checked


class DownloadCancelled(Exception):
    """The user stopped the download."""


# --- Parent process ---

def _run(spec, cancelled, progress):
    child = subprocess.Popen(
        [sys.executable, "-m", "core.model_download", json.dumps(spec)],
        cwd=Path(__file__).resolve().parent.parent,
        stdin=subprocess.PIPE,  # closes if this process dies, which ends the child
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        # Plain HTTP can resume a partial file; Xet can't.
        env=dict(os.environ, HF_HUB_DISABLE_PROGRESS_BARS="1", HF_HUB_DISABLE_XET="1", PYTHONIOENCODING="utf-8"),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    lines = queue.Queue()

    def read():
        for line in child.stdout:
            lines.put(line)
        lines.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        while True:
            if cancelled():
                raise DownloadCancelled()
            try:
                line = lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if line is None:
                raise ConnectionError("The model download stopped unexpectedly.")
            message = json.loads(line)
            if "path" in message:
                return message["path"]
            if "problem" in message:
                raise PermanentStreamError(message["problem"])
            if "error" in message:
                raise ConnectionError(message["error"])
            progress(message["done"], message["total"])
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
        child.stdin.close()
        reader.join(5)
        if not reader.is_alive():
            child.stdout.close()


def _cached_snapshot(repo, cache_dir):
    from huggingface_hub import snapshot_download

    if (_repo_folder(repo, cache_dir) / PENDING).exists():
        return None
    try:
        path = Path(snapshot_download(repo, cache_dir=cache_dir, local_files_only=True))
    except Exception:
        return None
    complete = all(any(path.glob(name)) for name in ("config.json", "model.bin", "vocabulary.*"))
    return str(path) if complete else None


def _repo_folder(repo, cache_dir):
    return Path(cache_dir) / ("models--" + repo.replace("/", "--"))


def fetch_faster_whisper(identifier, cancelled, progress):
    """Return a complete local folder, or the identifier when there is nothing to download."""
    if getattr(sys, "frozen", False) or os.path.isdir(identifier):
        return identifier
    from core.utils import import_faster_whisper

    import_faster_whisper()
    from faster_whisper import utils

    repo = getattr(utils, "_MODELS", {}).get(identifier) or (identifier if "/" in identifier else None)
    if repo is None:
        return identifier
    from huggingface_hub import constants

    cache_dir = os.path.abspath(constants.HF_HUB_CACHE)
    return _cached_snapshot(repo, cache_dir) or _run(
        {"repo": repo, "cache_dir": cache_dir}, cancelled, progress)


def fetch_openai_whisper(name, whisper, cancelled, progress):
    """Put the checkpoint where whisper.load_model looks for it. It checks the hash again itself."""
    url = getattr(whisper, "_MODELS", {}).get(name)
    if getattr(sys, "frozen", False) or not isinstance(url, str):
        return
    root = os.path.join(os.getenv("XDG_CACHE_HOME", os.path.join(os.path.expanduser("~"), ".cache")), "whisper")
    target = os.path.abspath(os.path.join(root, os.path.basename(url)))
    if not os.path.exists(target):
        _run({"url": url, "target": target, "sha256": url.split("/")[-2]}, cancelled, progress)


# --- Child process ---

def _send(**message):
    print(json.dumps(message), flush=True)


class _NoSpace(Exception):
    """The message is written for the user."""


def _check_space(folder, needed):
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise _NoSpace(f"Not enough disk space for this model. It needs {needed / 1e9:.1f} GB more in {folder}, "
                       f"and {free / 1e9:.1f} GB is free.")


def _bytes_on_disk(folder):
    total = 0
    for path in folder.rglob("*"):
        try:
            if not path.is_symlink() and path.is_file():
                total += os.stat(path).st_size
        except OSError:
            pass  # moved into place while we looked
    return total


def _download_repo(repo, cache_dir):
    from huggingface_hub import HfApi, snapshot_download

    folder = _repo_folder(repo, cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / PENDING).touch()
    # Needs the network: without the expected sizes a partial copy could pass for a complete one.
    sizes = {item.rfilename: item.size or 0 for item in HfApi().model_info(repo, files_metadata=True).siblings
             if any(fnmatch.fnmatch(item.rfilename, pattern) for pattern in HF_PATTERNS)}
    total = sum(sizes.values())
    _check_space(folder, total - _bytes_on_disk(folder))
    result = {}

    def work():
        try:
            # One file at a time: in parallel, huggingface_hub can try to use symlinks before it has
            # finished checking that Windows allows them, and the download fails.
            result["path"] = snapshot_download(
                repo, cache_dir=cache_dir, allow_patterns=HF_PATTERNS, max_workers=1)
        except BaseException as exc:
            result["error"] = exc

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    while worker.is_alive():
        _send(done=min(_bytes_on_disk(folder), total), total=total)
        worker.join(0.25)
    if "error" in result:
        raise result["error"]
    for name, size in sizes.items():
        path = Path(result["path"], name)
        if not path.is_file() or path.stat().st_size != size:
            path.unlink(missing_ok=True)
            raise OSError(f"{name} did not download completely.")
    (folder / PENDING).unlink()
    return result["path"]


def _download_file(url, target, sha256):
    import urllib.error
    import urllib.request

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    start = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-"} if start else {})
    try:
        response = urllib.request.urlopen(request, timeout=30)
    except urllib.error.HTTPError as exc:
        if exc.code != 416:
            raise
        response = None  # the partial file already holds every byte
    if response is not None:
        with response, part.open("ab" if response.status == 206 else "wb") as output:
            done = output.tell()
            total = done + int(response.headers.get("Content-Length") or 0)
            _check_space(target.parent, total - done)
            reported = 0.0
            while chunk := response.read(1 << 18):
                output.write(chunk)
                done += len(chunk)
                if time.monotonic() - reported > 0.25:
                    reported = time.monotonic()
                    _send(done=done, total=total)
        if done < total:
            raise OSError("The connection closed early.")
    digest = hashlib.sha256()
    with part.open("rb") as data:
        while chunk := data.read(1 << 20):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        part.unlink()
        raise OSError("The downloaded model is damaged. Try again.")
    os.replace(part, target)
    return str(target)


def _child(spec):
    def exit_with_parent():
        sys.stdin.buffer.read()
        os._exit(1)

    threading.Thread(target=exit_with_parent, daemon=True).start()
    try:
        path = _download_repo(**spec) if "repo" in spec else _download_file(**spec)
        _send(path=path)
    except _NoSpace as exc:
        _send(problem=str(exc))
    except Exception as exc:
        _send(error=f"{type(exc).__name__}: {exc}")
    sys.stdout.flush()
    os._exit(0)  # don't wait for the stdin watcher


if __name__ == "__main__":
    _child(json.loads(sys.argv[1]))
