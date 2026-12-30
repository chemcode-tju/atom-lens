"""Example file analysis. Replace this script to extract other OUTCAR observables."""
from __future__ import annotations

# Configuration
analysis_id = "examples.ionic-steps"
title = "Ionic relaxation"
title_zh = "离子弛豫"
description_zh = "读取 VASP OUTCAR 的完整离子步，查看自由能、最大受力与逐原子受力热力图。"
version = "1.1"
mode = "file"
file_patterns = "OUTCAR OUTCAR.* OUTCAR_* OUTCAR-* *.outcar *.outcar.gz"
description = "VASP OUTCAR · Ionic free energy, maximum force and a per-atom force map for complete steps."
input_path = "OUTCAR"
output_path = "relaxation.lens.json"
map_cells = 500_000

import gzip
import math
import re
from pathlib import Path
from atomlens_analysis import Analysis, export


def group_peaks(values: list[float], width: int) -> list[float]:
    """Keep exact peak magnitudes in contiguous atom-index bins, including the final partial bin."""
    return [max(values[i:i+width]) for i in range(0, len(values), width)]


def analyze(ctx: Analysis) -> None:
    types, counts, energies, forces, peaks, links = [], [], [], [], [], []
    atom_count, width = 0, 1
    cell = pending = None
    summary = False
    compressed = ctx.path.suffix.lower() == ".gz"
    source = gzip.open(ctx.path, "rt", encoding="utf-8", errors="replace") if compressed else ctx.path.open(
        encoding="utf-8", errors="replace")
    with source as stream:
        for line in stream:
            if line.lstrip().startswith("POTCAR:"):
                match = re.search(r"POTCAR:\s+\S+\s+([A-Z][a-z]?)(?:_|\s|$)", line)
                if match:
                    types.append(match[1])
            elif "ions per type" in line:
                counts = [int(v) for v in line.split("=")[1].split()]
            elif "direct lattice vectors" in line:
                cell = [[float(v) for v in next(stream, "").split()[:3]] for _ in range(3)]
            elif "POSITION" in line and "TOTAL-FORCE" in line:
                if pending is not None:
                    raise ValueError("Missing ionic energy before the next position block")
                if not counts or len(types) < len(counts) or not cell:
                    raise ValueError("Check POTCAR labels, ions per type and direct lattice vectors")
                symbols = [symbol for symbol, n in zip(types, counts) for _ in range(n)]
                next(stream, None)
                rows = [next(stream, "").split() for _ in symbols]
                if any(len(row) < 6 for row in rows):
                    if any(not row for row in rows):
                        ctx.warnings.append("Incomplete trailing force block excluded")
                        break
                    raise ValueError("Incomplete force table")
                positions = [[float(v) for v in row[:3]] for row in rows]
                vectors = [[float(v) for v in row[3:6]] for row in rows]
                pending = symbols, positions, vectors, cell
                summary = False
            elif pending and "FREE ENERGIE OF THE ION-ELECTRON SYSTEM" in line:
                summary = True
            elif pending and summary and "TOTEN" in line:
                energy = float(line.split("=")[1].split()[0])
                symbols, positions, vectors, lattice = pending
                links.append(ctx.add_frame(symbols, positions, lattice, forces=vectors, free_energy=energy))
                energies.append(energy)
                if atom_count and len(vectors) != atom_count:
                    raise ValueError("Atom count changed between steps")
                atom_count = len(vectors)
                magnitudes = [math.hypot(*vector) for vector in vectors]
                peaks.append(max(magnitudes))
                # Never drop steps or change the energy/force curves to fit a large heatmap.
                if len(links) <= map_cells:
                    while len(links) * ((atom_count + width - 1) // width) > map_cells:
                        width *= 2
                        forces = [group_peaks(row, 2) for row in forces]
                    forces.append(group_peaks(magnitudes, width) if width > 1 else magnitudes)
                else:
                    forces.clear()
                pending = None
    if pending:
        ctx.warnings.append("Trailing step without an ionic energy excluded")
    if not links:
        raise ValueError("No complete ionic steps found in this OUTCAR")
    ctx.line("Ionic free energy", "Ionic step", "TOTEN (eV)", links, energies, links)
    ctx.line("Largest force", "Ionic step", "max |F| (eV/Å)", links, peaks, links)
    if not forces:
        ctx.warnings.append("Force map omitted because the number of steps exceeds the map grid budget.")
        return
    if width > 1:
        ctx.warnings.append(f"Force map shows the maximum per group of up to {width} consecutive atom indices.")
    title = "Forces by atom" if width == 1 else f"Peak force by atom group (up to {width} atoms)"
    ctx.heatmap(title, "Ionic step", "Atom #", "|F| (eV/Å)" if width == 1 else "max |F| (eV/Å)",
                [i + 0.5 for i in range(len(links) + 1)], [i + 0.5 for i in range(0, atom_count, width)] + [atom_count + 0.5],
                [value for row in zip(*forces) for value in row], links * len(forces[0]))


if __name__ == "__main__":
    export(analyze, Path(input_path), Path(output_path))
