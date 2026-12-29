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


def check_hint_upgrade(addon, root):
    # Recreate the two-choice menu and missing frame socket from 0.9.23.
    tree, source, node = new_node(addon)
    tree.use_fake_user = True
    tree.links.new(source.outputs["Alpha"], node.inputs[addon.ALPHA_HINT])
    group = node.node_tree
    group.interface.remove(group.interface.items_tree["Hint Frame"])
    menu = next(n for n in group.nodes if n.bl_idname == "GeometryNodeMenuSwitch" and "First Frame" in n.inputs)
    menu.enum_items.remove(menu.enum_items[-1])
    node.inputs[addon.HINT_FRAMES].default_value = "All Frames"
    node.overlap = 35
    path = str(root / "hint.blend")
    for _ in range(2):
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        node = next(n for n in bpy.data.node_groups["Keying"].nodes if n.bl_idname == addon.NODE_ID)
        assert node.inputs[addon.HINT_FRAMES].default_value == "All Frames"
        assert node.inputs[addon.ALPHA_HINT].is_linked and node.overlap == 35
        assert node.inputs["Hint Frame"].hide
        assert sum(socket.name == "Hint Frame" for socket in node.inputs) == 1
    node.inputs[addon.HINT_FRAMES].default_value = "Custom Frame"
    assert node.inputs[addon.HINT_FRAMES].default_value == "Custom Frame"


def check_overlap(addon, root):
    from extension import refresh_node_controls
    # Simulate updating the extension with a pre-panel node already on screen.
    with patch("extension.add_overlap_panel"):
        tree, _, node = new_node(addon)
    assert len(node.panel_states) == 2
    hint_panel = node.node_tree.interface.items_tree["Alpha Hint Settings"]
    assert [item.name for item in hint_panel.interface_items][-2:] == ["Hint Frames", "Hint Frame"]
    node.show_overlap = True
    node.overlap = 35
    node.carry_confidence = 0.75
    tree.links.remove(node.inputs["Image"].links[0])
    addon.CorridorKeyNode.draw_buttons(node, bpy.context, Mock())
    refresh_node_controls()
    assert len(node.panel_states) == 3 and not node.panel_states[-1].is_collapsed
    assert node.overlap == 35 and node.carry_confidence == 0.75
    for mode in ("Custom Frame", "All Frames", "First Frame", "Custom Frame"):
        node.inputs[addon.HINT_FRAMES].default_value = mode
        layout = Mock()
        addon.CorridorKeyNode.draw_buttons(node, bpy.context, layout)
        refresh_node_controls()
        assert node.inputs["Hint Frame"].hide
        row = layout.column.return_value.row.return_value
        if mode == "Custom Frame":
            row.prop.assert_called_once_with(node, "hint_frame")
            row.operator.assert_called_once_with("node.corridorkey_use_current_frame", text="", icon="TIME")
            assert row.operator.return_value.node_name == node.name
        else:
            row.operator.assert_not_called()
    assert not node.inputs["Hint Frame"].is_inactive
    node.inputs["Hint Frame"].default_value = 47
    assert node.hint_frame == 47

    tree, _, node = new_node(addon)
    tree.links.remove(node.inputs["Image"].links[0])
    panels = [item for item in node.node_tree.interface.items_tree if item.item_type == "PANEL"]
    assert [panel.name for panel in panels] == ["Additional Outputs", "Alpha Hint Settings", "Overlap"]
    names = ["Temporal Overlap", "Carry Hint", "Carry Hint Confidence"]
    assert [item.name for item in panels[-1].interface_items] == names
    node.panel_states[-1].is_collapsed = False
    for mode, overlap, carry, expected in (
        ("1", 50, True, (False, False, False)),
        ("4", 50, True, (True, True, True)),
        ("4", 0, True, (True, False, False)),
        ("CUSTOM", 50, False, (True, True, False)),
        ("AUTO", 50, True, (False, True, True)),
    ):
        node.temporal = mode
        node.inputs[names[0]].default_value = overlap
        node.inputs[names[1]].default_value = carry
        addon.CorridorKeyNode.draw_buttons(node, bpy.context, Mock())
        refresh_node_controls()
        assert (node.overlap, node.carry_hint) == (overlap, carry)
        assert all(not node.inputs[name].hide for name in names)
        assert tuple(not node.inputs[name].is_inactive for name in names) == expected
    addon.sync_analysis_controls(node.node_tree, running=True)
    assert all(node.inputs[name].is_inactive for name in names)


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
        assert original.temporal == "1"
        assert not hasattr(original, "larger_batches")
        assert prefs.default_larger_batches == addon.runtime_target.is_mps()
        prefs.default_larger_batches = False
        prefs.default_temporal = "CUSTOM"
        prefs.default_window_size = 7
        assert original.resolution_preset == prefs.default_resolution_preset == "100"
        for owner, prop in ((original, "resolution_preset"), (prefs, "default_resolution_preset")):
            items = owner.bl_rna.properties[prop].enum_items
            assert [item.name for item in items] == ["100%", "50%", "25%", "Custom"]
        prefs.default_resolution_preset = "25"
        assert prefs.default_resolution_percent == 25
        prefs.default_resolution_percent = 1
        assert prefs.default_resolution_percent == 1 and prefs.default_resolution_preset == "CUSTOM"
        prefs.default_resolution_percent = 75
        assert prefs.default_resolution_preset == "CUSTOM"
        prefs.default_overlap = 30
        prefs.default_carry_hint = False
        prefs.default_carry_confidence = 0.5
        prefs.default_custom_range = True
        prefs.default_expand_outputs = True
        prefs.default_despill_strength = 0.25
        prefs.default_hint_confidence = 0.75
        node = tree.nodes.new(addon.NODE_ID)
        assert (original.resolution_percent, original.overlap, original.carry_hint) == (100, 50, True)
        assert (node.resolution_percent, node.overlap, node.carry_hint, node.carry_confidence) == (75, 30, False, 0.5)
        assert node.resolution_preset == "CUSTOM"
        node.resolution_preset = "50"
        assert addon.inference_options(node, prefs, None, root)["model_scale"] == 0.5
        node.resolution_preset = "CUSTOM"
        assert node.resolution_percent == 50 and node.resolution_preset == "CUSTOM"
        node.resolution_percent = 1
        assert addon.inference_options(node, prefs, None, root)["model_scale"] == 0.01
        node.resolution_percent = 75
        assert not addon.inference_options(node, prefs, None, root)["larger_batches"]
        assert node.temporal == "CUSTOM" and node.window_size == 7
        assert original.temporal == "1"
        assert not addon.inference_options(original, prefs, None, root)["larger_batches"]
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
        prefs.default_expand_overlap = True
        other = tree.nodes.new(addon.NODE_ID)
        assert (other.start_frame, other.bake_end) == (22, 25)
        assert [p.is_collapsed for p in other.panel_states] == [True, False, False]
        assert [p.is_collapsed for p in node.panel_states] == [False, True, True]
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


