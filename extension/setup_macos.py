# SPDX-License-Identifier: GPL-3.0-or-later
"""Install the standalone Apple Silicon MPS runtime without importing it into Blender."""

import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/"
    "cpython-3.12.16%2B20261110-aarch64-apple-darwin-install_only.tar.gz"
)
PYTHON_HASH = "e956e60bc9465d577ef8062059aa05cd3a2665b4b8678a2ed24e432368330b8f"
PYTHON_SIZE = 25_371_130


def verified(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def fetch(url, target, digest, size=None):
    if verified(target, digest):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    if not verified(partial, digest):
        if size is not None and partial.is_file() and partial.stat().st_size >= size:
            partial.unlink()
        command = [
            "/usr/bin/curl", "--fail", "--silent", "--show-error", "--location",
            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "30",
            "--retry", "3", "--speed-limit", "1024", "--speed-time", "60",
            "--output", str(partial),
        ]
        resume = partial.is_file() and partial.stat().st_size > 0
        result = subprocess.run([*command, *(["--continue-at", "-"] if resume else []), url])
        if resume and result.returncode in (33, 36):  # Server rejected the range request.
            partial.unlink(missing_ok=True)
            result = subprocess.run([*command, url])
        result.check_returncode()
        if not verified(partial, digest):
            partial.unlink()
            raise ValueError(f"Checksum mismatch for {target.name}")
    partial.replace(target)


def unpack(archive, destination, relative_root):
    if destination.exists():
        return
    staging = destination.with_name(destination.name + ".unpacking")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(staging, filter="data")
    (staging / relative_root).rename(destination)
    shutil.rmtree(staging)


def lock_setup(lock):
    import fcntl

    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Setup is already running in another Blender window.") from None


def attach_models(staged, checkout, models, previous):
    for name in ("weights", "vfms"):
        # The verified archive contains only placeholders in these directories.
        shutil.rmtree(staged / name)
        (staged / name).symlink_to(os.path.relpath(models / name, checkout), target_is_directory=True)
    if previous:
        native = Path("corridorkey/native")
        old, new = previous[1] / native, staged / native
        if ((old / "build/mps_attention.so").is_file()
                and (old / "mps_attention.mm").is_file()
                and (old / "mps_attention.mm").read_bytes() == (new / "mps_attention.mm").read_bytes()):
            shutil.copytree(old / "build", new / "build")


def install_dependencies(root, target, install_packages):
    python = root / "python/bin/python3.12"
    if not python.is_file():
        print("SETUP 1 Downloading Python", flush=True)
        archive = root / "python.tar.gz"
        fetch(PYTHON_URL, archive, PYTHON_HASH, PYTHON_SIZE)
        unpack(archive, root / "python", "python")
        archive.unlink(missing_ok=True)
    environment = root / "venv"
    env_python = root / target.python
    dependencies_ready = root / "dependencies-ready"
    if not env_python.is_file() or not dependencies_ready.is_file():
        subprocess.run([python, "-m", "venv", environment], check=True)
        install_packages(env_python, "imageio-ffmpeg==0.6.0")
        dependencies_ready.touch()
    ffmpeg = root / target.ffmpeg
    binary = subprocess.check_output([
        env_python, "-I", "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())",
    ], text=True, env={k: v for k, v in os.environ.items() if k != "IMAGEIO_FFMPEG_EXE"}).strip()
    ffmpeg.unlink(missing_ok=True)
    ffmpeg.symlink_to(os.path.relpath(binary, root))
    return env_python, ffmpeg


def native_attention_installed(checkout):
    build = checkout / "corridorkey/native/build"
    return (build / "mps_attention.so").is_file() and (build / "torch-version.txt").is_file()


def can_build_native_attention():
    if sys.platform != "darwin":
        return False
    if int(platform.mac_ver()[0].split(".")[0] or 0) < 15:
        return False
    try:
        result = subprocess.run(
            ["/usr/bin/xcode-select", "-p"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=False,
        )
    except OSError:
        return False
    directory = result.stdout.strip()
    return result.returncode == 0 and bool(directory) and Path(directory).is_dir()


def build_native_attention(root, paths, *, announce=True):
    if paths is None:
        raise RuntimeError("Set up the MPS runtime before building native attention.")
    python, checkout, _ = paths
    if announce:
        print("SETUP 1 Building native MPSGraph attention with Command Line Tools", flush=True)
    with tempfile.TemporaryDirectory(dir=root, prefix="native-attention-") as directory:
        staging = Path(directory)
        source = Path("corridorkey/native")
        (staging / source).mkdir(parents=True)
        (staging / "scripts").mkdir()
        builder = Path("scripts/build_mps_attention.py")
        loader = Path("corridorkey/mps_attention.py")
        for relative in (source / "mps_attention.mm", builder, loader):
            shutil.copy2(checkout / relative, staging / relative)
        subprocess.run([python, "-I", staging / builder], check=True, cwd=staging)
        if announce:
            print("SETUP 2 Verifying native MPSGraph attention on the GPU", flush=True)
        subprocess.run([
            python, "-I", "-c",
            "import runpy, sys, torch; "
            "prepare = runpy.run_path(sys.argv[1])['prepare']; "
            "torch.set_grad_enabled(False); "
            "q = torch.ones((1, 2, 256, 64), device='mps', dtype=torch.bfloat16); "
            "attention = prepare(q, q, q); assert attention is not None; "
            "out = attention(0, 128).float().cpu(); "
            "assert torch.allclose(out, torch.ones_like(out))",
            staging / loader,
        ], check=True, cwd=staging, env={**os.environ, "CORRIDORKEY_MPS_NATIVE_ATTENTION": "1"})
        build = source / "build"
        (checkout / build).mkdir(exist_ok=True)
        for name in ("mps_attention.so", "torch-version.txt"):
            (staging / build / name).replace(checkout / build / name)


def maybe_build_native_attention(root, paths):
    if paths is None or native_attention_installed(paths[1]) or not can_build_native_attention():
        return False
    print("SETUP 4 Building optional native MPSGraph attention", flush=True)
    try:
        build_native_attention(root, paths, announce=False)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Skipping optional native MPSGraph attention: {error}", flush=True)
        return False
    return True
