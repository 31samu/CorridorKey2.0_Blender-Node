# SPDX-License-Identifier: GPL-3.0-or-later
"""Install the standalone Windows runtime."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import time
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import ZipFile

PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/"
    "cpython-3.12.16%2B20261110-x86_64-pc-windows-msvc-install_only.tar.gz"
)
PYTHON_HASH = "e23fe5b16926de1d81661b1a97352e89fb167549c55a6825796ccd0f32ec7f1b"
FFMPEG_RELEASE = "ffmpeg-8.1.2-essentials_build"
FFMPEG_URL = f"https://github.com/GyanD/codexffmpeg/releases/download/8.1.2/{FFMPEG_RELEASE}.zip"
FFMPEG_HASH = "db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec"


class _HttpsRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise ValueError("Download was redirected away from HTTPS.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_HttpsRedirectHandler())


def urlopen(url, timeout=45):
    return _OPENER.open(url, timeout=timeout)


def fetch(url, target, checksum):
    if not url.lower().startswith("https://"):
        raise ValueError("Download URL must use HTTPS.")
    partial = target.with_name(target.name + ".part")
    try:
        for attempt in range(3):
            try:
                with urlopen(url, timeout=45) as response, partial.open("wb") as stream:
                    if not response.geturl().lower().startswith("https://"):
                        raise ValueError("Download was redirected away from HTTPS.")
                    size = response.headers.get("Content-Length")
                    shutil.copyfileobj(response, stream, length=1024 * 1024)
                if size and partial.stat().st_size != int(size):
                    raise OSError(f"Incomplete download: {target.name}")
                with partial.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
                        raise OSError(f"Checksum mismatch: {target.name}")
                partial.replace(target)
                return
            except OSError as error:
                partial.unlink(missing_ok=True)
                if attempt == 2:
                    raise
                print(f"Retrying {target.name}: {error}", flush=True)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


def rename_with_retry(source, destination):
    # Windows Defender can briefly lock freshly extracted executables or DLLs.
    for attempt in range(6):
        try:
            source.rename(destination)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.25 * (attempt + 1))


def install_archive(url, destination, top_level, required_file, checksum, zip_archive=False):
    if (destination / required_file).is_file():
        return
    with tempfile.TemporaryDirectory(prefix="dl-", dir=destination.parent) as work:
        work = Path(work)
        archive = work / "download"
        fetch(url, archive, checksum)
        if zip_archive:
            with ZipFile(archive) as source:
                source.extractall(work)
        else:
            with tarfile.open(archive, "r:gz") as source:
                source.extractall(work, filter="data")
        extracted = work / top_level
        if not (extracted / required_file).is_file():
            raise RuntimeError(f"The downloaded archive is missing {required_file}.")
        if destination.exists():
            shutil.rmtree(destination)
        rename_with_retry(extracted, destination)


def lock_runtime(lock, shared):
    import ctypes
    import msvcrt

    # Lock the same first byte as previous installers. LockFileEx permits shared
    # readers, including on an empty file. Closing the handle releases the lock.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(lock.fileno()))
    overlapped = (ctypes.c_uint64 * 4)()  # Zeroed Win64 OVERLAPPED, offset zero.
    fail_immediately, exclusive = 1, 2
    flags = fail_immediately if shared else fail_immediately | exclusive
    if not kernel.LockFileEx(handle, flags, 0, 1, 0, overlapped):
        error = ctypes.get_last_error()
        if error == 33:  # ERROR_LOCK_VIOLATION
            raise BlockingIOError
        raise ctypes.WinError(error)


def link_or_copy(source, destination):
    # File hard links work without the Windows symlink privilege.
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def attach_models(staged, checkout, models, previous):
    for name in ("weights", "vfms"):
        shutil.copytree(models / name, staged / name, dirs_exist_ok=True, copy_function=link_or_copy,
                        ignore=shutil.ignore_patterns(".cache", "__pycache__", ".gitkeep"))


def install_dependencies(root, target, install_packages):
    python = root / target.python
    dependencies_ready = root / "dependencies-ready"
    if not python.is_file():
        dependencies_ready.unlink(missing_ok=True)
        if shutil.disk_usage(root).free < 20_000_000_000:
            raise RuntimeError("Allow at least 20 GB of free space for first-time CUDA setup.")

    print("SETUP 1 Downloading Python and FFmpeg", flush=True)
    install_archive(PYTHON_URL, python.parent, "python", "python.exe", PYTHON_HASH)
    install_archive(FFMPEG_URL, root / "ff", FFMPEG_RELEASE, "bin/ffmpeg.exe", FFMPEG_HASH, zip_archive=True)
    if not dependencies_ready.is_file():
        subprocess.run([python, "-I", "-m", "ensurepip", "--upgrade"], check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        install_packages(python)
        dependencies_ready.touch()
    return python, root / target.ffmpeg
