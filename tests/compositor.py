# SPDX-License-Identifier: GPL-3.0-or-later

from importlib import import_module
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import bpy

from nodes import new_node


def config_for(addon, node, root):
    context = SimpleNamespace(scene=bpy.context.scene, space_data=SimpleNamespace(node_tree=node.id_data))
    return addon.bake_config(context, node, root, (16, 16))


def check_custom_hint(addon, root):
    from extension import draw_hint_field_menu, hint_warning
    from extension.jobs import CorridorKeyUseCurrentFrame

    tree, source, node = new_node(addon)
    scene = bpy.context.scene
    scene.compositor_effects.new("Keying").node_group = tree
    tree.links.new(source.outputs["Alpha"], node.inputs[addon.ALPHA_HINT])
    node.inputs[addon.HINT_FRAMES].default_value = "Custom Frame"
    node.custom_range = True
    node.start_frame, node.bake_end = 11, 17
    scene.frame_set(15)
    context = SimpleNamespace(scene=scene, space_data=SimpleNamespace(edit_tree=tree, node_tree=tree))
    context.active_node = source
    menu = Mock()
    context.button_pointer = node.inputs[addon.HINT_CONFIDENCE]
    draw_hint_field_menu(menu, context)
    menu.layout.operator.assert_not_called()
    context.button_pointer = node.inputs["Hint Frame"]
    draw_hint_field_menu(menu, context)
    menu.layout.operator.assert_called_once_with(CorridorKeyUseCurrentFrame.bl_idname, icon="TIME")
    op = menu.layout.operator.return_value
    assert op.node_name == node.name
    assert CorridorKeyUseCurrentFrame.execute(op, context) == {"FINISHED"}
    scene.frame_set(12)
    config = config_for(addon, node, root)
    assert (config["first"], config["last"], config["hint"]["index"]) == (11, 17, 4)
    assert not config["hint"]["every_frame"]
    for mode, window, last in (("1", 1, 12), ("4", 4, 15), ("AUTO", 4, 15),
                               ("CUSTOM", 2, 13), ("CUSTOM", 8, 15)):
        node.temporal, node.window_size = mode, window
        preview = addon.bake_config(context, node, root, (16, 16), preview=True)
        assert (preview["first"], preview["last"], preview["hint"]["index"]) == (12, last, 0)
    scene.frame_set(16)
    assert addon.bake_config(context, node, root, (16, 16), preview=True)["last"] == 17
    scene.frame_set(12)
    assert (node.start_frame, node.bake_end, node.hint_frame) == (11, 17, 15)
    node.hint_frame = 18
    with TestCase().assertRaisesRegex(ValueError, "Hint Frame"):
        config_for(addon, node, root)
    node.inputs[addon.HINT_CONFIDENCE].default_value = 0
    assert "hint" not in config_for(addon, node, root)
    assert hint_warning(node, 11, 17) == "Hint ignored at zero confidence"
    node.inputs[addon.HINT_CONFIDENCE].default_value = 1
    node.hint_frame = 11
    assert config_for(addon, node, root)["hint"]["index"] == 0
    node.temporal = "AUTO"
    with patch.object(addon.runtime_target, "metal_working_set_gib", return_value=8):
        assert hint_warning(node, 11, 17) == "Hint likely affects one frame only"
        assert not hint_warning(node, 11, 11)
        node.inputs[addon.HINT_FRAMES].default_value = addon.ALL_FRAMES
        assert not hint_warning(node, 11, 17)
    node.inputs[addon.HINT_FRAMES].default_value = "Custom Frame"
    for limit in (None, 12, 24):
        with patch.object(addon.runtime_target, "metal_working_set_gib", return_value=limit):
            assert not hint_warning(node, 11, 17)
    node.temporal = "4"
    node.carry_hint = False
    assert hint_warning(node, 11, 17) == "Hint limited to first window"
    node.hint_frame = 14
    assert not hint_warning(node, 11, 17)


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


