# SPDX-License-Identifier: GPL-3.0-or-later

from pathlib import Path
import re

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import CompositorNodeCustomGroup

from . import (
    analysis, cache, jobs, model_session, preferences,
    runtime_target, setup_ui,
)
from .cache import cache_missing, has_bake
from .jobs import (
    JOBS, PENDING_DELETIONS, analysis_cost, inference_options,
    cleanup_deleted_nodes,
)
from .node_tree import (
    CARRY_CONFIDENCE, CARRY_HINT, OVERLAP, RESOLUTION, resolution_preset, OVERLAP_SETTINGS,
    HINT_FRAME, sync_hint_frame, add_overlap_panel, find_node, overlap_enabled, socket_property, sync_overlap,
    ALL_FRAMES, ALPHA_HINT, CUSTOM_FRAME, ANALYSIS_BUSY_MESSAGE, ANALYSIS_SETTINGS, DESPILL_SCREEN,
    DESPILL_STRENGTH, FIRST_FRAME, HINT_CONFIDENCE, HINT_FRAMES, INTERNAL_TREE_NAME,
    LEGACY_NODE_ID, NODE_ID, NODE_IDS, NODE_LABEL, RUNNING_STATUS, TIME_AWARENESS_ITEMS,
    WINDOW_SIZE, add_live_despill, add_mask_preview, add_processing_sockets, analysis_range, time_awareness, window_stride,
    hide_internal_tree, image_input_link, image_is_linked, node_key, organize_sockets, source_range,
    remove_range_playback, sync_analysis_controls, update_image_output,
)
from .sequences import KEYED_FRAMES, SEQUENCE_NODES

ADDON_ID = __package__


def hint_warning(node, first, last):
    mode = node.inputs.get(HINT_FRAMES)
    if not mode or not image_input_link(node, ALPHA_HINT):
        return ""
    if node.inputs[HINT_CONFIDENCE].default_value <= 0:
        return "Hint ignored at zero confidence"
    if mode.default_value == ALL_FRAMES or last <= first:
        return ""
    window = time_awareness(node)
    if window == "AUTO":
        # The pinned backend budgets at most 40% of Metal's working set.
        # Even the smallest two-frame profile needs 2.78 GiB plus its margin.
        limit = runtime_target.metal_working_set_gib()
        if limit and limit * 0.40 < 2.78 * 1.1 + 0.3:
            return "Hint likely affects one frame only"
        return ""
    frames = int(window)
    if frames == 1:
        return "Hint affects one frame only"
    index = node.hint_frame if mode.default_value == CUSTOM_FRAME else first
    longest = max(index - first, last - index) + 1
    if longest > frames and (not node.carry_hint or window_stride(frames, node.overlap) == frames):
        return "Hint limited to first window"
    return ""


def set_start_frame(node, _context):
    if node.node_tree:
        for name in SEQUENCE_NODES:
            if source := node.node_tree.nodes.get(name):
                source.frame_start = node.start_frame


def seed_custom_range(node, context):
    if node.custom_range and not node.is_property_set("start_frame"):
        node.start_frame, node.bake_end = source_range(node, context.scene)


pending_node_controls = set()


def sync_node_controls(node):
    hide_internal_tree(node.node_tree)
    sync_hint_frame(node)
    add_overlap_panel(node)
    sync_overlap(node)


def refresh_node_controls():
    while pending_node_controls:
        node = find_node(pending_node_controls.pop())
        if node and node.node_tree and node.id_data.is_editable and node.node_tree.is_editable:
            sync_node_controls(node)


