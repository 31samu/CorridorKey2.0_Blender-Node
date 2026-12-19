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
from footage import SOURCE_URL, prepare
from metrics import backend_metrics

name = 'corridorkey_pytorch_compositor'
if not bpy.app.background or bpy.data.filepath or bpy.app.version < (5, 3, 0):
    raise RuntimeError('Use the launcher with Blender 5.3 or later.')

mode = sys.argv[-1]
if mode not in ('auto', 'native', 'plain'):
    raise ValueError('Choose auto, native or plain.')
clips = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == '.mp4']
if len(clips) != 1:
    raise RuntimeError(f'Place exactly one MP4 beside the launcher. Download the reference from {SOURCE_URL}')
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
clip, footage = prepare(clips[0], temp, paths[2])
addon.setup_ui.runtime_root = lambda create=False: runtime
addon.register()
entry = bpy.context.preferences.addons.new()
entry.module = name
prefs = entry.preferences
available = mac and addon.setup_ui.setup_macos.native_attention_installed(paths[1])
native = available if mode == 'auto' else mode == 'native'
if native and not available:
    raise RuntimeError('Build Native Attention on Apple Silicon first.')
output = Path(tempfile.mkdtemp(prefix=time.strftime('results-%Y%m%d-%H%M%S-'), dir=root))
prefs.native_attention = native
prefs.keep_model_loaded = False
prefs.mps_optimized = True
prefs.cache_root = str(temp / 'cache')
prefs.cache_format = 'ZIP'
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
    raise ValueError('Unrecognized reference file. Use the linked Pexels original or a 1280 × 720 MP4 with at least 32 frames.')
source.frame_start = 1
source.frame_duration = 50
source.use_auto_refresh = True
out = tree.nodes.new('NodeGroupOutput')

def noop(*args, **kwargs):
    pass

context = SimpleNamespace(scene=scene, space_data=SimpleNamespace(node_tree=tree, edit_tree=tree),
    preferences=bpy.context.preferences, area=SimpleNamespace(tag_redraw=noop),
    window_manager=SimpleNamespace(event_timer_add=noop, modal_handler_add=noop, event_timer_remove=noop),
    window=None)

def analyze(run):
    node = tree.nodes.new(addon.NODE_ID)
    tree.links.new(source.outputs['Image'], node.inputs['Image'])
    tree.links.new(node.outputs['Image'], out.inputs['Image'])
    node.custom_range = True
    node.start_frame, node.bake_end = 17, 32
    node.temporal = '1'
    node.inputs[addon.DESPILL_STRENGTH].default_value = 0.5
    node.larger_batches = True
    job = SimpleNamespace(node_name=node.name, report=lambda level, msg: print(msg, flush=True))
    for method, fn in vars(addon.jobs.CorridorKeyAnalyze).items():
        if callable(fn) and not method.startswith('_'):
            setattr(job, method, fn.__get__(job))
    launch = job.launch
    job.launch = lambda cmd: launch(cmd if job.baking or not mac else ['/usr/bin/time', '-l', *cmd])
    print('Warm-up' if run == 0 else f'Timed run {run}/3', flush=True)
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
    (output / f'run-{run}.log').write_text(report)
    assert state == {'FINISHED'} and addon.has_bake(node), 'Analysis failed. See run log.'
    if mac:
        assert 'Fast MPS reconstruction enabled' in report
        assert ('Native MPSGraph attention enabled' in report) == native, 'Requested attention mode unavailable'
    assert 'Hann stage1: chunk=1, stride=1' in report and 'window 16/16' in report
    assert len(list((job.log.parent/'result').glob('*/*.exr'))) == 16
    tree.nodes.remove(node)
    return dict(analyze_s=round(elapsed, 3), **(backend_metrics(report) if mac else {}))

def sysctl(key):
    return subprocess.check_output(['sysctl','-n',key],text=True).strip()

data = dict(blender=bpy.app.version_string, extension=manifest['version'],
            backend=paths[1].name, device=target.gpu, native_attention=native,
            frames='17-32', runs=[], **footage)
if mac:
    data.update(chip=sysctl('machdep.cpu.brand_string'), ram_GiB=int(sysctl('hw.memsize'))/2**30,
                macOS=platform.mac_ver()[0])
else:
    data.update(windows=platform.version(), chip=subprocess.check_output(
        [paths[0], '-I', '-c', 'import torch; print(torch.cuda.get_device_name())'], text=True).strip())
print(output, data, flush=True)
for run in range(4):
    result = analyze(run)
    print(result, flush=True)
    if run == 0:
        data['warmup'] = result
    else:
        data['runs'].append(result)
    if run == 3:
        summary = {k: median(r[k] for r in data['runs']) for k in result
                   if all(r[k] is not None for r in data['runs'])}
        summary['seconds_per_frame'] = round(summary['analyze_s']/16,3)
        data['median'] = summary
        print('Median', summary, flush=True)
    (output / 'results.json').write_text(json.dumps(data,indent=2))
print("Checking model files outside the timed runs…", flush=True)
data['model_sha256'] = {}
for filename in installer.MODEL_FILES:
    with (paths[1] / filename).open('rb') as f:
        data['model_sha256'][filename] = hashlib.file_digest(f, 'sha256').hexdigest()
(output / 'results.json').write_text(json.dumps(data,indent=2))
print('Finished. Results saved to', output / 'results.json', flush=True)
addon.unregister()
work.cleanup()
