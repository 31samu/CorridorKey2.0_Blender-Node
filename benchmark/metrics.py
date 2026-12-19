"""Read macOS time -l with either decimal separator."""
import re

def backend_metrics(report):
    peak = re.search(r'^[ \t]*(\d+)\s+peak memory footprint', report, re.M)
    wall = re.search(r'^[ \t]*(\d+(?:[.,]\d+)?)\s+real\b', report, re.M)
    return {
        'backend_s': float(wall[1].replace(',', '.')) if wall else None,
        'peak_GiB': round(int(peak[1]) / 2**30, 3) if peak else None,
    }
