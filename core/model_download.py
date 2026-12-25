"""Download models in a child process, so progress is visible and a cancel can't hurt the app.

The parent calls fetch_faster_whisper() or fetch_openai_whisper() before it builds a model. The child
holds no GPU state, so killing it is safe. Partial data stays under a temporary name and resumes later.

Hugging Face models go into the normal Hugging Face cache, but huggingface_hub only supplies the file
list. Version 2 of its downloader can't resume, and leaves gigabytes behind when it is killed.
"""

import errno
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
ATTEMPTS = 5  # connections in a row that bring no new data before giving up


class DownloadCancelled(Exception):
    """The user stopped the download."""


# --- Parent process ---

def _run(spec, cancelled, progress):
    child = subprocess.Popen(
        [sys.executable, "-m", "core.model_download", json.dumps(spec)],
        cwd=Path(__file__).resolve().parent.parent,
        stdin=subprocess.PIPE,  # closes if this process dies, which ends the child
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        env=dict(os.environ, PYTHONIOENCODING="utf-8"),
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
    folder = _repo_folder(repo, cache_dir)
    try:
        path = folder / "snapshots" / (folder / "refs" / "main").read_text("utf-8").strip()
    except OSError:
        return None
    complete = all(any(file.is_file() for file in path.glob(name))
                   for name in ("config.json", "model.bin", "vocabulary.*"))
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


def _size(path):
    return path.stat().st_size if path.is_file() else 0


def _download_repo(repo, cache_dir):
    from huggingface_hub import HfApi, hf_hub_url
    from huggingface_hub.utils import build_hf_headers

    info = HfApi().model_info(repo, files_metadata=True)
    folder = _repo_folder(repo, cache_dir)
    snapshot = folder / "snapshots" / info.sha
    files = []
    for item in info.siblings:
        if any(fnmatch.fnmatch(item.rfilename, pattern) for pattern in HF_PATTERNS):
            sha256 = getattr(item.lfs, "sha256", None)  # only large files have one
            part = folder / "blobs" / f"{sha256 or item.blob_id}.incomplete"
            files.append((item.rfilename, item.size, sha256, part))
    files.sort(key=lambda file: file[1])  # model.bin last: once it exists, the model is complete
    total = sum(size for _, size, _, _ in files)
    (folder / "blobs").mkdir(parents=True, exist_ok=True)
    _check_space(folder, total - sum(_size(snapshot / name) or _size(part) for name, _, _, part in files))
    done = 0
    for name, size, sha256, part in files:
        _download_file(hf_hub_url(repo, name, revision=info.sha), snapshot / name, sha256, part, size,
                       build_hf_headers(), lambda now, _: _send(done=done + now, total=total))
        done += size
    reference = folder / "refs" / "main"
    reference.parent.mkdir(exist_ok=True)
    reference.write_text(info.sha, "utf-8")
    return str(snapshot)


def _download_checkpoint(url, target, sha256):
    target = Path(target)
    _download_file(url, target, sha256, target.with_name(target.name + ".part"), None, {},
                   lambda done, total: _send(done=done, total=total))
    return str(target)


def _download_file(url, target, sha256, part, size, headers, progress):
    """Download to `part`, continuing what is there, then check it and move it to `target`."""
    from filelock import FileLock

    target.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(f"{part}.lock"):  # another window may be downloading the same model
        if target.is_file():
            return
        failures = 0
        while True:
            before = _size(part)
            try:
                size = _receive(url, part, size, headers, progress)
                break
            except OSError as exc:  # includes every error from requests
                response = getattr(exc, "response", None)
                if response is not None and response.status_code < 500 or exc.errno == errno.ENOSPC:
                    raise
                failures = 1 if _size(part) > before else failures + 1
                if failures >= ATTEMPTS:
                    raise
                time.sleep(failures)
        if _size(part) != size or sha256 and _sha256(part) != sha256:
            part.unlink()
            raise OSError("The downloaded model is damaged. Try again.")
        os.replace(part, target)


def _receive(url, part, size, headers, progress):
    """Fetch the rest of the file over one connection. Returns the size of the whole file."""
    import requests

    start = _size(part)
    if start and start == size:
        return size
    headers = dict(headers, **{"Accept-Encoding": "identity"})
    if start:
        headers["Range"] = f"bytes={start}-"
    # requests drops the login header when it is redirected to another server
    with requests.get(url, headers=headers, stream=True, timeout=30) as response:
        if response.status_code == 416:
            return start  # nothing left to send. The caller checks the file.
        response.raise_for_status()
        with part.open("ab" if response.status_code == 206 else "wb") as output:
            done = output.tell()
            if size is None:
                size = done + int(response.headers["Content-Length"])
                _check_space(part.parent, size - done)
            progress(done, size)
            reported = done
            for chunk in response.iter_content(1 << 18):
                output.write(chunk)
                done += len(chunk)
                if done - reported >= size / 200:
                    reported = done
                    progress(done, size)
    if done < size:
        raise ConnectionError("The connection closed early.")
    progress(done, size)
    return size


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as data:
        while chunk := data.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _child(spec):
    def exit_with_parent():
        sys.stdin.buffer.read()
        os._exit(1)

    threading.Thread(target=exit_with_parent, daemon=True).start()
    try:
        path = _download_repo(**spec) if "repo" in spec else _download_checkpoint(**spec)
        _send(path=path)
    except _NoSpace as exc:
        _send(problem=str(exc))
    except Exception as exc:
        _send(error=f"{type(exc).__name__}: {exc}")
    sys.stdout.flush()
    os._exit(0)  # don't wait for the stdin watcher


if __name__ == "__main__":
    _child(json.loads(sys.argv[1]))
