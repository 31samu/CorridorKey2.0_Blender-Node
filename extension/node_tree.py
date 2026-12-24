# SPDX-License-Identifier: GPL-3.0-or-later
"""Internal compositor node-group builder and node inspection helpers."""

import bpy

from .runtime_target import BACKEND_NAME
from .sequences import KEYED_FRAMES, RAW_FOREGROUND

NODE_ID = "CompositorNodeCorridorKeyPyTorch"
LEGACY_NODE_ID = "CompositorNodeCorridorKeyMPS"
NODE_IDS = {NODE_ID, LEGACY_NODE_ID}
NODE_LABEL = f"CorridorKey2.0 ({BACKEND_NAME})"
INTERNAL_TREE_NAME = ".CorridorKey2.0"


def hide_internal_tree(tree):
    """Prefix the internal group name with a dot so Blender omits it from Group menus and search."""
    if tree and tree.is_editable and not tree.name.startswith("."):
        tree.name = "." + tree.name

RUNNING_STATUS = "Waiting for analysis result."
ANALYSIS_BUSY_MESSAGE = "Wait for analysis to finish."
MORE_OUTPUTS = ("Matte", RAW_FOREGROUND, "Edges")
ALPHA_HINT = "Alpha Hint"
HINT_CONFIDENCE = "Alpha Hint Confidence"
HINT_FRAMES = "Hint Frames"
HINT_FRAME = dict(
    name="Hint Frame", default=1, options=set(),
    description="Timeline frame to sample. Right-click the node and choose Use Current Frame to capture the playhead",
)
DESPILL_STRENGTH = "Despill Strength"
DESPILL_SCREEN = "Screen"
SCREEN_DIRECTIONS = {"Green": (-0.5, 1.0, -0.5), "Blue": (-0.5, -0.5, 1.0)}
DESPILL_DESCRIPTION = "Remove screen color from the keyed image. Adjust after analysis without rebaking"
FIRST_FRAME = "First Frame"
ALL_FRAMES = "All Frames"
CUSTOM_FRAME = "Custom Frame"
ANALYSIS_SETTINGS = "Analysis Settings"
HINT_FRAMES_DESCRIPTION = "Sample the hint at the start, on every frame, or at a specific timeline frame"
HINT_DESCRIPTION = "Rough alpha for the selected frame or every analyzed frame. A white overlay previews the hint."
DEFAULT_HINT_CONFIDENCE = 0.8
DEFAULT_DESPILL = 0.75
TIME_AWARENESS_ITEMS = (
    ("AUTO", "Fit to Memory", "Use the largest frame window estimated to fit available GPU memory at the current analysis resolution"),
    ("1", "Single Frame", "Use one frame per Stage 1 window"),
    ("4", "Four Frames", "Use four-frame Stage 1 windows with an adjustable overlap"),
    ("CUSTOM", "Custom", "Set the number of frames processed together in Stage 1"),
)
RESOLUTION = dict(
    name="Analysis Resolution", subtype="PERCENTAGE", default=100, min=1, max=100,
    description="Scale each dimension for inference. Lower values can lose fine detail. Output stays full size",
)


def resolution_preset(percent_attr):
    # Keep the saved percentage authoritative, including on pre-preset nodes.
    def get_preset(owner):
        percent = getattr(owner, percent_attr)
        return percent if not owner.custom_resolution and percent in (100, 50, 25) else 0

    def set_preset(owner, value):
        owner.custom_resolution = value == 0
        if value:
            setattr(owner, percent_attr, value)

    return dict(
        name="Analysis Resolution", description=RESOLUTION["description"],
        items=(
            ("100", "100%", "Analyze at input resolution", 100),
            ("50", "50%", "Halve each input dimension", 50),
            ("25", "25%", "Use a quarter of each input dimension", 25),
            ("CUSTOM", "Custom", "Set a percentage from 1 to 100", 0),
        ),
        get=get_preset, set=set_preset, options=set(),
    )


