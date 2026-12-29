# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the CorridorKey 2.0 PyTorch CLI for MPS or CUDA."""

import os
from pathlib import Path
import re
import shutil

from . import runtime_target
from .node_tree import window_stride
from .runtime_target import BACKEND_NAME
from .sequences import KEYED_FRAMES, RAW_FOREGROUND, OutputSequence

EXR_FORMATS = ("PIZ", "ZIP", "NONE")
PNG_FORMATS = ("PNG", "PNG10", "MATTE")
LINEAR_COLOR_SPACE = "Linear Rec.709"
PROGRESS_LINE = re.compile(rb"^ +window (\d+)/(\d+) \[", re.MULTILINE)


def validate_runtime(python, checkout, ffmpeg):
    if not python.is_file() or not os.access(python, os.X_OK):
        raise ValueError(f"Choose the {BACKEND_NAME} environment's Python executable in the add-on preferences.")
    if not (checkout / "infer.py").is_file() or not (checkout / "corridorkey/runtime.py").is_file():
        raise ValueError("Choose the CorridorKey 2.0 folder containing infer.py.")
    for stem in ("corridorkey_v2", "foundation_stats"):
        if not any((checkout / "weights" / f"{stem}.{suffix}").is_file() for suffix in ("safetensors", "pt")):
            raise ValueError("Run scripts/download_weights.py in the CorridorKey 2.0 folder first.")
    if not shutil.which(str(ffmpeg)):
        raise ValueError("Install FFmpeg on PATH or choose the FFmpeg executable in the add-on preferences.")


def output_plan(cache_format, *, native, strip):
    """Describe the backend files and any conversion needed before playback."""
    writer = cache_format if native else "ZIP"
    if native and strip and cache_format == "PRORES":
        # Restore strip orientation before the single lossy encode.
        writer = "PNG"
    return {
        "writer": writer,
        "kind": "alpha" if cache_format == "MATTE" else "cutout",
        "format": "video" if writer == "PRORES" else "png" if writer in PNG_FORMATS else "exr",
        "convert": writer == "ZIP" and cache_format != "ZIP",
        "finish_png": cache_format in PNG_FORMATS or cache_format == "PRORES",
    }


def analysis_command(python, checkout, ffmpeg, config, output, fps):
    cache_format = config["cache_format"]
    plan = config["output_plan"]
    writer_format = plan["writer"]
    command = [
        str(checkout / "infer.py"),
        "--input", config["destination"], "--output_dir", str(output),
        "--output_format", plan["format"], "--outputs", plan["kind"],
        "--exr_dtype", "float" if cache_format in PNG_FORMATS else config["exr_dtype"],
        "--despill_strength", str(config["despill_strength"]),
        "--frame_dir_linear", "--frame_dir_fps", str(fps),
        "--ffmpeg_bin", str(ffmpeg), "--temp_dir", str(output.parent / "scratch"),
    ]
    if config.get("preview") and config["last"] > config["first"]:
        command.append("--preview_first_frame")
    if config["model_scale"] != 1:
        command.extend(("--model_scale", str(config["model_scale"])))
    if not config["carry_hint"]:
        command.append("--no_carry_hint")
    else:
        command.extend(("--carry_hint_quality", str(round(config["carry_confidence"], 7))))
    if writer_format == "PRORES":
        command.append("--cutout_linear")
    if writer_format == "PNG10":
        command.extend(("--png_rgb_bits", "10"))
    if writer_format == "NONE":
        command.extend(("--exr_compression", "none"))
    elif writer_format == "PIZ":
        command.extend(("--exr_compression", "piz"))
    if runtime_target.is_mps() and config.get("mps_optimized"):
        command.append("--mps_fp16")  # Includes fast loading and fast reconstruction.
    if (temporal := config["time_awareness"]) != "AUTO":
        frames = int(temporal)
        command.extend(("--hann_chunk", str(frames), "--hann_stride", str(window_stride(frames, config["overlap"])), "--low_vram"))
        if runtime_target.is_mps():
            query_tokens, swin_batch, mlp_tokens = (512, 4, 16384) if config["larger_batches"] else (128, 1, 4096)
            # A manual window bypasses upstream's automatic Metal batch limits.
            command.extend((
                "--low_vram_foundation_chunk", "1",
                "--low_vram_full_attn_query_chunk_tokens", str(query_tokens),
                "--low_vram_swin_window_batch", str(swin_batch),
                "--low_vram_mlp_chunk_tokens", str(mlp_tokens),
            ))
    if hint := config.get("hint"):
        hint_option = "--hint_video" if hint["every_frame"] else "--hint_first_frame"
        command.extend((hint_option, hint["path"], "--hint_quality", str(hint["confidence"])))
        if hint.get("index"):
            command.extend(("--hint_frame_index", str(hint["index"])))
    if "session" in config:
        return command
    command = [str(python), "-E", "-s", "-X", "utf8", "-u", *command]
    if config["context"] == "strip" or plan["convert"]:
        return [
            str(python), "-I", "-X", "utf8", str(Path(__file__).with_name("fit_bake.py")), "key",
            str(output.parent), *command,
        ]
    return command


