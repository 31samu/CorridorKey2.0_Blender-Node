# SPDX-License-Identifier: GPL-3.0-or-later
"""One optional inference process per Blender instance. JOBS serializes requests."""

from contextlib import suppress
import json
from pathlib import Path
import subprocess

import bpy

from . import process_control

_process = None
_key = None
_busy = False
_release_after_job = False


def _session_key(config):
    python, checkout = config["session"]
    return (python, checkout, config["native_attention"], config.get("mps_optimized"),
            config["time_awareness"], config["larger_batches"])


def loaded():
    return not _busy and _process is not None and _process.poll() is None


def will_reuse(config):
    return "session" in config and loaded() and _key == _session_key(config)


def expire():
    unload(expired=True)


def unload(*, expired=False):
    global _process, _key, _release_after_job
    if _busy:
        _release_after_job = True
        return
    if not expired and bpy.app.timers.is_registered(expire):
        bpy.app.timers.unregister(expire)
    if _process is not None:
        if _process.poll() is None:
            process_control.stop(_process)
        with suppress(OSError):
            _process.stdin.close()
        with suppress(subprocess.TimeoutExpired):
            _process.wait(timeout=0.2)
        _process = _key = None


def _launch(python, checkout, env, directory):
    # Capture startup crashes in the launching job's log until the worker redirects fds.
    # Strip per-job wait paths so subsequent warm requests never inherit stale files.
    worker_env = {
        k: v for k, v in env.items()
        if k not in ("CORRIDORKEY_WAIT_INPUT_READY", "CORRIDORKEY_WAIT_INPUT_ABORT")
    }
    with (directory / "analysis.log").open("ab") as log:
        return subprocess.Popen(
            [python, "-I", "-B", "-X", "utf8", "-u", str(Path(__file__).with_name("model_worker.py")), checkout],
            stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
            cwd=checkout, env=worker_env, **process_control.launch_options(),
        )


def submit(config, command, env, directory):
    global _process, _key, _busy, _release_after_job
    python, checkout = config["session"]
    key = _session_key(config)
    reused = loaded() and _key == key
    if not reused:
        unload()
        _process = _launch(python, checkout, env, directory)
        _key = key
    if bpy.app.timers.is_registered(expire):
        bpy.app.timers.unregister(expire)
    item = [str(directory), command, config["context"] == "strip"]
    wait_ready = env.get("CORRIDORKEY_WAIT_INPUT_READY")
    if wait_ready:
        item.extend((wait_ready, env.get("CORRIDORKEY_WAIT_INPUT_ABORT")))
    payload = (json.dumps(item) + "\n").encode()
    try:
        _process.stdin.write(payload)
        _process.stdin.flush()
    except OSError:
        unload()
        if not reused:
            raise
        reused = False
        _process = _launch(python, checkout, env, directory)
        _key = key
        try:
            _process.stdin.write(payload)
            _process.stdin.flush()
        except OSError:
            unload()
            raise
    _busy = True
    _release_after_job = False
    return _process, reused


def finish(process, success):
    global _busy
    if process is not _process or process is None:
        return
    _busy = False
    if not success or _release_after_job:
        unload()
    else:
        bpy.app.timers.register(expire, first_interval=300, persistent=True)
