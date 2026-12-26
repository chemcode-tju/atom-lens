"""Verify desktop update orchestration against a private profile store."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock, patch
import json
import sys
import tempfile
import threading
import time
import unittest

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from desktop_profiles import ProfileStore
from update_sync import UpdateSync, installed_release, target_profiles


class UpdateSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        platform_patch = patch("update_sync.sys.platform", "darwin")
        platform_patch.start()
        self.addCleanup(platform_patch.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = ProfileStore(Path(folder.name) / "servers.json")
        self.hosts = [self.store.save({"host": name}) for name in ("hpc2", "hpc3", "other")]
        self.store.record(self.hosts[0], True)
        self.store.record(self.hosts[1], False, connected=True)
        self.sessions = Mock()
        self.sync = UpdateSync(root, self.store, self.sessions)
        self.sync.release = "0.0.3+12/test"
        self.result = {"runtimeHash": "test", "version": "1.0.0", "codexManaged": True, "codexInstalled": True,
                       "codexSynced": True, "codexVerified": True, "codexLive": {"reloaded": 2},
                       "python": "python3"}

    def wait(self, instance: UpdateSync | None = None) -> dict:
        instance = instance or self.sync
        end = time.monotonic() + 6
        while instance.status()["running"] and time.monotonic() < end:
            time.sleep(0.01)
        self.assertFalse(instance.status()["running"])
        return {row["name"]: row for row in instance.status()["targets"]}

    def test_source_and_unrelated_hosts_are_ignored(self) -> None:
        self.assertFalse(installed_release(root))
        self.store.forget_connection(self.hosts[1]["id"])
        self.assertEqual(set(target_profiles(self.store)), {"local", *(x["id"] for x in self.hosts[:2])})
        with self.assertRaises(ValueError):
            self.sync.start(identifier=self.hosts[2]["id"])
        self.store.save({**self.hosts[0], "host": "renamed"})
        self.assertNotIn(self.hosts[0]["id"], target_profiles(self.store))

    def test_unlabelled_installed_release_syncs_but_previews_and_invalid_revisions_do_not(self) -> None:
        home = self.store.path.parent.resolve()
        contents = home / "Applications/Atom Lens.app/Contents"
        resources = contents / "Resources"
        resources.mkdir(parents=True)
        (contents / "MacOS").mkdir()
        (contents / "MacOS/AtomLens").touch()
        metadata = resources / "desktop-release.json"
        release = {"version": "0.0.4", "build": 0, "preview": None, "target": "macOS-arm64"}
        with patch("update_sync.sys.platform", "darwin"), patch.object(Path, "home", return_value=home), \
                patch("update_sync.runtime_digest", return_value="test"):
            metadata.write_text(json.dumps(release))
            self.assertEqual(installed_release(resources), "0.0.4+0/test")
            for invalid in ({"preview": 1}, {"preview": 0}, {"build": -1}, {"build": False}, {"build": None}):
                metadata.write_text(json.dumps({**release, **invalid}))
                self.assertFalse(installed_release(resources))

    def test_partial_failure_retries_only_incomplete_targets_and_never_installs_others(self) -> None:
        def deploy(profile: dict, *, install: bool, managed_only: bool, integration: str = "") -> dict:
            self.assertTrue(install and managed_only)
            self.assertEqual(integration, "codex" if profile["host"] == "hpc2" else "")
            if profile["host"] == "hpc2":
                raise RuntimeError("SSH: synthetic error")
            return {**self.result, "backendChanged": True, "codexLive": {"legacy": 1, "needsReconnect": True}}

        with patch("update_sync.sync_local", return_value=self.result) as local, \
                patch("update_sync.bootstrap", side_effect=deploy) as remote:
            self.sync.start(automatic=True)
            result = self.wait()
            self.assertEqual({k: v["status"] for k, v in result.items()},
                             {"Local": "verified", "hpc2": "failed", "hpc3": "reconnect"})
            self.sessions.refresh_backend.assert_called_once()
            saved = self.sync.receipts.path.read_text()
            self.assertNotIn("SSH", saved)
            self.assertNotIn("hpc2", saved)
            self.assertEqual(len(json.loads(saved)["completed"]), 2)
            remote.side_effect = None
            remote.return_value = self.result
            remote.reset_mock()
            self.sync.start(automatic=True)
            self.assertEqual(list(self.wait()), ["hpc2"])
            self.assertEqual(remote.call_args.args[0]["host"], "hpc2")
            self.sync.start(automatic=True)
            self.assertFalse(self.wait())
            local.assert_called_once()
            self.assertEqual(remote.call_count, 1)
            self.sync.start(identifier=self.hosts[1]["id"])
            self.assertEqual(list(self.wait()), ["hpc3"])
            self.assertEqual(remote.call_count, 2)

    def test_parallel_launch_and_force_retry_have_one_worker_per_target(self) -> None:
        blocked = threading.Event()
        started = threading.Event()

        def local_job(_: Path) -> dict:
            started.set()
            blocked.wait(timeout=4)
            return self.result

        another = UpdateSync(root, self.store, self.sessions)
        another.release = self.sync.release
        with patch("update_sync.sync_local", side_effect=local_job) as local, \
                patch("update_sync.bootstrap", return_value=self.result) as remote:
            self.sync.start(automatic=True)
            self.assertTrue(started.wait(timeout=2))
            self.assertTrue(self.sync.start()["running"])
            another.start(automatic=True)
            blocked.set()
            self.wait()
            self.wait(another)
            local.assert_called_once()
            self.assertEqual(remote.call_count, 2)
            self.sync.start()
            self.wait()
            self.assertEqual(local.call_count, 2)
            self.assertEqual(remote.call_count, 4)

    def test_incomplete_launcher_verification_is_not_counted_as_success(self) -> None:
        with patch("update_sync.sync_local", return_value={**self.result, "codexVerified": False}):
            self.sync.start(identifier="local")
            self.assertEqual(self.wait()["Local"]["status"], "failed")
            self.assertEqual(self.sync.completed(), set())

    def test_windows_installed_release_syncs_only_remote_servers(self) -> None:
        from contextlib import nullcontext
        install = self.store.path.parent.resolve() / "Atom Lens"
        resources = install / "app/resources/atom-lens"
        resources.mkdir(parents=True)
        (install / "Uninstall.exe").touch()
        (install / "app/AtomLens.exe").touch()
        metadata = resources / "desktop-release.json"
        release = {"version": "0.0.5", "build": 0, "preview": None, "target": "Windows-x64"}
        with patch("update_sync.sys.platform", "win32"), patch("update_sync.runtime_digest", return_value="test"), \
                patch("desktop_profiles.LocalSettingsFile.locked", side_effect=nullcontext):
            metadata.write_text(json.dumps(release))
            self.assertEqual(installed_release(resources), "0.0.5+0/test")
            metadata.write_text(json.dumps({**release, "target": "Windows-arm64"}))
            self.assertEqual(installed_release(resources), "0.0.5+0/test")
            metadata.write_text(json.dumps({**release, "preview": 1}))
            self.assertFalse(installed_release(resources))
            metadata.write_text(json.dumps({**release, "target": "macOS-arm64"}))
            self.assertFalse(installed_release(resources))
            metadata.write_text(json.dumps(release))
            self.assertEqual(set(target_profiles(self.store)), {x["id"] for x in self.hosts[:2]})
            win_sync = UpdateSync(resources, self.store, self.sessions)
            self.assertTrue(win_sync.status()["hasTargets"])
            with patch("update_sync.sync_local") as local, \
                    patch("update_sync.bootstrap", return_value=self.result) as remote:
                win_sync.start(automatic=True)
                result = self.wait(win_sync)
                self.assertEqual(set(result), {"hpc2", "hpc3"})
                local.assert_not_called()
                self.assertEqual(remote.call_count, 2)


if __name__ == "__main__":
    unittest.main()
