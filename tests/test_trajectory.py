"""Test real incremental I/O, version checks and raw-byte preservation."""
from pathlib import Path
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
        self.path.write_text("1\n\nH 0 0 0\n" * 2, encoding="utf-8", newline="\n")
        result = self.read(frameLimit=1)
        self.path.write_text("1\n\nO 0 0 0\n" * 3, encoding="utf-8", newline="\n")
        with self.assertRaisesRegex(ValueError, "改变"):
            self.read(offset=result["nextOffset"], version=result["version"])

    def test_partial_frame_and_invalid_cursor(self) -> None:
        self.path.write_text("2\n\nH 0 0 0\n", encoding="utf-8", newline="\n")
        with self.assertRaisesRegex(ValueError, "不完整"):
            self.read()
        with self.assertRaisesRegex(ValueError, "偏移"):
            self.read(offset=-1)

    def test_ui_cannot_supply_path(self) -> None:
        result = read_frames({"arguments": {"path": str(self.path)}})
        self.assertFalse(result["supported"])

    def test_index_only_and_evicted_first_frame_version(self) -> None:
        frames = [f"1\r\n中文 {i}\r\nH {i} 0 0\r\n" for i in range(40)]
        self.path.write_text("".join(frames), encoding="utf-8", newline="")
        first = self.read(frameLimit=1)
        indexed = self.read(offset=first["nextOffset"], version=first["version"], indexOnly=True)
        self.assertEqual(indexed["text"], "")
        self.assertEqual(indexed["frameCount"], 32)
        fetched = self.read(offset=indexed["offsets"][20], version=first["version"], frameLimit=1)
        self.assertEqual(fetched["text"], frames[21])
        with self.assertRaisesRegex(ValueError, "改变"):
            self.read(offset=first["nextOffset"])
        self.path.write_text("1\n\nO 0 0 0\n", encoding="utf-8", newline="\n")
        with self.assertRaisesRegex(ValueError, "改变"):
            self.read(offset=0, version=first["version"], frameLimit=1)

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
