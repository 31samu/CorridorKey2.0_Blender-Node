# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the Windows installer on any host with local fixtures and no CUDA device."""

from contextlib import redirect_stdout
import hashlib
from io import BytesIO, StringIO
import subprocess
import tarfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import bpy

from nodes import new_node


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
        run.assert_not_called()
        assert runtime.installed_paths(root, target)[1] == old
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
    targets = addon.runtime_target
    assert targets.select_target("darwin", "arm64") == targets.MPS
    assert targets.select_target("win32", "AMD64") == targets.CUDA
    assert targets.select_target("win32", "x86_64", "MPS") is None
    assert targets.select_target("linux", "x86_64") is None
    assert targets.select_target("darwin", "x86_64") is None
    assert targets.select_target("win32", "ARM64") is None

    tree, _, node = new_node(addon)
    scene = bpy.context.scene
    scene.compositor_effects.new("Keying").node_group = tree
    context = SimpleNamespace(scene=scene, space_data=SimpleNamespace(node_tree=tree))
    prefs = SimpleNamespace(runtime_python="", runtime_checkout="", runtime_ffmpeg="", exr_dtype="half",
                            native_attention=True, fast_reconstruction=True, mps_optimized=True)
    node.temporal = "1"
    checkout = addon.setup_runtime.backend_path(root)
    paths = (root / "python", checkout, root / "ffmpeg")
    with (patch.object(addon.setup_ui, "managed_paths", return_value=paths),
          patch.object(addon.torch_backend, "validate_runtime"),
          patch.object(targets, "TARGET", targets.CUDA)):
        assert not addon.setup_ui.update_available()
        for fmt in ("ZIP", "NONE", "PNG", "PNG10"):
            prefs.cache_format = fmt
            config, command, sequences = addon.prepare_analysis(context, node, prefs, root)
            assert config["native_formats"] and not config["native_attention"]
            assert not any(arg.startswith("--mps") or arg.endswith("fit_bake.py") for arg in command)
            assert ("--exr_compression" in command) == (fmt == "NONE")
            assert ("--png_rgb_bits" in command) == (fmt == "PNG10")
            if fmt == "PNG10":
                assert command[command.index("--png_rgb_bits") + 1] == "10"
            expected = "png" if fmt in ("PNG", "PNG10") else "exr"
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
        node.temporal = "AUTO"
        _, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert not {"--hann_chunk", "--hann_stride", "--low_vram"}.intersection(command)
        node.temporal = "1"
        for revision in ("b77df40bb346d7fffa99eed817bf4849d1cbc44c",
                         "4168bc213ac0ec546255decf82c0d307a7b7c898",
                         "416c342678898110ad85882548ce77639f5060ca"):
            previous = root / f"backend-{revision}"
            with patch.object(addon.setup_ui, "managed_paths", return_value=(paths[0], previous, paths[2])):
                assert addon.setup_ui.update_available()
                config, command, _ = addon.prepare_analysis(context, node, prefs, root)
                assert not config["native_formats"] and config["session"][1] == str(previous)
                assert "--png_rgb_bits" not in command
                assert command[command.index("--output_format") + 1] == "exr"
                assert command[command.index("--exr_dtype") + 1] == "float"
                prefs.cache_format = "PNG"
                config, command, _ = addon.prepare_analysis(context, node, prefs, root)
                assert config["native_formats"] and config["session"][1] == str(previous)
                assert command[command.index("--output_format") + 1] == "png"
                prefs.cache_format = "PNG10"
        with patch.object(addon.setup_ui, "managed_paths", return_value=(paths[0], root / "ck", paths[2])):
            assert addon.setup_ui.update_available()
            config, command, _ = addon.prepare_analysis(context, node, prefs, root)
            assert "session" not in config
            assert any(arg.endswith("fit_bake.py") for arg in command)
        prev_png10 = root / "backend-35f9f360e1e7db52a5e94f2c9f4aa218ad84b447"
        with patch.object(addon.setup_ui, "managed_paths", return_value=(paths[0], prev_png10, paths[2])):
            assert addon.setup_ui.update_available()
            prefs.cache_format = "PNG10"
            config, command, _ = addon.prepare_analysis(context, node, prefs, root)
            assert config["native_formats"] and config["session"][1] == str(prev_png10)
            assert "--png_rgb_bits" in command
    with (patch.object(addon.setup_ui, "managed_paths", return_value=paths),
          patch.object(addon.torch_backend, "validate_runtime"),
          patch.object(targets, "TARGET", targets.MPS)):
        prefs.cache_format = "ZIP"
        prefs.keep_model_loaded = False
        prefs.mps_optimized = True
        prefs.fast_reconstruction = False
        config, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert config["mps_fp16"] and config["fast_reconstruction"]
        assert "--mps_fp16" in command and "--mps_bf16" not in command
        prefs.keep_model_loaded = True
        prefs.cache_format = "PNG10"
        current = addon.inference_options(node, prefs, *paths[:2])
        assert current["fast_reconstruction"]
        prior = root / "backend-5ea6b5377527171eef36712b06154eeae2da509c"
        options = addon.inference_options(node, prefs, paths[0], prior)
        assert options["mps_fp16"] and options["native_formats"] and options["session"][1] == str(prior)
        previous = root / "backend-94cf2e2550c464c73efd3cfa0e2e1b879d96f601"
        with patch.object(addon.setup_ui, "managed_paths", return_value=(paths[0], previous, paths[2])):
            assert addon.setup_ui.update_available()
            config, command, _ = addon.prepare_analysis(context, node, prefs, root)
            assert config["session"][1] == str(previous) and config["fast_reconstruction"]
            assert "--mps_fp16" in command and "--png_rgb_bits" in command
            assert addon.analysis_cost(node, scene, prefs, 5, current)[1] != addon.analysis_cost(node, scene, prefs, 5, config)[1]
        prefs.mps_optimized = False
        config, command, _ = addon.prepare_analysis(context, node, prefs, root)
        assert not config["fast_reconstruction"] and "--mps_fp16" not in command
        prefs.mps_optimized = True
        prev = root / "backend-35f9f360e1e7db52a5e94f2c9f4aa218ad84b447"
        with patch.object(addon.setup_ui, "managed_paths", return_value=(paths[0], prev, paths[2])):
            config, command, _ = addon.prepare_analysis(context, node, prefs, root)
            assert not config["mps_fp16"] and not config["fast_reconstruction"]
            assert "--mps_bf16" in command and "--mps_fp16" not in command


