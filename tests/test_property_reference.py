"""Compare the public analysis tools with ASE and NumPy on skew cells."""
from __future__ import annotations

# Configuration
seed = 3812
frames = 8
cutoff = 3.4
bins = 17

from pathlib import Path
from typing import Any
import shutil
import sys
import tempfile
import unittest

try:
    import numpy as np
    from ase import Atoms
    from ase.io import write
except ImportError:
    Atoms = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin"))
from analysis_service import analyze_path


@unittest.skipUnless(Atoms and shutil.which("node"), "Requires ASE and Node.js")
class PropertyReferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        """Independent snapshots with a changing volume and permuted atom rows."""
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "test.extxyz"
        random = np.random.default_rng(seed)
        self.snapshots: list[Atoms] = []
        self.ordered: list[Atoms] = []
        for frame in range(frames):
            cell = np.array([[10., 0., 0.], [4., 9., 0.], [-3., 1.5, 9.1]]) * (1 + frame / 80)
            positions = np.round(random.random((27, 3)) @ cell, 7)
            atoms = Atoms("Cu18O9", positions, pbc=True, cell=cell)
            atoms.set_array("id", np.arange(1, 28))
            atoms.set_array("mapped", np.round(random.normal(size=(27, 3)), 7))
            atoms.info["time_ps"] = frame * 0.2
            self.ordered.append(atoms)
            self.snapshots.append(atoms[random.permutation(27)] if frame else atoms)
        write(self.path, self.snapshots, format="extxyz")

    def query(self, kind: str, selection: list[int] | None = None, frame: int = 1, **settings: Any) -> dict:
        request = {"path": str(self.path), "frame": frame, "analysis": {"kind": kind, **settings}}
        if selection:
            request["selection"] = {"indices": selection}
        return analyze_path(request)

    def test_periodic_geometry_and_vector_norm_follow_ids(self) -> None:
        pairs = self.query("geometry", [1, 2])
        angles = self.query("geometry", [1, 2, 3])
        dihedrals = self.query("geometry", [1, 2, 3, 4])
        distance = [a.get_distance(0, 1, mic=True) for a in self.ordered]
        angle = [a.get_angle(0, 1, 2, mic=True) for a in self.ordered]
        signed = [(a.get_dihedral(0, 1, 2, 3, mic=True) + 180) % 360 - 180 for a in self.ordered]
        np.testing.assert_allclose(pairs["values"], distance, atol=1e-8)
        np.testing.assert_allclose(angles["values"], angle, atol=1e-8)
        np.testing.assert_allclose(dihedrals["values"], signed, atol=1e-8)
        values = self.query("property", [1, 3], field="mapped")
        expected = [np.linalg.norm(a.arrays["mapped"][[0, 2]], axis=1).mean() for a in self.ordered]
        np.testing.assert_allclose(values["values"], expected, atol=1e-8)
        np.testing.assert_allclose(values["axis"], np.arange(frames) * 0.2)

    def test_slab_distance_keeps_nonperiodic_height_across_atom_reordering(self) -> None:
        cell = [[2.56, 0, 0], [1.28, 2.217, 0], [0, 0, 110]]
        slab = Atoms("CuOH", [[0, 0, 0], [2.26, 0.2, 75], [1, 0, 2]], cell=cell, pbc=[True, True, False])
        slab.set_array("id", np.array([100, 201, 302]))
        moved = slab.copy()
        moved.positions[1] = [0.4, 0.2, 76]
        write(self.path, [slab, moved[[2, 0, 1]]], format="extxyz")
        for periodic in (False, True):
            with self.subTest(periodic=periodic):
                result = self.query("geometry", [1, 2], periodic=periodic)
                expected = [atoms.get_distance(0, 1, mic=periodic) for atoms in (slab, moved)]
                np.testing.assert_allclose(result["values"], expected, rtol=0, atol=1e-9)

    def test_shell_normalization_and_neighbor_identity(self) -> None:
        histogram = []
        groups = []
        for atoms in self.ordered:
            distances = atoms.get_all_distances(mic=True)
            counts, edges = np.histogram(distances[:18, 18:], bins=bins, range=(0, cutoff))
            shells = 4 * np.pi * np.diff(edges**3) / 3
            histogram.append(counts * atoms.get_volume() / (18 * 9 * shells))
            groups.append([set(np.nonzero(row < cutoff)[0]) - {i} for i, row in enumerate(distances)])
        rdf = self.query("rdf", a="Cu", b="O", bins=bins, rMax=cutoff)
        self.assertTrue(rdf["bulk"])
        np.testing.assert_allclose(rdf["values"], np.mean(histogram, axis=0), atol=1e-9)
        result = self.query("neighbors", frame=frames, cutoff=cutoff)
        for item in result["items"]:
            atom = self.snapshots[-1].arrays["id"][item["atom"] - 1] - 1
            before, after = groups[0][atom], groups[-1][atom]
            self.assertEqual(item["count"], len(after))
            self.assertEqual(item["gained"], len(after - before))
            self.assertEqual(item["lost"], len(before - after))


if __name__ == "__main__":
    unittest.main()
