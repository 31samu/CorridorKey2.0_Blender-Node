# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the Windows installer on any host with local fixtures and no CUDA device."""

from contextlib import redirect_stdout
import hashlib
from io import BytesIO, StringIO
from pathlib import Path
import subprocess
import sys
import tarfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import bpy

from nodes import new_node


def check_update_notes(addon, root):
    runtime = addon.setup_runtime
    prefs = SimpleNamespace(runtime_python="", runtime_checkout="", runtime_ffmpeg="")
    prefs.show_time_estimate = prefs.show_storage_estimate = False
    _, _, node = new_node(addon)
    context = SimpleNamespace(scene=bpy.context.scene, preferences=SimpleNamespace(
        addons={addon.ADDON_ID: SimpleNamespace(preferences=prefs)}))
    for checkout, message in (
        (root / ("backend-" + "a" * 40), "Backend update available"),
        (root / "backend", "Backend update available"),
        (runtime.backend_path(root), None),
    ):
        layout = Mock()
        paths = (root / "python", checkout, root / "ffmpeg")
        with patch.object(addon.setup_ui, "cached_managed_paths", return_value=paths):
            addon.CorridorKeyNode.draw_buttons(node, context, layout)
        row = layout.row.return_value
        if message:
            assert row.operator.call_args.kwargs["text"] == "Update Backend"
            row.split.assert_not_called()
        else:
            actions = row.split.return_value.operator.call_args_list
            assert [action.kwargs["text"] for action in actions] == ["Analyze", "Preview"]
        layout, update, links = Mock(), Mock(), Mock()
        layout.row.side_effect = [update, links] if message else [links]
        with patch.object(addon.setup_ui, "runtime_root", return_value=root):
            addon.setup_ui.draw_setup(layout, prefs, paths, busy=True)
        links.operator.assert_any_call("wm.url_open", text="Model License", icon="URL")
        links.operator.assert_any_call("wm.path_open", text="Open Runtime Folder", icon="FILE_FOLDER")
        if message:
            layout.label.assert_any_call(text=message, icon="INFO")
            update.operator.assert_called_once_with("wm.url_open", text="View Changes", icon="URL")
            assert update.operator.return_value.url == "https://github.com/31samu/CorridorKey2.0/commits/mps-optimized/"
            assert not update.row.return_value.enabled
        else:
            layout.label.assert_called_once()


def backend_archive(revision):
    data = BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name in ("infer.py", "corridorkey/runtime.py", "requirements.txt"):
            archive.addfile(tarfile.TarInfo(f"CorridorKey2.0-{revision}/{name}"))
    return data.getvalue()


def fixture_files(root, files):
    for name in files:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test")
        path.chmod(0o755)


def check_repository_switch(addon, root):
    target = addon.runtime_target.MPS
    package = "corridorkey_pytorch_compositor"
    remote = f"bl_ext.corridorkey.{package}"

    def storage(name, *, path, create=False):
        folder = root / name / path
        if create:
            folder.mkdir(parents=True, exist_ok=True)
        return str(folder)

    with (patch.object(addon.setup_ui, "ADDON_ID", remote),
          patch.object(addon.runtime_target, "TARGET", target),
          patch.object(bpy.utils, "extension_path_user", storage)):
        current = root / remote / target.folder
        assert addon.setup_ui.runtime_root() == current
        for name in ("corridorkey_mps_compositor", package):
            local = root / f"bl_ext.user_default.{name}" / target.folder
            fixture_files(local, [target.python, target.ffmpeg, "ready"])
            (local / "ready").write_text("")
            assert addon.setup_ui.runtime_root() != local
            fixture_files(local / target.legacy_checkout, ["infer.py", *addon.setup_runtime.MODEL_FILES])
            assert addon.setup_ui.runtime_root(create=True) == local
            assert not current.exists()
        current.mkdir(parents=True)
        assert addon.setup_ui.runtime_root() == current


