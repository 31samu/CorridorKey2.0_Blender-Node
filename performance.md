# CorridorKey performance

> [!NOTE]
> This is SLOP documentation, feel free to parse but be prepared!

**PyTorch 0.9.24 analyzed 16 frames at 720p in 15.97 s with native MPSGraph (1.00 s/frame cold including Blender input baking, model loading, inference, export and result loading; 13.96 s processing and export, 0.87 s/frame) and 19.02 s with PyTorch attention (PIZ EXR).** The [Blender benchmark](#standard-blender-benchmark) runs on a 16 GB Apple M1 Pro.

[0.9.24 benchmark](#bundled-benchmark-in-0924) · [0.9.22 benchmark](#bundled-benchmark-in-0922) · [0.9.1 benchmark](#bundled-benchmark-in-091) · [0.7.12 startup](#mps-startup-in-0712) · [0.7.11 inference](#mps-inference-in-0711) · [0.7.3 startup](#mps-startup-in-073) · [Version comparison](#mps-version-comparison) · [Time by phase](#where-mps-analysis-time-goes) · [MLX and MPS benchmarks](#standard-blender-benchmark) · [Optimization results](#optimization-results) · [Test method](#standard-test-for-future-runs) · [Experiment notes](#experiment-notes)

## Bundled benchmark in 0.9.24

Both attention modes ran back to back (`Run.command both`) on the same 16 GB M1 Pro with backend `e2ea236` (overlapped Blender input baking and backend model startup, vectorized half4 7×7 depthwise and RMSNorm Metal kernels, fused RMSNorm + RoPE, fused 2D CSwin and T=1 Swin3D paths, pre-transposed Metal `Downsample4`, banded FP16 overlap-add Stage 2 reconstruction, pure-FP16 MoGe and RVM with parallel foundation loading and native SDPA, in-memory feature/baton reuse, B=2 single-frame Stage 1 batching, and zero-GC weakref packed weight release).

### 720p (16 frames, frames 17–32)

| Attention | Three Analyze times (s) | Median Analyze | Per frame | Median startup | Median processing and export | Median peak backend memory |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Native MPSGraph | 16.834, 15.840, 15.968 | **15.968 s** | 0.998 s | 1.795 s | 13.955 s | 3.823 GiB |
| PyTorch | 19.024, 18.521, 20.803 | **19.024 s** | 1.189 s | 1.647 s | 17.132 s | 3.867 GiB |

Compared with 0.9.22 (`99bfc71`), median 720p Analyze dropped by **3.91 s (-19.7%)** with native MPSGraph (processing and export fell to **13.96 s** / **0.87 s/frame** and cold Analyze reached **0.998 s/frame**) and by **3.42 s (-15.2%)** with PyTorch attention. Overlapping Blender baking with backend startup accounts for ~1.55 s of the cold Analyze saving; `Median startup` includes waiting for the concurrent bake to finish.

### 4K check (2 frames, frames 17–18 scaled to 3840 × 2160)

| Attention | Analyze (2 frames) | Per frame | Startup | Processing and export | Peak backend memory |
| --- | ---: | ---: | ---: | ---: | ---: |
| Native MPSGraph | **26.963 s** | 13.482 s | 2.090 s | 24.391 s | 7.893 GiB |
| PyTorch | 69.518 s | 34.759 s | 1.545 s | 67.128 s | 15.600 GiB |

Compared with 0.9.22 (`99bfc71`), native 4K Analyze dropped by **4.07 s (-13.1%)** and peak backend memory fell by **1.64 GiB** (from 9.534 GiB to 7.893 GiB).

Both tests used Blender 5.3.0, macOS 27.2.1, PyTorch 2.9.1, extension 0.9.24, backend `e2ea236`, optimized FP16, Larger Batches, Single Frame, 0.5 live despill and PIZ half-float EXRs with fresh workers per bake. The 720p rows exclude one warm-up run per attention mode; the 4K rows are one timed run after the 720p runs.

## Bundled benchmark in 0.9.22

The [benchmark kit](benchmark/README.md) switched to PIZ half-float EXRs (the new default) and added a single 2-frame 4K check scaled from *Tears of Steel* shot 07_3b. Both attention modes ran back to back (`Run.command both`) on the same 16 GB M1 Pro with backend `99bfc71` (Swin Metal gather/scatter and rearrangement kernels, unshifted padded Swin routing, C-RADIO FP16 with native SDPA and cached positional embeddings, banded 4K `PatchifyConv`, unchunked native full spatial attention, 4-worker EXR writes and PIZ compression).

### 720p (16 frames, frames 17–32)

| Attention | Three Analyze times (s) | Median Analyze | Per frame | Median startup | Median processing and export | Median peak backend memory |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Native MPSGraph | 21.458, 19.877, 19.621 | **19.877 s** | 1.242 s | 1.629 s | 16.494 s | 3.555 GiB |
| PyTorch | 22.447, 22.296, 22.526 | **22.447 s** | 1.403 s | 1.255 s | 19.501 s | 3.566 GiB |

Compared with 0.9.1 (`e51434b`, ZIP, PyTorch attention at 29.507 s), median 720p Analyze with PyTorch attention dropped by **7.06 s (-23.9%)**.

### 4K check (2 frames, frames 17–18 scaled to 3840 × 2160)

| Attention | Analyze (2 frames) | Per frame | Startup | Processing and export | Peak backend memory |
| --- | ---: | ---: | ---: | ---: | ---: |
| Native MPSGraph | **31.031 s** | 15.515 s | 1.476 s | 27.615 s | 9.534 GiB |
| PyTorch | 71.420 s | 35.710 s | 1.392 s | 67.843 s | 15.493 GiB |

Both tests used Blender 5.3.0, macOS 27.2.1, PyTorch 2.9.1, extension 0.9.22, backend `99bfc71`, optimized FP16, Larger Batches, Single Frame, 0.5 live despill and PIZ half-float EXRs with fresh workers per bake. The 720p rows exclude one warm-up run per attention mode; the 4K rows are one timed run after the 720p runs.

## Bundled benchmark in 0.9.1

The [benchmark kit](benchmark/README.md) includes *Tears of Steel* shot 07_3b. The same 16 GB M1 Pro ran the bundled clip first and the earlier Pexels clip second. Each test used a fresh worker per bake, one excluded warm-up and three timed runs. The 0.47 s difference between medians was smaller than the variation within either set of runs.

| Clip | Three Analyze times (s) | Median Analyze | Median startup | Median processing and export | Median peak backend memory |
| --- | --- | ---: | ---: | ---: | ---: |
| Tears of Steel 07_3b | 30.341, 29.507, 29.299 | 29.507 s | 1.670 s | 26.052 s | 3.494 GiB |
| Pexels pink outfit | 30.145, 29.972, 29.297 | 29.972 s | 1.615 s | 26.114 s | 3.494 GiB |

Both tests used Blender 5.3.0, backend `e51434b`, identical model files, PyTorch attention, optimized FP16, Larger Batches and Single Frame at 1280 × 720, frames 17–32. Analyze includes Blender input baking and result loading. Some model loading overlaps processing. Use the same clip for device comparisons.

## Stage 2 batch size with 0.9.1 on MPS

**Keep Stage 2 at one frame on the 16 GB M1 Pro.** It had the lowest median Stage 2 and export time at both resolutions. At full resolution, four frames raised median peak memory by 2.62 GiB. All 288 timed EXRs matched their respective frame in the first batch-1 run at the same resolution by SHA-256.

| Analysis resolution | Batch | Stage 2 and export, three runs (s) | Median (s) | Median backend (s) | Median peak (GiB) |
| --- | ---: | --- | ---: | ---: | ---: |
| 100% | 1 | 14.014, 13.385, 14.028 | 14.014 | 29.54 | 3.495 |
| 100% | 2 | 14.905, 14.154, 14.589 | 14.589 | 31.11 | 3.946 |
| 100% | 4 | 16.182, 14.504, 14.539 | 14.539 | 29.84 | 6.117 |
| 50% | 1 | 7.518, 7.209, 7.255 | 7.255 | 17.71 | 3.407 |
| 50% | 2 | 7.640, 7.551, 7.428 | 7.551 | 17.89 | 3.396 |
| 50% | 4 | 8.426, 7.798, 7.783 | 7.798 | 19.68 | 3.406 |

Apple M1 Pro, macOS 27.2.1, PyTorch 2.9.1, backend `e51434b`, optimized FP16, PyTorch attention, Larger Batches, Single Frame (window and stride 1), low VRAM, no hints or backend despill. The CLI read the same 16 Blender-baked linear frames from `pink-outfit-720p.mp4` (17–32, 25 fps). Model inputs were padded to 1280 × 768 or 640 × 384. Both scales produced 1280 × 720 ZIP half-float RGBA EXRs.

Each trial used a fresh process with `MallocLargeCache=0`. After one excluded batch-1 warm-up per resolution, batch order rotated through 1/2/4, 2/4/1 and 4/1/2, alternating resolution within each pair. The Stage 2 timer ran from an MPS synchronization before phase 2 setup through export, cleanup and final synchronization. macOS `/usr/bin/time -l` measured process launch through exit and peak process footprint. Timings exclude Blender baking and result loading. These results cover one clip and GPU with native MPSGraph disabled.

## Public beta 0.9.0

The packaged [benchmark](benchmark/README.md) verified the reference frames prepared from the Pexels original. On an M1 Pro with 16 GB, macOS 27.2.1 and Blender 5.3.0, median Analyze time was **26.37 s** (1.65 s per frame), including input baking through result loading. Median backend time was 24.42 s and median peak backend footprint was 3.50 GiB.

The test used backend `463ef95`, PyTorch 2.9.1, native MPSGraph, optimized FP16, Larger Batches and Single Frame. The scene compositor analyzed frames 17–32 at 25 fps, 1280 × 720 padded to 1280 × 768. Each of the three timed bakes and the excluded warm-up used a fresh worker.

## Portable benchmark in 0.8.14

The [portable runner](benchmark/README.md) measured **24.13 s** median Analyze time (1.51 s per frame), 22.57 s median backend time and 3.49 GiB median peak backend footprint. Analyze includes input baking through loading results. One warm-up preceded three timed runs with fresh workers.

The M1 Pro with 16 GB ran macOS 27.2.1, Blender 5.3.0, extension 0.8.14 and backend `463ef95` in an isolated runtime using the existing PyTorch 2.9.1 environment. The scene compositor used frames 17–32 of `pink-outfit-720p.mp4` at 25 fps (1280 × 720 padded to 1280 × 768), Single Frame, optimized FP16, Larger Batches and native MPSGraph attention.

## Standard 720p test in 0.8.13

Apple M1 Pro, 16 GB, macOS 27.2.1, Blender 5.3.0, managed backend `eeeb131`, PyTorch 2.9.1. The scene compositor analyzed frames 17–32 of `pink-outfit-720p.mp4` at 25 fps (1280 × 720, padded to 1280 × 768). Both modes used Single Frame, Larger Batches, optimized FP16, no hints, 0.5 live despill and ZIP half-float EXRs. Each bake started a fresh worker. Analyze includes input baking through result loading. Each median excludes one warm-up.

| Attention | Three timed bakes (s) | Median Analyze | Per frame | Median backend | Median peak backend memory |
| --- | --- | ---: | ---: | ---: | ---: |
| PyTorch | 27.392, 27.870, 28.128 | 27.87 s | 1.74 s | 26.26 s | 3.49 GiB |
| Native MPSGraph | 23.665, 23.902, 24.343 | 23.90 s | 1.49 s | 22.35 s | 3.48 GiB |

### M1 iMac comparison

The same 0.8.13 benchmark ran with PyTorch attention on both 16 GB Macs. The M1 iMac used macOS 26.7.2 and Blender 5.3.1. The M1 Pro used macOS 27.2.1 and Blender 5.3.0. Both used backend `eeeb131` and identical model files. The M1 Pro row below is a separate run with the same revised benchmark script as the iMac.

| Mac | Three timed bakes (s) | Median Analyze | Per frame | Median backend | Median peak backend memory |
| --- | --- | ---: | ---: | ---: | ---: |
| M1 iMac | 45.672, 45.378, 46.571 | 45.67 s | 2.85 s | 44.33 s | 3.42 GiB |
| M1 Pro | 27.838, 27.608, 27.148 | 27.61 s | 1.73 s | 26.00 s | 3.48 GiB |

## Larger Batches at 1080p in 0.8.11

Larger Batches raised peak backend memory by 0.15–0.17 GiB in both pairs. The faster setting changed with run order. These short runs include startup and do not establish a sustained throughput advantage.

| Run order | Larger Batches | Blender Analyze | Backend wall time | Peak backend footprint |
| --- | --- | ---: | ---: | ---: |
| 1 | Off | 22.25 s | 20.64 s | 3.94 GiB |
| 2 | On | 21.25 s | 19.06 s | 4.11 GiB |
| 3 | On | 20.45 s | 18.51 s | 4.10 GiB |
| 4 | Off | 20.05 s | 18.16 s | 3.95 GiB |

Blender 5.3.0 ran the 0.8.11 ZIP with backend `eeeb131`, PyTorch 2.9.1 and macOS 27.2.1 on an Apple M1 Pro with 16 GB. We upscaled `pink-outfit-720p.mp4` with Lanczos to 1920 × 1080 before baking frames 17–20 at 25 fps (four frames, padded to 1920 × 1152). This tests the larger working canvas with the original 720p source detail. Each scene compositor run used a fresh worker, Single Frame (window and stride 1), optimized FP16, native MPSGraph attention, fast reconstruction, no hint and ZIP half-float EXRs. Analyze includes input baking through result loading. Backend measurements use macOS `time -l`.

Both pairs gave the same mean absolute alpha difference of 0.000043 and maximum of 0.0347 on a 0–1 scale across 8,294,400 pixels.

## MPS startup in 0.7.12

The [0.7.12 backend](https://github.com/31samu/CorridorKey2.0/commit/5ea6b5377527171eef36712b06154eeae2da509c) streams weights into buffers at the target precision and skips random initialization. In low-memory mode, Stage 1 and Stage 2 load in the background. The first row measures when motion processing can begin. The second also waits for both stages to finish loading.

| Startup milestone | 0.7.11 · `94cf2e2` | 0.7.12 · `5ea6b53` |
| --- | ---: | ---: |
| Foundations ready on MPS | 8.50 s | 3.28 s |
| Foundations ready and both stages loaded on CPU | 8.50 s | 4.24 s |
| Same milestone including imports | 9.59 s | 5.41 s |

We measured three fresh Python processes per backend on a 16 GB Apple M1 Pro with macOS 27.2.1, Python 3.12.16 and PyTorch 2.9.1, alternating the two versions with the same local weights. The table shows medians for the FP16 path. The first two timings start at `load_model`. The probe synchronized MPS after low-memory phase 1 setup and waited for deferred loading before starting any frame processing. The filesystem cache was left intact.

The [standard benchmark](#standard-blender-benchmark) and [cold and repeat tests](#mps-version-comparison) used the packaged 0.7.12 ZIP after a managed backend update from 0.7.11. Blender 5.3.0 baked frames 17–32 of `pink-outfit-720p.mp4` at 25 fps, 1280 × 720 padded to 1280 × 768. Both attention modes used Single Frame (window and stride 1), Larger Batches, FP16 stages, fast reconstruction, no hint and live Blender despill at 0.5.

## Blender Analyze in 0.7.11

| MPS attention | Cold Analyze | Cold / frame | Repeat Analyze | Repeat / frame |
| --- | ---: | ---: | ---: | ---: |
| PyTorch | 41.83 s | 2.61 s | 30.27 s | 1.89 s |
| Async native MPSGraph | 35.17 s | 2.20 s | 23.73 s | 1.48 s |

Each row is one [cold and repeat pair](#measuring-model-reuse) with **Keep Model Loaded** enabled. Each repeat used a fresh result directory and the same worker process. All 16 ZIP half-float RGBA EXRs matched their cold counterparts by SHA-256 within each pair. The native cold log printed `Failed to import MPS module` 23 times. Both native runs reported MPSGraph enabled and completed. For peak memory and backend times with fresh workers, see the [standard benchmark](#standard-blender-benchmark).

Blender 5.3.0 ran the packaged 0.7.11 ZIP with backend `94cf2e2` on an Apple M1 Pro with 16 GB, macOS 27.2.1, Python 3.12.16 and PyTorch 2.9.1. The scene compositor baked frames 17–32 of `pink-outfit-720p.mp4` at 25 fps, 1280 × 720 padded to 1280 × 768. Both pairs used Single Frame (window and stride 1), Larger Batches, optimized FP16 stages, fast reconstruction, no hint and live Blender despill at 0.5.

## MPS inference in 0.7.11

**Warm standalone backend time fell from 37.59 s to 20.70 s (1.82×) with async native `MPSGraph` attention, and to 24.74 s (1.52×) without Xcode.** Cold total time (including model loading) fell from 45.70 s to 29.40 s with native attention and 35.63 s without it.

The [0.7.11 backend](https://github.com/31samu/CorridorKey2.0/commit/94cf2e2550c464c73efd3cfa0e2e1b879d96f601) adds `--mps_fp16` (pure FP16 Stage 1 and Stage 2 without autocast, keeping frozen foundations on the BF16-weight path and preserving FP32 RoPE periods before `.half()`), on-demand Metal kernels via `torch.mps.compile_shader` (RMSNorm, exact-rounding RoPE, fused SwiGLU `silu(gate) * up`, NHWC 7×7 depthwise convolutions and length-grouped shifted Swin gather/scatter), asynchronous `MPSGraph` attention using `addCompletedHandler:` storage retention, `F.unfold` + `F.linear` for large strided convolutions, skipped unused Stage 1 `bottleneck` and `aux` heads, memory-bounded attention unchunking (widening full-spatial chunks only when native `MPSGraph` is active), and up to 256 MiB of cloned CPU frame caching between Stage 1 and Stage 2.

| Configuration | Cold total | Warm (16 frames) | Warm / frame | Peak backend memory |
| --- | ---: | ---: | ---: | ---: |
| Previous BF16 (`35f9f36`), no native | 45.70 s | 37.59 s | 2.35 s | 4.54 GiB |
| `--mps_bf16`, no native | 40.52 s | 31.14 s | 1.95 s | 5.54 GiB |
| `--mps_fp16`, no native | 35.63 s | 24.74 s | 1.55 s | 5.73 GiB |
| `--mps_fp16`, async native `MPSGraph` | 29.40 s | 20.70 s | 1.29 s | 4.87 GiB |

Apple M1 Pro, 16 GB, macOS 27.2.1, Python 3.12, PyTorch 2.9.1. Standalone backend timings on 16 frames of `pink-outfit-720p.mp4` (1280 × 768 padded), Single Frame (`hann_chunk=1, hann_stride=1`), `low_vram` Larger Batches (`query_chunk=512`, `swin_window_batch=4`, `mlp_chunk_tokens=16384`), `mps_fast_reconstruction` on, zero backend despill, ZIP half-float RGBA EXR output. Blender input baking and result loading are excluded, so these numbers are not directly comparable to the full Blender Analyze table below. Warm runs reuse the loaded model after calling `model.cpu()` and `torch.mps.empty_cache()` between passes, matching `model_worker.py`. Single run per configuration; the two non-native rows were re-measured after tightening non-native full-spatial chunk widening (`0e76eaa`), before the two small correctness fixes in `94cf2e2`.

**Overlapping four-frame check.** On 6 frames of `pink-outfit-720p.mp4` with `hann_chunk=4, hann_stride=2`, `r0` inference fell from 17.91 s to 12.37 s in the first check (peak 6.26 → 5.54 GiB) and from 17.55 s to 11.58 s in the follow-up check (peak 6.31 → 6.56 GiB).

**Output verification against FP32.** Across four single-frame clips (`pink-outfit`, `stunt-motion-blur` at 4× linear gain HDR, `pink-vertical` at 768 × 1280 and `woman-at-table`), activations peaked at 14.4 in Stage 1 and 13.7 in Stage 2. Pure FP16 with `MPSGraph` was closer to the FP32 reference than the previous BF16 path on every clip (peak alpha error 0.0051–0.0390 vs 0.0214–0.2036, 0.0000% of pixels > 0.10, all outputs finite). Repeat 4-frame runs matched byte for byte by SHA-256 on both async `MPSGraph` and non-native FP16.

## MPS startup in 0.7.3

**Median cold startup fell from 11.92 s to 7.54 s, saving 4.38 s (37%).** With Optimize MPS Inference enabled, the [updated backend](https://github.com/31samu/CorridorKey2.0/commit/b77df40bb346d7fffa99eed817bf4849d1cbc44c) assigns checkpoint weights to empty stage structures, loads just the MoGe encoder when compatible and converts weights on CPU before transferring them to Metal. It needs no additional disk cache.

| Backend | Three fresh processes | Median |
| --- | --- | ---: |
| 0.7.2 · `416c342` | 12.06, 11.60, 11.92 s | 11.92 s |
| 0.7.3 · `b77df40` | 7.80, 7.54, 7.41 s | 7.54 s |

Apple M1 Pro, 16 GB, Python 3.12, PyTorch 2.9.1, MPS BF16, Fast Stage 2 Reconstruction on and native attention off. The order was old, new, new, old, old, new. Timing started before backend imports and ended after synchronized low-memory device setup. Weights were on disk and the OS file cache was left intact. No frames were processed in these startup timings. Blender baking and inference are excluded.

All 1,553 named parameters and 22 buffers matched 0.7.2 exactly after device setup. Separate four-frame 1280 × 720 tests (1280 × 768 padded) matched every half-float ZIP EXR byte for byte in Single Frame with Larger Batches and fast reconstruction, and in Automatic with standard reconstruction. Automatic selected a one-frame window and stride here. Its reported budget changed from 2.5 to 3.0 GB, so the selected window may differ near a memory threshold.

**Blender 5.3.0 verification.** The 0.7.3 ZIP analyzed the standard 16 frames at 1280 × 720, padded to 1280 × 768, with Single Frame, Larger Batches, fast reconstruction and no hints. Each run started a new process. All 16 ZIP half-float cutout EXRs in every run matched the previous 0.7.2 benchmark byte for byte.

| Backend in run order | Model preparation and input probing | Full Analyze | Peak backend memory |
| --- | ---: | ---: | ---: |
| 0.7.3 | 14.26 s | 70.65 s | 4.36 GiB |
| 0.7.2 | 15.54 s | 70.13 s | 5.58 GiB |
| 0.7.3 | 10.12 s | 50.19 s | 4.56 GiB |

The last two runs used the same Blender session. Full Analyze includes baking and publishing the result. Inference time varied substantially, so use the isolated startup medians above to estimate the loader's contribution.

**Overlapping the bake and model load** remains experimental. With Blender 5.3.0 baking three 1280 × 720 inputs, serial runs took 11.72 and 17.25 s through both process exits. Concurrent runs took 10.33 and 10.26 s. No inference ran. The serial bakes took 2.06 and 1.96 s, which caps the time overlap could save on this scene. The last serial run spent 7.75 s preparing MPS alone. The extra variation and unmeasured peak memory make the benefit uncertain.

## What changed in 0.7.2

The [updated MPS backend](https://github.com/31samu/CorridorKey2.0/commit/416c342678898110ad85882548ce77639f5060ca) reuses the indices that group image patches into attention windows. With **Optimize MPS Inference** enabled, it also runs large matrix projections in FP32 while storing weights in BF16. It keeps the original calculation when an FP32 input or output would exceed 128 MiB. The two changes saved **7.16 s with the model already loaded** in the paired test.

## MPS version comparison

| Blender Analyze · 16 frames | Cold start | Repeat with model loaded |
| --- | ---: | ---: |
| 0.7.1 | 60.27 s | 47.07 s |
| 0.7.2 | 52.58 s | 39.91 s |
| 0.7.11 · PyTorch attention | 41.83 s | 30.27 s |
| 0.7.11 · Native MPSGraph | 35.17 s | 23.73 s |
| 0.7.12 · PyTorch attention | 32.87 s | 29.54 s |
| 0.7.12 · Native MPSGraph | 28.48 s | 24.69 s |
| 0.9.24 · PyTorch attention | 18.99 s | 17.84 s |
| 0.9.24 · Native MPSGraph | 15.45 s | 14.40 s |

From 0.7.1 to 0.7.2, cold Analyze time fell by 7.68 s (12.8%) and repeat time fell by 7.16 s (15.2%).

**Output quality in 0.7.2.** All 16 EXRs matched 0.7.1 byte for byte. The portrait, bright motion blur, four-frame and Automatic checks also matched. [See verification results](#output-verification).

Each row shows one cold and repeat pair in a separate session with Single Frame, Larger Batches and fast reconstruction. Versions 0.7.11 onward used FP16 stages (0.9.24 also runs frozen foundations in FP16 and uses *Tears of Steel* shot 07_3b with PIZ half-float EXRs; all 16 cold and repeat EXRs matched by SHA-256 within each pair). Earlier versions used BF16. A **cold start** launches a new worker with weights already on disk. A **repeat** reuses that worker with a fresh result cache. Savings use unrounded times.

## Where MPS analysis time goes

**Stage 1 and Stage 2 accounted for 80% of a repeat analysis in 0.7.2.** In 0.7.2, keeping the model loaded saved 12.68 s overall. Blender still bakes the input, extracts features and processes every frame again.

### One analysis from click to result

| Phase · cold / repeat | 0.7.1 | 0.7.2 | 0.7.11 · PyTorch attention | 0.7.11 · Native MPSGraph | 0.7.12 · PyTorch attention | 0.7.12 · Native MPSGraph | 0.9.24 · PyTorch attention | 0.9.24 · Native MPSGraph |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Bake inputs in Blender | 1.75 s / 2.15 s | 1.51 s / 2.08 s | 1.79 s / 2.39 s | 1.73 s / 1.65 s | 1.85 s / 2.28 s | 1.61 s / 2.37 s | 1.59 s / 1.49 s | 1.57 s / 1.51 s |
| Prepare model and inspect input | 13.10 s / 0.88 s | 12.92 s / 0.82 s | 12.09 s / 1.09 s | 11.14 s / 0.87 s | 4.19 s / 1.29 s | 3.80 s / 0.82 s | 0.20 s / 0.30 s | 0.28 s / 0.20 s |
| Extract motion features | 1.15 s / 1.10 s | 1.31 s / 1.37 s | 1.63 s / 1.20 s | 1.36 s / 1.38 s | 1.87 s / 1.35 s | 1.82 s / 1.14 s | shared below | shared below |
| Extract features and prepare Stage 1 | 4.02 s / 3.45 s | 3.79 s / 3.39 s | 4.29 s / 3.77 s | 3.59 s / 3.00 s | 3.77 s / 3.60 s | 3.54 s / 3.02 s | 2.41 s / 1.89 s | 2.53 s / 1.72 s |
| Stage 1 · process temporal windows | 14.87 s / 14.46 s | 12.56 s / 11.92 s | 7.79 s / 7.69 s | 6.09 s / 5.79 s | 7.08 s / 7.01 s | 6.54 s / 6.20 s | 3.87 s / 3.74 s | 3.35 s / 3.30 s |
| Stage 2 · refine, reconstruct and export EXRs | 25.16 s / 24.79 s | 20.25 s / 20.15 s | 13.88 s / 13.89 s | 11.02 s / 10.77 s | 13.98 s / 13.87 s | 11.02 s / 10.91 s | 10.83 s / 10.35 s | 7.63 s / 7.58 s |
| Clean up and load results in Blender | 0.21 s / 0.24 s | 0.24 s / 0.17 s | 0.36 s / 0.24 s | 0.24 s / 0.26 s | 0.14 s / 0.12 s | 0.14 s / 0.23 s | 0.09 s / 0.07 s | 0.10 s / 0.09 s |
| **Analyze** | 60.27 s / 47.07 s | 52.58 s / 39.91 s | 41.83 s / 30.27 s | 35.17 s / 23.73 s | 32.87 s / 29.54 s | 28.48 s / 24.69 s | 18.99 s / 17.84 s | 15.45 s / 14.40 s |

In 0.7.12 onward, motion processing starts while the stage weights load. In 0.9.24, cold starts also overlap backend startup with Blender input baking (so the `Prepare model and inspect input` cold cell reflects only the remaining time after baking finishes), and RVM and the frozen vision models share a single decoding pass (shown combined in `Extract features and prepare Stage 1`).

**Stage 2 contributed the largest saving from 0.7.1 to 0.7.2.** On repeat it took 4.64 s less, while Stage 1 took 2.54 s less. The two stages together fell from 39.25 to 32.07 s. Stage 2 includes transfers and overlapping writes. Log polling every 50 ms makes the phase boundaries approximate. [Timing method](#measuring-model-reuse).

## Standard Blender benchmark

Blender 5.3.0 · Apple M1 Pro · 16 GB unified memory · 16 frames at 25 fps

Times are **medians of three timed bakes** after one warm-up. Versions 0.7.11 onward used fresh workers with Keep Model Loaded off. [Model reuse](#mps-version-comparison) was tested separately. [Release settings](#release-settings)

- **Analyze** includes baking in Blender, running the backend and loading results.
- **Backend** measures the part of Analyze from worker launch to exit.
- **Peak** is the highest backend memory footprint during the three timed runs.

### PyTorch MPS at 1280 × 720

PyTorch 2.9.1 · FP16 stages from 0.7.11 onward, BF16 in earlier versions · 1280 × 768 padded canvas · Single Frame unless specified
Starting with 0.9.22 the bench uses PIZ instead of ZIP and a Tears of Steel clip, which should still be very comparible but is open source.

| Version | Settings | Analyze | Per frame | Backend | Peak |
| --- | --- | ---: | ---: | ---: | ---: |
| 0.9.24 | Larger Batches, Fast Stage 2, Native MPSGraph | **15.97 s** | 1.00 s | 15.88 s | 3.83 GiB |
| 0.9.24 | Larger Batches, Fast Stage 2, PyTorch attention | **19.02 s** | 1.19 s | 18.93 s | 3.87 GiB |
| 0.9.22 | Larger Batches, Fast Stage 2, Native MPSGraph | 19.88 s | 1.24 s | 18.29 s | 3.56 GiB |
| 0.9.22 | Larger Batches, Fast Stage 2, PyTorch attention | 22.45 s | 1.40 s | 20.90 s | 3.58 GiB |
| 0.9.0 | Larger Batches, Fast Stage 2, Native MPSGraph | 26.37 s | 1.65 s | 24.42 s | 3.50 GiB |
| 0.8.13 | Larger Batches, Fast Stage 2, Native MPSGraph | 23.90 s | 1.49 s | 22.35 s | 3.48 GiB |
| 0.8.13 | Larger Batches, Fast Stage 2, PyTorch attention | 27.87 s | 1.74 s | 26.26 s | 3.49 GiB |
| 0.8.2 | Larger Batches, Fast Stage 2, Native MPSGraph | 27.72 s | 1.73 s | 25.98 s | 3.49 GiB |
| 0.8.2 | Larger Batches, Fast Stage 2, PyTorch attention | 32.61 s | 2.04 s | 30.56 s | 3.50 GiB |
| 0.7.12 | Larger Batches, Fast Stage 2, Native MPSGraph | 28.80 s | 1.80 s | 26.36 s | 5.70 GiB |
| 0.7.12 | Larger Batches, Fast Stage 2, PyTorch attention | 33.33 s | 2.08 s | 30.93 s | 5.80 GiB |
| 0.7.11 | Larger Batches, Fast Stage 2, native MPSGraph | 35.64 s | 2.23 s | 33.17 s | 4.85 GiB |
| 0.7.11 | Larger Batches, Fast Stage 2, PyTorch attention | 40.73 s | 2.55 s | 38.48 s | 5.76 GiB |
| 0.7.2 | Optimized, Larger Batches, Fast Stage 2 | 56.94 s | 3.56 s | 54.59 s | 5.58 GiB |
| 0.6.5 | Optimized, Larger Batches, Fast Stage 2 | 62.82 s | 3.93 s | 60.83 s | 5.58 GiB |
| 0.6.5 | Optimized, Larger Batches | 75.20 s | 4.70 s | 72.90 s | 5.58 GiB |
| 0.6.0 | Optimized, Larger Batches, native attention | 69.79 s | 4.36 s | 67.92 s | 5.59 GiB |
| 0.6.0 | Optimized, Larger Batches | 73.38 s | 4.59 s | 71.26 s | 5.58 GiB |
| 0.5.2 | Larger Batches, native attention | 80.61 s | 5.04 s | 78.30 s | 7.41 GiB |
| 0.5.2 | Larger Batches | 85.45 s | 5.34 s | 82.97 s | 7.42 GiB |
| 0.5.1 | Native attention | 85.69 s | 5.36 s | 83.30 s | 7.41 GiB |
| 0.5.1 | Stock, Four Frames | 98.43 s | 6.15 s | 93.86 s | 7.46 GiB |
| 0.5.1 | Stock | 98.42 s | 6.15 s | 95.86 s | 7.41 GiB |

The packaged 0.8.2 extension used [backend `453e095`](https://github.com/31samu/CorridorKey2.0/commit/453e095e0e7462d0c6c2a1d80eaca5aefe8b6dc4) on macOS 27.2.1 with Python 3.12.16. Both modes used [the standard clip and frame range](#standard-test-for-future-runs) with a one-frame window and stride. Peak backend memory fell from 5.70 to 3.49 GiB with native MPSGraph and from 5.80 to 3.50 GiB with PyTorch attention compared with 0.7.12.

**0.7.2 runs** · Warm-up 57.978 s · Timed runs 57.092, 56.691, 56.937 s

Keep Model Loaded and native attention were off for 0.7.2. Every run used a new process and cache directory. All four sets of EXRs matched the 0.7.1 reference.

### MLX

Mixed FP16 · Three 16-bit PNG sequences per analysis

| Version | Canvas | Stage 1 | Analyze | Per frame | Backend | Peak |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 0.4.3 | 1280 × 720 | Single Frame | 29.81 s | 1.86 s | 26.92 s | 3.94 GiB |
| 0.4.3 | 1280 × 720 | Four Frames | 33.22 s | 2.08 s | 30.30 s | 4.31 GiB |
| 0.4.3 | 1536 × 1024 | Single Frame | 47.30 s | 2.96 s | 42.32 s | 4.21 GiB |
| 0.4.3 | 1536 × 1024 | Four Frames | 52.76 s | 3.30 s | 47.68 s | 4.81 GiB |
| 0.4.0 | 1280 × 720 | Single Frame | 29.23 s | 1.83 s | 26.48 s | 3.93 GiB |

MLX 0.4.3 took 11.4% longer with Four Frames at 720p and 11.6% longer at 1536 × 1024. The two editions write different outputs, so these results compare complete Blender workflows.

<details>
<summary>Benchmark settings, historical run times and pixel differences</summary>

- **MPS.** At 720p, stock MPS 0.5.1 took 3.37× as long as MLX 0.4.0 in Single Frame. Four Frames took about the same time as Single Frame on MPS. Native MPSGraph attention reduced the stock single-frame time by 12.9%. In MPS 0.5.2, Larger Batches reduced the stock 0.5.1 time by 13.2%, and both options together reduced it by 18.1% to 80.61 s.
- **MPS 0.6.0.** With Larger Batches, median Analyze time was 14.1% lower than the earlier 0.5.2 result with the same window and batch sizes. The two versions ran in separate sessions. With 0.6.0, enabling native attention reduced median Analyze time by another 4.9% with little change in memory use.
- **MPS 0.6.5.** Fast Stage 2 Reconstruction saved 12.38 s (16.5%) of median Analyze time. Peak backend memory rounded to 5.58 GiB and output size to 53.60 MiB in both modes.
- **MPS 0.7.11.** With [the same clip and inference settings](#blender-analyze-in-0711), PyTorch attention took 40.660 s to warm up, then 41.480, 40.727 and 39.308 s. Native MPSGraph took 35.127 s to warm up, then 34.975, 36.786 and 35.641 s. Each native log reported MPSGraph enabled and printed `Failed to import MPS module` 23 times. All 128 EXRs matched the corresponding files from the paired tests by SHA-256 within each configuration.

- **MPS 0.7.12 · PyTorch attention.** Warm-up took 32.800 s. The three timed bakes took 31.727, 33.506, 33.327 s.
- **MPS 0.7.12 · Native MPSGraph.** Warm-up took 29.004 s. The three timed bakes took 28.800, 29.015, 28.608 s.
- **MPS 0.8.2 · PyTorch attention.** Warm-up took 34.692 s. The three timed bakes took 34.785, 32.511, 32.611 s.
- **MPS 0.8.2 · Native MPSGraph.** Warm-up took 28.951 s. The three timed bakes took 27.263, 27.940, 27.717 s.

#### Test notes

Backend wall time includes model loading and output writes. Peak backend footprint is the highest macOS `time -l` peak memory footprint among the three timed backend processes. MLX wrote cutout, despilled foreground, and raw foreground as 16-bit PNGs. MPS used PyTorch 2.9.1. Earlier builds wrote separate cutout and foreground EXRs. Versions 0.6.5 and 0.7.2 wrote one ZIP half-float RGBA EXR per frame. The MLX backend reports its 24 fps default for PNG sequences even though the Blender scene ran at 25 fps. The 720p model padded to 1280 × 768. For 1536 × 1024, Blender fit the same 16:9 footage at 1536 × 864 inside the larger canvas.

The optional MPSGraph kernel was built in a scratch checkout with the same model files and batch sizes as stock single-frame MPS. All four bakes completed and logged that native attention was enabled. The logs also printed `Failed to import MPS module`. In the two median-time single-frame runs, the absolute alpha difference averaged 0.00035 on a 0–1 scale. About 0.026% of pixels differed by more than 0.10.

The 0.5.2 Larger Batches preset raised full-attention query chunks from 128 to 512 tokens, Swin batches from 1 to 4, and MLP chunks from 4,096 to 16,384 tokens. Compared with the median stock MPS run, mean absolute alpha differences were 0.00021 with Larger Batches and 0.00038 with both options. One pixel differed by more than 0.10 with Larger Batches alone. With both options, 0.029% of pixels exceeded that threshold.

The MPS 0.5.2 runs used the same benchmark in a separate session. Their warm-ups took 114.88 s with Larger Batches and 124.22 s with both options.

The packaged 0.6.0 extension used the [MPS fork](https://github.com/31samu/CorridorKey2.0/tree/07d531d60252c963fa7c3a42c03ccfb7dd5b9da6) with Optimize MPS Inference on, temporary frame caching off, native attention off and automatic deletion of temporary input copies on. The warm-up took 76.65 s. The three timed runs took 73.948, 73.152 and 73.375 s. All 32 half-float EXRs in each run matched the original backend’s Single Frame reference by SHA-256.

The matching 0.6.0 native attention test used the same Blender setup and model with the optional library enabled in all four logs. The warm-up took 72.21 s. The measured runs took 71.408, 69.792 and 68.277 s. Comparing the two median runs across 16 frames, the mean absolute alpha difference was 0.000393 on a 0–1 scale, the maximum was 0.289 and 0.0304% of pixels differed by more than 0.10. Mean absolute raw foreground channel difference was 0.000482. Native attention remains optional. These measurements precede 0.6.1’s live despill.

#### PyTorch 0.6.5 in Blender

The packaged 0.6.5 extension used [backend 4168bc2](https://github.com/31samu/CorridorKey2.0/tree/4168bc213ac0ec546255decf82c0d307a7b7c898). Optimize MPS Inference, Larger Batches and deletion of temporary inputs were enabled. Native attention was off. The order reversed each round. Each bake used a fresh cache. Timing covered operator execution through result loading, including input baking. The last column estimates the interval from detecting the last Stage 1 window in the log to completion, including Stage 2, export and loading in Blender.

| Reconstruction | Warm-up | Timed Analyze runs (s) | Median after Stage 1 |
| --- | ---: | --- | ---: |
| Standard | 75.990 s | 75.201, 75.222, 71.843 | 38.51 s |
| Fast | 62.605 s | 63.406, 62.498, 62.821 | 26.48 s |

The final interval fell by 31.2%. The four runs within each mode matched by SHA-256. Between modes, 526 of 14,745,600 alpha samples changed, with a maximum absolute difference of 0.00391. Across raw RGB channels, 5,039 samples changed and the maximum difference was 0.05664. The earlier [backend-only test](#fast-stage-2-reconstruction) used a different session and timing scope. Version 0.6.6 only changes the tooltip and version metadata.

</details>

## Optimization results

**Latest experiments** · [Hint edits and feature reuse](#reusing-work-after-a-hint-edit) · [Precision, attention and cropping](#mps-experiments-against-072)

### What worked

| Change | Measured benefit | Trade-off |
| --- | --- | --- |
| [Overlapped bake/startup, vectorized Metal kernels, FP16 foundations, banded FP16 Stage 2 and B=2 Stage 1 batching](#bundled-benchmark-in-0924) | 720p median cold Analyze fell from 19.88 s to 15.97 s (native, -19.7%, 0.998 s/frame; repeat with Keep Model Loaded 14.40 s / 0.90 s/frame) and from 22.45 s to 19.02 s (PyTorch, -15.2%). Native 4K fell from 31.03 s to 26.96 s (-13.1%) while cutting peak memory by 1.64 GiB (9.53 to 7.89 GiB). | 720p peak backend memory rose by ~0.27 GiB (3.56 to 3.83 GiB) from in-memory feature/baton reuse and B=2 single-frame Stage 1 batching. |
| [Swin Metal kernels, C-RADIO FP16, 4K PatchifyConv/attention and PIZ EXR](#bundled-benchmark-in-0922) | 720p median Analyze fell to 19.88 s (native) and 22.45 s (PyTorch, -23.9% vs 0.9.1). 3-frame native 4K fell ~27% in standalone testing; 2-frame 4K check took 31.03 s (native). | PIZ EXRs are ~6% larger on noisy 4K footage and decode ~5 ms slower per 4K frame in Blender (22 vs 17 ms). |
| [Streaming weights and background loading](#mps-startup-in-0712) | Median model loading fell from 8.50 s to 4.24 s. Native Blender Analyze took 28.80 s, down from 35.64 s. | Peak backend memory with native attention rose from 4.85 to 5.70 GiB. |
| [FP16 stages, Metal kernels and async `MPSGraph`](#mps-inference-in-0711) | Warm 16-frame 720p backend fell from 37.59 s to 20.70 s (24.74 s with native attention off). | Adds Metal shaders and async `MPSGraph` plugin; rebuild native attention once. |
| [Window indices and FP32 projections](#what-changed-in-072) | About 7 s saved on 16 frames in Blender. | Temporary FP32 memory use depends on frame size. |
| [Keep Model Loaded](#measuring-model-reuse) | Saved 12.68 s on a repeat analysis in 0.7.2. | Holds weights in RAM for five idle minutes or until you unload them. |
| [Faster MPS loading](#mps-startup-in-073) | Saved 4.38 s on a cold start in 0.7.3. | Requires Optimize MPS Inference. |
| [Fast Stage 2 Reconstruction](#fast-stage-2-reconstruction) | Cut the 0.6.5 median from 75.20 to 62.82 s. | Optional. Changes some alpha and RGB values, especially highlights. |
| [Optimized MPS inference](#mps-fork-verification) | Peak memory fell from 7.36 to 5.58 GiB in a backend check. | Uses BF16 weights. Check precision on your footage. |
| [Native attention](#standard-blender-benchmark) | Saved 3.59 s with Larger Batches in 0.6.0. | Requires an extra build and can change the matte. |
| [Live despill and one RGBA sequence](#output-storage-with-live-despill) | Saved 47.9% of output space. Despill adjustments no longer require reanalysis. | ZIP EXR preserves highlights. PNG clips values outside 0–1. |

Each row uses its own baseline. The changes overlap, so their savings cannot be added.

### What we tried and set aside

| Experiment | Why we held off |
| --- | --- |
| [Custom Metal rotary kernel](#deeper-mps-experiments-with-fast-stage-2-reconstruction) | Initially held off at ~1.18 s on its own; shipped in 0.7.11 alongside RMSNorm, depthwise 7×7 and batched Swin kernels. |
| [Dense attention masks](#deeper-mps-experiments-with-fast-stage-2-reconstruction) | Faster, but the largest alpha difference reached 0.117 on a 0–1 scale. |
| [Cache converted BF16 weights](#pytorch-072-startup-probe-on-apple-m1-pro--16-gb) | Saved another 0.78 s in the prototype at a cost of 2.23 GiB on disk. |
| [Load during baking](#mps-startup-in-073) | About 2 s of bake time could overlap on this scene. The model load varied by more than that. |
| [Update PyTorch](#isolated-pytorch-comparison) | No consistent speedup. Some alpha values changed by more than 0.50. |
| [Add EXR writers](#mps-inference-and-parallel-exr-writing) | Only 0.39 s saved in the backend because most writing already overlaps inference. |
| [Larger Stage 2 batches](#mps-stage-2-batch-size) or [fewer Stage 1 predictions](#mps-optimization-experiments-for-063) | Larger Stage 2 batches gave inconsistent results. Skipping predictions saved 1.26 s in Single Frame and almost nothing in Four Frames. |
| [GPU resizing](#mps-area-resize) or [cached input views](#mps-fork-verification) | GPU resizing tied the existing code at best. Cached views used 180 MiB for a 1.10 s difference in one run. |

## Output verification

**0.8.2 on MPS.** All 128 ZIP half-float RGBA EXRs from the eight standard bakes, including warm-ups, matched the 0.7.12 reference for their attention mode by SHA-256. Each native worker logged `Failed to import MPS module` 23 times, reported native MPSGraph enabled and completed all 16 frames.

**0.7.12 on MPS.** All 192 ZIP half-float EXRs from the eight standard bakes (including warm-ups) and four model reuse bakes matched their 0.7.11 counterparts by SHA-256 within each attention mode. Each native worker logged `Failed to import MPS module` at startup. The logs also confirmed that native MPSGraph was enabled, and all bakes finished.

| 0.7.2 check against the previous backend | Result |
| --- | --- |
| Standard 720p clip, 16 frames | All EXRs matched, including both runs with Keep Model Loaded enabled. |
| Table, portrait and bright motion blur, 9 more frames | All EXRs matched. The bright clip used amplified SDR footage. |
| Two overlapping four-frame windows, stride 2 | All 6 EXRs matched with standard reconstruction. |
| Automatic on the same six frames | Both versions selected Single Frame, warned about available memory and finished with identical EXRs. |

The six-frame checks used a 640 × 360 input padded to 640 × 384 with no hint. The release also passed 54 backend tests and 20 Blender regression checks. Tests ran on Apple Silicon. Windows CUDA inference and performance on other Apple GPU generations remain unverified.

### Release settings

- **Hardware and software** — M1 Pro, 16 GB unified memory, Blender 5.3.0, Python 3.12.16 and PyTorch 2.9.1 on MPS. Backends were `4168bc2` for 0.7.1 and `416c342` for 0.7.2.
- **Input** — Scene compositor, frames 17–32 of `pink-outfit-720p.mp4`, 25 fps, 1280 × 720 padded to 1280 × 768. No alpha hint or garbage mask.
- **Inference** — Single Frame, stride 1, optimized BF16, Larger Batches and Fast Stage 2 Reconstruction. Native attention was off. Despill was 0.5 in Blender and off in the backend.
- **Output** — One ZIP half-float RGBA EXR per frame. SHA-256 comparisons cover the entire file.
- **Separate backend check** — The standalone 0.7.2 backend took 53.15 s from launch to exit with a 5.58 GiB peak in one run. This excludes the Blender input bake and result loading.

## How to reproduce the measurements

### Standard test for future runs

1. Use source frames 17–32 of the bundled [Tears of Steel shot 07_3b](benchmark/tears-of-steel-07_3b.mp4), counting the first source frame as 1. Bake in the Blender scene compositor at 1280 × 720 and 100% scale. Keep the source placement, frame rate, and render settings the same. Leave the alpha hint and garbage mask disconnected and set despill strength to 0.5.
2. Use single-frame Stage 1 with a stride of one for the baseline. To test four-frame time awareness, repeat the run with a four-frame window and stride of two. To test native MPSGraph attention, repeat the same MPS configuration with the kernel enabled and keep the batch sizes fixed.
3. Turn off **Keep Model Loaded** for this test. Run one warm-up and three measured bakes per configuration, with a fresh output cache for each bake. Time **Analyze** from click to result available. If measuring backend time separately, record the interval explicitly. Record the median, seconds per frame, peak backend process memory if sampled, and the Blender and backend versions.
4. Record the padded model dimensions, precision, and output files. The stock builds write different formats and passes, so their **Analyze** times compare the full Blender workflows. For an inference-only comparison, use timings that exclude model loading and output encoding on both runs.

### Measuring model reuse

Run paired analyses separately from the fresh-process benchmark. Enable **Keep Model Loaded** and start with an unloaded model. Use the same input and settings with fresh job directories. After the first successful result, leave the worker running. Verify that the process ID stays the same and that the second log contains `Reusing loaded CorridorKey model`. Compare output hashes before interpreting the timings.

For the phase breakdown, record elapsed time at submission to the worker, then at the first occurrence of each log marker in order. Subtract adjacent timestamps, starting at Analyze and ending when Blender publishes the result.

| Marker | Work starting at this point |
| --- | --- |
| Worker submission | Startup or reuse, model preparation and input probing |
| `RVM continuous prepass` | Motion features |
| `frozen VFM prepass` | Foundation features and transfer to Stage 1 |
| `Hann stage1` | Temporal windows |
| Final `window` message | Stage 2 and output in low-memory mode |
| `wrote 1 output` | Worker cleanup and result loading in Blender |

This split applies to the low-memory path. Other memory profiles may interleave the two network stages.

## Experiment notes

Expand a topic for the original run times, configurations and image comparisons. Unless stated otherwise, these are backend or component tests on the 16 GB M1 Pro. [Back to the release comparison](#mps-version-comparison).

### Reusing work after a hint edit

**First-frame edits in Single Frame mode are the strongest opportunity.** A scratch worker reused features from the original shot, recalculated frame 1 with a changed alpha hint and linked the unchanged EXRs into a fresh output directory. These tests use backend `416c342`. The shipped extension still processes the entire range.

| Frames | Full rerun | Reuse features | Also reuse unchanged outputs | Extra feature storage |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 11.59 s | 9.28 s (−19.9%) | 3.24 s (−72.0%) | 7.73 MiB |
| 16 | 37.78 s | 33.20 s (−12.1%) | 3.43 s (−90.9%) | 30.94 MiB |

Both shortcuts matched the full rerun by SHA-256 on every frame. Only frame 1 changed from the original bake. The reductions are relative to the full rerun and include backend work only. On 16 frames the savings of 4.59 s and 34.35 s both exceed 4% of the earlier 39.91 s warm Blender measurement. An integrated Blender benchmark is still needed.

<details>
<summary>Test conditions, cache contents and limits on reuse</summary>

Apple M1 Pro, 16 GB, PyTorch 2.9.1 on MPS. The first four or all 16 frames of the standard linear 720p input were padded to 1280 × 768. Single Frame, stride 1, Larger Batches, optimized BF16, Fast Stage 2 Reconstruction, native attention off, no backend despill, ZIP half-float RGBA EXRs.

Each trial started with the model in memory. Timings include hashing source EXRs, probing inputs, synchronized network forwards, export or local hard links, and moving the model back to CPU. They exclude Blender input baking, model loading and publication in Blender. Each hint test ran once in the order shown. A prior unhinted pass populated the cache. The test hint used the initial matte with a rectangular area forced opaque.

- **Feature reuse** retained the motion, MoGe and C-RADIO tensors. These depend on input footage and preprocessing. The prototype checked source hashes in a fixed configuration. A release would also have to check the frame order, range, geometry, model revision, numerical settings and preprocessing. Motion features carry state, so changing an earlier source frame can affect later frames.
- **Incremental processing** used those features and the previous output sequence. It ran both neural stages only for frame 1. This test assumes the same footage and settings, a change to the first hint only, one-frame windows and no overlapping windows. With overlapping windows the model can propagate hints forward. A safe implementation must fall back to a full run when dependencies are unclear.
- **Storage** is additional to the output cache. Keep reuse optional and bounded, and preserve the previous bake until its replacement succeeds. The test used local hard links. Copying results across filesystems may cost more.

</details>

### MPS experiments against 0.7.2

<details>
<summary>Precision, native and custom attention, fused operations and cropping</summary>

The four-frame tests used the same M1 Pro, BF16 settings and linear 720p frames as the hint experiment, without hints. The model was loaded. Each configuration ran twice in reverse order on the second pass. Times are mean backend seconds including output. All comparisons except the first reused the precomputed features in both paths to isolate network work. The fused kernel used a separate session.

| Experiment | Reference | Prototype | Time saved | Peak absolute alpha change |
| --- | ---: | ---: | ---: | ---: |
| Retain motion and foundation features | 11.798 s | 9.632 s | 18.4% | 0 |
| FP16 for large projections | 9.632 s | 9.359 s | 2.8% | 0.211 |
| Existing native MPSGraph attention | 9.632 s | 9.354 s | 2.9% | 0.289 |
| Fuse query/key RMS normalization and rotary encoding | 9.138 s | 8.762 s | 4.1% | 0.168 |

The fused kernel saved 0.38 s in the reduced workload. Compared with the full 11.8 s backend run, that would be about 3.2% before Blender overhead. Native attention logged that it was enabled and also emitted `Failed to import MPS module`. The native and FP16 time differences were smaller than the spread of the reference runs.

**Custom attention.** A direct Metal implementation used one SIMD group per query with online softmax. On synthetic BF16 tensors it took 5.55 vs 2.15 ms for Stage 1 windows, 12.63 vs 2.08 ms for Stage 2 windows and 93.92 vs 14.01 ms for a full spatial query chunk. These are medians of seven synchronized calls after a correctness check. Query shapes were 4 × 8 × 256 × 64, 4 × 16 × 256 × 80 and 1 × 16 × 512 × 80 with 3,840 keys in the last case. This rules out that simple implementation. A tiled kernel remains untested.

**Region of interest.** The 16-frame reference matte extended to both horizontal boundaries at alpha above 0.01. To test a shot with spare space, I added green side margins to four frames. Removing 256 pixels per side reduced the padded canvas from 2048 × 768 to 1536 × 768. One pass per size took 19.40 and 14.72 s, a 24.1% reduction. Across the original 1280 × 720 area, mean absolute alpha change was 0.00044 and the peak was 0.279. Peak linear RGB channel change was 0.301. This only tests the effect of cropping. It excludes region detection and canvas restoration. Treat cropping as a possible preview option.

</details>

### Deeper MPS experiments with Fast Stage 2 Reconstruction

<details>
<summary>Compare the two shipped optimizations with the three-change prototype</summary>

**Prototype including the experimental shader** — The three changes together saved 8.17 s (13.8%) on 16 frames. All 16 EXRs in both prototype runs matched the first baseline run by SHA-256. These were isolated experiments against `4168bc2`. Version 0.7.2 includes cached indices and FP32 projections. The Metal rotary kernel was experimental.

Blender-baked linear inputs from the standard 720p clip, frames 17–32, padded to 1280 × 768. Apple M1 Pro with 16 GB, Python 3.12.16, PyTorch 2.9.1 on MPS, backend `4168bc2`. Single Frame with stride 1, Larger Batches, optimized BF16, Fast Stage 2 Reconstruction, Stage 2 batch size 1, native attention off, no hint, no backend despill. One ZIP half-float RGBA EXR per frame.

| Fresh backend process | Run times | Mean total | Mean Stage 1 | Mean Stage 2 and export | Peak footprint |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 59.49, 59.37 s | 59.43 s | 14.98 s | 25.59 s | 5.58 GiB |
| Cached window indices, FP32 projections and Metal rotary kernel | 51.23, 51.29 s | 51.26 s | 12.14 s | 20.49 s | 5.58 GiB |

Run order was baseline, prototype, prototype, baseline. Total time spans process launch through exit, including model loading. It excludes Blender baking and result loading. Stage 1 runs from the Hann log line to the last window message. Stage 2 includes transfers and writing through the output completion message. Peak footprint is the higher macOS `time -l` reading per configuration. Two runs per configuration on one Mac give a useful estimate for this clip. They cannot establish the same speedup or memory use on other hardware.

A separate 16-frame run with only the cached indices and FP32 projections took **52.44 s** with a 5.58 GiB peak. All 16 EXRs matched. That is about 11.8% faster than the baseline mean. The 1.18 s difference from the three-change mean is a single comparison.

#### Additional output checks

Both prototypes matched all nine additional EXRs by SHA-256, bringing the total to 25 distinct tested frames per prototype. Decoded alpha and linear RGB were finite and identical. The bright input used upscaled SDR footage with 4× linear gain. The table clip exercised one four-frame window. The [0.7.2 verification](#what-changed-in-072) also covered overlapping windows.

| Clip and padded canvas | Time awareness | Baseline | Indices + FP32 | Also Metal rotary |
| --- | --- | ---: | ---: | ---: |
| Woman at table, 4 frames, 640 × 384 | Four Frames, stride 2 | 5.56 s | 5.58 s | 4.87 s |
| Portrait, 3 frames, 768 × 1280 | Single Frame | 10.29 s | 8.95 s | 9.25 s |
| Bright motion blur, 2 frames, 1920 × 1152 | Single Frame | 18.29 s | 16.26 s | 15.13 s |

Each row used one pass per configuration in the order shown, with the model already loaded. These timings include feature extraction, both stages, export and returning the model to CPU. The smaller clip showed no measurable benefit from the simpler prototype in this check. Use these runs primarily to assess output compatibility.

#### Where the remaining network time went

I timed four 720p frames after one warm-up, synchronizing Metal around nested calls. The table shows exclusive time per frame in milliseconds. Each operation is counted once. Smaller categories are omitted. Synchronizing hundreds of calls adds overhead, particularly in Stage 1. Use these numbers to locate expensive operations and the separate process measurements above to judge the actual saving.

| Operation | Stage 1 | Stage 2 |
| --- | ---: | ---: |
| Linear projections, including attention and feed-forward layers | 323 | 658 |
| Scaled dot-product attention | 176 | 328 |
| RMS normalization | 192 | 137 |
| Rotary position encoding | 150 | 62 |
| Shifted window grouping, excluding attention itself | 121 | 166 |
| Fast output reconstruction | — | 19 |

Most Stage 2 projection time went to the feed-forward layers (414 ms per frame) and the combined query, key and value projection (167 ms). The fast output head is now comparatively cheap. The profile covers the two network forwards only and excludes feature extraction, model loading and export.

#### Which changes helped

- **Large linear layers.** Keep BF16 weights and round inputs to BF16 as before. Temporarily expand both to FP32 for the matrix multiplication and bias addition, then round the output back to BF16. On this M1 Pro that was faster than BF16 execution despite the conversions. The prototype applied this to Stage 1 and Stage 2 linear layers with at least 512 input tokens and 500,000 weights. These thresholds need testing on other chips and larger frames.
- **Shifted windows.** Cache the integer index tensors on Metal using a bounded cache of 256 entries. When every window is complete, bypass gathering and scattering. Partial windows still use the same token groups. Only the indices are reused across frames.
- **Rotary position encoding.** A custom Metal kernel combines the interleaved multiplies, adds and output packing. It rounds intermediate products to BF16 to preserve the original arithmetic. The prototype falls back to PyTorch for unsupported layouts.

The following trials on the first four frames of the same input ran twice each, reversing the order on the second pass. Timings are means in seconds. The model was already loaded. Total time includes input probing, feature extraction, network execution, EXR writing and returning the model to CPU. Stage timings cover only synchronized network forwards. All four ZIP half-float EXRs matched the reference by SHA-256 on both passes for every row.

| Change | Stage 1 | Stage 2 | Total | Reduction |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 3.31 | 5.88 | 13.39 | — |
| Cached window indices | 2.82 | 5.36 | 12.46 | 6.9% |
| Also use FP32 for large linear layers | 2.77 | 4.53 | 10.95 | 18.2% |
| Also use the Metal rotary kernel | 2.67 | 4.37 | 10.71 | 20.0% |

The kernel contributed about 0.24 s over four frames. The first two changes captured about 91% of the observed saving without a new shader. In a separate pair, FP32 projections alone reduced mean warm backend time from 13.66 to 12.66 s with matching output.

#### What changed the image

A dense boolean mask let each shifted window run as one attention operation. In a separate four-frame test the mean warm backend time fell from 13.66 to 11.92 s, but every output changed. Across 3,686,400 alpha samples, 15,739 differed by more than 0.01 and the largest difference was 0.117. Adding FP32 projections reduced the mean to 11.20 s with the same discrepancies. Prefer the cached indices for preserving previous results.

In a separate Stage 2 replay on identical RGB and Stage 1 features, median forward time fell from 1.441 to 1.272 s with FP32 projections alone. All five raw prediction tensors matched exactly. Dense masks plus FP32 took 1.125 s and changed the predictions. These medians exclude the first frame and alternate the order over the next four. Output comparisons after both stages matter because small Stage 1 differences can grow during refinement.

</details>

### MPS model loading

<details>
<summary>Separate model construction, BF16 conversion and worker startup</summary>

On the 16 GB M1 Pro, the PyTorch 2.9.1 runtime used by 0.6.5 and 0.6.6 took a median **11.11 s** to load the model and **12.15 s** from process launch through initial device setup. The loading interval includes checkpoint access, model construction, loading the foundation models and MPS preparation. Preparation, including BF16 conversion, accounted for 2.89 s of that interval.

The isolated test launched a new Python process each time using the downloaded weights, optimized BF16 and Fast Stage 2 Reconstruction. After a 15.05 s warm-up, total times were 12.49, 12.15 and 11.82 s. Metal was synchronized after model loading and low-memory device setup. No frames were processed, so resolution and temporal settings do not apply. This excludes Blender baking, input probing and inference. [The paired Blender runs](#one-analysis-from-click-to-result) measure the effect of reuse. Idle memory still needs a dedicated measurement.

</details>

### PyTorch 0.7.2 startup probe on Apple M1 Pro · 16 GB

**Median startup fell from 10.07 s to 6.52 s (35%) with no extra disk space.** The prototype skipped Linear and Conv2d resets in the two checkpoint-backed stages, loaded only the MoGe encoder with strict key matching and memory mapping, and converted foundation weights to BF16 on the CPU before transferring them to Metal. It also skipped redundant initialization inside the encoder.

| Backend loader | Three fresh processes | Median | Median peak footprint during startup |
| --- | --- | ---: | ---: |
| Current | 11.02, 9.56, 10.07 s | 10.07 s | 5.58 GiB |
| Prototype | 6.51, 6.86, 6.52 s | 6.52 s | 4.28 GiB |
| Prototype with BF16 disk cache | 5.88, 5.52, 5.74 s | 5.74 s | 2.84 GiB |

These interleaved runs used backend `416c342`, PyTorch 2.9.1, MPS BF16 and Fast Stage 2 Reconstruction. Timing began before backend imports and ended after synchronized low-memory device setup. No frames were processed. The OS file cache was left intact. The optional 2.23 GiB cache saved another 0.78 s on a hit. Creating it during a separate first load took 8.84 s total. Memory-mapped weights can defer reads until inference.

Both prototypes matched all 1,553 named parameters and 22 buffers by name, shape, dtype and SHA-256 after setup. In separate four-frame tests at 1280 × 720 padded to 1280 × 768, all four ZIP half-float cutout EXRs matched byte for byte. Single Frame with Larger Batches, Fast Stage 2 Reconstruction, no hints and native attention off took 24.58 s current, 20.70 s with the prototype and 16.84 s with a cache hit. These are single runs from process launch through exit using baked inputs. They exclude Blender and vary with system load.

The test temporarily replaced initialization methods inside isolated processes. A production loader should limit the change to checkpoint-backed layers, preserve generated buffers and fall back to the original loader for unsupported configurations.

With Automatic and standard reconstruction on the same four frames, the current loader took 27.53 s and the no-cache prototype took 23.51 s through exit. All four EXRs matched. Both chose a one-frame window and stride, but the reported Metal budget rose from 2.5 to 3.0 GB. Check profile selection near memory thresholds before release.

**Earlier reset-only test**

With backend `416c342`, PyTorch 2.9.1, MPS BF16 and Fast Stage 2 Reconstruction, four fresh processes took **15.22 s normal, 10.48 s skipped, 10.10 s skipped and 12.28 s normal**, in that order. Timing began before backend imports and ended after synchronized low-memory device setup with weights on disk. No frames were processed, so resolution and temporal settings do not apply.

Skipping Linear and Conv2d resets during Stage 1 and Stage 2 construction reduced their combined time from 2.22–2.26 s to 0.27–0.28 s. The first run also spent more time loading foundation models and preparing MPS. The isolated saving was about **2 s**. This probe did not verify output equivalence.

### PyTorch 0.7.1 startup probes on Apple M1 Pro · 16 GB

<details>
<summary>Compare model reuse, skipped initialization and overlapping startup</summary>

Blender 5.3.0, Python 3.12.16, managed backend `4168bc2`, MPS BF16, native attention and fast reconstruction off. These short probes measure startup costs. Use the [standard benchmark](#standard-blender-benchmark) for 16-frame comparisons.

- **Keep Model Loaded** with PyTorch 2.9.1. A single 320 × 180 scene frame (384 × 256 model canvas, window and stride 1, standard batches, PNG) took 18.69 s cold and 5.45 s on repeat from Analyze through publication. The worker portion fell from 17.42 s to 3.57 s. Cold, warm and post-cancellation runs produced identical PNG bytes. One pair, with no hint.
- **Initialization experiment** with PyTorch 2.9.1. Skipping Linear and Conv2d parameter resets in the two checkpoint-backed stages reduced their combined construction time from 2.40 s to 0.28 s. Full model loading took 9.00 s versus 10.30–12.17 s normally. The four EXRs matched byte for byte. This isolated prototype needs coverage of all parameter and buffer initialization before shipping.
- **Overlapping startup** with PyTorch 2.9.1. A separate three-frame 1280 × 720 scene bake plus cold model startup (window and stride 1, no inference) took 15.51 s sequentially and 11.96 s concurrently. The sequential bake itself took only 1.13 s, which caps the time overlap alone could save here. Load variability accounts for part of the gap. Defer until testing heavier composites and peak memory.

</details>

### Isolated PyTorch comparison

<details>
<summary>Compare PyTorch 2.9.1, 2.12.1 and 2.14.1</summary>

Four 1280 × 720 linear EXRs at 25 fps (1280 × 768 model canvas), window and stride 1, Larger Batches, no hint, half-float EXR cutout. Same input for the initialization experiment. Times include launching a fresh Python process through exit, excluding Blender. Both runs per version used fresh processes. First imports of isolated packages added variable overhead.

| PyTorch / torchvision | First | Second | Mean absolute alpha difference vs 2.9.1 | Maximum |
| --- | ---: | ---: | ---: | ---: |
| 2.9.1 / 0.24.1 | 31.20 s | 31.48 s | 0 | 0 |
| 2.12.1 / 0.27.1 | 36.41 s | 29.81 s | 0.00111 | 0.509 |
| 2.14.1 / 0.29.1 | 42.70 s | 31.03 s | 0.00108 | 0.516 |

Both newer versions changed some matte pixels substantially. Two runs per version give insufficient evidence of an overall speedup to justify changing the managed runtime.

</details>

### Stage 2 profile with live despill

<details>
<summary>Inspect network time, attention, the output head and EXR writer overlap</summary>

The 0.6.1 PyTorch CLI configuration used the [MPS fork](https://github.com/31samu/CorridorKey2.0/tree/07d531d60252c963fa7c3a42c03ccfb7dd5b9da6) with PyTorch 2.9.1, optimized BF16, Larger Batches, low VRAM, Single Frame (stride 1) and a Stage 2 batch size of one. The 16 linear EXRs came from the standard 720p Blender test, padded to 1280 × 768. Native attention, hints, backend despill and temporary view caching were off. The backend wrote ZIP-compressed half-float cutout and foreground EXRs. Blender baking, playback and live despill were outside the timings.

Three uninstrumented runs with matching outputs took 70.91, 74.94 and 78.95 s from launch to exit. The interval from the final Stage 1 window message through export took 35.53, 38.74 and 45.19 s respectively. A fourth run reported Metal command buffer errors and only 18 of 32 files matched, so I excluded it. All 32 EXRs from each of the three instrumented runs matched the reference by SHA-256.

#### Where Stage 2 time went

A temporary backend copy synchronized Metal at phase boundaries. Timing starts immediately before moving Stage 2 onto the GPU and ends after writer shutdown and scratch cleanup. These are cumulative wall times for one pass over all 16 frames.

| Work | Seconds |
| --- | ---: |
| Stage 2 neural network | 33.855 |
| Read and preprocess input frames again | 1.525 |
| Move models between stages and release buffers | 0.583 |
| Queue outputs and wait for both writers to finish | 0.410 |
| Assemble and transfer RGB and Stage 1 features | 0.167 |
| Convert predictions and copy both outputs to CPU | 0.142 |
| Final cleanup | 0.004 |
| **Total** | **36.687** |

The model accounted for 92.3% of this interval. The two background writers spent 6.84 s and 6.28 s inside OpenCV file writes. Those times overlap each other and the network. Only the queue and shutdown wait appears in the table.

#### Inside the network

A second pass synchronized each block and its main submodules. A third also synchronized individual attention and feed-forward operations. Both add overhead, so compare the rows within each column. Child times are excluded from parent totals.

| Component | Block timing | Detailed timing |
| --- | ---: | ---: |
| Attention across ten blocks | 14.73 s | 16.24 s |
| Final transposed convolution (`depatchify`) | 12.27 s | 10.89 s |
| Feed-forward layers (SwiGLU) | 6.80 s | 6.63 s |
| Local mixing | 1.17 s | 1.07 s |
| Remaining work including patch inputs, normalization and residuals | 1.81 s | 1.61 s |
| **Network total** | **36.78 s** | **36.44 s** |

The largest single operation was the final 32 × 32 transposed convolution with stride 16. It converts 1,280 feature channels at 48 × 80 into four channels at 768 × 1280. This led to [Fast Stage 2 Reconstruction](#fast-stage-2-reconstruction), which projects and sums overlapping patches. Changing the accumulation order affected alpha and foreground differently.

In the detailed pass, the 2,400 scaled dot-product attention calls took 5.18 s, including 3.53 s for full spatial attention. Windowed Swin attention took 8.15 s in the block pass. Its window preparation, grouping and reassembly deserve separate timing before changing batch sizes. Generating rotary position tables took only 0.19 s, which limits the potential gain from caching those tables in Stage 2 on this clip.

</details>

### Fast Stage 2 Reconstruction

<details>
<summary>Review rounding changes, bright highlights and alternate resolutions</summary>

PyTorch 0.6.4 offers [Fast Stage 2 Reconstruction](https://github.com/31samu/CorridorKey2.0/commit/4168bc213ac0ec546255decf82c0d307a7b7c898) as an opt-in setting for the managed MPS backend. The final layer projects and combines overlapping patches in FP32, then rounds the sum to BF16 before adding the bias. Processing bands of up to 4,096 tokens keeps each projected band around 64 MiB or less at the tested sizes.

The M1 Pro with 16 GB ran PyTorch 2.9.1 on the standard 16 frames at 1280 × 720, padded to 1280 × 768. Both modes used optimized BF16, Single Frame, stride 1, Larger Batches, a Stage 2 batch of one, no native attention, no hints and one ZIP half-float RGBA EXR per frame. Run order was standard, fast, fast, standard. The two runs per mode include startup and model loading through backend exit. The final interval starts at the last Stage 1 window message and ends at output completion, including transfers and export. These are backend measurements in a separate session from the Blender timings above.

| Reconstruction | Backend runs | Mean backend | Mean final interval | Peak footprint |
| --- | ---: | ---: | ---: | ---: |
| Standard | 107.43 s, 99.80 s | 103.61 s | 47.06 s | 5.59 GiB |
| Fast | 96.32 s, 97.88 s | 97.10 s | 37.28 s | 5.59 GiB |

Mean backend time fell 6.3% and the final interval fell 20.8%. Both repeats within each mode matched by SHA-256. Across modes, 526 of 14,745,600 alpha samples changed. The new rounding order reduced mean absolute alpha error from 0.000134 in the original prototype to 0.000000069 on this clip.

| Input | Frames | Peak absolute alpha change | Peak absolute linear RGB channel change |
| --- | ---: | ---: | ---: |
| Pink outfit, 1280 × 720 | 16 | 0.00391 | 0.05664 |
| Woman at table, 640 × 360 | 4 | 0.00391 | 0.01367 |
| Pink outfit, 720 × 1280 | 3 | 0.00391 | 0.03125 |
| Motion blur, upscaled to 1920 × 1080 with 4× linear gain | 2 | 0.00391 | 0.12695 |

The last three checks used the same Stage 1 features for both paths and compared decoded half-float outputs. The table shot used Four Frames, stride 2 and a Stage 2 batch of two. The other shots used Single Frame. The bright test used amplified SDR footage to exercise values above one. Keep the standard setting when matching previous results or preserving exact highlight values matters.

</details>

### MPS optimization experiments for 0.6.3

<details>
<summary>Compare projection, attention batching and skipped Stage 1 predictions</summary>

These experiments used temporary copies of [the inference code at a2c60fa](https://github.com/31samu/CorridorKey2.0/tree/a2c60fa0f10e97a14b705fdae4d0c5744418c5a5) on the 16 GB M1 Pro. The packaged extension includes the single-sequence cache change. A revised version of the reconstruction experiment shipped in 0.6.4. The other model experiments below stayed separate.

Each process ran PyTorch 2.9.1 with optimized BF16, Larger Batches, native attention off, low VRAM, Single Frame (stride 1), Stage 2 batch size one and no hints. The 16 standard 720p frames were padded to 1280 × 768. Each run wrote one ZIP half-float RGBA EXR per frame with zero backend despill. I tested four configurations in the order shown, then repeated them in reverse order. No warm-ups were discarded. Backend time includes launch, model loading, output and exit. Stage 1 spans the first Hann log line to the last window message. The final interval covers model transfer, Stage 2 and output completion.

| Experiment | Backend runs (s) | Mean Stage 1 | Mean final interval | Output vs reference |
| --- | ---: | ---: | ---: | --- |
| Reference | 74.01, 72.69 | 15.38 s | 37.77 s | Identical on repeat |
| Matrix projection and overlapping patches | 62.14, 62.63 | 15.20 s | 27.87 s | Small differences in all 16 files |
| Larger Stage 2 attention batches | 68.53, 71.58 | 15.16 s | 35.77 s | All files identical |
| Skip unused Stage 1 heads | 69.13, 72.38 | 14.12 s | 37.35 s | All files identical |

**Reconstruction.** Replacing the final transposed convolution with a float32 projection of BF16 inputs and weights, followed by summing four overlapping patch contributions, saved 9.89 s in the final interval. Average backend time fell by 15%. Across both runs, mean absolute alpha error was 0.000134 and the maximum was 0.00391. Raw linear RGB channel differences averaged 0.000222, with a maximum of 0.0742 and 0.00777% over 0.01. The two trials agreed with each other. The [follow-up tests](#fast-stage-2-reconstruction) cover additional footage, higher resolutions and revised rounding.

**Attention.** Increasing the Swin window batch from 4 to 16 and the CSwin strip batch from 4 to 32 saved about 2 s in the final interval on average. A separate synchronized check on identical inputs alternated execution order, discarded frame one and took the median of the next four frames. The six Swin calls together went from 660 to 657 ms per frame and the two CSwin calls from 113 to 132 ms. The direct timings varied considerably. A further single run grouping shifted regions by token count and gathering flattened indices matched all 16 files but took 125.65 s. The unchanged stages alone took 64.37 s through the final Stage 1 window, so that run cannot isolate the effect of grouping. There is no consistent case for a larger default batch on this machine.

**Stage 1.** With no overlapping windows, omitting both the bottleneck and auxiliary predictions saved 1.26 s during Stage 1, about 1.7% of the original backend time. In the synchronized check the two heads took 16.8 and 42.3 ms per frame. Computing only auxiliary alpha took 20.8 ms and matched the full head's alpha. The larger differences in total runtime include variation outside Stage 1.

**Four Frames check.** With stride two and seven overlapping windows, I kept auxiliary alpha for only the two frames reused by the next window, omitted it on the last window and skipped the bottleneck head. The reference and modified runs produced identical SHA-256 hashes for all 16 EXRs. Stage 1 took 28.21 and 28.20 s respectively. Backend times were 104.45 and 105.32 s. One run per setting showed no meaningful saving. These runs took place in a slower session, so compare only within this pair.

</details>

### MPS Stage 2 batch size

<details>
<summary>Compare one and two frames per Stage 2 batch</summary>

One run per setting on the M1 Pro with PyTorch 2.9.1 and the 0.6.0 fork used the same 16 scene-linear 720p inputs padded to 1280 × 768. Stage 1 used Single Frame, stride 1 and Larger Batches. Optimized BF16 was on, native attention and frame caching were off, and despill was 0.5. Backend time includes loading through process exit. The last interval runs from the final Stage 1 window log to completion of both half-float EXR outputs. It includes model transfers, refinement and writing.

| Stage 2 frames per batch | Backend time | After last Stage 1 window | Peak footprint |
| ---: | ---: | ---: | ---: |
| 1 | 68.70 s | 35.46 s | 5.59 GiB |
| 2 | 69.75 s | 36.19 s | 5.58 GiB |

The 32 EXR files matched by SHA-256. This spot check showed no clear benefit from larger batches. The [subsequent Stage 2 profile](#where-stage-2-time-went) separated network execution from transfers and export.

</details>

### MPS area resize

<details>
<summary>Compare CPU and GPU resizing at 720p and 1080p</summary>

The MoGe input uses a non-integer reduction. I tested the separable GPU approach from [PR #10](https://github.com/nikopueringer/CorridorKey2.0/pull/10) against the fork’s CPU area resize with transfers back to MPS. Each sample resized a single synthetic BF16 RGB frame on PyTorch 2.9.1. Times are synchronized medians of 20 calls after three warm-ups. No temporal model or file I/O was involved.

| Padded input → MoGe | Current | GPU | GPU with reused weights |
| --- | ---: | ---: | ---: |
| 1280 × 768 → 280 × 168 | 1.70 ms | 2.40 ms | 1.70 ms |
| 1920 × 1152 → 420 × 252 | 3.20 ms | 4.97 ms | 4.05 ms |

Both GPU variants changed the resized input by up to 0.00391. These measurements favor keeping the current implementation on the M1 Pro.

</details>

### Output storage with live despill

<details>
<summary>Compare compressed EXR, uncompressed EXR and 16-bit PNG</summary>

With backend despill set to zero, the cutout’s RGB matched the raw foreground exactly in every pixel of all 16 frames. PyTorch 0.6.3 uses one RGBA sequence for both outputs. In a separate Blender 5.3 test on a saved 320 × 180 bake, I loaded the same EXR as two image data-blocks using Straight and None alpha modes. The rendered green and blue despill results, matte and raw foreground were pixel-identical to the two-file setup. PyTorch 0.6.1 and 0.6.2 wrote both sequences.

This isolated OpenCV test used the preloaded output frames from the [Stage 2 profile](#stage-2-profile-with-live-despill). Each row shows the median of three passes over 16 frames at 1280 × 720. One worker wrote each sequence, with two sequences written concurrently. Reads were sequential with a warm filesystem cache. PNG timing includes conversion between linear float and unsigned 16-bit samples. These times exclude model execution and Blender and cannot be subtracted from Analyze time.

| Output format | Size | Write | Read | Preserves half-float values |
| --- | ---: | ---: | ---: | --- |
| Previous ZIP EXR, RGBA + RGB | 102.79 MiB | 6.70 s | 1.08 s | Yes |
| ZIP EXR, alpha + RGB | 52.71 MiB | 6.03 s | 0.60 s | Yes |
| ZIP EXR, RGBA only | 53.60 MiB | 6.80 s | 0.58 s | Yes |
| Uncompressed EXR, RGBA only | 112.68 MiB | 0.32 s | 0.08 s | Yes |
| Linear 16-bit PNG, RGBA only, compression level 1 | 45.72 MiB | 2.10 s | 0.57 s | No |

One ZIP EXR per frame saved 47.9% of output space. Including the 62.38 MiB input copies, total frame storage fell from 165.17 to 115.98 MiB (29.8%). The PNG saved another 7.88 MiB, but 29.4% of pixels had at least one raw RGB component outside 0–1. Values ranged from −0.0116 to 2.4434. A direct linear PNG conversion clipped those values, including some in transparent regions. The percentage describes raw pixels, not visible image differences.

**Compact PNG in PyTorch 0.7.6.** On an Apple M1 Pro, the [PNG writer](https://github.com/31samu/CorridorKey2.0/commit/35f9f360e1e7db52a5e94f2c9f4aa218ad84b447) with OpenCV 4.13.0 encoded the same 16 cached MPS frames at 1280 × 720 (Single Frame, stride 1) in both modes. At compression level 1, the RGBA sequence fell from 45.72 MiB to 19.94 MiB (56.4% smaller). This comparison measures output size only. Decoded alpha matched exactly across all 16 frames. A separate linear ramp from 0 to 0.01 retained 11 RGB levels in Compact PNG versus 656 in standard PNG. Use EXR for dark gradients and HDR.

</details>

### Matte-only PNG, lossy EXR and alpha video

On an Apple M1 Pro, I re-encoded the same 16 cached 1280 × 720 half-float MPS cutouts for every format (frames 17–32, single frame, stride 1, despill 0.5). These are output sizes only. The older comparison above used different foreground settings. The error columns compare decoded samples to the original linear half-float pixels across all frames, including transparent areas.

| Format | MiB | Max alpha error | Mean absolute RGB error |
| --- | ---: | ---: | ---: |
| ZIP EXR | 57.13 | 0 | 0 |
| DWAA EXR | 16.08 | 0 | 0.000313 |
| DWAB EXR | 15.44 | 0 | 0.000313 |
| Compact PNG | 19.91 | 0.00000763 | 0.000294 |
| Matte Only PNG | 4.23 | 0.00000763 | No RGB |
| ProRes 4444 MOV | 9.42 | 0.000748 | 0.000443 |
| FFV1 MKV | 27.17 | 0.00000763 | 0.000169 |

OpenEXR 3.5.2 wrote half RGBA using default compression settings. OpenCV 5.1 encoded PNG at level 1. Both video tests used FFmpeg 6.1.1 at 25 fps with linear RGBA64 input and output. PNG and video clamp RGB to 0–1, so their errors include clipping. The ProRes test used prores_ks profile 4, yuva444p10le and 16 alpha bits. Its round trip changed 3,152,768 of 14,745,600 quantized alpha samples. FFV1 with gbrap16le and both PNG variants preserved all quantized alpha samples. Blender 5.3 loaded both movies and confirmed the first-frame alpha errors. Random seeking and playback speed were not measured.

DWAB saved 73% against ZIP with identical alpha on this sample. The managed MPS runtime's OpenCV 4.13.0 reported successful DWAA and DWAB writes on the first frame, but both files were unreadable by OpenCV and OpenEXR. A working writer is needed before adding either mode. Matte Only saved 93% by omitting the reconstructed foreground. Its Image output uses live input colors.

### ProRes 4444 and HEVC alpha in Blender 5.3

**ProRes retained transparency. Every HEVC render was fully opaque**, including a movie that decoded with alpha in Apple's AVFoundation. On this clip ProRes saved 84% of the original ZIP EXR storage. Its shuffled renders took longer than the image sequence.

| Cache | MiB | Encode, 16 frames | Sequential ms/frame | Shuffled ms/frame | Blender alpha |
| --- | ---: | ---: | ---: | ---: | --- |
| Original ZIP EXRs | 57.46 | Already baked | 45.9 | 34.0 | Reference |
| ProRes 4444 | 9.42 | 186 ms | 24.2 | 62.4 | Max error 0.000748 |
| HEVC with alpha | 1.37 | 376 ms | 27.2 | 53.4 | Opaque |
| HEVC with alpha, all I-frames | 1.70 | 341 ms | 24.5 | 36.3 | Opaque |
| Native Apple HEVC with alpha | 0.94 | Separate control | 19.5 | 49.4 | Opaque |

Apple M1 Pro, macOS 27.2.1, Blender 5.3.0. Same 16 MPS frames as above, 1280 × 720 at 25 fps, single frame, stride 1. The reference size is the original sequence on disk. The previous table measured a fresh ZIP encode. Managed FFmpeg 7.1 received linear RGBA64 clamped to 0–1. ProRes used prores_ks profile 4, yuva444p10le and 16 alpha bits. HEVC used hevc_videotoolbox, BGRA, quality 90, alpha quality 1, hvc1, with default GOP or GOP 1. Encode times include process startup, pipe transfer, conversion and writing the MOV, taking the median of three runs after warmup. No inference or input baking was timed.

A temporary Blender probe attached each movie twice to the node, using Linear Rec.709 with Straight and None alpha modes, and green despill at 0.5. Each time includes setting the frame, background Workbench rendering, compositing and writing an uncompressed float EXR. Values are medians of three per-pass medians, after a warmup frame per pass. Each pass visited all frames in order or in a fixed shuffle (NumPy seed 42). These short, warm tests include render overhead and varied between runs. They do not measure interactive FPS or long-clip seeks.

Shuffled and sequential renders matched pixel for pixel. ProRes mean absolute alpha error was 0.000081. On pixels with reference alpha between 0.01 and 0.99, the average per-frame absolute RGB error in the composited output was 0.00177. The test includes SDR clipping and uses previously despilled material, so it cannot establish fidelity on raw HDR foregrounds.

AVFoundation flagged both FFmpeg HEVC files as containing alpha but AVAssetReader failed to decode them. As a control, AVAssetWriter encoded the same frames from 8-bit BGRA using hevcWithAlpha at quality 0.9. AVAssetReader decoded all 16 frames with mean absolute alpha error 0.000306. Blender returned alpha 1 everywhere for this file too. [Apple explains how decoders can ignore the auxiliary layer](https://developer.apple.com/videos/play/wwdc2019/506/?time=358).

The Windows FFmpeg 8.1.2 essentials archive matched the add-on's pinned SHA-256. Its executable contains prores_ks, alpha_bits and yuva444p10le. This was static inspection only. Windows encoding and Blender playback remain untested. The HEVC encoder used here depends on Apple VideoToolbox.

### MPS inference and parallel EXR writing

<details>
<summary>Compare inference changes and writer thread counts</summary>

On the M1 Pro, the inference prototype reduced median backend time by 18.2% and peak process footprint by 1.38 GiB. Adding a second EXR worker per output saved another 0.39 s at the median (0.6%). That difference was smaller than the variation between runs. All 32 files in each measured run matched the baseline warm-up byte for byte by SHA-256.

| Backend | Three runs (s) | Median | Per frame | Peak footprint |
| --- | --- | ---: | ---: | ---: |
| Installed PyTorch MPS | 93.23, 77.04, 74.70 | 77.04 s | 4.81 s | 7.38 GiB |
| Inference prototype | 68.93, 61.90, 62.99 | 62.99 s | 3.94 s | 6.00 GiB |
| Prototype with two EXR workers per output | 62.88, 62.59, 62.53 | 62.59 s | 3.91 s | 6.00 GiB |

Each configuration ran once to warm up, then three times in rotating order with fresh processes and output directories. Timing covered process launch through exit, including model loading, inference and ZIP-compressed half-float EXR export of cutout and raw foreground. Blender input baking and result loading were excluded. Peak footprint is the highest macOS `time -l` reading across measured runs.

The test reused Blender 5.3 linear EXRs from frames 17–32 of `pink-outfit-720p.mp4` at 25 fps, 1280 × 720 padded to 1280 × 768. PyTorch 2.9.1 on MPS used mixed BF16, low VRAM, Larger Batches, single-frame Stage 1 with stride 1, native MPSGraph attention off, despill 0.5 and no masks or hints.

The isolated prototype adapted parts of [CorridorKey PR #18](https://github.com/nikopueringer/CorridorKey2.0/pull/18) to the [pinned backend](https://github.com/jslinker/CorridorKey2.0/tree/ccb897c703eb272212323f3d45683d577bfb2e84). The full upstream optimized mode requires CUDA. The prototype skipped random weight initialization, froze weights, removed unused MoGe heads, converted linear and convolution parameters to BF16 up front and decoded each input once with four threads. Caching two BF16 views on disk cost an extra 180 MiB during this run (11.25 MiB per frame). The test measured these changes together on one clip.

#### EXR writing alone

| Preloaded cutout and raw foreground | One worker per output (stock) | Two per output | Four per output |
| --- | ---: | ---: | ---: |
| 16 frames at 1280 × 720 | 6.62 s | 3.46 s | 1.88 s |
| 4 frames upscaled to 3840 × 2160 | 13.76 s | 6.56 s | 3.81 s |

These medians cover opening both writers through completion of all writes, with one warm-up and three timed runs per configuration. Files matched across worker counts. The UHD test measured encoding of resized frames only. The stock backend already writes each output on a separate thread while inference runs, so these isolated savings cannot be subtracted from the backend times above.

</details>

### MPS fork verification

<details>
<summary>Check fast loading, BF16, temporary disk caching and alpha hints</summary>

The `31samu/CorridorKey2.0` changes in `07d531d` use direct checkpoint assignment in place of the prototype's initialization override. These are single verification runs on the 16 GB M1 Pro with PyTorch 2.9.1. Use them to check compatibility and approximate costs. They do not establish repeatable speedups.

| Stage 1 and hint | Installed | Fast load | Fast load + BF16 | Fast load + BF16 + cache |
| --- | ---: | ---: | ---: | ---: |
| Single Frame, stride 1 | 89.44 s | 79.05 s | 72.88 s | 71.78 s |
| Four Frames, stride 2, first-frame alpha hint | 90.98 s | — | — | 77.98 s |
| Automatic, selected 1 frame and stride 1 | 90.91 s | — | — | 77.48 s |

Each process ran from launch to exit on the same 16 linear 1280 × 720 frames as the prototype (1280 × 768 padded), including model loading and both half-float EXR outputs. Manual windows used Larger Batches. Automatic warned about available memory in both runs and completed. The hint came from the first baseline cutout's alpha. Each fork run matched all 32 corresponding installed-backend files by SHA-256. Peak process footprint for Single Frame fell from 7.36 GiB to 5.58 GiB with BF16. The 512 MiB cache budget allowed 180 MiB of temporary views. Native MPSGraph attention was off.

</details>

### Earlier measurements

<details>
<summary>Review early MLX command-line and MPS scene and strip runs</summary>

| Build and workflow | Working canvas | Time awareness in Stage 1 | Frames | Total time | Time per frame | Peak process memory |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| MLX 0.4.0 · CLI | 1280 × 720 | No · single frame | 8 | 12.20 s | 1.53 s | 3.97 GiB |
| MLX 0.4.0 · CLI | 1536 × 1024 | No · single frame | 8 | 19.73 s | 2.47 s | 4.16 GiB |
| MPS 0.5.1 · Blender scene compositor | 256 × 144 | No · single frame | 4 | 27.20 s | 6.80 s | Unmeasured |
| MPS 0.5.1 · Blender Sequencer strip | 256 × 144 | Yes · four frames | 4 | 51.38 s | 12.85 s | Unmeasured |

Single-frame windows advance one frame at a time. Four-frame windows advance two frames at a time. This column describes whether Stage 1 processes frames together. Both MPS runs also used the separate RVM prepass, which carries information across frames.

**Direct comparison.** On the same eight-frame clip, the larger MLX canvas took **62% longer** and used **0.19 GiB** more peak process memory. The earlier MPS rows are single runs with different footage and settings.

#### How the earlier timings were measured

- **MLX CLI.** Median of three runs after one warm-up. Both profiles used mixed FP16, custom MLX kernels, and single-frame Stage 2. The model sizes after padding were 1280 × 768 and 1536 × 1024. For the larger run, the 1280 × 720 source was upscaled to 1536 × 864 and fitted inside the larger canvas. Timing starts at decoding and ends after export and scratch cleanup. Blender plate baking and model loading are outside that interval. Each run wrote three 16-bit PNG sequences for cutout, despilled foreground, and raw foreground. Peak memory is the highest process footprint sampled every 20 ms across the three measured runs.
- **MPS Blender Analyze.** PyTorch 2.9.1 on MPS padded the working canvas to 256 × 256. Timing includes plate baking, model loading, inference, EXR export, and loading the output back into Blender. Both runs wrote cutout and raw foreground. The Sequencer run also fitted the strip, restored its original dimensions after keying, and used a first-frame alpha hint.

</details>

## Preview window cost in 0.9.44

Apple M1 Pro, 16 GB, PyTorch 2.9.1 MPS, backend `1e6695c`, FP16, native MPSGraph attention, larger batches. Tears of Steel 07_3b at 1280×720 and 25 fps, starting at timeline frame 14. The same Apple Vision bake supplied the first frame hint at 0.8. Time Awareness was 4 with 50% overlap and carry at 0.95. Each run used one window, so no carry occurred.

| Input and output frames | Fresh process, median (three runs in seconds) | Loaded worker, median (three runs in seconds) |
| --- | --- | --- |
| 1 → 1 | 4.57 (6.09, 4.57, 4.37) | 1.49 (1.58, 1.48, 1.49) |
| 4 → 4 | 6.66 (6.66, 6.70, 6.45) | 3.85 (4.51, 3.85, 3.82) |
| 4 → 1, experimental | 5.20 (5.76, 5.17, 5.20) | 2.65 (3.06, 2.65, 2.45) |

Timing covers process launch through exit or worker submission through completion after one priming job. It includes linear EXR input reads and half PIZ cutout writes. Blender baking, strip handling and result loading are excluded. The experimental runs followed the stock runs using a temporary backend copy that limited Stage 2 to the first frame. All six experimental outputs matched the first frame of the stock four-frame cold runs pixel for pixel. This comparison covers the first forward window only.
