# SPDX-License-Identifier: GPL-3.0-or-later
"""Rotate and pad scene-linear strip frames without resampling their pixels."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"

import cv2
import numpy as np


def fit_frames(folder, width, height, quarter_turns, hint=None, hint_index=0):
    frames = sorted(folder.glob("*.exr"))
    sizes = [(height, width) if turns % 2 else (width, height) for turns in quarter_turns]
    canvas_width = max(w for w, _ in sizes)
    canvas_height = max(h for _, h in sizes)
    geometry = [
        [w, h, (canvas_width - w) // 2, (canvas_height - h) // 2, turns]
        for (w, h), turns in zip(sizes, quarter_turns, strict=True)
    ]
    workers = min(4, os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda item: fit_frame(item[0], canvas_width, canvas_height, item[1]),
                      zip(frames, geometry, strict=True)))
        if hint is not None:
            if hint.is_dir():
                mattes = [hint / path.with_suffix(".png").name for path in frames]
                hint_frames = list(zip(mattes, geometry, strict=True))
            else:
                hint_frames = [(hint, geometry[hint_index])]
            list(pool.map(lambda item: fit_frame(item[0], canvas_width, canvas_height, item[1]),
                          hint_frames))
    (folder / "geometry.json").write_text(json.dumps(geometry))


def read_frame(path):
    path_str = str(path)
    if sys.platform == "win32" and not path_str.isascii():
        try:
            data = Path(path_str).read_bytes()
        except OSError:
            return None
        if not data:
            return None
        return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    return cv2.imread(path_str, cv2.IMREAD_UNCHANGED)


def fit_frame(path, width, height, frame):
    w, h, left, top, turns = frame
    if not turns and (w, h) == (width, height):
        return
    source = read_frame(path)
    if source is None:
        raise ValueError(f"Could not read baked frame {path.name}")
    if turns:
        source = np.rot90(source, turns)
    if source.shape[:2] != (h, w):
        raise ValueError(f"Baked frame {path.name} does not match the expected dimensions.")
    if (w, h) != (width, height):
        canvas = np.zeros((height, width, *source.shape[2:]), dtype=source.dtype)
        canvas[top:top + h, left:left + w] = source
        source = canvas
    write_frame(path, source)


def write_frame(path, pixels, params=()):
    temporary = path.with_suffix(f".tmp{path.suffix}")
    temp_str = str(temporary)
    if sys.platform == "win32" and not temp_str.isascii():
        ok, encoded = cv2.imencode(temporary.suffix, pixels, list(params))
        if not ok:
            raise OSError(f"Could not write frame {path.name}")
        with open(temp_str, "wb") as stream:
            stream.write(encoded)
    elif not cv2.imwrite(temp_str, pixels, params):
        raise OSError(f"Could not write frame {path.name}")
    temporary.replace(path)


def encode_prores(folder, command):
    # The backend CLI carries the resolved FFmpeg path and scene frame rate.
    ffmpeg = command[command.index("--ffmpeg_bin") + 1]
    fps = command[command.index("--frame_dir_fps") + 1]
    extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    pattern = str(folder).replace("%", "%%") + os.sep + "cutout_%06d.png"
    subprocess.run([
        ffmpeg, "-nostdin", "-loglevel", "error", "-n", "-framerate", fps,
        "-start_number", "0", "-i", pattern,
        "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le",
        "-alpha_bits", "16", "-colorspace", "bt709", "-color_primaries", "bt709",
        "-color_trc", "linear", "-movflags", "+write_colr", str(folder.parent / "baked-input_cutout.mov"),
    ], check=True, **extra)
    for path in folder.glob("cutout_*.png"):
        path.unlink()
    folder.rmdir()


def finish_frames(directory, command):
    """Restore strip orientation and convert older backends' output in one pass."""
    config = json.loads((directory / "bake.json").read_text())
    plan = config["output_plan"]
    output = directory / "result"
    geometry = None
    if config["context"] == "strip":
        geometry = json.loads((directory / "baked-input" / "geometry.json").read_text())
    cache_format, exr_dtype = config["cache_format"], config["exr_dtype"]
    kind, extension = plan["kind"], plan["format"]
    folder = output / f"baked-input_{kind}_{extension}"
    paths = sorted(folder.glob(f"{kind}_*.{extension}"))
    if geometry is None:
        geometry = [None] * len(paths)
    else:
        canvas = (max(h for _, h, *_ in geometry), max(w for w, *_ in geometry))
        if config.get("preview"):
            # Compute the canvas from every input, but restore only the playhead.
            geometry = geometry[:1]
    png = plan["finish_png"]
    target = output / f"baked-input_{kind}_png" if png else folder
    target.mkdir(exist_ok=True)
    exr_compression = {
        "NONE": cv2.IMWRITE_EXR_COMPRESSION_NO,
        "PIZ": cv2.IMWRITE_EXR_COMPRESSION_PIZ,
    }.get(cache_format, cv2.IMWRITE_EXR_COMPRESSION_ZIP)
    params = (cv2.IMWRITE_PNG_COMPRESSION, 1) if png else (
        cv2.IMWRITE_EXR_TYPE, cv2.IMWRITE_EXR_TYPE_HALF if exr_dtype == "half" else cv2.IMWRITE_EXR_TYPE_FLOAT,
        cv2.IMWRITE_EXR_COMPRESSION, exr_compression,
    )

    def process_one(item):
        path, frame = item
        if frame:
            w, h, left, top, turns = frame
            if not plan["convert"] and not turns and (h, w) == canvas:
                return
        pixels = read_frame(path)
        if pixels is None:
            raise ValueError(f"Could not read keyed frame {path.name}")
        if frame:
            if pixels.shape[:2] != canvas:
                raise ValueError(f"Keyed frame {path.name} does not match the model canvas.")
            pixels = np.rot90(pixels[top:top + h, left:left + w], -turns)
        if png and extension != "png":
            pixels = np.clip(pixels, 0, 1)
            if cache_format == "PNG10":
                rgb = pixels[..., :3]
                rgb[:] = np.rint(rgb * 1023) / 1023
            pixels = np.rint(pixels * 65535).astype(np.uint16)
        dest = target / (path.stem + (".png" if png else ".exr"))
        write_frame(dest, pixels, params)
        if dest != path:
            path.unlink()

    workers = min(4, os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(process_one, zip(paths, geometry, strict=True)))
    if target != folder:
        folder.rmdir()
    if cache_format == "PRORES":
        encode_prores(target, command)


if __name__ == "__main__":
    if sys.argv[1] == "key":
        command = sys.argv[3:]
        extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        subprocess.run(command, check=True, **extra)
        finish_frames(Path(sys.argv[2]), command)
    else:
        fit_frames(
            Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), json.load(sys.stdin),
            Path(sys.argv[4]) if len(sys.argv) > 4 else None,
            int(sys.argv[5]) if len(sys.argv) > 5 else 0,
        )
