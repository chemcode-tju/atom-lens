"""Render two coordination atlases from the Cu sample coordinates."""

import csv
from pathlib import Path

import matplotlib
import numpy as np
from ase import Atoms
from ase.io import read
from matplotlib.colors import to_rgb
from matplotlib.figure import Figure

# Configuration
sample_dir = Path(__file__).resolve().parents[1] / "test-data" / "Cu-sites"
dpi = 300


def palette() -> np.ndarray:
    """Use the same cutoff colors as Atom Lens, with muted bulk atoms."""
    colors = ("#d13d47", "#e25430", "#f47d2d", "#f9ac39", "#f1d46c",
              "#a3d875", "#20aba9", "#278bc4", "#5762b0", "#a5afbb")
    return np.array([to_rgb(color) for color in colors])


def projection(atoms: Atoms, slab: bool) -> np.ndarray:
    """Orthographic sphere rendering with a depth buffer, in the XZ or XY view."""
    positions = atoms.positions.copy()
    if slab:
        positions -= atoms.cell.lengths() / 2
        width, height = 45.0, 30.0
    else:
        positions = positions[:, [0, 2, 1]] * [1, 1, -1]
        positions -= (positions.min(axis=0) + positions.max(axis=0)) / 2
        height = max(np.ptp(positions[:, 1]), np.ptp(positions[:, 0]) / 1.35) + 5
        width = 1.5 * height
    shape = (660, 990)
    image = np.ones((*shape, 3), dtype=np.float32)
    depth = np.full(shape, -np.inf)
    scale = shape[1] / width
    radius = 1.28 * scale
    limit = int(np.ceil(radius))
    y, x = np.mgrid[-limit:limit+1, -limit:limit+1] / radius
    valid = x*x + y*y <= 1
    z = np.sqrt(np.maximum(0, 1 - x*x - y*y))
    intensity = np.clip(-0.35*x - 0.5*y + 0.785*z, 0, 1)
    diffuse = 0.42 + 0.64 * intensity
    shine = 0.18 * np.clip(-0.18*x - 0.26*y + 0.949*z, 0, 1)**18
    tiles = [np.clip(diffuse[:, :, None] * rgb + shine[:, :, None], 0, 1)
             for rgb in palette()]
    for i in np.argsort(positions[:, 2])[::-1]:
        px, py, pz = positions[i] * scale
        if slab and pz < 0:
            break
        cx, cy = round(px + shape[1]/2), round(shape[0]/2 - py)
        left, top = max(0, cx-limit), max(0, cy-limit)
        right, bottom = min(shape[1], cx+limit+1), min(shape[0], cy+limit+1)
        if right <= left or bottom <= top:
            continue
        region = np.s_[top:bottom, left:right]
        local = np.s_[top-cy+limit:bottom-cy+limit, left-cx+limit:right-cx+limit]
        surface = pz + radius * z[local]
        draw = valid[local] & (surface > depth[region])
        if draw.any():
            depth[region][draw] = surface[draw]
            tile = tiles[atoms.arrays["cn_ref"][i] - 3]
            image[region][draw] = tile[local][draw]
    return image


def atlas(group: str, rows: list[dict[str, str]]) -> None:
    """Draw the nine samples with a common CN scale and dimensions."""
    slab = group == "facets"
    figure = Figure(figsize=(11, 10.6), facecolor="white")
    title = "High-index Cu surfaces" if slab else "Cu nanocrystals"
    details = ("XY  /  top view     ·     4.5 × 3.0 nm crop     ·     upper face"
               if slab else "XZ  /  front view     ·     fitted individually     ·     maximum atom-centre span")
    figure.text(.04, .943, title, fontsize=22, weight="bold", color="#15232e")
    figure.text(.04, .911, details, fontsize=10, color="#475d70")
    figure.text(.04, .868, "CN", fontsize=11, weight="bold")
    for i, rgb in enumerate(palette()):
        x = .10 + .068*i
        figure.text(x, .868, "●", fontsize=13, color=rgb)
        figure.text(x+.021, .868, str(i+3), fontsize=10)
    figure.text(.96, .868, "Cu–Cu   3.05 Å", ha="right", fontsize=10, color="#475d70")
    for i, data in enumerate(rows):
        path = sample_dir / data["file"]
        atoms = read(path)
        left = .04 + (i % 3)*.315
        top = .826 - (i // 3)*.274
        name = path.stem.split("-", 2)
        if slab:
            heading = f"Cu({name[1][2:]})"
            cn = atoms.arrays["cn_ref"]
            mask = (cn < 12) & (atoms.positions[:, 2] > atoms.cell[2, 2]/2)
            levels = "  ".join(str(n) for n in np.unique(cn[mask]))
            lowest = int(np.min(cn[mask]))
            density = float(data[f"top_CN_{lowest}_per_nm2"])
            note = f"CN  {levels}    ·    CN {lowest}   {density:.2f} nm⁻²"
        else:
            heading = name[2].rsplit("-", 1)[0] if name[2].endswith("shells") else name[2]
            heading = heading.replace("-", " ").capitalize()
            note = (f"{float(data['diameter_nm']):.3f} nm   ·   {len(atoms):,} atoms"
                    f"   ·   {float(data['CN_lt_12_percent']):.1f}% CN < 12")
        figure.text(left, top, name[0], size=10, color="#486476", weight="bold")
        figure.text(left+.042, top, heading, size=12, color="#17222b", weight="bold")
        figure.text(left, top-.023, note, size=9.4, color="#445769")
        axes = figure.add_axes((left, top-.235, .289, .20))
        axes.imshow(projection(atoms, slab))
        axes.set_axis_off()
    figure.savefig(sample_dir / f"{group}.png", dpi=dpi)
    figure.savefig(sample_dir / f"{group}-preview.png", dpi=110)


def main() -> None:
    matplotlib.use("Agg")
    with (sample_dir / "coordination.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for group in ("particles", "facets"):
        atlas(group, [row for row in rows if row["file"].startswith(f"{group}/")])


if __name__ == "__main__":
    main()
