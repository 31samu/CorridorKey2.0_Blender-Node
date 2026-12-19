# SPDX-License-Identifier: GPL-3.0-or-later

from types import SimpleNamespace
from unittest.mock import Mock, patch

import bpy


def new_node(addon):
    tree = bpy.data.node_groups.new("Keying", "CompositorNodeTree")
    source = tree.nodes.new("CompositorNodeImage")
    source.image = bpy.data.images.new("Plate", width=16, height=16)
    source.frame_start = 11
    node = tree.nodes.new(addon.NODE_ID)
    tree.links.new(source.outputs["Image"], node.inputs["Image"])
    return tree, source, node


def check_defaults(addon, root):
    addons = bpy.context.preferences.addons
    entry = addons.new()
    entry.module = addon.ADDON_ID
    try:
        prefs = entry.preferences
        assert prefs.discard_inputs and not prefs.delete_cache_on_clear and not prefs.delete_cache_on_node_delete
        storage = root / "extension-storage"
        with (patch.object(addon.setup_ui, "runtime_root", return_value=storage / "runtime"),
              patch.object(addon.preferences, "bpy") as api):
            api.ops.wm.path_open.return_value = {"FINISHED"}
            assert bpy.ops.preferences.corridorkey_open_storage() == {"FINISHED"}
            api.ops.wm.path_open.assert_called_once_with(filepath=str(storage))
            assert storage.is_dir()
        assert not prefs.show_node_defaults and not prefs.default_custom_range
        assert not prefs.default_expand_outputs and not prefs.default_expand_hint
        scene = bpy.context.scene
        scene.frame_start, scene.frame_end = 13, 27
        tree, source, original = new_node(addon)
        assert original.node_tree["corridorkey_layout"] == 1
        assert original.temporal == "1"
        assert original.larger_batches == addon.runtime_target.is_mps()
        prefs.default_larger_batches = False
        prefs.default_temporal = "CUSTOM"
        prefs.default_window_size = 7
        prefs.default_custom_range = True
        prefs.default_expand_outputs = True
        prefs.default_despill_strength = 0.25
        prefs.default_hint_confidence = 0.75
        node = tree.nodes.new(addon.NODE_ID)
        assert not node.larger_batches
        assert node.temporal == "CUSTOM" and node.window_size == 7
        assert original.temporal == "1"
        assert original.larger_batches == addon.runtime_target.is_mps()
        assert node.custom_range and (node.start_frame, node.bake_end) == (13, 27)
        assert node.inputs[addon.DESPILL_STRENGTH].default_value == 0.25
        assert node.inputs[addon.HINT_CONFIDENCE].default_value == 0.75
        assert not original.custom_range and all(p.is_collapsed for p in original.panel_states)

        plate = root / "plate.png"
        source.image.save(filepath=str(plate))
        editor = scene.sequence_editor_create()
        strip = editor.strips.new_image("Plate", str(plate), 1, 21)
        strip.right_handle = 26
        strip.left_handle = 22
        editor.active_strip = strip
        strip.modifiers.new("Keying", "COMPOSITOR").node_group = tree
        prefs.default_expand_outputs = False
        prefs.default_expand_hint = True
        other = tree.nodes.new(addon.NODE_ID)
        assert (other.start_frame, other.bake_end) == (22, 25)
        assert [p.is_collapsed for p in other.panel_states] == [True, False]
        assert [p.is_collapsed for p in node.panel_states] == [False, True]
    finally:
        addons.remove(entry)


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
    node.custom_range = True
    assert (node.start_frame, node.bake_end) == (11, 15)
    node.bake_end = 12
    source.frame_start = 21
    assert addon.analysis_range(node, scene) == (11, 12)
    node.custom_range = False
    assert addon.analysis_range(node, scene) == (21, 25)


def check_copy(addon, root):
    tree, source, node = new_node(addon)
    # Reopening normalizes the internal graph to its one real user.
    tree.use_fake_user = True
    path = str(root / "copy.blend")
    name = node.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    tree = bpy.data.node_groups["Keying"]
    node = tree.nodes[name]
    source = node.inputs["Image"].links[0].from_node
    duplicate = tree.copy().nodes[name]
    duplicate.id_data.use_fake_user = True
    assert node.node_tree.users > 0
    assert duplicate.node_tree != node.node_tree
    duplicate.node_tree.nodes[addon.KEYED_FRAMES].image = source.image
    assert addon.has_bake(duplicate) and not addon.has_bake(node)
    copy_name = duplicate.id_data.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert bpy.data.node_groups["Keying"].nodes[name].node_tree
    assert addon.has_bake(bpy.data.node_groups[copy_name].nodes[name])