def check_windows_update(addon, root):
    runtime = addon.setup_runtime
    windows = runtime.setup_windows
    target = addon.runtime_target.CUDA
    old = root / target.legacy_checkout
    stale = root / ("backend-" + "0" * 40)
    fixture_files(root, (target.python, target.ffmpeg))
    fixture_files(old, ("infer.py", *runtime.MODEL_FILES, "vfms/cradio/C-RADIOv4-SO400M/config.json"))
    fixture_files(stale, ("infer.py",))
    ready = root / "ready"
    ready.touch()
    archive = backend_archive(runtime.BACKEND_REVISION)

    def download(url, timeout):
        assert url == runtime.BACKEND_URL
        response = BytesIO(archive)
        response.headers = {"Content-Length": str(len(archive))}
        response.geturl = lambda: url
        return response

    def fail_verification(*args, **kwargs):
        if "--help" in args:
            raise RuntimeError("CLI failed")

    with (patch.object(windows, "urlopen", download),
          patch.object(windows, "install_dependencies") as dependencies,
          patch.object(runtime, "run") as run):
        with TestCase().assertRaisesRegex(OSError, "Checksum mismatch"):
            runtime.install(root, target)
        assert not list(root.glob("*.part"))
        run.assert_not_called()
        assert runtime.installed_paths(root, target)[1] == old
        with TestCase().assertRaisesRegex(ValueError, "HTTPS"):
            windows.fetch("http://example.com/file.tar.gz", root / "file.tar.gz", "0" * 64)
        handler = windows._HttpsRedirectHandler()
        with TestCase().assertRaisesRegex(ValueError, "HTTPS"):
            handler.redirect_request(None, None, 302, "Found", {}, "http://example.com/file.tar.gz")
        with patch.object(runtime, "BACKEND_HASH", hashlib.sha256(archive).hexdigest()):
            run.side_effect = fail_verification
            with TestCase().assertRaisesRegex(RuntimeError, "CLI failed"):
                runtime.install(root, target)
            assert runtime.installed_paths(root, target)[1] == old
            assert stale.is_dir()
            run.side_effect = None
            runtime.install(root, target)
            checkout = runtime.backend_path(root)
            assert runtime.installed_paths(root, target)[1] == checkout
            assert ready.read_text() == runtime.BACKEND_REVISION
            assert (checkout / "vfms/cradio/C-RADIOv4-SO400M/config.json").is_file()
            assert runtime.models_present(old)
            assert not stale.exists()
            assert not any("--package_root" in call.args for call in run.call_args_list)
            dependencies.assert_not_called()
            run.reset_mock()
            runtime.install(root, target)
            run.assert_not_called()


