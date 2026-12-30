"""Example correlating two coordinates of a pair of adsorbates."""
from __future__ import annotations

# Configuration
analysis_id = "examples.pair-motion"
title = "Adsorbate approach"
title_zh = "吸附物靠近过程"
description_zh = "选择两个原子，默认取前两个碳。对照原子间距与相对表面高度，表面基准为 Z 坐标（Å）。适用于轴对齐的正交晶胞。"
version = "1.0"
mode = "trajectory"
input_path = "path-sites.extxyz"
output_path = "coupling.lens.json"
description = "Select two atoms or use the first two C atoms. Correlate pair distance with mean Z above a fixed surface plane. Axis-aligned cells."

import math
from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory, distance


def analyze(ctx: Analysis, surface_z: float = 0.0, bins: int = 16) -> None:
    pairs, z, frames = [], [], []
    for frame in ctx.frames():
        selected = frame["selection"] or [i+1 for i, atom in enumerate(frame["elements"]) if atom == "C"][:2]
        if len(selected) != 2:
            raise ValueError("Select exactly two adsorbate atoms")
        a, b = selected
        pairs.append(distance(frame, a, b))
        z.append(math.fsum(frame["positions"][i-1][2] for i in selected) / 2 - surface_z)
        frames.append(frame["number"])
    ctx.scatter("Pair approach", "Pair distance (Å)", "Mean height (Å)", pairs, z, frames)
    ctx.histogram2d("Pair distribution", "Pair distance (Å)", "Mean height (Å)", pairs, z, frames, bins)
    ctx.line("Pair separation", "Frame", "Pair distance (Å)", frames, pairs, frames)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path))