def check_upstream_groups(addon, root):
    # Use the registered legacy type as a stand-in for a separate add-on.
    first, source, before = new_node(addon)
    last, _, after = new_node(addon)
    upstream = bpy.data.node_groups.new("Upstream", "CompositorNodeTree")
    nested = bpy.data.node_groups.new("Nested", "CompositorNodeTree")
    nested.nodes.new(addon.LEGACY_NODE_ID)
    upstream.nodes.new("CompositorNodeGroup").node_tree = nested
    upstream.nodes.new("CompositorNodeGroup").node_tree = nested

    def check_stack(add_group):
        add_group("First").node_group = first
        add_group("Mask").node_group = upstream
        add_group("Last").node_group = last
        assert config_for(addon, before, root)["custom_groups"] == [addon.NODE_ID]
        expected = sorted([addon.NODE_ID, addon.LEGACY_NODE_ID])
        assert config_for(addon, after, root)["custom_groups"] == expected

    scene = bpy.context.scene
    check_stack(scene.compositor_effects.new)
    path = root / "plate.png"
    source.image.save(filepath=str(path))
    editor = scene.sequence_editor_create()
    strip = editor.strips.new_image("Plate", str(path), 1, 1)
    editor.active_strip = strip
    strip.modifiers.new("Color", "COLOR_BALANCE")
    check_stack(lambda name: strip.modifiers.new(name, "COMPOSITOR"))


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
    context = SimpleNamespace(scene=bpy.context.scene, space_data=SimpleNamespace(node_tree=node.id_data))
    checkout = addon.setup_runtime.backend_path(root)
    paths = (root / "py" / "python.exe", checkout, root / "ff" / "bin" / "ffmpeg.exe")
    prefs = SimpleNamespace(runtime_python="", runtime_checkout="", runtime_ffmpeg="",
                            cache_format="ZIP", exr_dtype="half", native_attention=False,
                            mps_optimized=False, keep_model_loaded=False)
    with (patch.object(addon.runtime_target, "TARGET", addon.runtime_target.CUDA),
          patch.object(addon.setup_ui, "managed_paths", return_value=paths),
          patch.object(addon.torch_backend, "validate_runtime")):
        cuda_cfg, cuda_cmd, _ = addon.prepare_analysis(context, node, prefs, root)
        assert cuda_cfg["context"] == "strip" and cuda_cfg["python"] == str(paths[0])
        assert any(arg.endswith("fit_bake.py") for arg in cuda_cmd) and "-X" in cuda_cmd
        prefs.keep_model_loaded = True
        warm_cfg, warm_cmd, _ = addon.prepare_analysis(context, node, prefs, root)
        assert warm_cfg["session"] == [str(paths[0]), str(checkout)]
        assert warm_cmd[0] == str(checkout / "infer.py")
    strip.right_handle = 25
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
        # Use a larger scene render size than the 16x16 plate to ensure baking
        # keeps the input's own domain instead of scaling it to the canvas.
        context = SimpleNamespace(scene=bpy.context.scene, space_data=SimpleNamespace(node_tree=node.id_data))
        config = addon.bake_config(context, node, root, (32, 24))
        assert not config["hint"]["every_frame"] and config["first"] == 11
        assert SavedMask.bl_idname in config["custom_groups"]
    finally:
        bpy.utils.unregister_class(SavedMask)
    config["linear_color_space"] = addon.torch_backend.LINEAR_COLOR_SPACE
    worker = import_module(addon.ADDON_ID + ".bake_input")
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
    plate = bpy.data.images.load(str(root / "baked-input" / "000000.exr"))
    assert plate.size[:] == (16, 16)
    assert plate.pixels[0] > 0.99 and max(plate.pixels[1:3]) < 0.01

    # Also verify upstream resized inputs, larger-than-canvas sources, and per-frame hints.
    effects[0].node_group = tree
    scale = tree.nodes.new("CompositorNodeScale")
    scale.inputs["Type"].default_value = "Absolute"
    scale.inputs["X"].default_value = 40
    scale.inputs["Y"].default_value = 28
    tree.links.new(source.outputs["Image"], scale.inputs["Image"])
    tree.links.new(scale.outputs["Image"], node.inputs["Image"])
    scene_mask = bpy.data.masks.new("SceneMask")
    mask_node = tree.nodes.new("CompositorNodeMask")
    mask_node.mask = scene_mask
    tree.links.new(mask_node.outputs["Mask"], node.inputs[addon.ALPHA_HINT])
    node.inputs[addon.HINT_FRAMES].default_value = addon.ALL_FRAMES
    node.custom_range = True
    node.start_frame, node.bake_end = 11, 12
    resized_root = root / "resized"
    resized_root.mkdir()
    resized_cfg = addon.bake_config(context, node, resized_root, (32, 24))
    resized_cfg["linear_color_space"] = addon.torch_backend.LINEAR_COLOR_SPACE
    worker.bake(resized_cfg)
    for index in range(2):
        frame = bpy.data.images.load(str(resized_root / "baked-input" / f"{index:06d}.exr"))
        matte = bpy.data.images.load(str(resized_root / "matte-hints" / f"{index:06d}.png"))
        assert frame.size[:] == (40, 28) and matte.size[:] == (40, 28)


