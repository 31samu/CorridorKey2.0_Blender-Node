# Performance measurements

## Apple M1 Pro · 16 GB unified memory

### Standard Blender benchmark

Blender 5.3.0, 16 frames from `pink-outfit-720p.mp4` at 25 fps in the scene compositor. Despill was 0.5 with no alpha hint or garbage mask. Each result is the median of three timed runs after one warm-up.

| Build | Working canvas | Time awareness in Stage 1 | Median Analyze | Time per frame | Median backend wall time | Peak backend footprint |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| MLX 0.4.0 · mixed FP16 | 1280 × 720 | No · 1 frame, stride 1 | 29.23 s | 1.83 s | 26.48 s | 3.93 GiB |
| MLX 0.4.3 · mixed FP16 | 1280 × 720 | No · 1 frame, stride 1 | 29.81 s | 1.86 s | 26.92 s | 3.94 GiB |
| MLX 0.4.3 · mixed FP16 | 1280 × 720 | Yes · 4 frames, stride 2 | 33.22 s | 2.08 s | 30.30 s | 4.31 GiB |
| MLX 0.4.3 · mixed FP16 | 1536 × 1024 | No · 1 frame, stride 1 | 47.30 s | 2.96 s | 42.32 s | 4.21 GiB |
| MLX 0.4.3 · mixed FP16 | 1536 × 1024 | Yes · 4 frames, stride 2 | 52.76 s | 3.30 s | 47.68 s | 4.81 GiB |
| MPS 0.5.1 · mixed BF16 | 1280 × 720 | No · 1 frame, stride 1 | 98.42 s | 6.15 s | 95.86 s | 7.41 GiB |
| MPS 0.5.1 · mixed BF16 | 1280 × 720 | Yes · 4 frames, stride 2 | 98.43 s | 6.15 s | 93.86 s | 7.46 GiB |
| MPS 0.5.1 · mixed BF16 with native MPSGraph attention | 1280 × 720 | No · 1 frame, stride 1 | 85.69 s | 5.36 s | 83.30 s | 7.41 GiB |
| MPS 0.5.2 · mixed BF16 with Larger Batches | 1280 × 720 | No · 1 frame, stride 1 | 85.45 s | 5.34 s | 82.97 s | 7.42 GiB |
| MPS 0.5.2 · mixed BF16 with Larger Batches and native MPSGraph attention | 1280 × 720 | No · 1 frame, stride 1 | 80.61 s | 5.04 s | 78.30 s | 7.41 GiB |
| MPS 0.6.0 · optimized BF16 with Larger Batches | 1280 × 720 | No · 1 frame, stride 1 | 73.38 s | 4.59 s | 71.26 s | 5.58 GiB |
| MPS 0.6.0 · optimized BF16 with Larger Batches and native MPSGraph attention | 1280 × 720 | No · 1 frame, stride 1 | 69.79 s | 4.36 s | 67.92 s | 5.59 GiB |
| MPS 0.6.5 · optimized BF16 with Larger Batches | 1280 × 720 | No · 1 frame, stride 1 | 75.20 s | 4.70 s | 72.90 s | 5.58 GiB |
| MPS 0.6.5 · same with Fast Stage 2 Reconstruction | 1280 × 720 | No · 1 frame, stride 1 | 62.82 s | 3.93 s | 60.83 s | 5.58 GiB |

- **MLX 0.4.3.** Four Frames took 11.4% longer at 720p and 11.6% longer at 1536 × 1024.
- **MPS.** At 720p, stock MPS 0.5.1 took 3.37× as long as MLX 0.4.0 in Single Frame. Four Frames took about the same time as Single Frame on MPS. Native MPSGraph attention reduced the stock single-frame time by 12.9%. In MPS 0.5.2, Larger Batches reduced it by 13.2%, and both options together reduced it by 18.1% to 80.61 s.
- **MPS 0.6.0.** With Larger Batches, median Analyze time was 14.1% lower than the earlier 0.5.2 result with the same window and batch sizes. The two versions ran in separate sessions. With 0.6.0, enabling native attention reduced median Analyze time by another 4.9% with little change in memory use.