def check_snapshot_bake(addon, root):
    tree, source, node = new_node(addon)
    scene = bpy.context.scene
    sequences = addon.torch_backend.output_sequences(root / "result", "PNG")
    folder = sequences[0].folder
    folder.mkdir(parents=True)
    for index in range(3):
        source.image.save(filepath=str(folder / f"{index:06d}.png"))
    editor = scene.sequence_editor_create()
    strip = editor.strips.new_image("Plate", str(folder / "000000.png"), 1, 10)
    strip.right_handle = 16
    strip.modifiers.new("Keying", "COMPOSITOR").node_group = tree
    node.custom_range = True
    node.start_frame, node.bake_end = 11, 13
    job = SimpleNamespace(
        process=Mock(returncode=0), cancelled=False, window_manager=Mock(), timer=None,
        runtime_lock=None, area=None, node_key=addon.node_key(node), scene_uid=scene.session_uid,
        config={"context": "strip", "strip": strip.name}, strip_pointer=strip.as_pointer(),
        strip_offset=1, destination=root, discard_inputs=False, sequences=sequences,
        start_frame=11, frame_count=3, show_time_estimate=False, feedback=None, report=Mock(),
    )
    tree.links.remove(node.inputs["Image"].links[0])
    node.resolution_percent = 50
    strip.name = "Renamed"
    strip.content_start += 7
    editor.active_strip = None
    assert addon.CorridorKeyAnalyze.finish(job) == {"FINISHED"}
    job.report.assert_not_called()
    assert addon.has_bake(node) and not node.status
    assert (node.start_frame, node.bake_end) == (18, 20)
    assert node.node_tree["bake_strip"] == strip.name and node.node_tree["bake_offset"] == 1
    assert all(node.node_tree.nodes[seq.node_name].frame_start == 18 for seq in sequences)


