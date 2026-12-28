"""A mismatched CP2K cell must not produce a plausible distance through MCP."""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

plugin = Path(__file__).resolve().parents[1] / "plugin"


def analyze(request_id: int, trajectory: Path, cell: Path) -> dict:
    arguments = {"path": str(trajectory), "companions": [str(cell)],
                 "analysis": {"kind": "geometry", "pairs": [[1, 2]]}}
    return {"id": request_id, "method": "tools/call",
            "params": {"name": "analyze_structure", "arguments": arguments}}


@unittest.skipUnless(shutil.which("node"), "Direct analysis needs Node.js")
class PairedCellProtocolTests(unittest.TestCase):
    def test_reject_late_conflict_then_recover_on_the_same_stream(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            trajectory = root / "表面 片段.extxyz.gz"
            first = '2\nLattice="4 0 0 0 7 0 0 0 12" i=125 time_ps=0.125\nCu 0.1 0 0\nO 3.9 0 0\n'
            second = '2\nLattice="5 0 0 0 7 0 0 0 12" i=250 time_ps=0.25\nCu 0.1 0 0\nO 3.9 0 0\n'
            trajectory.write_bytes(gzip.compress((first + second).encode()))
            valid, conflict = root / "valid.cell", root / "wrong.cell"
            rows = "250 0 5 0 0 0 7 0 0 0 12 420\n125 0 4 0 0 0 7 0 0 0 12 336\n"
            valid.write_text(rows, encoding="utf-8")
            conflict.write_text(rows.replace("250 0 5", "250 0 8"), encoding="utf-8")
            requests = [
                {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25",
                 "capabilities": {}, "clientInfo": {"name": "cell-test", "version": "1"}}},
                {"method": "notifications/initialized"},
                analyze(2, trajectory, conflict),
                analyze(3, trajectory, valid),
            ]
            lines = "".join(json.dumps({"jsonrpc": "2.0", **item}) + "\n" for item in requests)
            for client in ("codex", "antigravity", "deepseek"):
                with self.subTest(client=client):
                    env = {**os.environ, "ATOM_LENS_CLIENT": client, "PYTHONUTF8": "1",
                           "HOME": str(root), "USERPROFILE": str(root)}
                    process = subprocess.run([sys.executable, "-B", str(plugin / "server.py")],
                                             cwd=plugin, env=env, input=lines, encoding="utf-8",
                                             capture_output=True, check=True, timeout=30)
                    replies = [json.loads(line) for line in process.stdout.splitlines()]
                    self.assertEqual([reply["id"] for reply in replies], [1, 2, 3])
                    self.assertIn("conflicts with CP2K CELL at step 250", replies[1]["error"]["message"])
                    result = replies[2]["result"]["structuredContent"]
                    self.assertEqual(result["axis"], [0.125, 0.25])
                    self.assertEqual(result["axisUnit"], "ps")
                    self.assertEqual(len(result["values"]), 2)
                    self.assertAlmostEqual(result["values"][0], 0.2)
                    self.assertAlmostEqual(result["values"][1], 1.2)


if __name__ == "__main__":
    unittest.main()