class CorridorKeyNodeBase:
    bl_label = NODE_LABEL

    temporal: EnumProperty(
        name="Time Awareness", default="1",
        description="How many neighboring frames the first stage processes together",
        items=TIME_AWARENESS_ITEMS,
    )
    resolution_percent: IntProperty(**RESOLUTION)
    custom_resolution: BoolProperty(options={"HIDDEN"})
    resolution_preset: EnumProperty(**resolution_preset("resolution_percent"))
    show_overlap: BoolProperty(
        name="Overlap", options=set(),
        description="Show temporal overlap and carry hint settings",
    )
    overlap: IntProperty(**socket_property(OVERLAP))
    carry_hint: BoolProperty(**socket_property(CARRY_HINT))
    carry_confidence: FloatProperty(**socket_property(CARRY_CONFIDENCE))
    window_size: IntProperty(**WINDOW_SIZE)
    start_frame: IntProperty(name="Start Frame", default=1, update=set_start_frame)
    hint_frame: IntProperty(**socket_property(HINT_FRAME))
    bake_end: IntProperty(name="End Frame", default=1)
    # Preserve the stored range of older nodes. New nodes use the add-on preference.
    custom_range: BoolProperty(
        name="Custom Range", default=True, update=seed_custom_range,
        description="Analyze only the specified frames and pass through the source outside the range",
    )
    status: StringProperty()
    last_job: StringProperty(options={"HIDDEN"}, subtype="DIR_PATH")

    def init(self, _context):
        tree = bpy.data.node_groups.new(INTERNAL_TREE_NAME, "CompositorNodeTree")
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
            self.resolution_percent = prefs.default_resolution_percent
            self.custom_resolution = prefs.custom_resolution
            self.show_overlap = prefs.default_expand_overlap
            self.overlap = prefs.default_overlap
            self.carry_hint = prefs.default_carry_hint
            self.carry_confidence = prefs.default_carry_confidence
            self.window_size = prefs.default_window_size
            self.inputs[DESPILL_SCREEN].default_value = prefs.default_screen
            self.inputs[DESPILL_STRENGTH].default_value = prefs.default_despill_strength
            self.inputs[HINT_CONFIDENCE].default_value = prefs.default_hint_confidence
            hint_frames = {"ALL": ALL_FRAMES, "CUSTOM": CUSTOM_FRAME}.get(prefs.default_hint_frames, FIRST_FRAME)
        self.hint_frame = bpy.context.scene.frame_current
        self.inputs[HINT_FRAMES].default_value = hint_frames
        self.inputs[DESPILL_SCREEN].hide = True
        self.inputs[DESPILL_STRENGTH].hide = True
        self.outputs[ANALYSIS_SETTINGS].hide = True
        self.custom_range = prefs.default_custom_range if prefs else False
        self.width = 245
        sync_node_controls(self)

    def copy(self, source_node):
        original = source_node.node_tree
        if original is None:
            return
        self.node_tree = original.copy()
        hide_internal_tree(self.node_tree)
        # A whole-tree copy replaces the inherited pointer before Blender counts
        # it. Keep the referenced graph alive until Blender recounts on load.
        if original.users == 0:
            original.use_extra_user = True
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
        if self.node_tree is None:
            layout.label(text="Missing node tree. Restore a backup.", icon="ERROR")
            return
        if any(name not in self.node_tree.nodes for name in SEQUENCE_NODES):
            layout.label(text="Missing internal nodes. Restore a backup.", icon="ERROR")
            return
        job = JOBS.get(node_key(self))
        baked = has_bake(self)
        if baked:
            source = self.node_tree.nodes[KEYED_FRAMES]
            first = source.frame_start
            last = first + source.frame_duration - 1
        elif job:
            first = job.start_frame
            last = first + job.frame_count - 1
        else:
            first, last = analysis_range(self, context.scene)
        hint_mode = self.inputs.get(HINT_FRAMES)
        if not baked and not job and (warning := hint_warning(self, first, last)):
            layout.label(text=warning, icon="INFO")
        if cache.shared_strip_group(context.scene, self.id_data):
            layout.label(text="Shared group. Bake fits one strip.", icon="ERROR")
        fields = layout.column()
        fields.enabled = job is None and not baked
        linked = image_is_linked(self)
        resolution = fields.split(factor=0.55, align=True)
        resolution.label(text="Analysis Resolution")
        resolution.prop(self, "resolution_preset", text="")
        if self.resolution_preset == "CUSTOM":
            fields.prop(self, "resolution_percent", text="Scale", slider=True)
        temporal = fields.split(factor=0.55, align=True)
        temporal.label(text="Time Awareness")
        temporal.prop(self, "temporal", text="")
        if self.temporal == "CUSTOM":
            fields.prop(self, "window_size")
        frame_socket = self.inputs.get(HINT_FRAME["name"])
        warning = self.node_tree.get("window_warning", "") if baked else ""
        if job and job.feedback:
            warning = job.feedback.warning
        for line in warning.splitlines():
            # Older builds saved temporary memory estimates with successful bakes.
            if not baked or line not in {"One frame may exceed budget", "Memory budget below estimate"}:
                layout.label(text=line, icon="INFO")
        # Native socket changes have no per-node callback. Defer graph edits
        # until after Blender has finished drawing the node.
        combine = self.node_tree.nodes.get(OVERLAP_SETTINGS)
        # Updating the extension in an open project bypasses load_post.
        missing = not combine and OVERLAP["name"] not in self.inputs and ANALYSIS_SETTINGS in self.outputs
        stale = combine and tuple(s.is_linked for s in combine.inputs) != overlap_enabled(self)
        unhidden = not self.node_tree.name.startswith(".")
        stale_hint = hint_mode and (
            not frame_socket or (
                not frame_socket.is_linked and frame_socket.hide != (hint_mode.default_value != CUSTOM_FRAME)
            )
        )
        if (missing or stale or unhidden or stale_hint) and self.id_data.is_editable and self.node_tree.is_editable:
            pending_node_controls.add(node_key(self))
            if not bpy.app.timers.is_registered(refresh_node_controls):
                bpy.app.timers.register(refresh_node_controls)
        frame_row = fields.split(factor=0.48)
        frame_row.prop(self, "custom_range")
        if self.custom_range and not baked and job is None:
            row = frame_row.row(align=True)
            row.prop(self, "start_frame", text="")
            row.prop(self, "bake_end", text="")
        else:
            frame_row.label(text=f"{first} – {last}")
        if job:
            layout.operator("node.corridorkey_pytorch_cancel", text="Cancel").node_name = self.name
            layout.progress(factor=job.progress, type="BAR", text=job.message)
            layout.label(text=job.timing.label())
        elif baked:
            if self.node_tree.get("matte_only"):
                layout.label(text="Matte only · Input colors", icon="INFO")
            missing = cache_missing(self, context.scene.frame_current)
            if missing:
                layout.label(text="Bake files missing", icon="ERROR")
                layout.label(text="Restore files or clear bake")
            row = layout.row(align=True)
            clear = "Clear Preview" if self.node_tree.get("preview") else "Clear Bake"
            row.operator("node.corridorkey_pytorch_clear_bake", text=clear).node_name = self.name
            image = self.node_tree.nodes[KEYED_FRAMES].image
            path = Path(bpy.path.abspath(image.filepath, library=image.library))
            job_folder = path.parent.parent if image.source == "MOVIE" else path.parent.parent.parent
            if not missing or job_folder.is_dir():
                draw_cache_folder(row, job_folder)
        else:
            busy = bool(JOBS) and linked
            label = ANALYSIS_BUSY_MESSAGE if busy else "Analyze"
            needs_update = False
            if linked and not busy and last >= first:
                prefs = context.preferences.addons[ADDON_ID].preferences
                paths = None
                if not (prefs.runtime_checkout or prefs.runtime_python):
                    paths = setup_ui.cached_managed_paths()
                    needs_update = setup_ui.update_available(paths)
                if not needs_update and (prefs.show_time_estimate or prefs.show_storage_estimate):
                    count = last - first + 1
                    options = {}
                    if prefs.show_time_estimate and paths:
                        options = inference_options(self, prefs, paths[0], paths[1])
                    size, key = analysis_cost(self, context.scene, prefs, count, options,
                                              warm=model_session.will_reuse(options))
                    estimates = []
                    if prefs.show_time_estimate:
                        if estimate := cache.timing_history().estimate(key, count):
                            estimates.append(f"~{estimate}")
                    if prefs.show_storage_estimate:
                        estimates.append(f"~{analysis.size_label(size)}")
                    if estimates:
                        label += "  " + " · ".join(estimates)
            row = layout.row()
            if needs_update:
                row.enabled = setup_ui.active_setup is None
                row.operator(setup_ui.CorridorKeySetup.bl_idname, text="Update Backend", icon="IMPORT")
            else:
                row.enabled = linked and not busy
                if not busy:
                    row = row.split(factor=0.68, align=True)
                analyze = row.operator("node.corridorkey_pytorch_analyze", text=label)
                analyze.node_name = self.name
                analyze.preview = False
                if not busy:
                    preview = row.operator("node.corridorkey_pytorch_analyze", text="Preview")
                    preview.node_name = self.name
                    preview.preview = True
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