def check_targets(addon, root):
    plan = addon.torch_backend.output_plan
    for fmt in ("PIZ", "ZIP", "NONE", "MATTE", "PRORES", "PNG10"):
        strip = plan(fmt, native=True, strip=True)
        assert strip["writer"] == ("PNG" if fmt == "PRORES" else fmt)
        assert strip["format"] == ("png" if fmt in ("MATTE", "PRORES", "PNG10") else "exr")
        assert not strip["convert"]
        fallback = plan(fmt, native=False, strip=True)
        assert fallback["writer"] == "ZIP" and fallback["format"] == "exr"
        assert fallback["convert"] == (fmt != "ZIP")
        assert fallback["finish_png"] == (strip["format"] == "png")
        assert fallback["kind"] == strip["kind"] == ("alpha" if fmt == "MATTE" else "cutout")

    targets = addon.runtime_target
    assert targets.select_target("darwin", "arm64") == targets.MPS
    assert targets.select_target("win32", "AMD64") == targets.CUDA
    assert targets.CUDA.supports_strips
    assert targets.select_target("win32", "x86_64", "MPS") is None
    assert targets.select_target("linux", "x86_64") is None
    assert targets.select_target("darwin", "x86_64") is None
    assert targets.select_target("win32", "ARM64") is None

    tree, _, node = new_node(addon)
    scene = bpy.context.scene
    scene.compositor_effects.new("Keying").node_group = tree
    context = SimpleNamespace(scene=scene, space_data=SimpleNamespace(node_tree=tree))
    prefs = SimpleNamespace(runtime_python="", runtime_checkout="", runtime_ffmpeg="", exr_dtype="half",
                            native_attention=True, mps_optimized=True, default_larger_batches=True)
    node.temporal = "1"
    checkout = addon.setup_runtime.backend_path(root)
    paths = (root / "python", checkout, root / "ffmpeg")
    with (patch.object(addon.setup_ui, "managed_paths", return_value=paths),
          patch.object(addon.torch_backend, "validate_runtime"),
          patch.object(targets, "TARGET", targets.CUDA)):
        assert not addon.setup_ui.update_available(addon.setup_ui.managed_paths())
        for fmt in ("PIZ", "ZIP", "NONE", "MATTE", "PRORES", "PNG10"):
            prefs.cache_format = fmt
            config, command, sequences = addon.prepare_analysis(context, node, prefs, root)
            assert config["native_formats"] and not config["native_attention"]
            assert not any(arg.startswith("--mps") or arg.endswith("fit_bake.py") for arg in command)
            assert ("--exr_compression" in command) == (fmt in ("NONE", "PIZ"))
            if fmt in ("NONE", "PIZ"):
                assert command[command.index("--exr_compression") + 1] == fmt.lower()
            assert ("--png_rgb_bits" in command) == (fmt == "PNG10")
            if fmt == "PNG10":
                assert command[command.index("--png_rgb_bits") + 1] == "10"
            assert command[command.index("--outputs") + 1] == ("alpha" if fmt == "MATTE" else "cutout")
            assert len(sequences) == (1 if fmt == "MATTE" else 2)
            expected = "png" if fmt in ("MATTE", "PNG10") else "exr"
            assert ("--cutout_linear" in command) == (fmt == "PRORES")
            if fmt == "PRORES":
                assert command[command.index("--output_format") + 1] == "video"
                assert sequences[0].extension == ".mov" and sequences[0].folder == root / "result"
                continue
            assert command[command.index("--output_format") + 1] == expected
            assert sequences[0].extension == "." + expected
        prefs.keep_model_loaded = True
        config, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert config["session"] == [str(paths[0]), str(checkout)]
        assert command[0] == str(checkout / "infer.py")
        assert "--png_rgb_bits" in command
        node.temporal = "CUSTOM"
        for frames, stride in ((1, 1), (7, 3), (80, 40)):
            node.window_size = frames
            config, command, _ = addon.prepare_analysis(context, node, prefs, root)
            assert config["time_awareness"] == str(frames)
            assert command[command.index("--hann_chunk") + 1] == str(frames)
            assert command[command.index("--hann_stride") + 1] == str(stride)
            assert "--low_vram" in command
        assert "--model_scale" not in command
        assert command[command.index("--carry_hint_quality") + 1] == "0.95"
        node.temporal = "4"
        node.resolution_percent = 50
        node.carry_confidence = 0.75
        for overlap, stride in ((0, 4), (25, 3), (75, 1), (100, 1)):
            node.overlap = overlap
            _, command, _ = addon.prepare_analysis(context, node, prefs, root)
            assert command[command.index("--model_scale") + 1] == "0.5"
            assert command[command.index("--hann_stride") + 1] == str(stride)
            assert command[command.index("--carry_hint_quality") + 1] == "0.75"
        node.carry_hint = False
        node.temporal = "AUTO"
        _, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert "--no_carry_hint" in command and "--carry_hint_quality" not in command
        assert not {"--hann_chunk", "--hann_stride", "--low_vram"}.intersection(command)
        node.temporal = "1"
        assert config["overlap_startup"]
        for previous in (root / ("backend-" + "a" * 40), root / "ck"):
            with patch.object(addon.setup_ui, "managed_paths", return_value=(paths[0], previous, paths[2])):
                for percent in (50, 100):
                    node.resolution_percent = percent
                    with TestCase().assertRaisesRegex(ValueError, "Update .* Backend"):
                        addon.prepare_analysis(context, node, prefs, root)
        custom = root / "custom"
        custom.mkdir()
        prefs.runtime_python, prefs.runtime_checkout = str(paths[0]), str(custom)
        for marker in ("", "CORRIDORKEY_WAIT_INPUT_READY"):
            (custom / "infer.py").write_text(marker)
            config, command, _ = addon.prepare_analysis(context, node, prefs, root)
            assert config["overlap_startup"] == bool(marker)
            assert "session" not in config and not config.get("native_formats")
            assert any(arg.endswith("fit_bake.py") for arg in command)
            assert "--png_rgb_bits" not in command
            assert command[command.index("--output_format") + 1] == "exr"
            assert command[command.index("--exr_dtype") + 1] == "float"
        prefs.runtime_python = prefs.runtime_checkout = ""
    with (patch.object(addon.setup_ui, "managed_paths", return_value=paths),
          patch.object(addon.torch_backend, "validate_runtime"),
          patch.object(targets, "TARGET", targets.MPS)):
        prefs.cache_format = "ZIP"
        prefs.keep_model_loaded = False
        prefs.mps_optimized = True
        config, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert config["mps_optimized"] and "--mps_fp16" in command
        batch = "--low_vram_swin_window_batch"
        assert command[command.index(batch) + 1] == "4"
        prefs.default_larger_batches = False
        small, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert command[command.index(batch) + 1] == "1"
        assert addon.analysis_cost(node, scene, prefs, 5, small)[1] != addon.analysis_cost(node, scene, prefs, 5, config)[1]
        prefs.default_larger_batches = True
        node.temporal = "AUTO"
        automatic, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert not automatic["larger_batches"] and batch not in command
        assert "--preview_first_frame" not in command
        node.custom_range = True
        node.start_frame, node.bake_end = 11, 17
        scene.frame_set(12)
        preview, command, _ = addon.prepare_analysis(context, node, prefs, root, preview=True)
        assert preview["last"] == 15 and "--preview_first_frame" in command
        assert "--hann_chunk" not in command
        node.custom_range = False
        node.temporal = "1"
        assert "--mps_bf16" not in command and "--mps_fast_reconstruction" not in command
        prefs.keep_model_loaded = True
        prefs.cache_format = "PNG10"
        current = addon.inference_options(node, prefs, *paths[:2])
        assert current["mps_optimized"] and current["native_formats"] and current["session"][1] == str(checkout)
        with patch.object(addon.setup_ui, "managed_paths", return_value=(paths[0], root / "backend", paths[2])):
            with TestCase().assertRaisesRegex(ValueError, "Update .* Backend"):
                addon.prepare_analysis(context, node, prefs, root)
        prefs.mps_optimized = False
        config, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert not config["mps_optimized"] and "--mps_fp16" not in command


