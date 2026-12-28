"""Check byte-identical random access across batch boundaries and paired remote reads."""
from pathlib import Path
from io import BytesIO
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"plugin"))
from trajectory import read_frames, file_version, xyz_index
from cp2k_cell import attach_cell


class IndexTests(unittest.TestCase):
    def test_small_requests_do_not_split_the_whole_window(self) -> None:
        frame = b"1\n\nH 0 0 0\n"
        raw = frame * 800000
        for limit in (1, 16, 4096):
            stream = BytesIO(raw)
            batch = xyz_index(stream, 0, len(raw), limit, frozen=True)
            self.assertEqual(batch["frameCount"], limit)
            self.assertEqual(batch["nextOffset"], len(frame) * limit)
            self.assertLessEqual(stream.tell(), 65536)
            self.assertFalse(batch["eof"])

    def test_variable_frame_sizes_can_grow_past_the_sample(self) -> None:
        small = b"\n1\n\nH 0 0 0\n"
        large = b"1\n" + b"x" * 700000 + b"\nCu 1 2 3\n"
        raw = small + large + small
        stream = BytesIO(raw)
        first = xyz_index(stream, 0, len(raw), 4096, frozen=True)
        self.assertEqual(first["offsets"], [0])
        self.assertEqual(first["nextOffset"], len(small))
        rest = xyz_index(stream, first["nextOffset"], len(raw), 4096, frozen=True)
        self.assertEqual(rest["offsets"], [len(small), len(small) + len(large)])
        self.assertTrue(rest["eof"])
        self.assertFalse(rest["incompleteTail"])

    def test_boundary_and_partial_tail(self) -> None:
        frame = b"2\r\n\r\nC " + b"0 " * 16000 + b"\r\nH 1 2 3\r\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"a.xyz"
            path.write_bytes(frame * 600 + b"2\n\nH 0 0 0\n")
            version = file_version(path.stat())
            offset = 0
            indices = []
            while offset < len(frame)*600:
                batch = read_frames({"_meta":{"openai/resource":{"path":str(path)}},
                                     "arguments":{"offset":offset,"version":version,"indexOnly":True,"frameLimit":4096}})
                indices.extend(batch["offsets"])
                offset = batch["nextOffset"]
            self.assertEqual(indices, list(range(0, len(frame)*600, len(frame))))
            with self.assertRaisesRegex(ValueError, "不完整"):
                read_frames({"_meta":{"openai/resource":{"path":str(path)}},
                             "arguments":{"offset":offset,"version":version,"indexOnly":True}})

    def test_paired_cell_validates_embedded_lattice_before_publishing_batch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sim.cell"
            path.write_text("# Ax [bohr]\n28 0 8 0 0 1 6 0 0 0 10\n29 0 10 0 0 1 6 0 0 0 10\n")
            version = file_version(path.stat())
            lattice = "4.233418D0 0 0 0.529177 3.175063 0 0 0 5.291772"
            header = f'i=28 step=28 Lattice="{lattice}" pbc="T T F"'
            valid = f"1\n{header}\nCu 0 0 0\n"
            for other in (header.replace("28", "29"), header.replace("0.529177", "0.1")):
                text = f"{valid}1\n{other}\nCu 0 0 0\n"
                batch = {"text": text}
                with self.assertRaisesRegex(ValueError, "Lattice.*CELL.*step"):
                    attach_cell(batch, path, version)
                self.assertEqual(batch["text"], text)
            batch = {"text": valid}
            attach_cell(batch, path, version)
            self.assertEqual(batch["text"], valid)
            quoted = {"text": '1\ncomment="ignore i=29 Lattice=0" i = 28, time = 0\nCu 0 0 0\n'}
            attach_cell(quoted, path, version)
            self.assertIn("step=28 ", quoted["text"])

    def test_cached_cell_is_keyed_by_step_and_version(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"run.cell"
            path.write_text("9 0 3 0 0 0 4 0 0 0 5\n7 0 2 0 0 0 4 0 0 0 5\n")
            version = file_version(path.stat())
            text = "1\ni = 7, time = 0\nH 0 0 0\n1\ni = 9, time = 1\nHe 1 0 0"
            batch = {"text":text}
            attach_cell(batch,path,version)
            self.assertIn('Lattice="2.0', batch["text"].splitlines()[1])
            self.assertIn('Lattice="3.0', batch["text"].splitlines()[4])
            with self.assertRaisesRegex(ValueError,"No CELL row"):
                attach_cell({"text":text.replace("i = 7","i = 3")},path,version)
            path.write_text(path.read_text()+"7 0 2 0 0 0 4 0 0 0 5\n")
            with self.assertRaisesRegex(ValueError,"changed"):
                attach_cell({"text":text},path,version)
            with self.assertRaisesRegex(ValueError,"Duplicate"):
                attach_cell({"text":text},path,file_version(path.stat()))


if __name__ == "__main__":
    unittest.main()
