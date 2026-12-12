"""Build unrelaxed Cu geometries for checking coordination colors and RMSD."""

from pathlib import Path
import json

import numpy as np
from ase import Atoms
from ase.build import fcc100, fcc110, fcc111
from ase.io import write
from ase.neighborlist import neighbor_list

# Configuration
output_dir = Path(__file__).resolve().parents[1] / "test-data" / "Cu-surfaces"
lattice_constant = 3.615
cutoff = 3.05
seed = 458


def slab(face: str, nx: int, ny: int, layers: int) -> Atoms:
    builder = {"111": fcc111, "100": fcc100, "110": fcc110}[face]
    atoms = builder("Cu", (nx, ny, layers), a=lattice_constant, vacuum=12.0, orthogonal=True)
    atoms.info.clear()
    atoms.pbc = [True, True, False]
    return atoms


def rough_terrace(nx: int, ny: int, count: int) -> Atoms:
    """Occupy successive lattice planes using a corrugated periodic height field."""
    template = slab("111", nx, ny, 7)
    x, y, _ = template.get_scaled_positions().T * (2 * np.pi)
    z = 5 + 0.88 * np.cos(count * x + 0.48 * np.cos(3*y))
    z += 0.68 * np.sin(2*count*y + x) + 0.36 * np.cos(2*count*x - count*y)
    heights = np.clip(np.rint(z), 3, 7)
    return template[8-template.get_tags() <= heights]


def island_series() -> list[Atoms]:
    """Keep identities and atom count constant in a sequence of idealized configurations."""
    template = slab("111", 22, 24, 6)
    layer = template.get_tags()
    base = template[layer > 1]
    extra = template[layer == 1].positions
    surface = np.flatnonzero(base.get_tags() == 2)
    center = np.diag(template.cell)[:2] * 0.5
    shift = np.array([12.0, 0.0])
    donors = surface[np.argsort(np.linalg.norm(base.positions[surface, :2]-center+shift, axis=1))]
    sites = np.argsort(np.linalg.norm(extra[:, :2]-center-shift, axis=1))
    frames = []
    for moved in range(0, 61, 5):
        atoms = base.copy()
        atoms.positions[donors[:moved]] = extra[sites[:moved]]
        atoms.info["relocated_atoms"] = moved
        frames.append(atoms)
    return frames


def catalog() -> dict[str, list[Atoms]]:
    flat = slab("111", 28, 26, 5)
    top = flat.get_tags() == 1
    x, y = flat.get_scaled_positions()[:, :2].T
    at_center = (x - 0.5)**2 + (y - 0.5)**2
    vacancy = flat.copy()
    del vacancy[np.argmin(np.where(top, at_center, np.inf))]
    capped = slab("111", 28, 26, 6)
    cap = capped.get_tags() == 1
    cx, cy = capped.get_scaled_positions()[:, :2].T
    center_atom = np.argmin(np.where(cap, (cx - 0.5)**2 + (cy - 0.5)**2, np.inf))
    adatom = capped[~cap | (np.arange(len(capped)) == center_atom)]
    island = capped[~cap | ((cx - 0.5)**2 + (cy - 0.5)**2 < 0.033)]
    terrace = flat[~top | (x < 0.42 + 0.09 * np.cos(2*np.pi*y))]
    pits = flat[~top | (((x - 0.32)**2 + (y - 0.36)**2 > 0.015) &
                        ((x - 0.72)**2 + (y - 0.66)**2 > 0.035))]
    stepped = slab("110", 24, 18, 8)
    rows = np.rint(stepped.get_scaled_positions()[:, 1]*18).astype(int)
    missing = stepped[(stepped.get_tags() != 1) | (rows % 2 == 0)]
    disordered = rough_terrace(34, 32, 2)
    rng = np.random.default_rng(seed)
    mobile = disordered.get_tags() <= 4
    disordered.positions[mobile] += rng.normal(0, 0.08, (int(mobile.sum()), 3))
    return {
        "01-Cu111-flat": [flat], "02-Cu100-flat": [slab("100", 22, 22, 6)],
        "03-Cu110-flat": [stepped], "04-Cu111-vacancy": [vacancy],
        "05-Cu111-adatom": [adatom], "06-Cu111-steps": [terrace],
        "07-Cu111-pits": [pits], "08-Cu111-island": [island],
        "09-Cu110-missing-rows": [missing], "10-Cu111-rough": [disordered],
        "11-Cu111-pit-island-series": island_series(),
        "12-Cu111-large": [rough_terrace(128, 112, 5)],
    }


def main() -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, frames in catalog().items():
        path = output_dir / f"{name}.extxyz"
        for atoms in frames:
            atoms.set_array("id", np.arange(1, len(atoms)+1))
        write(path, frames, format="extxyz", columns=["symbols", "positions", "id"])
        summaries = []
        for frame in frames:
            indices = neighbor_list("i", frame, cutoff)
            counts = np.bincount(indices, minlength=len(frame))
            hist = {int(c): int((counts == c).sum()) for c in np.unique(counts)}
            summaries.append(dict(atoms=len(frame), coordination=hist))
        report[path.name] = summaries
        print(f"{name}  {len(frames)} × {len(frames[0])}  {summaries[0]['coordination']}")
    (output_dir / "ase-counts.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    (output_dir / "README.md").write_text(
        f"# Cu 表面模型\n\n用 ASE 生成，晶格常数 {lattice_constant} Å，x、y 周期，z 留真空。"
        f"按 {cutoff} Å 截断统计 Cu–Cu 邻居，逐帧参考值见 [ase-counts.json](ase-counts.json)。\n\n"
        "先打开 01，在配位面板选择上表面，并切换到 XY 俯视。对照 04 的空位、05 的吸附原子、"
        "06 的台阶、07 的坑、08 的岛和 09 的缺行。10 引入少量随机位移，12 是大尺度压力测试。\n\n"
        "11 含 13 个原子编号固定的构型，每次将 5 个铜原子从平台移到岛上，可测试 RMSD 和选区跟随。"
        "所有模型均为未弛豫的几何示例，构型次序没有物理时间意义，不能用作反应或稳定性的证据。\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
