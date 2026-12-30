"""Fixed-cell NEB. Never combine absolute OSZICAR energies with relative VTST energies."""
from __future__ import annotations

# Configuration
analysis_id = "examples.neb-path"
title = "NEB reaction path"
title_zh = "NEB 反应路径"
description_zh = "选择含 00、01… 的父目录。读取 OSZICAR，缺少能量时使用完整 neb.dat。可选填两个原子序号（从 1 起）查看距离，均为 0 时跳过。"
version = "2.0"
mode = "directory"
remote_files = "neb.dat #/POSCAR #/CONTCAR #/OSZICAR"
description = "Select the parent of 00, 01… Reads OSZICAR or a complete neb.dat. Optional distance plot — enter two atom numbers starting at 1, or leave both at 0."
label_atom_a = "Atom A"
label_zh_atom_a = "原子 A 序号"
label_atom_b = "Atom B"
label_zh_atom_b = "原子 B 序号"
input_path = "."
output_path = "neb.lens.json"

import math
import re
from pathlib import Path
from atomlens_analysis import Analysis, Lattice, export


def geometry(path: Path) -> tuple:
    rows = path.read_text(encoding="utf-8").splitlines()
    scales = rows[1].split()
    if len(scales) != 1 or float(scales[0]) <= 0:
        raise ValueError(f"{path.name} requires one positive scale factor")
    scale = float(scales[0])
    cell = [[scale * float(v) for v in row.split()[:3]] for row in rows[2:5]]
    lattice = Lattice(cell)
    labels, counts = rows[5].split(), rows[6].split()
    if len(labels) != len(counts) or not labels or any(int(n) < 0 for n in counts) or sum(map(int, counts)) > len(rows):
        raise ValueError("Expected a VASP 5/6 element line and atom counts")
    symbols = [label for label, n in zip(labels, counts) for _ in range(int(n))]
    start = 8 if rows[7].strip().lower().startswith("s") else 7
    kind = rows[start].strip().lower()[0]
    if kind not in "dck":
        raise ValueError("Choose Direct or Cartesian coordinates")
    positions = [list(map(float, row.split()[:3])) for row in rows[start+1:start+1+len(symbols)]]
    if not symbols or len(positions) != len(symbols) or any(len(row) != 3 for row in positions):
        raise ValueError("Incomplete coordinates")
    xyz = [lattice.cartesian(p) if kind == "d" else [v*scale for v in p] for p in positions]
    return symbols, lattice, xyz


def final_energy(image: Path) -> float | None:
    path = image / "OSZICAR"
    value = None
    if path.is_file():
        with path.open(errors="replace") as stream:
            for line in stream:
                if match := re.search(r"\bE0=\s*(\S+)", line):
                    value = float(match[1])
    if value is not None and not math.isfinite(value):
        raise ValueError(f"Image {image.name}: invalid E0")
    return value


def profile(ctx: Analysis, images: list[Path], energies: list) -> tuple[list[float], str]:
    missing = [i for i, e in enumerate(energies) if e is None]
    if not missing:
        return [e - energies[0] for e in energies], "OSZICAR"
    table = ctx.path / "neb.dat"
    if not table.is_file():
        raise ValueError(f"Image {images[missing[0]].name}: missing OSZICAR E0. Supply a complete neb.dat.")
    rows = []
    for line in table.read_text().splitlines():
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        if len(fields) < 3 or int(fields[0]) != len(rows) or not math.isfinite(float(fields[2])):
            raise ValueError("Check neb.dat image indices and energy column 3")
        rows.append(float(fields[2]))
    if len(rows) != len(images):
        raise ValueError("neb.dat must contain one energy per image, in order from 0")
    known = [i for i, value in enumerate(energies) if value is not None]
    if known:
        anchor = known[0]
        if any(abs((energies[i]-energies[anchor])-(rows[i]-rows[anchor])) > .005 for i in known):
            raise ValueError("neb.dat and OSZICAR relative energies disagree by over 5 meV. Check for stale results.")
    ctx.warnings.append("All ΔE values from neb.dat column 3. Check that the table matches the final geometries.")
    return [v - rows[0] for v in rows], "neb.dat"


def analyze(ctx: Analysis, atom_a: int = 0, atom_b: int = 0) -> None:
    images = sorted((p for p in ctx.path.iterdir() if re.fullmatch("[0-9]+", p.name) and p.is_dir()), key=lambda p: int(p.name))
    if len(images) < 3 or [int(p.name) for p in images] != list(range(len(images))):
        raise ValueError("Provide consecutive images from 00 through the final state")
    energies = [final_energy(image) for image in images]
    ctx.frame_labels = [f"NEB {image.name}" for image in images]
    relative, source = profile(ctx, images, energies)
    links, distance, largest, initial, pair = [], [], [], [], []
    previous = None
    for i, image in enumerate(images):
        path = image / "CONTCAR"
        if not path.is_file() or not path.stat().st_size:
            path = image / "POSCAR"
            initial.append(image.name)
        try:
            symbols, lattice, xyz = geometry(path)
        except (IndexError, ValueError, OSError) as error:
            raise ValueError(f"Image {image.name}: check {path.name} ({error})") from error
        if previous is None:
            identity, reference = symbols, lattice.cell
            steps = [0.0]
        else:
            if identity != symbols or any(math.dist(a, b) > 1e-6 for a, b in zip(reference, lattice.cell)):
                raise ValueError(f"Image {image.name} has different elements, order or lattice")
            steps = [lattice.separation(now, old) for now, old in zip(xyz, previous)]
        if atom_a or atom_b:
            if atom_a == atom_b or min(atom_a, atom_b) < 1 or max(atom_a, atom_b) > len(symbols):
                raise ValueError(f"Choose two distinct atom numbers from 1 to {len(symbols)}")
            pair.append(lattice.separation(xyz[atom_a-1], xyz[atom_b-1]))
        distance.append((distance[-1] if distance else 0.0) + math.hypot(*steps))
        largest.append(max(steps))
        scalars = {"energy": energies[i]} if source == "OSZICAR" else {}
        links.append(ctx.add_frame(symbols, xyz, lattice.cell, image=i, delta_energy=relative[i], **scalars))
        previous = xyz
    if initial:
        ctx.warnings.append(f"Using POSCAR for {', '.join(initial)}. Verify geometry against energies.")
    peak = max(relative)
    ctx.line(f"NEB · {images[relative.index(peak)].name} · sampled peak +{peak:.3f} eV · {source}",
             "Path length (Å)", "ΔE (eV)", distance, relative, links)
    if pair:
        label = f"{identity[atom_a-1]} #{atom_a} – {identity[atom_b-1]} #{atom_b}"
        ctx.line(f"Distance · {label}", "Path length (Å)", "Distance (Å)", distance, pair, links)
        ctx.scatter(f"Energy vs. distance · {label}", "Distance (Å)", "ΔE (eV)", pair, relative, links)
    ctx.line("Largest atomic step", "Image", "Step (Å)", range(len(images)), largest, links)


if __name__ == "__main__":
    export(analyze, Path(input_path), Path(output_path))
