# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the standard scene compositor test in a disposable Blender process."""
import hashlib
import json
import os
import platform
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
import time
import tomllib
from types import SimpleNamespace
import zipfile

import bpy

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
from footage import REFERENCE, verify
from metrics import backend_metrics

name = 'corridorkey_pytorch_compositor'
if not bpy.app.background or bpy.data.filepath or bpy.app.version < (5, 3, 0):
    raise RuntimeError('Use the launcher with Blender 5.3 or later.')

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
skip_4k = '--no-4k' in argv
args = [a for a in argv if a != '--no-4k']
mode = args[-1] if args else 'auto'
if mode not in ('auto', 'native', 'plain', 'both'):
    raise ValueError('Choose auto, native, plain or both.')
clips = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == '.mp4']
if len(clips) != 1:
    raise RuntimeError(f'Keep exactly one MP4 beside the launcher. The kit includes {REFERENCE}.')
clip = clips[0]
packages = list(root.glob(name + '-*.zip')) or list(root.parent.glob(name + '-*.zip'))
if len(packages) != 1:
    raise RuntimeError('Place exactly one CorridorKey extension ZIP beside the launcher.')
work = tempfile.TemporaryDirectory(prefix='ck-benchmark-')
temp = Path(work.name)
with zipfile.ZipFile(packages[0]) as archive:
    manifest = tomllib.loads(archive.read('blender_manifest.toml').decode())
    if manifest['id'] != name:
        raise RuntimeError('Unexpected extension package.')
    archive.extractall(temp / name)
sys.path.insert(0, str(temp))
addon = __import__(name)
target = addon.runtime_target.TARGET
if not target:
    raise RuntimeError(addon.runtime_target.UNSUPPORTED)
mac = target.gpu == 'MPS'
installer = addon.setup_ui.installer
base = Path(bpy.utils.user_resource('EXTENSIONS')) / '.user'
roots = sorted(base.glob('*/corridorkey_*_compositor/' + target.folder),
               key=lambda p: p.parent.name != name)
if not mac:
    roots.insert(0, Path(os.environ['LOCALAPPDATA']) / 'CorridorKeyBlender' / target.folder)
for runtime in roots:
    paths = installer.installed_paths(runtime, target)
    if paths and paths[1] == installer.backend_path(runtime):
        break
else:
    raise RuntimeError(f"Install CorridorKey {manifest['version']} and set up or update the "
                       f"{target.gpu} backend in this Blender version first.")
footage = verify(clip, paths[2])
addon.setup_ui.runtime_root = lambda create=False: runtime
addon.register()
entry = bpy.context.preferences.addons.new()
entry.module = name
prefs = entry.preferences
available = mac and addon.setup_ui.setup_macos.native_attention_installed(paths[1])
if mode == 'both':
    modes = [True, False] if available else [False]
elif mode == 'auto':
    modes = [available]
elif mode == 'native':
    if not available:
        raise RuntimeError('Build Native Attention on Apple Silicon first.')
    modes = [True]
else:
    modes = [False]
output = Path(tempfile.mkdtemp(prefix=time.strftime('results-%Y%m%d-%H%M%S-'), dir=root))
prefs.keep_model_loaded = False
prefs.mps_optimized = True
prefs.default_larger_batches = mac
prefs.cache_root = str(temp / 'cache')
prefs.cache_format = 'PIZ'
prefs.exr_dtype = 'half'
prefs.discard_inputs = True
scene = bpy.context.scene
scene.render.resolution_x, scene.render.resolution_y = 1280, 720
scene.render.resolution_percentage = 100
scene.render.fps, scene.render.fps_base = 25, 1
tree = bpy.data.node_groups.new('Standard 720p benchmark', 'CompositorNodeTree')
scene.compositor_effects.new('Keying').node_group = tree
tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
source = tree.nodes.new('CompositorNodeImage')
source.image = bpy.data.images.load(str(clip))
if tuple(source.image.size) != (1280, 720) or source.image.frame_duration < 32:
    raise ValueError('Use a 1280 × 720 MP4 with at least 32 frames.')
source.frame_start = 1
source.frame_duration = 50
source.use_auto_refresh = True
scale_4k = tree.nodes.new('CompositorNodeScale')
scale_4k.inputs['Type'].default_value = 'Render Size'
scale_4k.inputs['Frame Type'].default_value = 'Stretch'
tree.links.new(source.outputs['Image'], scale_4k.inputs['Image'])
out = tree.nodes.new('NodeGroupOutput')

def noop(*args, **kwargs):
    pass

context = SimpleNamespace(scene=scene, space_data=SimpleNamespace(node_tree=tree, edit_tree=tree),
    preferences=bpy.context.preferences, area=SimpleNamespace(tag_redraw=noop),
    window_manager=SimpleNamespace(event_timer_add=noop, modal_handler_add=noop, event_timer_remove=noop),
    window=None)

