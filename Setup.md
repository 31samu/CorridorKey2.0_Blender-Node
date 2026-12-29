# CorridorKey 2.0 Node setup

[Download the 0.9.47 public beta ZIP](https://raw.githubusercontent.com/31samu/CorridorKey2.0_Blender-Node/main/corridorkey_pytorch_compositor-0.9.47.zip) for Blender 5.3 or later.

### Pre-1.0 compatibility

We aim to preserve existing nodes, settings, connections, and compatible bakes across updates. During pre-1.0 development, some changes may still require manual adjustments or a new bake. Save a copy of important `.blend` files before upgrading.

After installing or updating the extension, click **Update MPS Backend** or **Update CUDA Backend** if the button appears in the add-on preferences. The button appears when the managed backend differs from the revision specified by the installed extension. **View Changes** opens the full [MPS branch history](https://github.com/31samu/CorridorKey2.0/commits/mps-optimized/), which may include changes newer than this extension. New managed analyses require that revision at every resolution. Existing bakes remain playable. Managed optimizations, native cache formats, and **Keep Model Loaded** target only the pinned backend for the installed extension version.

### Upgrading from the MPS extension

Starting with 0.6.7, Blender treats the PyTorch ZIP as a separate extension. Note any custom paths and preference overrides, then disable the previous PyTorch extension (`corridorkey_mps_compositor`) before installing the new ZIP. Leave it installed if you use its managed runtime. The new extension can reuse that runtime in the same Blender repository. On Windows the default CUDA runtime location is unchanged.

Reapply your preferences after installation. The extension still recognizes the old node ID. New nodes use `CompositorNodeCorridorKeyPyTorch`. For scripts, replace the `corridorkey_mps_` operator prefix with `corridorkey_pytorch_`.

### Installation

In Blender 5.3 or later, enable **Allow Online Access**. Use Apple Silicon for MPS. For CUDA, use Windows x64, an NVIDIA RTX 30-series or newer GPU, NVIDIA driver 570.65 or newer for CUDA 12.8, and at least 20 GB of free disk space. The current Windows build is for testing.

1. Choose **Preferences → Get Extensions → Repositories → + → Add Remote Repository**. Paste the following URL and enable **Check for Updates on Startup** in the repository settings.

   ```text
   https://extensions.e1samu.com/index.json
   ```

2. Search **Get Extensions** for **CorridorKey 2.0 Node** and click **Install**. For a manual installation, choose **Install from Disk** and select the ZIP instead. Manual installations do not receive repository updates.
3. In **Preferences → Add-ons**, expand the CorridorKey 2.0 Node add-on and click **Set Up CorridorKey** if the runtime and models are missing. Setup installs a separate Python environment, PyTorch, FFmpeg, and the original CorridorKey and foundation models. Allow about 6 GB of downloads on Mac or 9 GB on Windows. Preferences show elapsed time, individual package downloads and estimated progress through the 5.1 GB of model files. The model speed is the average saved to disk. Downloads can continue while the downloader buffers data. After 10 seconds without a file size change, the remaining time gives way to a wait timer until progress resumes. **Open Downloaded Runtime Folder** opens the runtime and setup logs.
4. In the scene compositor or a top-level Sequencer strip compositor modifier, choose **Add → Keying → CorridorKey 2.0**. Connect the footage, choose the frame range, and click **Analyze**. The **Image** output is the despilled cutout. Under **Additional Outputs**, the node exposes **Matte**, **Raw Foreground**, and **Edges**.

### Switching from Install from Disk

Finish any analyses and save your project. Note your custom paths and preference overrides, then disable the disk copy in **Preferences → Add-ons**. Leave it installed to preserve its runtime. Follow the [repository installation steps](#installation) and reapply your preferences. Enable only one copy at a time.

On Apple Silicon, a fresh repository installation checks Blender’s **User Default** storage for a complete managed runtime, including the older MPS extension. It reuses that folder in place. Keep the original folder. A custom local repository may require manual path configuration. Windows continues to use the same local application data folder.

### Updating the extension

In **Get Extensions**, use **Refresh Remote** to check manually or enable startup checks. Install the available CorridorKey update, then open its add-on preferences. If an **Update MPS Backend** or **Update CUDA Backend** button appears, click it to install the revision tested with this extension. Releases that keep the same backend revision need no backend update when that revision is already installed.

### Updating the managed backend

Version 0.9.1 includes the 0.8.14 fix for an MPS padding error that could produce incorrect mattes at 3840 × 2160 and other affected sizes. Install the extension and update the managed backend to get the fix. Existing bakes stay unchanged. Use **Clear Bake** and **Analyze** to regenerate affected frames at their original resolution.

Update the extension in Blender or install the latest extension ZIP and click **Update MPS Backend** on macOS or **Update CUDA Backend** on Windows in the add-on preferences with **Allow Online Access** enabled. The updater downloads the [pinned fork](https://github.com/31samu/CorridorKey2.0/tree/1838a960f759343326d1959f6f7d2a7fec84d04c), checks its SHA-256 checksum and verifies it before switching. Your existing Python environment, FFmpeg and model files stay in place. Keep the original runtime folders. Upgraded installations can still use the models stored there. On Windows, setup uses hard links to reuse local model files. If the file system does not support hard links, allow extra space for a copy. Updating the backend alone should leave existing bakes usable.

On MPS, version 0.7.12 streams weights directly into memory at the precision used for inference. With **Optimize MPS Inference** enabled, low-memory runs can start processing motion while the remaining weights load. No additional model download or setting is needed. [Startup measurements](performance.md#mps-startup-in-0712)

On a linked, unbaked node, **Update Backend** replaces **Analyze** until the managed backend matches. Click it to start the update. Blender instances can analyze concurrently. Wait for all managed analyses to finish before starting setup or an update. Setup unloads any kept model in the current instance first. If the update fails, use **Open Failed Setup Log** and retry. Custom Python and checkout paths bypass the managed optimizations.

### Repeated analyses

Enable **Performance → Keep Model Loaded** in the add-on preferences to speed up repeated analyses in the same Blender session. This option is off by default and requires the current managed backend. The model uses several GB of RAM and unloads after five idle minutes. To free memory sooner, click **Unload Model** or turn off **Keep Model Loaded**. If you turn it off during analysis, Blender finishes the current job first.

Each analysis still bakes the selected frames and uses the current hints and output settings. Changing **Time Awareness**, **Larger Batches** or model optimizations can trigger a reload. Cancelling inference releases the model.

### Frame range and progress

With **Custom Range** off, the node displays the detected frames. It follows the selected strip’s trimmed range or the connected Image node’s **Start Frame** and **Frames**, including through reroutes. Stills use one frame. Other connections use the scene range. If a movie shows one frame, check **Frames** on its Image node.

Enable **Custom Range** to edit the start and end frames beside the checkbox. They start at the detected range and retain your edits when you toggle the checkbox. The first and last frames are both included. Outside that range, Image and foreground outputs pass through the original input, Matte uses the input alpha and Edges is zero.

In the add-on preferences, **Show Time Estimate** and **Show Storage Estimate** are independent and off by default. Enable either to show it on **Analyze**.

With **Show Time Estimate** on, a successful bake provides a timing sample for similar settings. The estimate scales with frame count and appears as **~32s** or **~1m 05s**. Model loading, memory pressure and source complexity can affect the actual time. The extension keeps the latest sample for up to 50 configurations in a local `timing.json` beside its runtime. Only settings and durations are stored. Turning the option off stops reading and updating the file and keeps existing samples for later.

#### Preview

**Preview** reconstructs and saves only the current frame, then holds it across the timeline. **Single Frame** uses just that input. **Four Frames** and **Fit to Memory** use the current frame and up to three following frames. **Custom** uses the configured window size up to four frames. The input stops at the analysis or strip end. Outside the analysis range, Preview uses the current frame alone. Older custom backends without `--preview_first_frame` also use one input.

A single Alpha Hint is sampled at the playhead, even in Custom Frame mode. **All Frames** supplies a hint for each input. A longer analysis can differ when it includes earlier frames, larger windows or carried hints.

With Matte Only selected, Preview saves a color PNG so the foreground stays frozen too. Click **Clear Preview** to return to your original analysis range and hint settings.

**Analyze** ignores render borders. One progress bar covers the whole job. Baking takes the first 10%, analysis the next 80%, and export the last 10%. These are approximate shares of work. The node shows elapsed time and an estimate for the current stage once enough progress samples arrive. Blender’s bottom-right status bar shows the same stage and estimate across workspaces. Click **×** there to cancel analysis. Both displays work even with **Show Time Estimate** off.

**Analyze** saves a snapshot of the project when you start. The completed bake attaches to the node even if you edit or reconnect its inputs during analysis. Moving a Sequencer strip moves the bake with it. To include later edits, choose **Clear Bake** and **Analyze** again.

### Analysis settings

**Analysis Resolution** offers 100% (default), 50%, 25%, and Custom. Choose Custom to set any whole percentage from 1 to 100. At 50%, the model processes a 1920 × 1080 plate at 960 × 540 and the backend resizes the result to 1920 × 1080. Lower settings can lose fine detail. Input and output caches stay full size. Choose **Clear Bake** before changing analysis settings.

**Time Awareness** defaults to **Single Frame**. **Fit to Memory** chooses the largest frame window estimated to fit available GPU memory at the selected analysis resolution. With the updated backend, Auto considers 1, 2, 4, 6, 8, 12, 16, 24, 32, 48, 64 and 80 frames. Multi-frame windows advance by half their size. The last window can overlap more to fit the end of the clip. Before analysis, the node warns if a connected hint has zero confidence or the selected window limits its reach. On Apple Silicon, it checks Metal’s recommended working set once and warns if even the smallest two-frame window is unlikely to fit. Larger inputs or other allocations can still cause a single-frame fallback.

**One frame may exceed budget** means the predicted memory for one frame plus a safety margin exceeds the backend’s target. This warning clears on success. Hint limitations stay visible. Update the backend in preferences to use the 40% Metal working-set budget. If MPS runs out of memory during multi-frame inference, Auto retries the clip with smaller windows and reduced batches down to one frame. Choose **Four Frames** or **Custom** (1–80 frames) to set the window yourself.

Expand **Overlap** below **Alpha Hint Settings** to adjust Temporal Overlap, Carry Hint and Carry Hint Confidence. Single Frame has no overlap. Fit to Memory chooses the overlap automatically.

All three settings stay visible when the panel is open. Unavailable settings are greyed out. **Temporal Overlap** is editable for manual windows of two or more frames. The default 50% advances a four-frame window by two frames. The number of shared frames rounds to the nearest whole frame. Higher overlap repeats more work. Even at 100%, each window advances at least one frame. The final window can overlap more to fit the end of the clip.

**Carry Hint** reuses predicted mattes on overlapping frames. This can replace an **All Frames** hint on those frames. Disable it to preserve supplied hints or prevent errors from carrying forward. **Carry Hint Confidence** defaults to 0.95 and controls trust in those predictions.

Under **Alpha Hint Settings**, connect a rough matte to **Alpha Hint**. Choose **First Frame** to sample it at **Start Frame**, **All Frames** to sample it throughout the range, or **Custom Frame** to pick a single frame. **Alpha Hint Confidence** defaults to 0.8. Set it to zero to skip the hint during analysis.

For **Custom Frame**, update the backend in preferences. Enter the timeline number in **Hint Frame** directly below **Hint Frames**. To use the playhead position, right-click **Hint Frame** or the node and choose **Use Current Frame**. The frame must be inside the range. Scrubbing afterward leaves the selection fixed. Analysis starts at that frame and runs backward and forward. To carry the hint across windows, use **Four Frames** with 50% overlap and **Carry Hint** enabled. With a one-frame window, including when **Fit to Memory** chooses one, only the selected frame receives the hint.

For Apple Vision Mask, connect its **Matte** output to **Alpha Hint**. **First Frame** samples only the first frame of the analysis range. With single-frame processing, later frames receive no hint. Choose **All Frames** for a moving mask. If a previous bake has blank frames, clear the CorridorKey bake and analyze again after updating the extension.

The node prepares scene-linear EXR inputs in Linear Rec.709. The model keys both green and blue screens. Below **Analyze**, set **Screen** to **Green** or **Blue** and adjust **Despill Strength** (default 0.75). Changes update **Image** immediately after baking. Set strength to zero to keep the original foreground colors. **Matte**, **Edges** and **Raw Foreground** stay unchanged.

Blender applies despill during playback. Version 0.6.3 stores raw foreground RGB and the matte together in one RGBA sequence. The two outputs read the same files. Adjusting despill leaves these files unchanged. Outside a custom range, **Image** still shows the source.

Scene compositor bakes keep the connected input’s own resolution without scaling it to the scene canvas. Place a **Scale** or **Crop** node before CorridorKey to analyze at a different size. Upstream **Render Layers**, **Mask**, and **Render Size** scale nodes still follow the scene render resolution and percentage. You can also add the node in a top-level Sequencer strip compositor modifier on both MPS and CUDA. Movie and image strips are keyed at their source resolution. Blender applies the strip transforms and scene scaling during playback. Keep the frame range inside the selected strip.

New strip bakes follow the strip’s content when you move it. Trimming a movie or image sequence keeps the remaining frames aligned. Reanalyze older bakes to enable this. If several strips share a compositor group, the node warns you because the bake uses the active strip. Give each strip its own group for independent bakes. Moving a strip also shifts its custom range, so you can clear the bake and analyze the same content again.

Expand **Node Defaults** in the add-on preferences to set Analysis Resolution, Temporal Overlap, Carry Hint and its confidence, Time Awareness, Screen, Despill Strength, Alpha Hint Confidence, and Hint Frames for newly added nodes. Enable **Custom Range** to start with the scene range or the active strip’s trimmed range. **Expand Additional Outputs** and **Expand Alpha Hint Settings** independently open those panels on new nodes. All three options default to off. Saved nodes keep their own settings.

### Cache format

**Cache → Cache Format** in the add-on preferences affects new bakes. Input plates remain scene-linear EXRs in every mode.

| Format | When to use it |
| --- | --- |
| Compressed EXR (default) | Lossless ZIP compression preserves negative values and HDR highlights. |
| Uncompressed EXR | Faster reads on fast disks, with larger files. |
| Compact PNG (10-bit RGB, 16-bit Alpha) | Smaller SDR previews. Stores 1,024 levels per RGB channel in a 16-bit linear PNG with 16-bit alpha. RGB clips to 0–1 and dark gradients can show banding. |
| ProRes 4444 (MOV) | One compact SDR movie with alpha. RGB clips to 0–1 before live despill. Lossy compression can change fine edges and alpha slightly. Random seeks can be slower than EXR. |
| Matte Only (16-bit PNG) | Saves one grayscale image per frame. Matte and Edges use the cached alpha. Image applies live despill and the matte to the current input. Raw Foreground passes through that input. |

Choose a color cache if you need reconstructed foreground colors or want playback independent of the source. Matte Only needs the original input for color, so changing the input can put the colors out of sync with the baked matte. Clear the bake and analyze again after changing the footage.

Existing full 16-bit RGBA PNG bakes still load. The old preference switches to Compressed EXR for new analyses.

**Cache → EXR Precision** offers 16-bit float (default) and 32-bit float for both EXR modes. Managed scene bakes write ProRes directly. Sequencer bakes restore strip orientation in temporary 16-bit PNG frames before encoding a single MOV. The encoder removes these frames after success. Custom FFmpeg builds need the `prores_ks` encoder. For older backends and custom paths, the add-on converts the compressed EXR output when needed. Allow additional temporary space for conversion.

**Reset Settings** restores all add-on preferences, including custom paths. It keeps existing nodes, baked files, installed models and the downloaded runtime.

### MPS performance options

Changes under **Performance** apply to the next analysis.

- **Optimize MPS Inference** defaults to on. On the current managed backend (`--mps_fp16`), it loads checkpoint tensors directly, drops unused prediction heads, runs Stage 1 and Stage 2 in FP16 without autocast, compiles Metal kernels on demand (no Command Line Tools required), skips unused Stage 1 preview heads, and includes fast Stage 2 reconstruction automatically. Frozen foundations stay on the BF16-weight path and RoPE periods stay in FP32. Fast Stage 2 reconstruction builds overlapping patches and combines them in 32-bit float; rounding can affect individual colors and matte values, especially bright highlights. See the [pixel comparisons](performance.md#fast-stage-2-reconstruction). Turn **Optimize MPS Inference** off to compare with the original loading and precision settings.
- On macOS 15 or later, setup and backend updates automatically compile and verify the optional `MPSGraph` attention kernel when Apple's Command Line Tools are already installed, and reuse it when unchanged. On a first build, setup turns on **Use Native MPSGraph Attention**, which speeds up inference and lowers peak memory compared with PyTorch's unfused full-spatial attention. If the Command Line Tools are missing or the build fails, setup skips it quietly and leaves **Build Native Attention** (or **Rebuild Native Attention**) beside **Use Native MPSGraph Attention** under **Performance** so you can build it manually after running `xcode-select --install`. You can turn **Use Native MPSGraph Attention** off to compare mattes with the standard PyTorch path. The runtime also uses the standard path if the optional library is unavailable or incompatible.
- **Performance → Larger Batches** is on by default for MPS. It replaces the per-node setting and applies to all existing and new nodes using **Single Frame**, **Four Frames**, and **Custom**. It increases some internal batch sizes without changing the model, resolution, or frame window. Larger batches can use more memory. If a shot runs out of memory, clear the option and analyze again. **Fit to Memory** chooses its own batch sizes.

Use **Custom Paths** to override the cache folder or select your own Python executable, CorridorKey checkout, and FFmpeg executable. To use native attention with an external MPS checkout, run that checkout's `scripts/build_mps_attention.py` in its Python environment, then enable **Use Native MPSGraph Attention**.

### Cache and diagnostics

Under **Cache** in the add-on preferences, **Delete Cache Files on Clear Bake** and **Delete Cache Files on Node Deletion** are independent and off by default. Each removes the remaining cache for that bake unless this project still uses it or the folder contains unrecognized files. Undo cannot restore deleted files. Leave these options off if other projects need the same bake.

The optional MB or GB estimate on **Analyze** counts uncompressed input, hint and output frames. A connected **Alpha Hint** with positive confidence adds one temporary 16-bit RGB image for **First Frame** or **Custom Frame**, or one per analyzed frame for **All Frames**. Each costs six bytes per pixel before PNG compression. Scene bakes use the connected Image or Movie Clip dimensions when directly linked (including through reroutes) and fall back to the render resolution after applying the resolution percentage for other inputs. Strip bakes use the strip’s native dimensions. Compression can reduce actual usage. Leave extra space for the project snapshot and temporary model files. If the estimate exceeds available space, Blender warns you when analysis starts.

If the node reports **Bake files missing**, restore the cache to its original location or choose **Clear Bake** and then **Analyze**. The node checks for the MOV file or the first and displayed frames of an image sequence. While the warning is visible, **Clear Bake** leaves any remaining files in place.

Use **Open Extension Storage** in the add-on preferences to find the `analysis-cache` folder used by unsaved projects unless you set a custom cache folder.

**Delete Temporary Copies After Analysis** is on by default. It removes CorridorKey’s temporary frames and hints once analysis succeeds. Your original videos, images and keyed outputs stay intact. Failed and cancelled jobs discard temporary frames and partial results, keeping the log and job settings. After analysis, **Cache Folder** appears beside **Clear Bake**. If analysis fails, open **Cache Folder** below the status message to find `analysis.log`. After a setup failure, use **Open Failed Setup Log** in the add-on preferences.

### Building from source

From the repository root, run `blender --factory-startup --command extension build --source-dir extension --output-dir .`. This saves the versioned ZIP in the repository root. On macOS, check Finder visibility with `ls -lO *.zip`. If the ZIP is flagged `hidden`, run `chflags nohidden "<filename>.zip"` with the actual filename. After verifying the build, move older ZIPs to `../oldVersions/` and update the download links.

For every release, leave only the current extension ZIP in the repository root and run the following command there.

```sh
blender --factory-startup --command extension server-generate --repo-dir .
```

Check that Blender reports one package. Publish the regenerated `index.json` and its matching ZIP together on `main`. The index contains the relative ZIP URL, size and SHA-256 hash. Regenerate it after any rebuild. To test before publishing, add the local `file:///…/index.json` URL in a separate Blender profile.
