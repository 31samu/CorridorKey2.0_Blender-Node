# SPDX-License-Identifier: GPL-3.0-or-later

from functools import cache
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import AddonPreferences, CompositorNodeCustomGroup, Operator

from . import analysis, model_session, process_control, runtime_target, setup_ui, torch_backend
from .sequences import KEYED_FRAMES, RAW_FOREGROUND, SEQUENCE_NODES
from .runtime_target import BACKEND_NAME

ADDON_ID = __package__
NODE_ID = "CompositorNodeCorridorKeyPyTorch"
LEGACY_NODE_ID = "CompositorNodeCorridorKeyMPS"
NODE_IDS = {NODE_ID, LEGACY_NODE_ID}
NODE_LABEL = f"CorridorKey2.0 ({BACKEND_NAME})"
JOBS = {}
PENDING_DELETIONS = set()
RUNNING_STATUS = "Waiting for analysis result."
ANALYSIS_BUSY_MESSAGE = "Wait for analysis to finish."
MORE_OUTPUTS = ("Matte", RAW_FOREGROUND, "Edges")
ALPHA_HINT = "Alpha Hint"
HINT_CONFIDENCE = "Alpha Hint Confidence"
HINT_FRAMES = "Hint Frames"
DESPILL_STRENGTH = "Despill Strength"
DESPILL_SCREEN = "Screen"
SCREEN_DIRECTIONS = {"Green": (-0.5, 1.0, -0.5), "Blue": (-0.5, -0.5, 1.0)}
DESPILL_DESCRIPTION = "Remove screen color from the keyed image. Adjust after analysis without rebaking"
FIRST_FRAME = "First Frame"
ALL_FRAMES = "All Frames"
ANALYSIS_SETTINGS = "Analysis Settings"
HINT_DESCRIPTION = "Rough alpha for Start Frame or every analyzed frame. A white overlay previews the hint."
DEFAULT_HINT_CONFIDENCE = 0.8
DEFAULT_DESPILL = 0.75
TIME_AWARENESS_ITEMS = (
    ("AUTO", "Automatic", "Use the largest frame window estimated to fit available GPU memory at this resolution"),
    ("1", "Single Frame", "Use one frame per Stage 1 window"),
    ("4", "Four Frames", "Use four-frame Stage 1 windows with a two-frame stride"),
    ("CUSTOM", "Custom", "Set the number of frames processed together in Stage 1"),
)
WINDOW_SIZE = dict(
    name="Window Size", default=4, min=1, max=80,
    description="Frames per Stage 1 window. Larger windows use more memory",
)
GARBAGE_MASK = "Garbage Mask"
PREVIEW_NODE = "Mask Preview"
BAKE_PROGRESS = re.compile(rb"^Bake (\d+)/(\d+)\r?$", re.MULTILINE)


def node_key(node):
    tree = node.node_tree
    return tree.session_uid if tree is not None else None


def find_node(key):
    if key is None:
        return None
    for tree in bpy.data.node_groups:
        if tree.bl_idname != "CompositorNodeTree":
            continue
        for node in tree.nodes:
            if node.bl_idname in NODE_IDS and node.node_tree and node.node_tree.session_uid == key:
                return node
    return None


def find_scene(session_uid):
    return next((scene for scene in bpy.data.scenes if scene.session_uid == session_uid), None)


def redraw_area(area):
    try:
        if area is not None:
            area.tag_redraw()
            return
    except ReferenceError:
        pass
    window_manager = getattr(bpy.context, "window_manager", None)
    if window_manager is None:
        return
    for window in window_manager.windows:
        for other in window.screen.areas:
            if other.type == "NODE_EDITOR":
                other.tag_redraw()


@cache
def timing_history():
    try:
        path = setup_ui.runtime_root().parent / "timing.json"
    except OSError:
        path = None
    return analysis.TimingHistory(path)


def cache_root(prefs):
    if prefs.cache_root:
        return Path(bpy.path.abspath(prefs.cache_root)).expanduser().resolve()
    if bpy.data.filepath:
        return Path(bpy.data.filepath).parent / "corridorkey-cache"
    return setup_ui.runtime_root().parent / "analysis-cache"


def publish_sequences(node, sequences, start_frame, frame_count):
    located = [(sequence, *sequence.locate(frame_count)) for sequence in sequences]
    images = {}
    try:
        for sequence, first_frame, offset in located:
            image = bpy.data.images.load(str(first_frame), check_existing=False)
            images[sequence.node_name] = image, offset
            image.source = "SEQUENCE"
            image.filepath = str(first_frame)
            image.alpha_mode = sequence.alpha_mode
            if sequence.color_space is not None:
                image.colorspace_settings.name = sequence.color_space
    except Exception:
        for image, _ in images.values():
            bpy.data.images.remove(image)
        raise

    tree = node.node_tree
    for name, (image, offset) in images.items():
        source = tree.nodes[name]
        previous = source.image
        source.image = image
        source.frame_duration = frame_count
        source.frame_start = start_frame
        source.frame_offset = offset
        source.use_auto_refresh = True
        if previous and previous.users == 0:
            bpy.data.images.remove(previous)
    update_image_output(tree)
    if node.custom_range:
        add_range_playback(tree, start_frame, start_frame + frame_count - 1)


def set_start_frame(node, _context):
    if node.node_tree:
        for name in SEQUENCE_NODES:
            if source := node.node_tree.nodes.get(name):
                source.frame_start = node.start_frame


def has_bake(node):
    return node.node_tree.nodes[KEYED_FRAMES].image is not None


def cache_missing(node, frame):
    # Check only the first and displayed frames, never scan a whole clip on redraw.
    for name in SEQUENCE_NODES:
        source = node.node_tree.nodes[name]
        image = source.image
        if not image or not image.filepath:
            return True
        path = Path(bpy.path.abspath(image.filepath, library=image.library))
        if not path.is_file():
            return True
        offset = min(max(frame - source.frame_start, 0), source.frame_duration - 1)
        if offset and (number := re.search(r"[0-9]+$", path.stem)):
            digits = str(int(number[0]) + offset).zfill(len(number[0]))
            if not path.with_name(path.stem[:number.start()] + digits + path.suffix).is_file():
                return True
    return False


def image_path(image):
    return Path(bpy.path.abspath(image.filepath, library=image.library)).resolve()


def bake_cache_directory(tree):
    keyed_path = image_path(tree.nodes[KEYED_FRAMES].image)
    result = keyed_path.parent.parent
    job = result.parent
    if result.name != "result" or not re.fullmatch(r"[0-9a-f]{32}", job.name):
        return None

    # The recorded path can be from before the project and cache were moved.
    config = json.loads((job / "bake.json").read_text())
    if not isinstance(config, dict):
        return None
    destination = config.get("destination")
    if not isinstance(destination, str) or Path(destination).parts[-2:] != (job.name, "baked-input"):
        return None

    expected = {
        (sequence.node_name, sequence.folder, sequence.extension)
        for sequence in torch_backend.output_sequences(result, config.get("cache_format"))
    }
    for name in SEQUENCE_NODES:
        image = tree.nodes[name].image
        if image:
            path = image_path(image)
            if (name, path.parent, path.suffix) not in expected:
                return None
    return job


