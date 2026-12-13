# CorridorKey 2.0 with PyTorch

[Download the 0.6.6 test ZIP](corridorkey_mps_compositor-0.6.6.zip?raw=true) for Blender 5.3 or later on Apple Silicon or Windows x64. The extension runs the original CorridorKey 2.0 model and foundation weights through PyTorch MPS on Mac and CUDA on Windows. The same model download covers all scene resolutions.

Use the node in the scene compositor or a scene compositor effect on either platform. MPS also supports top-level Sequencer strip compositor modifiers. The model keys green and blue screens and the node uses scene-linear EXR inputs. New bakes store one RGBA sequence in compressed EXR (default), uncompressed EXR or 16-bit PNG. Choose green or blue despill and adjust its strength live after analysis. You can supply an alpha hint for the first frame or every analyzed frame. The node offers automatic, single-frame, and four-frame Stage 1 windows.

On Apple Silicon, the extension uses the [optimized MPS fork](https://github.com/31samu/CorridorKey2.0/tree/4168bc213ac0ec546255decf82c0d307a7b7c898), based on [jslinker’s Mac port](https://github.com/jslinker/CorridorKey2.0). If you already have the managed runtime, click **Update MPS Backend** in the add-on preferences to reuse your models. Windows continues to use the original CUDA backend.

In the [0.6.5 Blender benchmark](../performance.md#standard-blender-benchmark), **Fast Stage 2 Reconstruction** reduced median Analyze time from 75.20 to 62.82 seconds for 16 frames at 720p on an M1 Pro. Version 0.6.6 updates the tooltip and uses the same inference code.

[Setup and use](Setup.md) · [Performance measurements](../performance.md)
