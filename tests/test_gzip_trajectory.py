"""Exercise gzip through desktop/MCP dispatch and the bounded physical snapshot."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import patch
import base64
import gzip
import random
import shutil
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin"))
import server
from file_snapshot import block_size, open_snapshot
import gzip_trajectory


def dump(step: int) -> bytes:
    return (f"ITEM: TIMESTEP\n{step}\nITEM: NUMBER OF ATOMS\n2\n"
            "ITEM: BOX BOUNDS pp pp ff\n0 10\n0 10\n0 12\n"
            "ITEM: ATOMS id mol type q x y z ix iy iz\n"
            f"1 1 1 0 {step} 2 3 0 0 0\n2 1 2 -0.5 5 6 7 0 0 0\n").encode()


def xyz(step: int) -> bytes:
    return (f"2\r\ni = {step}, comment=水\r\nAg {step} 0 0\r\nH 1 2 3\r\n").encode()


def call(name: str, **args: Any) -> dict[str, Any]:
    return server.dispatch("tools/call", {"name": name, "arguments": args})["structuredContent"]


class GzipTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def select(self, path: Path) -> dict[str, Any]:
        return call("open_structure_path", path=str(path))["file"]

    @unittest.skipUnless(shutil.which("node"), "Direct analysis needs Node.js")
    def test_lammps_count_matches_seekable_frames_even_if_last_row_has_a_newline(self) -> None:
        first = (b"ITEM: TIMESTEP\n0\nITEM: NUMBER OF ATOMS\n2\nITEM: BOX BOUNDS pp pp ff\n"
                 b"0 10\n0 10\n0 10\nITEM: ATOMS id element x y z\n1 O 1 2 3\n2 H 2 2 3\n")
        head = first[:first.index(b"2 H")]
        for extension in ("lammpstrj", "lammpstrj.gz"):
            path = self.root / f"edge.{extension}"
            for tail, complete in [(b"2 H 1 2\n", False), (b"2 H 1 2 3e-\r\n\n", False),
                                   (b"2 H 1 2 3.125", True), (b"2 H 1 2 3.125\r\n", True)]:
                with self.subTest(extension=extension, tail=tail):
                    raw = first + head + tail
                    path.write_bytes(gzip.compress(raw) if extension.endswith(".gz") else raw)
                    result = call("inspect_structure", path=str(path), indexAll=True)
                    self.assertEqual(result["totalFrames"], 2 if complete else 1)
                    self.assertEqual("indexWarning" in result, not complete)
                    series = call("analyze_structure", path=str(path), analysis={"kind": "geometry", "pairs": [[1, 2]]})
                    self.assertEqual(series["values"], [1, .125] if complete else [1])
            raw = first + head + b"2 H 1 2\n" + first
            path.write_bytes(gzip.compress(raw) if extension.endswith(".gz") else raw)
            with self.assertRaisesRegex(ValueError, "LAMMPS dump"):
                call("inspect_structure", path=str(path), indexAll=True)

    def test_partial_dump_number_in_unfinished_member_does_not_count(self) -> None:
        path = self.root / "unfinished.dump.gz"
        encoder = zlib.compressobj(wbits=31)
        raw = dump(0) + dump(1).rstrip() + b".1"
        path.write_bytes(encoder.compress(raw) + encoder.flush(zlib.Z_SYNC_FLUSH))
        token = self.select(path)["token"]
        meta = call("structure_import", token=token, action="stat")
        result = call("structure_import", token=token, version=meta["version"], action="frames",
                      format="lammps-dump-text", offset=0, indexOnly=True)
        self.assertEqual(result["offsets"], [0])
        self.assertTrue(result["eof"] and result["incompleteTail"] and result["incompleteGzip"])

    def test_incomplete_numeric_tail_and_broken_sibling(self) -> None:
        path = self.root / "live.xyz.gz"
        (self.root / "broken.lammpstrj.gz").write_bytes(b"mislabelled")
        (self.root / "zero.xyz.gz").touch()
        # Four visible fields do not mean the writer finished printing a float.
        compressor = zlib.compressobj(wbits=31)
        partial = xyz(0) + xyz(1).rstrip() + b".1"
        path.write_bytes(compressor.compress(partial) + compressor.flush(zlib.Z_SYNC_FLUSH))
        token = self.select(self.root)["token"]
        for indexing in (True, False):
            batch = call("read_trajectory_frames", token=token, frameLimit=8, indexOnly=indexing)
            self.assertEqual(batch["frameCount"], 1)
            self.assertTrue(batch["incompleteTail"] and batch["incompleteGzip"])
            self.assertTrue(batch["eof"])
        with path.open("ab") as stream:
            stream.write(compressor.compress(b"5\n") + compressor.flush())
        fresh = call("read_trajectory_frames", token=token, frameLimit=8)
        self.assertEqual(fresh["frameCount"], 2)
        self.assertTrue(fresh["text"].endswith("3.15\n"))
        path.write_bytes(gzip.compress(xyz(0).rstrip()))
        self.assertEqual(call("read_trajectory_frames", token=token)["frameCount"], 1)

    def test_small_xyz_batches_do_not_inflate_the_full_file(self) -> None:
        path = self.root / "many.xyz.gz"
        source = xyz(0) * 40000
        path.write_bytes(gzip.compress(source))
        token = self.select(path)["token"]
        result = call("read_trajectory_frames", token=token, frameLimit=2, indexOnly=True)
        self.assertEqual(result["offsets"], [0, len(xyz(0))])
        with open_snapshot(path, result["version"]) as (_, snapshot):
            self.assertLess(snapshot.gzip.reached, len(source) // 2)

    def test_transfer_freezes_physical_gzip_bytes_and_rejects_changes(self) -> None:
        path = self.root / "original.xyz.gz"
        payload = random.Random(33).randbytes(2 * 1048576).hex().encode()
        path.write_bytes(gzip.compress(xyz(0) + payload, compresslevel=1))
        token = self.select(path)["token"]
        opened = call("structure_import", action="stat", token=token)
        with path.open("ab") as tail:
            tail.write(gzip.compress(xyz(1)))
        original = path.read_bytes()
        transfer = call("structure_import", action="original", token=token, openedVersion=opened["version"])
        self.assertEqual(transfer["size"], len(original))
        self.assertFalse(transfer["data"])
        args = {"token": token, "version": transfer["version"], "action": "original"}
        with path.open("ab") as tail:
            tail.write(gzip.compress(xyz(2)))
        received = bytearray()
        for offset in range(0, len(original), 786432):
            part = call("structure_import", **args, offset=offset, length=786432)
            self.assertEqual(part["offset"], offset)
            self.assertEqual(part["size"], len(original))
            received.extend(base64.b64decode(part["data"], validate=True))
        self.assertEqual(received, original)
        with open_snapshot(path, transfer["version"]) as (_, snapshot):
            self.assertEqual(snapshot.gzip.reached, 0)
        for offset, length in ((-1, 7), (False, 3), (0, 1048577), (len(original)+1, 2)):
            with self.assertRaises(ValueError):
                call("structure_import", **args, offset=offset, length=length)
        with self.assertRaises(ValueError):
            call("structure_import", action="original", token="not-authorized")
        replacement = self.root / "different"
        replacement.write_bytes(original)
        replacement.replace(path)
        with self.assertRaisesRegex(ValueError, "改变"):
            call("structure_import", **args, offset=0, length=16)
        with self.assertRaisesRegex(ValueError, "改变"):
            call("structure_import", token=token, action="original", openedVersion=opened["version"])

    @unittest.skipUnless(shutil.which("node"), "Direct analysis requires Node.js")
    def test_mcp_inspection_and_series_match_original(self) -> None:
        example = Path(__file__).resolve().parents[1] / "examples/property-wave.extxyz"
        trajectory = self.root / "sample.extxyz.gz"
        trajectory.write_bytes(gzip.compress(example.read_bytes()))
        preview = call("inspect_structure", path=str(trajectory))
        self.assertEqual(preview["framesIndexed"], 1)
        self.assertIsNone(preview["totalFrames"])
        fields = dict(frame=21, fields=["energy", "forces"], selection={"indices": [2, 4]}, indexAll=True)
        plain = call("inspect_structure", path=str(example), **fields)
        zipped = call("inspect_structure", path=str(trajectory), **fields)
        self.assertEqual(zipped["framesIndexed"], 41)
        self.assertEqual(zipped["totalFrames"], 41)
        self.assertEqual(zipped["atoms"], plain["atoms"])
        query = dict(analysis={"kind": "property", "field": "energy", "op": "sum"})
        self.assertEqual(call("analyze_structure", path=str(trajectory), **query)["values"],
                         call("analyze_structure", path=str(example), **query)["values"])
        dump_file = self.root / "run.dump.gz"
        dump_file.write_bytes(gzip.compress(b"".join(map(dump, range(120)))))
        data = self.root / "start.data"
        data.write_text("LAMMPS data file\n2 atoms\n2 atom types\nMasses\n1 107.8682 # Ag\n2 1.008 # H\n")
        series = call("analyze_structure", path=str(dump_file),
                      analysis={"kind": "property", "field": "charge", "op": "sum"})
        self.assertEqual(series["values"], [-0.5] * 120)

    def test_live_dump_snapshot_companions_reopen_and_range(self) -> None:
        path = self.root / "prod.lammpstrj.gz"
        data = self.root / "start.data"
        data.write_text("LAMMPS data file\n2 atoms\n2 atom types\nMasses\n1 107.8682 # Ag\n2 1.008 # H\n")
        (self.root / "input.lammps").write_text("read_data start.data\ndump d all custom 10 prod.lammpstrj id type x y z\n")
        (self.root / "in.other").write_text("units lj\n")
        encoder = zlib.compressobj(wbits=31)
        initial = dump(0) + dump(1) + dump(2)
        path.write_bytes(encoder.compress(initial[:-5]) + encoder.flush(zlib.Z_SYNC_FLUSH))
        file = self.select(self.root)
        self.assertEqual(file["name"], path.name)
        self.assertEqual([Path(item["path"]).name for item in file["companions"]], ["start.data", "input.lammps"])
        meta = call("structure_import", token=file["token"], action="stat")
        self.assertEqual(meta["compression"], "gzip")
        self.assertEqual(meta["size"], path.stat().st_size)
        args = dict(token=file["token"], version=meta["version"])
        frames = dict(action="frames", format="lammps-dump-text")
        first = call("structure_import", **args, **frames, offset=0)
        self.assertEqual(first["text"].encode(), dump(0))
        with path.open("ab") as output:
            output.write(encoder.compress(initial[-5:] + dump(3)) + encoder.flush())
        index = call("structure_import", **args, **frames, offset=first["nextOffset"], indexOnly=True)
        self.assertEqual(index["offsets"], [len(dump(0))])
        self.assertTrue(index["eof"] and index["incompleteTail"] and index["incompleteGzip"])
        for index in (1, 0, 1):
            frame = call("structure_import", **args, **frames, offset=index * len(dump(0)))
            self.assertEqual(frame["text"].encode(), dump(index))
        sliced = call("structure_import", **args, action="range", offset=len(dump(0)), length=len(dump(1)))
        self.assertEqual(base64.b64decode(sliced["data"]), dump(1))
        new = call("structure_import", token=file["token"], action="stat")
        all_frames = call("structure_import", token=file["token"], version=new["version"], **frames, indexOnly=True)
        self.assertEqual(len(all_frames["offsets"]), 4)
        self.assertNotIn("incompleteGzip", all_frames)

    def test_xyz_members_and_cell(self) -> None:
        source = self.root / "md-pos-1.XYZ.GZ"
        source.write_bytes(gzip.compress(xyz(1) + xyz(2)[:7]) + bytes(7) +
                           gzip.compress(xyz(2)[7:] + xyz(3)) + bytes(4))
        cell = self.root / "md-1.cell"
        cell.write_text("".join(f"{i} 0 {i} 0 0 0 3 0 0 0 4\n" for i in range(1, 4)))
        (self.root / "other.cell").write_text("")
        file = self.select(self.root)
        self.assertEqual(file["name"], source.name)
        self.assertEqual([item["name"] for item in file["companions"]], [cell.name])
        token = file["companions"][0]["token"]
        args = dict(token=file["token"], cellToken=token,
                    cellVersion=call("structure_import", token=token, action="stat")["version"])
        first = call("read_trajectory_frames", **args, frameLimit=1)
        self.assertIn('Lattice="1', first["text"])
        args.update(version=first["version"])
        index = call("read_trajectory_frames", **args, offset=first["nextOffset"], indexOnly=True)
        self.assertEqual(index["offsets"], [len(xyz(1)), len(xyz(1) + xyz(2))])
        self.assertTrue(index["eof"])
        self.assertEqual(index["totalBytes"], len(xyz(1) + xyz(2) + xyz(3)))
        for step in (3, 1, 2):
            record = call("read_trajectory_frames", **args, frameLimit=1, offset=(step - 1) * len(xyz(1)))
            self.assertIn(f'Lattice="{step}', record["text"])
            self.assertIn(f"Ag {step} 0 0", record["text"])

    def test_sparse_restart_and_append(self) -> None:
        path = self.root / "x.extxyz.gz"
        content = random.Random(12).randbytes(5 * 1024 * 1024) + b"a" * (5 * 1024 * 1024)
        path.write_bytes(gzip.compress(content, compresslevel=1))
        with patch.object(gzip_trajectory, "initial_spacing", 262144), patch.object(gzip_trajectory, "max_checkpoints", 6):
            with open_snapshot(path, indexing=True) as (stream, snapshot):
                self.assertEqual(stream.read(33), content[:33])
                self.assertLess(snapshot.gzip.reached, len(content) // 2)
                self.assertIsNone(snapshot.logical_size)
                with self.assertRaises(ValueError):
                    stream.seek(2**42)
                self.assertEqual(stream.read(), content[33:])
                self.assertEqual(snapshot.logical_size, len(content))
                self.assertTrue(1 <= len(snapshot.gzip.points) <= 6)
        with path.open("ab") as tail:
            tail.write(gzip.compress(b"appended"))
        def verify(start: int) -> None:
            with open_snapshot(path, snapshot.version) as (stream, _):
                stream.seek(start)
                self.assertEqual(stream.read(300001), content[start:start + 300001])

        with ThreadPoolExecutor(max_workers=2) as worker:
            list(worker.map(verify, (len(content) - 1, 1234, 5000011, len(content), 0, 6054321, 10123456)))
        with path.open("r+b") as output:
            output.seek(2 * block_size)
            output.write(b"mutated")
        with self.assertRaisesRegex(ValueError, "改变"):
            verify(2 * block_size + 5000)

    def test_bad_extension_corruption_and_file_replacement(self) -> None:
        data = gzip.compress(xyz(0))
        for name in ("config.gz", "data.secret.gz", "CHGCAR.gz", "other.xyz.gz.gz"):
            path = self.root / name
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "gzip"):
                self.select(path)
        path = self.root / "x.extxyz.gz"
        path.write_bytes(data)
        token = self.select(path)["token"]
        first = call("read_trajectory_frames", token=token)
        with self.assertRaisesRegex(ValueError, "分帧"):
            call("read_structure_source", token=token)
        replacement = self.root / "replacement"
        replacement.write_bytes(data)
        replacement.replace(path)
        with self.assertRaisesRegex(ValueError, "改变"):
            call("read_trajectory_frames", token=token, version=first["version"])
        for broken in (b"plain text", data[:-8] + bytes(8), data + b"invalid second stream"):
            path.write_bytes(broken)
            with self.assertRaisesRegex(ValueError, "gzip"):
                call("read_trajectory_frames", token=token)


if __name__ == "__main__":
    unittest.main()
