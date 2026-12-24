"""Exercise the actual path/token/frame interface used on a connected host."""
from pathlib import Path
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin'))
import analysis_service
import gmx_topology
import md_import
import server


class HostImportTests(unittest.TestCase):
    def test_index_fetch_and_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            companion = root / 'in.sim'
            companion.write_text('units metal\n', encoding='utf-8', newline='\n')
            for fmt, name, frame in [
                ('gromacs', 'sample.gro', 'title\n1\n    1SOL      O    1   0.100   0.200   0.300\n1 1 1\n'),
                ('lammps-dump-text', 'dump.run', 'ITEM: UNITS\nmetal\nITEM: TIMESTEP\n0\nITEM: NUMBER OF ATOMS\n1\nITEM: BOX BOUNDS pp pp ff\n0 10\n0 10\n0 10\nITEM: ATOMS id element x y z\n1 O 1 2 3\n'),
            ]:
                path = root / name
                path.write_bytes((frame * 4).replace('\n','\r\n').encode())
                opened = server.dispatch('tools/call', {'name':'open_structure_path','arguments':{
                    'path':str(path),'companions':[str(companion)]}})['structuredContent']['file']
                self.assertEqual(opened['companions'][0]['name'],companion.name)

                def call(**args: object) -> dict:
                    return server.dispatch('tools/call', {'name':'structure_import','arguments':{
                        'token':opened['token'], **args}})['structuredContent']

                version = call(action='stat')['version']
                first = call(action='frames',format=fmt,version=version,offset=0)
                self.assertFalse(first['eof'])
                self.assertEqual(first['text'].replace('\r\n','\n'),frame)
                index = call(action='frames',format=fmt,version=version,offset=first['nextOffset'],indexOnly=True)
                self.assertTrue(index['eof'])
                self.assertEqual(index['text'],'')
                self.assertEqual(len(index['offsets']),3)
                self.assertEqual(call(action='frames',format=fmt,version=version,offset=index['offsets'][-1])['text'],first['text'])
                path.write_text(frame, encoding='utf-8', newline='\n')
                with self.assertRaisesRegex(ValueError,'改变'):
                    call(action='frames',format=fmt,version=version,offset=0)