def analyze(label, *, native, width, height, start_frame, end_frame, log_name):
    prefs.native_attention = native
    scene.render.resolution_x, scene.render.resolution_y = width, height
    node = tree.nodes.new(addon.NODE_ID)
    input_node = scale_4k if (width, height) != (1280, 720) else source
    tree.links.new(input_node.outputs['Image'], node.inputs['Image'])
    tree.links.new(node.outputs['Image'], out.inputs['Image'])
    node.custom_range = True
    node.start_frame, node.bake_end = start_frame, end_frame
    node.temporal = '1'
    node.inputs[addon.DESPILL_STRENGTH].default_value = 0.5
    job = SimpleNamespace(node_name=node.name, report=lambda level, msg: print(msg, flush=True))
    for method, fn in vars(addon.jobs.CorridorKeyAnalyze).items():
        if callable(fn) and not method.startswith('_'):
            setattr(job, method, fn.__get__(job))
    launch = job.launch

    def launch_timed(cmd):
        if job.baking:
            return launch(cmd)
        index = next(i for i, arg in enumerate(cmd) if Path(arg).name == 'infer.py')
        cmd = [*cmd[:index], str(root / 'time_backend.py'), str(time.monotonic()), *cmd[index:]]
        return launch(['/usr/bin/time', '-l', *cmd] if mac else cmd)

    job.launch = launch_timed
    print(label, flush=True)
    start = time.monotonic()
    state = job.execute(context)
    try:
        while state in ({'RUNNING_MODAL'}, {'PASS_THROUGH'}):
            state = job.modal(context, SimpleNamespace(type='TIMER'))
            if state in ({'RUNNING_MODAL'}, {'PASS_THROUGH'}):
                time.sleep(.05)
    finally:
        if state != {'FINISHED'} and job.process and job.process.poll() is None:
            job.request_cancel()
    elapsed = time.monotonic() - start
    report = job.log.read_text() if hasattr(job,'log') else ''
    (output / log_name).write_text(report)
    count = end_frame - start_frame + 1
    assert state == {'FINISHED'} and addon.has_bake(node), 'Analysis failed. See run log.'
    if mac:
        assert 'Fast MPS reconstruction enabled' in report
        assert ('Native MPSGraph attention enabled' in report) == native, 'Requested attention mode unavailable'
    assert f'Hann stage1: chunk=1, stride=1' in report and f'window {count}/{count}' in report
    assert len(list((job.log.parent/'result').glob('*/*.exr'))) == count
    tree.nodes.remove(node)
    return dict(analyze_s=round(elapsed, 3), **backend_metrics(report, mac))

def sysctl(key):
    return subprocess.check_output(['sysctl','-n',key],text=True).strip()

base_meta = dict(blender=bpy.app.version_string, extension=manifest['version'],
                 backend=paths[1].name, device=target.gpu, cache_format='PIZ', **footage)
if mac:
    base_meta.update(chip=sysctl('machdep.cpu.brand_string'), ram_GiB=int(sysctl('hw.memsize'))/2**30,
                     macOS=platform.mac_ver()[0])
else:
    base_meta.update(windows=platform.version(), chip=subprocess.check_output(
        [paths[0], '-I', '-c', 'import torch; print(torch.cuda.get_device_name())'], text=True).strip())

def run_suite(native, prefix=''):
    tag = 'native MPSGraph' if native else ('PyTorch attention' if mac else target.gpu)
    print(f"Testing {base_meta['chip']} with CorridorKey {base_meta['extension']} ({tag}, PIZ) on 16 frames at 720p.", flush=True)
    suite = dict(native_attention=native, frames='17-32', runs=[])
    for run in range(4):
        label = 'Warm-up' if run == 0 else f'Timed run {run}/3'
        result = analyze(label, native=native, width=1280, height=720,
                         start_frame=17, end_frame=32, log_name=f'{prefix}run-{run}.log')
        print(result, flush=True)
        if run == 0:
            suite['warmup'] = result
        else:
            suite['runs'].append(result)
        if run == 3:
            summary = {k: median(r[k] for r in suite['runs']) for k in result
                       if all(r[k] is not None for r in suite['runs'])}
            summary['seconds_per_frame'] = round(summary['analyze_s']/16,3)
            suite['median'] = summary
            print(f"Median Analyze ({tag}): {summary['analyze_s']:.2f} s for 16 frames "
                  f"({summary['seconds_per_frame']:.2f} s/frame including startup)", flush=True)
            if 'startup_s' in summary:
                print(f"Backend startup: {summary['startup_s']:.2f} s | "
                      f"Processing and export: {summary['processing_s']:.2f} s", flush=True)
    if not skip_4k:
        info_4k = dict(frames='17-18', resolution='3840x2160')
        if mac and base_meta['ram_GiB'] < 12:
            info_4k['skipped'] = 'requires at least 12 GiB unified memory'
            print('Skipping 2-frame 4K check (requires at least 12 GiB RAM).', flush=True)
        else:
            try:
                res_4k = analyze('Timed 4K run (2 frames)', native=native, width=3840, height=2160,
                                 start_frame=17, end_frame=18, log_name=f'{prefix}run-4k.log')
                res_4k['seconds_per_frame'] = round(res_4k['analyze_s']/2, 3)
                info_4k['run'] = res_4k
                print(f"4K Analyze ({tag}): {res_4k['analyze_s']:.2f} s for 2 frames "
                      f"({res_4k['seconds_per_frame']:.2f} s/frame including startup)", flush=True)
            except Exception as error:
                info_4k['error'] = str(error)
                print(f"4K check did not complete ({error}); keeping 720p results.", flush=True)
        suite['benchmark_4k'] = info_4k
    return suite

if len(modes) == 1:
    data = {**base_meta, **run_suite(modes[0])}
else:
    data = {**base_meta, 'modes': {}}
    for native in modes:
        key = 'native' if native else 'plain'
        data['modes'][key] = run_suite(native, prefix=f'{key}-')
        (output / 'results.json').write_text(json.dumps(data, indent=2))

print("Checking model files outside the timed runs…", flush=True)
data['model_sha256'] = {}
for filename in installer.MODEL_FILES:
    with (paths[1] / filename).open('rb') as f:
        data['model_sha256'][filename] = hashlib.file_digest(f, 'sha256').hexdigest()
(output / 'results.json').write_text(json.dumps(data,indent=2))
print('Finished. Share this file:', output / 'results.json', flush=True)
addon.unregister()
work.cleanup()
