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
BACKEND_REVISION = "1e6695c7fed5a73ef358dc7876607ba332898d46"
BACKEND_URL = f"https://codeload.github.com/31samu/CorridorKey2.0/tar.gz/{BACKEND_REVISION}"
BACKEND_HASH = "7c71a1f627dfb51454a8c69609904970f054c18c44ce339709c1412d3649d678"
# Prepend the outgoing pin once per distinct backend update.
PREVIOUS_BACKENDS = (
    "02ea7cc43e418727f6a8ad00dc72ed5cdba7d2bd",
    "2efdce3ae6a3b7ae6debf2280be8e006c32bc674",
    "e2ea236e7786e1459ed8fe6079541b5a6d19f147",
    "99bfc7172255ec4c70207b8f9e4d9d1bd3d38c18",
    "e51434b1e6ffacc270f5c77630a2f1875ec4964c",
    "463ef95e8a3f22e5d4870eb4e7a4e75cd577970b",
    "eeeb131751fe4849a7b65012ae9d62cf943f41f6",
    "453e095e0e7462d0c6c2a1d80eaca5aefe8b6dc4",
    "5ea6b5377527171eef36712b06154eeae2da509c",
    "94cf2e2550c464c73efd3cfa0e2e1b879d96f601",
    "35f9f360e1e7db52a5e94f2c9f4aa218ad84b447",
    "b77df40bb346d7fffa99eed817bf4849d1cbc44c",
    "416c342678898110ad85882548ce77639f5060ca",
    "4168bc213ac0ec546255decf82c0d307a7b7c898",
    "ed2f3b3b83be2b418ae09c962f9a3202a1d94172",
    "a2c60fa0f10e97a14b705fdae4d0c5744418c5a5",
    "07d531d60252c963fa7c3a42c03ccfb7dd5b9da6",
    "ccb897c703eb272212323f3d45683d577bfb2e84",
)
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
