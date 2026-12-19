# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared managed PyTorch installer. Also launched by Blender as an isolated script."""

from functools import partial
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

if not __package__:
    # Python -I excludes the script directory. Import only from this extension.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import setup_macos
    import setup_windows
    from runtime_target import TARGET, UNSUPPORTED
else:
    from . import setup_macos, setup_windows
    from .runtime_target import TARGET, UNSUPPORTED

HOSTS = {"darwin": setup_macos, "win32": setup_windows}
BACKEND_REVISION = "463ef95e8a3f22e5d4870eb4e7a4e75cd577970b"
BACKEND_URL = f"https://codeload.github.com/31samu/CorridorKey2.0/tar.gz/{BACKEND_REVISION}"
BACKEND_HASH = "504a458e64ba8594d20a86f05580ddfdaad776c8ea0dae439e79377e182360f7"
MODEL_REVISION = "cf44a8db3f024bb49fd59daa408848ccf05f7477"
UTILS3D_REVISION = "83bfa5bda008803f6521ce9547f94023b8afeddd"
MODEL_FILES = (
    "weights/corridorkey_v2.safetensors",
    "weights/foundation_stats.safetensors",
    "vfms/moge/model.pt",
    "vfms/cradio/C-RADIOv4-SO400M/model.safetensors",
    "vfms/rvm/pretrain_rvm_small16_256_204031069.npz",
)


def open_runtime_lock(root, *, shared):
    lock = (root / "setup.lock").open("a+b")
    try:
        HOSTS[sys.platform].lock_runtime(lock, shared)
    except BlockingIOError:
        lock.close()
        activity = "setup" if shared else "analysis or setup"
        raise RuntimeError(f"Wait for CorridorKey {activity} in another Blender instance to finish.") from None
    except BaseException:
        lock.close()
        raise
    return lock


def backend_path(root):
    return root / f"backend-{BACKEND_REVISION}"


def models_present(directory):
    return all((directory / name).is_file() for name in MODEL_FILES)


def installed_paths(root, target=TARGET):
    ready = root / "ready"
    if target is None or not ready.is_file():
        return None
    revision = ready.read_text(encoding="utf-8").strip()
    if revision and (len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision)):
        return None
    # Both original installers used an empty marker and an unversioned checkout.
    checkout = root / (f"backend-{revision}" if revision else target.legacy_checkout)
    python, ffmpeg = root / target.python, root / target.ffmpeg
    if (all(p.is_file() and os.access(p, os.X_OK) for p in (python, ffmpeg))
            and (checkout / "infer.py").is_file() and models_present(checkout)):
        return python, checkout, ffmpeg


def run(*args, **kwargs):
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    subprocess.run(args, check=True, **kwargs)


