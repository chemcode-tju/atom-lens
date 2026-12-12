"""Generate reproducible Cu nanocrystals and stepped fcc facets for Atom Lens."""

import csv
from pathlib import Path
from typing import Iterator

import numpy as np
from ase import Atoms
from ase.build import bulk, cut
from ase.cluster import Decahedron, FaceCenteredCubic, Icosahedron, Octahedron
from ase.io import write
from ase.neighborlist import neighbor_list
from scipy.spatial import ConvexHull
from scipy.spatial.distance import pdist

# Configuration
output_dir = Path(__file__).resolve().parents[1] / "test-data" / "Cu-sites"
lattice_constant = 3.615
cutoff = 3.05
slab_width = 100.0
slab_height = 75.0
slab_thickness = 16.0
vacuum = 12.0


def nanoparticles() -> Iterator[tuple[str, Atoms]]:
    """Compare like-for-like size changes first, then facet and twin geometries."""
    for shells in (4, 8, 14):
        yield f"cuboctahedron-{shells}shells", Octahedron(
            "Cu", 2 * shells + 1, shells, lattice_constant
        )
    yield "cube", FaceCenteredCubic("Cu", [(1, 0, 0)], [6], latticeconstant=lattice_constant)
    yield "octahedron", Octahedron("Cu", 13, 0, lattice_constant)
    yield "truncated-octahedron", Octahedron("Cu", 16, 5, lattice_constant)
    yield "icosahedron", Icosahedron("Cu", 9, lattice_constant)
    yield "Marks-decahedron", Decahedron("Cu", 7, 4, 2, lattice_constant)
    crystal = bulk("Cu", "fcc", a=lattice_constant, cubic=True).repeat((13, 13, 13))
    distances = np.linalg.norm(crystal.positions - crystal.cell.lengths() / 2, axis=1)
    yield "sphere", crystal[distances <= 20.0]


def orient_particle(source: Atoms, name: str) -> Atoms:
    """Expose multiple facets in the default XZ view. Do not strain the cluster."""
    atoms = Atoms(numbers=source.numbers, positions=source.positions)
    atoms.rotate(31, "z", center="COP")
    atoms.rotate(57 if name == "Marks-decahedron" else 23, "x", center="COP")
    atoms.center(vacuum=5)
    return atoms


def translation(direction: np.ndarray) -> np.ndarray:
    """Smallest fcc lattice translation along an integer direction, in units of a."""
    primitive = direction // np.gcd.reduce(np.abs(direction))
    return primitive / 2 if primitive.sum() % 2 == 0 else primitive.astype(float)


def facet(hkl: str, along: tuple[int, int, int]) -> Atoms:
    """Cut the conventional fcc cell with orthogonal lattice translations in-plane."""
    normal = np.array([int(i) for i in hkl])
    if np.dot(normal, along):
        raise ValueError(f"Invalid in-plane direction for {hkl}")
    axis_x = translation(np.cross(along, normal))
    axis_y = translation(np.array(along))
    # All-odd Miller indices have one occupied plane per cubic d_hkl.
    spacing = lattice_constant / np.linalg.norm(normal)
    if not np.all(normal % 2):
        spacing /= 2
    planes = int(np.ceil(slab_thickness / spacing)) + 1
    axis_z = normal / np.linalg.norm(normal) * (planes * spacing / lattice_constant)
    copper = bulk("Cu", "fcc", a=lattice_constant, cubic=True)
    slab = cut(copper, a=axis_x, b=axis_y, c=axis_z, tolerance=1e-6)
    lengths = slab.cell.lengths()
    if not np.allclose(slab.cell.angles(), 90) or slab.cell.volume <= 0:
        raise ValueError(f"Nonorthogonal basis for {hkl}")
    slab.set_cell(lengths, scale_atoms=True)
    slab.wrap()
    levels, counts = np.unique(np.round(slab.positions[:, 2], 6), return_counts=True)
    if len(levels) != planes or np.ptp(counts) or not np.allclose(np.diff(levels), spacing, atol=2e-6):
        raise ValueError(f"Inconsistent fcc planes for {hkl}")
    slab.pbc = (True, True, False)
    slab.center(axis=2, vacuum=vacuum)
    slab.info["miller_hkl"] = f"({hkl})"
    repeats = np.rint([slab_width / lengths[0], slab_height / lengths[1]]).astype(int)
    return slab.repeat((max(1, repeats[0]), max(1, repeats[1]), 1))


