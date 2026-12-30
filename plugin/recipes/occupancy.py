"""Example using the raw source coordinates and the current selection."""
from __future__ import annotations

# Configuration
analysis_id = "examples.xy-occupancy"
title = "XY occupancy"
title_zh = "XY 占据分布"
description_zh = "选择一个或多个原子，默认取第一个原子。统计原始 XY 坐标的出现次数，点击色块可逐帧查看。"
version = "1.0"
mode = "trajectory"
input_path = "path-sites.extxyz"
output_path = "occupancy.lens.json"
description = "Choose one or more atoms. Map their raw XY coordinates and inspect every frame contributing to each bin. Default: atom 1."

from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory


def analyze(ctx: Analysis, bins: int = 20) -> None:
    x, y, refs, mean_z, frames = [], [], [], [], []
    for frame in ctx.frames():
        selected = frame["selection"] or [1]
        heights = []
        for index in selected:
            a, b, z = frame["positions"][index - 1]
            x.append(a)
            y.append(b)
            refs.append(frame["number"])
            heights.append(z)
        mean_z.append(sum(heights) / len(heights))
        frames.append(frame["number"])
    ctx.histogram2d("XY occupancy", "X (Å)", "Y (Å)", x, y, refs, bins)
    ctx.line("Mean height", "Frame", "Z (Å)", frames, mean_z, frames)
    ctx.scatter("Sample positions", "X (Å)", "Y (Å)", x, y, refs)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path))