OVERLAP = dict(
    name="Temporal Overlap", subtype="PERCENTAGE", default=50, min=0, max=100,
    description="Frames shared by successive windows, rounded to whole frames. Windows advance at least one frame",
)
CARRY_HINT = dict(
    name="Carry Hint", default=True,
    description="Reuse predicted mattes in overlapping windows, replacing supplied hints on shared frames",
)
CARRY_CONFIDENCE = dict(
    name="Carry Hint Confidence", default=0.95, min=0.0, max=1.0,
    description="Trust in predicted mattes. Disable Carry Hint to preserve supplied hints",
)


OVERLAP_CONTROLS = (OVERLAP, CARRY_HINT, CARRY_CONFIDENCE)
OVERLAP_SETTINGS = "Overlap Settings"


def socket_property(spec):
    """Preserve pre-panel RNA values until the node has its new sockets."""
    def read(node, stored, is_set):
        socket = node.inputs.get(spec["name"])
        return socket.default_value if socket else stored

    def write(node, value, stored, is_set):
        socket = node.inputs.get(spec["name"])
        if socket:
            socket.default_value = value
        return value

    return dict(spec, get_transform=read, set_transform=write)


def add_overlap_panel(node):
    tree = node.node_tree
    if tree.interface.items_tree.get(OVERLAP["name"]):
        return
    settings = next((n for n in tree.nodes if n.label == ANALYSIS_SETTINGS), None)
    if not settings or not settings.inputs["X"].is_linked:
        return
    values = (node.overlap, node.carry_hint, node.carry_confidence)
    panel = tree.interface.new_panel("Overlap", default_closed=not node.show_overlap)
    for spec, kind, value in zip(OVERLAP_CONTROLS, ("Int", "Bool", "Float"), values, strict=True):
        socket = tree.interface.new_socket(name=spec["name"], in_out="INPUT", parent=panel,
                                           socket_type="NodeSocket" + kind, description=spec["description"])
        if kind != "Bool":
            socket.subtype = "PERCENTAGE" if kind == "Int" else "FACTOR"
            socket.min_value, socket.max_value = spec["min"], spec["max"]
        socket.default_value = spec["default"]
        node.inputs[spec["name"]].default_value = value

    # Route only applicable inputs into the existing private settings output.
    combine = tree.nodes.new("ShaderNodeCombineXYZ")
    combine.name = OVERLAP_SETTINGS
    mix = tree.nodes.new("ShaderNodeMath")
    mix.operation = "ADD"
    tree.links.new(settings.inputs["X"].links[0].from_socket, mix.inputs[0])
    tree.links.new(combine.outputs[0], mix.inputs[1])
    tree.links.new(mix.outputs[0], settings.inputs["X"])
    sync_overlap(node)


def overlap_enabled(node):
    frames = 0 if node.temporal == "AUTO" else int(time_awareness(node))
    carry = not frames or frames > window_stride(frames, node.overlap)
    return frames > 1, carry, carry and node.carry_hint


def sync_overlap(node):
    tree = node.node_tree
    combine = tree.nodes.get(OVERLAP_SETTINGS)
    if not combine or not tree.is_editable:
        return
    inputs = next(n.outputs for n in tree.nodes if n.type == "GROUP_INPUT")
    for spec, target, enabled in zip(OVERLAP_CONTROLS, combine.inputs, overlap_enabled(node), strict=True):
        if enabled and not target.is_linked:
            tree.links.new(inputs[spec["name"]], target)
        elif not enabled and target.is_linked:
            tree.links.remove(target.links[0])