def check_hint_render(addon, root):
    # Only the middle frame has a white hint. The timeline is offset from zero.
    tree, _, node = new_node(addon)
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    tree.links.new(node.outputs["Image"], tree.nodes.new("NodeGroupOutput").inputs["Image"])
    bpy.context.scene.compositor_effects.new("Keying").node_group = tree
    worker = import_module(addon.ADDON_ID + ".bake_input")
    animated = tree.nodes.new("ShaderNodeMath")
    for frame in (11, 12, 13):
        animated.inputs[0].default_value = float(frame == 12)
        animated.inputs[0].keyframe_insert("default_value", frame=frame)
    animated.inputs[1].default_value = 0
    tree.links.new(animated.outputs[0], node.inputs[addon.ALPHA_HINT])
    node.inputs[addon.HINT_FRAMES].default_value = "Custom Frame"
    node.custom_range = True
    node.start_frame, node.hint_frame, node.bake_end = 11, 12, 13
    custom = config_for(addon, node, root)
    custom["linear_color_space"] = addon.torch_backend.LINEAR_COLOR_SPACE
    worker.bake(custom)
    assert bpy.data.images.load(custom["hint"]["path"]).pixels[0] > 0.99


def check_strip_render(addon, root):
    tree, source, node = new_node(addon)
    # A single red corner makes both axes observable.
    source.image.pixels[:4] = (1, 0, 0, 1)
    path = root / "corner.png"
    source.image.save(filepath=str(path))
    tree.interface.new_socket(name="Image", in_out="INPUT", socket_type="NodeSocketColor")
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    tree.links.new(tree.nodes.new("NodeGroupInput").outputs[0], node.inputs["Image"])
    tree.links.new(node.outputs["Image"], tree.nodes.new("NodeGroupOutput").inputs[0])
    editor = bpy.context.scene.sequence_editor_create()
    strip = editor.strips.new_image("Corner", str(path), 1, 1)
    strip.elements.append(path.name)
    strip.right_handle = 3
    editor.active_strip = strip
    strip.modifiers.new("Keying", "COMPOSITOR").node_group = tree
    editor.channels[1].mute = True
    strip.use_flip_x = strip.use_flip_y = True
    strip.keyframe_insert("use_flip_x", frame=1)
    strip.blend_type = "MULTIPLY"
    for frame, alpha in [(1, 0.0), (2, 0.5)]:
        strip.blend_alpha = alpha
        strip.keyframe_insert("blend_alpha", frame=frame)
        strip.transform.rotation = 0 if frame == 1 else 1.57079633
        strip.transform.keyframe_insert("rotation", frame=frame)
    tree.links.new(source.outputs["Alpha"], node.inputs[addon.ALPHA_HINT])
    node.inputs[addon.HINT_FRAMES].default_value = "Custom Frame"
    node.hint_frame = 2
    config = config_for(addon, node, root)
    config["linear_color_space"] = addon.torch_backend.LINEAR_COLOR_SPACE
    worker = import_module(addon.ADDON_ID + ".bake_input")
    config["python"] = "unused"
    with patch.object(worker.subprocess, "run") as fit:
        worker.bake(config)
    assert fit.call_args.args[0][-2:] == [config["hint"]["path"], "1"]
    assert fit.call_args.kwargs["input"] == "[0, 1]"
    assert worker.strip_output_curves(strip)
    for index in range(2):
        plate = bpy.data.images.load(str(root / "baked-input" / f"{index:06d}.exr"))
        assert plate.pixels[0] > 0.99 and plate.pixels[-4] < 0.01

    strip.modifiers[0].node_group = tree
    sequences = addon.torch_backend.output_sequences(root / "result", "PNG")
    for folder in {seq.folder for seq in sequences}:
        folder.mkdir(parents=True)
        for index in range(2):
            source.image.pixels[:] = [1 - index, 0, index, 1] * 256
            source.image.save(filepath=str(folder / f"{index:06d}.png"))
    node.custom_range = True
    preview = addon.torch_backend.output_sequences(root / "preview", "PNG")
    for folder in {seq.folder for seq in preview}:
        folder.mkdir(parents=True)
        source.image.save(filepath=str(folder / "000000.png"))
    addon.publish_sequences(node, preview, 2, 1, strip, preview=True)
    scene = bpy.context.scene
    for frame in (2, 1):
        scene.frame_set(frame)
        scene.render.filepath = str(root / f"preview-{frame}.exr")
        bpy.ops.render.render(write_still=True)
        pixel = bpy.data.images.load(scene.render.filepath).pixels[:4]
        assert pixel[2] > 0.9 and pixel[0] < 0.1, pixel
    addon.cache.detach_sequences(node.node_tree)
    assert "preview" not in node.node_tree
    addon.publish_sequences(node, sequences, 1, 2, strip)
    editor.active_strip = None
    strip.content_start += 10
    bpy.context.view_layer.update()
    assert (node.start_frame, node.bake_end) == (11, 12)
    assert all(node.node_tree.nodes[seq.node_name].frame_start == 11 for seq in sequences)
    assert sorted(n.inputs["B"].default_value for n in node.node_tree.nodes
                  if n.bl_idname == "FunctionNodeCompare" and n.get("corridorkey_range")) == [11, 12]
    scene = bpy.context.scene
    for frame, channel in [(11, 0), (12, 2)]:
        scene.frame_set(frame)
        scene.render.filepath = str(root / f"moved-{frame}.exr")
        bpy.ops.render.render(write_still=True)
        pixel = bpy.data.images.load(scene.render.filepath).pixels[:4]
        assert pixel[channel] > 0.9 and pixel[2 - channel] < 0.1, pixel
    strip.left_handle = 12
    bpy.context.view_layer.update()
    assert node.node_tree.nodes[addon.KEYED_FRAMES].frame_start == 11

    assert not addon.cache.shared_strip_group(scene, tree)
    other = editor.strips.new_image("Other", str(path), 2, 20)
    other.modifiers.new("Shared", "COMPOSITOR").node_group = tree
    editor.active_strip = other
    assert addon.cache.shared_strip_group(scene, tree)
    bpy.context.view_layer.update()
    assert node.node_tree.nodes[addon.KEYED_FRAMES].frame_start == 11

    # An automatic bake follows its own strip even when another strip is active.
    independent = tree.copy()
    other.modifiers[0].node_group = independent
    other_node = independent.nodes[node.name]
    addon.cache.detach_sequences(other_node.node_tree)
    other_node.custom_range = False
    addon.publish_sequences(other_node, sequences, 20, 2, other)
    editor.active_strip = strip
    other.content_start += 5
    bpy.context.view_layer.update()
    assert all(other_node.node_tree.nodes[seq.node_name].frame_start == 25 for seq in sequences)
    assert node.node_tree.nodes[addon.KEYED_FRAMES].frame_start == 11
