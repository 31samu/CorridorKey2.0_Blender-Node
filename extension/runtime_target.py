# SPDX-License-Identifier: GPL-3.0-or-later
"""Supported runtime combinations. No Blender or PyTorch imports."""

from dataclasses import dataclass
from functools import cache
import platform
import sys


@dataclass(frozen=True)
class RuntimeTarget:
    system: str
    architectures: tuple[str, ...]
    gpu: str
    folder: str
    python: str
    ffmpeg: str
    legacy_checkout: str
    gpu_check: str
    wheel_build: str = ""
    supports_strips: bool = False


MPS = RuntimeTarget(
    system="darwin", architectures=("arm64",), gpu="MPS", folder="runtime-1",
    python="venv/bin/python", ffmpeg="ffmpeg", legacy_checkout="backend",
    supports_strips=True,
    gpu_check=(
        "assert torch.backends.mps.is_available(), 'PyTorch MPS is unavailable'; "
        "x = torch.ones((16, 16), device='mps', dtype=torch.bfloat16); x @ x; torch.mps.synchronize()"
    ),
)
CUDA = RuntimeTarget(
    system="win32", architectures=("amd64", "x86_64"), gpu="CUDA", folder="cuda-1",
    python="py/python.exe", ffmpeg="ff/bin/ffmpeg.exe", legacy_checkout="ck",
    wheel_build="cu128", supports_strips=True,
    gpu_check=(
        "assert torch.version.cuda and torch.cuda.is_available(), 'CUDA unavailable. Check your NVIDIA driver.'; "
        "assert torch.cuda.get_device_capability()[0] >= 8, 'An RTX 30-series or newer GPU is required.'; "
        "print(torch.cuda.get_device_name(0)); "
        "x = torch.ones((16, 16), device='cuda', dtype=torch.bfloat16); x @ x; torch.cuda.synchronize()"
    ),
)
TARGETS = (MPS, CUDA)


def select_target(system, machine, gpu=None):
    for target in TARGETS:
        if (target.system == system and machine.lower() in target.architectures
                and (gpu is None or target.gpu == gpu)):
            return target
    return None


TARGET = select_target(sys.platform, platform.machine())
BACKEND_NAME = TARGET.gpu if TARGET else "Unsupported"
UNSUPPORTED = "CorridorKey requires Apple Silicon with MPS or Windows x64 with NVIDIA CUDA."


def is_mps():
    return TARGET is not None and TARGET.gpu == "MPS"


@cache
def metal_working_set_gib():
    """Query the default Metal device once, without starting a model worker."""
    if not is_mps():
        return None
    import ctypes as c

    try:
        metal = c.CDLL("/System/Library/Frameworks/Metal.framework/Metal")
        objc = c.CDLL("/usr/lib/libobjc.A.dylib")
        create = c.CFUNCTYPE(c.c_void_p)(("MTLCreateSystemDefaultDevice", metal))
        release = c.CFUNCTYPE(None, c.c_void_p)(("objc_release", objc))
        selector = c.CFUNCTYPE(c.c_void_p, c.c_char_p)(("sel_registerName", objc))
        read_size = c.CFUNCTYPE(c.c_uint64, c.c_void_p, c.c_void_p)(("objc_msgSend", objc))
        device = create()
        if device:
            try:
                size = read_size(device, selector(b"recommendedMaxWorkingSetSize"))
                return size / 2**30 if size else None
            finally:
                release(device)
    except (OSError, AttributeError):
        return None
