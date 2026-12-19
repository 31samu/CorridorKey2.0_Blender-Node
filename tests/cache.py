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
    addon.publish_sequences(node, sequences, 11, 2)
    assert not addon.cache_missing(node, 12)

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
    assert call(text="Bake files missing", icon="ERROR") in layout.label.call_args_list
    operator = SimpleNamespace(node_name=node.name, report=print)
    with patch.object(addon.cache, "bake_cache_directory") as deletion_check:
        assert addon.CorridorKeyClearBake.execute(operator, context) == {"FINISHED"}
        deletion_check.assert_not_called()
    assert not addon.has_bake(node)

    node.node_tree.nodes[addon.KEYED_FRAMES].name = "Renamed"
    layout = Mock()
    addon.CorridorKeyNode.draw_buttons(node, context, layout)
    layout.label.assert_called_once_with(text="Missing internal nodes. Restore a backup.", icon="ERROR")
