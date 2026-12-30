"""Number and mass density profiles along the normal to the a,b plane."""
from __future__ import annotations

# Configuration
analysis_id = "examples.water-density"
title = "Water layer density"
title_zh = "水层密度"
version = "1.0"
mode = "trajectory"
description = "Along the a×b normal in Å. Assign H to the nearest O within the cutoff and count O with two H. Select O atoms to restrict the region. Click a heatmap cell to jump."
description_zh = "沿 a、b 平面的法向分层。将截断距离内的 H 归给最近的 O，只统计带两个 H 的 O。选中氧原子可限定范围，点热图可跳帧。"
label_bins = "Layers"
label_zh_bins = "分层数"
label_oh_cutoff = "O–H cutoff (Å)"
label_zh_oh_cutoff = "O–H 截断距离（Å）"
input_path = "interface.extxyz"
output_path = "water-density.lens.json"

import math
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from atomlens_analysis import Analysis, Lattice, export_trajectory


def water_oxygens(frame: dict, lattice: Lattice, cutoff: float) -> list[int]:
    """Fractional linked cells include periodic neighbors even for tilted cells."""
    positions = frame["positions"]
    divisions = [max(1, math.floor(h/cutoff)) for h in lattice.heights]
    grid = defaultdict(list)
    owners = Counter()

    def bucket(point: list) -> list[int]:
        return [math.floor(x*n) for x, n in zip(lattice.fractional(point), divisions)]

    def wrap(i: int, axis: int) -> int:
        return i % divisions[axis] if lattice.pbc[axis] else i

    for i, symbol in enumerate(frame["elements"]):
        if symbol == "O":
            grid[tuple(wrap(k, j) for j, k in enumerate(bucket(positions[i])))].append(i)
    for h, symbol in enumerate(frame["elements"]):
        if symbol not in ("H", "D"):
            continue
        neighbors = [{wrap(k+delta, j) for delta in (-1, 0, 1)} for j, k in enumerate(bucket(positions[h]))]
        nearest = min(((lattice.separation(positions[h], positions[i]), i)
                       for key in product(*neighbors) for i in grid.get(key, ())), default=(math.inf, -1))
        if nearest[0] <= cutoff:
            owners[nearest[1]] += 1
    selected = set(frame.get("selection", ()))
    return [i for i, n in owners.items() if n == 2 and (not selected or i+1 in selected)]


def analyze(ctx: Analysis, bins: int = 90, oh_cutoff: float = 1.25) -> None:
    if not 4 <= bins <= 512 or not 0 < oh_cutoff <= 2:
        raise ValueError("Use 4–512 bins and an O–H cutoff in (0, 2] Å")
    totals = [0.] * bins
    refs = [[] for _ in range(bins)]
    numbers, matrix, links = [], [], []
    # 18.01528 g/mol, 10^24 cubic angstroms per cubic centimeter.
    equivalent = 18.01528 * 1e24 / 6.02214076e23
    for frame in ctx.frames():
        lattice = Lattice(frame["cell"], frame["pbc"])
        if not numbers:
            height = lattice.heights[2]
        if not math.isclose(lattice.heights[2], height, rel_tol=1e-5):
            raise ValueError("A fixed cell height is required for a common Å axis")
        numbers.append(frame["number"])
        counts = [0] * bins
        for index in water_oxygens(frame, lattice, oh_cutoff):
            z = lattice.fractional(frame["positions"][index])[2]
            if lattice.pbc[2]:
                z %= 1
            if not 0 <= z <= 1:
                raise ValueError("Non-periodic water lies outside the cell. Check the cell origin.")
            counts[min(bins-1, int(z*bins))] += 1
        for i, count in enumerate(counts):
            density = count * bins / lattice.volume
            totals[i] += density
            if count:
                refs[i].append(numbers[-1])
            matrix.append(density * equivalent)
            links.append(numbers[-1])
    if not any(totals):
        raise ValueError("No water detected. Clear the selection or select water oxygens and check O–H cutoff.")
    edges = [i*height/bins for i in range(bins+1)]
    centers = [(a+b)/2 for a, b in zip(edges, edges[1:])]
    mean = [v/len(numbers) for v in totals]
    axis = "Height above cell origin (Å)"
    ctx.line("Water · mean mass density", axis, "ρ (g/cm³)", centers, [v*equivalent for v in mean], refs)
    ctx.line("Water · oxygen number density", axis, "O / Å³", centers, mean, refs)
    step = numbers[1]-numbers[0] if len(numbers) > 1 else 1
    ctx.heatmap("Water · layers by frame", axis, "Frame", "ρ (g/cm³)", edges,
                [n-step/2 for n in numbers]+[numbers[-1]+step/2], matrix, links)
    ctx.warnings.append("Geometric H₂O estimate at oxygen positions. Shared protons and reactive groups can change assignments.")


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path))
