"""Verify zero-dependency LAMMPS data and crystal CIF converters."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "plugin"))
import md_import
import static_convert


class StaticConvertTests(unittest.TestCase):
    def test_lammps_data_triclinic_origin_image_flags_and_sorting(self) -> None:
        text = """Triclinic test

2 atoms
2 atom types

1.0 11.0 xlo xhi
2.0 12.0 ylo yhi
3.0 13.0 zlo zhi
1.5 0.5 2.0 xy xz yz

Masses

1 15.999
2 1.008

Atoms # full

2 1 2 0.4 3.0 4.0 5.0 1 0 0 # H atom
1 1 1 -0.8 2.0 3.0 4.0 0 1 0 # O atom
"""
        with patch.object(md_import, "ase_python_candidates", return_value=[]):
            result = md_import.convert_static({
                "format": "lammps-data",
                "text": text,
                "elements": ["O", "H"],
                "units": "real",
                "atomStyle": "auto",
            })["text"]
        lines = result.splitlines()
        self.assertEqual(lines[0], "2")
        self.assertIn('Lattice="10 0 0 1.5 10 0 0.5 2 10"', lines[1])
        self.assertIn('cell_origin="1 2 3"', lines[1])
        self.assertIn("charge:R:1", lines[1])
        o_row = lines[2].split()
        h_row = lines[3].split()
        self.assertEqual(o_row[0], "O")
        self.assertEqual(o_row[5:7], ["1", '"1"'])
        self.assertAlmostEqual(float(o_row[1]), 2.5)
        self.assertAlmostEqual(float(o_row[2]), 11.0)
        self.assertAlmostEqual(float(o_row[3]), 1.0)
        self.assertAlmostEqual(float(o_row[7]), -0.8)
        self.assertEqual(h_row[0], "H")
        self.assertEqual(h_row[5:7], ["2", '"2"'])
        self.assertAlmostEqual(float(h_row[1]), 12.0)
        self.assertAlmostEqual(float(h_row[2]), 2.0)
        self.assertAlmostEqual(float(h_row[3]), 2.0)
        self.assertAlmostEqual(float(h_row[7]), 0.4)

    def test_lammps_data_type_labels_styles_and_bundled_example(self) -> None:
        labeled = """Type labels example

2 atoms
2 atom types

0 10 xlo xhi
0 10 ylo yhi
0 10 zlo zhi

Atom Type Labels

1 OW
2 HW

Masses

OW 15.999
HW 1.008

Atoms # charge

2 HW 0.42 1.0 0.0 0.0
1 OW -0.84 0.0 0.0 0.0
"""
        output = static_convert.convert_lammps_data(labeled, ["O", "H"], "real", "auto")
        lines = output.splitlines()
        self.assertEqual(lines[2].split()[0], "O")
        self.assertEqual(lines[3].split()[0], "H")

        sample = (root / "examples/lammps/system.data").read_text(encoding="utf-8")
        with patch.object(md_import, "ase_python_candidates", return_value=[]):
            converted = md_import.convert_static({
                "format": "lammps-data",
                "text": sample,
                "elements": ["O", "H"],
                "units": "metal",
                "atomStyle": "auto",
            })["text"]
        self.assertEqual(converted.splitlines()[0], "3")

        with self.assertRaisesRegex(ValueError, "Atoms # charge"):
            static_convert.convert_lammps_data(
                "Ambiguous\n1 atoms\n1 atom types\n0 10 xlo xhi\n0 10 ylo yhi\n0 10 zlo zhi\nAtoms\n1 1 0 1 2 3\n",
                ["Cu"],
                "metal",
                "auto",
            )
        with self.assertRaises(static_convert.UnsupportedStaticFormat):
            static_convert.convert_lammps_data(
                "Hybrid\n1 atoms\n1 atom types\n0 10 xlo xhi\n0 10 ylo yhi\n0 10 zlo zhi\nAtoms # hybrid\n1 1 0 0 0\n",
                ["Cu"],
                "metal",
                "hybrid",
            )

    def test_cif_symops_hexagonal_triclinic_elements_and_fallback(self) -> None:
        zno = """data_ZnO
