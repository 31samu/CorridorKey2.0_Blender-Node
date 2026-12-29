# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender preferences and progress for the platform's PyTorch installer."""

import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

import bpy

from . import analysis, model_session, process_control, runtime_target, setup_macos, setup_runtime as installer
from .runtime_target import BACKEND_NAME, UNSUPPORTED

ADDON_ID = __package__
MODEL_LICENSE = "https://huggingface.co/nikopueringer/CorridorKey2.0/blob/main/LICENSE"
# Combined size of the five pinned files in installer.MODEL_FILES.
MODEL_BYTES = 5_075_900_628
MODEL_LABELS = {
    b"[corridorkey]": "CorridorKey", b"[c-radio]": "C-RADIO",
    b"[moge]": "MoGe", b"[rvm]": "RVM",
}
FILE_WAIT_SECONDS = 10
active_setup = None
failed_log = None
_paths_cache = None


def model_bytes(root):
    # Hugging Face writes partial files under each local directory's hidden cache.
    models = root / "models"
    paths = [models / name for name in installer.MODEL_FILES]
    files = set(paths)
    for folder in {path.parent for path in paths}:
        files.update((folder / ".cache/huggingface/download").glob("*.incomplete"))
        files.update(folder.glob("*.part"))
    total = 0
    for path in files:
        try:
            total += path.stat().st_size
        except FileNotFoundError:
            pass  # A download can finish between listing and stat.
    return total


def model_status(timing, last_write):
    now = time.monotonic()
    if timing.current >= MODEL_BYTES:
        return "Finishing model downloads…"
    # Xet can buffer large chunks before the partial file grows.
    if now - last_write >= FILE_WAIT_SECONDS:
        return f"Waiting for next file update · {analysis.duration(now - last_write)}"
    elapsed = now - timing.since
    if elapsed >= 3 and timing.current > timing.first:
        rate = (timing.current - timing.first) / elapsed / 1_000_000
        return f"Average {rate:.1f} MB/s saved"
    return "Measuring download speed…"


def runtime_root(create=False):
    target = runtime_target.TARGET
    if target is None:
        raise OSError(UNSUPPORTED)
    if target.system == "win32" and (local := os.environ.get("LOCALAPPDATA")):
        path = Path(local) / "CorridorKeyBlender" / target.folder
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path
    folder = target.folder
    # Virtual environments can contain absolute paths. Reuse an existing install in place.
    repository, _, package = ADDON_ID.rpartition(".")
    path = bpy.utils.extension_path_user(ADDON_ID, path=folder)
    if path and not Path(path).exists():
        # Install from Disk uses user_default. Keep the original environment in
        # place when switching to a remote repository, including pre-0.6.7 installs.
        legacy = "corridorkey_mps_compositor"
        candidates = [f"{repository}.{legacy}"]
        if repository != "bl_ext.user_default":
            candidates.extend((f"bl_ext.user_default.{package}", f"bl_ext.user_default.{legacy}"))
        for candidate in candidates:
            previous = bpy.utils.extension_path_user(candidate, path=folder)
            if previous and installer.installed_paths(Path(previous), target):
                return Path(previous)
    if create:
        path = bpy.utils.extension_path_user(ADDON_ID, path=folder, create=True)
    if not path:
        raise OSError("Could not locate CorridorKey's extension storage.")
    return Path(path)


def clear_managed_paths_cache():
    global _paths_cache
    _paths_cache = None


def managed_paths():
    try:
        return installer.installed_paths(runtime_root(), runtime_target.TARGET)
    except OSError:
        return None


def cached_managed_paths(max_age=2.0):
    global _paths_cache
    now = time.monotonic()
    if _paths_cache is None or now - _paths_cache[0] >= max_age:
        _paths_cache = (now, managed_paths())
    return _paths_cache[1]


def analysis_running():
    addon = sys.modules.get(ADDON_ID)
    return bool(addon and addon.JOBS)


def update_available(paths):
    return paths is not None and paths[1] != installer.backend_path(paths[1].parent)


def uses_fork(prefs, checkout):
    return (not prefs.runtime_checkout and not prefs.runtime_python
            and checkout == installer.backend_path(checkout.parent))


def analysis_paths(prefs):
    if runtime_target.TARGET is None:
        raise ValueError(UNSUPPORTED)
    if prefs.runtime_python or prefs.runtime_checkout:
        if not prefs.runtime_python or not prefs.runtime_checkout:
            raise ValueError(f"Set both {BACKEND_NAME} paths under Custom Paths or clear both to use automatic setup.")
        python = Path(bpy.path.abspath(prefs.runtime_python)).expanduser().absolute()
        checkout = Path(bpy.path.abspath(prefs.runtime_checkout)).expanduser().resolve()
        ffmpeg = "ffmpeg"
    else:
        paths = managed_paths()
        if paths is None:
            raise ValueError("Click Set Up CorridorKey in the extension preferences first.")
        if update_available(paths):
            raise ValueError(f"Click Update {BACKEND_NAME} Backend in the extension preferences before analyzing.")
        python, checkout, ffmpeg = paths
    if prefs.runtime_ffmpeg:
        ffmpeg = Path(bpy.path.abspath(prefs.runtime_ffmpeg)).expanduser()
    return python, checkout, ffmpeg