def draw_hint_menu(self, context):
    draw_hint_action(self.layout, getattr(context, "active_node", None))


def draw_hint_field_menu(self, context):
    socket = getattr(context, "button_pointer", None)
    if not isinstance(socket, bpy.types.NodeSocketInt) or socket.name != HINT_FRAME["name"]:
        return
    if socket.is_output or socket.id_data != getattr(context.space_data, "edit_tree", None):
        return
    draw_hint_action(self.layout, socket.node)


def draw_hint_action(layout, node):
    if not node or node.bl_idname not in NODE_IDS or not node.node_tree:
        return
    mode = node.inputs.get(HINT_FRAMES)
    if mode and mode.default_value == CUSTOM_FRAME and node_key(node) not in JOBS and not has_bake(node):
        layout.operator(jobs.CorridorKeyUseCurrentFrame.bl_idname, icon="TIME").node_name = node.name


def draw_keying_menu(self, context):
    operator = self.layout.operator("node.add_node", text=NODE_LABEL)
    operator.type = NODE_ID
    operator.use_transform = True


CLASSES = (
    *setup_ui.CLASSES, *preferences.CLASSES, CorridorKeyNode, CorridorKeyLegacyNode, *jobs.CLASSES,
)


@bpy.app.handlers.persistent
def restore_node_state(_filepath):
    pending_node_controls.clear()
    PENDING_DELETIONS.clear()
    # A project saved mid-run includes the disabled settings link, but no worker.
    for tree in tuple(bpy.data.node_groups):
        if tree.bl_idname != "CompositorNodeTree" or not tree.is_editable:
            continue
        for node in tree.nodes:
            if node.bl_idname not in NODE_IDS or not node.node_tree or not node.node_tree.is_editable:
                continue
            sync_node_controls(node)
            # Older previews switched back to the input outside the sampled frame.
            if node.node_tree.get("preview") and not node.node_tree.get("matte_only"):
                remove_range_playback(node.node_tree)
            if node.status == RUNNING_STATUS:
                sync_analysis_controls(node.node_tree)
                node.status = "Analysis interrupted. Run again."


