"""An optional, importable analysis of the forces field on any trajectory."""
from __future__ import annotations

# Configuration
analysis_id = "demo.force-components"
title = "Force components"
title_zh = "受力分量"
version = "1.0"
mode = "trajectory"
description = "RMS in-plane and normal forces on the selected atoms, or on every atom. Requires forces in eV/Å."
description_zh = "沿表面法向和面内分解受力，默认对所有原子取均方根。需要单位为 eV/Å 的 forces 属性。"
input_path = "OUTCAR"
output_path = "force-components.lens.json"

import math
from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory


def analyze(ctx: Analysis, normal_x: float = 0.0, normal_y: float = 0.0, normal_z: float = 1.0) -> None:
    normal = [normal_x, normal_y, normal_z]
    norm = math.hypot(*normal)
    if not norm:
        raise ValueError("The surface normal must be nonzero")
    normal = [v / norm for v in normal]
    frames, plane, axial = [], [], []
    for record in ctx.frames():
        field = record["fields"].get("forces")
        if not field or field["width"] != 3:
            raise ValueError(f"Frame {record['number']} needs a three-component forces field")
        data = field["data"]
        selected = record["selection"] or range(1, len(record["elements"]) + 1)
        parallel = perpendicular = 0.0
        for atom in selected:
            force = data[(atom-1)*3:atom*3]
            projection = math.fsum(v * w for v, w in zip(normal, force))
            perpendicular += projection**2
            parallel += math.fsum((f-projection*n)**2 for f, n in zip(force, normal))
        plane.append(math.sqrt(parallel / len(selected)))
        axial.append(math.sqrt(perpendicular / len(selected)))
        frames.append(record["number"])
    ctx.line("Normal force", "Frame", "RMS normal (eV/Å)", frames, axial, frames)
    ctx.line("In-plane force", "Frame", "RMS in-plane (eV/Å)", frames, plane, frames)
    ctx.scatter("Force components", "Normal (eV/Å)", "In-plane (eV/Å)", axial, plane, frames)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path))
