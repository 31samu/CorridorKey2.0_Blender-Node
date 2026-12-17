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
            config.get("fast_reconstruction"), config["time_awareness"], config["larger_batches"])


def loaded():
    return not _busy and _process is not None and _process.poll() is None


def will_reuse(config):
    return "session" in config and loaded() and _key == _session_key(config)


def matches(native_attention, mps_optimized, fast_reconstruction, time_awareness, larger_batches):
    return loaded() and _key is not None and _key[2:] == (
        native_attention, mps_optimized, fast_reconstruction, time_awareness, larger_batches
    )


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


def submit(config, command, env, directory):
    global _process, _key, _busy, _release_after_job
    python, checkout = config["session"]
    key = _session_key(config)
    if not loaded() or _key != key:
        unload()
        _process = subprocess.Popen(
            [python, "-I", "-B", "-X", "utf8", "-u", str(Path(__file__).with_name("model_worker.py")), checkout],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
            cwd=checkout, env=env, **process_control.launch_options(),
        )
        _key = key
    if bpy.app.timers.is_registered(expire):
        bpy.app.timers.unregister(expire)
    request = json.dumps([str(directory), command, config["context"] == "strip"])
    try:
        _process.stdin.write((request + "\n").encode())
        _process.stdin.flush()
    except OSError:
        unload()
        raise
    _busy = True
    _release_after_job = False
    return _process


def finish(process, success):
    global _busy
    if process is not _process or process is None:
        return
    _busy = False
    if not success or _release_after_job:
        unload()
    else:
        bpy.app.timers.register(expire, first_interval=300, persistent=True)
