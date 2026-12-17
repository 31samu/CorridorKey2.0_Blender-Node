# CorridorKey 2.0 with PyTorch

[Download the 0.7.10 test ZIP](corridorkey_pytorch_compositor-0.7.10.zip?raw=true) for Blender 5.3 or later on Apple Silicon or Windows x64. The extension runs the original CorridorKey 2.0 model and foundation weights through PyTorch MPS on Mac and CUDA on Windows. The same model download covers all scene resolutions.

**Upgrading from 0.6.6 or earlier?** [Read the upgrade steps](Setup.md#upgrading-from-the-mps-extension) before installing.

Use the node in the scene compositor or a scene compositor effect on either platform. MPS also supports top-level Sequencer strip compositor modifiers. The model keys green and blue screens and the node uses scene-linear EXR inputs. New bakes store one RGBA sequence in compressed EXR (default), uncompressed EXR, 16-bit PNG or Compact PNG (10-bit RGB with 16-bit alpha). Choose green or blue despill and adjust its strength live after analysis. You can supply an alpha hint for the first frame or every analyzed frame. The node offers automatic, single-frame, and four-frame Stage 1 windows.

Both managed runtimes use the [same CorridorKey fork](https://github.com/31samu/CorridorKey2.0/tree/35f9f360e1e7db52a5e94f2c9f4aa218ad84b447), based on [jslinker’s Mac port](https://github.com/jslinker/CorridorKey2.0). If an update is available, choose **Update MPS Backend** or **Update CUDA Backend** in the add-on preferences. Both platforms reuse existing models and write all four cache formats directly with the updated backend. Windows CUDA remains experimental.

In the [0.6.5 Blender benchmark](../performance.md#standard-blender-benchmark), **Fast Stage 2 Reconstruction** reduced median Analyze time from 75.20 to 62.82 seconds for 16 frames at 720p on an M1 Pro. Version 0.6.6 updates the tooltip and uses the same inference code.

[Setup and use](Setup.md) · [Performance measurements](../performance.md)

### Faster MPS startup in 0.7.3

With **Optimize MPS Inference** enabled, the backend loads both stages directly from the checkpoint, loads only the MoGe encoder when compatible and converts weights before transferring them to Metal. This speeds up the first analysis without an extra disk cache. [See the startup measurements](../performance.md#mps-startup-in-073).

### MPS inference in 0.7.2

After installing the ZIP, choose **Update MPS Backend** in preferences if prompted. The updated backend reuses the indices for shifted attention windows. **Optimize MPS Inference** also uses FP32 for large matrix calculations while keeping BF16 weights. Both changes work with standard and fast reconstruction. No additional downloads or switches are needed after the backend update.

### Repeated analyses

Enable **Keep Model Loaded** in the add-on preferences to reuse the model for another analysis in the same Blender session. This is off by default and requires the current managed backend. The worker keeps weights in memory for up to five idle minutes. Choose **Unload Model** or turn the option off to free memory sooner. Disabling it during analysis lets that job finish.

Each run still bakes the selected frames and reads the current hints and output settings. Changing Time Awareness, batch size or model optimizations starts a fresh worker. Cancelling inference also releases the model.
