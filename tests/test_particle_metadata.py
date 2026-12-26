"""Source metadata must survive topology extraction and static conversion."""
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin"))
from gmx_topology import parse_tpr_dump

has_ase = find_spec("ase") is not None and find_spec("numpy") is not None
if has_ase:
    from ase_convert import data_frame, frame_text, legacy_atom_style


class ParticleMetadataTests(unittest.TestCase):
    def test_worker_reports_missing_optional_packages_to_the_host(self) -> None:
        worker = Path(__file__).resolve().parents[1] / "plugin/ase_convert.py"
        result = subprocess.run([sys.executable, "-I", "-S", str(worker)], input=b"{}",
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 42)
        self.assertEqual(result.stdout, b"")

    def test_tpr_preserves_numeric_types_names_and_residues(self) -> None:
        text = '''pbc = xyz
atom[0]={type= 0, typeB= 0, ptype= Atom, m= 12.011, q=-.2, mB=12.011, qB=-.2, resind=0, atomnumber=6}
atom[1]={type= 1, typeB= 1, ptype= Atom, m= 13.0, q=.2, mB=13.0, qB=.2, resind=0, atomnumber=6}
atom[0]={name="C1"}
atom[1]={name="C2"}
type[0]={name="CA",nameB="CA"}
type[1]={name="CT",nameB="CT"}
residue[0]={name="MOL", nr=7, ic=' '}
'''
        atoms = parse_tpr_dump(text)["atoms"]
        self.assertEqual([atom["type"] for atom in atoms], ["0", "1"])
        self.assertEqual([atom["typeName"] for atom in atoms], ["CA", "CT"])
        self.assertEqual(atoms[1]["mass"], 13.0)
        self.assertEqual(atoms[1]["charge"], 0.2)
        self.assertEqual(atoms[1]["name"], "C2")
        self.assertEqual(atoms[1]["residue"], "MOL")
        self.assertEqual(atoms[1]["resid"], 7)


@unittest.skipUnless(has_ase, "The optional conversion worker needs ASE and NumPy")
class ASEParticleMetadataTests(unittest.TestCase):
    def test_lammps_data_retains_types_and_original_box_origin(self) -> None:
        text = '''LAMMPS data

2 atoms
2 atom types

-3 7 xlo xhi
4 14 ylo yhi
5 15 zlo zhi

Masses

1 12.011
2 13.0

Atoms # atomic

1 1 -2 5 6
2 2 0 7 8
'''
        atoms = data_frame(text, ["C", "C"], "real", "atomic")
        self.assertEqual(atoms.info["cell_origin"], [-3, 4, 5])
        for value in atoms.positions[0]:
            self.assertAlmostEqual(value, 1)
        output = frame_text(atoms)
        self.assertIn("atom_type:S:1", output)
        self.assertTrue(output.splitlines()[2].endswith('"1"'))
        self.assertTrue(output.splitlines()[3].endswith('"2"'))
        for header in ("Atoms", "Atoms # atomic"):
            inferred = data_frame(text.replace("Atoms # atomic", header), ["C", "C"], "real", "auto")
            self.assertEqual(frame_text(inferred), output)

    def test_legacy_lammps_columns_must_identify_a_unique_style(self) -> None:
        self.assertEqual(legacy_atom_style("Atoms # charge\n\n1 1 -1 2 3 4\n"), "charge")
        self.assertEqual(legacy_atom_style("Atoms\n\n1 2 1 -1 2 3 4 # ion\n"), "full")
        with self.assertRaisesRegex(ValueError, "Atoms # charge"):
            legacy_atom_style("Atoms\n\n1 1 2 3 4 5\n")

    def test_data_charge_survives_conversion(self) -> None:
        from ase import Atoms
        atoms = Atoms("OH", positions=[[0, 0, 0], [1, 0, 0]])
        atoms.set_initial_charges([-0.5, 0.5])
        output = frame_text(atoms)
        self.assertIn("charge:R:1", output)
        self.assertEqual([float(line.split()[-1]) for line in output.splitlines()[2:]], [-0.5, 0.5])


if __name__ == "__main__":
    unittest.main()
