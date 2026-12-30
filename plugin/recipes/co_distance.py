"""Plot a selected carbon pair on the original trajectory timeline."""
from __future__ import annotations

# Configuration
analysis_id = "examples.co-distance"
title = "CO pair distance"
title_zh = "CO 碳间距"
description = "Select two carbon atoms. Uses minimum images along periodic axes of an axis-aligned cell."
description_zh = "选择两颗碳原子，按周期方向的最近镜像测距。适用于轴对齐的正交晶胞。"
version = "1.0"
mode = "trajectory"
input_path = "path-sites.extxyz"
output_path = "co-distance.lens.json"

import math
from pathlib import Path
from atomlens_analysis import Analysis, distance, export_trajectory


def time_fs(value: object) -> float | None:
    """extxyz metadata can arrive as text in the viewer or numbers from ASE."""
    if type(value) not in (int, float, str):
        return None
    try:
        time = float(value)
    except (ValueError, OverflowError):
        return None
    return time if math.isfinite(time) else None


def analyze(ctx: Analysis) -> None:
    """Keep time and structure links independent, including for strided frames."""
    times, distances, frames = [], [], []
    for frame in ctx.frames():
        pair = frame["selection"]
        if len(pair) != 2 or pair[0] == pair[1] or any(frame["elements"][i - 1] != "C" for i in pair):
            raise ValueError("Select two different carbon atoms.")
        distances.append(distance(frame, *pair))
        times.append(time_fs(frame.get("info", {}).get("time_fs")))
        frames.append(frame["number"])

    if None not in times:
        ctx.line("C–C", "Time (fs)", "Distance (Å)", times, distances, frames)
    else:
        ctx.warnings.append("Missing time_fs. The x-axis shows original frame numbers.")
        ctx.line("C–C", "Frame", "Distance (Å)", frames, distances, frames)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path), selection=(37, 39))
