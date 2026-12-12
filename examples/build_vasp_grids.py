"""Analytic VASP-format test fields. No DFT data or chemical inference."""

from pathlib import Path

import numpy as np
from ase import Atoms
from ase.build import fcc111
from numpy.typing import NDArray
from pymatgen.io.ase import AseAtomsAdaptor
from pymatgen.io.vasp.inputs import Poscar
from pymatgen.io.vasp.outputs import Chgcar, Locpot

# Configuration
output_dir = Path(__file__).resolve().parents[1] / "test-data" / "VASP-grids" / "analytic"
lattice_constant = 3.615
grid_spacing = 0.19


def geometry() -> Atoms:
    """Small periodic cell with a marker one layer above the Cu surface."""
    slab = fcc111("Cu", size=(4, 4, 3), a=lattice_constant, orthogonal=True, vacuum=4.0)
    xy = np.diag(slab.cell)[:2] / 2
    height = slab.positions[:, 2].max()
    slab += Atoms("O", positions=[[*xy, height + 1.9]])
    slab.pbc = True
    return slab


def field(atoms: Atoms) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Pair normalized Gaussians of opposite sign, with zero integrated difference."""
    lengths = atoms.cell.lengths()
    shape = np.ceil(lengths / grid_spacing).astype(int)
    axes = [np.arange(n) * length / n for n, length in zip(shape, lengths)]
    x, y, z = np.meshgrid(*axes, indexing="ij")
    dx, dy, dz = (value - origin for value, origin in zip((x, y, z), atoms.positions[-1]))
    inner = np.exp(-((dx / 0.68)**2 + (dy / 0.68)**2 + ((dz + 0.88) / 0.45)**2))
    outer = np.exp(-(((np.hypot(dx, dy) - 1.28) / 0.45)**2 + ((dz - 0.1) / 0.52)**2))
    charge = 0.18 * (inner / inner.mean() - outer / outer.mean())
    potential = np.sin(2 * np.pi * z / lengths[2]) + 0.15 * np.cos(2 * np.pi * x / lengths[0])
    return charge, potential


def main() -> None:
    atoms = geometry()
    density, potential = field(atoms)
    model = Poscar(AseAtomsAdaptor.get_structure(atoms), comment="Analytic field for display tests only")
    output_dir.mkdir(exist_ok=True, parents=True)
    Chgcar(model, {"total": density}).write_file(output_dir / "CHGDIFF.demo")
    Locpot(model, {"total": potential}).write_file(output_dir / "LOCPOT.demo")
    print(f"Grid {density.shape}, integrated difference {density.mean():.3e}")


if __name__ == "__main__":
    main()
