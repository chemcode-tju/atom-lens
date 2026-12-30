"""Small synthetic fixtures for the script gallery. No electronic-structure calculation."""
from __future__ import annotations
from pathlib import Path

# Configuration
target = Path(__file__).parent

import math


def slab() -> list[tuple]:
    return [("Cu", 1.25 + 2.5 * x, 1.25 + 2.5 * y, 3) for y in range(4) for x in range(4)]


def neb() -> None:
    """A path across the periodic boundary, with deliberately uneven image spacing."""
    for i, (x, height, energy) in enumerate([(8.75, 4.6, -42), (9.05, 4.72, -41.87), (9.74, 4.95, -41.56),
                                              (0.36, 4.91, -41.65), (1.25, 4.6, -42)]):
        folder = target / "neb" / f"{i:02d}"
        folder.mkdir(parents=True, exist_ok=True)
        lines = ["Cu16 H synthetic path", "1", "10 0 0", "0 10 0", "0 0 18", "Cu H", "16 1", "Selective dynamics"]
        direct = i % 2 == 0
        lines.append("Direct" if direct else "Cartesian")
        for _, a, b, c in slab() + [("H", x, 3.75, height)]:
            xyz = (a / 10, b / 10, c / 18) if direct else (a, b, c)
            lines.append(" ".join(f"{v:.10f}" for v in xyz) + " T T T")
        (folder / "CONTCAR").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (folder / "OSZICAR").write_text(f" 1 F= -40 E0= -40.123 d E = 0\n 2 F= {energy-0.001:.4f} E0= {energy:.5f} d E = 0\n")


def relaxation() -> None:
    """Only the sections used by the demo, with SCF iterations and an unfinished step."""
    lines = [" synthetic OUTCAR excerpts", " POTCAR: PAW_PBE Cu_pv demo", " POTCAR: PAW_PBE H demo",
             " ions per type = 16 1"]
    for i in range(9):
        lines.extend([" free energy TOTEN = -39.2 eV", " direct lattice vectors reciprocal lattice vectors",
                      " 10 0 0", " 0 10 0", " 0 0 18", " POSITION   TOTAL-FORCE (eV/Angst)", " -----------"])
        for j, (_, x, y, z) in enumerate(slab() + [("H", 2.5, 2.5, 4.25 + 1.2 * 0.58**i)]):
            force = (0.8 if j == 16 else 0.06 * math.sin(j)) * 0.55**i
            lines.append(f" {x:.5f} {y:.5f} {z:.5f} 0 0 {force:.8f}")
        if i < 8:
            lines.extend([" ----", " FREE ENERGIE OF THE ION-ELECTRON SYSTEM (eV)",
                          f" free  energy   TOTEN = {-42 + 0.6 * 0.4**i:.8f} eV"])
    (target / "OUTCAR").write_text("\n".join(lines) + "\n")


def transfer() -> None:
    """Couple an O–H–O shuttle to a moving surface atom; simulations need their own chemistry."""
    lines = []
    for i in range(121):
        phase = 2 * math.pi * i / 120
        gap = 2.52 + .13 * math.cos(2 * phase)
        z = 3 + 2.45 * math.sin(phase / 2) ** 4
        lines.extend(["19", 'Lattice="10 0 0 0 10 0 0 0 18" pbc="T T F" '
                      f'Properties=species:S:1:pos:R:3:id:I:1 time_fs={i*2} synthetic=T'])
        copper = slab()
        copper[5] = ("Cu", 3.75, 3.75, z)
        atoms = copper + [("O", 5-gap/2, 5, 7.5), ("H", 5+0.32*math.sin(phase), 5, 7.5), ("O", 5+gap/2, 5, 7.5)]
        for index, (element, x, y, height) in enumerate(atoms, 1):
            lines.append(f"{element} {x:.6f} {y:.6f} {height:.6f} {index}")
    (target / "interface.extxyz").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    neb()
    relaxation()
    transfer()
