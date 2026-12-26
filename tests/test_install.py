"""Exercise runtime packaging and failed updates without changing the user's Codex."""
from pathlib import Path
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("viewer_installer", root / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def test_deepseek_self_check_requires_correct_geometry_and_both_frames(self) -> None:
        series = {"unit": "Å", "frames": [1, 2], "values": [0.91092944293, 0.93744333162]}
        tools = [{"name": "inspect_structure"}, {"name": "analyze_structure"}]
        preview = {"elements": {"H": 2, "O": 1}, "totalFrames": 2}
        replies = [{"id": 1, "result": {}}, {"id": 2, "result": {"tools": tools}},
                   {"id": 3, "result": {"structuredContent": preview}},
                   {"id": 4, "result": {"structuredContent": series}}]
        self.assertTrue(installer.water_check_passed(replies))
        for broken in [{"unit": "nm"}, {"frames": [2, 1]}, {"values": [0, 0]}, {"values": [1, None]}]:
            with patch.dict(series, broken):
                self.assertFalse(installer.water_check_passed(replies))
        with patch.dict(preview, {"totalFrames": None}):
            self.assertFalse(installer.water_check_passed(replies))
        self.assertFalse(installer.water_check_passed(replies[:3]))

    def test_remote_helper_follows_managed_backend(self) -> None:
        with tempfile.TemporaryDirectory(prefix="Backend '") as directory:
            sys.path.insert(0, str(root / "native"))
            self.addCleanup(sys.path.remove, str(root / "native"))
            from broker import auto_queue
            home = Path(directory)
            source = home / ".local/share/atom-lens/backend"
            (source / "plugin").mkdir(parents=True)
            (source / ".atom-lens-managed").touch()
            shutil.copytree(root / ".agents/plugins", source / ".agents/plugins")
            shutil.copytree(root / "plugin/.codex-plugin", source / "plugin/.codex-plugin")
            shutil.copy2(root / "plugin/.mcp.json", source / "plugin/.mcp.json")
            cache = home / "staged"
            installer.prepare_package(source, cache, Path(sys.executable), shared_runtime=True)
            self.assertFalse((cache / "plugin/snapshot_queue.py").exists())
            installed = home / ".codex/plugins/cache/atomic-structure-tools/structure-viewer/1.0.0"
            shutil.copytree(cache / "plugin", installed)
            for revision in ("initial", "updated"):
                queue = source / "plugin/snapshot_queue.py"
                queue.write_text(f'protocol = 2\ndef watch() -> None:\n    print("{revision}")\n')
                result = subprocess.run([sys.executable, "-B", "-c", auto_queue], cwd=home,
                                        env={**os.environ, "HOME": str(home), "CODEX_HOME": str(home / ".codex")},
                                        capture_output=True, text=True, check=True, timeout=5)
                self.assertEqual(result.stdout.strip(), revision)

    def test_cached_registration_follows_app_replacement(self) -> None:
        """An unchanged Codex cache must serve the newly installed widget and backend."""
        with tempfile.TemporaryDirectory(prefix="Atom Lens '") as directory:
            folder = Path(directory)
            resources = folder / "Atom Lens.app/Contents/Resources"
            shutil.copytree(root / "plugin", resources / "plugin",
                            ignore=shutil.ignore_patterns("archive", "__pycache__"))
            shutil.copytree(root / ".agents/plugins", resources / ".agents/plugins")
            home = folder / "home"
            with patch.object(installer, "register_plugin"):
                target = installer.install(resources, Path("codex"), home, Path(sys.executable),
                                           shared_runtime=True)
            cache = folder / "cache"
            shutil.copytree(target / "plugin", cache)
            self.assertFalse((cache / "web").exists())
            self.assertFalse((cache / "server.py").exists())
            config = json.loads((cache / ".mcp.json").read_text())["mcpServers"]["structure-viewer"]

            def read_widget() -> tuple[str, str]:
                requests = [
                    {"id": 1, "jsonrpc": "2.0", "method": "initialize", "params": {}},
                    {"id": 2, "jsonrpc": "2.0", "method": "resources/read",
                     "params": {"uri": "ui://structure-viewer/editor.html"}},
                ]
                result = subprocess.run([config["command"], *config["args"]], cwd=cache / config["cwd"],
                                        env={**os.environ, **config["env"]}, capture_output=True, text=True,
                                        input="".join(json.dumps(item) + "\n" for item in requests),
                                        check=True, timeout=30)
                info, resource = [json.loads(line)["result"] for line in result.stdout.splitlines()]
                return info["serverInfo"]["version"], resource["contents"][0]["text"]

            version, original = read_widget()
            self.assertIn('id="lighting"', original)
            self.assertIn(f'version: "{version}"', original)
            updated = folder / "replacement"
            shutil.copytree(resources, updated)
            manifest = updated / "plugin/.codex-plugin/plugin.json"
            manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "version": "9.8.7"}))
            page = updated / "plugin/web/index.html"
            page.write_text(page.read_text() + "<!-- next build -->")
            resources.rename(folder / "old")
            updated.rename(resources)
            next_version, widget = read_widget()
            self.assertEqual(next_version, "9.8.7")
            self.assertIn('version: "9.8.7"', widget)
            self.assertTrue(widget.endswith("<!-- next build -->"))

    def test_staged_package_runs_without_source_or_path_python(self) -> None:
        original = (root / "plugin/.mcp.json").read_bytes()
        with tempfile.TemporaryDirectory(prefix="atom lens '") as directory:
            folder = Path(directory)
            python = folder / "selected python"
            python.symlink_to(sys.executable)
            staged = folder / "package"
            with patch.dict(os.environ, {"STRUCTURE_VIEWER_FFMPEG": "/chosen/ffmpeg"}):
                installer.prepare_package(root, staged, python)
            config = json.loads((staged / "plugin/.mcp.json").read_text())
            server = config["mcpServers"]["structure-viewer"]
            self.assertEqual(server["command"], str(python))
            self.assertEqual(server["env"]["STRUCTURE_VIEWER_FFMPEG"], "/chosen/ffmpeg")
            with patch.dict(os.environ, {"PATH": "/nonexistent"}):
                installer.check_server(staged, python)
            self.assertFalse((staged / "tests").exists())
            self.assertFalse(list(staged.rglob("__pycache__")))
        self.assertEqual((root / "plugin/.mcp.json").read_bytes(), original)

    def test_reinstall_refreshes_package_and_failed_registration_restores_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with patch.object(installer, "register_plugin"):
                target = installer.install(root, Path("codex"), home, Path(sys.executable))
            (target / "obsolete.txt").write_text("old")
            with patch.object(installer, "register_plugin", side_effect=RuntimeError("registration failed")):
                with self.assertRaisesRegex(RuntimeError, "registration failed"):
                    installer.install(root, Path("codex"), home, Path(sys.executable))
            self.assertEqual((target / "obsolete.txt").read_text(), "old")
            with patch.object(installer, "register_plugin"):
                installer.install(root, Path("codex"), home, Path(sys.executable))
            self.assertFalse((target / "obsolete.txt").exists())

    def test_incomplete_bundle_is_rejected_before_registration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / "broken"
            installer.prepare_package(root, staged, Path(sys.executable))
            (staged / "plugin/web/app.js").unlink()
            with self.assertRaisesRegex(RuntimeError, "自检失败"):
                installer.check_server(staged, Path(sys.executable))

    def test_unmanaged_destination_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            target = home / "structure-viewer-source"
            target.mkdir()
            (target / "keep.txt").write_text("personal")
            with patch.object(installer, "register_plugin") as register:
                with self.assertRaisesRegex(RuntimeError, "非本安装器"):
                    installer.install(root, Path("codex"), home, Path(sys.executable))
                register.assert_not_called()
            self.assertEqual((target / "keep.txt").read_text(), "personal")

    def test_symlink_destination_is_not_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "structure-viewer-source").symlink_to(home / "missing")
            with self.assertRaisesRegex(RuntimeError, "非本安装器"):
                installer.install(root, Path("codex"), home, Path(sys.executable))

    def test_migration_refuses_a_marketplace_with_other_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / ".agents/plugins/marketplace.json"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(json.dumps({"plugins": [{"name": "structure-viewer"}, {"name": "other"}]}))
            listing = {"marketplaces": [{"name": "atomic-structure-tools", "root": str(root),
                       "marketplaceSource": {"sourceType": "local", "source": str(root)}}]}
            with patch.object(installer, "run_codex", return_value=json.dumps(listing)) as run:
                with self.assertRaisesRegex(RuntimeError, "未自动替换"):
                    installer.register_plugin(Path("codex"), root / "new", root)
                self.assertEqual(run.call_count, 1)  # Read the catalog, without removing it.

    def test_failed_migration_restores_old_marketplace(self) -> None:
        source = "/previous/source"
        with patch.object(installer, "previous_marketplace", return_value=source), \
             patch.object(installer, "run_codex", side_effect=["", "", RuntimeError("install failed"), "", "", ""]) as run:
            with self.assertRaisesRegex(RuntimeError, "install failed"):
                installer.register_plugin(Path("codex"), Path("/new"), Path("/home"))
            self.assertEqual(run.call_args_list[-2].args[2], ["plugin", "marketplace", "add", source])
            self.assertEqual(run.call_args_list[-1].args[2], ["plugin", "add", "structure-viewer@atomic-structure-tools"])


if __name__ == "__main__":
    unittest.main()
