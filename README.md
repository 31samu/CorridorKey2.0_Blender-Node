# CorridorKey2.0 Blender Add-On
![my corridorkey logo](images/corridorkey.png)

### important stuff
  
This is a Blender add-on integration of CorridorKey2.0 by Niko Pueringer [↗](https://github.com/nikopueringer/CorridorKey2.0) and includes Peter Teravskis' MLX port [↗](https://github.com/peterteravskis/corridorkey-v2-mlx) in that version of the extension. It is not affiliated with them.

The universal PyTorch edition [↗](pytorch/README.md) provides one install ZIP for Apple Silicon MPS and Windows x64 with NVIDIA CUDA. Both use the same pinned backend fork. Windows still needs testing.\
**[-> Download PyTorch Universal](pytorch/corridorkey_pytorch_compositor-0.7.2.zip?raw=true)** · [Upgrading from 0.6.6 or earlier](pytorch/Setup.md#upgrading-from-the-mps-extension)

The MLX port [↗](mlx/README.md) is mainly limited in resolution but offers much better perfromance on Apple Silicon (for now).\
[-> Download MLX for Apple Silicon](mlx/corridorkey_mlx_compositor-0.4.11.zip?raw=true)

### Performance

[Blender 5.3 benchmark](performance.md#standard-blender-benchmark) · [Where MPS time goes](performance.md#where-mps-analysis-time-goes) · M1 Pro, 16 GB · 16 frames at 720p · Single Frame

| Edition | Analyze | Per frame | Peak backend memory |
| --- | ---: | ---: | ---: |
| MLX 0.4.3 | 29.81 s | 1.86 s | 3.94 GiB |
| PyTorch MPS 0.6.5 · Larger Batches | 75.20 s | 4.70 s | 5.58 GiB |
| PyTorch MPS 0.6.5 · Larger Batches + Fast Stage 2 | 62.82 s | 3.93 s | 5.58 GiB |

### specifics

The extension gives you a node in the compositor in which you can plug a video sequence and after an analysis it outputs the keyed result as well as a mask.   
To use it, install the extension, then under the add-on preferences download the backend.  
  
I want to improve this further (see roadmap below), including more/better mac implementations upstream and supporting more platforms (although I can’t test that so contribution are welcome) but feel free to take anything and do what you want with it. I only wanted to use this amazing keyer in blender, I’m also happy if someone else does a better job.  
  
This repository only hosts the blender add-on framework and workings, the actual key is hosted elsewhere and has to be downloaded separately (the extension can do it for you).  

![preview of the blender compositor node](images/node.webp)

Roadmap:
- test on a device that isn't mine
- on mlx make model selection regarding resolution and quality clearer
- make it easier to add/download and remove/delete a model in settings
- integrate mlx fullHD and other improved upstream models (they don't exist currently)
- investigate integrated hint and using apple vision
- investigate performance, especially in the first two steps

Some notes from the designer:

I really want the image input to be inline with the image output but that's not possible for python extension, only for blender internal ones. Similarly the dropdown would maybe be better placed ontop but again same story (I believe).\
The biggest annoyance by far is that extension nodes such as this one don't show up in the list when dragging from a socket and releasing.\

I'd love to release this on the blender extensions platform but due to licensing conflicts and external code downloading/running, this probably won't happen.\
I will consider this project pre-1.0.0 as long as it is not feature complete and largely untested.

This extension was made using AI, if you want to stay away from anything related to it, I totally understand.