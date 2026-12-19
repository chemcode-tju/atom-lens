"""Run two independent Mac stdio receivers against one isolated remote home."""
from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import base64
import json
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest

plugin = Path(__file__).resolve().parents[1] / "plugin"
sys.path.insert(0, str(plugin))
from local_export import online_receivers, prepare_local_snapshot, snapshot_save_status, export_folder


class QueueTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, HOME=str(self.home)))
        self.code = (f"import sys;sys.path.insert(0,{str(plugin)!r});import snapshot_queue;"
                     "snapshot_queue.poll_interval=0.04;snapshot_queue.watch()")
        self.sample = base64.b64encode(b"\x89PNG\r\n\x1a\ntest").decode()

    @staticmethod
    def stop(process: subprocess.Popen) -> None:
        if process.poll() is None:
            process.stdin.close()
            process.wait(timeout=5)
        process.stdin.close()
        process.stdout.close()
        process.stderr.close()

    @staticmethod
    def send(process: subprocess.Popen, packet: dict) -> None:
        process.stdin.write(json.dumps(packet) + "\n")
        process.stdin.flush()

    def read(self, process: subprocess.Popen) -> dict:
        self.assertTrue(select.select([process.stdout], [], [], 5)[0], "Receiver timeout")
        packet = process.stdout.readline()
        self.assertTrue(packet, process.stderr.read() if not packet else "")
        return json.loads(packet)

    def start(self, name: str, tag: str, *, duplicate: bool = False) -> tuple[subprocess.Popen, dict]:
        process = subprocess.Popen([sys.executable, "-I", "-B", "-u", "-c", self.code], text=True,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop, process)
        self.send(process, {"protocol": 2, "receiver": tag*64, "model": name, "pairHash": "a"*64})
        if duplicate:
            self.assertNotEqual(process.wait(timeout=3), 0)
            return process, {}
        hello = self.read(process)
        self.assertEqual(hello["kind"], "ready")
        self.assertEqual(hello["receiver"], tag*64)
        return process, {key:hello[key] for key in ("receiver","session")}

    def stage(self, address: dict, name: str) -> dict:
        return prepare_local_snapshot({**address, "name": name, "data": self.sample, "language": "en"})

    def expect_status(self, ticket: dict, expected: str) -> None:
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if snapshot_save_status(ticket)["status"] == expected:
                return
            time.sleep(0.02)
        self.fail(f"Expected {expected}, got {snapshot_save_status(ticket)}")

    def test_two_macs_same_account_and_acknowledgment_isolation(self) -> None:
        air, a = self.start("MacBook Air", "a")
        mini, m = self.start("Mac mini", "b")
        self.assertEqual(len(online_receivers()), 2)
        self.start("Mac mini", "b", duplicate=True)
        first = self.stage(m, "mini.png")
        arrived = self.read(mini)
        self.assertEqual((arrived["id"], arrived["name"], arrived["language"]), (first["id"], "mini.png", "en"))
        self.assertFalse(select.select([air.stdout], [], [], 0.15)[0])
        self.assertFalse(list((export_folder()/m["receiver"]).glob("*.request")))
        second = self.stage(a, "air.png")
        self.assertEqual(self.read(air)["id"], second["id"])
        self.send(air, {**first, "status": "saved"})
        self.send(mini, {**first, "session": a["session"], "status": "saved"})
        self.expect_status(first, "choosing")
        self.send(mini, {**first, "status": "cancelled"})
        self.send(air, {**second, "status": "saved"})
        self.expect_status(first, "cancelled")
        self.expect_status(second, "saved")
        self.assertFalse(select.select([mini.stdout, air.stdout], [], [], 0.15)[0])

    def test_reconnect_does_not_adopt_stale_requests_or_switch_devices(self) -> None:
        air, _ = self.start("MacBook Air", "a")
        mini, m = self.start("Mac mini", "b")
        first = self.stage(m, "first.png")
        self.assertEqual(self.read(mini)["id"], first["id"])
        pending = self.stage(m, "second.png")
        self.stop(mini)
        self.assertEqual(len(online_receivers()), 1)
        self.expect_status(first,"error")
        self.expect_status(pending,"expired")
        fresh, address = self.start("Mac mini", "b")
        self.assertNotEqual(m["session"],address["session"])
        with self.assertRaisesRegex(ValueError, "重新连接"):
            self.stage(m, "expired.png")
        self.assertFalse(select.select([fresh.stdout,air.stdout], [], [], 0.15)[0])
        third = self.stage(address, "fresh.png")
        self.assertEqual(self.read(fresh)["id"],third["id"])
        self.send(fresh, {**third, "status":"saved"})
        self.expect_status(third,"saved")


if __name__ == "__main__":
    unittest.main()
