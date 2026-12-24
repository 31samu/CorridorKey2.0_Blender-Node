# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake a compositor socket in a background copy of the project."""

import json
import math
from pathlib import Path
import subprocess
import sys

import bpy


def set_hint_format(settings):
    settings.file_format = "PNG"
    settings.color_mode = "RGB"
    settings.color_depth = "16"
    settings.display_settings.display_device = "sRGB"
    view = settings.view_settings
    view.view_transform = "Raw"
    view.look = "None"
    view.exposure = 0
    view.gamma = 1
    view.use_curve_mapping = False
    view.use_white_balance = False


def set_plate_format(settings, color_space):
    settings.file_format = "OPEN_EXR"
    settings.color_mode = "RGB"
    settings.color_depth = "32"
    settings.linear_colorspace_settings.name = color_space
    if settings.linear_colorspace_settings.name != color_space:
        raise ValueError(f"The color configuration must provide {color_space} for CorridorKey input.")


def add_file_output(tree, directory, save_as_render, socket, item_name):
    node = tree.nodes.new("CompositorNodeOutputFile")
    node.directory = str(directory)
    node.file_name = ""
    node.use_file_extension = True
    node.save_as_render = save_as_render
    node.format.media_type = "IMAGE"
    node.format.color_management = "OVERRIDE"
    item = node.file_output_items.new("RGBA", item_name)
    tree.links.new(socket, node.inputs[0])
    return node, item


def strip_output_curves(strip):
    """Find channels for transforms and blending applied after the modifier."""
    from bpy_extras.anim_utils import animdata_get_channelbag_for_assigned_slot

    animation = strip.id_data.animation_data
    if not animation:
        return []
    paths = {owner.path_from_id(name) for owner, names in (
        (strip.transform, ("rotation", "scale_x", "scale_y", "offset_x", "offset_y")),
        (strip.crop, ("min_x", "max_x", "min_y", "max_y")),
        (strip, ("blend_type", "blend_alpha", "use_flip_x", "use_flip_y")),
    ) for name in names}
    curves = list(animation.drivers)
    bag = animdata_get_channelbag_for_assigned_slot(animation)
    if bag:
        curves.extend(bag.fcurves)
    return [curve for curve in curves if curve.data_path in paths and not curve.mute]