def check_windows_install(addon, root):
    runtime = addon.setup_runtime
    target = addon.runtime_target.CUDA
    windows = runtime.setup_windows

    def fetch(url, archive, checksum):
        assert (url, checksum) == (runtime.BACKEND_URL, runtime.BACKEND_HASH)
        archive.write_bytes(backend_archive(runtime.BACKEND_REVISION))

    def bootstrap(directory, target, install_packages):
        fixture_files(directory, (target.python, target.ffmpeg))
        install_packages(directory / target.python)
        return directory / target.python, directory / target.ffmpeg

    def simulate(*args, **kwargs):
        if "--package_root" in args:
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
    assert any("torch.cuda.is_available()" in str(args) for args in commands)
    assert runtime.installed_paths(root, target)[1] == runtime.backend_path(root)
    assert runtime.models_present(root / "models")


def check_model_session(addon, root):
    session = addon.model_session
    config = dict(session=["python", str(root)], native_attention=False, time_awareness="1",
                  larger_batches=False, context="effect")
    with (patch.object(session.subprocess, "Popen") as launch,
          patch.object(session.process_control, "stop") as stop):
        process = launch.return_value
        process.poll.return_value = None
        try:
            session.submit(config, ["infer.py", "--input", "first"], {}, root)
            assert not session.loaded() and not session.will_reuse(config)
            session.finish(process, True)
            assert session.loaded() and session.will_reuse(config)
            assert not session.will_reuse(dict(config, native_attention=True))
            assert bpy.app.timers.is_registered(session.expire)
            session.submit(config, ["infer.py", "--input", "second"], {}, root)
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
    finally:
        addons.remove(entry)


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
