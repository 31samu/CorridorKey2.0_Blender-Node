# SPDX-License-Identifier: GPL-3.0-or-later
"""Image-sequence publishing and safe bake-cache lookup and deletion."""

from functools import cache
import json
from pathlib import Path
import re
import shutil

import bpy

from . import analysis, setup_ui, torch_backend
from .node_tree import NODE_IDS, add_range_playback, update_image_output
from .sequences import KEYED_FRAMES, RAW_FOREGROUND, SEQUENCE_NODES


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


def use_matte_only(tree):
    # Keep the original sockets identifiable so Clear Bake can restore the graph.
    keyed = tree.nodes[KEYED_FRAMES]
    group = next(n for n in tree.nodes if n.type == "GROUP_INPUT")
    for original, replacement in (
        (keyed.outputs["Alpha"], keyed.outputs["Image"]),
        (tree.nodes[RAW_FOREGROUND].outputs["Image"], group.outputs["Image"]),
    ):
        route = tree.nodes.new("NodeReroute")
        route["matte_source"] = original.node.name
        tree.links.new(replacement, route.inputs[0])
        for link in list(original.links):
            tree.links.new(route.outputs[0], link.to_socket)
    tree["matte_only"] = True


def restore_color_sources(tree):
    if not tree.get("matte_only"):
        return
    for route in list(tree.nodes):
        name = route.get("matte_source")
        if name in SEQUENCE_NODES:
            original = tree.nodes[name].outputs["Alpha" if name == KEYED_FRAMES else "Image"]
            for link in list(route.outputs[0].links):
                tree.links.new(original, link.to_socket)
            tree.nodes.remove(route)
    del tree["matte_only"]


def publish_sequences(node, sequences, start_frame, frame_count, strip=None, *, preview=False):
    # Image and Raw Foreground share files but need separate Blender alpha modes.
    located = {}
    for sequence in sequences:
        key = sequence.folder, sequence.extension
        if key not in located:
            located[key] = sequence.locate(frame_count)
    images = {}
    try:
        for sequence in sequences:
            first_frame, offset = located[sequence.folder, sequence.extension]
            image = bpy.data.images.load(str(first_frame), check_existing=False)
            images[sequence.node_name] = image, offset
            if sequence.extension == ".mov":
                if image.source != "MOVIE" or image.frame_duration != frame_count or image.depth not in (32, 64, 128):
                    raise ValueError(f"Expected a {frame_count}-frame movie with alpha, got "
                                     f"{image.frame_duration} frames at {image.depth} bits per pixel.")
            else:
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
    if RAW_FOREGROUND not in images:
        use_matte_only(tree)
    if strip:
        tree["bake_strip"] = strip.name
        tree["bake_offset"] = start_frame - round(strip.content_start)
    update_image_output(tree)
    if preview:
        tree["preview"] = True
    elif node.custom_range:
        if strip:
            node.start_frame, node.bake_end = start_frame, start_frame + frame_count - 1
        add_range_playback(tree, start_frame, start_frame + frame_count - 1)



def strip_groups(scene):
    if scene.sequence_editor:
        for strip in scene.sequence_editor.strips:
            for modifier in strip.modifiers:
                if modifier.type == "COMPOSITOR" and modifier.node_group:
                    yield strip, modifier.node_group


def shared_strip_group(scene, group):
    return len({strip.name for strip, tree in strip_groups(scene) if tree == group}) > 1


@bpy.app.handlers.persistent
def sync_strip_bakes(scene, _depsgraph):
    # Image sequences and custom-range switches both evaluate in scene time.
    for strip, group in strip_groups(scene):
        for node in group.nodes:
            if node.bl_idname not in NODE_IDS:
                continue
            tree = node.node_tree
            if not tree or not tree.is_editable or "bake_offset" not in tree:
                continue
            if tree.get("bake_strip") != strip.name:
                if shared_strip_group(scene, group):
                    continue
                tree["bake_strip"] = strip.name
            first = round(strip.content_start) + tree["bake_offset"]
            keyed = tree.nodes.get(KEYED_FRAMES)
            if not keyed or keyed.frame_start == first:
                continue
            if tree.get("preview") or not node.custom_range:
                for name in SEQUENCE_NODES:
                    if source := tree.nodes.get(name):
                        source.frame_start = first
                continue
            # The Start Frame update also moves both playback sequences.
            node.start_frame = first
            node.bake_end = first + keyed.frame_duration - 1
            for compare in tree.nodes:
                if compare.bl_idname == "FunctionNodeCompare" and compare.get("corridorkey_range"):
                    compare.inputs["B"].default_value = (
                        first if compare.operation == "GREATER_EQUAL" else node.bake_end
                    )


def has_bake(node):
    return node.node_tree.nodes[KEYED_FRAMES].image is not None


def cache_missing(node, frame):
    # Check only the first and displayed frames, never scan a whole clip on redraw.
    for name in (KEYED_FRAMES,) if node.node_tree.get("matte_only") else SEQUENCE_NODES:
        source = node.node_tree.nodes[name]
        image = source.image
        if not image or not image.filepath:
            return True
        path = Path(bpy.path.abspath(image.filepath, library=image.library))
        if not path.is_file():
            return True
        if image.source == "MOVIE":
            continue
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
    result = keyed_path.parent if keyed_path.suffix == ".mov" else keyed_path.parent.parent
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
            if path.suffix == ".mov" and path.name != "baked-input_cutout.mov":
                return None
            if (name, path.parent, path.suffix) not in expected:
                return None
    return job


def detach_sequences(tree):
    restore_color_sources(tree)
    for key in ("bake_strip", "bake_offset", "window_warning", "preview"):
        if key in tree:
            del tree[key]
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

