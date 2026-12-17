# PyTorch setup

[Download the 0.7.10 test ZIP](corridorkey_pytorch_compositor-0.7.10.zip?raw=true) for Blender 5.3 or later.

### Upgrading from the MPS extension

Starting with 0.6.7, Blender treats the PyTorch ZIP as a separate extension. Note any custom paths and preference overrides, then disable the previous PyTorch extension (`corridorkey_mps_compositor`) before installing the new ZIP. Leave it installed if you use its managed runtime. The new extension can reuse that runtime in the same Blender repository. On Windows the default CUDA runtime location is unchanged.

Reapply your preferences after installation. Existing nodes and their bakes keep working under the old node ID. New nodes use `CompositorNodeCorridorKeyPyTorch`. For scripts, replace the `corridorkey_mps_` operator prefix with `corridorkey_pytorch_`.

### Installation

1. In Blender 5.3 or later, choose **Preferences → Get Extensions → Install from Disk** and select the ZIP for this edition. Use Apple Silicon for MPS. For CUDA, use Windows x64, an NVIDIA RTX 30-series or newer GPU, a driver that supports CUDA 12.8, and at least 12 GB of free disk space. The current Windows build is for testing.
2. Enable **Allow Online Access** in Blender. In **Preferences → Add-ons**, expand the CorridorKey PyTorch add-on and click **Set Up CorridorKey** if the runtime and models are missing. Setup installs a separate Python environment, PyTorch, FFmpeg, and the original CorridorKey and foundation models. The download is several GB. **Open Downloaded Runtime Folder** opens the runtime and setup logs.
3. In the scene compositor, choose **Add → Keying → CorridorKey2.0 (MPS)** on Mac or **CorridorKey2.0 (CUDA)** on Windows. Connect the footage, set the scene render resolution and percentage, choose the frame range, and click **Analyze**. The **Image** output is the despilled cutout. Under **Additional Outputs**, the node exposes **Matte**, **Raw Foreground**, and **Edges**.

### Updating the managed backend

