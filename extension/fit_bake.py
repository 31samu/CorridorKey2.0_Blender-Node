# SPDX-License-Identifier: GPL-3.0-or-later
"""Rotate and pad scene-linear strip frames without resampling their pixels."""

import json
import os
from pathlib import Path
import subprocess
import sys

os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"

import cv2
import numpy as np


def fit_frames(folder, width, height, quarter_turns, hint=None):
    frames = sorted(folder.glob("*.exr"))
    sizes = [(height, width) if turns % 2 else (width, height) for turns in quarter_turns]
    canvas_width = max(w for w, _ in sizes)
    canvas_height = max(h for _, h in sizes)
    geometry = [
        [w, h, (canvas_width - w) // 2, (canvas_height - h) // 2, turns]
        for (w, h), turns in zip(sizes, quarter_turns, strict=True)
    ]
    for path, frame in zip(frames, geometry, strict=True):
        fit_frame(path, canvas_width, canvas_height, frame)
    if hint is not None:
        if hint.is_dir():
            mattes = [hint / path.with_suffix(".png").name for path in frames]
            hint_frames = zip(mattes, geometry, strict=True)
        else:
            hint_frames = [(hint, geometry[0])]
        for path, frame in hint_frames:
            fit_frame(path, canvas_width, canvas_height, frame)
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


def finish_frames(output, geometry, extension, cache_format, exr_dtype, convert):
    """Restore strip orientation and convert older backends' output in one pass."""
    folder = output / f"baked-input_cutout_{extension}"
    paths = sorted(folder.glob(f"cutout_*.{extension}"))
    if geometry is None:
        geometry = [None] * len(paths)
    else:
        canvas = (max(h for _, h, *_ in geometry), max(w for w, *_ in geometry))
    png = cache_format in ("PNG", "PNG10")
    target = output / ("baked-input_cutout_png" if png else "baked-input_cutout_exr")
    target.mkdir(exist_ok=True)
    params = (cv2.IMWRITE_PNG_COMPRESSION, 1) if png else (
        cv2.IMWRITE_EXR_TYPE, cv2.IMWRITE_EXR_TYPE_HALF if exr_dtype == "half" else cv2.IMWRITE_EXR_TYPE_FLOAT,
        cv2.IMWRITE_EXR_COMPRESSION,
        cv2.IMWRITE_EXR_COMPRESSION_NO if cache_format == "NONE" else cv2.IMWRITE_EXR_COMPRESSION_ZIP,
    )
    for path, frame in zip(paths, geometry, strict=True):
        if frame:
            w, h, left, top, turns = frame
            if not convert and not turns and (h, w) == canvas:
                continue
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
    if target != folder:
        folder.rmdir()


if __name__ == "__main__":
    if sys.argv[1] == "key":
        geometry = None if sys.argv[2] == "-" else json.loads(Path(sys.argv[2]).read_text())
        output, writer_format, cache_format, exr_dtype = sys.argv[3:7]
        command = sys.argv[7:]
        extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        subprocess.run(command, check=True, **extra)
        extension = "png" if writer_format in ("PNG", "PNG10") else "exr"
        finish_frames(Path(output), geometry, extension, cache_format, exr_dtype, writer_format != cache_format)
    else:
        fit_frames(
            Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), json.load(sys.stdin),
            Path(sys.argv[4]) if len(sys.argv) > 4 else None,
        )
