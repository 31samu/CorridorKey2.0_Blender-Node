# Blender regression tests

From the repository root, run the following command with Blender 5.3 or later.

```sh
blender -b --factory-startup --python-exit-code 1 --python tests/run.py
```

On macOS, replace `blender` with `/Applications/Blender.app/Contents/MacOS/Blender` if needed. Append `-- --render` to also bake a tiny red plate through a two-effect scene and verify the output pixels, including a matte from a saved custom group whose add-on is unavailable. This needs a working Blender render environment.

Add `--prores` after `--` to test a two-frame ProRes 4444 MOV, including frame-count validation, alpha, save and reopen, missing files and deletion. This optional check needs FFmpeg with `prores_ks` on PATH.

Each check starts with an empty project in the background Blender process. Tests import the extension source directly and use temporary files. They need no installed add-on, models, downloads or third-party test packages.

- `nodes.py` checks new-node defaults, panel expansion, automatic and custom ranges, time estimates, independent node copies after save and reopen, bake attachment after editing inputs and moving a strip, live controls, cancellation cleanup and deferred model unload with a simulated worker.
- `compositor.py` checks scene effect selection, nested custom groups in earlier effects and strip modifiers, unrelated trees, strip modifiers and optional renders of a scene and a flipped strip with animated opacity on a muted channel. The strip render check also publishes a two-color bake, moves the strip, verifies both rendered frames and checks alignment after trimming.
- `pytorch_runtime.py` simulates Windows setup and upgrades, checks rejected downloads and rollback, and inspects CUDA commands for all five PyTorch cache formats. It also checks reuse, unloading and replacement of a simulated model worker. It tests runtime locking across processes on macOS and Windows, and checks cold and warm timing after a worker retry. It uses local fixtures and mocks GPU processes. Checksum warnings in the rejection test are expected.
- `cache.py` saves and reopens a project, moves and restores its cache, removes one frame and checks the warning and safe clearing.

Look for a PASS line per check. A failure stops the run with a traceback and exit code 1. For a new regression, add a function taking `addon, root` to the relevant file and include it in `tests/run.py`.

Before a release, also analyze a real clip with each affected backend and check playback after reopening. The automated checks do not run neural inference or test GPU drivers.