Install the latest PyTorch ZIP and click **Update MPS Backend** on macOS or **Update CUDA Backend** on Windows in the add-on preferences with **Allow Online Access** enabled. The updater downloads the [pinned fork](https://github.com/31samu/CorridorKey2.0/tree/35f9f360e1e7db52a5e94f2c9f4aa218ad84b447), checks its SHA-256 checksum and verifies it before switching. Your existing Python environment, FFmpeg and model files stay in place. Keep the original runtime folders. Upgraded installations can still use the models stored there. On Windows, setup uses hard links to reuse local model files. If the file system does not support hard links, allow extra space for a copy. Existing bakes remain usable.

Until the update succeeds, analysis continues with the previous backend. If the update fails, use **Open Failed Setup Log** and retry. Custom Python and checkout paths bypass the managed optimizations.

### Frame range and progress

With **Custom Range** off, the node displays the detected frames. It follows the selected strip’s trimmed range or the connected Image node’s **Start Frame** and **Frames**, including through reroutes. Stills use one frame. Other connections use the scene range. If a movie shows one frame, check **Frames** on its Image node.

Enable **Custom Range** to edit **Start** and **End** side by side. They start at the detected range and retain your edits when you toggle the checkbox. The first and last frames are both included. Outside that range, Image and foreground outputs pass through the original input, Matte uses the input alpha and Edges is zero. Reopen projects with existing custom bakes to use the saved frames without analyzing again.

In the add-on preferences, **Show Time Estimate** and **Show Storage Estimate** are independent and off by default. Enable either to show it on **Analyze**.

With **Show Time Estimate** on, a successful bake provides a timing sample for similar settings. The estimate scales with frame count and appears as **~32s** or **~1m 05s**. Model loading, memory pressure and source complexity can affect the actual time. The extension keeps the latest sample for up to 50 configurations in a local `timing.json` beside its runtime. Only settings and durations are stored. Turning the option off stops reading and updating the file and keeps existing samples for later.

**Analyze** ignores render borders. The node always shows elapsed time. With time estimates enabled, it also shows the time left in the current stage once enough progress samples arrive. If you reconnect the footage or change tracked inputs during analysis, the node warns you and leaves the completed files in **Cache Folder**. Run **Analyze** again for the new inputs.

### Analysis settings

**Time Awareness** defaults to **Automatic**. The runtime uses the working resolution, frame count, and GPU memory budget to pick the largest frame window it estimates will fit. **Single Frame** uses a window and step of 1. **Four Frames** uses a window of 4 and a step of 2. Stage 2 refines one frame per call. Choose **Clear Bake** to change the bake settings.

Under **Alpha Hint Settings**, connect a rough matte to **Alpha Hint**. Choose **First Frame** to sample it at **Start Frame**, or **All Frames** to sample it throughout the analysis range. **Alpha Hint Confidence** defaults to 0.8. Set it to zero to skip the hint during analysis.

For Apple Vision Mask, connect its **Matte** output to **Alpha Hint**. **First Frame** samples only the first frame of the analysis range. With single-frame processing, later frames receive no hint. Choose **All Frames** for a moving mask. If a previous bake has blank frames, clear the CorridorKey bake and analyze again after updating the extension.

The node prepares scene-linear EXR inputs in Linear Rec.709. The model keys both green and blue screens. Below **Analyze**, set **Screen** to **Green** or **Blue** and adjust **Despill Strength** (default 0.75). Changes update **Image** immediately after baking. Set strength to zero to keep the original foreground colors. **Matte**, **Edges** and **Raw Foreground** stay unchanged.

Blender applies despill during playback. Version 0.6.3 stores raw foreground RGB and the matte together in one RGBA sequence. The two outputs read the same files. Adjusting despill leaves these files unchanged. Older bakes with separate foreground files still work. Existing 0.6.0 nodes with both cached sequences gain the controls when the project reopens. Outside a custom range, **Image** still shows the source.

On MPS, you can also add the node in a top-level Sequencer strip compositor modifier. Movie and image strips are keyed at their source resolution. Blender applies the strip transforms and scene scaling during playback. Keep the frame range inside the selected strip.

Expand **Node Defaults** in the add-on preferences to set Time Awareness, Larger Batches on MPS, Screen, Despill Strength, Alpha Hint Confidence, and Hint Frames for newly added nodes. Enable **Custom Range** to start with the scene range or the active strip’s trimmed range. **Expand Additional Outputs** and **Expand Alpha Hint Settings** independently open those panels on new nodes. All three options default to off. Saved nodes keep their own settings.

### Cache format

**Cache Format** in the PyTorch add-on preferences affects new bakes. Input plates remain scene-linear EXRs in every mode.

| Format | When to use it |
| --- | --- |
| Compressed EXR (default) | Lossless ZIP compression preserves negative values and HDR highlights. |
| Uncompressed EXR | Faster reads on fast disks, with larger files. |
| PNG (16-bit) | Compact linear files for SDR work. RGB clips to 0–1 before live despill, so the result can change. |
| Compact PNG (10-bit RGB, 16-bit Alpha) | Smaller SDR previews. Stores 1,024 levels per RGB channel in a 16-bit linear PNG and keeps the same alpha precision as standard PNG. RGB clips to 0–1 and dark gradients can show banding. |

**Advanced → EXR Precision** offers 16-bit float (default) and 32-bit float for both EXR modes. The updated managed MPS and CUDA backends write each format directly. For older backends and custom paths, the add-on converts the compressed EXR output when needed. Allow additional temporary space for conversion.

**Reset Settings** restores all PyTorch add-on preferences, including custom paths. It keeps existing nodes, baked files, installed models and the downloaded runtime.

### MPS performance options

Changes under **Advanced** apply to the next analysis.

- **Optimize MPS Inference** defaults to on. The backend loads checkpoint tensors directly, drops unused prediction heads and converts linear and convolution weights to BF16. Turn it off to compare with the original loading and precision settings.
- **Fast Stage 2 Reconstruction** is optional on the updated managed MPS backend. Enable **Optimize MPS Inference** first. The model builds overlapping patches and combines them in 32-bit float. Rounding can affect individual colors and matte values, especially bright highlights. Leave it off when exact agreement with the previous backend matters. In the [0.6.5 Blender benchmark](../performance.md#standard-blender-benchmark), it saved 16.5% of Analyze time with Larger Batches on an M1 Pro. See the [pixel comparisons](../performance.md#fast-stage-2-reconstruction).
- Under the add-on's **Advanced** preferences, click **Build Native Attention** to compile and test the optional MPSGraph kernel. It requires macOS 15 or later and Apple's developer tools. A successful build enables **Use Native MPSGraph Attention**. You can turn it off to compare mattes with the standard PyTorch path. The runtime also uses the standard path if the optional library is unavailable or incompatible.
- **Larger Batches** is available with **Single Frame** and **Four Frames**. It increases some internal batch sizes without changing the model, resolution, or frame window. Larger batches can use more memory. If a shot runs out of memory, clear the option and analyze again. **Automatic** continues to choose its own batch sizes.

Use **Advanced → Custom Paths** to override the cache folder or select your own Python executable, CorridorKey checkout, and FFmpeg executable. To use native attention with an external MPS checkout, run that checkout's `scripts/build_mps_attention.py` in its Python environment, then enable **Use Native MPSGraph Attention**.

### Cache and diagnostics

In the add-on preferences, **Delete Cache Files on Clear Bake** and **Delete Cache Files on Node Deletion** are independent and off by default. Each removes the remaining cache for that bake unless this project still uses it or the folder contains unrecognized files. Undo cannot restore deleted files. Leave these options off if other projects need the same bake.

The optional MB or GB estimate on **Analyze** counts uncompressed input, hint and output frames. A connected **Alpha Hint** with positive confidence adds one temporary 16-bit RGB image for **First Frame** or one per analyzed frame for **All Frames**. Each costs six bytes per pixel before PNG compression. Scene bakes use the render resolution after applying the resolution percentage. MPS strip bakes use the strip’s native dimensions. Compression can reduce actual usage. Leave extra space for the project snapshot and temporary model files. If the estimate exceeds available space, Blender warns you when analysis starts.

If the node reports **Bake files missing**, restore the cache to its original location or choose **Clear Bake** and then **Analyze**. The node checks each sequence’s first and displayed frames. While the warning is visible, **Clear Bake** leaves any remaining files in place.

Enable **Delete Temporary Copies After Analysis** in the add-on preferences to remove CorridorKey’s temporary frames and hints once analysis succeeds. Your original videos, images and keyed outputs stay intact. Failed and cancelled jobs discard temporary frames and partial results, keeping the log and job settings. After analysis, **Cache Folder** appears beside **Clear Bake**. If analysis fails, open **Cache Folder** below the status message to find `analysis.log`. After a setup failure, use **Open Failed Setup Log** in the add-on preferences.

### Building from source

From the repository root, run `blender --factory-startup --command extension build --source-dir pytorch/extension --output-dir pytorch`. This saves the versioned ZIP in `pytorch/`. On macOS, check Finder visibility with `ls -lO pytorch/*.zip`. If the ZIP is flagged `hidden`, run `chflags nohidden "pytorch/<filename>.zip"` with the actual filename. After verifying the build, move older ZIPs to `../oldVersions/` and update the download links.