def register():
    existing = bpy.types.Node.bl_rna_get_subclass_py(LEGACY_NODE_ID)
    if existing is not None:
        if existing.__module__ == __name__:
            raise RuntimeError("CorridorKey 2.0 Node is partially registered from an earlier error. Restart Blender and enable it again.")
        raise RuntimeError("Disable the old CorridorKey MPS extension before enabling CorridorKey 2.0 Node.")
    registered = []
    hooks = []
    try:
        for cls in CLASSES:
            bpy.utils.register_class(cls)
            registered.append(cls)
        for collection, callback in (
            (bpy.types.STATUSBAR_HT_header, jobs.draw_analysis_status),
            (bpy.types.NODE_MT_context_menu, draw_hint_menu),
            (bpy.types.UI_MT_button_context_menu, draw_hint_field_menu),
            (bpy.types.NODE_MT_category_compositor_keying, draw_keying_menu),
            (bpy.app.handlers.load_post, restore_node_state),
            (bpy.app.handlers.depsgraph_update_pre, cache.sync_strip_bakes),
        ):
            collection.append(callback)
            hooks.append((collection, callback))
    except BaseException:
        for collection, callback in reversed(hooks):
            collection.remove(callback)
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        raise


def unregister():
    if bpy.app.timers.is_registered(refresh_node_controls):
        bpy.app.timers.unregister(refresh_node_controls)
    cache.timing_history.cache_clear()
    setup_ui.clear_managed_paths_cache()
    if bpy.app.timers.is_registered(cleanup_deleted_nodes):
        bpy.app.timers.unregister(cleanup_deleted_nodes)
    pending_node_controls.clear()
    PENDING_DELETIONS.clear()
    if setup_ui.active_setup is not None:
        setup_ui.active_setup.cancel(None)
    for job in tuple(JOBS.values()):
        job.cancel(None)
    model_session.unload()
    bpy.app.handlers.load_post.remove(restore_node_state)
    bpy.app.handlers.depsgraph_update_pre.remove(cache.sync_strip_bakes)
    bpy.types.STATUSBAR_HT_header.remove(jobs.draw_analysis_status)
    bpy.types.NODE_MT_context_menu.remove(draw_hint_menu)
    bpy.types.UI_MT_button_context_menu.remove(draw_hint_field_menu)
    bpy.types.NODE_MT_category_compositor_keying.remove(draw_keying_menu)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)

