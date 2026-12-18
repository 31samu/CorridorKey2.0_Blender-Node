# SPDX-License-Identifier: GPL-3.0-or-later
"""Image-sequence publishing and safe bake-cache lookup and deletion."""

from functools import cache
import json
from pathlib import Path
import re
import shutil

import bpy

from . import analysis, setup_ui, torch_backend
from .node_tree import add_range_playback, update_image_output
from .sequences import KEYED_FRAMES, SEQUENCE_NODES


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