def detach_sequences(tree):
    for name in SEQUENCE_NODES:
        source = tree.nodes[name]
        image = source.image
        source.image = None
        if image and image.users == 0:
            bpy.data.images.remove(image)


def delete_unused_cache(directory, report):
    try:
        # Sequencer strips and movie clips can reference frames without an Image user.
        paths = bpy.data.file_path_map(key_types={"IMAGE", "SCENE", "MOVIECLIP"})
        if any(
            owner.users and path and Path(bpy.path.abspath(path, library=owner.library)).resolve().is_relative_to(directory)
            for owner, files in paths.items() for path in files
        ):
            report({"WARNING"}, "Cache files were kept because this project still uses them.")
        elif not analysis.contains_only_cache_files(directory):
            report({"WARNING"}, "Cache kept because the folder contains unrecognized files.")
        else:
            shutil.rmtree(directory)
    except OSError as error:
        report({"WARNING"}, f"Could not delete the bake cache: {error}")


def cleanup_deleted_nodes():
    # free() runs before Blender removes the node's reference to its group.
    # Resolve IDs again after the edit, including any intervening undo or paste.
    if JOBS:
        return 0.5
    groups = {tree for tree in bpy.data.node_groups if tree.session_uid in PENDING_DELETIONS}
    PENDING_DELETIONS.clear()
    if not groups:
        return
    directories = set()
    for tree, users in bpy.data.user_map(subset=groups).items():
        if users or tree.use_fake_user or tree.asset_data or not tree.is_editable:
            continue
        try:
            directory = bake_cache_directory(tree)
            if directory is None:
                continue
            detach_sequences(tree)
            directories.add(directory)
        except (OSError, ValueError, KeyError, AttributeError, RuntimeError) as error:
            print(f"CorridorKey kept the cache for {tree.name}: {error}")
    for directory in directories:
        delete_unused_cache(directory, lambda level, message: print(f"CorridorKey: {message}"))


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
        description="Load weights directly and run Stage 1 and Stage 2 in FP16 with Metal kernels "
                    "on the updated backend (BF16 on older managed checkouts). Includes fast Stage 2 "
                    "reconstruction on the updated backend",
        default=True,
    )
    fast_reconstruction: BoolProperty(
        name="Fast Stage 2 Reconstruction",
        description="Included automatically with Optimize MPS Inference on the updated backend. "
                    "On earlier managed backends, reduces Analyze time by ~16% on an M1 Pro with "
                    "Larger Batches; small color and matte differences are possible",
        default=False,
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
        description="Estimate analysis time from successful runs saved locally and show stage time remaining",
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
        default=False,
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
        name="Time Awareness", items=TIME_AWARENESS_ITEMS, default="AUTO",
    )
    default_window_size: IntProperty(**WINDOW_SIZE)
    default_larger_batches: BoolProperty(
        name="Larger Batches",
        description="Use larger internal batches for manual frame windows on new nodes",
        default=False,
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
        paths = setup_ui.managed_paths() if runtime_target.TARGET else None
        setup_ui.draw_setup(layout, self, paths=paths)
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
        toggle.enabled = bool(paths and setup_ui.uses_fork(self, paths[1]) and setup_ui.supports_model_reuse(paths[1]))
        toggle.prop(self, "keep_model_loaded")
        if model_session.loaded():
            row.operator(CorridorKeyUnloadModel.bl_idname)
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
                    if setup_ui.supports_model_reuse(paths[1]) and not setup_ui.supports_fp16(paths[1]):
                        row = layout.row()
                        row.enabled = self.mps_optimized
                        row.prop(self, "fast_reconstruction")
                setup_ui.draw_native_attention(layout, self, paths=paths)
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
        return {"FINISHED"}


def seed_custom_range(node, context):
    if node.custom_range and not node.is_property_set("start_frame"):
        node.start_frame, node.bake_end = source_range(node, context.scene)


class CorridorKeyNodeBase:
    bl_label = NODE_LABEL

    temporal: EnumProperty(
        name="Time Awareness", default="AUTO",
        description="How many neighboring frames the first stage processes together",
        items=TIME_AWARENESS_ITEMS,
    )
    window_size: IntProperty(**WINDOW_SIZE)
    larger_batches: BoolProperty(
        name="Larger Batches",
        description="Use larger internal batches for manual frame windows. This can speed up analysis and uses more memory",
        default=False,
    )
    start_frame: IntProperty(name="Start Frame", default=1, update=set_start_frame)
    bake_end: IntProperty(name="End Frame", default=1)
    # Preserve the stored range of older nodes. New nodes use the add-on preference.
    custom_range: BoolProperty(
        name="Custom Range", default=True, update=seed_custom_range,
        description="Analyze only the specified frames and pass through the source outside the range",
    )
    status: StringProperty()
    last_job: StringProperty(options={"HIDDEN"}, subtype="DIR_PATH")

    def init(self, _context):
        tree = bpy.data.node_groups.new("CorridorKey2.0", "CompositorNodeTree")
        tree.color_tag = "MATTE"
        image_input = tree.interface.new_socket(name="Image", in_out="INPUT", socket_type="NodeSocketColor")
        image_input.hide_value = True
        tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        tree.interface.new_socket(name="Matte", in_out="OUTPUT", socket_type="NodeSocketFloat")
        image_node = tree.nodes.new("CompositorNodeImage")
        image_node.name = KEYED_FRAMES
        output = tree.nodes.new("NodeGroupOutput")
        output.location.x = 240
        add_processing_sockets(tree)
        addon = bpy.context.preferences.addons.get(ADDON_ID)
        prefs = addon.preferences if addon else None
        organize_sockets(tree, prefs)
        add_live_despill(tree)
        add_mask_preview(tree)
        update_image_output(tree)
        self.node_tree = tree
        hint_frames = FIRST_FRAME
        if prefs:
            self.temporal = prefs.default_temporal
            self.window_size = prefs.default_window_size
            self.larger_batches = runtime_target.is_mps() and prefs.default_larger_batches
            self.inputs[DESPILL_SCREEN].default_value = prefs.default_screen
            self.inputs[DESPILL_STRENGTH].default_value = prefs.default_despill_strength
            self.inputs[HINT_CONFIDENCE].default_value = prefs.default_hint_confidence
            hint_frames = ALL_FRAMES if prefs.default_hint_frames == "ALL" else FIRST_FRAME
        self.inputs[HINT_FRAMES].default_value = hint_frames
        self.inputs[DESPILL_SCREEN].hide = True
        self.inputs[DESPILL_STRENGTH].hide = True
        self.outputs[ANALYSIS_SETTINGS].hide = True
        self.custom_range = prefs.default_custom_range if prefs else False
        self.width = 245

    def copy(self, source_node):
        self.node_tree = source_node.node_tree.copy()
        if node_key(source_node) in JOBS:
            sync_analysis_controls(self.node_tree)
            self.status = ""
            self.last_job = ""

    def free(self):
        addon = bpy.context.preferences.addons.get(ADDON_ID)
        if not addon or not addon.preferences.delete_cache_on_node_delete:
            return
        tree = self.node_tree
        if not tree or self.id_data.is_evaluated or not self.id_data.is_editable:
            return
        source = tree.nodes.get(KEYED_FRAMES)
        if source and source.image:
            PENDING_DELETIONS.add(tree.session_uid)
            if not bpy.app.timers.is_registered(cleanup_deleted_nodes):
                bpy.app.timers.register(cleanup_deleted_nodes)

    def draw_buttons(self, context, layout):
        job = JOBS.get(node_key(self))
        baked = has_bake(self)
        fields = layout.column()
        fields.enabled = job is None and not baked
        linked = image_is_linked(self)
        temporal = fields.split(factor=0.55, align=True)
        temporal.label(text="Time Awareness")
        temporal.prop(self, "temporal", text="")
        if self.temporal == "CUSTOM":
            fields.prop(self, "window_size")
        if runtime_target.is_mps() and self.temporal != "AUTO":
            fields.prop(self, "larger_batches")
        frame_row = fields.split(factor=0.48)
        frame_row.prop(self, "custom_range")
        if baked:
            source = self.node_tree.nodes[KEYED_FRAMES]
            first = source.frame_start
            last = first + source.frame_duration - 1
        elif job:
            first = job.start_frame
            last = first + job.frame_count - 1
        else:
            first, last = analysis_range(self, context.scene)
        if self.custom_range and not baked and job is None:
            row = frame_row.row(align=True)
            row.prop(self, "start_frame", text="")
            row.prop(self, "bake_end", text="")
        else:
            frame_row.label(text=f"{first} – {last}")
        if job:
            layout.operator("node.corridorkey_pytorch_cancel", text="Cancel").node_name = self.name
            if job.progress is None:
                layout.label(text=job.message)
            else:
                layout.progress(factor=job.progress, type="BAR", text=job.message)
            layout.label(text=job.timing.label(job.show_time_estimate))
        elif baked:
            missing = cache_missing(self, context.scene.frame_current)
            if missing:
                layout.label(text="Bake files missing", icon="ERROR")
                layout.label(text="Restore files or clear bake")
            row = layout.row(align=True)
            row.operator("node.corridorkey_pytorch_clear_bake", text="Clear Bake").node_name = self.name
            image = self.node_tree.nodes[KEYED_FRAMES].image
            path = Path(bpy.path.abspath(image.filepath, library=image.library))
            if not missing or path.parent.parent.parent.is_dir():
                draw_cache_folder(row, path.parent.parent.parent)
        else:
            busy = bool(JOBS) and linked
            label = ANALYSIS_BUSY_MESSAGE if busy else "Analyze"
            if linked and not busy and last >= first:
                prefs = context.preferences.addons[ADDON_ID].preferences
                if prefs.show_time_estimate or prefs.show_storage_estimate:
                    count = last - first + 1
                    options = {}
                    if prefs.show_time_estimate and not (prefs.runtime_checkout or prefs.runtime_python):
                        paths = setup_ui.managed_paths()
                        if paths:
                            options = inference_options(self, prefs, paths[0], paths[1])
                    size, key = analysis_cost(self, context.scene, prefs, count, options,
                                              warm=model_session.will_reuse(options))
                    estimates = []
                    if prefs.show_time_estimate:
                        if estimate := timing_history().estimate(key, count):
                            estimates.append(f"~{estimate}")
                    if prefs.show_storage_estimate:
                        estimates.append(f"~{analysis.size_label(size)}")
                    if estimates:
                        label += "  " + " · ".join(estimates)
            row = layout.row()
            row.enabled = linked and not busy
            row.operator(
                "node.corridorkey_pytorch_analyze",
                text=label,
            ).node_name = self.name
            if self.status and not busy:
                layout.label(text=self.status)
            if self.last_job and not busy:
                draw_cache_folder(layout, Path(bpy.path.abspath(self.last_job)))

        despill = layout.column()
        # Both values feed the live compositor graph, even after baking.
        screen = despill.split(factor=0.55, align=True)
        screen.label(text=DESPILL_SCREEN)
        screen.prop(self.inputs[DESPILL_SCREEN], "default_value", text="")
        despill.prop(self.inputs[DESPILL_STRENGTH], "default_value", text=DESPILL_STRENGTH, slider=True)


class CorridorKeyNode(CorridorKeyNodeBase, CompositorNodeCustomGroup):
    bl_idname = NODE_ID


# Keep saved nodes, links and bakes intact without rebuilding their node trees.
class CorridorKeyLegacyNode(CorridorKeyNodeBase, CompositorNodeCustomGroup):
    bl_idname = LEGACY_NODE_ID


def draw_cache_folder(layout, directory):
    if re.fullmatch(r"[0-9a-f]{32}", directory.name):
        layout.operator("wm.path_open", text="Cache Folder", icon="FILE_FOLDER").filepath = str(directory)


def add_processing_sockets(tree):
    for name, description in (
        (ALPHA_HINT, HINT_DESCRIPTION),
        (GARBAGE_MASK, "White keeps the foreground. The preview darkens excluded areas before analysis."),
    ):
        socket = tree.interface.new_socket(
            name=name, in_out="INPUT", socket_type="NodeSocketFloat", description=description,
        )
        socket.hide_value = True
        socket.default_value = 1 if name == GARBAGE_MASK else 0
    for name, socket_type in (
        ("Raw Foreground", "NodeSocketColor"),
        ("Edges", "NodeSocketFloat"),
    ):
        tree.interface.new_socket(name=name, in_out="OUTPUT", socket_type=socket_type)

    nodes, links = tree.nodes, tree.links
    keyed = nodes[KEYED_FRAMES]
    output = next(node for node in nodes if node.type == "GROUP_OUTPUT" and node.is_active_output)
    group_input = nodes.new("NodeGroupInput")
    group_input.location.x = -240

    keep = nodes.new("ShaderNodeMath")
    keep.operation = "MULTIPLY"
    keep.use_clamp = True
    keep.inputs[0].default_value = 1
    links.new(group_input.outputs[GARBAGE_MASK], keep.inputs[1])

    masked_image = nodes.new("CompositorNodeSetAlpha")
    masked_image.name = "Masked Image"
    links.new(keyed.outputs["Image"], masked_image.inputs["Image"])
    links.new(keep.outputs[0], masked_image.inputs["Alpha"])

    matte = nodes.new("ShaderNodeMath")
    matte.operation = "MULTIPLY"
    links.new(keyed.outputs["Alpha"], matte.inputs[0])
    links.new(keep.outputs[0], matte.inputs[1])
    links.new(matte.outputs[0], output.inputs["Matte"])

    edges = nodes.new("ShaderNodeMath")
    edges.operation = "SUBTRACT"
    for index, size in enumerate((1, -1)):
        boundary = nodes.new("CompositorNodeDilateErode")
        boundary.inputs["Size"].default_value = size
        links.new(matte.outputs[0], boundary.inputs["Mask"])
        links.new(boundary.outputs["Mask"], edges.inputs[index])
    links.new(edges.outputs[0], output.inputs["Edges"])

    foreground = nodes.new("CompositorNodeImage")
    foreground.name = RAW_FOREGROUND
    links.new(foreground.outputs["Image"], output.inputs[RAW_FOREGROUND])


def organize_sockets(tree, prefs):
    interface = tree.interface
    add_analysis_controls(tree)
    items = interface.items_tree
    for label, names, expanded in (
        ("Additional Outputs", (*MORE_OUTPUTS, ANALYSIS_SETTINGS), prefs and prefs.default_expand_outputs),
        ("Alpha Hint Settings", (ALPHA_HINT, HINT_CONFIDENCE, HINT_FRAMES), prefs and prefs.default_expand_hint),
    ):
        panel = interface.new_panel(label, default_closed=not expanded)
        for position, name in enumerate(names):
            interface.move_to_parent(items[name], panel, position)


def add_analysis_controls(tree):
    interface = tree.interface
    for name, default, description in (
        (HINT_CONFIDENCE, DEFAULT_HINT_CONFIDENCE, "How strongly the model follows Alpha Hint during analysis"),
        (HINT_FRAMES, None, "Sample the hint at Start Frame or at every analyzed frame"),
        (DESPILL_STRENGTH, DEFAULT_DESPILL, DESPILL_DESCRIPTION),
    ):
        socket = interface.new_socket(
            name=name, in_out="INPUT",
            socket_type="NodeSocketMenu" if default is None else "NodeSocketFloat",
            description=description,
        )
        if default is not None:
            socket.subtype = "FACTOR"
            socket.min_value = 0.0
            socket.max_value = 1.0
            socket.default_value = default

    # Connect the bake options to a private output so Blender keeps their
    # native controls active without routing their values into the image.
    interface.new_socket(name=ANALYSIS_SETTINGS, in_out="OUTPUT", socket_type="NodeSocketVector")
    nodes, links = tree.nodes, tree.links
    group_input = next(n for n in nodes if n.type == "GROUP_INPUT")
    group_output = next(n for n in nodes if n.type == "GROUP_OUTPUT" and n.is_active_output)
    menu = nodes.new("GeometryNodeMenuSwitch")
    menu.data_type = "FLOAT"
    for item, label in zip(menu.enum_items, (FIRST_FRAME, ALL_FRAMES), strict=True):
        item.name = label
    menu.inputs[FIRST_FRAME].default_value = 0.0
    menu.inputs[ALL_FRAMES].default_value = 1.0
    links.new(group_input.outputs[HINT_FRAMES], menu.inputs["Menu"])
    menu.inputs["Menu"].default_value = FIRST_FRAME
    interface.items_tree[HINT_FRAMES].default_value = FIRST_FRAME
    settings = nodes.new("ShaderNodeCombineXYZ")
    settings.label = ANALYSIS_SETTINGS
    links.new(group_input.outputs[HINT_CONFIDENCE], settings.inputs["X"])
    links.new(menu.outputs[0], settings.inputs["Y"])
    links.new(settings.outputs[0], group_output.inputs[ANALYSIS_SETTINGS])


def add_live_despill(tree):
    """Reconstruct the cutout from raw scene-linear RGB and cached alpha."""
    nodes, links, interface = tree.nodes, tree.links, tree.interface
    strength = interface.items_tree[DESPILL_STRENGTH]
    strength.description = DESPILL_DESCRIPTION
    screen = interface.new_socket(
        name=DESPILL_SCREEN, in_out="INPUT", socket_type="NodeSocketMenu",
        description="Choose the screen color to remove from the foreground without changing the matte",
    )
    interface.move_to_parent(screen, strength.parent, strength.position)
    inputs = next(node for node in nodes if node.type == "GROUP_INPUT").outputs
    menu = nodes.new("GeometryNodeMenuSwitch")
    menu.data_type = "VECTOR"
    for item, name in zip(menu.enum_items, SCREEN_DIRECTIONS, strict=True):
        item.name = name
        menu.inputs[name].default_value = SCREEN_DIRECTIONS[name]
    links.new(inputs[DESPILL_SCREEN], menu.inputs["Menu"])
    menu.inputs["Menu"].default_value = screen.default_value = "Green"

    def vector(operation, left, right):
        node = nodes.new("ShaderNodeVectorMath")
        node.operation = operation
        links.new(left, node.inputs[0])
        links.new(right, node.inputs["Scale"] if operation == "SCALE" else node.inputs[1])
        return node.outputs["Value" if operation == "DOT_PRODUCT" else "Vector"]

    # Dot RGB with (-.5, 1, -.5) to measure excess green over the other
    # channels' mean. Subtract along that same axis to redistribute the spill.
    raw = nodes[RAW_FOREGROUND].outputs["Image"]
    axis = menu.outputs[0]
    clamp = nodes.new("ShaderNodeClamp")
    links.new(inputs[DESPILL_STRENGTH], clamp.inputs["Value"])
    scaled = vector("SCALE", axis, clamp.outputs[0])
    excess = nodes.new("ShaderNodeMath")
    excess.operation = "MAXIMUM"
    links.new(vector("DOT_PRODUCT", raw, scaled), excess.inputs[0])
    excess.inputs[1].default_value = 0.0
    clean = vector("SUBTRACT", raw, vector("SCALE", axis, excess.outputs[0]))
    cutout = nodes.new("CompositorNodeSetAlpha")
    links.new(clean, cutout.inputs["Image"])
    links.new(nodes[KEYED_FRAMES].outputs["Alpha"], cutout.inputs["Alpha"])
    links.new(cutout.outputs["Image"], nodes["Masked Image"].inputs["Image"])

    # Before a bake, the preview bypasses the cutout. Keep both controls editable.
    settings = next(node for node in nodes if node.label == ANALYSIS_SETTINGS)
    links.new(scaled, settings.inputs["Z"])


def add_preview_mix(tree, label):
    mix = tree.nodes.new("ShaderNodeMix")
    mix.label = label
    mix.data_type = "RGBA"
    inputs = {socket.identifier: socket for socket in mix.inputs}
    result = next(socket for socket in mix.outputs if socket.identifier == "Result_Color")
    return inputs["Factor_Float"], inputs["A_Color"], inputs["B_Color"], result


def add_mask_preview(tree):
    group_input = next(node for node in tree.nodes if node.type == "GROUP_INPUT")
    image = group_input.outputs["Image"]
    links = tree.links

    strength = tree.nodes.new("ShaderNodeMath")
    strength.label = "Alpha Hint Preview Strength"
    strength.operation = "MULTIPLY"
    strength.inputs[1].default_value = 0.65
    links.new(group_input.outputs[ALPHA_HINT], strength.inputs[0])
    hint_factor, hint_source, hint_color, hinted = add_preview_mix(tree, "Preview Alpha Hint")
    links.new(strength.outputs[0], hint_factor)
    links.new(image, hint_source)
    hint_color.default_value = (1, 1, 1, 1)

    darkened = tree.nodes.new("CompositorNodeExposure")
    darkened.label = "Darken Excluded Areas"
    darkened.inputs["Exposure"].default_value = -4
    links.new(image, darkened.inputs["Image"])
    keep_factor, excluded, kept, preview_image = add_preview_mix(tree, "Preview Garbage Mask")
    links.new(group_input.outputs[GARBAGE_MASK], keep_factor)
    links.new(darkened.outputs["Image"], excluded)
    links.new(hinted, kept)

    original = tree.nodes.new("CompositorNodeSeparateColor")
    links.new(image, original.inputs["Image"])
    preview = tree.nodes.new("CompositorNodeSetAlpha")
    preview.name = PREVIEW_NODE
    preview.inputs["Type"].default_value = "Replace Alpha"
    links.new(preview_image, preview.inputs["Image"])
    links.new(original.outputs["Alpha"], preview.inputs["Alpha"])


def add_range_playback(tree, first, last):
    """Use compositor time so scrubbing and background rendering need no Python callback."""
    def add(node_type):
        node = tree.nodes.new(node_type)
        node["corridorkey_range"] = True
        return node

    links = tree.links
    group_input = next((n for n in tree.nodes if n.type == "GROUP_INPUT"), None)
    output = next((n for n in tree.nodes if n.type == "GROUP_OUTPUT" and n.is_active_output), None)
    if not group_input or not output or not group_input.outputs.get("Image"):
        return
    if not all(output.inputs.get(name) and output.inputs[name].is_linked for name in ("Image", *MORE_OUTPUTS)):
        return
    source = group_input.outputs["Image"]
    frame = add("CompositorNodeSceneTime").outputs["Frame"]
    inside = add("FunctionNodeBooleanMath")
    inside.operation = "AND"
    for index, (operation, limit) in enumerate((("GREATER_EQUAL", first), ("LESS_EQUAL", last))):
        compare = add("FunctionNodeCompare")
        compare.operation = operation
        links.new(frame, compare.inputs["A"])
        compare.inputs["B"].default_value = limit
        links.new(compare.outputs[0], inside.inputs[index])

    original = add("CompositorNodeSeparateColor")
    links.new(source, original.inputs["Image"])
    for name in ("Image", *MORE_OUTPUTS):
        target = output.inputs[name]
        keyed = target.links[0].from_socket
        switch = add("GeometryNodeSwitch")
        switch.input_type = "FLOAT" if name in {"Matte", "Edges"} else "RGBA"
        links.new(inside.outputs[0], switch.inputs["Switch"])
        links.new(keyed, switch.inputs["True"])
        if name == "Edges":
            switch.inputs["False"].default_value = 0.0
        else:
            links.new(original.outputs["Alpha"] if name == "Matte" else source, switch.inputs["False"])
        links.new(switch.outputs[0], target)


def remove_range_playback(tree):
    for node in list(tree.nodes):
        if not node.get("corridorkey_range"):
            continue
        if node.bl_idname == "GeometryNodeSwitch":
            for link in list(node.outputs[0].links):
                tree.links.new(node.inputs["True"].links[0].from_socket, link.to_socket)
        tree.nodes.remove(node)


def update_image_output(tree):
    keyed = tree.nodes[KEYED_FRAMES]
    output = next(node for node in tree.nodes if node.type == "GROUP_OUTPUT" and node.is_active_output)
    image_input = output.inputs["Image"]
    source = tree.nodes["Masked Image" if keyed.image else PREVIEW_NODE].outputs["Image"]
    if not any(link.from_socket == source for link in image_input.links):
        tree.links.new(source, image_input)
    sync_analysis_controls(tree)


def sync_analysis_controls(tree, *, running=False):
    output = next(node for node in tree.nodes if node.type == "GROUP_OUTPUT" and node.is_active_output)
    target = output.inputs.get(ANALYSIS_SETTINGS)
    if target is None:
        return
    # Blender dims unused group inputs. The private settings link controls
    # editability while preserving the values and the dropdown's menu definition.
    if running or tree.nodes[KEYED_FRAMES].image is not None:
        if target.is_linked:
            tree.links.remove(target.links[0])
        return
    settings = next(
        (node for node in tree.nodes if node.bl_idname == "ShaderNodeCombineXYZ" and node.label == ANALYSIS_SETTINGS),
        None,
    )
    if settings is None:
        return
    if not target.is_linked:
        tree.links.new(settings.outputs[0], target)


def image_input_link(node, socket_name="Image"):
    socket = node.inputs.get(socket_name)
    if socket is not None:
        return next(
            (link for link in socket.links if not link.is_muted and link.is_valid),
            None,
        )
    return None


def image_is_linked(node):
    return image_input_link(node) is not None


def analysis_setting(node, name):
    if image_input_link(node, socket_name=name):
        raise ValueError(f"Disconnect the {name} input and set it on the node.")
    return node.inputs[name].default_value


def strip_compositor(scene, tree):
    editor = scene.sequence_editor
    strip = editor.active_strip if editor else None
    if strip:
        for modifier in strip.modifiers:
            if modifier.type == "COMPOSITOR" and modifier.node_group == tree:
                return strip, modifier
    return None, None


def source_range(node, scene):
    link = image_input_link(node)
    strip, _ = strip_compositor(scene, node.id_data)
    if strip:
        first, last = strip.left_handle, strip.right_handle - 1
    elif not link:
        return scene.frame_start, scene.frame_end
    else:
        source = link.from_node
        visited = set()
        while source.type == "REROUTE" and source not in visited:
            visited.add(source)
            link = next((link for link in source.inputs[0].links if link.is_valid and not link.is_muted), None)
            if link is None:
                break
            source = link.from_node
        if source.bl_idname == "CompositorNodeImage" and source.image:
            first = source.frame_start
            if source.image.source in {"MOVIE", "SEQUENCE"}:
                duration = source.frame_duration
            else:
                duration = 1
            last = first + max(duration, 1) - 1
        else:
            first, last = scene.frame_start, scene.frame_end
    return first, last


def analysis_range(node, scene):
    if node.custom_range:
        return node.start_frame, node.bake_end
    return source_range(node, scene)


def scene_size(scene):
    render = scene.render
    percent = render.resolution_percentage
    return max(4, render.resolution_x * percent // 100), max(4, render.resolution_y * percent // 100)


def time_awareness(node):
    return str(node.window_size) if node.temporal == "CUSTOM" else node.temporal


def analysis_cost(node, scene, prefs, count, options, *, warm=False):
    strip, _ = strip_compositor(scene, node.id_data)
    native = (0, 0)
    if strip:
        elements = getattr(strip, "elements", ())
        if elements and elements[0].orig_width and elements[0].orig_height:
            native = elements[0].orig_width, elements[0].orig_height
        else:
            native = scene.render.resolution_x, scene.render.resolution_y
    hints = 0
    if image_input_link(node, socket_name=ALPHA_HINT) and node.inputs[HINT_CONFIDENCE].default_value > 0:
        hints = count if node.inputs[HINT_FRAMES].default_value == ALL_FRAMES else 1
    width, height = native if strip else scene_size(scene)
    precision = "half" if prefs.cache_format in torch_backend.PNG_FORMATS else prefs.exr_dtype
    size = analysis.cache_estimate(count, width, height, hints, exr_dtype=precision)
    key = (width, height, bool(strip), time_awareness(node), node.larger_batches, prefs.cache_format,
           options.get("backend", ""), options.get("mps_optimized", False),
           options.get("fast_reconstruction", False), prefs.native_attention)
    if warm:
        key = (*key, "warm")
    return size, key


def analysis_inputs(node, scene, config):
    """Snapshot analysis inputs, excluding live mask and despill controls."""
    settings = (time_awareness(node), node.larger_batches)
    values = tuple(node.inputs[key].default_value for key in (HINT_CONFIDENCE, HINT_FRAMES))
    links = []
    visited = set()
    pending = [node.inputs["Image"], node.inputs[ALPHA_HINT]]
    while pending:
        socket = pending.pop()
        for link in socket.links:
            if link.is_muted or not link.is_valid:
                continue
            source = link.from_node
            links.append((socket.node.name, socket.identifier, link.from_node.name, link.from_socket.identifier))
            if source in visited or source == node:
                continue
            visited.add(source)
            links.append(source.mute)
            if source.bl_idname == "CompositorNodeImage":
                image = source.image
                links.append((image.session_uid, image.filepath) if image else None)
                links.append((source.frame_start, source.frame_duration, source.frame_offset, source.use_cyclic))
            elif source.bl_idname == "CompositorNodeMovieClip":
                clip = source.clip
                links.append((clip.session_uid, clip.filepath) if clip else None)
            pending.extend(source.inputs)
    if config["context"] == "strip":
        strip = scene.sequence_editor.strips.get(config["strip"]) if scene.sequence_editor else None
        if strip:
            links.append((strip.name, getattr(strip, "filepath", ""), strip.content_start,
                          strip.left_handle, strip.right_handle))
            if strip.type == "IMAGE":
                links.append((strip.directory, tuple(item.filename for item in strip.elements)))
        else:
            links.append(None)
    # Changing the active strip in the UI alone does not change this job.
    if node.custom_range or config["context"] != "strip":
        links.append(analysis_range(node, scene))
    return settings, values, links


def custom_group_types(tree):
    """The factory-startup worker needs the type IDs to evaluate saved group trees."""
    pending = [tree]
    seen = set()
    types = set()
    while pending:
        group = pending.pop()
        if group in seen:
            continue
        seen.add(group)
        for item in group.nodes:
            if item.type in {"GROUP", "CUSTOM GROUP"} and item.node_tree:
                if item.type == "CUSTOM GROUP":
                    types.add(item.bl_idname)
                pending.append(item.node_tree)
    return sorted(types)


def bake_config(context, node, destination, bake_size):
    scene = context.scene
    editor = context.space_data
    tree = node.id_data
    if editor.node_tree != tree:
        raise ValueError("Place CorridorKey at the top level of the scene compositor or strip modifier.")
    link = image_input_link(node)
    if link is None:
        raise ValueError("Connect the Image input before analyzing.")
    first, last = analysis_range(node, scene)
    if last < first:
        raise ValueError("End Frame must be at or after Start Frame.")
    config = {
        "custom_groups": custom_group_types(tree),
        "scene": scene.name, "node": node.name, "first": first,
        "last": last,
        "destination": str(destination / "baked-input"),
        "source_node": link.from_node.name,
        "source_socket": link.from_socket.identifier,
        "despill_strength": 0.0 if node.inputs.get(DESPILL_SCREEN) else analysis_setting(node, DESPILL_STRENGTH),
    }
    hint = image_input_link(node, socket_name=ALPHA_HINT)
    confidence = analysis_setting(node, HINT_CONFIDENCE) if hint else 0.0
    if confidence > 0:
        every_frame = analysis_setting(node, HINT_FRAMES) == ALL_FRAMES
        config["hint"] = {
            "node": hint.from_node.name,
            "socket": hint.from_socket.identifier,
            "path": str(destination / ("matte-hints" if every_frame else "matte-hint.png")),
            "every_frame": every_frame,
            "confidence": confidence,
        }
    strip, modifier = strip_compositor(scene, tree)
    if strip:
        if strip not in scene.sequence_editor.strips[:]:
            raise ValueError("Linked baking is available on top-level strips.")
        if not strip.left_handle <= first <= last < strip.right_handle:
            raise ValueError("Set Start and End Frame inside the selected strip.")
        return dict(config, context="strip", strip=strip.name, effect=modifier.name)
    config["width"], config["height"] = bake_size
    for index, effect in enumerate(scene.compositor_effects):
        if effect.node_group == tree:
            return dict(config, context="effect", effect=index)
    raise ValueError("Open the scene compositor or select the strip that uses this compositor modifier.")


def get_node(context, name):
    tree = getattr(context.space_data, "edit_tree", None)
    node = tree.nodes.get(name) if tree else None
    return node if node and node.bl_idname in NODE_IDS else None


def inference_options(node, prefs, python, checkout):
    config = {}
    config["time_awareness"] = time_awareness(node)
    config["larger_batches"] = runtime_target.is_mps() and node.temporal != "AUTO" and node.larger_batches
    config["native_attention"] = runtime_target.is_mps() and prefs.native_attention
    if setup_ui.uses_fork(prefs, checkout):
        config["backend"] = checkout.name
        has_fp16 = setup_ui.supports_fp16(checkout)
        supports_reuse = setup_ui.supports_model_reuse(checkout)
        if supports_reuse and getattr(prefs, "keep_model_loaded", False):
            config["session"] = [str(python), str(checkout)]
        config["native_formats"] = supports_reuse or checkout.name == "backend-ed2f3b3b83be2b418ae09c962f9a3202a1d94172"
        if prefs.cache_format == "PNG10":
            config["native_formats"] = (
                has_fp16 or checkout.name == "backend-35f9f360e1e7db52a5e94f2c9f4aa218ad84b447"
            )
        if runtime_target.is_mps():
            config["mps_optimized"] = prefs.mps_optimized
            config["mps_fp16"] = prefs.mps_optimized and has_fp16
            config["fast_reconstruction"] = supports_reuse and prefs.mps_optimized and (has_fp16 or prefs.fast_reconstruction)
    return config


def prepare_analysis(context, node, prefs, destination):
    python, checkout, ffmpeg = setup_ui.analysis_paths(prefs)
    torch_backend.validate_runtime(python, checkout, ffmpeg)
    render = context.scene.render
    config = bake_config(context, node, destination, scene_size(context.scene))
    if config["context"] == "strip":
        if not runtime_target.TARGET.supports_strips:
            raise ValueError(f"Use the scene compositor for {BACKEND_NAME} analysis.")
        config["python"] = str(python)
    config["linear_color_space"] = torch_backend.LINEAR_COLOR_SPACE
    config["cache_format"] = prefs.cache_format
    config["exr_dtype"] = prefs.exr_dtype
    config.update(inference_options(node, prefs, python, checkout))
    output = destination / "result"
    command = torch_backend.analysis_command(python, checkout, ffmpeg, config, output, render.fps / render.fps_base)
    return config, command, torch_backend.output_sequences(output, config["cache_format"])


class CorridorKeyAnalyze(Operator):
    bl_idname = "node.corridorkey_pytorch_analyze"
    bl_label = "Analyze with CorridorKey"
    bl_description = "Analyze the connected image and bake the keyed frames"

    node_name: StringProperty()

    @classmethod
    def description(cls, context, properties):
        node = get_node(context, properties.node_name)
        if node and image_is_linked(node):
            first, last = analysis_range(node, context.scene)
            return f"Analyze frames {first}–{last} and bake the keyed result"
        return cls.bl_description

    def execute(self, context):
        if JOBS:
            self.report({"WARNING"}, ANALYSIS_BUSY_MESSAGE)
            return {"CANCELLED"}
        node = get_node(context, self.node_name)
        if not node:
            self.report({"ERROR"}, "Select a CorridorKey node.")
            return {"CANCELLED"}
        if has_bake(node):
            self.report({"WARNING"}, "Clear the bake before analyzing again.")
            return {"CANCELLED"}
        if not image_is_linked(node):
            return {"CANCELLED"}

        prefs = context.preferences.addons[ADDON_ID].preferences
        self.process = None
        self.destination = None
        self.show_time_estimate = prefs.show_time_estimate
        self.timing = analysis.Timing()
        try:
            destination = cache_root(prefs) / uuid.uuid4().hex
            config, self.analysis_command, self.sequences = prepare_analysis(context, node, prefs, destination)
            self.native_attention = config["native_attention"]
            self.completion = None
            if "session" not in config:
                model_session.unload()
            self.exported = 0
            destination.mkdir(parents=True)
            self.destination = destination
            self.log = destination / "analysis.log"
            self.log.touch()
            node.last_job = str(destination)
            self.scene_uid = context.scene.session_uid
            self.config = config
            self.inputs_at_start = analysis_inputs(node, context.scene, config)
            self.discard_inputs = prefs.discard_inputs
            estimate, self.timing_key = analysis_cost(
                node, context.scene, prefs, config["last"] - config["first"] + 1, config)
            if estimate > shutil.disk_usage(destination).free:
                self.report({"WARNING"}, "Cache estimate exceeds free space. Compression may reduce actual usage.")
            self.baking = True
            self.progress = None
            self.message = "1/3 · Saving bake project…"
            self.snapshot = destination / "bake.blend"
            config_path = destination / "bake.json"
            config_path.write_text(json.dumps(config))
            job = bpy.ops.wm.save_as_mainfile(
                filepath=str(self.snapshot), copy=True, relative_remap=True,
                check_existing=False, show_save_modified_images_dialog=False,
            )
            if "FINISHED" not in job:
                raise RuntimeError("Could not save a copy of the project for baking.")
            self.launch([
                bpy.app.binary_path, "--background", "--factory-startup", "--disable-autoexec",
                "--python-exit-code", "1", str(self.snapshot),
                "--python", str(Path(__file__).with_name("bake_input.py")), "--", str(config_path),
            ])
        except (OSError, RuntimeError, ValueError) as error:
            if self.destination:
                node.status = "Could not start. Open the log."
                analysis.cleanup(self.destination, incomplete=True, discard_inputs=True, report=self.report)
                self.record_error(error)
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        self.node_key = node_key(node)
        self.start_frame = config["first"]
        self.frame_count = config["last"] - config["first"] + 1
        self.area = context.area
        self.window_manager = context.window_manager
        self.cancelled = False
        JOBS[self.node_key] = self
        node.status = RUNNING_STATUS
        sync_analysis_controls(node.node_tree, running=True)
        self.timer = self.window_manager.event_timer_add(0.25, window=context.window)
        self.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def launch(self, command):
        env = os.environ.copy()
        if runtime_target.is_mps() and not self.baking:
            env["CORRIDORKEY_MPS_NATIVE_ATTENTION"] = "1" if self.native_attention else "0"
            env.setdefault("MallocLargeCache", "0")
        if not self.baking and "session" in self.config:
            self.process = model_session.submit(self.config, command, env, self.destination)
            self.completion = self.destination / "scratch" / "complete"
            return
        with self.log.open("ab") as log:
            self.process = subprocess.Popen(
                command, stdout=log, stderr=subprocess.STDOUT, cwd=self.destination,
                env=env, **process_control.launch_options(),
            )

    def record_error(self, error):
        try:
            with self.log.open("a", encoding="utf-8") as log:
                print(error, file=log)
        except OSError:
            pass

    def remove_snapshot(self):
        try:
            self.snapshot.unlink(missing_ok=True)
        except OSError:
            pass

    def request_cancel(self):
        self.cancelled = True
        process_control.stop(self.process)

    def modal(self, context, event):
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        complete = self.completion is not None and self.completion.is_file()
        if self.process.poll() is None and not complete:
            self.read_progress()
            return {"PASS_THROUGH"}
        if self.baking and self.process.returncode == 0 and not self.cancelled:
            self.remove_snapshot()
            self.baking = False
            self.progress = None
            self.message = "2/3 · Loading model…"
            self.timing.observe("loading", 0, 0)
            if model_session.will_reuse(self.config):
                self.timing_key = (*self.timing_key, "warm")
            try:
                self.launch(self.analysis_command)
            except OSError as error:
                self.record_error(error)
                self.report({"ERROR"}, str(error))
                return self.finish(launch_failed=True)
            redraw_area(self.area)
            return {"RUNNING_MODAL"}
        if self.completion is not None:
            prefs = context.preferences.addons[ADDON_ID].preferences
            model_session.finish(self.process, complete and not self.cancelled and prefs.keep_model_loaded)
            return self.finish(launch_failed=not complete)
        return self.finish()

    def read_progress(self):
        try:
            data = analysis.log_tail(self.log)
            if self.baking:
                matches = BAKE_PROGRESS.findall(data)
                progress = (1, "Baking input", *map(int, matches[-1])) if matches else None
            else:
                progress = torch_backend.read_progress(data)
                if progress and progress[2] == progress[3]:
                    # Older and custom backends write EXRs before optional conversion.
                    sequence = self.sequences[0]
                    if not self.config.get("native_formats"):
                        sequence = torch_backend.output_sequences(self.destination / "result")[0]
                    while (self.exported < self.frame_count and
                           (sequence.folder / f"cutout_{self.exported:06d}{sequence.extension}").is_file()):
                        self.exported += 1
                    progress = (3, "Writing frames", self.exported, self.frame_count)
                elif not progress:
                    self.message = torch_backend.preparation_message(data)
                    if self.timing.stage == "loading" and b"RVM continuous prepass:" in data:
                        self.timing.observe("preparing", 0, 0)
            if progress is not None:
                step, label, current, total = progress
                self.timing.observe(step, current, total)
                self.progress = min(current / max(total, 1), 1.0)
                self.message = f"{step}/3 · {label} {current}/{total}"
            redraw_area(self.area)
        except OSError:
            pass

    def finish(self, launch_failed=False):
        self.window_manager.event_timer_remove(self.timer)
        JOBS.pop(self.node_key, None)
        incomplete = True
        node = find_node(self.node_key)
        try:
            if node is None:
                return {"CANCELLED"}
            if self.cancelled:
                node.status = "Analysis cancelled."
                return {"CANCELLED"}
            if launch_failed or self.process.returncode:
                node.status = analysis.failure_message(self.log, self.baking)
                self.report({"ERROR"}, f"{node.status} See {self.log}")
                return {"CANCELLED"}

            scene = find_scene(self.scene_uid)
            if scene is None:
                return {"CANCELLED"}
            if self.inputs_at_start != analysis_inputs(node, scene, self.config):
                incomplete = False
                node.status = "Input changed. Analyze again."
                self.report({"WARNING"}, f"Inputs changed during analysis. Results kept in {self.destination}")
                return {"CANCELLED"}
            publish_sequences(node, self.sequences, self.start_frame, self.frame_count)
            if self.show_time_estimate:
                timing_history().record(self.timing_key, self.frame_count, self.timing)
            incomplete = False
            node.status = ""
            return {"FINISHED"}
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            self.record_error(error)
            node.status = "Load failed. Open the log."
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        except ReferenceError:
            return {"CANCELLED"}
        finally:
            # Keep all results if Blender attached any of them before a load error.
            if incomplete and not self.cancelled and not self.process.returncode:
                incomplete = not any(
                    image.users and image.filepath and image_path(image).is_relative_to(self.destination)
                    for image in bpy.data.images
                )
            analysis.cleanup(self.destination, incomplete=incomplete, discard_inputs=self.discard_inputs,
                             report=self.report)
            if node is not None:
                try:
                    sync_analysis_controls(node.node_tree)
                except ReferenceError:
                    pass
            redraw_area(self.area)

    def cancel(self, context):
        self.request_cancel()
        model_session.finish(self.process, False)
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.report({"WARNING"}, f"Worker still stopping. Check {self.destination} for leftover files.")
        self.window_manager.event_timer_remove(self.timer)
        JOBS.pop(self.node_key, None)
        if self.process.poll() is not None:
            analysis.cleanup(self.destination, incomplete=True, discard_inputs=True, report=self.report)
        node = find_node(self.node_key)
        if node is not None:
            try:
                sync_analysis_controls(node.node_tree)
                node.status = "Analysis cancelled."
            except ReferenceError:
                pass


class CorridorKeyCancel(Operator):
    bl_idname = "node.corridorkey_pytorch_cancel"
    bl_label = "Cancel CorridorKey analysis"

    node_name: StringProperty()

    def execute(self, context):
        node = get_node(context, self.node_name)
        if node and (job := JOBS.get(node_key(node))):
            job.request_cancel()
            return {"FINISHED"}
        return {"CANCELLED"}


class CorridorKeyClearBake(Operator):
    bl_idname = "node.corridorkey_pytorch_clear_bake"
    bl_label = "Clear Bake"
    bl_description = "Clear this node's bake and return to the source preview. See preferences for cache deletion"
    bl_options = {"UNDO"}

    node_name: StringProperty()

    def execute(self, context):
        node = get_node(context, self.node_name)
        if not node or node_key(node) in JOBS or not has_bake(node):
            return {"CANCELLED"}
        prefs = context.preferences.addons[ADDON_ID].preferences
        delete_cache = prefs.delete_cache_on_clear and not cache_missing(node, context.scene.frame_current)
        if delete_cache and JOBS:
            self.report({"WARNING"}, ANALYSIS_BUSY_MESSAGE)
            return {"CANCELLED"}

        tree = node.node_tree
        directory = None
        if delete_cache:
            try:
                directory = bake_cache_directory(tree)
            except (OSError, ValueError):
                pass
            if directory is None:
                self.report({"WARNING"}, "CorridorKey could not identify this bake's cache. Files were kept.")

        remove_range_playback(tree)
        detach_sequences(tree)
        update_image_output(tree)
        node.status = ""
        node.last_job = ""
        if directory is not None:
            delete_unused_cache(directory, self.report)
        return {"FINISHED"}


def draw_keying_menu(self, context):
    operator = self.layout.operator("node.add_node", text=NODE_LABEL)
    operator.type = NODE_ID
    operator.use_transform = True


CLASSES = (
    *setup_ui.CLASSES, CorridorKeyPreferences, CorridorKeyResetSettings, CorridorKeyUnloadModel, CorridorKeyNode, CorridorKeyLegacyNode,
    CorridorKeyAnalyze, CorridorKeyCancel, CorridorKeyClearBake,
)


@bpy.app.handlers.persistent
def restore_node_state(_filepath):
    PENDING_DELETIONS.clear()
    # A project saved mid-run includes the disabled settings link, but no worker.
    for tree in bpy.data.node_groups:
        if tree.bl_idname != "CompositorNodeTree" or not tree.is_editable:
            continue
        for node in tree.nodes:
            if node.bl_idname not in NODE_IDS or not node.node_tree or not node.node_tree.is_editable:
                continue
            group = node.node_tree
            if (not node.inputs.get(DESPILL_SCREEN) and node.inputs.get(DESPILL_STRENGTH)
                    and group.nodes.get(RAW_FOREGROUND) and group.nodes.get("Masked Image")
                    and any(n.label == ANALYSIS_SETTINGS for n in group.nodes)):
                add_live_despill(group)
                node.inputs[DESPILL_SCREEN].default_value = "Green"
            if node.status == RUNNING_STATUS:
                sync_analysis_controls(node.node_tree)
                node.status = "Analysis interrupted. Run again."
            # Existing explicit custom bakes already have all the required frames.
            if node.custom_range and node.is_property_set("custom_range"):
                group = node.node_tree
                keyed = group.nodes.get(KEYED_FRAMES)
                if keyed and keyed.image and not any(n.get("corridorkey_range") for n in group.nodes):
                    add_range_playback(group, keyed.frame_start, keyed.frame_start + keyed.frame_duration - 1)


def register():
    if bpy.types.Node.bl_rna_get_subclass_py(LEGACY_NODE_ID) is not None:
        raise RuntimeError("Disable the old CorridorKey MPS extension before enabling CorridorKey PyTorch.")
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.NODE_MT_category_compositor_keying.append(draw_keying_menu)
    bpy.app.handlers.load_post.append(restore_node_state)


def unregister():
    timing_history.cache_clear()
    if bpy.app.timers.is_registered(cleanup_deleted_nodes):
        bpy.app.timers.unregister(cleanup_deleted_nodes)
    PENDING_DELETIONS.clear()
    if setup_ui.active_setup is not None:
        setup_ui.active_setup.cancel(None)
    for job in tuple(JOBS.values()):
        job.cancel(None)
    model_session.unload()
    bpy.app.handlers.load_post.remove(restore_node_state)
    bpy.types.NODE_MT_category_compositor_keying.remove(draw_keying_menu)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
