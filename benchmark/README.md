# How fast is CorridorKey on your computer?

Measure how long Blender takes to **Analyze 16 frames at 720p** plus a quick **2-frame 4K** check. The two-second *Tears of Steel* clip is included. Blender runs in the background with factory settings. You can leave your project closed.

## Run the benchmark

1. **Unzip the benchmark kit** into a writable folder. Leave the extension ZIP inside it. If you already have the matching extension and backend set up in Blender 5.3 or later, skip to step 3.
2. **Set up CorridorKey once.** In Blender, go to Preferences → Get Extensions → Install from Disk and select the extension ZIP. Enable Allow Online Access. In Preferences → Add-ons → CorridorKey PyTorch Node, click **Set Up CorridorKey** or **Update Backend** and wait for it to finish.
3. **Start the test** using the instructions below. Plug in your laptop and close other GPU-heavy apps first.

| Computer | How to start |
| --- | --- |
| Apple Silicon Mac | Open Terminal, type `zsh` followed by a space, drag **Run.command** into Terminal and press Return. |
| Windows x64 with NVIDIA CUDA (experimental) | Double-click **Run.cmd**. |

Wait for **Finished**. You’ll see one warm-up and three timed 720p runs, followed by one 2-frame 4K check (scaled from the same clip; skipped automatically on Macs under 12 GB RAM). The runner verifies all 50 frames before timing. It makes no downloads and leaves the original untouched.

**To share your result**, open the new `results-…` folder next to the launcher. Paste the contents of **results.json** into a code block in a [GitHub issue](https://github.com/31samu/CorridorKey2.0_Blender-Node/issues/new). Logs can contain local paths. Nothing is uploaded automatically.

## Reading the numbers

Start with `median.analyze_s`. This is the middle of the three timed results. Lower is faster. Each run starts a fresh backend with Keep Model Loaded off.

| Field in `median` | What it measures |
| --- | --- |
| `analyze_s` | The full wait from starting Analyze through Blender loading the result, including input baking and backend startup. |
| `seconds_per_frame` | Total Analyze time divided by 16. Longer shots spread startup over more frames. |
| `startup_s` | Backend launch, Python imports and initial model loading until frame processing begins. |
| `processing_s` | Processing all 16 frames and writing the output. On Mac, some model loading overlaps this work. |
| `backend_s` (Mac) | Full backend process lifetime, including shutdown. |
| `peak_GiB` (Mac) | Peak backend process memory footprint, measured by macOS. Blender itself uses additional memory. |

Startup and processing are already included in Analyze. Each column has its own median. For a rough processing cost per frame, divide `processing_s` by 16. This includes export and can include deferred loading.

Compare runs with the same `reference_id`, `cache_format`, extension and backend versions, model hashes and attention mode. The test checks that all outputs were written. It does not measure matte quality. The 2-frame 4K check scales the 720p clip to 3840 × 2160 to measure 4K compute and EXR export without bundling a large video.

## Troubleshooting

- **Video missing or renamed?** Extract the kit again and leave the included MP4 beside the launcher.
- **Blender not found?** Set `BLENDER_BIN` to your Blender executable. Defaults are `/Applications/Blender.app/Contents/MacOS/Blender` and `%ProgramFiles%\Blender Foundation\Blender 5.3\blender.exe`.
- **Comparing Mac attention modes?** The launcher uses native MPSGraph if built. After dragging the launcher into Terminal, add a space and `plain` to use PyTorch attention, `native` to require MPSGraph, or `both` to run both modes in one session. Add `--no-4k` to skip the 2-frame 4K check.

## Test details

**Footage credit** — [Tears of Steel](https://mango.blender.org/) © Blender Foundation, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). [Shot 07_3b](https://media.xiph.org/tearsofsteel/tearsofsteel-footage-exr/07_3b/linear_hd/), frames 60–109, center-cropped, gamma-adjusted and scaled to 1280 × 720 at 25 fps. Keep this credit with the clip.

Older kits used a different Pexels clip. Their reports can also say `reference_clip: true`. For this benchmark, check that `reference_id` is `tears-of-steel-07_3b.mp4`.

Blender’s scene compositor analyzes frames 17–32 at 100% scale (1280 × 720) with Single Frame, no hint, 0.5 despill and PIZ half-float EXRs, then runs frames 17–18 scaled to 3840 × 2160. MPS uses optimized inference and Larger Batches. Temporary bakes are discarded. Model hashes are computed after timing.

For a custom test, replace the bundled clip with a differently named 1280 × 720, 25 fps MP4 with at least 32 frames beside the launcher. Only compare custom runs with the same `clip_sha256`.

## Running from source

Leave the extension ZIP in the repository root and use the launcher in `benchmark`. To distribute a kit, run `python3 benchmark/package.py` from the repository root. It creates a versioned ZIP one directory above the repository. Use `--output` to choose another new path. The kit includes only the verified reference MP4. Other videos, logs and results are excluded.
