# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve explicit Blender hints in the pinned MLX pipeline."""

from pathlib import Path
import sys

import numpy as np
import torch

from corridorkey_mlx import cli, pipeline


def main(confidence, arguments):
    run = pipeline.run

    def run_with_hint(model, source, destination, scratch, **kwargs):
        every_frame = kwargs.get("hint_source") is not None
        # Match the pinned pipeline's Stage 1 windows and read the hints it
        # already prepared on disk. Overlapping windows may contain carry hints.
        windows = iter(pipeline.temporal_plan(source.count, kwargs["window"], kwargs["stride"])) if every_frame else None

        def apply_explicit_hints(_stage, inputs):
            rgb, hint, moge, radio, rvm, quality = inputs
            if every_frame:
                start, weights = next(windows)
                for offset in range(len(weights)):
                    path = Path(scratch) / f"frame-{start + offset:06d}.npz"
                    with np.load(path, allow_pickle=False) as record:
                        hint[0, offset] = torch.as_tensor(record["hint"])
                quality.fill_(confidence)
            else:
                # The first call contains the explicit hint for source frame 0.
                quality[0, 0] = confidence
                hook.remove()
            return rgb, hint, moge, radio, rvm, quality.bfloat16().float()

        hook = model.stage1.register_forward_pre_hook(apply_explicit_hints)
        try:
            return run(model, source, destination, scratch, **kwargs)
        finally:
            hook.remove()

    pipeline.run = run_with_hint
    try:
        return cli.main(arguments)
    finally:
        pipeline.run = run


if __name__ == "__main__":
    raise SystemExit(main(float(sys.argv[1]), sys.argv[2:]))
