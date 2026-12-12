"""Generate a synthetic Cu(100) travelling wave for the property viewer.

All scalar and vector fields are illustrative functions, not DFT or MD results.
"""

from pathlib import Path

import numpy as np
from ase import Atoms
from ase.build import fcc100

# Configuration
output_file = Path(__file__).with_name("property-wave.extxyz")
frame_count = 41


def snapshot(base: Atoms, index: int) -> str:
    """Give each site a persistent ID, two toy vector fields and a local scalar."""
    slab = base.copy()
    x, y, z = base.positions.T
    phase = 2 * np.pi * index / (frame_count - 1)
    angle = 2 * np.pi * x / base.cell[0, 0] - phase
    upper = z > z.mean()
    weight = np.where(upper, 1.0, 0.22)
    ripple = np.sin(angle) * np.cos(2 * np.pi * y / base.cell[1, 1])
    slab.positions[:, 2] += weight * ripple * 0.7
    slab.positions[:, 0] += weight * np.cos(angle) * 0.25
    force = np.column_stack((-0.5 * np.cos(angle), 0.25 * np.sin(angle), -ripple)) * weight[:, None]
    velocity = np.column_stack((0.25 * np.sin(angle), np.zeros(len(slab)), -np.cos(angle))) * weight[:, None]
    charge = weight * np.sin(angle) * 0.45
    energy = -3.5 + weight * (0.3 * ripple**2 + 0.05 * np.sin(phase))
    order = (1 + np.cos(angle - y * 0.25)) / 2
    lattice = " ".join(f"{v:.8f}" for v in slab.cell.array.ravel())
    header = (
        f'Lattice="{lattice}" pbc="T T F" '
        "Properties=species:S:1:pos:R:3:forces:R:3:charge:R:1:energy:R:1:"
        "id:I:1:velocity:R:3:local_order:R:1:layer:S:1:surface:L:1 "
        f'time={index * 0.1:.1f} time_unit=ps energy={energy.sum():.7f} energy_unit=eV '
        'forces_unit="eV/Å" charge_unit=e synthetic=T'
    )
    rows = [str(len(slab)), header]
    for atom in slab:
        i = atom.index
        values = [*atom.position, *force[i], charge[i], energy[i]]
        initial = " ".join(f"{v:.6f}" for v in values)
        vector = " ".join(f"{v:.6f}" for v in velocity[i])
        label = "upper T" if upper[i] else "lower F"
        rows.append(f"{atom.symbol} {initial} {i + 1} {vector} {order[i]:.5f} {label}")
    return "\n".join(rows) + "\n"


def main() -> None:
    slab = fcc100("Cu", size=(6, 5, 2), a=3.615, vacuum=5.0)
    with output_file.open("w", encoding="utf-8") as dest:
        for index in range(frame_count):
            dest.write(snapshot(slab, index))


if __name__ == "__main__":
    main()