def check_setup_progress(addon, root):
    ui = addon.setup_ui
    op = SimpleNamespace(log=root / "setup.log", offset=0, steps=4, redraw=Mock(),
                         timing=ui.analysis.Timing())
    read = ui.CorridorKeySetup.read_progress
    op.log.write_bytes(b"SETUP 2 Installing PyTorch\r\nProgress 20 of 100\nProgress 30")
    read(op)
    assert op.transfer == ("Package", 20, 100)
    with op.log.open("ab") as log:
        log.write(b" of 100\n")
    read(op)
    assert op.transfer == ("Package", 30, 100)
    with op.log.open("ab") as log:
        log.write(b"SETUP 3 Downloading models\n[corridorkey] corridorkey_v2.safetensors\n")
    weights = root / "models/weights"
    partial = weights / ".cache/huggingface/download/hash.etag.incomplete"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"123")
    read(op)
    assert op.transfer[:2] == ("Models", 3)
    assert op.message == "3/4 · Downloading CorridorKey"
    op.timing.since -= 5
    partial.rename(weights / "corridorkey_v2.safetensors")
    (weights / "foundation_stats.safetensors").write_bytes(b"12")
    read(op)
    assert op.transfer[:2] == ("Models", 5)
    assert "MB/s" in ui.model_status(op.timing, op.last_write)
    op.last_write -= 12
    read(op)
    assert op.timing.remaining is None
    assert "Waiting" in ui.model_status(op.timing, op.last_write)
    with op.log.open("ab") as log:
        log.write(b"[c-radio] nvidia/C-RADIOv4-SO400M\n")
    partial.write_bytes(b"1234")
    read(op)
    assert op.message == "3/4 · Downloading C-RADIO"
    assert op.timing.remaining is not None
    with op.log.open("ab") as log:
        log.write(b"SETUP 4 Verifying\n")
    read(op)
    assert op.transfer is None and op.timing.remaining is None


