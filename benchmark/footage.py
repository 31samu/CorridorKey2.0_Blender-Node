# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the bundled reference before timing."""
import hashlib
import subprocess

REFERENCE = 'tears-of-steel-07_3b.mp4'
REFERENCE_SHA256 = '986a4ca24c004d589778d02195aee6b7484cfb13e461a7a2c75fe2b5f444e6a5'
PIXELS_SHA256 = '7b09adde676e36ca0e6d882ef885ebb61723c2c40acf172666f921f2b7afe989'


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def verify(clip, ffmpeg):
    original = digest(clip)
    if clip.name == REFERENCE and original != REFERENCE_SHA256:
        raise RuntimeError(f'Restore {REFERENCE} from the benchmark kit. Its checksum differs.')
    pixels = subprocess.check_output([
        ffmpeg, '-nostdin', '-v', 'error', '-i', clip, '-map', '0:v:0',
        '-frames:v', '50', '-pix_fmt', 'yuv420p', '-fps_mode', 'passthrough',
        '-f', 'hash', '-hash', 'sha256', '-',
    ], text=True).strip().split('=')[-1]
    standard = pixels == PIXELS_SHA256
    if not standard and original == REFERENCE_SHA256:
        raise RuntimeError('Decoded reference frames differ. Check the managed FFmpeg version.')
    print('Tears of Steel 07_3b verified.' if standard else
          'Custom input. Only compare results with the same clip.', flush=True)
    return dict(reference_clip=standard, reference_id=REFERENCE if standard else None,
                source_sha256=original, clip_sha256=original, first_50_frames_sha256=pixels)
