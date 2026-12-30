"""Verify independent saved profiles and their HTTP boundary without any SSH calls."""
from __future__ import annotations

from pathlib import Path, PureWindowsPath
from concurrent.futures import ThreadPoolExecutor
import json
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from desktop_profiles import ProfileStore, ViewerPreferences, normalize_profile, valid_directory
from desktop_host import DesktopHost, annotate_directory, local_analysis_file
from desktop_backend import RPCClient


class ProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "settings/servers.json"
        self.store = ProfileStore(self.path)

    def test_browser_and_native_picker_agree_on_single_file_routing(self) -> None:
        structures = ["POSCAR", "CHGCAR", "data.lmp", "run.extxyz.gz", "a.pdb", "curve.lens.json"]
        results = ["OUTCAR", "COLVAR.3", "unknown.txt", "my_script.py"]
        entries = [dict(name=name, directory=False) for name in structures + results]
        entries.append(dict(name="OUTCAR", directory=True))
        annotate_directory({"entries": entries})
        self.assertNotIn("structure", entries[-1])
        for entry in entries[:-1]:
            path = self.path.parent.parent / entry["name"]
            path.touch()
            page = {"file": f"/project/{path.name}"}
            annotate_directory(page)
            self.assertEqual(entry["structure"], path.name in structures)
            self.assertEqual(page["structure"], entry["structure"])
            self.assertEqual(local_analysis_file(str(path)), path.name in results)
        self.assertFalse(local_analysis_file(str(self.path)))
        self.assertFalse(local_analysis_file(str(self.path.parent.parent)))
        self.assertFalse(local_analysis_file("OUTCAR"))

    def test_remote_path_probe_preserves_directories_and_companions(self) -> None:
        remote = {"remote": True, "session": "cluster"}
        with DesktopHost(self.path) as host, patch.object(host.sessions, "call") as probe:
            self.assertIsNone(host.analysis_file(remote, {"path": "/run/POSCAR"}))
            self.assertIsNone(host.analysis_file(remote, {"path": "/run/in", "companions": ["/run/data"]}))
            probe.assert_not_called()
            probe.return_value = {"entries": []}
            self.assertIsNone(host.analysis_file(remote, {"path": "/run"}))
            probe.return_value = {"file": "/run/OUTCAR"}
            self.assertEqual(host.analysis_file(remote, {"path": "/run/OUTCAR"}), "/run/OUTCAR")
            probe.assert_called_with("cluster", "atomlens/list-directory", {"path": "/run/OUTCAR", "allowFile": True})

    def test_viewer_preferences_survive_restart_and_are_separate_from_ssh(self) -> None:
        path = self.path.with_name("viewer.json")
        settings = ViewerPreferences(path)
        self.assertEqual(settings.read(), {})
        settings.update(playerPinned=True)
        settings.update(mode="dark", fontSize=16)
        self.assertEqual(ViewerPreferences(path).read(), {"playerPinned": True, "mode": "dark", "fontSize": 16})
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):
            settings.update(mode="unknown", fontSize=14)
        self.assertEqual(settings.read()["mode"], "dark")
        for palette in ("prism", "graphite", "ocean", "jade", "pine", "iris", "amber", "clay", "rose",
                        "github", "catppuccin", "nord", "solarized", "atom-one", "tokyo-night"):
            with self.subTest(palette=palette):
                settings.update(uiPalette=palette)
                self.assertEqual(ViewerPreferences(path).read()["uiPalette"], palette)
        with self.assertRaises(ValueError):
            settings.update(uiPalette="unknown")
        self.assertEqual(settings.read()["uiPalette"], "tokyo-night")
        path.write_text("truncated", encoding="utf-8")
        self.assertEqual(settings.read(), {})

    def test_multiple_profiles_survive_restart_and_edit_independently(self) -> None:
        first = self.store.save({"host": "nd3", "name": "实验室", "python": "/opt/env/bin/python3", "codex": True})
        config = self.path.parent / "other-config"
        second = self.store.save({"host": "user@other", "config": str(config), "password": "must-not-store"})
        restarted = ProfileStore(self.path)
        self.assertEqual(restarted.list(), [first, second])
        edited = restarted.save({**first, "name": "实验室新名称", "python": "/other/python3"})
        self.assertEqual(self.store.list(), [edited, second])
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertNotIn("password", self.path.read_text())
        self.assertNotIn("must-not-store", self.path.read_text())

    def test_remove_only_selected_configuration(self) -> None:
        first = self.store.save({"host": "same", "python": "python3"})
        second = self.store.save({"host": "same", "python": "/env/python3"})
        self.store.remove(first["id"])
        self.assertEqual(self.store.list(), [second])
        with self.assertRaises(ValueError):
            self.store.save(first)
        self.assertEqual(self.store.list(), [second])

    def test_last_connection_and_plugin_status_survive_restart(self) -> None:
        profile = self.store.save({"host": "nd3", "codex": False})
        self.store.record(profile, True, connected=True)
        restarted = ProfileStore(self.path)
        saved, = restarted.reconnect_profiles()
        self.assertEqual(saved["id"], profile["id"])
        self.assertTrue(saved["codexInstalled"])
        self.assertFalse(saved["codex"], "Install preference is separate from detected status")
        restarted.record(profile)
        self.assertTrue(restarted.reconnect_profiles()[0]["codexInstalled"], "An unavailable check preserves known status")
        renamed = restarted.save({**profile, "name": "Lab"})
        self.assertTrue(renamed["codexInstalled"])
        restarted.forget_connection(profile["id"])
        self.assertEqual(restarted.reconnect_profiles(), [])
        self.assertTrue(restarted.list()[0]["codexInstalled"])
        restarted.record(renamed, True, connected=True)
        changed = restarted.save({**renamed, "host": "nd2"})
        self.assertNotIn("codexInstalled", changed)
        self.assertEqual(restarted.reconnect_profiles(), [])

    def test_migrate_legacy_default_and_remember_both_servers(self) -> None:
        first = self.store.save({"host": "nd2"})
        second = self.store.save({"host": "nd3"})
        old_data = self.store.read()
        old_data.pop("reconnectProfiles")
        old_data["lastConnected"] = first["id"]
        self.store.write(old_data)
        self.assertEqual(self.store.reconnect_profiles(), [first])
        self.store.record(second, connected=True)
        second = {**second, "backendInstalled": True}
        restarted = ProfileStore(self.path)
        self.assertEqual(restarted.reconnect_profiles(), [second, first])
        restarted.forget_connection(second["id"])
        self.assertEqual(restarted.reconnect_profiles(), [first])
        self.assertEqual(restarted.list(), [first, second])

    def test_startup_restores_ready_server_while_another_is_unreachable(self) -> None:
        fast = self.store.save({"host": "nd2"})
        slow = self.store.save({"host": "nd3"})
        for profile in (fast, slow):
            self.store.record(profile, connected=True)
        waiting, release = threading.Event(), threading.Event()

        def connect_worker(profile: dict, **_options: object) -> RPCClient:
            if profile["id"] == slow["id"]:
                waiting.set()
                release.wait(timeout=5)
                raise RuntimeError("offline")
            return RPCClient(command)

        command = [sys.executable, "-B", "-u", str(root / "native/desktop_worker.py")]
        with DesktopHost(self.path) as host, \
             patch("desktop_backend.open_remote", side_effect=connect_worker):
            local = host.sessions.identifier
            self.assertEqual([item["id"] for item in host.startup_state()["restoreProfiles"]], [slow["id"], fast["id"]])
            self.assertEqual(host.startup_state(), {}, "Reloading the UI must not start a second restore")
            with ThreadPoolExecutor(max_workers=2) as executor:
                pending = executor.submit(host.restore, slow["id"])
                try:
                    self.assertTrue(waiting.wait(timeout=2))
                    restored = executor.submit(host.restore, fast["id"]).result(timeout=3)["restoredConnection"]
                    self.assertEqual(restored["profile"]["id"], fast["id"])
                    self.assertEqual(host.sessions.state()["session"], local)
                finally:
                    release.set()
                with self.assertRaisesRegex(RuntimeError, "offline"):
                    pending.result(timeout=3)
            self.assertEqual(self.store.reconnect_profiles(), [{**profile, "backendInstalled": True} for profile in (slow, fast)])

    def test_cancel_restore_before_a_delayed_worker_becomes_available(self) -> None:
        profile = self.store.save({"host": "nd3"})
        self.store.record(profile, connected=True)

        def connect_worker(_profile: dict, **_options: object) -> RPCClient:
            self.store.forget_connection(profile["id"])
            return RPCClient(command)

        command = [sys.executable, "-B", "-u", str(root / "native/desktop_worker.py")]
        with DesktopHost(self.path) as host, patch("desktop_backend.open_remote", side_effect=connect_worker):
            self.assertEqual(host.restore(profile["id"]), {})
            self.assertEqual(len(host.sessions.state()["connections"]), 1)

    def test_invalid_input_and_corrupt_file_are_not_silently_overwritten(self) -> None:
        self.store.save({"host": "nd3"})
        original = self.path.read_bytes()
        for value in ({"host": "-oProxyCommand=bad"}, {"host": "nd3;bad"},
                      {"host": "nd3", "config": "relative"}, {"host": "nd3", "python": "-bad"}):
            with self.assertRaises(ValueError):
                self.store.save(value)
        self.assertEqual(self.path.read_bytes(), original)
        self.path.write_text("broken JSON")
        with self.assertRaisesRegex(ValueError, "原文件未修改"):
            self.store.save({"host": "nd2"})
        self.assertEqual(self.path.read_text(), "broken JSON")

    def test_concurrent_app_instances_preserve_each_profile(self) -> None:
        def save(index: int) -> None:
            ProfileStore(self.path).save({"host": f"server-{index}"})
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(save, range(12)))
        self.assertEqual({item["host"] for item in self.store.list()}, {f"server-{index}" for index in range(12)})

    def test_opening_directories_survive_restart_per_host(self) -> None:
        nd3 = self.store.save({"host": "nd3"})
        nd2 = self.store.save({"host": "nd2"})
        local = str(self.path.parent / "local" / "structures")
        self.store.remember_directory(None, local)
        self.store.remember_directory(nd3, "/remote/project")
        self.store.remember_directory(nd2, "/remote/other")
        self.store.remember_directory(nd3, "/remote/archive/old")
        restarted = ProfileStore(self.path)
        self.assertEqual(restarted.directory(None), local)
        self.assertEqual(restarted.directory(nd2), "/remote/other")
        renamed = restarted.save({**nd3, "name": "Lab"})
        self.assertEqual(restarted.directory(renamed), "/remote/project")
        changed = restarted.save({**renamed, "host": "other"})
        self.assertIsNone(restarted.directory(changed))
        restarted.remember_directory(renamed, "/remote/stale")
        self.assertIsNone(restarted.directory(renamed))
        self.assertEqual(restarted.directory(None), local)

    def test_windows_local_paths_do_not_change_remote_path_rules(self) -> None:
        with patch("desktop_profiles.Path", PureWindowsPath):
            self.assertTrue(valid_directory(r"C:\Users\Public\水 模拟"))
            self.assertTrue(valid_directory(r"\\server\share\models"))
            self.assertFalse(valid_directory(r"C:relative"))
            self.assertFalse(valid_directory(r"C:\project\archive\old"))
            self.assertTrue(valid_directory("/remote/project", remote=True))
            self.assertFalse(valid_directory(r"C:\remote\project", remote=True))

    def test_profile_http_changes_do_not_switch_the_active_connection(self) -> None:
        host = DesktopHost(self.path)
        thread = threading.Thread(target=host.serve_forever, daemon=True)
        thread.start()
        def post(route: str, payload: dict, origin: str | None = None) -> dict:
            request = urllib.request.Request(f"{host.origin}/{host.secret}/{route}", data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "X-Atom-Lens": "desktop", "Origin": origin or host.origin})
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)
        try:
            before = post("state", {})
            release = threading.Event()
            def delayed_preferences() -> dict:
                release.wait(timeout=2)
                return {"playerPinned": True}

            with patch.object(host.preferences, "read", side_effect=delayed_preferences):
                try:
                    self.assertEqual(post("state", {})["preferences"], {})
                finally:
                    release.set()
            sample = Path(post("path-example", {})["path"])
            self.assertEqual(sample, root / "examples/path-sites.extxyz")
            self.assertTrue(sample.is_file())
            water = Path(post("path-example", {"example": "water"})["path"])
            self.assertEqual(water, root / "examples/aqueous-interface.extxyz")
            self.assertTrue(water.is_file())
            self.assertFalse(post("guide", {})["seen"])
            self.assertTrue(post("guide", {"dismiss": True})["seen"])
            self.assertTrue(post("guide", {})["seen"])
            first = post("profiles", {"action": "save", "profile": {"host": "nd3"}})["saved"]
            post("profiles", {"action": "save", "profile": {"host": "nd2"}})
            self.assertEqual(len(post("profiles", {})["profiles"]), 2)
            with self.assertRaises(urllib.error.HTTPError) as error:
                post("profiles", {"action": "remove", "id": first["id"]}, "https://example.com")
            self.assertEqual(error.exception.code, 403)
            self.assertEqual(len(post("profiles", {})["profiles"]), 2)
            post("profiles", {"action": "remove", "id": first["id"]})
            self.assertEqual(post("state", {}), before)
            self.assertTrue(post("player-pin", {"pinned": True})["playerPinned"])
            post("appearance", {"mode": "light", "fontSize": 14})
            with self.assertRaises(urllib.error.HTTPError):
                post("player-pin", {"pinned": "false"})
            self.assertEqual(post("state", {})["preferences"], {"mode": "light", "fontSize": 14, "playerPinned": True})
            post("appearance", {"mode": "dark", "fontSize": 16, "uiPalette": "jade"})
            with self.assertRaises(urllib.error.HTTPError):
                post("appearance", {"mode": "light", "fontSize": 14, "uiPalette": "bad"})
            self.assertEqual(post("state", {})["preferences"], {
                "mode": "dark", "fontSize": 16, "playerPinned": True, "uiPalette": "jade",
            })
            self.assertEqual(post("appearance", {"mode": "light", "fontSize": 14})["uiPalette"], "jade")
            self.assertFalse(post("player-pin", {"pinned": False})["playerPinned"])
            self.assertEqual(post("location", {"session": before["session"]})["directory"], "~")
            post("rpc", {"session": before["session"], "method": "tools/call", "params": {
                "name": "open_structure_path", "arguments": {"path": str(root / "examples/water.xyz")}
            }})
            self.assertEqual(post("location", {"session": before["session"]})["directory"], str(root / "examples"))
        finally:
            host.shutdown()
            host.server_close()
            thread.join(timeout=5)

    def test_normalize_profile_strips_surrounding_quotes_on_config(self) -> None:
        config_file = self.path.parent / "ssh config"
        quoted = f'"{config_file}"'
        normalized = normalize_profile({"host": "nd2", "config": quoted})
        self.assertEqual(normalized["config"], str(config_file))
        single_quoted = f"'{config_file}'"
        self.assertEqual(normalize_profile({"host": "nd2", "config": single_quoted})["config"], str(config_file))

    def test_viewer_preferences_win32_read_and_update_do_not_recurse_lock(self) -> None:
        from contextlib import contextmanager
        settings = ViewerPreferences(self.path.with_name("viewer.json"))
        settings.path.parent.mkdir(parents=True, exist_ok=True)
        lock_depth = 0

        @contextmanager
        def non_reentrant_lock():
            nonlocal lock_depth
            self.assertEqual(lock_depth, 0, "ViewerPreferences must not acquire its lock recursively on win32")
            lock_depth += 1
            try:
                yield
            finally:
                lock_depth -= 1

        with patch("desktop_profiles.sys.platform", "win32"), patch.object(settings, "locked", non_reentrant_lock):
            self.assertEqual(settings.read(), {})
            updated = settings.update(mode="dark", fontSize=16)
            self.assertEqual(updated, {"mode": "dark", "fontSize": 16})
            self.assertEqual(settings.read(), {"mode": "dark", "fontSize": 16})


if __name__ == "__main__":
    unittest.main()