def install_packages(root, checkout, target, python, *extras):
    print(f"SETUP 2 Installing PyTorch for {target.gpu}", flush=True)
    requirements = root / "requirements.txt"
    requirements.write_text((checkout / "requirements.txt").read_text(encoding="utf-8").replace(
        f"git+https://github.com/EasternJournalist/utils3d.git@{UTILS3D_REVISION}",
        f"https://codeload.github.com/EasternJournalist/utils3d/tar.gz/{UTILS3D_REVISION}",
    ), encoding="utf-8")
    pip = (python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check")
    options = ("install", "--progress-bar", "raw", "--cache-dir", root / "pip-cache", "--timeout", "45", "--retries", "4")
    suffix = f"+{target.wheel_build}" if target.wheel_build else ""
    wheels = (f"torch==2.9.1{suffix}", f"torchvision==0.24.1{suffix}")
    if target.wheel_build:
        index = f"https://download.pytorch.org/whl/{target.wheel_build}"
        run(*pip, *options, "--index-url", index, *wheels)
        run(*pip, *options, "--index-url", "https://pypi.org/simple",
            "--extra-index-url", index, "-r", requirements, *wheels, *extras)
    else:
        run(*pip, *options, "--index-url", "https://pypi.org/simple", "-r", requirements, *wheels, *extras)
    run(*pip, "check")


def verify_runtime(gpu, python, checkout, ffmpeg):
    print(f"SETUP 4 Verifying the {gpu} runtime", flush=True)
    run(ffmpeg, "-version")
    run(python, "-E", "-s", "-X", "utf8", checkout / "infer.py", "--help", cwd=checkout)
    run(python, "-E", "-s", "-X", "utf8", "-c",
        "from corridorkey.runtime import RuntimePaths; RuntimePaths.from_package('.').validate()", cwd=checkout)
    if not models_present(checkout):
        raise RuntimeError("Missing model files. Run Set Up CorridorKey again.")


def install(root, target=TARGET):
    if target is None:
        raise RuntimeError(UNSUPPORTED)
    host = HOSTS[target.system]
    previous = installed_paths(root, target)
    checkout = backend_path(root)
    if previous and previous[1] == checkout:
        return

    print(f"SETUP 1 Downloading the {target.gpu} backend", flush=True)
    archive = root / f"{checkout.name}.tar.gz"
    host.fetch(BACKEND_URL, archive, BACKEND_HASH)
    with tempfile.TemporaryDirectory(dir=root) as temporary:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(temporary, filter="data")
        staged = Path(temporary) / f"CorridorKey2.0-{BACKEND_REVISION}"
        if previous:
            python, _, ffmpeg = previous
            print("SETUP 2 Reusing PyTorch and FFmpeg", flush=True)
        else:
            packages = partial(install_packages, root, staged, target)
            python, ffmpeg = host.install_dependencies(root, target, packages)
            # Free downloaded wheels before fetching ~5 GB of models.
            shutil.rmtree(root / "pip-cache", ignore_errors=True)
        run(python, "-I", "-c", "import torch; " + target.gpu_check)

        # Old installs keep the weights in their original directory. New ones
        # download once to a stable location outside the versioned checkout.
        models = root / target.legacy_checkout
        if not models_present(models):
            models = root / "models"
        if models_present(models):
            print("SETUP 3 Reusing installed model files", flush=True)
        else:
            print("SETUP 3 Downloading CorridorKey and foundation models", flush=True)
            run(python, "-E", "-s", "-X", "utf8", "-u", staged / "scripts/download_weights.py",
                "--package_root", models, "--corridorkey_revision", MODEL_REVISION, cwd=staged,
                env={**os.environ, "HF_HOME": str(root / "hf"), "HF_HUB_OFFLINE": "0"})
            if not models_present(models):
                raise RuntimeError("Missing model files. Run Set Up CorridorKey again.")

        host.attach_models(staged, checkout, models, previous)
        # Always verify the extracted code, even after a previously interrupted setup.
        # Keep any pre-existing checkout until the replacement passes the checks.
        rename = getattr(host, "rename_with_retry", Path.rename)
        backup = Path(temporary) / "previous"
        if checkout.exists():
            rename(checkout, backup)
        try:
            rename(staged, checkout)
            verify_runtime(target.gpu, python, checkout, ffmpeg)
        except BaseException:
            if not staged.exists():
                rename(checkout, staged)
            if backup.exists():
                rename(backup, checkout)
            raise

    archive.unlink(missing_ok=True)
    pending = root / "ready.tmp"
    pending.write_text(BACKEND_REVISION, encoding="ascii")
    pending.replace(root / "ready")
    if target.gpu == "MPS":
        setup_macos.maybe_build_native_attention(root, (python, checkout, ffmpeg))
    shutil.rmtree(root / "pip-cache", ignore_errors=True)
    for entry in root.iterdir():
        if (entry != checkout and entry.is_dir() and not entry.is_symlink()
                and re.fullmatch(r"backend-[0-9a-f]{40}", entry.name)):
            shutil.rmtree(entry, ignore_errors=True)


if __name__ == "__main__":
    if TARGET is None:
        raise SystemExit(UNSUPPORTED)
    root = Path(sys.argv[1]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with open_runtime_lock(root, shared=False):
        if "--native-attention" in sys.argv[2:]:
            if TARGET.gpu != "MPS":
                raise SystemExit("Native attention setup requires Apple Silicon.")
            setup_macos.build_native_attention(root, installed_paths(root))
        else:
            install(root)