def check_analysis_status(addon, root):
    from extension.jobs import draw_analysis_status

    header = Mock()
    draw_analysis_status(header, bpy.context)
    header.layout.row.assert_not_called()
    job = SimpleNamespace(destination=root, cancelled=False, request_cancel=Mock(),
                          message="2/3 · Loading model…", progress=0.1, timing=addon.analysis.Timing())
    addon.JOBS[1] = job
    try:
        row = header.layout.row.return_value
        draw_analysis_status(header, bpy.context)
        row.row.return_value.progress.assert_called_once_with(factor=0.1, type="BAR", text="10%")
        row.reset_mock()
        job.message = "2/3 · Analyzing windows 6/10"
        job.progress = addon.analysis.overall_progress(2, 6, 10)
        job.timing.remaining = 84
        draw_analysis_status(header, bpy.context)
        row.row.return_value.progress.assert_called_once_with(factor=0.58, type="BAR", text="58%")
        row.label.assert_any_call(text="Stage ~1m 24s left")
        cancel = bpy.ops.node.corridorkey_pytorch_cancel
        assert cancel(job_id="previous-job") == {'CANCELLED'}
        job.request_cancel.assert_not_called()
        assert cancel(job_id=row.operator.return_value.job_id) == {'FINISHED'}
        job.request_cancel.assert_called_once()
        job.cancelled = True
        row.reset_mock()
        draw_analysis_status(header, bpy.context)
        row.operator.assert_not_called()
    finally:
        addon.JOBS.clear()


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
        log=log, baking=False, feedback=None, timing=addon.analysis.Timing(),
        progress=0.5, message="2/3 · Analyzing windows 2/4", area=None,
        exported=0, frame_count=4, config={"native_formats": True},
        sequences=addon.torch_backend.output_sequences(root / "result"),
        destination=root,
    )
    progress_job.timing.stage = 2
    addon.CorridorKeyAnalyze.read_progress(progress_job)
    assert progress_job.message == "2/3 · Analyzing windows 2/4"
    assert progress_job.progress == 0.5
    log.write_bytes(b"  window 1/4 [")
    addon.CorridorKeyAnalyze.read_progress(progress_job)
    assert progress_job.progress == 0.5
    log.write_bytes(b"  window 4/4 [")
    progress_job.config["cache_format"] = "PRORES"
    addon.CorridorKeyAnalyze.read_progress(progress_job)
    assert progress_job.progress == 0.9
    progress = addon.analysis.overall_progress
    assert progress(1, 1, 2) == 0.05
    assert progress(1, 2, 2) == progress(2) == 0.1
    assert progress(2, 4, 4) == progress(3) == 0.9
    assert progress(3, 2, 4) == 0.95
    assert progress(3, 4, 4) == 1.0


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
    job.feedback = addon.torch_backend.WindowFeedback(dict(first=1, last=2, carry_hint=True, hint=dict(every_frame=False)))
    job.log.write_bytes(b"Auto VRAM: 3.0 GB available at 512x256 -> hann_chunk=1, hann_stride=1, low_vram=True\n"
                        b"[WARNING] Even a single-frame window may not fit this GPU at this resolution.\n")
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
    assert job.feedback.memory_warning
    assert node.node_tree["window_warning"] == "Hint affects one frame only"
    assert frame.is_file() and not marker.exists()


