#!/usr/bin/env python3
"""Report the real GUI device list and test native accelerators outside Qt."""

from pathlib import Path
import subprocess
import sys


def test_torch(allow_cuda):
    """Run only in the diagnostic child so a native failure stays isolated."""
    import torch

    print(f"PyTorch {torch.__version__}")
    print(f"CPU tensor creation: {torch.ones(1).item() == 1}")
    if allow_cuda:
        available = torch.cuda.is_available()
        print(f"PyTorch CUDA available: {available}")
        if available:
            print(f"CUDA {torch.version.cuda}, {torch.cuda.device_count()} device(s)")
            print(f"Device: {torch.cuda.get_device_name(0)}")
            print(f"CUDA tensor creation: {torch.ones(1, device='cuda').item() == 1}")
    else:
        print("Skipping CUDA tensor test because the driver check failed or found no device.")
    mps = hasattr(torch.backends, "mps") and torch.backends.mps.is_available()
    print(f"Apple MPS available: {mps}")
    if mps:
        print(f"MPS tensor creation: {torch.ones(1, device='mps').item() == 1}")


def check_accelerators():
    from core.utils import _probe_cuda_driver

    allow_cuda = True
    if sys.platform == "win32":
        count = _probe_cuda_driver()
        print("Windows CUDA driver check failed. Sessions will use CPU while this persists."
              if count is None else f"CUDA devices reported by the driver: {count}")
        allow_cuda = bool(count)
    try:
        result = subprocess.run(
            [sys.executable, "-u", "-X", "utf8", str(Path(__file__).resolve()),
             "--torch" if allow_cuda else "--torch-no-cuda"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"PyTorch diagnostic could not finish: {exc}")
        return False
    print(result.stdout, end="")
    if result.returncode:
        print(f"PyTorch diagnostic process exited with status {result.returncode:#x}.")
        if result.stderr.strip():
            print(result.stderr.strip().splitlines()[-1])
        return False
    return True


def test_gui_initialization():
    """Use the actual panel with disposable settings, without starting the audio worker."""
    try:
        from gui_test_support import temporary_settings
        from PySide6.QtWidgets import QApplication
        from gui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        window = MainWindow(settings=temporary_settings())
        try:
            combo = window.device_combo
            options = [combo.itemText(i) for i in range(combo.count())]
            print(f"GUI device options: {options}")
            print(f"Default selection: {combo.currentText()}")
            return "cpu" in options
        finally:
            window.close()
            app.processEvents()
    except Exception as exc:
        print(f"GUI diagnostic failed: {exc}")
        return False


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] in (["--torch"], ["--torch-no-cuda"]):
        test_torch(sys.argv[1] == "--torch")
        return 0
    print(f"Stream Whisperer device checks on Python {sys.version.split()[0]}")
    torch_ok = check_accelerators()
    gui_ok = test_gui_initialization()
    print("The GUI lists installed hardware. Each session checks whether it can use CUDA.")
    return 0 if torch_ok and gui_ok else 1


if __name__ == "__main__":
    sys.exit(main())
