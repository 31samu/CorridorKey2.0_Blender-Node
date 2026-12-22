"""Read benchmark phases and optional macOS time -l measurements."""
import re


def backend_metrics(report, mac=True):
    phases = re.search(r'^Benchmark startup=([0-9.]+) processing=([0-9.]+)', report, re.M)
    metrics = {}
    if phases:
        metrics = dict(startup_s=round(float(phases[1]), 3), processing_s=round(float(phases[2]), 3))
    if not mac:
        return metrics
    peak = re.search(r'^[ \t]*(\d+)\s+peak memory footprint', report, re.M)
    wall = re.search(r'^[ \t]*(\d+(?:[.,]\d+)?)\s+real\b', report, re.M)
    return {
        **metrics,
        'backend_s': float(wall[1].replace(',', '.')) if wall else None,
        'peak_GiB': round(int(peak[1]) / 2**30, 3) if peak else None,
    }
