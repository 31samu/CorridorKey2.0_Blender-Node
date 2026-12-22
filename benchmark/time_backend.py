# SPDX-License-Identifier: GPL-3.0-or-later
"""Time the CLI's processing call without changing its model lifetime."""
import sys
import time
from pathlib import Path

launched = float(sys.argv[1])
sys.argv = sys.argv[2:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
import infer

process = infer.run_inference


def timed_processing(*args, **kwargs):
    started = time.monotonic()
    result = process(*args, **kwargs)
    elapsed = time.monotonic() - started
    print(f'Benchmark startup={started - launched:.6f} processing={elapsed:.6f}', flush=True)
    return result


infer.run_inference = timed_processing
infer.main()
