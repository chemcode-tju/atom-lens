"""DeepSeek Harness profile isolation, guarded YAML merges and stdio queries."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
import remote_bootstrap
from desktop_backend import bootstrap
from desktop_profiles import local_plugins, normalize_profile
from remote_bootstrap import harness_block, harness_merge, save_harness_patch


class HarnessProfile(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="Lens 多语言 ")
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.base = self.home / "Harness home"
        self.env = patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), DSH_HOME=str(self.base))
        self.env.start()
        self.addCleanup(self.env.stop)

    def profile(self, name: str, content: str = "# existing settings\n[]\n") -> Path:
        dest = self.base / f"profiles/{name}/cordis.patch.yml"
        dest.parent.mkdir(parents=True)
        dest.write_text(content, encoding="utf-8")
        return dest

    def runtime(self, profile: Path) -> Path:
        """Find the installed files using exactly the path passed to Harness."""
        entry = next(line.strip()[2:] for line in profile.read_text(encoding="utf-8").splitlines()
                     if line.strip().startswith("- {") and "mcp-atom-lens" in line)
        return Path(json.loads(entry)["config"]["args"][-1]).parents[1]

    def test_detection_reports_uninitialized_profile_without_writing(self) -> None:
        self.assertEqual(bootstrap({}, integration="deepseek", local=True)["dshProfiles"], [])
        with self.assertRaisesRegex(RuntimeError, "DSH_HOME"):
            bootstrap({}, install=True, integration="deepseek", local=True)
        self.assertFalse(self.base.exists())
        self.profile("desktop")
        self.profile("acp")
        info = bootstrap({}, integration="deepseek", local=True)
        self.assertEqual(info["dshProfile"], "desktop")
        self.assertEqual(info["dshProfiles"], ["desktop", "acp"])
        self.assertFalse(info["pluginInstalled"])
        self.assertFalse((self.home / ".local").exists())

    def test_paths_and_profile_identifiers(self) -> None:
        self.assertEqual(local_plugins({"dshProfile": "acp", "dshHome": str(self.base)})["dshHome"], str(self.base))
        chosen = normalize_profile({"host": "fixture", "dshPath": "~/bin/dsh", "dshProfile": "web",
                                    "dshPython": "/env/python", "dshHome": "~/.dsh2"})
        self.assertEqual(chosen["python"], "python3")
        self.assertEqual(chosen["dshHome"], "~/.dsh2")
        for name in ["../desktop", "../../x", "archive", "web/test", "web;cmd", "a b", "x"*65, ".secret"]:
            with self.assertRaises(ValueError):
                normalize_profile({"host": "fixture", "dshProfile": name})
            with self.assertRaises(ValueError):
                local_plugins({"dshProfile": name})

    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_custom_profiles_are_discovered_without_touching_other_agents(self) -> None:
        custom = self.profile("lab-project-acp-2026")
        other = self.profile("personal")
        self.profile(".hidden")
        if os.name == "posix":
            (custom.parent.parent / "external").symlink_to(other.parent, target_is_directory=True)
        state = bootstrap({}, install=True, integration="deepseek", local=True)
        self.assertEqual(state["dshProfiles"], [custom.parent.name, other.parent.name])
        self.assertTrue(state["chooseProfile"])
        self.assertFalse((self.home / ".local").exists())
        chosen = {"dshProfile": custom.parent.name}
        updated = bootstrap(chosen, install=True, integration="deepseek", local=True)
        self.assertTrue(updated["registered"])
        self.assertNotIn(b"atom-lens", other.read_bytes())
        self.assertEqual(custom.read_bytes().count(b"mcp-atom-lens"), 1)

    def test_edit_only_the_managed_entry_and_preserve_newlines(self) -> None:
        block, _ = harness_block(self.base, "/usr/local/bin/node")
        for empty, expected in [(b"# default: []\r\n[]\r\n", b"# default: []\r\n\r\n"),
                                (b"# example: [ ]\n[ ] # hello", b"# example: [ ]\n# hello\n")]:
            merged, managed = harness_merge(empty, block)
            self.assertFalse(managed)
            self.assertTrue(merged.startswith(expected))
            self.assertEqual(harness_merge(merged, block), (merged, True))
        existing = b"\xef\xbb\xbf# settings\r\n- id: custom\r\n  disabled: !!js 'false'\r\n"
        first, managed = harness_merge(existing, block)
        self.assertFalse(managed)
        self.assertTrue(first.startswith(existing))
        self.assertNotIn(b"\n", first.replace(b"\r\n", b""))
        self.assertEqual(harness_merge(first, block), (first, True))
        second, _ = harness_block(self.home / "New location", "/opt/bin/node")
        updated, managed = harness_merge(first + b"- id: another\r\n", second)
        self.assertTrue(managed)
        self.assertTrue(updated.startswith(existing))
        self.assertTrue(updated.endswith(b"- id: another\r\n"))
        self.assertEqual(updated.count(b"mcp-atom-lens"), 1)
        self.assertNotIn(b"/usr/local/bin/node", updated)
        self.assertIn(b"/opt/bin/node", updated)
        self.assertIn(b"New location", updated)

    def test_unowned_configs_and_changed_files_survive(self) -> None:
        block, _ = harness_block(self.base, "/usr/bin/node")
        for data in (b"[{id: other}]", b"not: a list", b"  not: a list", b"  [{id: other}]",
                     b"    - id: other\n  - id: broken", b"- id: mcp-atom-lens",
                     b'- insert:\n  - config: {"serverName": "atom_lens"}', block.replace("stdio", "http").encode(),
                     (block + block).encode(), block.split("# Atom Lens MCP end")[0].encode()):
            with self.assertRaises(ValueError):
                harness_merge(data, block)
        another = self.profile("web")
        with self.assertRaises(ValueError):
            save_harness_patch(another, b"outdated snapshot", b"new")
        self.assertIn("existing settings", another.read_text())

    def test_indented_yaml_profiles_remain_one_sequence(self) -> None:
        block, _ = harness_block(self.base, "/usr/bin/node")
        for raw in [b"  []\n", b"    [ ] # comment\n", b"\xef\xbb\xbf# default: []\r\n  []\r\n"]:
            result, _ = harness_merge(raw, block)
            active = [row for row in result.decode("utf-8-sig").splitlines()
                      if row.strip() and not row.lstrip().startswith("#")]
            self.assertEqual(len(active), 2)
            self.assertEqual(active[0], "- insert:")
            self.assertEqual(harness_merge(result, block), (result, True))
        raw = b"  - id: atom-lens-other\r\n    config: {unrelated: true}\r\n"
        result, _ = harness_merge(raw, block)
        self.assertTrue(result.startswith(raw))
        self.assertIn(b"\r\n  - insert:\r\n      - {", result)
        self.assertEqual(harness_merge(result, block), (result, True))
        next_block, _ = harness_block(self.base / "updated", "/opt/bin/node")
        changed, _ = harness_merge(result, next_block)
        self.assertTrue(changed.startswith(raw))
        self.assertEqual(changed.count(b"mcp-atom-lens"), 1)
        self.assertEqual(harness_merge(changed, next_block), (changed, True))

    @unittest.skipUnless(os.name == "posix", "POSIX executable bit")
    def test_nonexecutable_dsh_override_does_not_report_ready(self) -> None:
        self.profile("desktop")
        fake = self.home / "not executable"
        fake.write_text("test", encoding="utf-8")
        state = bootstrap({"dshPath": str(fake)}, local=True, integration="deepseek")
        self.assertEqual(state["dshStatus"], "incomplete")
        self.assertFalse(state["registered"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for direct analysis")
    def test_local_install_repeat_and_restricted_stdio(self) -> None:
        web = self.profile("web")
        desktop = self.profile("desktop", "# A user setting\n- id: retained\n  disabled: true\n")
        original = desktop.read_bytes()
        for _ in range(2):
            info = bootstrap({}, install=True, integration="deepseek", local=True)
            self.assertTrue(info["pluginVerified"] and info["registered"])
            self.assertEqual(info["dshProfile"], "desktop")
        self.assertTrue(desktop.read_bytes().startswith(original))
        self.assertEqual(desktop.read_bytes().count(b"mcp-atom-lens"), 1)
        self.assertNotIn(b"atom-lens", web.read_bytes())
        self.assertFalse((self.home / ".codex").exists())
        self.assertFalse((self.home / ".gemini").exists())
        self.assertFalse(bootstrap({}, integration="deepseek", local=True)["runtimeUpdateAvailable"])
        web_ui = self.runtime(desktop) / "plugin/web/app.js"
        web_ui.write_bytes(web_ui.read_bytes() + b"\n// different preview\n")
        self.assertTrue(bootstrap({}, integration="deepseek", local=True)["runtimeUpdateAvailable"])
        bootstrap({}, install=True, integration="deepseek", local=True)
        self.assertEqual(web_ui.read_bytes(), (root / "plugin/web/app.js").read_bytes())
        row = next(line for line in desktop.read_text(encoding="utf-8").splitlines() if line.startswith("    - {"))
        launch = json.loads(row[6:])["config"]
        example = str(root / "examples/water.xyz")
        queries = [("initialize", {}), ("tools/list", {}),
                   ("tools/call", {"name": "inspect_structure", "arguments": {"path": example}}),
                   ("tools/call", {"name": "analyze_structure", "arguments": {"path": example,
                    "selection": {"indices": [1, 2]}, "analysis": {"kind": "geometry"}}}),
                   ("tools/call", {"name": "inspect_structure", "arguments": {"session": "unauthorized"}}),
                   ("tools/call", {"name": "list_shared_structures", "arguments": {}}),
                   ("tools/call", {"name": "save_structure_snapshot", "arguments": {}}),
                   ("tools/call", {"name": "inspect_structure", "arguments": {"path": "relative.xyz"}}),
                   ("resources/list", {})]
        result = subprocess.run([launch["command"], *launch["args"]], check=True, timeout=25, capture_output=True,
                                encoding="utf-8", env={**os.environ, **launch["env"]},
                                input="".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
                                              + "\n" for i, (method, params) in enumerate(queries)))
        items = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(items), len(queries))
        self.assertEqual(items[0]["result"]["capabilities"], {"tools": {}})
        tools = items[1]["result"]["tools"]
        self.assertEqual({item["name"] for item in tools}, {"inspect_structure", "analyze_structure"})
        for item in tools:
            self.assertIn("path", item["inputSchema"]["required"])
            self.assertNotIn("session", item["inputSchema"]["properties"])
            self.assertTrue(item["annotations"]["readOnlyHint"])
        self.assertEqual(items[2]["result"]["structuredContent"]["atomCount"], 3)
        self.assertEqual(items[2]["result"]["structuredContent"]["totalFrames"], 2)
        self.assertEqual(items[3]["result"]["structuredContent"]["samples"], 2)
        self.assertEqual(items[3]["result"]["structuredContent"]["frames"], [1, 2])
        self.assertAlmostEqual(items[3]["result"]["structuredContent"]["values"][1], .93744333162)
        self.assertTrue(all("error" in item for item in items[4:]))

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for direct analysis")
    def test_same_profile_name_in_two_homes_is_isolated(self) -> None:
        active = self.profile("acp")
        other = self.home / ".dsh/profiles/acp/cordis.patch.yml"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"  [] # defaults\n")
        bootstrap({}, local=True, integration="deepseek", install=True)
        first = self.runtime(active)
        custom = first / "integration-test-marker"
        custom.write_text("isolated", encoding="utf-8")
        default = {"dshHome": str(self.home / ".dsh"), "dshProfile": "acp"}
        bootstrap(default, local=True, integration="deepseek", install=True)
        second = self.runtime(other)
        self.assertNotEqual(first, second)
        self.assertEqual(second, self.home / ".local/share/atom-lens/deepseek/acp")
        self.assertTrue(custom.exists())
        self.assertFalse((second / custom.name).exists())
        self.assertTrue(bootstrap(default, local=True, integration="deepseek")["registered"])
        self.assertTrue(bootstrap({}, local=True, integration="deepseek")["registered"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for direct analysis")
    def test_self_test_and_late_profile_changes_leave_prior_runtime_available(self) -> None:
        profile = self.profile("desktop")
        bootstrap({}, local=True, integration="deepseek", install=True)
        target = self.runtime(profile)
        original = profile.read_bytes()
        marker = target / "previous-installation"
        marker.write_bytes(b"keep")
        request = {"action": "install", "dshProfile": "desktop"}
        installer = remote_bootstrap.load_installer(root)
        with patch.object(remote_bootstrap, "load_installer", return_value=installer):
            with patch.object(installer, "check_server", side_effect=RuntimeError("self-test failed")) as check:
                with self.assertRaisesRegex(RuntimeError, "self-test failed"):
                    remote_bootstrap.deepseek(request, root)
                self.assertNotEqual(check.call_args.args[0], target)
            self.assertEqual(marker.read_bytes(), b"keep")
            self.assertEqual(profile.read_bytes(), original)
            # A settings edit between validation and commit must win.
            changed = original + b"# edited while install was running\n"
            with patch.object(installer, "check_server", side_effect=lambda *_a, **_kw: profile.write_bytes(changed)):
                with self.assertRaisesRegex(ValueError, "配置"):
                    remote_bootstrap.deepseek(request, root)
            self.assertEqual(profile.read_bytes(), changed)
            self.assertEqual(marker.read_bytes(), b"keep")
            self.assertFalse(list(target.parent.glob(".install-*")))
        self.assertTrue(bootstrap({}, local=True, integration="deepseek", install=True)["pluginVerified"])
        self.assertEqual(profile.read_bytes(), changed)

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for direct analysis")
    def test_settings_write_failure_restores_runtime_and_cleans_private_copy(self) -> None:
        """Exercise a real promotion followed by an I/O error writing the client settings."""
        profile = self.profile("desktop")
        bootstrap({}, local=True, integration="deepseek", install=True)
        target = self.runtime(profile)
        marker = target / "original-runtime"
        marker.write_text("keep", encoding="utf-8")
        before = b"# reinitialized by client\n  []\n"
        profile.write_bytes(before)

        def fail_write(descriptor: int) -> None:
            self.assertFalse(marker.exists())
            self.assertTrue((target / "plugin/server.py").is_file())
            raise OSError("disk write failed")

        with patch.object(remote_bootstrap.os, "fsync", side_effect=fail_write):
            with self.assertRaisesRegex(OSError, "disk write failed"):
                remote_bootstrap.deepseek({"action": "install", "dshProfile": "desktop"}, root)
        self.assertEqual(profile.read_bytes(), before)
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
        self.assertEqual(list(profile.parent.iterdir()), [profile])
        self.assertFalse(list(target.parent.glob(".install-*")))
        self.assertTrue(bootstrap({}, local=True, integration="deepseek", install=True)["pluginVerified"])
        self.assertEqual(self.runtime(profile), target)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(shutil.which("node"), "Node.js is needed for direct analysis")
    def test_missing_manifest_is_repaired_and_newer_runtime_cannot_be_downgraded(self) -> None:
        profile = self.profile("acp")
        initial = bootstrap({}, local=True, integration="deepseek", install=True)
        manifest = self.runtime(profile) / "plugin.json"
        manifest.unlink()
        changed = bootstrap({}, local=True, integration="deepseek")
        self.assertTrue(changed["runtimeUpdateAvailable"])
        self.assertFalse(changed["pluginInstalled"])
        restored = bootstrap({}, local=True, integration="deepseek", install=True)
        self.assertEqual(restored["pluginVersion"], initial["pluginVersion"])
        installer = remote_bootstrap.load_installer(root)
        prepare = installer.prepare_runtime

        def newer_release(source: Path, destination: Path, package: dict) -> None:
            prepare(source, destination, package)
            manifest.write_text('{"version":"99.9.8"}', encoding="utf-8")

        with patch.object(remote_bootstrap, "load_installer", return_value=installer), \
                patch.object(installer, "prepare_runtime", side_effect=newer_release):
            with self.assertRaisesRegex(ValueError, "未降级"):
                remote_bootstrap.deepseek({"action": "install", "dshProfile": "acp"}, root)
        self.assertEqual(json.loads(manifest.read_text())["version"], "99.9.8")

    @unittest.skipUnless(shutil.which("node") and os.name == "posix", "SSH test requires Node.js and POSIX sh")
    def test_transport_requires_explicit_profile_for_multiple_remote_agents(self) -> None:
        web = self.profile("web")
        acp = self.profile("acp")
        target = {"host": "fixture", "python": sys.executable}
        with patch("desktop_backend.ssh_command", return_value=["/bin/sh", "-c"]):
            status = bootstrap(target, integration="deepseek")
            self.assertEqual(status["dshStatus"], "incomplete")
            choices = bootstrap(target, install=True, integration="deepseek")
            self.assertTrue(choices["chooseProfile"])
            self.assertEqual(set(choices["dshProfiles"]), {"web", "acp"})
            self.assertFalse(choices["registered"])
            self.assertFalse((self.home / ".local").exists())
            info = bootstrap({**target, "dshProfile": "acp"}, install=True, integration="deepseek")
        self.assertTrue(info["pluginVerified"])
        self.assertNotIn(b"atom-lens", web.read_bytes())
        self.assertIn(b"mcp-atom-lens", acp.read_bytes())
        self.assertFalse((self.home / ".local/share/atom-lens/viewer").exists())


if __name__ == "__main__":
    unittest.main()
