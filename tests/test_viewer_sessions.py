"""MCP sessions must not report queued commands as completed work."""
from __future__ import annotations

# Configuration
demo_path = "examples/property-wave.extxyz"

from pathlib import Path
from typing import Any
from unittest.mock import patch
import base64
import os
import shutil
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "plugin"))
from analysis_service import node_runtime, read_part
from path_access import StructurePaths
from viewer_sessions import ViewerSessions, check_args, inactive_seconds, max_tickets

demo = str(root / demo_path)
Data = dict[str, Any]


class ViewerSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.bridge = ViewerSessions(StructurePaths())
        self.key = self.bridge.create()["session"]

    def call(self, name: str, **params: Any) -> Data:
        args = {"session": self.key, **params}
        return self.bridge.call(name, args)["structuredContent"]

    def tick(self, **extra: Any) -> Data:
        return self.call("structure_session_sync", client="client.one", **extra)

    def test_two_phase_apply_and_retransmission(self) -> None:
        queued = self.call("control_structure", scene={"frame": 4})
        ticket = queued["ticket"]
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(self.call("get_structure_state")["connection"], "pending")
        self.assertNotIn("command", self.tick(state={"ready": False}))
        with self.assertRaises(ValueError):
            self.tick(ack={"ticket": ticket})
        first = self.tick(state={"ready": True, "frame": 1})
        self.assertEqual(first["command"], self.tick()["command"])
        self.assertEqual(first["command"]["args"]["scene"], {"frame": 4})
        self.assertEqual(self.call("get_structure_state", ticket=ticket)["status"], "running")
        ack = {"ticket": ticket, "result": {"frame": 4}}
        update = self.tick(state={"ready": True, "frame": 4}, ack=ack)
        self.assertEqual(self.tick(ack=ack), update)
        status = self.call("get_structure_state", ticket=ticket)
        self.assertEqual(status["status"], "applied")
        self.assertEqual(status["result"], {"frame": 4})
        self.assertEqual(status["finishedRevision"], update["revision"])

    def test_revision_guard_before_dispatch_and_during_queue(self) -> None:
        revision = self.tick(state={"ready": True, "frame": 3})["revision"]
        with self.assertRaisesRegex(ValueError, "revision"):
            self.call("control_structure", expectedRevision=0, scene={"frame": 10})
        ticket = self.call("control_structure", expectedRevision=revision, scene={"frame": 10})["ticket"]
        self.assertNotIn("command", self.tick(state={"ready": True, "frame": 5}))
        status = self.call("get_structure_state", ticket=ticket)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["state"]["frame"], 5)

    def test_isolation_close_and_expiry(self) -> None:
        other = self.bridge.create({"mapping": {"color": {"field": "charge"}}})
        self.assertNotEqual(other["session"], self.key)
        self.tick(state={"ready": True})
        with self.assertRaises(ValueError):
            self.call("structure_session_sync", client="client.two")
        with self.assertRaises(ValueError):
            self.call("get_structure_state", ticket=other["ticket"])
        ticket = self.call("render_structure")["ticket"]
        self.tick(close=True)
        state = self.call("get_structure_state", ticket=ticket)
        self.assertEqual((state["connection"], state["status"]), ("closed", "failed"))
        with self.assertRaises(ValueError):
            self.call("render_structure")
        self.bridge.store[self.key].touched -= inactive_seconds + 1
        with self.assertRaisesRegex(ValueError, "expired"):
            self.call("get_structure_state")

    def test_bounded_queue_and_preview(self) -> None:
        tickets = [self.call("render_structure")["ticket"] for _ in range(max_tickets)]
        with self.assertRaisesRegex(ValueError, "full"):
            self.call("render_structure")
        self.tick(state={"ready": True})
        with self.assertRaises(ValueError):
            self.tick(ack={"ticket": tickets[0], "png": "QUJD"})
        png = base64.b64encode(b"\x89PNG\r\n\x1a\npayload").decode()
        for ticket in tickets[:2]:
            self.tick(ack={"ticket": ticket, "png": png, "result": {"width": 100}})
        self.assertTrue(self.call("get_structure_state", ticket=tickets[0])["previewExpired"])
        result = self.bridge.call("get_structure_state", {"session": self.key, "ticket": tickets[1]})
        self.assertEqual(result["content"][1]["data"], png)
        self.call("render_structure")
        with self.assertRaisesRegex(ValueError, "expired"):
            self.call("get_structure_state", ticket=tickets[0])

    def test_references_resolve_to_read_handles(self) -> None:
        self.call("control_structure", scene={"overlays": [{"path": demo, "mode": "translate"}]})
        cmd = self.tick(state={"ready": True})["command"]["args"]
        layer = cmd["scene"]["overlays"][0]
        self.assertNotIn("path", layer)
        self.assertNotIn("path", layer["file"])
        self.assertIn(layer["file"]["token"], self.bridge.paths.files)
        with self.assertRaises(ValueError):
            read_part(self.bridge.paths, {"name": "structure_import", "args": {"path": demo}})

    def test_display_repeat(self) -> None:
        ticket = self.call("control_structure", scene={"repeat": [2, 2, 1]})["ticket"]
        self.assertEqual(self.call("get_structure_state", ticket=ticket)["status"], "queued")

    def test_scene_materials(self) -> None:
        for light in ("porcelain", "alloy", "rim", "ink"):
            scene = {"light": light, "cell": True,
                     "cellStyle": {"width": .12, "color": "#Eca410", "dashed": True},
                     "solvent": {"mode": "gel", "opacity": .24, "sigma": 1.6, "color": "#369fba"}}
            ticket = self.call("control_structure", scene=scene)["ticket"]
            self.assertEqual(self.call("get_structure_state", ticket=ticket)["status"], "queued")

    def test_closed_schema(self) -> None:
        invalid = [
            {"light": "constructor"}, {"cellStyle": {"color": "red"}}, {"cellStyle": {"width": -.01}},
            {"cellStyle": {"color": "#333333\n"}}, {"cellStyle": {"dashed": 1}},
            {"solvent": {"color": "#12345"}}, {"solvent": {"mode": "auto"}},
            {"solvent": {"sigma": 0}}, {"solvent": {"opacity": 1}},
            {"frame": True}, {"frame": 0}, {"frame": 2.5}, {"selection": {"indices": [0]}},
            {"camera": [0] * 9}, {"overlays": [{"frame": 1, "path": demo}]},
            {"repeat": [1, 1]}, {"repeat": [1, 1, 1, 1]}, {"repeat": [0, 1, 1]},
            {"repeat": [1, 13, 1]}, {"repeat": [2.5, 1, 1]}, {"repeat": [True, 1, 1]},
            {"wrap": 0}, {"section": {"normal": [1, 2]}}, {"clearTrails": True, "trails": {}},
            {"surface": {"points": 0}}, {"surface": {"probe": -1}}, {"surface": {}, "clearSurface": True},
            {"trails": {"trailMode": "wrong"}}, {"trails": {"radius": 0}},
            {"mapping": {"color": {"field": "x", "min": float("nan")}}},
            {"mapping": {"vector": {"field": "f", "scale": -1}}}, {"unknown": True}, {},
        ]
        for scene in invalid:
            with self.subTest(scene=scene), self.assertRaises(ValueError):
                self.call("control_structure", scene=scene)
        for target in ({}, {"session": self.key, "path": demo}, {"path": demo, "expectedRevision": 3}):
            with self.subTest(target=target), self.assertRaises(ValueError):
                check_args("inspect_structure", target)
        with self.assertRaises(ValueError):
            self.call("analyze_structure", analysis={"kind": "property"})
        with patch.dict(os.environ, {"STRUCTURE_VIEWER_NODE": "/invalid-missing/node"}):
            with self.assertRaisesRegex(ValueError, "Node.js"):
                node_runtime()