- **MPS 0.6.5.** Fast Stage 2 Reconstruction saved 12.38 s (16.5%) of median Analyze time. Peak backend memory rounded to 5.58 GiB and output size to 53.60 MiB in both modes.

#### Test notes

Backend wall time includes model loading and output writes. Peak backend footprint is the highest macOS `time -l` peak memory footprint among the three timed backend processes. MLX wrote cutout, despilled foreground, and raw foreground as 16-bit PNGs. MPS used PyTorch 2.9.1. Earlier builds wrote separate cutout and foreground EXRs. Version 0.6.5 wrote one ZIP half-float RGBA EXR per frame. The MLX backend reports its 24 fps default for PNG sequences even though the Blender scene ran at 25 fps. The 720p model padded to 1280 × 768. For 1536 × 1024, Blender fit the same 16:9 footage at 1536 × 864 inside the larger canvas.

The optional MPSGraph kernel was built in a scratch checkout with the same model files and batch sizes as stock single-frame MPS. All four bakes completed and logged that native attention was enabled. The logs also printed `Failed to import MPS module`. In the two median-time single-frame runs, the absolute alpha difference averaged 0.00035 on a 0–1 scale. About 0.026% of pixels differed by more than 0.10.

The 0.5.2 preset raised full-attention query chunks from 128 to 512 tokens, Swin batches from 1 to 4, and MLP chunks from 4,096 to 16,384 tokens. Compared with the median stock MPS run, mean absolute alpha differences were 0.00021 with Larger Batches and 0.00038 with both options. One pixel differed by more than 0.10 with Larger Batches alone. With both options, 0.029% of pixels exceeded that threshold.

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

### Stage 2 profile with live despill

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

The largest single operation was the final 32 × 32 transposed convolution with stride 16. It converts 1,280 feature channels at 48 × 80 into four channels at 768 × 1280. A useful first experiment would compare that operation with a matrix projection followed by summing overlapping patches. Check alpha and foreground separately because accumulation order can affect the result.

In the detailed pass, the 2,400 scaled dot-product attention calls took 5.18 s, including 3.53 s for full spatial attention. Windowed Swin attention took 8.15 s in the block pass. Its window preparation, grouping and reassembly deserve separate timing before changing batch sizes. Generating rotary position tables took only 0.19 s, which limits the potential gain from caching those tables in Stage 2 on this clip.

### Output storage with live despill

With backend despill set to zero, the cutout’s RGB matched the raw foreground exactly in every pixel of all 16 frames. PyTorch 0.6.3 uses one RGBA sequence for both outputs. In a separate Blender 5.3 test on a saved 320 × 180 bake, I loaded the same EXR as two image data-blocks using Straight and None alpha modes. The rendered green and blue despill results, matte and raw foreground were pixel-identical to the two-file setup. PyTorch 0.6.1 and 0.6.2 wrote both sequences.

This isolated OpenCV test used the preloaded output frames from the profile above. Each row shows the median of three passes over 16 frames at 1280 × 720. One worker wrote each sequence, with two sequences written concurrently. Reads were sequential with a warm filesystem cache. PNG timing includes conversion between linear float and unsigned 16-bit samples. These times exclude model execution and Blender and cannot be subtracted from Analyze time.

| Output format | Size | Write | Read | Preserves half-float values |
| --- | ---: | ---: | ---: | --- |
| Previous ZIP EXR, RGBA + RGB | 102.79 MiB | 6.70 s | 1.08 s | Yes |
| ZIP EXR, alpha + RGB | 52.71 MiB | 6.03 s | 0.60 s | Yes |
| ZIP EXR, RGBA only | 53.60 MiB | 6.80 s | 0.58 s | Yes |
| Uncompressed EXR, RGBA only | 112.68 MiB | 0.32 s | 0.08 s | Yes |
| Linear 16-bit PNG, RGBA only, compression level 1 | 45.72 MiB | 2.10 s | 0.57 s | No |

