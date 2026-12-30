"""Example showing when a pair enters or leaves a local shell."""
from __future__ import annotations

# Configuration
analysis_id = "examples.coordination-map"
title = "Coordination history"
title_zh = "位点配位变化"
description_zh = "选择表面位点，默认取前 24 个铜原子。按截断半径（Å）统计邻近的铜原子。适用于轴对齐的正交晶胞。"
version = "1.0"
mode = "trajectory"
input_path = "interface.extxyz"
output_path = "shell.lens.json"
description = "Select surface sites or use up to 24 Cu atoms. Count nearby Cu atoms per site within the cutoff (Å). Axis-aligned cells."

from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory, distance


def analyze(ctx: Analysis, cutoff: float = 3.0) -> None:
    frames, counts = [], []
    if cutoff <= 0:
        raise ValueError("Use a positive cutoff in Å")
    for frame in ctx.frames():
        copper = [i + 1 for i, symbol in enumerate(frame["elements"]) if symbol == "Cu"]
        sites = frame["selection"] or copper[:24]
        if not copper or not sites:
            raise ValueError("Expected Cu atoms")
        if counts and len(sites) != len(counts[0]):
            raise ValueError("Site count changed")
        row = [sum(distance(frame, a, b) <= cutoff for b in copper if a != b) for a in sites]
        counts.append(row)
        frames.append(frame["number"])
    stride = frames[1] - frames[0] if len(frames) > 1 else 1
    edges = [v - stride/2 for v in frames] + [frames[-1] + stride/2]
    ctx.heatmap("Site coordination", "Frame", "Site #", "Cu neighbours",
                edges, [i + 0.5 for i in range(len(counts[0]) + 1)],
                [value for series in zip(*counts) for value in series], frames * len(counts[0]))
    ctx.line("Mean coordination", "Frame", "Cu neighbours", frames, [sum(v) / len(v) for v in counts], frames)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path))