class WindowsSubprocessTests(unittest.TestCase):
    def test_ase_gmx_mda_and_node_use_windows_paths_and_hidden_console(self) -> None:
        flag = 0x08000000
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            home = base / "home"
            ase_py = home / "miniconda3/envs/work/python.exe"
            ase_py.parent.mkdir(parents=True)
            ase_py.write_bytes(b"")
            gmx_exe = home / "miniconda3/envs/gmx-md/Library/bin/gmx.exe"
            gmx_exe.parent.mkdir(parents=True)
            gmx_exe.write_bytes(b"")
            mda_py = home / "miniconda3/envs/gmx-md/python.exe"
            mda_py.write_bytes(b"")
            node_exe = base / "Program Files/nodejs/node.exe"
            node_exe.parent.mkdir(parents=True)
            node_exe.write_bytes(b"")
            clean_env = {
                key: value for key, value in os.environ.items()
                if key not in {
                    "STRUCTURE_VIEWER_ASE_PYTHON",
                    "STRUCTURE_VIEWER_GMX",
                    "STRUCTURE_VIEWER_MDA_PYTHON",
                    "STRUCTURE_VIEWER_NODE",
                }
            }
            clean_env["ProgramFiles"] = str(base / "Program Files")
            clean_env["LOCALAPPDATA"] = str(base / "local")
            with patch.dict(os.environ, clean_env, clear=True), \
                 patch.object(sys, "platform", "win32"), \
                 patch.object(sys, "prefix", str(base / "empty-prefix")), \
                 patch.object(sys, "executable", str(base / "missing-python.exe")), \
                 patch.object(Path, "home", return_value=home), \
                 patch.object(shutil, "which", return_value=None), \
                 patch.object(md_import, "hidden_console", flag), \
                 patch.object(gmx_topology, "hidden_console", flag), \
                 patch.object(analysis_service, "hidden_console", flag):
                completed = subprocess.CompletedProcess([], 0, stdout="1\n\nH 0 0 0\n", stderr="")
                fallback_cif = (
                    "data_fcc\n_cell_length_a 3.6\n_cell_length_b 3.6\n_cell_length_c 3.6\n"
                    "_cell_angle_alpha 90\n_cell_angle_beta 90\n_cell_angle_gamma 90\n"
                    "_space_group_IT_number 225\nloop_\n_atom_site_label\n"
                    "_atom_site_fract_x\n_atom_site_fract_y\n_atom_site_fract_z\nCu1 0 0 0\n"
                )
                with patch.object(md_import.subprocess, "run", return_value=completed) as run_mock:
                    self.assertEqual(md_import.convert_static({"format": "cif", "text": fallback_cif}), {"text": "1\n\nH 0 0 0\n"})
                self.assertEqual(run_mock.call_args.args[0][0], str(ase_py))
                self.assertEqual(run_mock.call_args.kwargs["creationflags"], flag)
                self.assertEqual(run_mock.call_args.kwargs["encoding"], "utf-8")

                tpr_out = 'atom[0]={type=0, m=1.0, q=0.0, resind=0, atomnumber=1}\natom[0]={name="H"}\nresidue[0]={name="MOL", nr=1}\npbc = xyz\n'
                with patch.object(gmx_topology.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=tpr_out, stderr="")) as run_mock:
                    parsed = gmx_topology.tpr_metadata(base / "sim.tpr")
                self.assertEqual(len(parsed["atoms"]), 1)
                self.assertEqual(run_mock.call_args.args[0][0], str(gmx_exe))
                self.assertEqual(run_mock.call_args.kwargs["creationflags"], flag)

                # Also discovers gmx_mpi and MDAnalysis in arbitrary conda environments.
                gmx_exe.unlink()
                gmx_mpi = home / "miniconda3/envs/custom-sim/Library/bin/gmx_mpi.exe"
                gmx_mpi.parent.mkdir(parents=True)
                gmx_mpi.write_bytes(b"")
                self.assertEqual(gmx_topology.find_gmx(), str(gmx_mpi))

                mda_pkg = home / "miniconda3/envs/gmx-md/Lib/site-packages/MDAnalysis"
                with patch.object(gmx_topology.importlib.util, "find_spec", return_value=None):
                    self.assertFalse(gmx_topology.has_mdanalysis())
                    mda_pkg.mkdir(parents=True)
                    self.assertTrue(gmx_topology.has_mdanalysis())

                with patch.object(gmx_topology.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="[]", stderr="")) as run_mock:
                    self.assertEqual(gmx_topology.metadata(base / "sim.top"), {"atoms": []})
                self.assertEqual(run_mock.call_args.args[0][0], str(mda_py))
                self.assertEqual(run_mock.call_args.kwargs["creationflags"], flag)

                self.assertEqual(analysis_service.node_runtime(), str(node_exe))

                class FakeProcess:
                    def __init__(self) -> None:
                        self.stdin = io.StringIO()
                        self.stdout = io.StringIO(json.dumps({"result": {"ok": True}}) + "\n")
                        self.stderr = io.StringIO("")
                    def __enter__(self) -> "FakeProcess":
                        return self
                    def __exit__(self, *args: object) -> None:
                        return None
                    def poll(self) -> int:
                        return 0
                    def kill(self) -> None:
                        return None
                    def terminate(self) -> None:
                        return None

                with patch.object(analysis_service.subprocess, "Popen", return_value=FakeProcess()) as popen_mock:
                    self.assertEqual(analysis_service.process_query({"ok": True}, object()), {"ok": True})
                self.assertEqual(popen_mock.call_args.args[0][0], str(node_exe))
                self.assertEqual(popen_mock.call_args.kwargs["creationflags"], flag)


if __name__ == '__main__':
    unittest.main()
