# CorridorKey device benchmark

Compare the time Blender takes to analyze 16 frames on different computers. The launcher starts a background Blender process with factory settings. You can leave your project closed.

## Run the test

1. Unzip the kit to a writable folder or open the repository’s `benchmark` folder. [Download the original 4K MP4 from Pexels](https://videos.pexels.com/video-files/29985922/12867017_3840_2160_25fps.mp4) (video 29985922, 40 MB). If it plays in your browser, choose **Save Video As**. Put it beside the launcher as the only MP4. Leave the extension ZIP in the kit or the repository root.
2. Install the matching extension ZIP in Blender 5.3 or later and run **Set Up CorridorKey** or **Update Backend** in its preferences. Wait for setup to finish. The benchmark uses your existing managed runtime and makes no downloads.
3. Close other GPU-intensive applications and connect laptops to power. On Apple Silicon, open Terminal, type `zsh ` including the trailing space, drag **Run.command** into Terminal and press Return. On Windows x64 with NVIDIA CUDA, double-click **Run.cmd**. The Windows launcher is experimental.
4. Wait for **Finished**. Each run creates a new `results-…` folder next to the launcher. Share **results.json**. Logs can contain local paths. Temporary bakes are discarded.

The default Blender paths are `/Applications/Blender.app/Contents/MacOS/Blender` and `%ProgramFiles%\Blender Foundation\Blender 5.3\blender.exe`. Set the environment variable `BLENDER_BIN` to the executable if yours differs.

On Mac the launcher selects native MPSGraph when built. Append ` plain` to the Terminal command to test PyTorch attention, or ` native` to require MPSGraph. Match the attention mode when comparing devices.

## Reference footage

The runner recognizes the original Pexels file by SHA-256. It uses the managed FFmpeg to skip the first second, take 50 frames at 25 fps and scale to 1280 × 720 with bicubic filtering. It checks all 50 decoded frames against the original benchmark before timing. The temporary MP4 is removed after the test. The original stays untouched. The kit contains no footage. See the [Pexels license](https://www.pexels.com/license/).

If you already have the original two-second benchmark MP4, use it instead. For a custom test, supply one 1280 × 720, 25 fps MP4 with at least 32 frames. Other 4K videos and different downloads of the same shot are not automatically converted.

## Read the results

The scene compositor bakes frames 17–32 inclusive at 25 fps and 100% scale with Single Frame, no hint, 0.5 despill and ZIP half-float EXRs. MPS uses optimized inference and Larger Batches. Keep Model Loaded is off. Each bake starts a fresh worker. The median excludes the first warm-up and uses three timed bakes.

- `median.analyze_s` includes input baking, model loading, inference, output writing and loading the result. Divide by 16 for seconds per frame, also reported as `seconds_per_frame`.
- On macOS, `backend_s` and `peak_GiB` come from the backend process measured with `/usr/bin/time -l`. Peak footprint is a process measurement, not dedicated GPU memory.
- `reference_clip` is true when the first 50 decoded frames match the README benchmark. Different FFmpeg versions can produce different MP4 file hashes for identical frames. The report records the input file hash, prepared clip hash and decoded frame hash. For custom footage, compare only runs with the same `clip_sha256`. Compare extension, backend and attention settings too. Model hashes are computed after timing.
- The runner checks completion and output count. It does not evaluate matte quality or test 4K.

## Prepare a kit from the repository

Run `python3 benchmark/package.py` from the repository root. This creates a versioned ZIP one directory above the repository. Use `--output` to choose another new path. The packager includes the extension ZIP, launchers, scripts and this guide. It excludes local videos, logs and results.