def bake(config):
    # Factory startup loads add-on nodes as NodeUndefined, which outputs black.
    # Bind their saved trees without importing add-ons or running project scripts.
    for index, identifier in enumerate(config.get("custom_groups", ())):
        if bpy.types.Node.bl_rna_get_subclass_py(identifier) is None:
            group = type(f"BakeGroup{index}", (bpy.types.CompositorNodeCustomGroup,), {
                "bl_idname": identifier, "bl_label": "Baked Group",
            })
            bpy.utils.register_class(group)

    scene = bpy.data.scenes[config["scene"]]
    context = config["context"]
    render = scene.render

    # A bake should only write its own image sequence, even if the project
    # contains File Output nodes or has stamping enabled.
    for tree in bpy.data.node_groups:
        if tree.bl_idname == "CompositorNodeTree":
            for node in list(tree.nodes):
                if node.type == "OUTPUT_FILE":
                    tree.nodes.remove(node)

    if context == "strip":
        editor = scene.sequence_editor
        strip = editor.strips[config["strip"]]
        if hasattr(strip, "use_proxy"):
            strip.use_proxy = False
        elements = getattr(strip, "elements", ())
        if elements and elements[0].orig_width and elements[0].orig_height:
            render.resolution_x = elements[0].orig_width
            render.resolution_y = elements[0].orig_height
        render.resolution_percentage = 100
        render.pixel_aspect_x = render.pixel_aspect_y = 1
        for other_strip in editor.strips:
            other_strip.mute = other_strip != strip
        editor.channels[strip.channel].mute = False
        modifier = strip.modifiers[config["effect"]]
        for later in list(strip.modifiers)[list(strip.modifiers).index(modifier) + 1:]:
            strip.modifiers.remove(later)
        modifier.mute = False
        modifier.enable = True
        tree = modifier.node_group.copy()
        modifier.node_group = tree
        render.use_sequencer = True
    elif context == "effect":
        effects = list(scene.compositor_effects)
        index = config["effect"]
        effect = effects[index]
        for later in effects[index + 1:]:
            later.enable_for_render = False
        effect.enable_for_render = True
        tree = effect.node_group.copy()
        effect.node_group = tree
        render.use_sequencer = False
    else:
        raise ValueError(f"Unknown bake context: {context}")

    target = tree.nodes[config["node"]]
    source_node = tree.nodes[config["source_node"]]
    source = next(socket for socket in source_node.outputs if socket.identifier == config["source_socket"])
    output = next((node for node in tree.nodes if node.type == "GROUP_OUTPUT" and node.is_active_output), None)
    if output is None or not output.inputs or output.inputs[0].type != "RGBA":
        raise ValueError("The compositor tree needs an active Group Output with Image as its first socket.")
    image_input = output.inputs[0]
    tree.links.new(source, image_input)
    color_space = config["linear_color_space"]
    destination = Path(config["destination"])
    destination.mkdir()
    plate_item = None
    hint_output = hint_item = None
    if context != "strip":
        # File Output writes the connected socket's own domain without scaling
        # it to the scene canvas, while render resolution stays intact for
        # upstream Render Layers, Mask, or Render Size Scale nodes.
        plate_output, plate_item = add_file_output(tree, destination, False, source, "000000")
        set_plate_format(plate_output.format, color_space)
    hint = config.get("hint")
    if hint:
        hint_path = Path(hint["path"])
        hint_sequence = hint.get("every_frame", False)
        if hint_sequence:
            hint_path.mkdir()
        hint_node = tree.nodes[hint["node"]]
        hint_socket = next(socket for socket in hint_node.outputs if socket.identifier == hint["socket"])
        hint_value = tree.nodes.new("ShaderNodeMath")
        hint_value.operation = "MULTIPLY"
        hint_value.inputs[1].default_value = 1
        hint_value.use_clamp = True
        tree.links.new(hint_socket, hint_value.inputs[0])
        if context != "strip":
            # Sample the hint onto the plate's domain so constant values and
            # scene-sized masks match the baked frame dimensions.
            hint_domain = tree.nodes.new("CompositorNodeSetAlpha")
            hint_domain.inputs["Type"].default_value = "Replace Alpha"
            tree.links.new(source, hint_domain.inputs["Image"])
            tree.links.new(hint_value.outputs[0], hint_domain.inputs["Alpha"])
            hint_alpha = tree.nodes.new("CompositorNodeSeparateColor")
            tree.links.new(hint_domain.outputs["Image"], hint_alpha.inputs["Image"])
            hint_dir = hint_path if hint_sequence else hint_path.parent
            hint_name = "000000" if hint_sequence else hint_path.stem
            hint_output, hint_item = add_file_output(tree, hint_dir, True, hint_alpha.outputs["Alpha"], hint_name)
            set_hint_format(hint_output.format)
    tree.nodes.remove(target)

    if context != "strip" and scene.camera is None:
        camera = bpy.data.objects.new("Bake camera", bpy.data.cameras.new("Bake camera"))
        scene.collection.objects.link(camera)
        scene.camera = camera

    render.use_compositing = True
    render.use_border = False
    render.use_crop_to_border = False
    if context != "strip":
        render.resolution_x = config["width"]
        render.resolution_y = config["height"]
        render.resolution_percentage = 100
        render.pixel_aspect_x = render.pixel_aspect_y = 1
    render.use_stamp = False
    render.use_multiview = False
    render.dither_intensity = 0
    settings = render.image_settings
    # The project copy may be set to video, which only allows FFmpeg.
    settings.media_type = "IMAGE"
    settings.color_management = "OVERRIDE"
    set_plate_format(settings, color_space)

    first, last = config["first"], config["last"]
    quarter_turns = []
    output_curves = strip_output_curves(strip) if context == "strip" else []
    for index, frame in enumerate(range(first, last + 1)):
        scene.frame_set(frame)
        write_hint = bool(hint and (hint_sequence or index == hint.get("index", 0)))
        output_path = destination / f"{index:06d}.exr"
        if context == "strip":
            # Apply right-angle rotation before inference and undo it on the cutout.
            angle = strip.transform.rotation
            turns = round(angle / (math.pi / 2))
            quarter_turns.append(turns % 4 if math.isclose(angle, turns * math.pi / 2, abs_tol=1e-5) else 0)
            # render() re-evaluates animation after frame_set. Keep the plate
            # and hint unrotated until fit_frames applies the sampled rotation.
            for curve in output_curves:
                curve.mute = True
            strip.transform.scale_x = strip.transform.scale_y = 1
            strip.transform.offset_x = strip.transform.offset_y = strip.transform.rotation = 0
            strip.crop.min_x = strip.crop.max_x = strip.crop.min_y = strip.crop.max_y = 0
            # VSE applies these after the modifier during playback. Isolate
            # the modifier output even on frames with an animated fade.
            strip.blend_type = "REPLACE"
            strip.blend_alpha = 1.0
            strip.use_flip_x = strip.use_flip_y = False
            render.filepath = str(output_path)
            bpy.ops.render.render(write_still=True, scene=scene.name)
            if write_hint:
                matte_path = hint_path / f"{index:06d}.png" if hint_sequence else hint_path
                tree.links.new(hint_value.outputs[0], image_input)
                set_hint_format(settings)
                render.filepath = str(matte_path)
                bpy.ops.render.render(write_still=True, scene=scene.name)
                if not matte_path.is_file():
                    raise RuntimeError(f"Blender did not bake the matte hint for frame {frame}.")
                set_plate_format(settings, color_space)
                tree.links.new(source, image_input)
            strip.transform.rotation = angle
            for curve in output_curves:
                curve.mute = False
        else:
            plate_item.name = f"{index:06d}"
            if hint_output is not None:
                hint_output.mute = not write_hint
                if write_hint and hint_sequence:
                    hint_item.name = f"{index:06d}"
            bpy.ops.render.render(write_still=False, scene=scene.name)
            if write_hint:
                matte_path = hint_path / f"{index:06d}.png" if hint_sequence else hint_path
                if not matte_path.is_file():
                    raise RuntimeError(f"Blender did not bake the matte hint for frame {frame}.")
        if not output_path.is_file():
            raise RuntimeError(f"Blender did not bake frame {frame}.")
        print(f"Bake {index + 1}/{last - first + 1}", flush=True)

    if context == "strip":
        print(f"Preparing native strip frames ({render.resolution_x} x {render.resolution_y})", flush=True)
        extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        subprocess.run([
            config["python"], "-I", "-X", "utf8", str(Path(__file__).with_name("fit_bake.py")),
            str(destination), str(render.resolution_x), str(render.resolution_y),
            *([hint["path"], str(hint.get("index", 0))] if hint else []),
        ], input=json.dumps(quarter_turns), text=True, check=True, **extra)

    ready = config.get("bake_ready")
    if ready:
        ready_path = Path(ready)
        ready_path.parent.mkdir(parents=True, exist_ok=True)
        ready_path.touch()


if __name__ == "__main__":
    bake(json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8")))