def window_stride(frames, overlap):
    return max(1, frames - (frames * overlap + 50) // 100)


WINDOW_SIZE = dict(
    name="Window Size", default=4, min=1, max=80,
    description="Frames per Stage 1 window. Larger windows use more memory",
)
GARBAGE_MASK = "Garbage Mask"
PREVIEW_NODE = "Mask Preview"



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
        (HINT_FRAMES, None, HINT_FRAMES_DESCRIPTION),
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
    add_custom_hint(tree)
    links.new(group_input.outputs[HINT_FRAMES], menu.inputs["Menu"])
    menu.inputs["Menu"].default_value = FIRST_FRAME
    interface.items_tree[HINT_FRAMES].default_value = FIRST_FRAME
    settings = nodes.new("ShaderNodeCombineXYZ")
    settings.label = ANALYSIS_SETTINGS
    links.new(group_input.outputs[HINT_CONFIDENCE], settings.inputs["X"])
    links.new(menu.outputs[0], settings.inputs["Y"])
    links.new(settings.outputs[0], group_output.inputs[ANALYSIS_SETTINGS])


def add_custom_hint(tree):
    # Append without replacing existing menu identifiers or socket links.
    if tree.get("custom_hint_menu") or HINT_FRAMES not in tree.interface.items_tree:
        return
    for menu in tree.nodes:
        if menu.bl_idname == "GeometryNodeMenuSwitch" and FIRST_FRAME in menu.inputs:
            if CUSTOM_FRAME not in menu.inputs:
                menu.enum_items.new(CUSTOM_FRAME)
                menu.inputs[CUSTOM_FRAME].default_value = 2.0
            tree.interface.items_tree[HINT_FRAMES].description = HINT_FRAMES_DESCRIPTION
            if ALPHA_HINT in tree.interface.items_tree:
                tree.interface.items_tree[ALPHA_HINT].description = HINT_DESCRIPTION
            tree["custom_hint_menu"] = True
            return


def sync_hint_frame(node):
    tree = node.node_tree
    mode = node.inputs.get(HINT_FRAMES)
    if not mode:
        return
    add_custom_hint(tree)
    name = HINT_FRAME["name"]
    if name not in node.inputs:
        # Capture the 0.9.25 property before its getter switches to the socket.
        value = node.hint_frame
        panel = tree.interface.items_tree[HINT_FRAMES].parent
        socket = tree.interface.new_socket(name=name, in_out="INPUT", parent=panel,
                                           socket_type="NodeSocketInt", description=HINT_FRAME["description"])
        socket.default_value = HINT_FRAME["default"]
        node.inputs[name].default_value = value
        group = next(n for n in tree.nodes if n.type == "GROUP_INPUT")
        settings = next(n for n in tree.nodes if n.label == ANALYSIS_SETTINGS)
        tree.links.new(group.outputs[name], settings.inputs["Z"])
    node.inputs[name].hide = node.inputs[HINT_FRAMES].default_value != CUSTOM_FRAME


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


def source_node(node):
    link = image_input_link(node)
    if not link:
        return None
    source = link.from_node
    visited = set()
    while source.type == "REROUTE" and source not in visited:
        visited.add(source)
        link = next((link for link in source.inputs[0].links if link.is_valid and not link.is_muted), None)
        if link is None:
            return None
        source = link.from_node
    return source


def input_size(node, scene, strip):
    if strip:
        elements = getattr(strip, "elements", ())
        if elements and elements[0].orig_width and elements[0].orig_height:
            return elements[0].orig_width, elements[0].orig_height
        return scene.render.resolution_x, scene.render.resolution_y
    source = source_node(node)
    if source and source.bl_idname == "CompositorNodeImage" and source.image:
        width, height = source.image.size
        if width > 0 and height > 0:
            return width, height
    if source and source.bl_idname == "CompositorNodeMovieClip" and source.clip:
        width, height = source.clip.size
        if width > 0 and height > 0:
            return width, height
    return scene_size(scene)


def source_range(node, scene):
    strip, _ = strip_compositor(scene, node.id_data)
    if strip:
        return strip.left_handle, strip.right_handle - 1
    source = source_node(node)
    if source and source.bl_idname == "CompositorNodeImage" and source.image:
        first = source.frame_start
        duration = source.frame_duration if source.image.source in {"MOVIE", "SEQUENCE"} else 1
        return first, first + max(duration, 1) - 1
    return scene.frame_start, scene.frame_end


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



def get_node(context, name):
    tree = getattr(context.space_data, "edit_tree", None)
    node = tree.nodes.get(name) if tree else None
    return node if node and node.bl_idname in NODE_IDS else None

