# SPDX-License-Identifier: GPL-3.0-or-later

from importlib import import_module
from types import SimpleNamespace
from unittest import TestCase

import bpy

from nodes import new_node


def config_for(addon, node, root):
    context = SimpleNamespace(scene=bpy.context.scene, space_data=SimpleNamespace(node_tree=node.id_data))
    return addon.bake_config(context, node, root, (16, 16))


def check_effects(addon, root):
    tree, _, node = new_node(addon)
    effects = bpy.context.scene.compositor_effects
    with TestCase().assertRaisesRegex(ValueError, "scene compositor"):
        config_for(addon, node, root)
    effects.new("Target").node_group = tree
    config = config_for(addon, node, root)
    assert (config["context"], config["effect"]) == ("effect", 0)
    other, _, second = new_node(addon)
    effects.new("Second").node_group = other
    effects.active = effects[0]
    assert config_for(addon, second, root)["effect"] == 1
    effects.active = effects[1]
    assert config_for(addon, node, root)["effect"] == 0


def check_strip(addon, root):
    tree, source, node = new_node(addon)
    path = root / "plate.png"
    source.image.save(filepath=str(path))
    editor = bpy.context.scene.sequence_editor_create()
    strip = editor.strips.new_image("Plate", str(path), 1, 21)
    strip.right_handle = 26
    strip.left_handle = 22
    editor.active_strip = strip
    modifier = strip.modifiers.new("Keying", "COMPOSITOR")
    modifier.node_group = tree
    config = config_for(addon, node, root)
    assert (config["context"], config["strip"], config["effect"]) == ("strip", strip.name, modifier.name)
    assert (config["first"], config["last"]) == (22, 25)
    before = addon.analysis_inputs(node, bpy.context.scene, config)
    strip.right_handle = 25
    assert addon.analysis_inputs(node, bpy.context.scene, config) != before
    node.custom_range = True
    node.bake_end = 25
    with TestCase().assertRaisesRegex(ValueError, "inside the selected strip"):
        config_for(addon, node, root)


def check_render(addon, root):
    # Exercise the actual bake worker in this disposable scene without a model.
    tree, source, node = new_node(addon)
    source.image.generated_color = (1, 0, 0, 1)
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    tree.links.new(node.outputs["Image"], tree.nodes.new("NodeGroupOutput").inputs["Image"])
    effects = bpy.context.scene.compositor_effects
    effects.new("Target").node_group = tree
    effects.new("Later").node_group = tree.copy()
    effects.active = effects[1]
    # Simulate an upstream mask add-on missing from the factory-startup worker.
    class SavedMask(bpy.types.CompositorNodeCustomGroup):
        bl_idname = "CompositorNodeTestSavedMask"
        bl_label = "Test Mask"

    bpy.utils.register_class(SavedMask)
    try:
        mask = tree.nodes.new(SavedMask.bl_idname)
        group = bpy.data.node_groups.new("Saved Mask", "CompositorNodeTree")
        group.interface.new_socket(name="Matte", in_out="OUTPUT", socket_type="NodeSocketFloat")
        group.nodes.new("NodeGroupOutput").inputs["Matte"].default_value = 1.0
        mask.node_tree = group
        tree.links.new(mask.outputs["Matte"], node.inputs[addon.ALPHA_HINT])
        config = config_for(addon, node, root)
        assert not config["hint"]["every_frame"] and config["first"] == 11
        assert SavedMask.bl_idname in config["custom_groups"]
    finally:
        bpy.utils.unregister_class(SavedMask)
    if hasattr(addon, "torch_backend"):
        config["linear_color_space"] = addon.torch_backend.LINEAR_COLOR_SPACE
    worker = import_module(addon.__name__ + ".bake_input")
    try:
        worker.bake(config)
        hint = bpy.data.images.load(str(root / "matte-hint.png"))
        assert hint.size[:] == (16, 16) and hint.pixels[0] > 0.99
    finally:
        restored = bpy.types.Node.bl_rna_get_subclass_py("CompositorNodeTestSavedMask")
        if restored:
            bpy.utils.unregister_class(restored)
    assert effects[0].node_group != tree and not effects[1].enable_for_render
    assert tree.nodes.get(node.name) and not effects[0].node_group.nodes.get(node.name)
    suffix = "exr" if hasattr(addon, "torch_backend") else "png"
    plate = bpy.data.images.load(str(root / "baked-input" / f"000000.{suffix}"))
    assert plate.size[:] == (16, 16)
    assert plate.pixels[0] > 0.99 and max(plate.pixels[1:3]) < 0.01