def output_sequences(output, cache_format="ZIP"):
    if cache_format == "MATTE":
        return (OutputSequence(KEYED_FRAMES, output / "baked-input_alpha_png", ".png", "NONE", "Non-Color"),)
    # Two Blender data-blocks read the same RGBA pixels with different alpha handling.
    if cache_format == "PRORES":
        ext, folder = "mov", output
    else:
        ext = "png" if cache_format in PNG_FORMATS else "exr"
        folder = output / f"baked-input_cutout_{ext}"
    return (
        OutputSequence(KEYED_FRAMES, folder, f".{ext}", "STRAIGHT", LINEAR_COLOR_SPACE),
        OutputSequence(RAW_FOREGROUND, folder, f".{ext}", "NONE", LINEAR_COLOR_SPACE),
    )


class WindowFeedback:
    """Read each profile once, including retries after Stage 1 starts."""

    def __init__(self, config):
        self.config = config
        self.offset = 0
        self.attempt_start = 0
        self.memory_warning = False
        self.hint_warning = ""

    @property
    def warning(self):
        if self.memory_warning:
            return (self.hint_warning + "\nOne frame may exceed budget").strip()
        return self.hint_warning

    def update(self, path):
        try:
            with path.open("rb") as log:
                log.seek(self.offset)
                for line in log:
                    if not line.endswith(b"\n"):
                        break
                    self.offset += len(line)
                    if b"Even a single-frame window may not fit" in line:
                        self.memory_warning = True
                    if b"Retrying MPS Auto" in line:
                        self.attempt_start = self.offset
                    if b"Auto VRAM:" not in line:
                        continue
                    match = re.search(rb"hann_chunk=(\d+), hann_stride=(\d+),", line)
                    if match:
                        self.update_warnings(*map(int, match.groups()))
        except OSError:
            pass

    def update_warnings(self, chunk, stride):
        self.memory_warning = False
        self.hint_warning = ""
        config = self.config
        count = config["last"] - config["first"] + 1
        hint = config.get("hint")
        index = hint.get("index", 0) if hint else 0
        longest = max(index + 1, count - index)
        carry = longest > chunk > stride and config["carry_hint"]
        if hint and hint["every_frame"] and carry:
            self.hint_warning = "Carry replaces shared hints"
        elif hint and not hint["every_frame"] and longest > chunk and not carry:
            self.hint_warning = "Hint affects one frame only" if chunk == 1 else "Hint limited to first window"


def read_progress(data):
    matches = PROGRESS_LINE.findall(data)
    if matches:
        current, total = matches[-1]
        return 2, "Analyzing windows", int(current), int(total)


def preparation_message(data):
    for marker, label in (
        (b"Hann stage1:", "Analyzing windows"),
        (b"frozen VFM prepass:", "Extracting features"),
        (b"RVM continuous prepass:", "Preparing motion features"),
        (b"Reusing loaded CorridorKey model", "Reusing loaded model"),
    ):
        if marker in data:
            return f"2/3 · {label}…"
    return "2/3 · Loading model…"
