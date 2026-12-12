"""Generate a schematic two-CO path on a Cu square lattice, not an MD calculation."""
from __future__ import annotations

# Configuration
output_file = "path-sites.extxyz"
frame_count = 61
spacing = 2.55
frame_interval_fs = 10

from math import cos, pi, sin
from pathlib import Path

from ase import Atoms


def structure(fraction: float) -> Atoms:
    """Place C #37 across a cell edge and bring C #39 closer to it."""
    slab = Atoms(
        "Cu36",
        positions=[(x * spacing, y * spacing, 4.0) for y in range(6) for x in range(6)],
        cell=[6 * spacing, 6 * spacing, 18.0],
        pbc=(True, True, False),
    )
    progress = (1 - cos(pi * fraction)) / 2
    phase = 2 * pi * fraction
    left = ((5 + 2.215 * progress) * spacing, 2 * spacing + 0.62 * sin(phase), 5.9 + 0.1 * sin(3 * phase))
    right = ((2 - 0.215 * progress) * spacing, (3 - progress) * spacing, 5.9 + 0.1 * sin(2 * phase))
    for (x, y, z), direction in ((left, -1), (right, 1)):
        tilt = direction * (0.1 + 0.32 * progress)
        slab += Atoms("CO", positions=[(x, y, z), (x + tilt, y, z + (1.15**2 - tilt**2)**0.5)])
    potassium = ((4 + 2.6 * fraction) * spacing, 3.6 * spacing + 1.4 * cos(phase), 10.2 + sin(phase))
    slab += Atoms("K", positions=[potassium])
    slab.wrap()
    return slab


def frame_text(index: int) -> str:
    atoms = structure(index / (frame_count - 1))
    cell = " ".join(f"{n:g}" for n in atoms.cell.array.ravel())
    header = (
        f'Lattice="{cell}" pbc="T T F" Properties=species:S:1:pos:R:3:id:I:1 '
        f'time_fs={index * frame_interval_fs} synthetic=T'
    )
    rows = [str(len(atoms)), header]
    for atom in atoms:
        position = " ".join(f"{v:.5f}" for v in atom.position)
        rows.append(f"{atom.symbol} {position} {atom.index + 1}")
    return "\n".join(rows) + "\n"


def main() -> None:
    destination = Path(__file__).with_name(output_file)
    destination.write_text("".join(frame_text(index) for index in range(frame_count)), encoding="utf-8")


if __name__ == "__main__":
    main()
