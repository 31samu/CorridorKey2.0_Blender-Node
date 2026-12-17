# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-run cache, diagnostics and timing shared by the standalone editions."""

import json
import re
import tempfile
import shutil
import time
from pathlib import Path


def cache_estimate(frames, width, height, hint_frames, *, exr_dtype=None, native_pixels=0):
    """Uncompressed plate, hint and output bytes. Scratch and compression vary."""
    pixels = width * height
    if exr_dtype:
        # RGB float input and one RGBA output shared by the image and foreground.
        frame_bytes = pixels * (12 + 4 * (2 if exr_dtype == "half" else 4))
    else:
        # RGB16 plate, RGBA16 cutout and two RGB16 foregrounds. Strip
        # processing temporarily holds native frames before fitting/restoring.
        frame_bytes = 6 * pixels + 20 * max(pixels, native_pixels)
    return frames * frame_bytes + hint_frames * 6 * max(pixels, native_pixels)


def size_label(size):
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{max(1, round(size / 1e6))} MB"


def contains_only_cache_files(directory):
    """Refuse recursive deletion if someone stored other files in the job."""
    metadata = {
        "analysis.log", "bake.json", "matte-hint.png", "baked-input/geometry.json",
        "result/settings.json", "result/baked-input_settings.txt",
    }
    frames = re.compile(
        r"(?:baked-input/[0-9]+\.(?:exr|png)|matte-hints/[0-9]+\.png|"
        r"result/(?:cutout|fg|raw_fg)/[0-9]+\.png|"
        r"result/baked-input_cutout_png/cutout_[0-9]+\.png|"
        r"result/baked-input_(cutout|fg)_exr/\1_[0-9]+\.exr)"
    )
    for folder, dirs, files in directory.walk(on_error=raise_walk_error):
        for name in files:
            path = (folder / name).relative_to(directory).as_posix()
            if name != ".DS_Store" and path not in metadata and not frames.fullmatch(path):
                return False
    return True


def raise_walk_error(error):
    raise error


def cleanup(directory, *, incomplete, discard_inputs, report):
    # Only called with the fresh job directory created by this operator.
    # Preserve analysis.log, bake.json and any unrelated files.
    folders = ["scratch"]
    files = ["bake.blend"]
    if incomplete or discard_inputs:
        folders.extend(("baked-input", "matte-hints"))
        files.append("matte-hint.png")
    if incomplete:
        folders.append("result")
    for name in folders + files:
        path = directory / name
        try:
            if name in folders and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        except FileNotFoundError:
            pass
        except OSError as error:
            report({"WARNING"}, f"Could not remove {path}: {error}")


def log_tail(path):
    with path.open("rb") as log:
        log.seek(max(0, log.seek(0, 2) - 16384))
        return log.read()


def failure_message(log, baking):
    try:
        tail = log_tail(log).lower()
    except OSError:
        tail = b""
    if b"no space left" in tail or b"not enough space" in tail:
        return "Free space on the cache drive."
    if b"out of memory" in tail or b"memoryerror" in tail:
        return "Low memory. Try Single Frame."
    if b"permission denied" in tail:
        return "Check footage and cache permissions."
    if b"filenotfounderror" in tail or b"no such file" in tail:
        return "File missing. Check paths in the log."
    return "Bake failed. Open the log." if baking else "Analysis failed. Open the log."


def duration(seconds):
    minutes, seconds = divmod(max(0, round(seconds)), 60)
    return f"{minutes}m {seconds:02d}s" if minutes else f"{seconds}s"


class TimingHistory:
    """One local sample per setup, ordered from oldest to newest."""

    limit = 50

    def __init__(self, path):
        self.path = path
        self.samples = {}
        if path is None:
            return
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
            for key, startup, rate in rows[-self.limit:]:
                if (isinstance(key, list) and all(isinstance(v, (str, int)) for v in key)
                        and all(isinstance(v, (int, float)) and 0 <= v < 1e9 for v in (startup, rate))):
                    self.samples[tuple(key)] = startup, rate
        except (OSError, ValueError, TypeError, RecursionError):
            # A missing or damaged history must never prevent analysis.
            self.samples.clear()

    def estimate(self, key, frames):
        sample = self.samples.get(key)
        if sample is None:
            return None
        startup, per_frame = sample
        return duration(startup + frames * per_frame)

    def record(self, key, frames, timing):
        elapsed = time.monotonic() - timing.started
        self.samples.pop(key, None)
        self.samples[key] = timing.startup, (elapsed - timing.startup) / frames
        if len(self.samples) > self.limit:
            self.samples.pop(next(iter(self.samples)))
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            rows = [(k, *sample) for k, sample in self.samples.items()]
            with tempfile.TemporaryDirectory(dir=self.path.parent) as temp:
                pending = Path(temp) / "timing.json"
                pending.write_text(json.dumps(rows), encoding="utf-8")
                pending.replace(self.path)
        except OSError as error:
            print(f"CorridorKey could not save timing history: {error}")


class Timing:
    def __init__(self):
        self.started = time.monotonic()
        self.stage = None
        self.startup = 0.0
        self.current = 0
        self.remaining = None

    def observe(self, stage, current, total):
        now = time.monotonic()
        if self.stage == "loading" and stage != self.stage:
            self.startup = now - self.since
        if self.stage != stage or current < self.current:
            self.stage = stage
            self.first = self.current = current
            self.since = now
            self.remaining = None
        elif current > self.current:
            self.current = current
            # Exclude model startup and never extrapolate across different stages.
            if 3 <= current < total:
                self.remaining = (now - self.since) * (total - current) / (current - self.first)
            else:
                self.remaining = None

    def label(self, show_estimate=True):
        text = f"Elapsed {duration(time.monotonic() - self.started)}"
        if show_estimate and self.remaining is not None and self.remaining >= 1:
            text += f" · Stage ~{duration(self.remaining)} left"
        return text
