"""Exercise device-local history and its private HTTP boundary with no SSH or user files."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path, PureWindowsPath
from typing import Any
from unittest.mock import patch
import base64
import json
import stat
import struct
import sys
import tempfile
import threading
import unittest
import zlib

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from desktop_host import DesktopHost
from desktop_recents import RecentStructures, maximum_preview_chars, normalized_record, source_key, valid_preview


def connection(session: str, profile: dict | None = None) -> dict:
    return {"session": session, "profile": profile, "remote": profile is not None}


def thumbnail(width: int = 1, height: int = 1) -> str:
    """Create a valid grayscale PNG so the size tests exercise PNG dimensions, not bad data."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    pixels = zlib.compress(bytes((width + 1) * height))
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


class RecentStructureTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.path = self.folder / "settings/recent-structures.json"
        self.history = RecentStructures(self.path)
        self.local = connection("local-session")
        self.model = str(self.folder / "溶液 #1" / "trajectory.extxyz.gz")
        self.profile = {"id": "p1", "name": "Lab", "host": "user@one.invalid", "port": "2201",
                        "jump": "gateway.invalid", "identity": str(self.folder / "private-key"),
                        "config": str(self.folder / "config"), "python": "/env/bin/python"}

    def record(self, path: str, active: dict | None = None, **fields: Any) -> dict:
        request = {"action": "record", "path": path, **fields}
        return self.history.update(request, active or self.local)["item"]

    def test_restart_keeps_twenty_most_recent_and_moves_reopened_item_to_front(self) -> None:
        paths = [str(self.folder / f"run-{i}" / "same.xyz") for i in range(23)]
        records = [self.record(path) for path in paths]
        self.assertEqual(self.record(paths[5]), records[5])
        saved = RecentStructures(self.path).update({})
        expected = list(reversed(records[-20:]))
        expected.remove(records[5])
        self.assertEqual(saved["items"], [records[5], *expected])
        with self.assertRaises(ValueError):
            self.history.resolve(records[2]["id"], [self.local], [])

    def test_companions_are_part_of_identity_and_order_survives_reopen(self) -> None:
        first, second = (str(self.folder / name) for name in ("data.lmp", "md.lammps"))
        groups = [[], [first], [second], [first, second], [second, first]]
        records = [self.record(self.model, companions=group) for group in groups]
        self.assertEqual(len(self.history.update({})["items"]), len(groups))
        for record, group in zip(records, groups):
            resolved = self.history.resolve(record["id"], [connection("restarted")], [])
            self.assertEqual(resolved, {"path": self.model, "companions": group, "session": "restarted"})
        remaining = self.history.update({"action": "remove", "id": records[1]["id"]})
        self.assertEqual(remaining["items"], [records[i] for i in (4, 3, 2, 0)])

    def test_delayed_preview_does_not_reorder_or_restore_removed_items(self) -> None:
        oldest = self.record(self.model)
        newer = self.record(str(self.folder / "new.xyz"))
        request = {"action": "preview", "id": oldest["id"], "preview": thumbnail()}
        self.history.update(request)
        self.assertEqual(self.history.update({})["items"], [newer, {**oldest, "preview": thumbnail()}])
        self.history.update({"action": "clear"})
        self.assertIsNone(self.history.update(request)["item"])
        self.assertEqual(self.history.update({})["items"], [])

    def test_bounded_lammps_pairing_survives_restart_and_manual_open_overrides_it(self) -> None:
        dump = str(self.folder / "md.dump.gz")
        companions = [str(self.folder / "system.data")]
        record = self.record(dump, companions=companions, autoPaired=True)
        self.assertTrue(RecentStructures(self.path).resolve(record["id"], [self.local], [])["autoPaired"])
        manual = self.record(dump, companions=companions)
        self.assertEqual(record["id"], manual["id"])
        self.assertNotIn("autoPaired", self.history.resolve(record["id"], [self.local], []))

    def test_history_never_opens_or_probes_a_disconnected_volume(self) -> None:
        volume = self.folder / "offline"
        primary, companion = volume / "trajectory.gz", volume / "data.lmp"
        with patch.object(Path, "stat", autospec=True, side_effect=Path.stat) as stats, \
             patch.object(Path, "open", autospec=True, side_effect=Path.open) as opens:
            item = self.record(str(primary), companions=[str(companion)])
            self.assertEqual(self.history.update({})["items"], [item])
            self.history.resolve(item["id"], [self.local], [])
            self.history.update({"action": "clear"})
        for call in stats.call_args_list + opens.call_args_list:
            self.assertNotIn(call.args[0], (volume, primary, companion))

    def test_local_windows_paths_are_distinct_from_remote_posix_paths(self) -> None:
        remote = source_key(self.profile)
        with patch("desktop_profiles.Path", PureWindowsPath):
            for path in (r"C:\Research\水 分子.xyz", r"\\server\share\model.xyz"):
                self.assertEqual(normalized_record("local", "", path, [], "")["path"], path)
                with self.assertRaises(ValueError):
                    normalized_record(remote, "Lab", path, [], "")
            self.assertEqual(normalized_record(remote, "Lab", "/offline/水.xyz", [], "")["path"], "/offline/水.xyz")

    def test_same_label_and_path_never_fall_back_to_another_server(self) -> None:
        first = connection("one", self.profile)
        second = connection("two", {**self.profile, "id": "p2", "host": "two.invalid"})
        path = "/offline/shared/same.xyz"
        original = self.record(path, first)
        other = self.record(path, second)
        self.assertNotEqual(original["id"], other["id"])
        renamed = {**self.profile, "name": "Renamed", "python": "/new/bin/python"}
        live = connection("new-session", renamed)
        self.assertEqual(self.record(path, live)["id"], original["id"])
        self.assertEqual(len(self.history.update({})["items"]), 2)
        found = self.history.resolve(original["id"], [second, self.local, live], [self.profile])
        self.assertEqual(found, {"path": path, "companions": [], "session": "new-session"})
        offline = self.history.resolve(original["id"], [self.local, second], [second["profile"], renamed])
        self.assertEqual(offline, {"path": path, "companions": [], "profile": renamed})
        for field, value in (("host", "other.invalid"), ("config", "new-config"), ("port", "1234"),
                             ("identity", "new-key"), ("jump", "proxy.invalid"), ("sftp", True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                changed = {**self.profile, field: value}
                self.history.resolve(original["id"], [connection("changed", changed)], [changed])
        with self.assertRaises(ValueError):
            self.history.resolve(original["id"], [second], [{**self.profile, "id": ""}])

    def test_private_store_retains_only_display_and_reopen_fields(self) -> None:
        profile = {**self.profile, "password": "untrusted-param", "codexHome": "/private/plugin"}
        item = self.record("/data/test.xyz", connection("temporary-session", profile),
                           source="local", label="spoofed", id="fake", token="file-grant", atoms=[1, 2])
        self.assertEqual(set(item), {"id", "source", "label", "path", "companions", "preview"})
        self.assertEqual(item["label"], "Lab")
        self.assertRegex(item["source"], "^[0-9a-f]{64}$")
        self.assertNotEqual(item["id"], "fake")
        raw = self.path.read_text(encoding="utf-8")
        for secret in ("temporary-session", "file-grant", "password", "untrusted-param", "private-key",
                       "gateway.invalid", "one.invalid", "/private/plugin", "/env/bin/python", "config"):
            self.assertNotIn(secret, raw)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_clear_and_disable_are_persistent_and_never_modify_structures(self) -> None:
        model = self.folder / "sample.xyz"
        model.write_bytes(b"unchanged structure")
        self.record(str(model), preview=thumbnail())
        self.history.update({"action": "layout", "layout": "list"})
        self.assertEqual(self.history.update({"action": "clear"}), {"enabled": True, "layout": "list", "items": []})
        self.record(str(model), preview=thumbnail())
        self.history.update({"action": "enable", "enabled": False})
        restarted = RecentStructures(self.path)
        self.assertEqual(restarted.update({}), {"enabled": False, "layout": "list", "items": []})
        self.assertEqual(self.history.update({"action": "record", "path": self.model}, self.local), {"enabled": False})
        self.assertNotIn("sample.xyz", self.path.read_text(encoding="utf-8"))
        self.assertEqual(restarted.update({"action": "enable", "enabled": True})["items"], [])
        self.assertEqual(model.read_bytes(), b"unchanged structure")

    def test_thumbnail_limits_and_reuse_after_failed_capture(self) -> None:
        preview = thumbnail(400, 240)
        header, image = preview.split(",")
        truncated = header + "," + base64.b64encode(base64.b64decode(image)[:-12]).decode("ascii")
        self.assertEqual(valid_preview(preview), preview)
        for value in (None, [], truncated, "https://invalid.test/p.png", "data:image/svg+xml;base64,AAAA",
                      "data:image/png;base64,!!", "data:image/png;base64,AAAA", thumbnail(401, 1),
                      thumbnail(1, 241), thumbnail(0, 2), preview + "A" * maximum_preview_chars):
            self.assertEqual(valid_preview(value), "")
        self.assertEqual(self.record(self.model, preview="invalid")["preview"], "")
        self.record(self.model, preview=preview)
        self.assertEqual(self.record(self.model, preview=truncated)["preview"], preview)
        self.assertEqual(self.record(self.model, preview=None)["preview"], preview)
        self.assertEqual(self.record(self.model, preview=thumbnail())["preview"], thumbnail())

    def test_bad_requests_cannot_replace_valid_history(self) -> None:
        self.record(self.model)
        original = self.path.read_bytes()
        for path in ("", None, True, "relative.xyz", self.model + "\0", self.model + "x" * 4096):
            with self.subTest(path=repr(path)[:50]), self.assertRaises(ValueError):
                self.record(path)
        for bad in (None, "file.xyz", ["relative.xyz"], [42], [self.model] * 32, [self.model + "x" * 3500] * 10):
            with self.assertRaises(ValueError):
                self.record(self.model, companions=bad)
        for request in ({"action": "layout", "layout": "other"}, {"action": "enable", "enabled": 1},
                        {"action": "unknown"}, {"action": "record", "path": self.model}):
            with self.assertRaises(ValueError):
                self.history.update(request)
        self.assertEqual(self.path.read_bytes(), original)

    def test_bad_rows_are_filtered_and_saved_identifiers_recomputed(self) -> None:
        item = self.record(self.model)
        rows = [None, {}, {**item, "path": "relative"}, {**item, "source": "spoofed"},
                {**item, "id": "forged", "label": "fake", "token": "secret", "preview": "bad"}, item]
        self.path.write_text(json.dumps({"enabled": True, "layout": "bad", "items": rows}), encoding="utf-8")
        self.assertEqual(self.history.update({}), {"enabled": True, "layout": "grid", "items": [item]})

    def test_unreadable_history_requires_explicit_cleanup_or_enable(self) -> None:
        self.path.parent.mkdir()
        for content in (b"{", b"\xff", b"[]", b'{"enabled": 1, "items": []}', b'{"enabled": true}'):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                self.assertEqual(self.history.update({}), {"enabled": False, "layout": "grid",
                                                           "items": [], "unavailable": True})
                for request in ({"action": "record", "path": self.model}, {"action": "layout", "layout": "list"},
                                {"action": "remove", "id": "stale"}):
                    with self.assertRaises(ValueError):
                        self.history.update(request, self.local)
                self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual(self.history.update({"action": "clear"}), {"enabled": False, "layout": "grid", "items": []})
        self.path.write_bytes(b"{")
        self.assertEqual(self.history.update({"action": "enable", "enabled": True}),
                         {"enabled": True, "layout": "grid", "items": []})

    def test_failed_read_or_excessive_size_cannot_reenable_history(self) -> None:
        self.history.update({"action": "enable", "enabled": False})
        original = self.path.read_bytes()
        for failure in (patch.object(Path, "read_text", side_effect=PermissionError("unavailable")),
                        patch("desktop_recents.maximum_store_bytes", 1)):
            with failure:
                self.assertTrue(self.history.update({})["unavailable"])
                with self.assertRaises(ValueError):
                    self.record(self.model)
            self.assertEqual(self.path.read_bytes(), original)

    def test_symlink_is_never_followed_or_replaced_even_when_clearing(self) -> None:
        self.path.parent.mkdir()
        target = self.folder / "unrelated.json"
        data = b'{"enabled": true, "items": []}'
        target.write_bytes(data)
        try:
            self.path.symlink_to(target)
        except OSError as error:
            self.skipTest(f"Cannot create a test symlink: {error}")
        self.assertTrue(self.history.update({})["unavailable"])
        for action in ("record", "enable", "clear"):
            with self.assertRaises(ValueError):
                self.history.update({"action": action, "path": self.model, "enabled": True}, self.local)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), data)

    def test_overlapping_instances_do_not_lose_records(self) -> None:
        paths = [str(self.folder / f"{index}.xyz") for index in range(16)]

        def record(path: str) -> None:
            RecentStructures(self.path).update({"action": "record", "path": path}, self.local)

        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(record, paths))
        self.assertCountEqual([item["path"] for item in self.history.update({})["items"]], paths)

    def test_failed_flush_or_swap_preserves_old_bytes_and_cleans_temporary_files(self) -> None:
        self.record(self.model)
        original = self.path.read_bytes()
        names = set(self.path.parent.iterdir())
        for target in ("desktop_profiles.os.fsync", "desktop_profiles.Path.replace"):
            with self.subTest(target=target), patch(target, side_effect=OSError("disk full")), self.assertRaises(OSError):
                self.history.update({"action": "clear"})
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(set(self.path.parent.iterdir()), names)


class RecentHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        with patch("desktop_host.DesktopSessions", autospec=True):
            self.host = DesktopHost(self.folder / "servers.json")
        self.addCleanup(self.host.server_close)
        self.connections = [connection("desk")]
        self.host.sessions.state.return_value = {"connections": self.connections}
        thread = threading.Thread(target=self.host.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.host.shutdown)

    def post(self, request: dict, status: int = 200, **headers: str) -> dict:
        """Use the real handler and loopback headers, bypassing any system proxy."""
        options = {"Origin": self.host.origin, "Content-Type": "application/json", "X-Atom-Lens": "desktop", **headers}
        client = HTTPConnection("127.0.0.1", self.host.server_port, timeout=5)
        try:
            client.request("POST", f"/{self.host.secret}/recents", json.dumps(request).encode(), options)
            response = client.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.status, status, result)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return result
        finally:
            client.close()

    def test_client_cannot_invent_a_session_or_read_history_from_another_origin(self) -> None:
        path = str(self.folder / "private.xyz")
        request = {"action": "record", "session": "desk", "path": path}
        item = self.post(request)["item"]
        for headers in ({"Origin": "https://other.invalid"}, {"X-Atom-Lens": ""}, {"Content-Type": "text/plain"}):
            self.assertNotIn(path, str(self.post({}, 403, **headers)))
        self.post({**request, "session": "closed", "profile": {"host": "ignored.invalid"}}, 400)
        self.assertEqual(self.post({})["items"], [item])
        self.assertEqual(self.post({"action": "layout", "layout": "list"})["layout"], "list")
        self.assertEqual(self.post({"action": "remove", "id": item["id"]})["items"], [])
        self.post({"action": "resolve", "id": item["id"]}, 400)
        self.assertNotIn("private.xyz", self.host.diagnostics.snapshot()["report"])
        self.host.sessions.call.assert_not_called()

    def test_late_thumbnail_after_disabling_history_cannot_restore_a_record(self) -> None:
        request = {"action": "record", "session": "desk", "path": str(self.folder / "private.xyz")}
        item = self.post(request)["item"]
        disabled = self.post({"action": "enable", "enabled": False})
        self.assertEqual(disabled, {"enabled": False, "layout": "grid", "items": []})
        self.assertEqual(self.post({**request, "preview": thumbnail()}), {"enabled": False})
        self.post({"action": "resolve", "id": item["id"]}, 400)
        self.assertEqual(self.post({"action": "enable", "enabled": True})["items"], [])
        self.assertEqual(self.post({})["items"], [])

    def test_resolve_matches_live_session_then_saved_profile_and_rejects_edited_endpoint(self) -> None:
        profile = self.host.profiles.save({"name": "Lab", "host": "first.invalid", "config": str(self.folder / "cfg")})
        self.connections.extend([connection("other", {**profile, "host": "other.invalid"}), connection("saved", profile)])
        files = {"path": "/runs/xyz.gz", "companions": ["/runs/data.lmp"]}
        item = self.post({"action": "record", "session": "saved", **files})["item"]
        resolve = {"action": "resolve", "id": item["id"]}
        with patch.object(self.host.profiles, "list", side_effect=ValueError("unreadable profiles")) as read:
            self.assertEqual(self.post(resolve), {**files, "session": "saved"})
            read.assert_not_called()
        self.connections.pop()
        self.assertEqual(self.post(resolve), {**files, "profile": profile})
        self.host.profiles.save({**profile, "config": str(self.folder / "new-cfg")})
        self.post(resolve, 400)
        self.host.profiles.remove(profile["id"])
        self.post(resolve, 400)
        self.host.sessions.connect.assert_not_called()
        self.host.sessions.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