def facets() -> Iterator[tuple[str, Atoms]]:
    for hkl in ("211", "311", "511", "711"):
        yield hkl, facet(hkl, (0, 1, -1))
    for hkl in ("331", "553"):
        yield hkl, facet(hkl, (1, -1, 0))
    for hkl in ("321", "532"):
        yield hkl, facet(hkl, (1, -1, -1))
    yield "421", facet("421", (0, 1, -2))


def save_model(path: Path, atoms: Atoms) -> dict[str, int | str | float]:
    """Export raw coordinates plus reference counts at the chosen cutoff."""
    indices, distances = neighbor_list("id", atoms, cutoff)
    cn = np.bincount(indices, minlength=len(atoms))
    if distances.min() < 2.25 or cn.min() < 3 or cn.max() != 12:
        raise ValueError(f"Unexpected geometry in {path.name}")
    slab = bool(atoms.pbc[0])
    z = atoms.positions[:, 2]
    upper = z > (z.max() + z.min()) / 2
    if slab:
        if not np.allclose(distances, lattice_constant / np.sqrt(2)):
            raise ValueError(f"Distorted neighbors in {path.name}")
        if not np.array_equal(np.bincount(cn[upper & (cn < 12)]),
                              np.bincount(cn[~upper & (cn < 12)])):
            raise ValueError(f"Different exposed faces in {path.name}")
    atoms.set_array("id", np.arange(1, len(atoms) + 1))
    atoms.set_array("cn_ref", cn)
    atoms.info["cutoff_A"] = cutoff
    write(path, atoms, format="extxyz", columns=["symbols", "positions", "id", "cn_ref"])
    row = {"file": path.relative_to(output_dir).as_posix(), "atoms": len(atoms)}
    if slab:
        x, y, _ = atoms.cell.lengths()
        row.update(x_nm=round(x / 10, 3), y_nm=round(y / 10, 3),
                   thickness_nm=round(np.ptp(z) / 10, 3), diameter_nm="")
    else:
        hull = ConvexHull(atoms.positions)
        diameter = pdist(atoms.positions[hull.vertices]).max()
        row.update(x_nm="", y_nm="", thickness_nm="", diameter_nm=round(diameter / 10, 3))
    row.update({f"CN_{i}": int((cn == i).sum()) for i in range(3, 13)})
    row["CN_lt_12_percent"] = round(100 * (cn < 12).mean(), 2)
    row["top_CN_lt_12"] = int((upper & (cn < 12)).sum()) if slab else ""
    if slab:
        area = atoms.cell.area(2) / 100
        row["area_nm2"] = round(area, 5)
        for level in range(3, 12):
            count = int((upper & (cn == level)).sum())
            row[f"top_CN_{level}"] = count
            row[f"top_CN_{level}_per_nm2"] = round(count / area, 4)
    print(f"{path.name}   {len(atoms)} atoms   CN {cn.min()}–12   {row['CN_lt_12_percent']}%")
    return row


def main() -> None:
    particles = output_dir / "particles"
    surfaces = output_dir / "facets"
    for folder in (particles, surfaces):
        folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, (name, source) in enumerate(nanoparticles(), 1):
        path = particles / f"N{i:02d}-Cu-{name}.extxyz"
        rows.append(save_model(path, orient_particle(source, name)))
    for i, (hkl, slab) in enumerate(facets(), 1):
        rows.append(save_model(surfaces / f"S{i:02d}-Cu{hkl}.extxyz", slab))
    with (output_dir / "coordination.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[-1]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