def check_windows_install(addon, root):
    runtime = addon.setup_runtime
    target = addon.runtime_target.CUDA
    windows = runtime.setup_windows

    def fetch(url, archive, checksum):
        assert (url, checksum) == (runtime.BACKEND_URL, runtime.BACKEND_HASH)
        archive.write_bytes(backend_archive(runtime.BACKEND_REVISION))

    def bootstrap(directory, target, install_packages):
        fixture_files(directory, (target.python, target.ffmpeg, "pip-cache/torch.whl"))
        install_packages(directory / target.python)
        return directory / target.python, directory / target.ffmpeg

    def simulate(*args, **kwargs):
        if "--package_root" in args:
            assert not (root / "pip-cache").exists()
            assert args[-1] == runtime.MODEL_REVISION
            fixture_files(args[args.index("--package_root") + 1], runtime.MODEL_FILES)

    with (patch.object(windows, "fetch", fetch),
          patch.object(windows, "install_dependencies", bootstrap),
          patch.object(runtime, "run", side_effect=simulate) as run,
          patch.object(windows.os, "link", side_effect=OSError("Hard links unavailable"))):
        runtime.install(root, target)

    commands = [call.args for call in run.call_args_list]
    assert any("https://download.pytorch.org/whl/cu128" in args and "torch==2.9.1+cu128" in args
               for args in commands)
    assert any("https://pypi.org/simple" in args and "--extra-index-url" in args
               and "https://download.pytorch.org/whl/cu128" in args and "torch==2.9.1+cu128" in args
               for args in commands)
    assert any("torch.cuda.is_available()" in str(args) for args in commands)
    assert runtime.installed_paths(root, target)[1] == runtime.backend_path(root)
    assert runtime.models_present(root / "models")

    # Transient PermissionError during directory rename (e.g. antivirus scan) retries.
    src = root / "rename-src"
    dst = root / "rename-dst"
    src.mkdir()
    real_rename = Path.rename
    attempts = 0

    def flaky_rename(self, target_path):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError("locked")
        return real_rename(self, target_path)

    with (patch.object(Path, "rename", flaky_rename),
          patch.object(windows.time, "sleep")):
        windows.rename_with_retry(src, dst)
    assert attempts == 3 and dst.is_dir() and not src.exists()


def check_runtime_lock(addon, root):
    runtime = addon.setup_runtime
    if sys.platform not in runtime.HOSTS:
        return
    # Exercise contention in another process, as with two Blender instances.
    probe = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import setup_runtime
try:
    with setup_runtime.open_runtime_lock(Path(sys.argv[2]), shared=sys.argv[3] == 'read'):
        pass
except RuntimeError as error:
    assert 'another Blender instance' in str(error)
    sys.exit(2)
