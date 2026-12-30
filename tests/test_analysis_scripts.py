"""Executable script interface, consent boundary, six cases and MCP data-only opening."""
from __future__ import annotations

import gzip
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
plugin = root / "plugin"
examples = root / "examples" / "analysis"
sys.path.insert(0, str(root / "native"))
sys.path.insert(0, str(plugin))
from analysis_library import AnalysisLibrary, describe
from atomlens_analysis import Analysis, Lattice, distance
from desktop_worker import directory_page


def trajectory(path: Path, selection: tuple = ()) -> list[dict]:
    """Decode just the synthetic, fixed-cell test data independently of the viewer."""
    contents = iter(path.read_text().splitlines())
    frames = []
    for count in contents:
        header = next(contents)
        cell = [float(v) for v in header.split('"')[1].split()]
        info = {s.split("=")[0]: s.split("=")[1] for s in header.split() if s.startswith("time_fs=")}
        atoms = [next(contents).split() for _ in range(int(count))]
        frames.append(dict(number=len(frames)+1, selection=selection, elements=[v[0] for v in atoms], info=info,
                           cell=[cell[:3], cell[3:6], cell[6:]], pbc=[True, True, False],
                           positions=[[float(n) for n in v[1:4]] for v in atoms]))
    return frames


class ScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.library = AnalysisLibrary(plugin, self.folder / "library", lambda _: True)
        self.addCleanup(self.library.close)
        self.names = {s["analysis_id"]: s["digest"] for s in self.library.call(dict(action="list"))["scripts"]}

    def analyze(self, name: str, path: Path = examples, frames: list | None = None, **params: float) -> dict:
        payload = dict(digest=self.names["examples." + name], path=str(path), count=len(frames or []), parameters=params)
        job = self.library.call(dict(action="begin", **payload))
        for start in range(0, len(frames or []), 37):
            self.library.call(dict(action="append", frames=frames[start:start+37], **job))
        return self.library.call(dict(action="run", **job))

    def test_incomplete_tail_and_electronic_iterations(self) -> None:
        report = self.analyze("ionic-steps", examples / "OUTCAR")
        compressed = self.folder / "OUTCAR.gz"
        compressed.write_bytes(gzip.compress((examples / "OUTCAR").read_bytes()))
        self.assertEqual(self.analyze("ionic-steps", compressed), report)
        energy, force, heatmap = report["plots"]
        self.assertEqual(report["source"], {"kind": "embedded", "count": 8})
        self.assertAlmostEqual(energy["y"][0], -41.4)
        self.assertAlmostEqual(force["y"][0], .8)
        self.assertEqual(heatmap["values"][-8:], force["y"])
        self.assertEqual(heatmap["links"][-8:], list(range(1, 9)))
        self.assertTrue(report["warnings"])
        self.assertIn("forces:R:3", report["frames"][0])
        self.assertNotIn(str(root), json.dumps(report))

    def test_large_force_grid_keeps_exact_peaks_and_step_links(self) -> None:
        from recipes import relaxation

        path = examples / "OUTCAR"
        full, grouped = Analysis("Full", path), Analysis("Grouped", path)
        relaxation.analyze(full)
        with patch.object(relaxation, "map_cells", 40):
            relaxation.analyze(grouped)
        self.assertEqual(grouped.plots[:2], full.plots[:2])
        grid = grouped.plots[2]
        self.assertIn("group", grid["title"])
        self.assertEqual(grid["y"], [.5, 4.5, 8.5, 12.5, 16.5, 17.5])
        self.assertEqual(grid["links"], list(range(1, 9)) * 5)
        for step in range(8):
            values = full.plots[2]["values"][step::8]
            self.assertEqual(grid["values"][step::8], [max(values[i:i+4]) for i in range(0, 17, 4)])

    def test_neb_nonuniform_pbc_and_missing_image(self) -> None:
        report = self.analyze("neb-path", examples / "neb")
        profile = report["plots"][0]
        self.assertEqual(profile["links"], [1, 2, 3, 4, 5])
        self.assertAlmostEqual(max(profile["y"]), .44)
        self.assertAlmostEqual(profile["x"][3] - profile["x"][2], math.hypot(.62, .04))
        self.assertAlmostEqual(float(report["frames"][2].splitlines()[-1].split()[1]), 9.74)
        copy = shutil.copytree(examples / "neb", self.folder / "no-midpoint")
        (copy / "02" / "OSZICAR").unlink()
        with self.assertRaisesRegex(ValueError, "Image 02"):
            self.analyze("neb-path", copy)
        (copy / "02").rename(copy / "missing")
        with self.assertRaisesRegex(ValueError, "consecutive"):
            self.analyze("neb-path", copy)
        self.assertFalse(self.library.jobs)

    def test_neb_table_fallback_and_stale_energy(self) -> None:
        case = shutil.copytree(examples / "neb", self.folder / "numbered")
        reference = self.analyze("neb-path", case)["plots"][0]
        table = case / "neb.dat"
        rows = [f"{i} {x} {y} 0 {i}" for i, (x, y) in enumerate(zip(reference["x"], reference["y"]))]
        table.write_text("\n".join(rows))
        for image in ("00", "04"):
            (case / image / "OSZICAR").unlink()
            (case / image / "CONTCAR").rename(case / image / "POSCAR")
        data = self.analyze("neb-path", case, atom_a=1, atom_b=2)
        self.assertEqual(data["plots"][0]["y"], reference["y"])
        self.assertEqual(data["frameLabels"][2], "NEB 02")
        self.assertAlmostEqual(data["plots"][1]["y"][0], 2.5)
        self.assertEqual(data["plots"][2]["links"], [1, 2, 3, 4, 5])
        self.assertNotIn(" energy=", data["frames"][0])
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.analyze("neb-path", case, atom_a=2, atom_b=2)
        table.write_text("\n".join(rows[:-1]))
        with self.assertRaisesRegex(ValueError, "one energy"):
            self.analyze("neb-path", case)
        rows[2] = "2 1.05 1.59"
        table.write_text("\n".join(rows))
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.analyze("neb-path", case)

    def test_time_alignment_companion_and_restart(self) -> None:
        frames = [dict(number=i+1, info={"time_fs": 10*i}) for i in range(3)]
        path = self.folder / "COLVAR"
        header = "#! FIELDS time a b opes.bias\n"
        samples = "0 1 2 3\n.005 2 3 4\n.010 3 4 5\n.015 4 5 6\n.020 5 6 7\n"
        path.write_text(header + header + samples)
        result = self.analyze("colvar", path, frames, fs_per_unit=1000)
        compressed = self.folder / "COLVAR.gz"
        compressed.write_bytes(gzip.compress(path.read_bytes()))
        self.assertEqual(self.analyze("colvar", compressed, frames, fs_per_unit=1000), result)
        self.assertEqual(result["plots"][0]["y"], [1, 3, 5])
        self.assertEqual(result["plots"][-1]["links"], [1, None, 2, None, 3])
        self.assertEqual(sum(result["plots"][-2]["values"]), 3)
        with self.assertRaisesRegex(ValueError, "Too few"):
            self.analyze("colvar", path, frames)
        path.write_text(header + samples + header + samples)
        with self.assertRaisesRegex(ValueError, "restart"):
            self.analyze("colvar", path, frames)
        trace = self.folder / "trace.csv"
        trace.write_text("time_fs,U_V,electron\n5,-1.1,2\n15,-1.2,3\n25,-1.3,4\n")
        job = self.library.call(dict(action="begin", digest=self.names["examples.electrode-trace"],
                                     path=str(trace), parameters=dict(frame_interval_fs=10, first_time_fs=5),
                                     count=3, stride=2))
        self.library.call(dict(action="append", frames=frames[::2], **job))
        graph = self.library.call(dict(action="run", **job))["plots"][-1]
        self.assertEqual((graph["x"], graph["y"], graph["links"]), ([-1.1, -1.3], [2, 4], [1, 3]))

    def test_water_density_tilted_cell_selection_and_minimum_image(self) -> None:
        cell = [[10, 0, 0], [3, 10, 0], [0, 0, 10]]
        lattice = Lattice(cell)
        self.assertAlmostEqual(lattice.separation([.1, .2, 1], [3.1, 9.8, 1]), .4)
        self.assertAlmostEqual(lattice.separation([0,0,0], [6.37,4.9,0]), math.hypot(3.63,4.9))
        frame = dict(number=1, elements=list("OHHOH"), cell=cell, pbc=[True, True, False],
                     positions=[[.1,.2,1],[3.1,9.25,1],[1,.2,1],[5,5,6],[5,5,7]], selection=[])
        density, number, image = self.analyze("water-density", frames=[frame], bins=10)["plots"]
        self.assertAlmostEqual(sum(number["y"]), .01)
        self.assertAlmostEqual(sum(density["y"]), 18.01528/60.2214076)
        self.assertEqual(image["links"], [1]*10)
        self.assertEqual([refs for refs in number["links"] if refs], [[1]])
        frame["selection"] = [4]
        with self.assertRaisesRegex(ValueError, "No water"):
            self.analyze("water-density", frames=[frame])

    def test_filename_hints_are_optional_and_do_not_grant_directory_access(self) -> None:
        recipe = (plugin / "recipes/relaxation.py").read_text(encoding="utf-8")
        self.assertIn("OUTCAR", describe(recipe)["file_patterns"])
        legacy = "\n".join(line for line in recipe.splitlines() if not line.startswith("file_patterns ="))
        self.assertNotIn("file_patterns", describe(legacy))
        source = legacy + '\nfile_patterns = "OUTCAR *.outcar COLVAR.*"'
        metadata = describe(source)
        self.assertEqual(metadata["file_patterns"], ["OUTCAR", "*.outcar", "COLVAR.*"])
        self.assertNotIn("remote_files", metadata)
        with self.assertRaisesRegex(ValueError, "file_patterns"):
            describe(source.replace('mode = "file"', 'mode = "directory"'))
        for invalid in ("", "*", ".", "..", "*.csv*", "../OUTCAR", "foo/bar", "out?ar", "a" * 101, "x " * 17):
            with self.subTest(pattern=invalid), self.assertRaisesRegex(ValueError, "file_patterns"):
                describe(legacy + f'\nfile_patterns = "{invalid}"')

    def test_remote_manifest_limits(self) -> None:
        source = (plugin / "recipes/neb.py").read_text()
        for name in ("../DATA", "*", "a/b", "#/../POSCAR", "/absolute", "A a"):
            with self.assertRaisesRegex(ValueError, "filenames"):
                describe(source + f'\nremote_files = "{name}"')
        with self.assertRaisesRegex(ValueError, "remote input"):
            self.library.call(dict(action="begin", digest=self.names["examples.neb-path"],
                                   session="closed", path=str(examples/"neb")))

    def test_distribution_duplicates_and_upper_bound(self) -> None:
        frames = trajectory(examples / "interface.extxyz", (1, 1))
        first = self.analyze("xy-occupancy", frames=frames, bins=4)["plots"][0]
        self.assertEqual(max(first["values"]), 242)
        self.assertEqual(first["links"][10], list(range(1, 122)))
        self.assertIsNone(first["links"][0])
        frames = trajectory(examples.parent / "path-sites.extxyz", (37, 41))
        plot = self.analyze("xy-occupancy", frames=frames, bins=10)["plots"][0]
        self.assertEqual(sum(plot["values"]), 122)
        self.assertEqual({n for entry in plot["links"] if entry for n in entry}, set(range(1, 62)))

    def test_tutorial_maps_time_to_original_frames_and_uses_periodic_distance(self) -> None:
        path = examples.parent / "path-sites.extxyz"
        frames = trajectory(path, (37, 39))
        report = self.analyze("co-distance", frames=frames)
        line, = report["plots"]
        self.assertEqual(line["xLabel"], "Time (fs)")
        self.assertEqual(line["x"], list(range(0, 601, 10)))
        self.assertEqual(line["links"], list(range(1, 62)))
        self.assertAlmostEqual(line["y"][28], 5.041649, places=5)
        self.assertAlmostEqual(line["y"][30], 4.72695, places=5)
        closest = line["y"].index(min(line["y"]))
        self.assertEqual(line["links"][closest], 61)
        self.assertAlmostEqual(line["y"][closest], 1.4535)
        frames[30]["info"]["time_fs"] = 280
        job = self.library.call(dict(action="begin", digest=self.names["examples.co-distance"],
                                     first=29, last=33, stride=2, count=61))
        self.library.call(dict(action="append", frames=frames[28:33:2], **job))
        line, = self.library.call(dict(action="run", **job))["plots"]
        self.assertEqual(line["x"], [280, 280, 320])
        self.assertEqual(line["links"], [29, 31, 33])
        frames[1]["info"] = {}
        fallback = self.analyze("co-distance", frames=frames[:3])
        self.assertEqual(fallback["plots"][0]["xLabel"], "Frame")
        self.assertEqual(fallback["plots"][0]["x"], [1, 2, 3])
        self.assertTrue(fallback["warnings"])
        frames[0]["selection"] = (37, 38)
        with self.assertRaisesRegex(ValueError, "two different carbon"):
            self.analyze("co-distance", frames=frames[:1])

    def test_pair_crossing_and_partial_periodicity(self) -> None:
        frames = trajectory(examples.parent / "path-sites.extxyz")
        report = self.analyze("pair-motion", frames=frames, surface_z=4)
        self.assertEqual(report["source"]["kind"], "current")
        self.assertNotIn("frames", report)
        curve, grid, series = report["plots"]
        self.assertGreater(curve["x"][0], 8)
        self.assertLess(curve["x"][-1], 1.5)
        self.assertAlmostEqual(curve["y"][0], 1.9)
        self.assertEqual(series["y"], curve["x"])
        self.assertEqual(sum(grid["values"]), 61)
        frames[0]["positions"][0][2] += 17
        self.assertGreater(distance(frames[0], 1, 2), 17)
        frames[0]["cell"][0][1] = 1
        with self.assertRaisesRegex(ValueError, "axis-aligned"):
            distance(frames[0], 1, 2)

    def test_reconstruction_and_proton_sharing(self) -> None:
        frames = trajectory(examples / "interface.extxyz")
        sites = self.analyze("coordination-map", frames=frames, cutoff=3)["plots"][0]
        self.assertEqual([sites["values"][5*121+i] for i in (0, 60, 120)], [4, 0, 4])
        self.assertEqual(sites["links"][5*121+60], 61)
        transfer, grid = self.analyze("proton-transfer", frames=frames)["plots"]
        self.assertAlmostEqual(transfer["y"][30], .64)
        self.assertAlmostEqual(transfer["y"][90], -.64)
        self.assertEqual(sum(grid["values"]), 121)

    def test_untrusted_inspection_is_static_then_approved_script_persists(self) -> None:
        sentinel = self.folder / "unexpected-execution"
        source = (plugin / "recipes" / "relaxation.py").read_text()
        source = source.replace("examples.ionic-steps", "user.forces").replace("Ionic relaxation", "Force audit")
        source += f"\nPath({str(sentinel)!r}).touch()\n"
        blocked = AnalysisLibrary(plugin, self.library.library, lambda _: False)
        descriptor = blocked.call(dict(action="inspect", source=source))
        install = dict(action="install", source=source, reviewed=True, digest=descriptor["digest"])
        with self.assertRaisesRegex(ValueError, "not added"):
            blocked.call(install)
        with self.assertRaisesRegex(ValueError, "Review"):
            blocked.call({**install, "source": source+"# changed"})
        self.library.call(install)
        self.assertFalse(sentinel.exists())
        restarted = AnalysisLibrary(plugin, self.library.library)
        job = restarted.call(dict(action="begin", digest=descriptor["digest"], path=str(examples / "OUTCAR")))
        result = restarted.call(dict(action="run", **job))
        self.assertEqual(result["title"], "Force audit")
        self.assertTrue(sentinel.exists())
        self.assertEqual(result["provenance"]["digest"], descriptor["digest"])
        restarted.call(dict(action="remove", digest=descriptor["digest"]))
        with self.assertRaises(ValueError):
            restarted.call(dict(action="begin", digest=descriptor["digest"]))

    def test_importable_force_projection_uses_fields_not_filenames(self) -> None:
        source = (examples / "force_components.py").read_text(encoding="utf-8")
        digest = describe(source)["digest"]
        self.library.call(dict(action="install", source=source, digest=digest, reviewed=True))
        job = self.library.call(dict(action="begin", digest=digest, count=9, first=2, last=9, stride=3,
                                     parameters={"normal_z": 2.0}))
        frames = [dict(number=n, fields={"forces": dict(width=3, data=[3.0, 4.0, float(n)])},
                       elements=["H"], selection=[1]) for n in (2, 5, 8)]
        self.library.call(dict(action="append", frames=frames, **job))
        report = self.library.call(dict(action="run", **job))
        self.assertEqual(report["plots"][0]["links"], [2, 5, 8])
        self.assertEqual(report["plots"][0]["y"], [2., 5., 8.])
        self.assertEqual(report["plots"][1]["y"], [5., 5., 5.])
        self.assertEqual(report["provenance"]["stride"], 3)
        self.assertEqual(report["source"], {"kind": "current", "count": 9})

    def test_bounds_cancel_and_transfer(self) -> None:
        digest = self.names["examples.xy-occupancy"]
        with self.assertRaises(ValueError):
            self.library.call(dict(action="begin", count=3, digest=digest, parameters={"bins": 1.25}))
        job = self.library.call(dict(action="begin", count=3, digest=digest))
        scratch = Path(self.library.jobs[job["job"]]["temp"].name)
        with self.assertRaises(ValueError):
            self.library.call(dict(action="append", frames=[{"number": 3}], **job))
        with self.assertRaises(ValueError):
            self.library.call(dict(action="run", **job))
        self.library.call(dict(action="cancel", **job))
        self.assertFalse(scratch.exists())
        with patch("analysis_library.run_timeout", 0):
            with self.assertRaisesRegex(ValueError, "exceeded"):
                self.analyze("neb-path", examples / "neb")
        self.assertFalse(self.library.jobs)
        with self.assertRaises(ValueError):
            describe("print('not a script')")

    def test_plot_validation(self) -> None:
        ctx = Analysis("Demo", self.folder, count=2)
        with self.assertRaises(ValueError):
            ctx.line("Plot", "x", "y", [1], [float("nan")], [1])
        with self.assertRaises(ValueError):
            ctx.heatmap("Plot", "x", "y", "N", [0, 0], [0, 1], [0], [1])
        ctx.line("Plot", "x", "y", [1], [2], [3])
        with self.assertRaisesRegex(ValueError, "Frame link"):
            ctx.result()

    def test_picker_sizes_omit_folders_and_symlinks(self) -> None:
        target = self.folder / "test.xyz"
        target.write_bytes(b"12345")
        (self.folder / "run").mkdir()
        if os.name != "nt":
            (self.folder / "test-link.xyz").symlink_to(target)
        args = {"path": str(self.folder)}
        self.assertTrue(all("size" not in item for item in directory_page(args)["entries"]))
        sizes = {item["name"]: item["size"] for item in directory_page({**args,"includeSizes":True})["entries"]
                 if "size" in item}
        self.assertEqual(sizes, {"test.xyz": 5})

    @unittest.skipUnless(shutil.which("node"), "MCP inspection uses Node.js")
    def test_mcp_inspection_matches_portable_report(self) -> None:
        report = self.analyze("neb-path", examples / "neb")
        path = self.folder / "reaction.lens.json"
        path.write_text(json.dumps(report))
        calls = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                  "clientInfo": {"name": "linked-test", "version": "1"}}},
                 {"method": "notifications/initialized"},
                 {"id": 2, "method": "tools/call", "params": {"name": "inspect_structure",
                  "arguments": {"path": str(path), "frame": 3}}}]
        payload = "".join(json.dumps({"jsonrpc": "2.0", **call}) + "\n" for call in calls)
        response = subprocess.run([sys.executable, "-B", str(plugin / "server.py")], input=payload,
                                  cwd=plugin, text=True, capture_output=True, timeout=30, check=True,
                                  env={**os.environ, "HOME": str(self.folder)})
        reply = json.loads(response.stdout.splitlines()[-1])
        self.assertIn("result", reply, reply.get("error"))
        info = reply["result"]["structuredContent"]["linkedAnalysis"]
        self.assertEqual(info["plots"][0]["frame"], 3)
        self.assertAlmostEqual(info["plots"][0]["points"][0]["y"], 0.44)


if __name__ == "__main__":
    unittest.main()