One ZIP EXR per frame saved 47.9% of output space. Including the 62.38 MiB input copies, total frame storage fell from 165.17 to 115.98 MiB (29.8%). The PNG saved another 7.88 MiB, but 29.4% of pixels had at least one raw RGB component outside 0–1. Values ranged from −0.0116 to 2.4434. A direct linear PNG conversion clipped those values, including some in transparent regions. The percentage describes raw pixels, not visible image differences.

### Fast Stage 2 Reconstruction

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

### MPS optimization experiments for 0.6.3

These experiments used temporary copies of [the inference code at a2c60fa](https://github.com/31samu/CorridorKey2.0/tree/a2c60fa0f10e97a14b705fdae4d0c5744418c5a5) on the 16 GB M1 Pro. The packaged extension includes the single-sequence cache change. The experimental model changes below remain separate.

Each process ran PyTorch 2.9.1 with optimized BF16, Larger Batches, native attention off, low VRAM, Single Frame (stride 1), Stage 2 batch size one and no hints. The 16 standard 720p frames were padded to 1280 × 768. Each run wrote one ZIP half-float RGBA EXR per frame with zero backend despill. I tested four configurations in the order shown, then repeated them in reverse order. No warm-ups were discarded. Backend time includes launch, model loading, output and exit. Stage 1 spans the first Hann log line to the last window message. The final interval covers model transfer, Stage 2 and output completion.

| Experiment | Backend runs (s) | Mean Stage 1 | Mean final interval | Output vs reference |
| --- | ---: | ---: | ---: | --- |
| Reference | 74.01, 72.69 | 15.38 s | 37.77 s | Identical on repeat |
| Matrix projection and overlapping patches | 62.14, 62.63 | 15.20 s | 27.87 s | Small differences in all 16 files |
| Larger Stage 2 attention batches | 68.53, 71.58 | 15.16 s | 35.77 s | All files identical |
| Skip unused Stage 1 heads | 69.13, 72.38 | 14.12 s | 37.35 s | All files identical |

**Reconstruction.** Replacing the final transposed convolution with a float32 projection of BF16 inputs and weights, followed by summing four overlapping patch contributions, saved 9.89 s in the final interval. Average backend time fell by 15%. Across both runs, mean absolute alpha error was 0.000134 and the maximum was 0.00391. Raw linear RGB channel differences averaged 0.000222, with a maximum of 0.0742 and 0.00777% over 0.01. The two trials agreed with each other. Check more footage, HDR, higher resolutions and alternative accumulation orders before offering this path.

**Attention.** Increasing the Swin window batch from 4 to 16 and the CSwin strip batch from 4 to 32 saved about 2 s in the final interval on average. A separate synchronized check on identical inputs alternated execution order, discarded frame one and took the median of the next four frames. The six Swin calls together went from 660 to 657 ms per frame and the two CSwin calls from 113 to 132 ms. The direct timings varied considerably. A further single run grouping shifted regions by token count and gathering flattened indices matched all 16 files but took 125.65 s. The unchanged stages alone took 64.37 s through the final Stage 1 window, so that run cannot isolate the effect of grouping. There is no consistent case for a larger default batch on this machine.

**Stage 1.** With no overlapping windows, omitting both the bottleneck and auxiliary predictions saved 1.26 s during Stage 1, about 1.7% of the original backend time. In the synchronized check the two heads took 16.8 and 42.3 ms per frame. Computing only auxiliary alpha took 20.8 ms and matched the full head's alpha. The larger differences in total runtime include variation outside Stage 1.

**Four Frames check.** With stride two and seven overlapping windows, I kept auxiliary alpha for only the two frames reused by the next window, omitted it on the last window and skipped the bottleneck head. The reference and modified runs produced identical SHA-256 hashes for all 16 EXRs. Stage 1 took 28.21 and 28.20 s respectively. Backend times were 104.45 and 105.32 s. One run per setting showed no meaningful saving. These runs took place in a slower session, so compare only within this pair.

### MPS Stage 2 batch size

One run per setting on the M1 Pro with PyTorch 2.9.1 and the 0.6.0 fork used the same 16 scene-linear 720p inputs padded to 1280 × 768. Stage 1 used Single Frame, stride 1 and Larger Batches. Optimized BF16 was on, native attention and frame caching were off, and despill was 0.5. Backend time includes loading through process exit. The last interval runs from the final Stage 1 window log to completion of both half-float EXR outputs. It includes model transfers, refinement and writing.

| Stage 2 frames per batch | Backend time | After last Stage 1 window | Peak footprint |
| ---: | ---: | ---: | ---: |
| 1 | 68.70 s | 35.46 s | 5.59 GiB |
| 2 | 69.75 s | 36.19 s | 5.58 GiB |

The 32 EXR files matched by SHA-256. This spot check showed no clear benefit from larger batches. Profiling Stage 2 separately from transfers and export would help identify the next optimization.

### MPS area resize

The MoGe input uses a non-integer reduction. I tested the separable GPU approach from [PR #10](https://github.com/nikopueringer/CorridorKey2.0/pull/10) against the fork’s CPU area resize with transfers back to MPS. Each sample resized a single synthetic BF16 RGB frame on PyTorch 2.9.1. Times are synchronized medians of 20 calls after three warm-ups. No temporal model or file I/O was involved.

| Padded input → MoGe | Current | GPU | GPU with reused weights |
| --- | ---: | ---: | ---: |
| 1280 × 768 → 280 × 168 | 1.70 ms | 2.40 ms | 1.70 ms |
| 1920 × 1152 → 420 × 252 | 3.20 ms | 4.97 ms | 4.05 ms |

Both GPU variants changed the resized input by up to 0.00391. These measurements favor keeping the current implementation on the M1 Pro.

### MPS inference and parallel EXR writing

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

### MPS fork verification

The `31samu/CorridorKey2.0` changes in `07d531d` use direct checkpoint assignment in place of the prototype's initialization override. These are single verification runs on the 16 GB M1 Pro with PyTorch 2.9.1. Use them to check compatibility and approximate costs. They do not establish repeatable speedups.

| Stage 1 and hint | Installed | Fast load | Fast load + BF16 | Fast load + BF16 + cache |
| --- | ---: | ---: | ---: | ---: |
| Single Frame, stride 1 | 89.44 s | 79.05 s | 72.88 s | 71.78 s |
| Four Frames, stride 2, first-frame alpha hint | 90.98 s | — | — | 77.98 s |
| Automatic, selected 1 frame and stride 1 | 90.91 s | — | — | 77.48 s |

Each process ran from launch to exit on the same 16 linear 1280 × 720 frames as the prototype (1280 × 768 padded), including model loading and both half-float EXR outputs. Manual windows used Larger Batches. Automatic warned about available memory in both runs and completed. The hint came from the first baseline cutout's alpha. Each fork run matched all 32 corresponding installed-backend files by SHA-256. Peak process footprint for Single Frame fell from 7.36 GiB to 5.58 GiB with BF16. The 512 MiB cache budget allowed 180 MiB of temporary views. Native MPSGraph attention was off.

### Earlier measurements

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

### Standard test for future runs

1. Use source frames 17–32 of `test-footage/pink-outfit-720p.mp4`, counting the first source frame as 1. Bake in the Blender scene compositor at 1280 × 720 and 100% scale. Keep the source placement, frame rate, and render settings the same. Leave the alpha hint and garbage mask disconnected and set despill strength to 0.5.
2. Use single-frame Stage 1 with a stride of one for the baseline. To test four-frame time awareness, repeat the run with a four-frame window and stride of two. To test native MPSGraph attention, repeat the same MPS configuration with the kernel enabled and keep the batch sizes fixed.
3. Run one warm-up and three measured bakes per configuration, with a fresh output cache for each bake. Time **Analyze** from click to result available. If measuring backend time separately, record the interval explicitly. Record the median, seconds per frame, peak backend process memory if sampled, and the Blender and backend versions.
4. Record the padded model dimensions, precision, and output files. The stock builds write different formats and passes, so their **Analyze** times compare the full Blender workflows. For an inference-only comparison, use timings that exclude model loading and output encoding on both runs.
