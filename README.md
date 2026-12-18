# CorridorKey2.0 Blender Add-On
![my corridorkey logo](images/corridorkey.png)
  
This is a Blender add-on integration of CorridorKey2.0 by Niko Pueringer [🔗](https://github.com/nikopueringer/CorridorKey2.0). It is not affiliated. The extension uses an optimised fork [🔗](https://github.com/31samu/CorridorKey2.0). It gives you a node for the (Sequencer-) Compositor that bakes the analysis.

The universal PyTorch edition provides one install ZIP for Apple Silicon MPS and Windows x64 with NVIDIA CUDA. Both use the same pinned backend fork. Windows still needs testing.\
 **[↓ Download PyTorch Universal](corridorkey_pytorch_compositor-0.8.8.zip?raw=true)**

 Check out the official plugin from CorridorCrew: [Corridorkey.com](https://corridorkey.com/)

 ![preview of the blender compositor node](images/node.webp)

The MLX port has been removed because it is no longer maintained. The last build is archived at [`e74c667`](https://github.com/31samu/CorridorKey2.0_Blender-Node/tree/e74c667/mlx). It used Peter Teravskis' MLX port [🔗](https://github.com/peterteravskis/corridorkey-v2-mlx)
The optimised MPS fork is built on top of Joseph Slinker's work [🔗](https://github.com/jslinker/CorridorKey2.0).

### Performance

M1 Pro, 16 GB · 16 frames at 720p · Single Frame · [all Blender 5.3 benchmarks](performance.md#standard-blender-benchmark)

| Edition | Analyze | Per frame | Peak backend memory |
| --- | ---: | ---: | ---: |
| MLX 0.4.3 | 29.81 s | 1.86 s | 3.94 GiB |
| PyTorch MPS 0.5.1 · Stock | 98.42 s | 6.15 s | 7.41 GiB |
| PyTorch MPS 0.8.2 · FP16, Larger Batches, Fast Stage 2, Native MPSGraph | 27.72 s | 1.73 s | 3.49 GiB |

Times are medians of three timed bakes after one warm-up.

### notes

To use it, install the extension, then under the add-on preferences download the backend.  
  
I want to support more platforms (although I can’t test that so contributions are welcome) but feel free to take anything and do what you want with it. I only wanted to use this amazing keyer in blender, I’m also happy if someone else does a better job (although I think I've done a pretty good job).
  
This repository only hosts the blender add-on framework and workings, the actual keyer is hosted elsewhere (https://github.com/31samu/CorridorKey2.0) and has to be downloaded separately (the extension can do it for you).  

Roadmap:
- [x] make the node feature complete
- [x] improve mps performance -> damn, thanks Neon!
- [x] make the baking/caching reliable/stable
- [ ] test on devices that aren't mine
- [x] maintain mlx for now until mps performance is close enough -> is good enough now
- [ ] a separate node/extension for an Apple Vision Node for hints -> SAM might be better

Some notes from the designer:

I really want the image input to be inline with the image output but that's not possible for python extension, only for blender internal ones.\
A big annoyance is that extension nodes such as this one don't show up in the list when dragging from a socket and releasing.

I'd love to release this on the blender extensions platform but due to licensing conflicts and external code downloading/running, this probably won't happen.\
I will consider this project pre-1.0.0 as long as it is largely untested. Pre-1.0 releases do not keep automatic migrations for older nodes, bakes, or outdated backend checkouts. After installing a newer ZIP, click **Update MPS/CUDA Backend** in the add-on preferences and re-add nodes or re-bake if an older file stops working.

This extension was made using AI, if you want to stay away from anything related to it, I totally understand.
