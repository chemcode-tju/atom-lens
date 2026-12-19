"""Validate private, explicitly addressed export requests, including stale clients."""
from pathlib import Path
import base64
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin"))
from local_export import (prepare_local_snapshot, export_folder, snapshot_save_status, online_receivers,
                          private_directory, write_private)
from snapshot_queue import cleanup


class LocalExportTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        patch_home = patch.dict(os.environ, HOME=temporary.name)
        patch_home.start()
        self.addCleanup(patch_home.stop)
        self.identity = {"protocol": 2, "model": "Mac mini", "receiver": "a"*64, "pairHash": "e"*64, "session": "b"*32}
        self.folder = private_directory(export_folder(create=True)/self.identity["receiver"], create=True)
        write_private(self.folder/"online.json", json.dumps(self.identity))
        self.arguments = {"name": "构型.png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\ntest").decode(),
                          "receiver": self.identity["receiver"], "session": self.identity["session"]}

    def test_stage_and_expire_only_addressed_files(self) -> None:
        first = prepare_local_snapshot(self.arguments)
        target = self.folder / f"{first['session']}.{first['id']}.request"
        self.assertEqual(json.loads(target.read_text()), {**self.arguments, **first, "language": "zh-CN"})
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(snapshot_save_status(first)["status"], "pending")
        os.utime(target, (time.time() - 1000,) * 2)
        unrelated = self.folder / "keep.request"
        unrelated.write_text("keep")
        os.utime(unrelated, (time.time() - 90000,) * 2)
        cleanup(self.folder, first["session"])
        self.assertEqual(snapshot_save_status(first)["status"], "expired")
        self.assertFalse(target.exists())
        self.assertTrue(unrelated.exists())

    def test_legacy_or_offline_cannot_receive(self) -> None:
        legacy = self.home / ".cache/structure-viewer/exports"
        legacy.mkdir()
        (legacy / "helper-heartbeat").touch()
        with self.assertRaisesRegex(ValueError, "配对"):
            prepare_local_snapshot({k: self.arguments[k] for k in ("name","data")})
        self.assertEqual(len(online_receivers()), 1)
        first = prepare_local_snapshot(self.arguments)
        os.utime(self.folder/"online.json", (time.time()-60,)*2)
        self.assertEqual(online_receivers(), [])
        self.assertEqual(snapshot_save_status(first)["status"], "disconnected")
        with self.assertRaisesRegex(ValueError, "离线"):
            prepare_local_snapshot(self.arguments)
        self.assertFalse(list(legacy.glob("*.request")))

    def test_bad_routes_shared_dirs_and_links_fail_closed(self) -> None:
        for field, value in [("session","../x"),("receiver","../../bad"),("session","c"*32),("receiver",None)]:
            with self.assertRaises(ValueError):
                prepare_local_snapshot(dict(self.arguments, **{field:value}))
        self.folder.chmod(0o755)
        self.assertEqual(online_receivers(), [])
        with self.assertRaises(ValueError):
            prepare_local_snapshot(self.arguments)
        self.folder.chmod(0o700)
        (self.folder/"online.json").unlink()
        victim = self.home/"victim"
        write_private(victim,json.dumps(self.identity))
        (self.folder/"online.json").symlink_to(victim)
        self.assertEqual(online_receivers(), [])
        with self.assertRaises(ValueError):
            prepare_local_snapshot(self.arguments)
        self.assertEqual(json.loads(victim.read_text()),self.identity)

    def test_reject_invalid_name_and_content(self) -> None:
        for arguments in [
            {"name": "../image.png", "data": ""}, {"name": None, "data": ""},
            {"name": "image.png", "data": "not-base64"},
            {"name": "image.pdf", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()},
        ]:
            with self.subTest(arguments=arguments["name"]), self.assertRaises(ValueError):
                prepare_local_snapshot(arguments)


if __name__ == "__main__":
    unittest.main()
