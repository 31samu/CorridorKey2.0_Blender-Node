# SPDX-License-Identifier: GPL-3.0-or-later
"""Private stdin protocol for the pinned PyTorch CLI. EOF releases the model."""

import gc
import json
import os
from pathlib import Path
import sys
import traceback


class ModelLoader:
    """Cache weights only. The CLI still rebuilds all clip and writer settings."""

    def __init__(self, load):
        self.load = load
        self.model = None

    def __call__(self, paths, **options):
        if self.model is None:
            self.model = self.load(paths, **options)
        else:
            # The pinned backend adds these attributes only for low-memory
            # profiles. Auto may select an unrestricted profile on the next clip.
            for module in self.model.modules():
                for name in ("low_vram_enc_frame_chunk", "inference_chunk_tokens",
                             "inference_window_batch", "inference_strip_batch",
                             "inference_query_chunk_tokens"):
                    vars(module).pop(name, None)
            print("Reusing loaded CorridorKey model")
        return self.model


def run_job(directory, argv, strip):
    import infer
    from corridorkey.device import empty_cache, model_device

    # Adapt only the CLI's local loader binding in this isolated process.
    if not isinstance(infer.load_model, ModelLoader):
        infer.load_model = ModelLoader(infer.load_model)
    sys.argv = argv
    try:
        infer.main()
    except SystemExit as error:
        if error.code not in (None, 0):
            raise
    model = infer.load_model.model
    if model is not None:
        from corridorkey.fast_load import move_packed

        device = model_device(model)
        move_packed(model, "cpu")
        if device.type == "mps":
            from corridorkey.runtime import _clear_mps_index_caches

            _clear_mps_index_caches()
        gc.collect()
        empty_cache(device)
    if strip:
        from fit_bake import finish_frames

        config = json.loads((directory / "bake.json").read_text())
        fmt = config["cache_format"]
        geometry = json.loads((directory / "baked-input" / "geometry.json").read_text())
        extension = "png" if fmt in ("PNG10", "MATTE", "PRORES") else "exr"
        finish_frames(directory / "result", geometry, extension, fmt, config["exr_dtype"], False, argv)


def main():
    sys.path[:0] = [sys.argv[1], str(Path(__file__).parent)]
    for line in sys.stdin.buffer:
        item = json.loads(line)
        path, argv, strip = item[:3]
        wait_ready = item[3] if len(item) > 3 else None
        wait_abort = item[4] if len(item) > 4 else None
        directory = Path(path)
        # Native library messages must go to the right job's log too.
        with (directory / "analysis.log").open("ab") as log:
            os.dup2(log.fileno(), 1)
            os.dup2(log.fileno(), 2)
        if wait_ready:
            os.environ["CORRIDORKEY_WAIT_INPUT_READY"] = wait_ready
            if wait_abort:
                os.environ["CORRIDORKEY_WAIT_INPUT_ABORT"] = wait_abort
        try:
            run_job(directory, argv, strip)
        except BaseException:
            traceback.print_exc()
            return 1
        finally:
            os.environ.pop("CORRIDORKEY_WAIT_INPUT_READY", None)
            os.environ.pop("CORRIDORKEY_WAIT_INPUT_ABORT", None)
        with open(os.devnull, "wb") as null:
            os.dup2(null.fileno(), 1)
            os.dup2(null.fileno(), 2)
        marker = directory / "scratch" / "complete"
        marker.parent.mkdir(exist_ok=True)
        marker.touch()


if __name__ == "__main__":
    sys.exit(main())
