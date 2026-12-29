# SPDX-License-Identifier: GPL-3.0-or-later
"""Run in a disposable, background Blender process. See tests/README.md."""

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

from cache import check_cache, check_prores
from compositor import check_custom_hint, check_effects, check_upstream_groups, check_strip, check_render, check_hint_render, check_strip_render
from nodes import check_defaults, check_hint_upgrade, check_overlap, check_ranges, check_copy, check_snapshot_bake, check_estimate, check_analysis_status, check_cancel, check_release_after_job, check_register_rollback, check_hidden_group, check_overlap_startup
from pytorch_runtime import (
    check_macos_native_attention, check_model_session, check_runtime_lock, check_targets,
    check_window_feedback, check_setup_progress, check_repository_switch, check_update_notes, check_windows_install, check_windows_update,
)

checks = [check_defaults, check_hint_upgrade, check_overlap, check_ranges, check_copy, check_snapshot_bake, check_estimate, check_analysis_status, check_cancel, check_release_after_job, check_register_rollback, check_hidden_group, check_overlap_startup, check_custom_hint, check_effects, check_upstream_groups, check_strip, check_cache]
if "--" in sys.argv and "--render" in sys.argv[sys.argv.index("--") + 1:]:
    checks.extend([check_render, check_hint_render, check_strip_render])
if "--" in sys.argv and "--prores" in sys.argv[sys.argv.index("--") + 1:]:
    checks.append(check_prores)

# Fail on new uses of deprecated Blender APIs in extension code.
warnings.filterwarnings("error", category=DeprecationWarning, module=r"extension(\.|$)")
import addon_api as addon
extra = [
    check_model_session, check_runtime_lock, check_targets,
    check_window_feedback, check_setup_progress, check_repository_switch, check_update_notes, check_windows_install, check_windows_update, check_macos_native_attention,
]
for check in checks + extra:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    try:
        with TemporaryDirectory() as directory:
            check(addon, Path(directory))
        print("PASS", "pytorch", check.__name__, flush=True)
    finally:
        addon.unregister()