def check_inputs(addon, root):
    tree, source, node = new_node(addon)

    def snapshot():
        return addon.analysis_inputs(node, bpy.context.scene, {"context": "effect"})

    before = snapshot()
    node.inputs[addon.GARBAGE_MASK].default_value = 0.25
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
    key = addon.node_key(node)
    node.name = "Renamed Key"
    assert addon.node_key(node) == key and addon.find_node(key) == node
    job = SimpleNamespace(node_key=key, runtime_lock=Mock(), destination=root,
                          request_cancel=Mock(), process=Mock(), window_manager=Mock(),
                          timer=object(), report=Mock())
    job.process.poll.return_value = -9
    addon.JOBS[job.node_key] = job
    addon.sync_analysis_controls(node.node_tree, running=True)
    addon.CorridorKeyAnalyze.cancel(job, None)
    job.request_cancel.assert_called_once()
    job.runtime_lock.close.assert_called_once()
    job.window_manager.event_timer_remove.assert_called_once_with(job.timer)
    assert not addon.JOBS and not result.exists() and log.is_file()
    output = next(n for n in node.node_tree.nodes if n.type == "GROUP_OUTPUT")
    assert output.inputs[addon.ANALYSIS_SETTINGS].is_linked

    # Noisy logs without a window line must not reset progress back to loading once past prep.
    log.write_bytes(b"warning\n" * 100)
    progress_job = SimpleNamespace(
        log=log, baking=False, timing=addon.analysis.Timing(),
        progress=0.5, message="2/3 · Analyzing windows 2/4", area=None,
        exported=0, frame_count=4, config={"native_formats": True},
        sequences=addon.torch_backend.output_sequences(root / "result"),
        destination=root,
    )
    progress_job.timing.stage = 2
    addon.CorridorKeyAnalyze.read_progress(progress_job)
    assert progress_job.message == "2/3 · Analyzing windows 2/4"


def check_estimate(addon, root):
    analysis = addon.analysis
    key = ("test", 720)
    path = root / "timing.json"
    assert not addon.CorridorKeyPreferences.bl_rna.properties["show_time_estimate"].default
    assert not addon.CorridorKeyPreferences.bl_rna.properties["show_storage_estimate"].default
    history = analysis.TimingHistory(path)
    assert not path.exists()
    with patch.object(analysis.time, "monotonic", side_effect=[0, 2, 12, 20]):
        timing = analysis.Timing()
        timing.observe("loading", 0, 0)
        timing.observe(2, 1, 5)
        assert history.estimate(key, 5) is None
        history.record(key, 5, timing)
    history = analysis.TimingHistory(path)
    assert history.estimate(key, 5) == "20s"
    assert history.estimate(key, 30) == "1m 10s"
    assert history.estimate(("test", 1024), 5) is None
    with patch.object(analysis.time, "monotonic", return_value=25):
        for i in range(49):
            history.record((i,), 5, timing)
        history.record(key, 5, timing)
        history.record((49,), 5, timing)
        assert timing.label() == "Elapsed 25s"
        timing.observe(2, 3, 5)
        assert timing.label() == "Elapsed 25s · Stage ~13s left"
        timing.observe(3, 0, 5)
        assert timing.label() == "Elapsed 25s"
    history = analysis.TimingHistory(path)
    assert len(history.samples) == 50 and (0,) not in history.samples
    assert history.estimate(key, 5) == "25s"
    path.write_text("invalid")
    assert not analysis.TimingHistory(path).samples

    # Scene compositor estimates follow a directly linked image's size and fall back to render size.
    tree, source, node = new_node(addon)
    scene = bpy.context.scene
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    prefs = SimpleNamespace(cache_format="ZIP", exr_dtype="half", native_attention=False)
    _, direct_key = addon.analysis_cost(node, scene, prefs, 5, {})
    assert direct_key[:2] == (16, 16)
    reroute = tree.nodes.new("NodeReroute")
    tree.links.new(source.outputs["Image"], reroute.inputs[0])
    tree.links.new(reroute.outputs[0], node.inputs["Image"])
    _, reroute_key = addon.analysis_cost(node, scene, prefs, 5, {})
    assert reroute_key[:2] == (16, 16)
    scale = tree.nodes.new("CompositorNodeScale")
    tree.links.new(source.outputs["Image"], scale.inputs["Image"])
    tree.links.new(scale.outputs["Image"], node.inputs["Image"])
    _, scaled_key = addon.analysis_cost(node, scene, prefs, 5, {})
    assert scaled_key[:2] == (1920, 1080)


def check_release_after_job(addon, root):
    _, _, node = new_node(addon)
    scene = bpy.context.scene
    result = root / "result"
    result.mkdir()
    frame = result / "frame.exr"
    frame.touch()
    marker = root / "scratch" / "complete"
    marker.parent.mkdir()
    marker.touch()
    process = Mock(returncode=None)
    process.poll.return_value = None
    job = SimpleNamespace(
        process=process, completion=marker, cancelled=False, baking=False,
        window_manager=Mock(), timer=None, runtime_lock=None, area=None,
        node_key=addon.node_key(node), scene_uid=scene.session_uid, log=root / "analysis.log",
        config={"context": "effect"}, destination=root, discard_inputs=False,
        sequences=(), start_frame=1, frame_count=1, show_time_estimate=False, report=Mock(),
    )
    job.inputs_at_start = addon.analysis_inputs(node, scene, job.config)
    job.finish = addon.CorridorKeyAnalyze.finish.__get__(job)
    prefs = SimpleNamespace(keep_model_loaded=False)
    context = SimpleNamespace(preferences=SimpleNamespace(addons={addon.ADDON_ID: SimpleNamespace(preferences=prefs)}))

    def release(worker, keep):
        assert not keep
        worker.returncode = -9

    with (patch.object(addon.model_session, "finish", side_effect=release) as finish,
          patch.object(addon.cache, "publish_sequences") as publish):
        assert addon.CorridorKeyAnalyze.modal(job, context, SimpleNamespace(type="TIMER")) == {"FINISHED"}
        publish.assert_called_once()
        finish.assert_called_once()
    assert frame.is_file() and not marker.exists()