class CorridorKeySetup(bpy.types.Operator):
    bl_idname = "preferences.corridorkey_pytorch_setup"
    bl_label = "Set Up CorridorKey"
    bl_description = f"Install the PyTorch {BACKEND_NAME} runtime, FFmpeg, and original CorridorKey models"

    build_native: bpy.props.BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        if properties.build_native:
            return "Compile and test the optional MPSGraph attention library using Apple's Command Line Tools"
        if update_available(managed_paths()):
            return f"Download and verify the {BACKEND_NAME} backend update. Reuse installed models, Python and PyTorch"
        return cls.bl_description

    def invoke(self, context, event):
        if analysis_running():
            self.report({"WARNING"}, "Wait for analysis to finish before changing the runtime.")
            return {"CANCELLED"}
        if self.build_native:
            return self.execute(context)
        if not bpy.app.online_access:
            self.report({"ERROR"}, "Enable Allow Online Access in Blender's System preferences first.")
            return {"CANCELLED"}
        if update_available(managed_paths()):
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Download and Install")

    def draw(self, context):
        self.layout.label(text="Downloads Python, PyTorch, FFmpeg, and the model files.")
        size = 9 if BACKEND_NAME == "CUDA" else 6
        self.layout.label(text=f"About {size} GB to download once for all resolutions.")
        if BACKEND_NAME == "CUDA":
            self.layout.label(text="Allow 20 GB free. Requires an RTX 30-series or newer GPU.")
        self.layout.operator("wm.url_open", text="Model License", icon="URL").url = MODEL_LICENSE

    def execute(self, context):
        global active_setup
        if active_setup is not None or (not self.build_native and not bpy.app.online_access):
            return {"CANCELLED"}
        if analysis_running():
            self.report({"WARNING"}, "Wait for analysis to finish before changing the runtime.")
            return {"CANCELLED"}
        if runtime_target.TARGET is None:
            self.report({"ERROR"}, UNSUPPORTED)
            return {"CANCELLED"}
        if self.build_native and not runtime_target.is_mps():
            self.report({"ERROR"}, "Native attention setup requires Apple Silicon.")
            return {"CANCELLED"}
        model_session.unload()
        try:
            root = runtime_root(create=True)
            label = "native-attention" if self.build_native else "setup"
            self.log = root / f"{label}-{uuid.uuid4().hex[:12]}.log"
            command = [sys.executable, "-I", "-X", "utf8", installer.__file__, str(root)]
            if self.build_native:
                command.append("--native-attention")
            with self.log.open("wb") as log:
                self.process = subprocess.Popen(
                    command,
                    stdout=log, stderr=subprocess.STDOUT, **process_control.launch_options(),
                )
        except OSError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        previous = None if self.build_native else managed_paths()
        self.had_native = bool(previous and setup_macos.native_attention_installed(previous[1]))
        self.steps = 2 if self.build_native else 4
        self.message = f"1/{self.steps} · Starting setup…"
        self.timing = analysis.Timing()
        self.offset = 0
        self.transfer = None
        self.downloading = None
        self.cancelled = False
        self.window_manager = context.window_manager
        self.area = context.area
        self.timer = self.window_manager.event_timer_add(0.5, window=context.window)
        self.window_manager.modal_handler_add(self)
        active_setup = self
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        global failed_log
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        result = self.process.poll()
        if result is None:
            self.read_progress()
            return {"PASS_THROUGH"}
        self.finish()
        clear_managed_paths_cache()
        failed_log = None
        if self.cancelled:
            return {"CANCELLED"}
        if result != 0 or managed_paths() is None:
            label = "Native attention build" if self.build_native else "CorridorKey setup"
            failed_log = self.log
            self.report({"ERROR"}, f"{label} failed. See {self.log}")
            return {"CANCELLED"}
        prefs = context.preferences.addons[ADDON_ID].preferences
        paths = managed_paths()
        if self.build_native:
            prefs.native_attention = True
            self.report({"INFO"}, "Native MPSGraph attention is ready.")
        elif (runtime_target.is_mps() and not self.had_native
              and paths is not None and setup_macos.native_attention_installed(paths[1])):
            prefs.native_attention = True
            self.report({"INFO"}, f"CorridorKey {BACKEND_NAME} and native attention are ready.")
        else:
            self.report({"INFO"}, f"CorridorKey {BACKEND_NAME} is ready.")
        return {"FINISHED"}

    def read_progress(self):
        try:
            with self.log.open("rb") as log:
                log.seek(self.offset)
                for line in log:
                    if not line.endswith(b"\n"):
                        break
                    self.offset += len(line)
                    if line.startswith(b"SETUP "):
                        step, _, label = line[6:].decode(errors="replace").strip().partition(" ")
                        self.message = f"{step}/{self.steps} · {label}"
                        self.downloading = step if label.startswith("Downloading") else None
                        self.transfer = None
                    elif self.downloading == "3" and (model := MODEL_LABELS.get(line.partition(b" ")[0])):
                        self.message = f"3/{self.steps} · Downloading {model}"
                    elif match := re.fullmatch(rb"Progress (\d+) of (\d+)", line.strip()):
                        current, total = map(int, match.groups())
                        self.transfer = ("Package", current, total) if current < total else None
            if self.downloading == "1":
                root = self.log.parent
                partials = [*root.glob("*.part"), *root.glob("dl-*/download.part")]
                self.transfer = ("Download", partials[0].stat().st_size, 0) if partials else None
            elif self.downloading == "3":
                self.transfer = ("Models", model_bytes(self.log.parent), MODEL_BYTES)
            if self.transfer:
                name, current, total = self.transfer
                if name == "Models" and (self.timing.stage != (name, total) or current != self.timing.current):
                    self.last_write = time.monotonic()
                self.timing.observe((name, total), current, total)
                if name == "Models" and time.monotonic() - self.last_write >= FILE_WAIT_SECONDS:
                    self.timing.remaining = None
            else:
                self.timing.observe(None, 0, 0)
        except OSError:
            pass
        self.redraw()

    def redraw(self):
        try:
            if self.area is not None:
                self.area.tag_redraw()
        except ReferenceError:
            pass

    def stop(self):
        self.cancelled = True
        process_control.stop(self.process)

    def cancel(self, context):
        self.stop()
        self.finish()

    def finish(self):
        global active_setup
        self.window_manager.event_timer_remove(self.timer)
        active_setup = None
        self.redraw()


