# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare the reference footage locally, outside the timed benchmark."""
import hashlib
import subprocess

SOURCE_URL = 'https://videos.pexels.com/video-files/29985922/12867017_3840_2160_25fps.mp4'
SOURCE_SHA256 = 'fcfbf7529e05f1d751348cd0d7e720b28b259a87fb3db2612a745d7af45534e9'
REFERENCE_SHA256 = '576c85f8df483b926979c8f93406f687be98e39495a31d7ab71cd0ffb3a7081a'
# SHA-256 of all 50 decoded 1280 × 720 YUV420P frames, in presentation order.
PIXELS_SHA256 = '4a193ac607bdcf5ec62aa1a39eb3bfd193511d6ac67b40027647f922deb58c24'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def prepare(source, temp, ffmpeg):
    original = digest(source)
    clip = source
    if original == SOURCE_SHA256:
        print('Preparing Pexels 29985922 at 720p…', flush=True)
        clip = temp / 'reference.mp4'
        subprocess.run([
            ffmpeg, '-nostdin', '-v', 'error', '-ss', '1', '-i', source, '-an',
            '-vf', 'scale=1280:720:flags=bicubic', '-frames:v', '50',
            '-c:v', 'libx264', '-threads', '15', '-crf', '16', '-n', clip,
        ], check=True)
    pixels = subprocess.check_output([
        ffmpeg, '-nostdin', '-v', 'error', '-i', clip, '-map', '0:v:0',
        '-frames:v', '50', '-pix_fmt', 'yuv420p', '-fps_mode', 'passthrough',
        '-f', 'hash', '-hash', 'sha256', '-',
    ], text=True).strip().split('=')[-1]
    standard = pixels == PIXELS_SHA256
    if not standard and original in (SOURCE_SHA256, REFERENCE_SHA256):
        raise RuntimeError('Decoded reference frames differ. Check the managed FFmpeg version '
                           'or use the original 720p benchmark file.')
    print('Reference frames verified.' if standard else
          'Custom input. Only compare results with the same clip.', flush=True)
    return clip, dict(reference_clip=standard, source_sha256=original,
                      clip_sha256=digest(clip) if clip != source else original,
                      first_50_frames_sha256=pixels)
