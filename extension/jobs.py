# SPDX-License-Identifier: GPL-3.0-or-later
"""Analysis job preparation, modal lifecycle, and deferred cache cleanup."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

import bpy
from bpy.props import StringProperty
from bpy.types import Operator

from . import analysis, cache, model_session, process_control, runtime_target, setup_runtime, setup_ui, torch_backend
from .node_tree import (
    ALL_FRAMES, CUSTOM_FRAME, ALPHA_HINT, ANALYSIS_BUSY_MESSAGE, HINT_FRAME, HINT_CONFIDENCE, HINT_FRAMES, OVERLAP_CONTROLS, RUNNING_STATUS,
    analysis_range, analysis_setting, find_node, get_node, image_input_link, image_is_linked,
    node_key, remove_range_playback, scene_size, input_size, strip_compositor, sync_analysis_controls,
    time_awareness, update_image_output,
)
from .runtime_target import BACKEND_NAME

ADDON_ID = __package__
JOBS = {}
PENDING_DELETIONS = set()
BAKE_PROGRESS = re.compile(rb"^Bake (\d+)/(\d+)\r?$", re.MULTILINE)


def find_scene(session_uid):
    return next((scene for scene in bpy.data.scenes if scene.session_uid == session_uid), None)


def draw_analysis_status(self, context):
    job = next(iter(JOBS.values()), None)
    if job is None:
        return
    row = self.layout.row(align=True)
    if job.cancelled:
        row.label(text="CorridorKey · Cancelling…")
        return

    row.label(text=f"CorridorKey · {job.message}")
    bar = row.row()
    bar.ui_units_x = 6
    percent = min(99, round(job.progress * 100)) if job.progress < 1 else 100
    bar.progress(factor=job.progress, type="BAR", text=f"{percent}%")
    remaining = job.timing.remaining
    if remaining is not None and remaining >= 1:
        row.separator(factor=0.5)
        row.label(text=f"Stage ~{analysis.duration(remaining)} left")
    cancel = row.operator("node.corridorkey_pytorch_cancel", text="", icon='X', emboss=False)
    cancel.job_id = job.destination.name


def redraw_status():
    window_manager = getattr(bpy.context, "window_manager", None)
    if window_manager is None:
        return
    for window in window_manager.windows:
        for area in window.global_areas:
            if area.type == "STATUSBAR":
                area.tag_redraw()


def redraw_area(area):
    redraw_status()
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
            directory = cache.bake_cache_directory(tree)
            if directory is None:
                continue
            cache.detach_sequences(tree)
            directories.add(directory)
        except (OSError, ValueError, KeyError, AttributeError, RuntimeError) as error:
            print(f"CorridorKey kept the cache for {tree.name}: {error}")
    for directory in directories:
        cache.delete_unused_cache(directory, lambda level, message: print(f"CorridorKey: {message}"))



def analysis_settings(node):
    return (time_awareness(node), node.resolution_percent,
            node.overlap, node.carry_hint, node.carry_confidence)


def analysis_cost(node, scene, prefs, count, options, *, warm=False):
    strip, _ = strip_compositor(scene, node.id_data)
    hints = 0
    if image_input_link(node, socket_name=ALPHA_HINT) and node.inputs[HINT_CONFIDENCE].default_value > 0:
        hints = count if node.inputs[HINT_FRAMES].default_value == ALL_FRAMES else 1
    width, height = input_size(node, scene, strip)
    precision = prefs.exr_dtype if prefs.cache_format in {"PIZ", "ZIP", "NONE"} else "half"
    size = analysis.cache_estimate(count, width, height, hints, exr_dtype=precision,
                                   matte_only=prefs.cache_format == "MATTE")
    key = (width, height, bool(strip), *analysis_settings(node), options.get("larger_batches", False), prefs.cache_format,
           options.get("backend", ""), options.get("mps_optimized", False), prefs.native_attention)
    if warm:
        key = (*key, "warm")
    return size, key


def analysis_inputs(node, scene, config):
    """Snapshot analysis inputs, excluding live mask and despill controls."""
    settings = analysis_settings(node)
    values = tuple(node.inputs[key].default_value for key in (HINT_CONFIDENCE, HINT_FRAMES))
    if values[1] == CUSTOM_FRAME:
        values += (node.hint_frame,)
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


def custom_group_types(stack, target):
    """The factory-startup worker needs the type IDs to evaluate saved group trees."""
    # The bake keeps earlier effects/modifiers and disables everything later.
    pending = []
    for item in stack:
        group = getattr(item, "node_group", None)
        if group:
            pending.append(group)
        if item == target:
            break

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
        "scene": scene.name, "node": node.name, "first": first,
        "last": last,
        "destination": str(destination / "baked-input"),
        "source_node": link.from_node.name,
        "source_socket": link.from_socket.identifier,
        "despill_strength": 0.0,
    }
    for spec in OVERLAP_CONTROLS:
        if image_input_link(node, socket_name=spec["name"]):
            raise ValueError(f"Disconnect the {spec['name']} input and set it on the node.")
    hint = image_input_link(node, socket_name=ALPHA_HINT)
    confidence = analysis_setting(node, HINT_CONFIDENCE) if hint else 0.0
    if confidence > 0:
        mode = analysis_setting(node, HINT_FRAMES)
        every_frame = mode == ALL_FRAMES
        if mode == CUSTOM_FRAME and image_input_link(node, HINT_FRAME["name"]):
            raise ValueError("Disconnect Hint Frame and set it on the node.")
        if mode == CUSTOM_FRAME and not first <= node.hint_frame <= last:
            raise ValueError(f"Set Hint Frame inside the analysis range ({first}–{last}).")
        config["hint"] = {
            "node": hint.from_node.name,
            "socket": hint.from_socket.identifier,
            "path": str(destination / ("matte-hints" if every_frame else "matte-hint.png")),
            "every_frame": every_frame,
            "index": node.hint_frame - first if mode == CUSTOM_FRAME else 0,
            "confidence": confidence,
        }
    strip, modifier = strip_compositor(scene, tree)
    if strip:
        if strip not in scene.sequence_editor.strips[:]:
            raise ValueError("Linked baking is available on top-level strips.")
        if not strip.left_handle <= first <= last < strip.right_handle:
            raise ValueError("Set Start and End Frame inside the selected strip.")
        config["custom_groups"] = custom_group_types(strip.modifiers, modifier)
        return dict(config, context="strip", strip=strip.name, effect=modifier.name)
    config["width"], config["height"] = bake_size
    for index, effect in enumerate(scene.compositor_effects):
        if effect.node_group == tree:
            config["custom_groups"] = custom_group_types(scene.compositor_effects, effect)
            return dict(config, context="effect", effect=index)
    raise ValueError("Open the scene compositor or select the strip that uses this compositor modifier.")



def inference_options(node, prefs, python, checkout):
    config = {}
    config["time_awareness"] = time_awareness(node)
    config["model_scale"] = node.resolution_percent / 100
    config["overlap"] = node.overlap
    config["carry_hint"] = node.carry_hint
    config["carry_confidence"] = node.carry_confidence
    config["larger_batches"] = runtime_target.is_mps() and node.temporal != "AUTO" and prefs.default_larger_batches
    config["native_attention"] = runtime_target.is_mps() and prefs.native_attention
    if setup_ui.uses_fork(prefs, checkout):
        config["backend"] = checkout.name
        if getattr(prefs, "keep_model_loaded", False):
            config["session"] = [str(python), str(checkout)]
        config["native_formats"] = True
        if runtime_target.is_mps():
            config["mps_optimized"] = prefs.mps_optimized
    return config


def backend_supports_wait_ready(checkout):
    try:
        return b"CORRIDORKEY_WAIT_INPUT_READY" in (checkout / "infer.py").read_bytes()
    except OSError:
        return False


def _active_processes(job):
    seen = []
    for attr in ("process", "bake_process", "backend_process"):
        proc = getattr(job, attr, None)
        if proc is not None and proc not in seen:
            seen.append(proc)
    return seen


def _signal_bake_abort(job):
    abort = getattr(job, "bake_abort", None)
    if abort is None:
        return
    try:
        abort.parent.mkdir(parents=True, exist_ok=True)
        abort.touch()
    except OSError:
        pass


def prepare_analysis(context, node, prefs, destination):
    python, checkout, ffmpeg = setup_ui.analysis_paths(prefs)
    if node.resolution_percent < 100 and not prefs.runtime_checkout and setup_ui.update_available((python, checkout, ffmpeg)):
        raise ValueError(f"Update the {BACKEND_NAME} backend in preferences for Analysis Resolution below 100%.")
    torch_backend.validate_runtime(python, checkout, ffmpeg)
    render = context.scene.render
    config = bake_config(context, node, destination, scene_size(context.scene))
    if config.get("hint", {}).get("index") and b"--hint_frame_index" not in (checkout / "infer.py").read_bytes():
        raise ValueError("Update the CorridorKey backend in preferences to use a custom hint frame.")
    if config["context"] == "strip":
        if not runtime_target.TARGET.supports_strips:
            raise ValueError(f"Use the scene compositor for {BACKEND_NAME} analysis.")
        config["python"] = str(python)
    config["linear_color_space"] = torch_backend.LINEAR_COLOR_SPACE
    config["cache_format"] = prefs.cache_format
    config["exr_dtype"] = "half" if prefs.cache_format == "PRORES" else prefs.exr_dtype
    config.update(inference_options(node, prefs, python, checkout))
    if backend_supports_wait_ready(checkout):
        config["overlap_startup"] = True
    output = destination / "result"
    command = torch_backend.analysis_command(python, checkout, ffmpeg, config, output, render.fps / render.fps_base)
    return config, command, torch_backend.output_sequences(output, config["cache_format"])


class CorridorKeyAnalyze(Operator):
    bl_options = {"UNDO"}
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
        if setup_ui.active_setup is not None:
            self.report({"WARNING"}, "Wait for CorridorKey setup to finish.")
            return {"CANCELLED"}
        node = get_node(context, self.node_name)
        if not node:
            self.report({"ERROR"}, "Select a CorridorKey node.")
            return {"CANCELLED"}
        if cache.has_bake(node):
            self.report({"WARNING"}, "Clear the bake before analyzing again.")
            return {"CANCELLED"}
        if not image_is_linked(node):
            return {"CANCELLED"}

        prefs = context.preferences.addons[ADDON_ID].preferences
        self.process = None
        self.bake_process = None
        self.backend_process = None
        self.bake_ready = None
        self.bake_abort = None
        self.destination = None
        self.show_time_estimate = prefs.show_time_estimate
        self.timing = analysis.Timing()
        self.runtime_lock = None
        try:
            if not (prefs.runtime_python or prefs.runtime_checkout):
                root = setup_ui.runtime_root()
                if not root.is_dir():
                    raise ValueError("Click Set Up CorridorKey in the extension preferences first.")
                # Acquire before reading the ready marker and hold through both subprocesses.
                self.runtime_lock = setup_runtime.open_runtime_lock(root, shared=True)
            destination = cache.cache_root(prefs) / uuid.uuid4().hex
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
            self.feedback = torch_backend.WindowFeedback(config) if config["time_awareness"] == "AUTO" else None
            self.inputs_at_start = analysis_inputs(node, context.scene, config)
            self.discard_inputs = prefs.discard_inputs
            estimate, self.timing_key = analysis_cost(
                node, context.scene, prefs, config["last"] - config["first"] + 1, config)
            if estimate > shutil.disk_usage(destination).free:
                self.report({"WARNING"}, "Cache estimate exceeds free space. Compression may reduce actual usage.")
            self.baking = True
            self.progress = 0.0
            self.message = "1/3 · Saving bake project…"
            self.snapshot = destination / "bake.blend"
            overlap = bool(config.get("overlap_startup")) and not model_session.will_reuse(config)
            if overlap:
                self.bake_ready = destination / "scratch" / "bake.ready"
                self.bake_abort = destination / "scratch" / "bake.abort"
                config["bake_ready"] = str(self.bake_ready)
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
            self.bake_process = self.process
            if overlap:
                self.baking = False
                try:
                    self.launch(self.analysis_command)
                except BaseException:
                    _signal_bake_abort(self)
                    process_control.stop(self.bake_process)
                    try:
                        self.bake_process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                    raise
                self.backend_process = self.process
                self.baking = True
                self.process = self.bake_process
        except (OSError, RuntimeError, ValueError) as error:
            if self.runtime_lock:
                self.runtime_lock.close()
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
        redraw_status()
        node.status = RUNNING_STATUS
        sync_analysis_controls(node.node_tree, running=True)
        self.timer = self.window_manager.event_timer_add(0.25, window=context.window)
        self.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def launch(self, command):
        env = os.environ.copy()
        if not self.baking:
            if runtime_target.is_mps():
                env["CORRIDORKEY_MPS_NATIVE_ATTENTION"] = "1" if self.native_attention else "0"
                env.setdefault("MallocLargeCache", "0")
            if getattr(self, "bake_ready", None) is not None:
                env["CORRIDORKEY_WAIT_INPUT_READY"] = str(self.bake_ready)
                env["CORRIDORKEY_WAIT_INPUT_ABORT"] = str(self.bake_abort)
        if not self.baking and "session" in self.config:
            self.process, reused = model_session.submit(self.config, command, env, self.destination)
            if reused:
                self.timing_key = (*self.timing_key, "warm")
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
        redraw_status()
        _signal_bake_abort(self)
        for process in _active_processes(self):
            process_control.stop(process)

    def modal(self, context, event):
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        complete = self.completion is not None and self.completion.is_file()
        backend = getattr(self, "backend_process", None)
        if (self.baking and backend is not None and backend.poll() is not None
                and not complete and (self.process.poll() is None or backend.returncode != 0)):
            # The overlapped backend exited early; stop baking and report its failure.
            process_control.stop(self.process)
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            self.remove_snapshot()
            self.baking = False
            self.process = backend
            if self.completion is not None:
                try:
                    return self.finish(launch_failed=True)
                finally:
                    model_session.finish(backend, False)
            return self.finish()
        if self.process.poll() is None and not complete:
            self.read_progress()
            return {"PASS_THROUGH"}
        if self.baking and self.process.returncode == 0 and not self.cancelled:
            self.remove_snapshot()
            self.baking = False
            self.progress = analysis.overall_progress(2)
            self.message = "2/3 · Loading model…"
            self.timing.observe("loading", 0, 0)
            if backend is not None:
                if self.bake_ready is not None and not self.bake_ready.is_file():
                    self.bake_ready.parent.mkdir(parents=True, exist_ok=True)
                    self.bake_ready.touch()
                self.process = backend
                if backend.poll() is None and not complete:
                    self.read_progress()
                    redraw_area(self.area)
                    return {"RUNNING_MODAL"}
            else:
                try:
                    self.launch(self.analysis_command)
                except OSError as error:
                    self.record_error(error)
                    self.report({"ERROR"}, str(error))
                    return self.finish(launch_failed=True)
                redraw_area(self.area)
                return {"RUNNING_MODAL"}
        if self.baking and backend is not None:
            # Baking failed or was cancelled while the backend was preloading.
            _signal_bake_abort(self)
            process_control.stop(backend)
            try:
                backend.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            if self.completion is not None:
                model_session.finish(backend, False)
        if self.completion is not None:
            prefs = context.preferences.addons[ADDON_ID].preferences
            keep = complete and not self.cancelled and prefs.keep_model_loaded
            # Publish first. Stopping an idle worker changes its return code.
            try:
                return self.finish(launch_failed=not complete)
            finally:
                model_session.finish(self.process, keep)
        return self.finish()

    def read_progress(self):
        try:
            if self.baking:
                data = analysis.log_tail(self.log)
                matches = BAKE_PROGRESS.findall(data)
                progress = (1, "Baking input", *map(int, matches[-1])) if matches else None
            else:
                if self.feedback:
                    previous = self.feedback.attempt_start
                    self.feedback.update(self.log)
                    if self.feedback.attempt_start != previous:
                        self.exported = 0
                        self.timing.observe("preparing", 0, 0)
                        self.progress = analysis.overall_progress(2)
                data = analysis.log_tail(self.log, self.feedback.attempt_start if self.feedback else 0)
                progress = torch_backend.read_progress(data)
                if (progress and progress[2] == progress[3]) or self.timing.stage == 3:
                    if self.config["cache_format"] == "PRORES":
                        # A single movie has no per-frame files to count.
                        self.timing.observe(3, 0, self.frame_count)
                        self.message = "3/3 · Encoding ProRes"
                        self.progress = analysis.overall_progress(3)
                        redraw_area(self.area)
                        return
                    sequence = self.sequences[0]
                    kind = "alpha" if self.config["cache_format"] == "MATTE" else "cutout"
                    folder, extension = sequence.folder, sequence.extension
                    if not self.config.get("native_formats"):
                        folder = self.destination / "result" / f"baked-input_{kind}_exr"
                        extension = ".exr"
                    while (self.exported < self.frame_count and
                           (folder / f"{kind}_{self.exported:06d}{extension}").is_file()):
                        self.exported += 1
                    progress = (3, "Writing frames", self.exported, self.frame_count)
                elif not progress and self.timing.stage in (None, "loading", "preparing"):
                    self.message = torch_backend.preparation_message(data)
                    if self.feedback and self.feedback.attempt_start:
                        self.message = "2/3 · Retrying with fewer frames…"
                    if self.timing.stage == "loading" and b"RVM continuous prepass:" in data:
                        self.timing.observe("preparing", 0, 0)
            if progress is not None:
                step, label, current, total = progress
                self.timing.observe(step, current, total)
                self.progress = max(self.progress, analysis.overall_progress(step, current, total))
                self.message = f"{step}/3 · {label} {current}/{total}"
            redraw_area(self.area)
        except OSError:
            pass

    def finish(self, launch_failed=False):
        self.window_manager.event_timer_remove(self.timer)
        JOBS.pop(self.node_key, None)
        if self.runtime_lock:
            self.runtime_lock.close()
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
            strip = scene.sequence_editor.strips[self.config["strip"]] if self.config["context"] == "strip" else None
            cache.publish_sequences(node, self.sequences, self.start_frame, self.frame_count, strip)
            if self.feedback:
                self.feedback.update(self.log)
                node.node_tree["window_warning"] = self.feedback.hint_warning
            if self.show_time_estimate:
                cache.timing_history().record(self.timing_key, self.frame_count, self.timing)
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
                    image.users and image.filepath and cache.image_path(image).is_relative_to(self.destination)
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
        processes = _active_processes(self)
        backend = getattr(self, "backend_process", None)
        model_session.finish(backend or self.process, False)
        for process in processes:
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.report({"WARNING"}, f"Worker still stopping. Check {self.destination} for leftover files.")
        self.window_manager.event_timer_remove(self.timer)
        JOBS.pop(self.node_key, None)
        redraw_status()
        if self.runtime_lock:
            # Blender can discard this operator before a cancelled worker exits.
            lock = self.runtime_lock

            def release_when_stopped():
                if any(proc.poll() is None for proc in processes):
                    return 0.5
                lock.close()

            if release_when_stopped() is not None:
                bpy.app.timers.register(release_when_stopped, first_interval=0.5, persistent=True)
        if all(proc.poll() is not None for proc in processes):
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
    job_id: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        if self.job_id:
            # The status bar has no node editor context. Ignore stale clicks after a rerun.
            job = next((j for j in JOBS.values() if j.destination.name == self.job_id), None)
        else:
            node = get_node(context, self.node_name)
            job = JOBS.get(node_key(node)) if node else None
        if job and not job.cancelled:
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
        if not node or node_key(node) in JOBS or not cache.has_bake(node):
            return {"CANCELLED"}
        prefs = context.preferences.addons[ADDON_ID].preferences
        delete_cache = prefs.delete_cache_on_clear and not cache.cache_missing(node, context.scene.frame_current)
        if delete_cache and JOBS:
            self.report({"WARNING"}, ANALYSIS_BUSY_MESSAGE)
            return {"CANCELLED"}

        tree = node.node_tree
        directory = None
        if delete_cache:
            try:
                directory = cache.bake_cache_directory(tree)
            except (OSError, ValueError):
                pass
            if directory is None:
                self.report({"WARNING"}, "CorridorKey could not identify this bake's cache. Files were kept.")

        remove_range_playback(tree)
        cache.detach_sequences(tree)
        update_image_output(tree)
        node.status = ""
        node.last_job = ""
        if directory is not None:
            cache.delete_unused_cache(directory, self.report)
        return {"FINISHED"}



class CorridorKeyUseCurrentFrame(Operator):
    bl_idname = "node.corridorkey_use_current_frame"
    bl_label = "Use Current Frame"
    bl_description = "Set Hint Frame to the current timeline frame"
    bl_options = {"UNDO"}

    node_name: StringProperty()

    def execute(self, context):
        node = get_node(context, self.node_name)
        if not node or node_key(node) in JOBS or cache.has_bake(node):
            return {"CANCELLED"}
        node.hint_frame = context.scene.frame_current
        return {"FINISHED"}


CLASSES = (CorridorKeyUseCurrentFrame, CorridorKeyAnalyze, CorridorKeyCancel, CorridorKeyClearBake)
