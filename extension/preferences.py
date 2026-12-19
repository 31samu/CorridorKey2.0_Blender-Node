# SPDX-License-Identifier: GPL-3.0-or-later
"""Add-on preferences and runtime management actions."""

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import AddonPreferences, Operator

from . import jobs, model_session, runtime_target, setup_ui, torch_backend
from .node_tree import (
    ALL_FRAMES, DEFAULT_DESPILL, DEFAULT_HINT_CONFIDENCE, DESPILL_SCREEN, DESPILL_STRENGTH,
    FIRST_FRAME, HINT_CONFIDENCE, HINT_FRAMES, SCREEN_DIRECTIONS, TIME_AWARENESS_ITEMS, WINDOW_SIZE,
)
from .runtime_target import BACKEND_NAME

ADDON_ID = __package__


class CorridorKeyUnloadModel(Operator):
    bl_idname = "preferences.corridorkey_pytorch_unload_model"
    bl_label = "Unload Model"
    bl_description = "Free memory now. The next analysis will reload the model"

    def execute(self, context):
        model_session.unload()
        return {"FINISHED"}


def update_model_retention(self, context):
    if not self.keep_model_loaded:
        model_session.unload()


class CorridorKeyPreferences(AddonPreferences):
    bl_idname = ADDON_ID

    runtime_python: StringProperty(name=f"{BACKEND_NAME} Python", subtype="FILE_PATH")
    runtime_checkout: StringProperty(name="CorridorKey 2.0 folder", subtype="DIR_PATH")
    runtime_ffmpeg: StringProperty(name="FFmpeg executable", subtype="FILE_PATH", description="Optional when FFmpeg is on PATH")
    keep_model_loaded: BoolProperty(
        name="Keep Model Loaded",
        description="Speed up repeat analyses with the current managed backend. Uses several GB of RAM "
                    "until unloaded or idle for five minutes",
        default=False, update=update_model_retention,
    )
    mps_optimized: BoolProperty(
        name="Optimize MPS Inference",
        description="Load weights directly, run Stage 1 and Stage 2 in FP16 with Metal kernels, "
                    "and use fast Stage 2 reconstruction on the current managed backend",
        default=True,
    )
    native_attention: BoolProperty(
        name="Use Native MPSGraph Attention",
        description="Use the optional async native attention library when available. "
                    "Speeds up MPS inference and lowers peak memory; built automatically during setup "
                    "and updates when Apple's Command Line Tools are installed",
        default=False,
    )
    show_time_estimate: BoolProperty(
        name="Show Time Estimate", default=False,
        description="Estimate analysis time before starting from successful runs saved locally",
    )
    show_storage_estimate: BoolProperty(
        name="Show Storage Estimate", default=False,
        description="Show estimated uncompressed input, hint and output storage on Analyze",
    )
    cache_root: StringProperty(name="Cache folder", subtype="DIR_PATH")
    discard_inputs: BoolProperty(
        name="Delete Temporary Copies After Analysis",
        description=(
            "After a successful run, delete temporary frames and hints created by CorridorKey. "
            "Keep original videos, images and keyed results. Saved about 54% of frame storage with compressed EXR in a 720p test. "
            "Savings vary with footage and settings"
        ),
        default=True,
    )
    delete_cache_on_clear: BoolProperty(
        name="Delete Cache Files on Clear Bake",
        description=(
            "Clear Bake permanently removes 100% of this bake's remaining cache if unused in this project. "
            "Original footage stays intact. Undo cannot restore files and other projects may need them"
        ),
        default=False,
    )
    delete_cache_on_node_delete: BoolProperty(
        name="Delete Cache Files on Node Deletion",
        description=(
            "Deleting a baked node permanently removes 100% of its remaining cache if unused in this project. "
            "Original footage stays intact. Undo cannot restore files and other projects may need them"
        ),
        default=False,
    )
    show_node_defaults: BoolProperty(name="Node Defaults", default=False)
    default_custom_range: BoolProperty(
        name="Custom Range", default=False,
        description="Start new nodes with an editable range from the scene or active strip",
    )
    default_expand_outputs: BoolProperty(name="Expand Additional Outputs", default=False)
    default_expand_hint: BoolProperty(name="Expand Alpha Hint Settings", default=False)
    show_advanced: BoolProperty(name="Advanced", default=False)
    show_custom_paths: BoolProperty(name="Custom Paths", default=False)
    cache_format: EnumProperty(
        name="Cache Format",
        description="Output format for new bakes. Analysis always uses scene-linear EXR inputs",
        items=(
            ("ZIP", "Compressed EXR", "Lossless ZIP compression preserves HDR colors and reduces disk use"),
            ("NONE", "Uncompressed EXR", "Preserve HDR colors and skip compression for faster reads on fast disks"),
            ("PNG", "PNG (16-bit)", "Linear PNG clips negative values and highlights above 1"),
            ("PNG10", "Compact PNG (10-bit RGB, 16-bit Alpha)",
             "Reduce RGB to 1,024 levels in a 16-bit linear PNG while preserving full alpha precision"),
        ),
        default="ZIP",
    )
    exr_dtype: EnumProperty(
        name="EXR Precision",
        description="Precision of the RGBA sequence in new EXR bakes",
        items=(
            ("half", "16-bit Float", "Use half-float EXRs for smaller bake caches"),
            ("float", "32-bit Float", "Use full-float EXRs to retain more precision"),
        ),
        default="half",
    )
    default_temporal: EnumProperty(
        name="Time Awareness", items=TIME_AWARENESS_ITEMS, default="1",
    )
    default_window_size: IntProperty(**WINDOW_SIZE)
    default_larger_batches: BoolProperty(
        name="Larger Batches",
        description="Use larger internal batches for manual frame windows on new nodes",
        default=runtime_target.is_mps(),
    )
    default_screen: EnumProperty(
        name=DESPILL_SCREEN, items=[(name, name, f"Remove {name.lower()} spill") for name in SCREEN_DIRECTIONS],
        default="Green",
    )
    default_despill_strength: FloatProperty(
        name=DESPILL_STRENGTH, subtype="FACTOR", default=DEFAULT_DESPILL, min=0.0, max=1.0,
    )
    default_hint_confidence: FloatProperty(
        name=HINT_CONFIDENCE, subtype="FACTOR", default=DEFAULT_HINT_CONFIDENCE, min=0.0, max=1.0,
    )
    default_hint_frames: EnumProperty(
        name=HINT_FRAMES,
        items=(
            ("FIRST", FIRST_FRAME, "Sample the hint at Start Frame"),
            ("ALL", ALL_FRAMES, "Sample the hint at every analyzed frame"),
        ),
        default="FIRST",
    )

    def draw(self, context):
        layout = self.layout
        busy = bool(jobs.JOBS)
        paths = setup_ui.managed_paths() if runtime_target.TARGET else None
        setup_ui.draw_setup(layout, self, paths=paths, busy=busy)
        row = layout.row(align=True)
        row.alignment = "LEFT"
        row.prop(self, "show_node_defaults", emboss=False,
                 icon="TRIA_DOWN" if self.show_node_defaults else "TRIA_RIGHT")
        if self.show_node_defaults:
            defaults = layout.box()
            defaults.prop(self, "default_temporal")
            if self.default_temporal == "CUSTOM":
                defaults.prop(self, "default_window_size")
            if runtime_target.is_mps():
                batches = defaults.row()
                batches.enabled = self.default_temporal != "AUTO"
                batches.prop(self, "default_larger_batches")
            defaults.prop(self, "default_screen")
            defaults.prop(self, "default_custom_range")
            sliders = defaults.row()
            sliders.prop(self, "default_despill_strength", slider=True)
            sliders.prop(self, "default_hint_confidence", slider=True)
            defaults.prop(self, "default_hint_frames")
            panels = defaults.row()
            panels.prop(self, "default_expand_outputs")
            panels.prop(self, "default_expand_hint")
        estimates = layout.row()
        estimates.prop(self, "show_time_estimate")
        estimates.prop(self, "show_storage_estimate")
        layout.prop(self, "cache_format")
        if self.cache_format in torch_backend.PNG_FORMATS:
            layout.label(text="PNG clips colors outside the 0–1 range.", icon="ERROR")
            if self.cache_format == "PNG10":
                layout.label(text="10-bit RGB can show banding in dark gradients.", icon="INFO")
        row = layout.row(align=True)
        toggle = row.row()
        toggle.enabled = bool(paths and setup_ui.uses_fork(self, paths[1]))
        toggle.prop(self, "keep_model_loaded")
        if model_session.loaded():
            row.operator(CorridorKeyUnloadModel.bl_idname)
        layout.operator(CorridorKeyOpenStorage.bl_idname, icon="FILE_FOLDER")
        layout.prop(self, "discard_inputs")
        layout.prop(self, "delete_cache_on_clear")
        layout.prop(self, "delete_cache_on_node_delete")

        row = layout.row(align=True)
        row.alignment = "LEFT"
        row.prop(self, "show_advanced", emboss=False, icon="TRIA_DOWN" if self.show_advanced else "TRIA_RIGHT")
        if self.show_advanced:
            if runtime_target.is_mps():
                if paths and setup_ui.uses_fork(self, paths[1]):
                    layout.prop(self, "mps_optimized")
                setup_ui.draw_native_attention(layout, self, paths=paths, busy=busy)
            if self.cache_format not in torch_backend.PNG_FORMATS:
                layout.prop(self, "exr_dtype")
            custom_paths = layout.box()
            row = custom_paths.row(align=True)
            row.alignment = "LEFT"
            row.prop(self, "show_custom_paths", emboss=False, icon="TRIA_DOWN" if self.show_custom_paths else "TRIA_RIGHT")
            if self.show_custom_paths:
                custom_paths.prop(self, "runtime_python")
                custom_paths.prop(self, "runtime_checkout")
                custom_paths.prop(self, "runtime_ffmpeg")
                custom_paths.prop(self, "cache_root")
        layout.operator(CorridorKeyResetSettings.bl_idname, icon="LOOP_BACK")


class CorridorKeyResetSettings(Operator):
    bl_idname = "preferences.corridorkey_pytorch_reset_settings"
    bl_label = "Reset Settings"
    bl_description = "Restore all PyTorch preferences, including custom paths. Keep existing nodes, models and bakes"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Reset CorridorKey PyTorch settings?",
            message="This resets custom paths too. Models, nodes and baked files are kept.",
            confirm_text="Reset Settings",
        )

    def execute(self, context):
        prefs = context.preferences.addons[ADDON_ID].preferences
        for name in CorridorKeyPreferences.__annotations__:
            prefs.property_unset(name)
        model_session.unload()
        setup_ui.clear_managed_paths_cache()
        return {"FINISHED"}



class CorridorKeyOpenStorage(Operator):
    bl_idname = "preferences.corridorkey_open_storage"
    bl_label = "Open Extension Storage"

    def execute(self, context):
        try:
            folder = setup_ui.runtime_root().parent
            folder.mkdir(parents=True, exist_ok=True)
            return bpy.ops.wm.path_open(filepath=str(folder))
        except (OSError, RuntimeError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}


CLASSES = (CorridorKeyOpenStorage, CorridorKeyPreferences, CorridorKeyResetSettings, CorridorKeyUnloadModel)
