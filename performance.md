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

- **MLX 0.4.3.** Four Frames took 11.4% longer at 720p and 11.6% longer at 1536 × 1024.
- **MPS.** At 720p, stock MPS 0.5.1 took 3.37× as long as MLX 0.4.0 in Single Frame. Four Frames took about the same time as Single Frame on MPS. Native MPSGraph attention reduced the stock single-frame time by 12.9%. In MPS 0.5.2, Larger Batches reduced it by 13.2%, and both options together reduced it by 18.1% to 80.61 s.
- **MPS 0.6.0.** With Larger Batches, median Analyze time was 14.1% lower than the earlier 0.5.2 result with the same window and batch sizes. The two versions ran in separate sessions. With 0.6.0, enabling native attention reduced median Analyze time by another 4.9% with little change in memory use.

#### Test notes

Backend wall time includes model loading and output writes. Peak backend footprint is the highest macOS `time -l` peak memory footprint among the three timed backend processes. MLX wrote cutout, despilled foreground, and raw foreground as 16-bit PNGs. MPS used PyTorch 2.9.1 and wrote cutout and raw foreground as EXRs. The MLX backend reports its 24 fps default for PNG sequences even though the Blender scene ran at 25 fps. The 720p model padded to 1280 × 768. For 1536 × 1024, Blender fit the same 16:9 footage at 1536 × 864 inside the larger canvas.

The optional MPSGraph kernel was built in a scratch checkout with the same model files and batch sizes as stock single-frame MPS. All four bakes completed and logged that native attention was enabled. The logs also printed `Failed to import MPS module`. In the two median-time single-frame runs, the absolute alpha difference averaged 0.00035 on a 0–1 scale. About 0.026% of pixels differed by more than 0.10.

The 0.5.2 preset raised full-attention query chunks from 128 to 512 tokens, Swin batches from 1 to 4, and MLP chunks from 4,096 to 16,384 tokens. Compared with the median stock MPS run, mean absolute alpha differences were 0.00021 with Larger Batches and 0.00038 with both options. One pixel differed by more than 0.10 with Larger Batches alone. With both options, 0.029% of pixels exceeded that threshold.

The MPS 0.5.2 runs used the same benchmark in a separate session. Their warm-ups took 114.88 s with Larger Batches and 124.22 s with both options.

The packaged 0.6.0 extension used the [MPS fork](https://github.com/31samu/CorridorKey2.0/tree/07d531d60252c963fa7c3a42c03ccfb7dd5b9da6) with Optimize MPS Inference on, temporary frame caching off, native attention off and automatic deletion of temporary input copies on. The warm-up took 76.65 s. The three timed runs took 73.948, 73.152 and 73.375 s. All 32 half-float EXRs in each run matched the original backend’s Single Frame reference by SHA-256.

The matching 0.6.0 native attention test used the same Blender setup and model with the optional library enabled in all four logs. The warm-up took 72.21 s. The measured runs took 71.408, 69.792 and 68.277 s. Comparing the two median runs across 16 frames, the mean absolute alpha difference was 0.000393 on a 0–1 scale, the maximum was 0.289 and 0.0304% of pixels differed by more than 0.10. Mean absolute raw foreground channel difference was 0.000482. Native attention remains optional. These measurements precede 0.6.1’s live despill.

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
