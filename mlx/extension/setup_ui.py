# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender preferences and monitor for the standalone setup process."""

import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import uuid

import bpy

from .mlx_backend import PROFILE_ITEMS
from .setup_runtime import MODEL_FILES, MODEL_GROUPS, MODEL_LABELS, bytes_on_disk, model_ready

ADDON_ID = __package__
MODEL_LICENSE = "https://huggingface.co/cdelta/CorridorKey-v2-MLX-fp16/blob/main/LICENSE"
active_setup = None
failed_log = None


def setup_available():
    return platform.machine() == "arm64" and int(platform.mac_ver()[0].split(".")[0] or 0) >= 26


def runtime_root(create=False):
    path = bpy.utils.extension_path_user(ADDON_ID, path="runtime-1", create=create)
    if not path:
        raise OSError("Could not locate CorridorKey's extension storage.")
    return Path(path)


def managed_paths():
    try:
        root = runtime_root()
    except OSError:
        return None
    if (root / "ready").is_file():
        executable = root / "venv/bin/corridorkey-mlx"
        models = root / "models"
        if os.access(executable, os.X_OK) and all(
            (models / name).is_file() for name in MODEL_FILES
        ):
            return executable, models
    return None


def selected_model_root(prefs):
    if prefs.executable and prefs.model_root:
        return Path(bpy.path.abspath(prefs.model_root)).expanduser().resolve()
    if not (prefs.executable or prefs.model_root) and (paths := managed_paths()):
        return paths[1]
    return None


def analysis_paths(prefs):
    if prefs.executable or prefs.model_root:
        if not prefs.executable or not prefs.model_root:
            raise ValueError("Set both paths in Advanced preferences or clear both to use automatic setup.")
        executable = Path(bpy.path.abspath(prefs.executable)).expanduser().resolve()
        return executable, selected_model_root(prefs)
    paths = managed_paths()
    if paths is None:
        raise ValueError("Click Set Up CorridorKey in the extension preferences first.")
    return paths


class CorridorKeySetup(bpy.types.Operator):
    bl_idname = "preferences.corridorkey_setup"
    bl_label = "Set Up CorridorKey"
    bl_description = "Install the local runtime and download FP16 models"
    model_group: bpy.props.EnumProperty(
        items=(("SETUP", "Runtime Setup", ""), *((key, label, "") for key, label in MODEL_LABELS.items())),
        default="SETUP",
        options={"HIDDEN", "SKIP_SAVE"},
    )
    include_large_model: bpy.props.BoolProperty(
        name="Also download the 1536 × 1024 model",
        description="Install the larger FP16 profile alongside the 720p model",
        options={"SKIP_SAVE"},
    )

    def invoke(self, context, event):
        if self.model_group == "SETUP" and not setup_available():
            self.report({"ERROR"}, "Automatic setup requires Apple Silicon and macOS 26 or later.")
            return {"CANCELLED"}
        if not bpy.app.online_access:
            self.report({"ERROR"}, "Enable Allow Online Access in Blender's System preferences first.")
            return {"CANCELLED"}
        title = self.bl_label if self.model_group == "SETUP" else f"Download {MODEL_LABELS[self.model_group]}"
        return context.window_manager.invoke_props_dialog(
            self, width=340, title=title, confirm_text="Download and Install",
        )

    def draw(self, context):
        column = self.layout.column(align=True)
        if self.model_group == "SETUP":
            column.label(text="Includes the local runtime and 720p Single Frame model.")
            column.prop(self, "include_large_model")
            size = "4.1 GB" if self.include_large_model else "2.8 GB"
            column.label(text=f"Download size: about {size}")
        else:
            size = sum(meta["size"] for meta in MODEL_GROUPS[self.model_group].values()) / 1e9
            column.label(text=f"Download size: up to {size:.2f} GB")
            if self.model_group == "1024":
                column.label(text="Reuses matching weights from the 720p model.")
        self.layout.separator()
        row = self.layout.row()
        row.alignment = "LEFT"
        row.operator("wm.url_open", text="Model License", icon="URL").url = MODEL_LICENSE

    def execute(self, context):
        global active_setup
        runtime_setup = self.model_group == "SETUP"
        if active_setup is not None or not bpy.app.online_access or (runtime_setup and not setup_available()):
            return {"CANCELLED"}
        try:
            root = runtime_root(create=True)
            prefs = context.preferences.addons[ADDON_ID].preferences
            self.model_root = root / "models" if runtime_setup else selected_model_root(prefs)
            if self.model_root is None:
                raise OSError("Set up the runtime or configure both Advanced paths first.")
            command = [sys.executable, "-I", str(Path(__file__).with_name("setup_runtime.py")), str(root)]
            if not runtime_setup:
                command.extend((str(self.model_root), "--model-group", self.model_group))
            elif self.include_large_model:
                command.append("--include-large-model")
            self.log = root / f"setup-{uuid.uuid4().hex[:12]}.log"
            with self.log.open("wb") as log:
                self.process = subprocess.Popen(
                    command,
                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                )
        except OSError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        self.steps = 4 if self.include_large_model else 3
        self.step = "1"
        self.message = f"1/{self.steps} · Starting setup…" if runtime_setup else "Preparing model download…"
        self.progress = None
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
        failed_log = None
        if self.cancelled:
            self.report({"INFO"}, "Setup cancelled. Run it again to resume model downloads.")
            return {"CANCELLED"}
        if self.model_group == "SETUP":
            ready = managed_paths() is not None
            message = "CorridorKey MLX is ready."
            if self.include_large_model:
                ready = ready and model_ready(self.model_root, "1024")
        else:
            ready = model_ready(self.model_root, self.model_group)
            message = f"{MODEL_LABELS[self.model_group]} is ready."
        if result != 0 or not ready:
            failed_log = self.log
            self.report({"ERROR"}, f"CorridorKey setup failed. See {self.log}")
            return {"CANCELLED"}
        self.report({"INFO"}, message)
        return {"FINISHED"}

    def read_progress(self):
        try:
            with self.log.open("rb") as log:
                log.seek(max(0, log.seek(0, os.SEEK_END) - 32768))
                for line in reversed(log.read().splitlines()):
                    if line.startswith(b"SETUP "):
                        self.step, _, label = line[6:].decode(errors="replace").partition(" ")
                        prefix = f"{self.step}/{self.steps} · " if self.model_group == "SETUP" else ""
                        self.message = prefix + label
                        break
            self.progress = None
            if self.step in {"2", "4"}:
                group = self.model_group
                if group == "SETUP":
                    group = "1024" if self.step == "4" else "720"
                files = MODEL_GROUPS[group]
                total = sum(metadata["size"] for metadata in files.values())
                received = sum(
                    min(bytes_on_disk(self.model_root / name), metadata["size"])
                    for name, metadata in files.items()
                )
                self.progress = min(received / total, 1.0)
                self.message = f"{MODEL_LABELS[group]} · {received / 1e9:.2f} / {total / 1e9:.2f} GB"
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
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def cancel(self, context):
        self.stop()
        self.finish()

    def finish(self):
        global active_setup
        self.window_manager.event_timer_remove(self.timer)
        active_setup = None
        self.redraw()