"""

    def check(mode, expected):
        result = subprocess.run([sys.executable, "-I", "-B", "-c", probe,
                                 str(Path(runtime.__file__).parent), str(root), mode], timeout=10)
        assert result.returncode == expected, (mode, result.returncode)

    with runtime.open_runtime_lock(root, shared=True):
        check("read", 0)
        check("write", 2)
    with runtime.open_runtime_lock(root, shared=False):
        check("read", 2)
        check("write", 2)
    check("write", 0)


def check_model_session(addon, root):
    session = addon.model_session
    config = dict(session=["python", str(root)], native_attention=False, time_awareness="1",
                  larger_batches=False, context="effect")
    with (patch.object(session.subprocess, "Popen") as launch,
          patch.object(session.process_control, "stop") as stop):
        process = launch.return_value
        process.poll.return_value = None
        try:
            job = SimpleNamespace(config=config, baking=False, native_attention=False,
                                  timing_key=("test",), destination=root)
            addon.CorridorKeyAnalyze.launch(job, ["infer.py", "--input", "first"])
            assert job.process is process and job.timing_key == ("test",)
            assert not session.loaded() and not session.will_reuse(config)
            session.finish(process, True)
            assert session.loaded() and session.will_reuse(config)
            assert not session.will_reuse(dict(config, native_attention=True))
            assert bpy.app.timers.is_registered(session.expire)
            job = SimpleNamespace(config=config, baking=False, native_attention=False,
                                  timing_key=("test",), destination=root)
            addon.CorridorKeyAnalyze.launch(job, ["infer.py", "--input", "second"])
            assert job.process is process and job.timing_key == ("test", "warm")
            assert not bpy.app.timers.is_registered(session.expire)
            launch.assert_called_once()
            assert b"second" in process.stdin.write.call_args.args[0]
            session.finish(process, True)
            config["native_attention"] = True
            assert not session.will_reuse(config)
            session.submit(config, ["infer.py"], {}, root)
            assert launch.call_count == 2
            stop.assert_called_once_with(process)
            session.unload()  # Disabling the preference must let the running job finish.
            assert stop.call_count == 1
            session.finish(process, True)
            assert stop.call_count == 2 and not session.loaded()
            assert not bpy.app.timers.is_registered(session.expire)
            # A reused worker that died before write retries once with a fresh worker.
            session.submit(config, ["infer.py"], {}, root)
            session.finish(process, True)
            process.stdin.write.side_effect = [BrokenPipeError("gone"), None]
            job = SimpleNamespace(config=config, baking=False, native_attention=False,
                                  timing_key=("test",), destination=root)
            addon.CorridorKeyAnalyze.launch(job, ["infer.py", "--input", "retry"])
            assert job.process is process and job.timing_key == ("test",)
            assert launch.call_count == 4
            assert b"retry" in process.stdin.write.call_args.args[0]
            session.finish(process, False)
            process.stdin.write.side_effect = BrokenPipeError("still dead")
            with TestCase().assertRaises(BrokenPipeError):
                session.submit(config, ["infer.py"], {}, root)
            process.stdin.write.side_effect = None
        finally:
            session.finish(process, False)
            session.unload()

    tree, _, node = new_node(addon)
    addons = bpy.context.preferences.addons
    entry = addons.new()
    entry.module = addon.ADDON_ID
    try:
        prefs = entry.preferences
        prefs.show_advanced = True
        _, cold = addon.analysis_cost(node, bpy.context.scene, prefs, 5, {}, warm=False)
        _, warm = addon.analysis_cost(node, bpy.context.scene, prefs, 5, {}, warm=True)
        assert warm == (*cold, "warm")
        fake_paths = (root / "python", addon.setup_runtime.backend_path(root), root / "ffmpeg")
        with (patch.object(addon.setup_ui, "managed_paths", return_value=fake_paths) as lookup,
              patch.object(addon.setup_ui, "runtime_root", return_value=root),
              patch.object(addon.CorridorKeyPreferences, "layout", Mock(), create=True)):
            addon.CorridorKeyPreferences.draw(prefs, bpy.context)
            assert lookup.call_count == 1
            addon.setup_ui.clear_managed_paths_cache()
            assert addon.setup_ui.cached_managed_paths(max_age=10.0) == fake_paths
            assert addon.setup_ui.cached_managed_paths(max_age=10.0) == fake_paths
            assert lookup.call_count == 2
            addon.setup_ui.clear_managed_paths_cache()
    finally:
        addons.remove(entry)

    # Setup refuses to start while an analysis job is active, and stop skips exited processes.
    addon.JOBS[1] = object()
    try:
        op = SimpleNamespace(build_native=False, report=Mock())
        assert addon.setup_ui.CorridorKeySetup.invoke(op, bpy.context, None) == {"CANCELLED"}
        op.report.assert_called_once()
    finally:
        addon.JOBS.clear()
    exited = Mock(poll=Mock(return_value=0))
    with patch.object(addon.process_control.os, "killpg") as killpg:
        addon.process_control.stop(exited)
        killpg.assert_not_called()

    # Worker moves packed weights back to CPU and clears MPS index caches after each job.
    from importlib import import_module
    worker = import_module(addon.ADDON_ID + ".model_worker")
    fake_model = object()
    fake_device = SimpleNamespace(type="mps")
    move_packed = Mock()
    clear_caches = Mock()
    empty_cache = Mock()
    fake_infer = SimpleNamespace(
        load_model=lambda paths, **opts: fake_model,
        main=lambda: fake_infer.load_model(None),
    )
    fake_modules = {
        "infer": fake_infer,
        "corridorkey": SimpleNamespace(),
        "corridorkey.device": SimpleNamespace(empty_cache=empty_cache, model_device=lambda m: fake_device),
        "corridorkey.fast_load": SimpleNamespace(move_packed=move_packed),
        "corridorkey.runtime": SimpleNamespace(_clear_mps_index_caches=clear_caches),
    }
    with patch.dict(sys.modules, fake_modules):
        worker.run_job(root, ["infer.py"], False)
    move_packed.assert_called_once_with(fake_model, "cpu")
    clear_caches.assert_called_once_with()
    empty_cache.assert_called_once_with(fake_device)


def check_macos_native_attention(addon, root):
    runtime = addon.setup_runtime
    macos = runtime.setup_macos
    checkout = root / "backend"
    paths = (root / "python", checkout, root / "ffmpeg")
    dev_dir = root / "CommandLineTools"
    dev_dir.mkdir()

    def xcode_select(returncode, stdout=""):
        return SimpleNamespace(returncode=returncode, stdout=stdout)

    with (patch.object(macos.sys, "platform", "darwin"),
          patch.object(macos.platform, "mac_ver", return_value=("15.2", ("", "", ""), "arm64")),
          patch.object(macos.subprocess, "run", return_value=xcode_select(0, f"{dev_dir}\n"))):
        assert macos.can_build_native_attention()
    with (patch.object(macos.sys, "platform", "linux"),
          patch.object(macos.platform, "mac_ver", return_value=("15.2", ("", "", ""), "arm64"))):
        assert not macos.can_build_native_attention()
    with (patch.object(macos.sys, "platform", "darwin"),
          patch.object(macos.platform, "mac_ver", return_value=("14.7", ("", "", ""), "arm64"))):
        assert not macos.can_build_native_attention()
    with (patch.object(macos.sys, "platform", "darwin"),
          patch.object(macos.platform, "mac_ver", return_value=("15.2", ("", "", ""), "arm64")),
          patch.object(macos.subprocess, "run", return_value=xcode_select(2))):
        assert not macos.can_build_native_attention()
    with (patch.object(macos.sys, "platform", "darwin"),
          patch.object(macos.platform, "mac_ver", return_value=("15.2", ("", "", ""), "arm64")),
          patch.object(macos.subprocess, "run", return_value=xcode_select(0, str(root / "missing")))):
        assert not macos.can_build_native_attention()

    with (patch.object(macos, "can_build_native_attention", return_value=False),
          patch.object(macos, "build_native_attention") as build):
        assert not macos.maybe_build_native_attention(root, paths)
        build.assert_not_called()

    with (patch.object(macos, "can_build_native_attention", return_value=True),
          patch.object(macos, "build_native_attention") as build):
        assert macos.maybe_build_native_attention(root, paths)
        build.assert_called_once_with(root, paths, announce=False)

    with (patch.object(macos, "can_build_native_attention", return_value=True),
          patch.object(macos, "build_native_attention",
                       side_effect=subprocess.CalledProcessError(1, ["xcrun"]))):
        assert not macos.maybe_build_native_attention(root, paths)

    fixture_files(checkout, (
        "corridorkey/native/mps_attention.mm",
        "corridorkey/mps_attention.py",
        "scripts/build_mps_attention.py",
    ))

    def fake_build_run(command, cwd, **kwargs):
        if "build_mps_attention.py" in str(command[-1]):
            fixture_files(cwd, (
                "corridorkey/native/build/mps_attention.so",
                "corridorkey/native/build/torch-version.txt",
            ))

    output = StringIO()
    with (patch.object(macos.subprocess, "run", side_effect=fake_build_run),
          redirect_stdout(output)):
        macos.build_native_attention(root, paths)
    assert "Command Line Tools" in output.getvalue() and "Xcode" not in output.getvalue()
    assert macos.native_attention_installed(checkout)

    quiet = StringIO()
    with (patch.object(macos.subprocess, "run", side_effect=fake_build_run),
          redirect_stdout(quiet)):
        macos.build_native_attention(root, paths, announce=False)
    assert "SETUP " not in quiet.getvalue()

    with (patch.object(macos, "can_build_native_attention", return_value=True),
          patch.object(macos, "build_native_attention") as build):
        assert not macos.maybe_build_native_attention(root, paths)
        build.assert_not_called()

    mps_root = root / "mps"
    mps_root.mkdir()
    target = addon.runtime_target.MPS
    fixture_files(mps_root, (target.python, target.ffmpeg))
    fixture_files(mps_root / "models", runtime.MODEL_FILES)

    def fetch(url, archive, checksum):
        archive.write_bytes(backend_archive(runtime.BACKEND_REVISION))

    def bootstrap(directory, target, install_packages):
        return directory / target.python, directory / target.ffmpeg

    def attach(staged, dest, models, previous):
        fixture_files(staged, runtime.MODEL_FILES)

    with (patch.object(macos, "fetch", fetch),
          patch.object(macos, "install_dependencies", bootstrap),
          patch.object(macos, "attach_models", side_effect=attach),
          patch.object(macos, "maybe_build_native_attention", return_value=False) as maybe_build,
          patch.object(runtime, "run")):
        runtime.install(mps_root, target)
    expected = (mps_root / target.python, runtime.backend_path(mps_root), mps_root / target.ffmpeg)
    maybe_build.assert_called_once_with(mps_root, expected)
    assert runtime.installed_paths(mps_root, target)[1] == expected[1]


def check_window_feedback(addon, root):
    log = root / "analysis.log"
    config = dict(first=11, last=19, carry_hint=True, hint=dict(index=4, every_frame=False))
    feedback = addon.torch_backend.WindowFeedback(config)
    log.write_bytes(b"  Auto VRAM: 3.0 GB available at 512x256 -> hann_chunk=1,")
    feedback.update(log)
    assert not feedback.warning
    with log.open("ab") as stream:
        stream.write(b" hann_stride=1, low_vram=True (CUDA reference peak 2.7 GB)\n"
                     b"  [WARNING] Even a single-frame window may not fit this GPU at this "
                     b"resolution. Inference may run out of memory.\n")
    assert addon.analysis.failure_message(log, False).startswith("Analysis failed")
    with log.open("ab") as stream:
        stream.write(b"    Hann stage1: chunk=1, stride=1, windows=5\n" + b"noise\n" * 4000)
        stream.write(b"RuntimeError: MPS backend out of memory\n")
    feedback.update(log)
    assert feedback.warning.splitlines() == ["Hint affects one frame only", "One frame may exceed budget"]
    assert addon.analysis.failure_message(log, False).startswith("Low memory")
    with log.open("ab") as stream:
        stream.write(b"  Retrying MPS Auto after memory exhaustion: 5 -> 4 frames\n"
                     b"  Auto VRAM: 4.7 GB available at 512x256 -> hann_chunk=4, hann_stride=2, low_vram=True\n")
    feedback.update(log)
    assert not feedback.warning and feedback.attempt_start > 0
    assert addon.analysis.log_tail(log, feedback.attempt_start).startswith(b"  Auto VRAM:")
    for carry, every, warning in (
        (True, False, ""), (False, False, "Hint limited to first window"),
        (True, True, "Carry replaces shared hints"), (False, True, ""),
    ):
        config.update(carry_hint=carry, hint=dict(index=0, every_frame=every))
        feedback = addon.torch_backend.WindowFeedback(config)
        feedback.update_warnings(4, 2)
        assert feedback.warning == warning
