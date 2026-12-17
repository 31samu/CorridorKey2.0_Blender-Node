# MLX setup

1. In Blender 5.3 or later on Apple Silicon, choose **Preferences → Get Extensions → Install from Disk** and select the [MLX ZIP](corridorkey_mlx_compositor-0.4.17.zip?raw=true).
2. Enable **Allow Online Access** in Blender. Under **Preferences → Add-ons → CorridorKey MLX Node → Models**, click **Set Up Runtime & 720p Model**. Automatic setup requires macOS 26 or later. It downloads about 2.8 GB for the runtime and 720p Single Frame model. To install both Single Frame models in one pass, check **Also download the 1536 × 1024 model** in the setup dialog. The combined download is about 4.1 GB.
3. In the scene compositor or a Sequencer strip’s Compositor modifier, choose **Add → Keying → CorridorKey2.0 (MLX)**. Connect the footage to **Image**, choose a model resolution and frame range, then click **Analyze**. The bake fits the source into the selected canvas without stretching it.

### Frame range and progress

With **Custom Range** off, the node displays the detected frames. It follows the selected strip’s trimmed range or the connected Image node’s **Start Frame** and **Frames**, including through reroutes. Stills use one frame. Other connections use the scene range. If a movie shows one frame, check **Frames** on its Image node.

Enable **Custom Range** to edit **Start** and **End** side by side. They start at the detected range and retain your edits when you toggle the checkbox. The first and last frames are both included. Outside that range, Image and foreground outputs pass through the original input, Matte uses the input alpha and Edges is zero. Reopen projects with existing custom bakes to use the saved frames without analyzing again.

In the add-on preferences, **Show Time Estimate** and **Show Storage Estimate** are independent and off by default. Enable either to show it on **Analyze**.

With **Show Time Estimate** on, a successful bake provides a timing sample for similar settings. The estimate scales with frame count and appears as **~32s** or **~1m 05s**. Model loading, memory pressure and source complexity can affect the actual time. The extension keeps the latest sample for up to 50 configurations in a local `timing.json` beside its runtime. Only settings and durations are stored. Turning the option off stops reading and updating the file and keeps existing samples for later.

**Analyze** ignores render borders. The node always shows elapsed time. With time estimates enabled, it also shows the time left in the current stage once enough progress samples arrive. If you reconnect the footage or change tracked inputs during analysis, the node warns you and leaves the completed files in **Cache Folder**. Run **Analyze** again for the new inputs.

### Hints, masks, and outputs

Before analysis, the **Image** output previews the source. Under **Alpha Hint Settings**, connect a rough matte to **Alpha Hint**. The hint appears as a translucent white overlay. **Hint Frames** defaults to **First Frame**, which samples at **Start Frame**. Choose **All Frames** for an animated matte. **Alpha Hint Confidence** defaults to 0.8. Set it to zero to skip the hint. The **Garbage Mask** darkens excluded areas in the preview.

For Apple Vision Mask, connect its **Matte** output to **Alpha Hint**. **First Frame** samples only the first frame of the analysis range. With single-frame processing, later frames receive no hint. Choose **All Frames** for a moving mask. If a previous bake has blank frames, clear the CorridorKey bake and analyze again after updating the extension.

**Screen** selects green or blue despill. **Despill Strength** below **Analyze** defaults to 1.0 and affects the baked **Image** and **Despilled Foreground**. Set it to zero to skip spill removal. **Additional Outputs** contains Matte, Despilled Foreground, Raw Foreground, and Edges.

Connect **Image** to the **Foreground** input of an **Alpha Over** node, or to **Group Output → Image** to replace a Sequencer strip’s image. Click **Clear Bake** to return to the source preview and change the settings before running **Analyze** again.

### Model resolutions

Both model resolutions use mixed FP16. The **1280 × 720** setting bakes into a 1280 × 720 canvas and the backend pads it to 1280 × 768 for inference. The image input can bake larger or smaller sources at the selected working resolution.

The **Models** table shows which modes are installed for each resolution. **Open Model Folder** opens the active model location in Finder. In the **1536 × 1024** row, use **Single Frame → Download** to install the base profile. It reuses matching weights from the installed 720p profile. With the 720p model already installed, the additional download is about 1.33 GB. A 16:9 source fits into this canvas at 1536 × 864, with space above and below.

**Single Frame** is the default under **Time Awareness**. To enable **Four Frames**, download it in the row for your working resolution. Each download adds about 0.93 GB to its matching Single Frame model. Four-frame windows advance two frames at a time and overlap. Bakes shorter than four frames use Single Frame. An explicit **All Frames** alpha hint takes priority where windows overlap. If a model download stops partway through, use **Resume** in its table cell.

Expand **Node Defaults** in the add-on preferences to set the starting screen, working resolution, time awareness, despill strength, hint confidence, and hint frame mode for new nodes. Enable **Custom Range** to start with the scene range or the active strip’s trimmed range. **Expand Additional Outputs** and **Expand Alpha Hint Settings** independently open those panels on new nodes. All three options default to off. Saved nodes keep their own settings.

### Custom paths and cache

Setup stores the runtime and models in Blender’s per-extension user folder. Analysis runs locally. To use an existing backend, set the MLX executable and model folder under **Advanced**. Clear both fields to use the managed setup.

**Cache folder** under **Advanced** overrides the default `corridorkey-cache` next to the blend file. Unsaved projects use the extension’s local analysis cache. The node reads the cache during playback and render, so keep it with the project. **Clear Bake** keeps the files by default.

In **Advanced**, **Delete Cache Files on Clear Bake** and **Delete Cache Files on Node Deletion** are independent and off by default. Each removes the remaining cache for that bake unless this project still uses it or the folder contains unrecognized files. Undo cannot restore deleted files. Leave these options off if other projects need the same bake.

The optional MB or GB estimate on **Analyze** counts uncompressed input, hint and output frames. A connected **Alpha Hint** with positive confidence adds one temporary 16-bit RGB image for **First Frame** or one per analyzed frame for **All Frames**. Each costs six bytes per pixel before PNG compression. Scene bakes use the model resolution. Strip bakes also account for native strip dimensions. Compression can reduce actual usage. Leave extra space for the project snapshot and temporary model files. If the estimate exceeds available space, Blender warns you when analysis starts.

If the node reports **Bake files missing**, restore the cache to its original location or choose **Clear Bake** and then **Analyze**. The node checks each sequence’s first and displayed frames. While the warning is visible, **Clear Bake** leaves any remaining files in place.

Enable **Delete Temporary Copies After Analysis** under **Advanced** to remove CorridorKey’s temporary frames and hints once analysis succeeds. Your original videos, images and keyed outputs stay intact. Failed and cancelled jobs discard temporary frames and partial results, keeping the log and job settings. After analysis, **Cache Folder** appears beside **Clear Bake**. If analysis fails, open **Cache Folder** below the status message to find `analysis.log`. After a setup failure, use **Open Failed Setup Log** in the add-on preferences.

![Download dialog](../images/download.webp)

### Building from source

From the repository root, run `blender --factory-startup --command extension build --source-dir mlx/extension --output-dir mlx`. This saves the versioned ZIP in `mlx/`. On macOS, check Finder visibility with `ls -lO mlx/*.zip`. If the ZIP is flagged `hidden`, run `chflags nohidden "mlx/<filename>.zip"` with the actual filename. After verifying the build, move older ZIPs to `../oldVersions/` and update the download links.