_cell_length_a 3.2494(2)
_cell_length_b 3.2494
_cell_length_c 5.2054
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 120
_space_group_IT_number 186
loop_
_space_group_symop_id
_space_group_symop_operation_xyz
 1 "x, y, z"
 2 "-y, x-y, z"
 3 "-x+y, -x, z"
 4 "-x, -y, z+1/2"
 5 "y, -x+y, z+1/2"
 6 "x-y, x, z+1/2"
 7 "-y, -x, z"
 8 "-x+y, y, z"
 9 "x, x-y, z"
 10 "y, x, z+1/2"
 11 "x-y, -y, z+1/2"
 12 "-x, -x+y, z+1/2"
loop_
_atom_site_label
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
_atom_site_occupancy
Zn1 Zn2+ 0.333333 0.666667 0.000000 1.0
O1 O2- 0.333333 0.666667 0.382600 1.0
Vac1 Fe 0.0 0.0 0.0 0.0
"""
        with patch.object(md_import, "ase_python_candidates", return_value=[]):
            output = md_import.convert_static({"format": "cif", "text": zno})["text"]
        lines = output.splitlines()
        self.assertEqual(lines[0], "4")
        species = sorted(line.split()[0] for line in lines[2:])
        self.assertEqual(species, ["O", "O", "Zn", "Zn"])

        # P1 CIF without symops, deuterium and Dysprosium disambiguation.
        p1 = """data_p1
_cell_length_a 5.0
_cell_length_b 5.0
_cell_length_c 5.0
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_space_group_name_H-M_alt 'P 1'
loop_
_atom_site_label
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Dy1 DY3+ 0.0 0.0 0.0
D1 D+ 0.5 0.5 0.5
"""
        p1_lines = static_convert.convert_cif(p1).splitlines()
        self.assertEqual(p1_lines[0], "2")
        self.assertEqual(p1_lines[2].split()[0], "Dy")
        self.assertEqual(p1_lines[3].split()[0], "H")
        self.assertAlmostEqual(float(p1_lines[3].split()[4]), 2.014101778, places=5)

        # Non-P1 CIF without symops must trigger ASE fallback rather than silent wrong geometry.
        no_symops = """data_fcc
_cell_length_a 3.6
_cell_length_b 3.6
_cell_length_c 3.6
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_space_group_IT_number 225
loop_
_atom_site_label
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Cu1 0 0 0
"""
        with self.assertRaises(static_convert.UnsupportedStaticFormat):
            static_convert.convert_cif(no_symops)

        # Identity-only placeholder symop on non-P1 space group must also fall back.
        placeholder = no_symops + "loop_\n_space_group_symop_operation_xyz\n'x, y, z'\n"
        with self.assertRaises(static_convert.UnsupportedStaticFormat):
            static_convert.convert_cif(placeholder)

    def test_cif_matches_ase_when_available(self) -> None:
        try:
            from io import BytesIO
            from ase.io import read
            from ase_convert import frame_text
        except ImportError:
            self.skipTest("ASE not installed")
        cif = """data_tri
_cell_length_a 5.0(1)
_cell_length_b 6.0
_cell_length_c 7.0
_cell_angle_alpha 80.0
_cell_angle_beta 85.0
_cell_angle_gamma 70.0
_symmetry_Int_Tables_number 2
loop_
_symmetry_equiv_pos_as_xyz
  x,y,z
  -x,-y,-z
loop_
_atom_site_label
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
Fe1 Fe2+ 0.1 0.2 0.3
O1 O2- 0.0 0.0 0.0
"""
        ours = static_convert.convert_cif(cif).splitlines()
        ref = frame_text(read(BytesIO(cif.encode()), format="cif")).splitlines()
        self.assertEqual(ours[0], ref[0])
        for a, b in zip(ours[2:], ref[2:]):
            oa, ob = a.split(), b.split()
            self.assertEqual(oa[0], ob[0])
            for k in (1, 2, 3, 4):
                self.assertTrue(math.isclose(float(oa[k]), float(ob[k]), rel_tol=1e-6, abs_tol=1e-6))


if __name__ == "__main__":
    unittest.main()
