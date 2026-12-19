"""Exercise the actual installer and MCP launcher with an isolated Codex registry."""
from __future__ import annotations

# Configuration
legacy_version = "0.13.3"

from contextlib import ExitStack
from pathlib import Path
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from desktop_backend import bootstrap, runtime_bundle
import remote_bootstrap as remote


class RemoteSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        payload = runtime_bundle()
        cls.request = {"bundle": base64.b64encode(payload).decode(), "sha256": hashlib.sha256(payload).hexdigest(),
                       "codex": False}
        cls.version = json.loads((root / "plugin/.codex-plugin/plugin.json").read_text())["version"]

    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        base = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.target = base / "backend"
        self.home = base / "codex"
        self.home.mkdir()
        self.source = self.home / "structure-viewer-source"
        self.cache = remote.cache_directory(self.home, self.version)
        self.old = remote.cache_directory(self.home, legacy_version)
        self.enabled = False
        self.added = []
        self.run_process = subprocess.run
        stack.enter_context(patch.dict(os.environ, HOME=str(base), CODEX_HOME=str(self.home)))
        stack.enter_context(patch.object(remote, "backend_directory", str(self.target)))
        stack.enter_context(patch.object(remote, "find_codex", return_value="test-codex"))
        stack.enter_context(patch.object(subprocess, "run", side_effect=self.run_cli))

    def run_cli(self, command: list[str], **options: object) -> subprocess.CompletedProcess:
        """Model Codex's per-version cache. All other processes run normally."""
        if command[0] != "test-codex":
            return self.run_process(command, **options)
        home = Path(options.get("env", os.environ)["CODEX_HOME"])
        source = home / "structure-viewer-source"
        args = command[1:]
        if args == ["plugin", "list", "--marketplace", "atomic-structure-tools", "--json"]:
            installed = []
            if self.cache.exists() or self.old.exists():
                installed.append({"pluginId": remote.plugin_id, "enabled": self.enabled,
                                  "version": self.version if self.cache.exists() else legacy_version,
                                  "source": {"source": "local", "path": str(source / "plugin")},
                                  "marketplaceSource": {"sourceType": "local", "source": str(source)}})
            result = {"installed": installed}
        elif args == ["plugin", "marketplace", "list", "--json"]:
            result = {"marketplaces": []}
        elif args == ["plugin", "marketplace", "add", str(source)]:
            result = {}
        elif args == ["plugin", "add", remote.plugin_id]:
            self.added.append(home)
            shutil.copytree(source / "plugin", remote.cache_directory(home, self.version))
            result = {}
        else:
            self.fail(f"Unexpected Codex command {args}")
        return subprocess.CompletedProcess(command, 0, json.dumps(result))

    def seed_legacy(self) -> None:
        remote.install(self.request)
        (self.home / "config.toml").write_text("# Keep this profile unchanged\n")
        (self.source / "plugin/.codex-plugin").mkdir(parents=True)
        (self.source / ".structure-viewer-managed").write_text("1")
        manifest = {"version": legacy_version, "name": "structure-viewer", "mcpServers": "./.mcp.json"}
        (self.source / "plugin/.codex-plugin/plugin.json").write_text(json.dumps(manifest))
        shutil.copy2(root / "plugin/.mcp.json", self.source / "plugin")
        (self.source / "plugin/server.py").write_text("# Old running server\n")
        shutil.copytree(self.source / "plugin", self.old)

    def test_canonical_home_supported_without_following_an_external_marketplace(self) -> None:
        self.seed_legacy()
        alias = self.home.parent / "codex alias"
        alias.symlink_to(self.home, target_is_directory=True)
        source = self.home.resolve() / "structure-viewer-source"
        registered = {"source": {"source": "local", "path": str(source / "plugin")},
                      "marketplaceSource": {"sourceType": "local", "source": str(source)}}
        self.assertTrue(remote.managed_registration(alias, registered))
        external = self.home.parent / "other-plugin"
        (source / "plugin").rename(external)
        (source / "plugin").symlink_to(external, target_is_directory=True)
        self.assertFalse(remote.managed_registration(alias, registered))

    def test_automatic_sync_never_bootstraps_a_new_host_or_downgrades_another_mac(self) -> None:
        auto = {**self.request, "managedOnly": True, "refresh": True,
                "release": {"version": "0.0.3", "build": 12}}
        self.assertTrue(remote.install(auto)["skipped"])
        self.assertFalse(self.target.exists())
        remote.install({**self.request, "release": {"version": "0.0.3", "build": 13}})
        result = remote.install(auto)
        self.assertTrue(result["newer"] and result["skipped"])
        self.assertEqual(self.added, [])
        upgraded = remote.install({**auto, "release": {"version": "0.0.4", "build": 0}})
        self.assertFalse(upgraded.get("skipped"))
        self.assertTrue(remote.install(auto)["newer"])

    def test_force_sync_local_and_remote_preserves_disabled_registration(self) -> None:
        self.seed_legacy()
        with patch.object(remote, "reload_live", return_value={"reloaded": 2}) as reload:
            for _ in range(2):
                result = remote.install({**self.request, "managedOnly": True, "refresh": True})
                self.assertEqual(result["codexLive"]["reloaded"], 2)
                self.assertFalse(result["codexEnabled"])
            # Run the same installer as a Mac bundle, without a remote queue wrapper.
            (self.target / ".atom-lens-managed").unlink()
            (self.target / "desktop-release.json").write_text("{}")
            result = remote.sync_local(self.target)
            self.assertTrue(result["codexVerified"])
            self.assertFalse(result["codexEnabled"])
            self.assertEqual(reload.call_count, 3)
        self.assertFalse((self.cache / "snapshot_queue.py").exists())
        self.assertNotIn(self.home, self.added)

    def test_first_install_requires_opt_in(self) -> None:
        self.assertFalse(remote.install(self.request)["codexInstalled"])
        self.assertFalse(self.source.exists())
        self.assertTrue(remote.install({**self.request, "codex": True})["codexVerified"])
        self.assertEqual(self.added, [self.home])

    def test_unchecked_migration_and_idempotent_update_preserve_sessions(self) -> None:
        self.seed_legacy()
        self.assertTrue(remote.check()["codexNeedsLink"])
        old_inode = self.old.stat().st_ino
        result = remote.install(self.request)
        self.assertTrue(result["codexVerified"])
        self.assertFalse(result["codexEnabled"])
        self.assertEqual(result["codexVersion"], self.version)
        self.assertEqual(remote.launch_spec(self.cache)["args"], ["-B", str(self.target / "plugin/server.py")])
        self.assertEqual(self.old.stat().st_ino, old_inode)
        self.assertEqual((self.old / "server.py").read_text(), "# Old running server\n")
        self.assertEqual((self.home / "config.toml").read_text(), "# Keep this profile unchanged\n")
        launcher = self.cache / ".mcp.json"
        inode = launcher.stat().st_ino
        self.assertTrue(remote.install({**self.request, "codex": True})["codexVerified"])
        self.assertEqual(launcher.stat().st_ino, inode)
        self.assertEqual(len(self.added), 1)
        self.assertNotIn(self.home, self.added)

    def test_same_version_repair_in_place(self) -> None:
        self.seed_legacy()
        remote.install(self.request)
        inode = self.cache.stat().st_ino
        launcher = self.cache / ".mcp.json"
        good = launcher.read_bytes()
        shutil.copy2(self.old / ".mcp.json", launcher)
        self.assertTrue(remote.check()["codexNeedsLink"])
        self.assertTrue(remote.install(self.request)["codexVerified"])
        self.assertEqual(self.cache.stat().st_ino, inode)
        self.assertEqual(launcher.read_bytes(), good)
        self.assertFalse(remote.check()["codexNeedsLink"])

    def test_failed_launcher_rolls_back_source_cache_and_backend(self) -> None:
        self.seed_legacy()
        asset = self.target / "plugin/web/scene.js"
        asset.write_text("// Previous release")
        with patch.object(remote, "verify_launcher", side_effect=RuntimeError("invalid server version")):
            with self.assertRaisesRegex(RuntimeError, "invalid server version"):
                remote.install(self.request)
        self.assertEqual(asset.read_text(), "// Previous release")
        self.assertFalse(self.cache.exists())
        self.assertTrue((self.source / "plugin/server.py").exists())
        self.assertEqual(remote.check()["codexVersion"], legacy_version)

    def test_external_and_unreadable_registrations_are_not_overwritten(self) -> None:
        self.seed_legacy()
        with patch.object(remote, "codex_registration", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "无法核实"):
                remote.install(self.request)
        (self.source / ".structure-viewer-managed").unlink()
        self.assertFalse(remote.install(self.request)["codexManaged"])
        with self.assertRaisesRegex(RuntimeError, "其他来源"):
            remote.install({**self.request, "codex": True})
        self.assertEqual(self.added, [])
        self.assertFalse(self.cache.exists())

    def test_bootstrap_does_not_mislabel_a_validation_failure_as_ssh(self) -> None:
        failure = subprocess.CompletedProcess([], 1, "", "ATOM_LENS_ERROR: Codex 插件更新未通过注册和缓存校验\n")
        with patch.object(subprocess, "run", return_value=failure), patch("desktop_backend.ssh_command", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "^Codex 插件更新未通过注册和缓存校验$"):
                bootstrap({"host": "test"})


if __name__ == "__main__":
    unittest.main()
