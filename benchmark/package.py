# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a portable test kit outside the repository with standard Python 3."""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from footage import REFERENCE, REFERENCE_SHA256, digest

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, help="New ZIP path")
args = parser.parse_args()
archives = list(root.parent.glob("corridorkey_pytorch_compositor-*.zip"))
if len(archives) != 1:
    parser.error("Keep one extension ZIP in the repository root.")
extension = archives[0]
version = extension.stem.split("-")[-1]
output = args.output or root.parent.parent / f"CorridorKey-Benchmark-{version}.zip"
files = [root / n for n in (REFERENCE, "benchmark.py", "footage.py", "metrics.py", "time_backend.py", "Run.command", "Run.cmd", "README.md")]
files.append(extension)
if not all(p.is_file() for p in files):
    parser.error("Missing benchmark files.")
if digest(root / REFERENCE) != REFERENCE_SHA256:
    parser.error("Restore the original Tears of Steel clip before packaging.")
with ZipFile(output, "x", ZIP_DEFLATED) as archive:
    for path in files:
        archive.write(path, "CorridorKey-Benchmark/" + path.name)
print(output.resolve())
