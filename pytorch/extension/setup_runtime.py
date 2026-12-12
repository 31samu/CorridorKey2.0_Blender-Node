# SPDX-License-Identifier: GPL-3.0-or-later
"""Install the standalone Apple Silicon MPS runtime without importing it into Blender."""

import fcntl
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import sys

PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/"
    "cpython-3.12.16%2B20261110-aarch64-apple-darwin-install_only.tar.gz"
)
PYTHON_HASH = "e956e60bc9465d577ef8062059aa05cd3a2665b4b8678a2ed24e432368330b8f"
PYTHON_SIZE = 25_371_130
BACKEND_REVISION = "07d531d60252c963fa7c3a42c03ccfb7dd5b9da6"
BACKEND_URL = f"https://codeload.github.com/31samu/CorridorKey2.0/tar.gz/{BACKEND_REVISION}"
BACKEND_HASH = "24b5a7ad95da884aa46d43268728cac585ef1ac3527297f836513e5e50196968"
MODEL_REVISION = "cf44a8db3f024bb49fd59daa408848ccf05f7477"
UTILS3D_REVISION = "83bfa5bda008803f6521ce9547f94023b8afeddd"
MODEL_FILES = (
    "weights/corridorkey_v2.safetensors",
    "weights/foundation_stats.safetensors",
    "vfms/moge/model.pt",
    "vfms/cradio/C-RADIOv4-SO400M/model.safetensors",
    "vfms/rvm/pretrain_rvm_small16_256_204031069.npz",
)


def backend_path(root):
    return root / f"backend-{BACKEND_REVISION}"


def installed_paths(root):
    # An empty ready file is the original 0.5 layout. Keep it usable until
    # the new checkout passes verification and the marker is replaced.
    ready = root / "ready"
    if not ready.is_file():
        return None
    revision = ready.read_text().strip()
    if revision and (len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision)):
        return None
    checkout = root / (f"backend-{revision}" if revision else "backend")
    python, ffmpeg = root / "venv/bin/python", root / "ffmpeg"
    if (
        os.access(python, os.X_OK)
        and os.access(ffmpeg, os.X_OK)
        and (checkout / "infer.py").is_file()
        and all((checkout / name).is_file() for name in MODEL_FILES)
    ):
        return python, checkout, ffmpeg


