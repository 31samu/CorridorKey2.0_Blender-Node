# SPDX-License-Identifier: GPL-3.0-or-later

from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import bpy


def check_cache(addon, root):
    tree = bpy.data.node_groups.new("Cache test", "CompositorNodeTree")
    tree.use_fake_user = True
    node = tree.nodes.new(addon.NODE_ID)
    node.name = "Key"
    assert node.inputs[addon.DESPILL_STRENGTH].hide
    result = root / "result"
    assert node.inputs[addon.DESPILL_SCREEN].hide
    sequences = addon.torch_backend.output_sequences(result, "PNG")

    frame = bpy.data.images.new("Plate", width=4, height=4)
    for folder in {seq.folder for seq in sequences}:
        folder.mkdir(parents=True)
        for index in range(2):
            frame.save(filepath=str(folder / f"{index:06d}.png"))
    bpy.data.images.remove(frame)
    with patch.object(type(sequences[0]), "locate", wraps=sequences[0].locate) as locate:
        addon.publish_sequences(node, sequences, 11, 2)
        locate.assert_called_once_with(2)
    images = [node.node_tree.nodes[seq.node_name].image for seq in sequences]
    assert images[0] != images[1] and [im.alpha_mode for im in images] == ["STRAIGHT", "NONE"]
    assert not addon.cache_missing(node, 12)

    node.node_tree["window_warning"] = (
        "Hint affects one frame only\nOne frame may exceed budget\nMemory budget below estimate"
    )
    project = str(root / "test.blend")
    name = tree.name
    bpy.ops.wm.save_as_mainfile(filepath=project)
    moved = result.rename(root / "moved")
    bpy.ops.wm.open_mainfile(filepath=project)
    tree = bpy.data.node_groups[name]
    node = tree.nodes["Key"]
    assert addon.has_bake(node) and addon.cache_missing(node, 11)
    moved.rename(result)
    assert not addon.cache_missing(node, 12)

    # A missing second frame should only warn when it is displayed.
    (sequences[-1].folder / "000001.png").unlink()
    assert not addon.cache_missing(node, 11)
    assert addon.cache_missing(node, 12)
    bpy.context.scene.frame_set(12)
    prefs = SimpleNamespace(delete_cache_on_clear=True)
    context = SimpleNamespace(
        scene=bpy.context.scene, space_data=SimpleNamespace(edit_tree=tree),
        preferences=SimpleNamespace(addons={addon.ADDON_ID: SimpleNamespace(preferences=prefs)}),
    )
    layout = Mock()
    addon.CorridorKeyNode.draw_buttons(node, context, layout)
    assert call(text="Hint affects one frame only", icon="INFO") in layout.label.call_args_list
    assert call(text="One frame may exceed budget", icon="INFO") not in layout.label.call_args_list
    assert call(text="Memory budget below estimate", icon="INFO") not in layout.label.call_args_list
    assert call(text="Bake files missing", icon="ERROR") in layout.label.call_args_list
    operator = SimpleNamespace(node_name=node.name, report=print)
    with patch.object(addon.cache, "bake_cache_directory") as deletion_check:
        assert addon.CorridorKeyClearBake.execute(operator, context) == {"FINISHED"}
        deletion_check.assert_not_called()
    assert not addon.has_bake(node)
    assert "window_warning" not in node.node_tree

    # A matte has no second image. Clearing it must restore both color sources.
    sequences = addon.torch_backend.output_sequences(result, "MATTE")
    folder = sequences[0].folder
    folder.mkdir()
    (folder / "alpha_000000.png").write_bytes((result / "baked-input_cutout_png/000000.png").read_bytes())
    node.custom_range = True
    addon.publish_sequences(node, sequences, 11, 1)
    assert not addon.cache_missing(node, 11)
    assert node.node_tree.nodes["Raw Foreground"].image is None
    assert node.node_tree.nodes[addon.KEYED_FRAMES].image.colorspace_settings.name == "Non-Color"
    bpy.ops.wm.save_as_mainfile(filepath=project)
    bpy.ops.wm.open_mainfile(filepath=project)
    tree = bpy.data.node_groups[name]
    node = tree.nodes["Key"]
    assert node.node_tree["matte_only"] and not addon.cache_missing(node, 11)
    context.scene = bpy.context.scene
    context.space_data.edit_tree = tree
    prefs.delete_cache_on_clear = False
    assert addon.CorridorKeyClearBake.execute(operator, context) == {"FINISHED"}
    assert not node.node_tree.get("matte_only")
    assert len(node.node_tree.nodes[addon.KEYED_FRAMES].outputs["Alpha"].links) == 2
    assert node.node_tree.nodes["Raw Foreground"].outputs["Image"].is_linked
    assert addon.analysis.cache_estimate(1, 16, 16, 0, matte_only=True) == 16 * 16 * 14

    node.node_tree.nodes[addon.KEYED_FRAMES].name = "Renamed"
    layout = Mock()
    addon.CorridorKeyNode.draw_buttons(node, context, layout)
    layout.label.assert_called_once_with(text="Missing internal nodes. Restore a backup.", icon="ERROR")


