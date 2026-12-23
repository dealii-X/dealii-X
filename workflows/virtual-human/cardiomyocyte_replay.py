#!/usr/bin/env python3
"""Render archived membrane fields downstream of the iHeart anatomical replay."""

import argparse
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


def heart_window(series):
    collection = ET.parse(series).findall("./Collection/DataSet")
    times = [float(entry.attrib["timestep"]) for entry in collection]
    if (len(times) < 2 or not all(map(math.isfinite, times))
            or any(left >= right for left, right in zip(times, times[1:]))):
        raise ValueError(f"{series}: expected a time-ordered iHeart PVD")
    for member in {entry.attrib["file"] for entry in collection}:
        if not (series.parent / member).is_file():
            raise FileNotFoundError(series.parent / member)
    return times


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("heart", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("preview", type=Path)
    parser.add_argument("movie", type=Path)
    args = parser.parse_args()
    times = heart_window(args.heart)
    print(f"iHeart source {args.heart} ({len(times)} states, {times[0]:g}–{times[-1]:g} s)", flush=True)
    print("Rendering the archived baseline and severe membrane simulations on their native time grids.", flush=True)
    env = os.environ.copy()
    env.setdefault("FFMPEG", "/opt/conda/envs/coral/bin/ffmpeg")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    with tempfile.TemporaryDirectory(dir=args.preview.parent, prefix=".matplotlib-") as config:
        env["MPLCONFIGDIR"] = config
        subprocess.run(
            [sys.executable, str(args.archive / "render_results.py"), "both", str(args.preview),
             "--movie-output", str(args.movie)],
            env=env, check=True,
        )


if __name__ == "__main__":
    main()