def check_register_rollback(addon, root):
    import extension

    # A leftover node class from this same extension should not blame the old MPS extension.
    try:
        addon.register()
        assert False, "expected RuntimeError when already registered"
    except RuntimeError as error:
        assert "partially registered" in str(error)

    addon.unregister()
    try:
        # A legacy node class from another module still reports the old MPS extension.
        class OldMPSNode(bpy.types.CompositorNodeCustomGroup):
            bl_idname = addon.LEGACY_NODE_ID
            bl_label = "Old MPS"

        bpy.utils.register_class(OldMPSNode)
        try:
            try:
                addon.register()
                assert False, "expected RuntimeError for foreign legacy node"
            except RuntimeError as error:
                assert "old CorridorKey MPS extension" in str(error)
        finally:
            bpy.utils.unregister_class(OldMPSNode)

        # Failing partway through CLASSES rolls back only the classes already registered.
        real_register = bpy.utils.register_class
        fail_on = extension.CLASSES[-1]

        def fail_last(cls):
            if cls is fail_on:
                raise RuntimeError("class failed")
            real_register(cls)

        with patch.object(bpy.utils, "register_class", side_effect=fail_last):
            try:
                addon.register()
                assert False, "expected RuntimeError from failing class"
            except RuntimeError as error:
                assert str(error) == "class failed"

        assert bpy.types.Node.bl_rna_get_subclass_py(addon.LEGACY_NODE_ID) is None
        assert bpy.types.Node.bl_rna_get_subclass_py(addon.NODE_ID) is None

        # Failing after classes and early hooks are registered rolls everything back cleanly.
        fake_bpy = SimpleNamespace(
            types=bpy.types,
            utils=bpy.utils,
            app=SimpleNamespace(handlers=SimpleNamespace(
                load_post=bpy.app.handlers.load_post,
                depsgraph_update_pre=Mock(append=Mock(side_effect=RuntimeError("hook failed"))),
            )),
        )
        with patch.object(extension, "bpy", fake_bpy):
            try:
                addon.register()
                assert False, "expected RuntimeError from failing hook"
            except RuntimeError as error:
                assert str(error) == "hook failed"

        assert bpy.types.Node.bl_rna_get_subclass_py(addon.LEGACY_NODE_ID) is None
        assert bpy.types.Node.bl_rna_get_subclass_py(addon.NODE_ID) is None
        assert extension.restore_node_state not in bpy.app.handlers.load_post
        assert extension.draw_keying_menu not in bpy.types.NODE_MT_category_compositor_keying._dyn_ui_initialize()
    finally:
        addon.register()