def verified(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        if len(digest) == 40:
            # Hugging Face reports Git blob IDs for files outside Git LFS.
            checksum = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(chunk)
        else:
            checksum = hashlib.file_digest(stream, "sha256")
        return checksum.hexdigest() == digest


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


def install(root):
    previous = installed_paths(root)
    checkout = backend_path(root)
    if previous and previous[1] == checkout:
        return
    print("SETUP 1 Downloading the MPS backend", flush=True)
    # Keep model storage stable across upgrades, including pre-0.6 installs.
    models = root / "backend"
    if not models.exists():
        models = root / "models"
    if not checkout.exists():
        archive = root / f"{checkout.name}.tar.gz"
        fetch(BACKEND_URL, archive, BACKEND_HASH)
        with tempfile.TemporaryDirectory(dir=root) as temporary:
            staged = Path(temporary) / "backend"
            unpack(archive, staged, f"CorridorKey2.0-{BACKEND_REVISION}")
            for name in ("weights", "vfms"):
                (models / name).mkdir(parents=True, exist_ok=True)
                # Only remove empty placeholder trees in the verified archive.
                shutil.rmtree(staged / name)
                (staged / name).symlink_to(os.path.relpath(models / name, checkout), target_is_directory=True)
            if previous:
                native = Path("corridorkey/native")
                old = previous[1] / native
                new = staged / native
                if ((old / "build/mps_attention.so").is_file()
                        and (old / "mps_attention.mm").is_file()
                        and (old / "mps_attention.mm").read_bytes() == (new / "mps_attention.mm").read_bytes()):
                    shutil.copytree(old / "build", new / "build")
            staged.rename(checkout)
        archive.unlink(missing_ok=True)

    if previous:
        env_python, _, ffmpeg = previous
        print("SETUP 2 Reusing PyTorch and FFmpeg", flush=True)
    else:
        env_python, ffmpeg = install_dependencies(root, checkout)

    if all((checkout / name).is_file() for name in MODEL_FILES):
        print("SETUP 3 Reusing installed model files", flush=True)
    else:
        print("SETUP 3 Downloading CorridorKey and foundation models", flush=True)
        subprocess.run([
            env_python, "-E", "-s", "-u", checkout / "scripts/download_weights.py",
            "--package_root", models, "--corridorkey_revision", MODEL_REVISION,
        ], check=True, cwd=checkout, env={**os.environ, "HF_HOME": str(root / "hf"), "HF_HUB_OFFLINE": "0"})

    print("SETUP 4 Verifying the MPS runtime", flush=True)
    subprocess.run([ffmpeg, "-version"], check=True)
    subprocess.run([env_python, "-E", "-s", checkout / "infer.py", "--help"], check=True, cwd=checkout)
    subprocess.run([
        env_python, "-E", "-s", "-c",
        "from corridorkey.runtime import RuntimePaths; RuntimePaths.from_package('.').validate()",
    ], check=True, cwd=checkout)
    if not all((checkout / name).is_file() for name in MODEL_FILES):
        raise RuntimeError("Missing model files. Run Set Up CorridorKey again.")
    pending = root / "ready.tmp"
    pending.write_text(BACKEND_REVISION)
    pending.replace(root / "ready")
    shutil.rmtree(root / "pip-cache", ignore_errors=True)


def install_dependencies(root, checkout):
    python = root / "python/bin/python3.12"
    if not python.is_file():
        print("SETUP 1 Downloading Python", flush=True)
        archive = root / "python.tar.gz"
        fetch(PYTHON_URL, archive, PYTHON_HASH, PYTHON_SIZE)
        unpack(archive, root / "python", "python")
        archive.unlink(missing_ok=True)
    print("SETUP 2 Installing PyTorch and FFmpeg", flush=True)
    environment = root / "venv"
    env_python = environment / "bin/python"
    dependencies_ready = root / "dependencies-ready"
    if not env_python.is_file() or not dependencies_ready.is_file():
        subprocess.run([python, "-m", "venv", environment], check=True)
        requirements = root / "requirements.txt"
        requirements.write_text((checkout / "requirements.txt").read_text().replace(
            f"git+https://github.com/EasternJournalist/utils3d.git@{UTILS3D_REVISION}",
            f"https://codeload.github.com/EasternJournalist/utils3d/tar.gz/{UTILS3D_REVISION}",
        ))
        subprocess.run([
            env_python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
            "install", "--cache-dir", root / "pip-cache", "--index-url", "https://pypi.org/simple",
            "--timeout", "45", "--retries", "4", "-r", requirements,
            "torch==2.9.1", "torchvision==0.24.1", "imageio-ffmpeg==0.6.0",
        ], check=True)
        subprocess.run([env_python, "-I", "-m", "pip", "--isolated", "check"], check=True)
        dependencies_ready.touch()
    ffmpeg = root / "ffmpeg"
    binary = subprocess.check_output([
        env_python, "-I", "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())",
    ], text=True, env={k: v for k, v in os.environ.items() if k != "IMAGEIO_FFMPEG_EXE"}).strip()
    ffmpeg.unlink(missing_ok=True)
    ffmpeg.symlink_to(os.path.relpath(binary, root))
    subprocess.run([
        env_python, "-I", "-c",
        "import torch; assert torch.backends.mps.is_available(), 'PyTorch MPS is unavailable'; "
        "x = torch.ones((16, 16), device='mps', dtype=torch.bfloat16); x @ x; torch.mps.synchronize()",
    ], check=True)

    return env_python, ffmpeg


def build_native_attention(root):
    paths = installed_paths(root)
    if paths is None:
        raise RuntimeError("Set up the MPS runtime before building native attention.")
    python, checkout, _ = paths
    print("SETUP 1 Building native MPSGraph attention with Xcode", flush=True)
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


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "setup.lock").open("a+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Setup is already running in another Blender window.") from None
        if "--native-attention" in sys.argv[2:]:
            build_native_attention(root)
        else:
            install(root)