def check_prores(addon, root):
    import json
    import subprocess
    from unittest import TestCase

    job = root / ("a" * 32)
    result = job / "result"
    result.mkdir(parents=True)
    (job / "bake.json").write_text(json.dumps({
        "destination": str(job / "baked-input"), "cache_format": "PRORES",
    }))
    sequences = addon.torch_backend.output_sequences(result, "PRORES")
    movie = result / "baked-input_cutout.mov"
    with TestCase().assertRaises(ValueError):
        sequences[0].locate(2)
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "32x32",
        "-i", "-", "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le",
        "-alpha_bits", "16", str(movie),
    ], input=bytes([255, 0, 0, 128]) * 1024 + bytes([0, 0, 255, 64]) * 1024, check=True)

    tree = bpy.data.node_groups.new("Movie test", "CompositorNodeTree")
    tree.use_fake_user = True
    node = tree.nodes.new(addon.NODE_ID)
    node.name = "Key"
    with TestCase().assertRaises(ValueError):
        addon.publish_sequences(node, sequences, 11, 3)
    assert not addon.has_bake(node)
    addon.publish_sequences(node, sequences, 11, 2)
    project = str(root / "movie.blend")
    bpy.ops.wm.save_as_mainfile(filepath=project)
    bpy.ops.wm.open_mainfile(filepath=project)
    tree = bpy.data.node_groups["Movie test"]
    node = tree.nodes["Key"]
    assert addon.cache.bake_cache_directory(node.node_tree) == job.resolve()
    for seq in sequences:
        source = node.node_tree.nodes[seq.node_name]
        assert source.image.source == "MOVIE" and source.image.alpha_mode == seq.alpha_mode
        assert (source.frame_start, source.frame_duration, source.frame_offset) == (11, 2, 0)
    keyed = node.node_tree.nodes[addon.KEYED_FRAMES].image
    assert abs(keyed.pixels[3] - 0.5) < 0.01
    original = keyed.filepath
    keyed.filepath = str(result / "missing.mov")
    assert addon.cache_missing(node, 12) and addon.cache.bake_cache_directory(node.node_tree) is None
    keyed.filepath = original
    assert not addon.cache_missing(node, 12)
    prefs = SimpleNamespace(delete_cache_on_clear=True)
    context = SimpleNamespace(
        scene=bpy.context.scene, space_data=SimpleNamespace(edit_tree=tree),
        preferences=SimpleNamespace(addons={addon.ADDON_ID: SimpleNamespace(preferences=prefs)}),
    )
    operator = SimpleNamespace(node_name=node.name, report=print)
    assert addon.CorridorKeyClearBake.execute(operator, context) == {"FINISHED"}
    assert not addon.has_bake(node) and not job.exists()