class CorridorKeySetupCancel(bpy.types.Operator):
    bl_idname = "preferences.corridorkey_setup_cancel"
    bl_label = "Cancel Setup"

    def execute(self, context):
        if active_setup is None:
            return {"CANCELLED"}
        active_setup.stop()
        return {"FINISHED"}


def draw_model_cell(row, models, group, enabled=True):
    cell = row.row()
    if model_ready(models, group):
        cell.label(text="Installed", icon="CHECKMARK")
    elif models is None:
        cell.label(text="Setup required")
    elif not enabled:
        cell.label(text="Install Single Frame first")
    else:
        cell.enabled = active_setup is None
        partial = any(
            (models / name).with_name(Path(name).name + ".part").is_file()
            for name in MODEL_GROUPS[group]
        )
        text = "Resume" if partial else "Download"
        if group.endswith("-four") and not partial:
            size = sum(meta["size"] for meta in MODEL_GROUPS[group].values()) / 1e9
            text += f" · {size:.2f} GB"
        cell.operator(CorridorKeySetup.bl_idname, text=text, icon="IMPORT").model_group = group


def draw_setup(layout, prefs):
    if failed_log and active_setup is None:
        layout.operator("wm.path_open", text="Open Failed Setup Log", icon="TEXT").filepath = str(failed_log)
    models = selected_model_root(prefs)
    table = layout.box()
    table.label(text="Models · Mixed FP16")
    if active_setup is not None:
        if active_setup.progress is None:
            table.label(text=active_setup.message)
        else:
            table.progress(factor=active_setup.progress, type="BAR", text=active_setup.message)
        table.operator(CorridorKeySetupCancel.bl_idname)
    elif models is None and not (prefs.executable or prefs.model_root):
        table.operator(CorridorKeySetup.bl_idname, text="Set Up Runtime & 720p Model")
    elif models is None:
        table.label(text="Set both custom paths under Advanced.", icon="INFO")
    elif prefs.executable and prefs.model_root:
        table.label(text="Using the custom model folder from Advanced.")

    folder = models
    if active_setup is not None:
        folder = active_setup.model_root
    elif folder is None:
        if prefs.model_root:
            folder = Path(bpy.path.abspath(prefs.model_root)).expanduser()
        elif not prefs.executable:
            try:
                folder = runtime_root() / "models"
            except OSError:
                pass
    if folder is not None and folder.is_dir():
        table.operator("wm.path_open", text="Open Model Folder", icon="FILE_FOLDER").filepath = str(folder)

    headings = table.split(factor=0.28, align=True)
    headings.label(text="Resolution")
    modes = headings.split(factor=0.5, align=True)
    modes.label(text="Single Frame")
    modes.label(text="Four Frames")
    for profile, resolution, _description in PROFILE_ITEMS:
        row = table.split(factor=0.28, align=True)
        row.label(text=resolution)
        modes = row.split(factor=0.5, align=True)
        draw_model_cell(modes, models, profile)
        draw_model_cell(modes, models, f"{profile}-four", enabled=model_ready(models, profile))


CLASSES = (CorridorKeySetup, CorridorKeySetupCancel)