class CorridorKeySetupCancel(bpy.types.Operator):
    bl_idname = "preferences.corridorkey_pytorch_setup_cancel"
    bl_label = "Cancel Setup"

    def execute(self, context):
        if active_setup is None:
            return {"CANCELLED"}
        active_setup.stop()
        return {"FINISHED"}


def draw_setup(layout, prefs, paths, *, busy=False):
    if failed_log and active_setup is None:
        layout.operator("wm.path_open", text="Open Failed Setup Log", icon="TEXT").filepath = str(failed_log)
    if active_setup is not None:
        layout.label(text=active_setup.message)
        if active_setup.transfer:
            name, current, total = active_setup.transfer
            approx = "~" if name == "Models" else ""
            size = analysis.size_label(current) if current else "0 MB"
            if name == "Models":
                layout.label(text=model_status(active_setup.timing, active_setup.last_write))
            if total:
                layout.progress(factor=min(1.0, current / total), type="BAR",
                                text=f"{name} · {size} / {approx}{analysis.size_label(total)}")
            else:
                layout.label(text=f"{size} downloaded")
        layout.label(text=active_setup.timing.label())
        layout.operator(CorridorKeySetupCancel.bl_idname)
    elif paths is not None:
        layout.label(text=f"{BACKEND_NAME} runtime and models installed", icon="CHECKMARK")
        if update_available(paths):
            layout.label(text="Backend update available", icon="INFO")
            row = layout.row()
            update = row.row()
            update.enabled = not busy
            update.operator(CorridorKeySetup.bl_idname, text=f"Update {BACKEND_NAME} Backend", icon="IMPORT")
            row.operator("wm.url_open", text="View Changes", icon="URL").url = (
                "https://github.com/31samu/CorridorKey2.0/commits/mps-optimized/"
            )
        if prefs.runtime_python or prefs.runtime_checkout or prefs.runtime_ffmpeg:
            layout.label(text="Custom paths override automatic setup.")
    elif not (prefs.runtime_python and prefs.runtime_checkout):
        row = layout.row()
        row.enabled = not busy
        row.operator(CorridorKeySetup.bl_idname)
    links = layout.row()
    links.operator("wm.url_open", text="Model License", icon="URL").url = MODEL_LICENSE
    try:
        root = runtime_root()
        if root.is_dir():
            links.operator("wm.path_open", text="Open Runtime Folder", icon="FILE_FOLDER").filepath = str(root)
    except OSError:
        pass


def draw_native_attention(layout, prefs, paths, *, busy=False):
    row = layout.row(align=True)
    row.prop(prefs, "native_attention")
    if paths is None or prefs.runtime_python or prefs.runtime_checkout:
        return
    installed = setup_macos.native_attention_installed(paths[1])
    button = row.row()
    button.enabled = active_setup is None and not busy
    text = "Rebuild Native Attention" if installed else "Build Native Attention"
    button.operator(CorridorKeySetup.bl_idname, text=text).build_native = True
    if not installed:
        layout.label(text="Faster MPS and lower peak memory. Needs macOS 15+ and Command Line Tools.")


CLASSES = (CorridorKeySetup, CorridorKeySetupCancel)