@unittest.skipUnless(shutil.which("node"), "Direct mode needs Node.js")
class DirectQueryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.bridge = ViewerSessions(StructurePaths())

    def query(self, **params: Any) -> Data:
        name = "analyze_structure" if "analysis" in params else "inspect_structure"
        return self.bridge.call(name, {"path": demo, **params})["structuredContent"]

    def test_property_sources_ids_and_vectors(self) -> None:
        data = self.query(fields=["energy", "@frame/energy", "forces", "forces:z"],
                          selection={"ids": ["5", "2"]}, indexAll=True)
        self.assertEqual(data["framesIndexed"], 41)
        self.assertEqual([atom["index"] for atom in data["atoms"]], [5, 2])
        energy, total, forces, force_z = data["atoms"][0]["values"]
        self.assertNotEqual(energy, total)
        self.assertEqual(forces[2], force_z)
        self.assertFalse(self.bridge.store)
        self.assertFalse(self.bridge.paths.files)
        with self.assertRaises(ValueError):
            self.query(fields=["does_not_exist"])

    def test_count_sites_by_category(self) -> None:
        series = self.query(analysis={"kind": "property", "field": "layer", "category": "upper", "last": 3})
        self.assertEqual((series["op"], series["category"]), ("count", "upper"))
        self.assertEqual(series["values"], [30, 30, 30])
        with self.assertRaisesRegex(ValueError, "category"):
            self.query(analysis={"kind": "property", "field": "layer", "op": "max", "category": "upper"})

    def test_pagination_and_units(self) -> None:
        with self.assertRaisesRegex(ValueError, "explicit selection"):
            self.query(analysis={"kind": "property", "field": "energy", "scope": "selected"})
        with self.assertRaisesRegex(ValueError, "explicit selection"):
            self.query(analysis={"kind": "rmsf", "align": "selected"})
        series = self.query(analysis={"kind": "property", "field": "energy", "op": "sum", "step": 2},
                            offset=1, limit=2)
        self.assertEqual(series["stats"]["valid"], 21)
        self.assertEqual(series["frames"], [3, 5])
        self.assertEqual(series["axis"], [.2, .4])
        self.assertEqual((series["axisUnit"], series["unit"]), ("ps", "eV"))
        self.assertAlmostEqual(series["values"][0], -206.689494)
        geometry = self.query(analysis={"kind": "geometry", "first": 2, "last": 4},
                              selection={"indices": [1, 2]})
        self.assertEqual(geometry["samples"], 3)
        self.assertAlmostEqual(geometry["values"][0], 2.51467062446)
        path = self.query(analysis={"kind": "trails", "first": 2, "last": 4}, selection={"indices": [2]})
        self.assertEqual(path["frames"], geometry["frames"])
        self.assertEqual(len(path["paths"][0]), 3)

    def test_path_sites_and_sasa(self) -> None:
        selection = {"indices": [1, 2]}
        track = self.query(selection=selection, analysis={"kind": "trails", "step": 3, "last": 5, "siteElement": "Cu"})
        self.assertEqual(track["frames"], [1, 4, 5])
        self.assertEqual(len(track["sites"][0]), 3)
        self.assertGreaterEqual(track["lengths"][0], track["displacement"][0])
        self.assertNotEqual(track["sites"][0][0]["atom"], 1)
        config = {"probe": 1.4, "points": 960, "environment": "context", "side": "top"}
        single = self.query(frame=3, analysis={"kind": "sasa", **config}, offset=2, limit=3)
        self.assertEqual((single["total"], single["items"][0]["atom"]), (60, 3))
        self.assertGreater(single["area"], 0)
        series = self.query(analysis={"kind": "sasaSeries", "first": 1, "last": 5, "step": 2, **config})
        self.assertEqual(series["unit"], "Å²")
        self.assertEqual(series["frames"], [1, 3, 5])
        self.assertAlmostEqual(single["area"], series["values"][1])
        with self.assertRaises(ValueError):
            self.query(analysis={"kind": "sasa", "first": 2})

    def test_section_coordinates_are_explicit_for_unwrapped_positions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "outside.extxyz"
            path.write_text('3\nLattice="10 0 0 0 10 0 0 0 10" pbc="T T F"\n'
                            'K 21 0 0\nO 1 0 0\nO 4 0 0\n', encoding="utf-8")
            plane = {"normal": [1, 0, 0], "origin": "zero", "width": 0.1, "offset": 1}
            spec = {"kind": "section", "section": plane}
            source = self.query(path=str(path), analysis=spec)
            self.assertEqual((source["coordinateSpace"], source["items"]), ("source", [2]))
            wrapped = self.query(path=str(path), analysis={**spec, "coordinateSpace": "wrapped"})
            self.assertEqual((wrapped["coordinateSpace"], wrapped["items"]), ("wrapped", [1, 2]))
            with self.assertRaisesRegex(ValueError, "mounted"):
                self.query(path=str(path), analysis={**spec, "coordinateSpace": "display"})
            with self.assertRaisesRegex(ValueError, "only for sections"):
                self.query(path=str(path), analysis={"kind": "geometry", "coordinateSpace": "source"})

    def test_bounded_analysis_does_not_index_the_rest_of_the_file(self) -> None:
        initial = self.query(analysis={"kind": "neighbors"})
        self.assertEqual(initial["framesIndexed"], 1)
        self.assertFalse(initial["indexComplete"])
        short = self.query(analysis={"kind": "property", "field": "charge", "last": 4})
        self.assertEqual(short["framesIndexed"], 4)
        self.assertEqual(short["frames"], [1, 2, 3, 4])
        ref = self.query(analysis={"kind": "alignment", "reference": 9})
        self.assertEqual(ref["framesIndexed"], 9)
        self.assertGreater(ref["rmsd"], 0)

    def test_batched_lammps_and_cp2k_keep_native_columns(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dump = Path(directory) / "wave.lammpstrj"
            rows = ["ITEM: UNITS\nreal\n"]
            for index in range(38):
                rows.append(
                    f"ITEM: TIME\n{index * 2.5}\nITEM: TIMESTEP\n{index}\nITEM: NUMBER OF ATOMS\n2\n"
                    "ITEM: BOX BOUNDS pp pp pp\n0 8\n0 8\n0 8\n"
                    f"ITEM: ATOMS id element x y z fx fy fz v_order\n2 O 1 1 1 1 2 3 0\n1 Cu 1 2 3 4 5 {index} {index}\n")
            rows.append("ITEM: TIMESTEP\n38\nITEM: NUMBER OF ATOMS\n2\n")
            dump.write_text("".join(rows), encoding="utf-8")
            forces = self.query(path=str(dump), analysis={"kind": "property", "field": "forces:z"},
                                selection={"ids": ["1"]})
            self.assertEqual(forces["name"], dump.name)
            self.assertEqual(self.query(path=str(dump), limit=1)["name"], dump.name)
            self.assertEqual(forces["values"], list(range(38)))
            self.assertEqual(forces["axis"], [i * 2.5 for i in range(38)])
            self.assertEqual((forces["unit"], forces["axisUnit"]), ("kcal/(mol Å)", "fs"))
            xyz = Path(directory) / "model-pos-1.xyz"
            cell = Path(directory) / "model-1.cell"
            xyz.write_text("".join(f"2\n i = {i}, time = {i}.0\nH 0 0 0\nH 6 0 0\n" for i in range(38)), encoding="utf-8")
            cell.write_text("".join(f"{i} 0 {8+i%2} 0 0 0 10 0 0 0 10 800\n" for i in reversed(range(38))), encoding="utf-8")
            distances = self.query(path=str(xyz), companions=[str(cell)], analysis={"kind": "geometry"},
                                   selection={"indices": [1, 2]})
            self.assertEqual(len(distances["values"]), 38)
            for i, value in enumerate(distances["values"]):
                self.assertAlmostEqual(value, 2 + i % 2, places=10)


if __name__ == "__main__":
    unittest.main()
