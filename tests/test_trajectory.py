"""Test real incremental I/O, version checks and raw-byte preservation."""
from pathlib import Path
import gzip
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin"))
from trajectory import read_frames


class TrajectoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "trajectory.extxyz"

    def read(self, **arguments: object) -> dict:
        return read_frames({"arguments": arguments,
                            "_meta": {"openai/resource": {"path": str(self.path)}}})

    def test_first_frame_does_not_scan_the_rest(self) -> None:
        first = b"1\nProperties=species:S:1:pos:R:3\nH 0 0 0\n"
        self.path.write_bytes(first + b"broken later frame\n")
        result = self.read(frameLimit=1)
        self.assertEqual(result["text"].encode(), first)
        self.assertEqual(result["nextOffset"], len(first))
        self.assertFalse(result["eof"])
        with self.assertRaisesRegex(ValueError, "原子数"):
            self.read(offset=result["nextOffset"], version=result["version"])

    def test_batches_preserve_crlf_unicode_and_missing_final_newline(self) -> None:
        raw = ("1\r\n注释\r\nH 0 0 0\r\n\r\n" * 65 + "1\n\nHe 1 2 3").encode()
        self.path.write_bytes(raw)
        offset, version, count = 0, None, 0
        chunks = []
        while True:
            result = self.read(offset=offset, version=version, frameLimit=1 if offset == 0 else 32)
            chunks.append(result["text"].encode())
            count += result["frameCount"]
            offset, version = result["nextOffset"], result["version"]
            if result["eof"]:
                break
        self.assertEqual(count, 66)
        self.assertEqual(b"".join(chunks), raw)

    def test_changed_file_rejects_continuation(self) -> None:
        self.path.write_bytes(b"1\n\nH 0 0 0\n" * 2)
        result = self.read(frameLimit=1)
        self.path.write_bytes(b"1\n\nO 0 0 0\n" * 3)
        with self.assertRaisesRegex(ValueError, "改变"):
            self.read(offset=result["nextOffset"], version=result["version"])

    def test_partial_frame_and_invalid_cursor(self) -> None:
        self.path.write_bytes(b"2\n\nH 0 0 0\n")
        with self.assertRaisesRegex(ValueError, "不完整"):
            self.read()
        with self.assertRaisesRegex(ValueError, "偏移"):
            self.read(offset=-1)

    def test_ui_cannot_supply_path(self) -> None:
        result = read_frames({"arguments": {"path": str(self.path)}})
        self.assertFalse(result["supported"])

    def test_index_flags_short_final_coordinates_with_or_without_newline(self) -> None:
        first = b"1\n\nH 0 0 0\n"
        for tail in [b"1\n\nH 0 0", b"1\n\nH 0 0\n", b"2\n\nH 0 0 0\n", b"2"]:
            with self.subTest(tail=tail):
                self.path.write_bytes(first + tail)
                batch = self.read(indexOnly=True)
                self.assertTrue(batch["incompleteTail"])
                self.assertTrue(batch["eof"])
                self.assertEqual(batch["offsets"], [0])
        self.path.write_bytes(first + b"1\n\nH 0 0 1")
        batch = self.read(indexOnly=True)
        self.assertEqual(batch["frameCount"], 2)
        self.assertFalse(batch["incompleteTail"])

    def test_index_only_and_evicted_first_frame_version(self) -> None:
        frames = [f"1\r\n中文 {i}\r\nH {i} 0 0\r\n" for i in range(40)]
        self.path.write_bytes("".join(frames).encode("utf-8"))
        first = self.read(frameLimit=1)
        indexed = self.read(offset=first["nextOffset"], version=first["version"], indexOnly=True)
        self.assertEqual(indexed["text"], "")
        self.assertEqual(indexed["frameCount"], 32)
        fetched = self.read(offset=indexed["offsets"][20], version=first["version"], frameLimit=1)
        self.assertEqual(fetched["text"], frames[21])
        with self.assertRaisesRegex(ValueError, "改变"):
            self.read(offset=first["nextOffset"])
        self.path.write_bytes(b"1\n\nO 0 0 0\n")
        with self.assertRaisesRegex(ValueError, "改变"):
            self.read(offset=0, version=first["version"], frameLimit=1)

    def test_frozen_xyz_uses_the_same_tail_boundary_for_all_readers(self) -> None:
        first = b"1\r\n\r\nCu 0 0 0\r\n"
        extended = b'1\nProperties="species:S:1:pos:R:3:forces:R:3"\nCu 1 2 3 '
        tag = b"1\nproperties=species:S:1:pos:R:3:site:S:1:charge:R:1\nCu 1 2 3 "
        for suffix in (".extxyz", ".extxyz.gz"):
            self.path = self.path.parent / f"edge{suffix}"
            for tail, valid in [
                (b"1\n\nH 0.1234 1.2345\n \n\r\n", False),
                (b"1\n\nH 0 1 3e-", False), (b"1\n\nH 0 1 3D-2", True),
                (b"1\n\nH 1 2 1e+\n \n", False),
                (extended + b"0.2 0.3\r\n", False), (extended + b"1 2 -", False),
                (extended + b"1 2 -3.00E+1", True), (extended + b"1 2 nan\n", True),
                (tag + b'"bridge Cu" \n', False), (tag + b'"bridge Cu" -0.3', True),
                (b"1\nProperties=species:S:1:pos:R:3:site:S:1\nH 0 0 0 1e-", True),
                (b'1\nnote="example Properties=species:S:1:pos:R:3:f:R:3"\nH 0 0 0', True),
            ]:
                with self.subTest(suffix=suffix, tail=tail):
                    raw = first + tail
                    self.path.write_bytes(gzip.compress(raw) if suffix.endswith(".gz") else raw)
                    for index in (False, True):
                        batch = self.read(indexOnly=index)
                        self.assertEqual(batch["frameCount"], 1 + int(valid))
                        self.assertEqual(batch["offsets"], [0, len(first)] if valid else [0])
                        self.assertEqual(batch["incompleteTail"], not valid)
                        self.assertTrue(batch["eof"])
                        self.assertEqual(batch["nextOffset"], len(raw))
                        if not index:
                            self.assertEqual(batch["text"].encode(), raw if valid else first)

    def test_short_interior_rows_do_not_become_phantom_frames(self) -> None:
        first = b"1\n\nH 0 1 2\n"
        for suffix in (".xyz", ".xyz.gz"):
            self.path = self.path.parent / f"interior{suffix}"
            for short in (b"2\n\nH 0 1\nH 1 2 3\n", b"1\n\nH 1 2\n\n" + first):
                raw = first + short
                self.path.write_bytes(gzip.compress(raw) if suffix.endswith(".gz") else raw)
                initial = self.read(frameLimit=1)
                for index in (True, False):
                    with self.subTest(suffix=suffix, index=index), self.assertRaisesRegex(ValueError, "不完整"):
                        self.read(offset=len(first), version=initial["version"], indexOnly=index)

    def test_ase_traj_preserves_constraints(self) -> None:
        import io
        import json
        import struct
        from ase_trajectory import read_batch

        numbers = struct.pack("<3q", 29, 29, 8)
        positions = struct.pack("<9d", 0, 0, 0, 1, 1, 1, 0, 0, 2)
        meta0 = {
            "numbers.": {"ndarray": [[3], "int64", 64]},
            "positions.": {"ndarray": [[3, 3], "float64", 88]},
            "cell": [[5.0, 0.0, 0.0], [0.0, 5.0, 0.0], [0.0, 0.0, 10.0]],
            "pbc": [True, True, True],
            "constraints": json.dumps([
                {"name": "FixAtoms", "kwargs": {"indices": [0]}},
                {"name": "FixScaled", "kwargs": {"a": [1], "mask": [False, False, True]}},
            ]),
        }
        first = json.dumps(meta0).encode("utf-8")
        meta1 = {k: v for k, v in meta0.items() if k not in {"numbers.", "pbc", "constraints"}}
        second = json.dumps(meta1).encode("utf-8")
        offset = 160
        binary = b"".join([
            b"- of UlmASE-Trajectory  ",
            struct.pack("<3q", 3, 2, 48),
            struct.pack("<2q", offset, offset + 8 + len(first)),
            numbers,
            positions,
            struct.pack("<q", len(first)),
            first,
            struct.pack("<q", len(second)),
            second,
        ])
        batch = read_batch(io.BytesIO(binary), 0, 2)
        self.assertEqual(batch["frameCount"], 2)
        self.assertIn(":move_mask:L:3", batch["text"])
        self.assertIn("Cu 0.0 0.0 0.0 F F F", batch["text"])
        self.assertIn("Cu 1.0 1.0 1.0 T T F", batch["text"])
        self.assertIn("O 0.0 0.0 2.0 T T T", batch["text"])
        self.assertEqual(batch["text"].count("Cu 0.0 0.0 0.0 F F F"), 2)


if __name__ == "__main__":
    unittest.main()
