"""Standalone driver check. Keep native CUDA initialisation out of GUI startup."""

import ctypes
import sys


def count_devices():
    if sys.platform == "win32":
        # A crashing driver must not leave the parent waiting for a system dialog.
        ctypes.WinDLL("kernel32").SetErrorMode(0x0001 | 0x0002)
        loader, names = ctypes.WinDLL, ("nvcuda.dll",)
    elif sys.platform.startswith("linux"):
        loader, names = ctypes.CDLL, ("libcuda.so.1", "libcuda.so")
    else:
        return 0

    for name in names:
        try:
            lib = loader(name)
        except OSError:
            continue
        lib.cuInit.argtypes = (ctypes.c_uint,)
        lib.cuInit.restype = ctypes.c_int
        lib.cuDeviceGetCount.argtypes = (ctypes.POINTER(ctypes.c_int),)
        lib.cuDeviceGetCount.restype = ctypes.c_int
        count = ctypes.c_int()
        if lib.cuInit(0) == 0 and lib.cuDeviceGetCount(ctypes.byref(count)) == 0:
            return count.value
        return 0
    return 0


if __name__ == "__main__":
    print(count_devices())
