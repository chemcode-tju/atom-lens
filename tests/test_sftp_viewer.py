"""Exercise the optional no-install path against an actual read-only OpenSSH subsystem."""
from __future__ import annotations

import gzip
import os
from pathlib import Path
import shlex
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from desktop_backend import DesktopSessions, bootstrap
from desktop_profiles import ProfileStore, connection_key
from sftp_viewer import ReadOnlySFTP, checked_path, file_name
from update_sync import target_profiles

server = next((path for path in map(Path, ("/usr/libexec/sftp-server", "/usr/lib/openssh/sftp-server",
                                           "/usr/libexec/openssh/sftp-server")) if path.is_file()), None)


class SFTPSafety(unittest.TestCase):
    def test_unsafe_basename_or_path_is_rejected(self) -> None:
        for name in ("../file", "a/b", "a\\b", ":", "x:stream", "trailing.", "x.svtraj", "nul.xyz", "con", "\n"):
            with self.assertRaises(ValueError, msg=name):
                file_name(name)
        for name in ("relative", "/test/../file", "/archive/abc", "/a/\x00"):
            with self.assertRaises(ValueError, msg=name):
                checked_path(name)
        self.assertEqual(file_name("测试 sample.xyz.gz"), "测试 sample.xyz.gz")

    def test_no_backend_or_plugin_install_on_read_only_connect(self) -> None:
        with tempfile.TemporaryDirectory() as test:
            store = ProfileStore(Path(test) / "profiles.json")
            profile = store.save({"host": "fixture", "sftp": True})
            store.record(profile, connected=True)
            self.assertNotEqual(connection_key(profile), connection_key({**profile, "sftp": False}))
            self.assertNotIn("backendInstalled", store.reconnect_profiles()[0])
            self.assertNotIn(profile["id"], target_profiles(store))
            self.assertTrue(bootstrap(profile, install=True, managed_only=True)["skipped"])


@unittest.skipUnless(server, "Needs a local OpenSSH sftp-server")
class SFTPTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.file = self.home / "合成 water.xyz.gz"
        self.file.write_bytes(gzip.compress((root / "examples/water.xyz").read_bytes()))
        self.profile = {"host": "fixture", "sftp": True}
        cli = self.home / ".subsystem"
        cli.write_text(f"#!/bin/sh\nexec {server} -R -d {shlex.quote(str(self.home))}\n")
        cli.chmod(0o700)
        command = patch("sftp_viewer.ssh_command", side_effect=lambda *args, **kw: [str(cli)])
        self.hop = command.start()
        self.addCleanup(command.stop)

    def test_selective_analysis_read_and_limits(self) -> None:
        sessions = DesktopSessions()
        self.addCleanup(sessions.close)
        local = sessions.identifier
        remote = sessions.connect(self.profile)["session"]
        base = self.home / "example compound"
        (base / "00").mkdir(parents=True)
        (base / "00/POSCAR").write_text("structure")
        (base / "00/CHGCAR").write_text("not requested")
        (base / "neb.dat").write_text("table")
        (base / "00/CONTCAR").symlink_to(self.file)
        (base / "01").symlink_to(self.home, target_is_directory=True)
        stop = threading.Event()
        target = self.home / "analysis"
        names = ["neb.dat", "#/POSCAR", "#/CONTCAR"]
        folder = sessions.analysis_input(remote, str(base), target, names, stop)
        self.assertEqual(sorted(str(p.relative_to(folder)) for p in folder.rglob("*")),
                         ["00", "00/POSCAR", "neb.dat"])
        file = sessions.analysis_input(remote, str(base/"neb.dat"), self.home/"single", [], stop)
        self.assertEqual(file.read_text(), "table")
        with self.assertRaisesRegex(ValueError, "SFTP"):
            sessions.analysis_profile(remote)
        with patch("sftp_viewer.shutil.disk_usage") as usage, self.assertRaisesRegex(ValueError, "free space"):
            usage.return_value.free = 1
            sessions.analysis_input(remote, str(base), self.home/"limit", names, stop)
        stop.set()
        with self.assertRaisesRegex(ValueError, "cancelled"):
            sessions.analysis_input(remote, str(base), self.home/"stop", names, stop)
        sessions.disconnect(remote)
        for identifier in [local, remote]:
            with self.assertRaisesRegex(ValueError, "连接已关闭"):
                sessions.analysis_input(identifier, str(base), self.home/"gone", names, stop)

    def test_list_download_open_frames_and_cleanup(self) -> None:
        with patch("desktop_backend.installation_payload", side_effect=AssertionError("No deployment allowed")):
            self.assertEqual(bootstrap(self.profile), {"sftp": True})
            sessions = DesktopSessions()
            self.addCleanup(sessions.close)
            session = sessions.connect(self.profile)["session"]
            client = sessions.client
            cache = Path(client.cache.name)
            page = sessions.call(session, "atomlens/list-directory", {"path": "~"})
            self.assertEqual([it["name"] for it in page["entries"]], [self.file.name])
            self.assertEqual(page["path"], str(self.home))
            absolute = sessions.call(session, "atomlens/list-directory", {"path": str(self.file), "allowFile": True})
            self.assertEqual(absolute["file"], str(self.file))
            params = {"name": "open_structure_path", "arguments": {"path": str(self.file)}}
            with patch("sftp_viewer.confirm_bytes", 1):
                size = sessions.call(session, "tools/call", params)["structuredContent"]["confirmBytes"]
                self.assertEqual(size, self.file.stat().st_size)
                self.assertFalse(list(cache.iterdir()))
                params["arguments"]["confirmedSize"] = size
                opened = sessions.call(session, "tools/call", params)["structuredContent"]
            self.assertEqual(opened["file"]["path"], str(self.file))
            values = sessions.call(session, "tools/call", {"name": "read_trajectory_frames", "arguments": {
                "token": opened["file"]["token"], "frameLimit": 2}})
            self.assertEqual(values["structuredContent"]["frameCount"], 2)
            self.assertEqual(sessions.connect(self.profile)["session"], session)
            self.assertEqual(self.hop.call_count, 2)
            sessions.disconnect(session)
            self.assertFalse(cache.exists())
            self.assertTrue(self.file.is_file())

    def test_pipelined_binary_transfer_and_empty_directory(self) -> None:
        data = os.urandom(3*1024*1024 + 13)
        (self.home / "blocks.traj").write_bytes(data)
        (self.home / "empty").mkdir()
        source = ReadOnlySFTP(self.profile, interactive=False, timeout=10)
        self.addCleanup(source.close)
        with source.transaction():
            self.assertEqual(source.directory({"path": "~/empty"})["entries"], [])
            target = self.home / "copied"
            source.download(source.realpath("~/blocks.traj"), target, len(data))
            self.assertEqual(target.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
