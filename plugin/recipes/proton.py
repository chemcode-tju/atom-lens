"""A three-atom reaction coordinate, independent of any input file format."""
from __future__ import annotations

# Configuration
analysis_id = "examples.proton-transfer"
title = "Proton sharing"
title_zh = "质子共享"
description_zh = "选择两个氧和一个氢，默认取前两个氧和第一个氢。对照 O–H 键长差与 O–O 间距。适用于轴对齐的正交晶胞。"
version = "1.0"
mode = "trajectory"
input_path = "interface.extxyz"
output_path = "proton.lens.json"
description = "Select two O and one H, or use the first two O and first H. Inspect O–H asymmetry versus O–O separation. Axis-aligned cells."

from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory, distance


def analyze(ctx: Analysis, bins: int = 16) -> None:
    delta, separation, frames = [], [], []
    for frame in ctx.frames():
        atoms = frame["elements"]
        indices = frame["selection"] or range(1, len(atoms) + 1)
        oxygens = [i for i in indices if atoms[i-1] == "O"]
        hydrogen = [i for i in indices if atoms[i-1] == "H"]
        if len(oxygens) < 2 or not hydrogen or (frame["selection"] and len(indices) != 3):
            raise ValueError("Select O, H and O")
        a, b = oxygens[:2]
        h = hydrogen[0]
        delta.append(distance(frame, a, h) - distance(frame, b, h))
        separation.append(distance(frame, a, b))
        frames.append(frame["number"])
    ctx.line("Proton sharing", "Frame", "r(O₁H) − r(O₂H) (Å)", frames, delta, frames)
    ctx.histogram2d("Transfer distribution", "Δr (Å)", "O–O distance (Å)", delta, separation, frames, bins)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path))