def check_hidden_group(addon, root):
    from bl_ui import node_add_menu
    from extension import refresh_node_controls

    def listed_groups(edit_tree):
        shown = []
        layout = Mock()
        with (patch.object(node_add_menu.NodeMenu, "draw_group", classmethod(lambda cls, ctx, lay, grp: shown.append(grp.name))),
              patch.object(node_add_menu.NodeMenu, "draw_menu", classmethod(lambda cls, ctx, lay, path="": None)),
              patch.object(node_add_menu.NodeMenu, "new_empty_group", classmethod(lambda cls, lay: None)),
              patch.object(node_add_menu.NodeMenu, "node_operator", classmethod(lambda cls, lay, *a, **kw: None))):
            context = SimpleNamespace(space_data=SimpleNamespace(edit_tree=edit_tree), blend_data=bpy.data)
            node_add_menu.NodeMenu.draw_group_menu(context, layout)
        return shown

    tree, _, node = new_node(addon)
    tree.use_fake_user = True
    user_group = bpy.data.node_groups.new("UserGroup", "CompositorNodeTree")
    user_group.use_fake_user = True

    assert node.node_tree.name.startswith(".")
    assert listed_groups(tree) == ["UserGroup"]

    # Simulate updating the extension while an older unhidden node is already on screen.
    node.node_tree.name = "CorridorKey2.0"
    tree.links.remove(node.inputs["Image"].links[0])
    addon.CorridorKeyNode.draw_buttons(node, bpy.context, Mock())
    refresh_node_controls()
    assert node.node_tree.name.startswith(".")
    assert listed_groups(tree) == ["UserGroup"]

    # Copying an unhidden legacy node tree also hides the duplicate's tree.
    node.node_tree.name = "CorridorKey2.0"
    duplicate = tree.copy().nodes[node.name]
    assert duplicate.node_tree.name.startswith(".")

    # Opening an older project hides CorridorKey's internal tree and leaves user groups alone.
    node.node_tree.name = "CorridorKey2.0"
    name = node.name
    path = str(root / "legacy_group.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    reopened_tree = bpy.data.node_groups["Keying"]
    reopened_node = reopened_tree.nodes[name]
    assert reopened_node.node_tree.name.startswith(".")
    assert "UserGroup" in bpy.data.node_groups
    assert listed_groups(reopened_tree) == ["UserGroup"]


def check_overlap_startup(addon, root):
    from extension import jobs

    event = SimpleNamespace(type="TIMER")

    def make_job(bake_rc=0, backend_rc=None):
        bake_proc = Mock()
        bake_proc.poll.return_value = bake_rc
        bake_proc.returncode = bake_rc
        backend_proc = Mock()
        backend_proc.poll.return_value = backend_rc
        backend_proc.returncode = backend_rc
        ready = root / "scratch" / "bake.ready"
        abort = root / "scratch" / "bake.abort"
        job = SimpleNamespace(
            baking=True, cancelled=False, completion=None,
            process=bake_proc, bake_process=bake_proc, backend_process=backend_proc,
            bake_ready=ready, bake_abort=abort,
            timing=addon.analysis.Timing(), area=None,
            remove_snapshot=Mock(), read_progress=Mock(),
            finish=Mock(return_value={"FINISHED"}),
        )
        return job, bake_proc, backend_proc

    # 1. Bake succeeds -> transitions to preloaded backend and touches fallback ready file.
    job, bake_proc, backend_proc = make_job(bake_rc=0, backend_rc=None)
    state = addon.CorridorKeyAnalyze.modal(job, None, event)
    assert state == {"RUNNING_MODAL"}
    assert not job.baking and job.process is backend_proc
    assert job.progress == 0.1
    assert job.bake_ready.is_file()
    job.remove_snapshot.assert_called_once()
    job.bake_ready.unlink()

    # 2. Bake fails -> aborts and stops preloaded backend, finishes with baking=True.
    job, bake_proc, backend_proc = make_job(bake_rc=1, backend_rc=None)
    with patch.object(jobs.process_control, "stop") as stop:
        addon.CorridorKeyAnalyze.modal(job, None, event)
    assert job.baking
    assert job.bake_abort.is_file()
    stop.assert_called_once_with(backend_proc)
    job.finish.assert_called_once()
    job.bake_abort.unlink()

    # 3. Preloaded backend crashes early while bake is still running -> stops bake and finishes.
    job, bake_proc, backend_proc = make_job(bake_rc=None, backend_rc=1)
    with patch.object(jobs.process_control, "stop") as stop:
        addon.CorridorKeyAnalyze.modal(job, None, event)
    assert not job.baking and job.process is backend_proc
    stop.assert_called_once_with(bake_proc)
    job.finish.assert_called_once()

    # 4. request_cancel stops both active processes and touches abort marker.
    job, bake_proc, backend_proc = make_job(bake_rc=None, backend_rc=None)
    with patch.object(jobs.process_control, "stop") as stop:
        addon.CorridorKeyAnalyze.request_cancel(job)
    assert job.cancelled and job.bake_abort.is_file()
    assert stop.call_count == 2
    stop.assert_any_call(bake_proc)
    stop.assert_any_call(backend_proc)

    # The backend may finish while Blender is still shutting down after bake.ready.
    prefs = SimpleNamespace(keep_model_loaded=True)
    context = SimpleNamespace(preferences=SimpleNamespace(
        addons={addon.ADDON_ID: SimpleNamespace(preferences=prefs)}))
    for persistent in (False, True):
        for bake_exit in (0, 1):
            job, bake_proc, backend_proc = make_job(bake_rc=None, backend_rc=None if persistent else 0)
            job.bake_ready.touch()
            if persistent:
                job.completion = root / "scratch" / "complete"
                job.completion.touch()
            with (patch.object(jobs.process_control, "stop_and_wait") as stop,
                  patch.object(jobs.model_session, "finish") as release):
                assert addon.CorridorKeyAnalyze.modal(job, context, event) == {"PASS_THROUGH"}
                assert job.baking and job.process is bake_proc
                stop.assert_not_called()
                release.assert_not_called()
                job.finish.assert_not_called()
                bake_proc.poll.return_value = bake_proc.returncode = bake_exit
                addon.CorridorKeyAnalyze.modal(job, context, event)
                job.finish.assert_called_once()
                if bake_exit:
                    assert job.baking and job.process is bake_proc
                    stop.assert_called_once_with(backend_proc)
                else:
                    assert not job.baking and job.process is backend_proc
                    stop.assert_not_called()
                    if persistent:
                        release.assert_called_once_with(backend_proc, True)
            if persistent:
                job.completion.unlink()
            job.bake_ready.unlink()
            job.bake_abort.unlink(missing_ok=True)
