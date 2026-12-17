# SPDX-License-Identifier: GPL-3.0-or-later
"""Run in a disposable, background Blender process. See tests/README.md."""

import importlib
from pathlib import Path
import sys
import warnings
from tempfile import TemporaryDirectory

import bpy

if not bpy.app.background or bpy.data.filepath:
    raise RuntimeError("Run in background mode with factory settings and no project open.")

sys.dont_write_bytecode = True
tests = Path(__file__).resolve().parent
sys.path[:0] = [str(tests), str(tests.parent)]

from cache import check_cache
from compositor import check_effects, check_strip, check_render
from nodes import check_defaults, check_ranges, check_copy, check_inputs, check_estimate, check_cancel
from pytorch_runtime import check_model_session, check_targets, check_windows_install, check_windows_update

checks = [check_defaults, check_ranges, check_copy, check_inputs, check_estimate, check_cancel, check_effects, check_strip, check_cache]
if "--" in sys.argv and "--render" in sys.argv[sys.argv.index("--") + 1:]:
    checks.append(check_render)

# Fail on new uses of deprecated Blender APIs in extension code.
warnings.filterwarnings("error", category=DeprecationWarning, module=r"(mlx|pytorch)\.extension(\.|$)")
editions = ("pytorch",) if sys.platform == "win32" else ("mlx", "pytorch")
for edition in editions:
    addon = importlib.import_module(edition + ".extension")
    extra = [check_model_session, check_targets, check_windows_install, check_windows_update] if edition == "pytorch" else []
    for check in checks + extra:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        addon.register()
        try:
            with TemporaryDirectory() as directory:
                check(addon, Path(directory))
            print("PASS", edition, check.__name__, flush=True)
        finally:
            addon.unregister()
