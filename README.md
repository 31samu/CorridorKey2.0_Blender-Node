# CorridorKey 2.0 for Blender
 ![my CorridorKey logo](images/corridorkey.png) 

Key green- & blue-screen footage in Blender (5.3 or later).
This is a Blender add-on integration of CorridorKey2.0 by Niko Pueringer [🔗](https://github.com/nikopueringer/CorridorKey2.0). It is not affiliated. The extension uses an optimised fork [🔗](https://github.com/31samu/CorridorKey2.0).

Check out the offical plugin from CorridorCrew: https://corridorkey.com/

**[↓ Manual Download 0.9.45](https://raw.githubusercontent.com/31samu/CorridorKey2.0_Blender-Node/main/corridorkey_pytorch_compositor-0.9.45.zip)** · Setup and upgrades [🔗](Setup.md) · Run the benchmark [🔗](benchmark/README.md)

**Install with Blender updates** \
Enable *Allow Online Access*. In *Preferences → Get Extensions → Repositories → + → Add Remote Repository*, paste this URL and enable *Check for Updates on Startup*.
```text
https://extensions.e1samu.com/index.json
```
In *Get Extensions* search for *CorridorKey 2.0 Node* and install it. Open its add-on preferences and click *Set Up CorridorKey* if prompted. After an extension update, check there for *Update MPS Backend* or *Update CUDA Backend*.

[Switch from manual install to repository updates](Setup.md#switching-from-install-from-disk).

<details> 
<summary> <h2 style="display:inline-block">ㅤTesters wantedㅤ🙏ㅤ(expand)
</h2></summary>
I’m looking for reports from more Apple Silicon Macs and Windows PCs with NVIDIA GPUs.

| Platform | Testing status |
| --- | --- |
| Apple Silicon · MPS | Tested on M1 iMac and M1 Pro. Reports from other chips and memory sizes are welcome. |
| Windows x64 · NVIDIA CUDA | Untested. Looking for testers with an RTX 30-series or newer GPU. See the driver and storage requirements [🔗](Setup.md#installation). |
| Linux/AMD | not yet supported, if you can help/test, hit me up |

**To share results**, [open a GitHub issue](https://github.com/31samu/CorridorKey2.0_Blender-Node/issues/new) and include the following details.
- **Benchmark** - Run the [16-frame test](benchmark/README.md) and paste the contents of `results.json` in a code block.
- **Bug report** - Include your OS, GPU, RAM, Blender and extension versions, the steps to reproduce the issue, and what you expected to see. 
- **Bad matte** - include the source resolution, frame range and whether you used the scene compositor or Sequencer. Check [setup and analysis logs](Setup.md#cache-and-diagnostics) for errors and remove personal paths before sharing.
</details>
ㅤ
(outdated image)

![CorridorKey compositor node](images/node.webp)

## Performance

16 frames at 720p · Single Frame · Larger Batches · [Blender 5.3 benchmarks](performance.md#standard-blender-benchmark)

| Mac | Edition | Analyze | Per frame | Peak backend memory |
| --- | --- | ---: | ---: | ---: |
| M1 iMac | MPS 0.8.13 · PyTorch attention | 45.67 s | 2.85 s | 3.42 GiB |
| M1 Pro | MPS 0.9.24 · PyTorch attention | 19.02 s | 1.19 s | 3.87 GiB |
| M1 Pro | MPS 0.9.24 · Native MPSGraph | 15.97 s | 1.00 s | 3.83 GiB |

Times are medians of three timed bakes after one warm-up. [Compare the two Macs with the same attention settings](performance.md#m1-imac-comparison).

[Run the benchmark on another device](benchmark/README.md). The newer benches use a Tears of Steel for analysis where old ones used a clip from Pexels (difference should be negligable).

## notes

Things I want to add:
- ~~one frame preview~~
- video tutorial of setup
- presets? but probably not
- video/gif/image of up to date node
- favourable comparison image against normal Key

In the future, I want to support more platforms (please test) but feel free to take anything and do what you want with it. I only wanted a good integration of this amazing keyer in blender, I'm also happy if someone manages a better job (good luck ;)).
This repository only contains the blender add-on, the backend is downloaded from this Corridorkey fork: https://github.com/31samu/CorridorKey2.0

The former MLX edition used [Peter Teravskis’ MLX port](https://github.com/peterteravskis/corridorkey-v2-mlx). It’s no longer maintained. The [last MLX build](https://github.com/31samu/CorridorKey2.0_Blender-Node/tree/e74c667/mlx) is archived.

I really want the image input to be inline with the image output but that's not possible for python extension, only for blender internal ones.\
A big annoyance is that extension nodes such as this one don't show up in the list when dragging from a socket and releasing.

I'd love to release this on the blender extensions platform but due to licensing conflicts and external code downloading/running, this probably won't happen.\
I plan to keep this project pre-1.0 until it has seen more testing. I’ll try to keep existing nodes working across updates, but some changes may require you to adjust a node or re-bake. See the [upgrade notes](Setup.md#pre-10-compatibility) before updating.

This extension was made using AI, if you want to stay away from anything related to it, I totally understand.
