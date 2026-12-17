# CorridorKey2.0 Blender Add-On
![my corridorkey logo](images/corridorkey.png)
  
This is a Blender add-on integration of CorridorKey2.0 by Niko Pueringer [↗](https://github.com/nikopueringer/CorridorKey2.0). It is not affiliated.

> [!IMPORTANT]
> The universal PyTorch edition [(readme)](pytorch/README.md) provides one install ZIP for Apple Silicon MPS and Windows x64 with NVIDIA CUDA. Both use the same pinned backend fork. Windows still needs testing.\
> **[-> Download PyTorch Universal](pytorch/corridorkey_pytorch_compositor-0.7.10.zip?raw=true)**

The MLX port [(readme)](mlx/README.md) is mainly limited in resolution but offers better performance and lower RAM on Apple Silicon (for now). It uses Peter Teravskis' MLX port [↗](https://github.com/peterteravskis/corridorkey-v2-mlx).

### Performance

[Blender 5.3 benchmark](performance.md#standard-blender-benchmark) · [Where MPS time goes](performance.md#where-mps-analysis-time-goes) · M1 Pro, 16 GB · 16 frames at 720p · Single Frame

| Edition | Analyze | Per frame | Peak backend memory |
| --- | ---: | ---: | ---: |
| MLX 0.4.3 | 29.81 s | 1.86 s | 3.94 GiB |
| PyTorch MPS 0.5.1 · Stock | 98.42 s | 	6.15 s | 7.41 GiB |
| PyTorch MPS 0.7.2 · Optimized, Larger Batches, Fast Stage 2 | 56.94 s	 | 3.56 s | 5.58 GiB |

### specifics

The extension gives you a node in the compositor in which you can plug a video sequence and after an analysis it outputs the keyed result as well as a mask as a bake.   
To use it, install the extension, then under the add-on preferences download the backend.  
  
I want to improve this further, including improving performance on Apple Silicon further and supporting more platforms (although I can’t test that so contributions are welcome) but feel free to take anything and do what you want with it. I only wanted to use this amazing keyer in blender, I’m also happy if someone else does a better job (although I think I've done a pretty good job).
  
This repository only hosts the blender add-on framework and workings, the actual key is hosted elsewhere and has to be downloaded separately (the extension can do it for you).  

![preview of the blender compositor node](images/node.webp)

Roadmap:
- [x] make the node feature complete
- [x] improve mps performance
- [x] make the baking/caching reliable/stable
- [ ] test on devices that aren't mine
- [ ] maintain mlx for now until mps performance is close enough
- [ ] a separate node/extension for an Apple Vision Node for hints

Some notes from the designer:

I really want the image input to be inline with the image output but that's not possible for python extension, only for blender internal ones.\
A big annoyance is that extension nodes such as this one don't show up in the list when dragging from a socket and releasing.\

I'd love to release this on the blender extensions platform but due to licensing conflicts and external code downloading/running, this probably won't happen.\
I will consider this project pre-1.0.0 as long as it is largely untested.

This extension was made using AI, if you want to stay away from anything related to it, I totally understand.