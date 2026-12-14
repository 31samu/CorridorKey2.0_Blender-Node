# SPDX-License-Identifier: GPL-3.0-or-later

from types import SimpleNamespace
from unittest.mock import Mock

import bpy


def new_node(addon):
    tree = bpy.data.node_groups.new("Keying", "CompositorNodeTree")
    source = tree.nodes.new("CompositorNodeImage")
    source.image = bpy.data.images.new("Plate", width=16, height=16)
    source.frame_start = 11
    node = tree.nodes.new(addon.NODE_ID)
    tree.links.new(source.outputs["Image"], node.inputs["Image"])
    return tree, source, node


def check_ranges(addon, root):
    tree, source, node = new_node(addon)
    scene = bpy.context.scene
    assert addon.analysis_range(node, scene) == (11, 11)
    source.image.source = "SEQUENCE"
    source.frame_duration = 5
    reroute = tree.nodes.new("NodeReroute")
    tree.links.new(source.outputs[0], reroute.inputs[0])
    tree.links.new(reroute.outputs[0], node.inputs["Image"])
    assert addon.analysis_range(node, scene) == (11, 15)
    node.range_mode = "CUSTOM"
    assert (node.start_frame, node.bake_end) == (11, 15)
    node.bake_end = 12
    source.frame_start = 21
    assert addon.analysis_range(node, scene) == (11, 12)
    node.range_mode = "AUTO"
    assert addon.analysis_range(node, scene) == (21, 25)


def check_copy(addon, root):
    tree, source, node = new_node(addon)
    duplicate = tree.copy().nodes[node.name]
    assert duplicate.node_tree != node.node_tree
    duplicate.node_tree.nodes[addon.KEYED_FRAMES].image = source.image
    assert addon.has_bake(duplicate) and not addon.has_bake(node)


def check_inputs(addon, root):
    tree, source, node = new_node(addon)

    def snapshot():
        return addon.analysis_inputs(node, bpy.context.scene, {"context": "effect"})

    before = snapshot()
    node.inputs[addon.GARBAGE_MASK].default_value = 0.25
    if hasattr(addon, "DESPILL_SCREEN"):
        node.inputs[addon.DESPILL_STRENGTH].default_value = 0.2
    assert snapshot() == before
    source.frame_offset += 1
    assert snapshot() != before
    before = snapshot()
    source.image = source.image.copy()
    assert snapshot() != before
    before = snapshot()
    tree.links.new(tree.nodes.new("CompositorNodeImage").outputs[0], node.inputs["Image"])
    assert snapshot() != before


def check_cancel(addon, root):
    _, _, node = new_node(addon)
    result = root / "result"
    result.mkdir()
    (result / "partial.png").touch()
    log = root / "analysis.log"
    log.touch()
    job = SimpleNamespace(node=node, node_pointer=node.as_pointer(), destination=root,
                          request_cancel=Mock(), process=Mock(), window_manager=Mock(),
                          timer=object(), report=Mock())
    job.process.poll.return_value = -9
    addon.JOBS[job.node_pointer] = job
    addon.sync_analysis_controls(node.node_tree, running=True)
    addon.CorridorKeyAnalyze.cancel(job, None)
    job.request_cancel.assert_called_once()
    job.window_manager.event_timer_remove.assert_called_once_with(job.timer)
    assert not addon.JOBS and not result.exists() and log.is_file()
    output = next(n for n in node.node_tree.nodes if n.type == "GROUP_OUTPUT")
    assert output.inputs[addon.ANALYSIS_SETTINGS].is_linked
