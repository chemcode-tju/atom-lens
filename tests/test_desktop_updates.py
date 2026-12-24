"""Exercise desktop update selection without contacting GitHub or opening a browser."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
import io
import hashlib
import json
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "native"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
from desktop_version import release_metadata, release_version
from desktop_updates import DesktopUpdates, UpdateCancelled, download_installer, find_update, release_downloads, version_key


def release(version: str, *installers: str, **attributes: bool) -> dict:
    tag = f"v{version}"
    return {"tag_name": tag, **attributes, "assets": [
        {"state": "uploaded", "name": name, "browser_download_url": f"{release_downloads}/{tag}/{name}"}
        for name in installers
    ]}


class UpdateTests(unittest.TestCase):
    def test_plain_release_upgrades_numbered_installs_without_offering_itself_again(self) -> None:
        targets = (
            ("macOS-arm64", ".dmg"),
            ("macOS-x86_64", ".dmg"),
            ("Windows-x64", "-Setup.exe"),
            ("Windows-arm64", "-Setup.exe"),
        )
        for target, suffix in targets:
            with self.subTest(target=target):
                filename = f"Atom-Lens-{release_version}-{target}{suffix}"
                published = release(release_version, filename)
                published["assets"][0].update(label="", digest="sha256:" + "a" * 64, size=42)
                metadata = release_metadata(target)
                offer = find_update([published], (0, 0, 3), target, 12)
                self.assertEqual(offer["filename"], filename)
                self.assertEqual(offer["target"], target)
                self.assertEqual(offer["sha256"], "a" * 64)
                self.assertEqual(offer["build"], metadata["build"])
                self.assertIsNone(find_update([published], version_key(metadata["version"]), target, metadata["build"]))

    def test_newest_compatible_public_release_and_numeric_order(self) -> None:
        releases = [
            release("0.10.0", "Atom-Lens-0.10.0-macOS-arm64.dmg", "Atom-Lens-0.10.0-macOS-x86_64.dmg"),
            release("0.9.0", "Atom-Lens-0.9.0-macOS-arm64.dmg"),
            release("0.11.0", "Atom-Lens-0.11.0-Windows-x64-preview-2-Setup.exe", "Atom-Lens-0.11.0-Windows-arm64-Setup.exe"),
            release("0.12.0", "Atom-Lens-0.12.0-macOS-arm64.dmg", prerelease=True),
            release("0.13.0", "Atom-Lens-0.13.0-macOS-arm64.dmg", draft=True),
            release("0.14.0", "Atom-Lens-0.14.0-macOS-x64.dmg"),
        ]
        self.assertEqual(find_update(releases, (0, 8, 0), "macOS-arm64")["version"], "0.10.0")
        self.assertEqual(find_update(releases, (0, 8, 0), "macOS-x86_64")["filename"], "Atom-Lens-0.10.0-macOS-x86_64.dmg")
        self.assertEqual(find_update(releases, (0, 8, 0), "Windows-x64")["version"], "0.11.0")
        self.assertEqual(find_update(releases, (0, 8, 0), "Windows-arm64")["filename"], "Atom-Lens-0.11.0-Windows-arm64-Setup.exe")
        self.assertIsNone(find_update(releases, (0, 10, 0), "macOS-arm64"))
        self.assertIsNone(find_update(releases, (0, 10, 0), "macOS-x86_64"))
        self.assertIsNone(find_update(releases, (0, 11, 0), "Windows-arm64"))
        self.assertIsNone(version_key("v0.15.0-rc.1"))

    def test_requires_official_installer_and_prefers_stable_asset(self) -> None:
        extra = release("0.3.0", "Atom-Lens-0.3.0-macOS-arm64.dmg")
        extra["assets"][0]["browser_download_url"] = "https://example.com/Atom-Lens.dmg"
        valid = release("0.2.0", "Atom-Lens-0.2.0-macOS-arm64-preview-4.dmg", "Atom-Lens-0.2.0-macOS-arm64.dmg")
        found = find_update([extra, valid], (0, 0, 0), "macOS-arm64")
        self.assertEqual(found["filename"], "Atom-Lens-0.2.0-macOS-arm64.dmg")

    def test_download_uses_only_current_offer(self) -> None:
        newer = release("0.1.0", "Atom-Lens-0.1.0-macOS-arm64.dmg")
        with tempfile.TemporaryDirectory() as folder:
            metadata = Path(folder) / "desktop-release.json"
            metadata.write_text('{"version":"0.0.0","target":"macOS-arm64","preview":18}', encoding="utf-8")
            updates = DesktopUpdates(metadata)
            with self.assertRaisesRegex(ValueError, "请先检查更新"):
                updates.download()
            with patch("desktop_updates.urllib.request.urlopen", return_value=io.BytesIO(json.dumps([newer]).encode())):
                self.assertEqual(updates.check()["update"]["version"], "0.1.0")
            with patch("desktop_updates.subprocess.run") as open_link, patch("desktop_updates.sys.platform", "darwin"):
                updates.download()
                open_link.assert_called_once_with(
                    ["/usr/bin/open", newer["assets"][0]["browser_download_url"]], check=True, timeout=10,
                )
            with patch("desktop_updates.urllib.request.urlopen", side_effect=TimeoutError):
                with self.assertRaisesRegex(ValueError, "请检查网络"):
                    updates.check()
            with self.assertRaisesRegex(ValueError, "请先检查更新"):
                updates.download()

    def test_same_version_update_requires_a_higher_platform_build(self) -> None:
        published = release("0.0.1", "Atom-Lens-0.0.1-macOS-arm64.dmg", "Atom-Lens-0.0.1-Windows-x64-Setup.exe")
        mac, windows = published["assets"]
        mac.update(label=f"{mac['name']} · Build 2", digest="sha256:" + "a" * 64, size=42)
        windows["label"] = f"{windows['name']} · Build 1"
        found = find_update([published], (0, 0, 1), "macOS-arm64", 1)
        self.assertEqual(found["build"], 2)
        self.assertEqual(found["sha256"], "a" * 64)
        self.assertIsNone(find_update([published], (0, 0, 1), "macOS-arm64", 2))
        self.assertIsNone(find_update([published], (0, 0, 1), "Windows-x64", 1))
        mac["digest"] = ""
        self.assertIsNone(find_update([published], (0, 0, 1), "macOS-arm64", 1)["sha256"])

    def test_download_rejects_a_changed_size_or_digest(self) -> None:
        payload = b"installer bytes"
        offer = {"url": f"{release_downloads}/v0.0.1/setup.exe", "size": len(payload),
                 "sha256": hashlib.sha256(payload).hexdigest()}
        with tempfile.TemporaryDirectory() as folder, patch("desktop_updates.urllib.request.build_opener") as opener:
            destination = Path(folder) / "installer"
            opener.return_value.open.return_value = io.BytesIO(payload)
            download_installer(offer, destination)
            self.assertEqual(destination.read_bytes(), payload)
            destination.unlink()
            opener.return_value.open.return_value = io.BytesIO(payload + b"x")
            with self.assertRaisesRegex(ValueError, "校验失败"):
                download_installer(offer, destination)
            destination.unlink()
            opener.return_value.open.return_value = io.BytesIO(b"z" * len(payload))
            with self.assertRaisesRegex(ValueError, "校验失败"):
                download_installer(offer, destination)

    def test_async_install_reports_progress_applies_and_supports_cancel(self) -> None:
        payload = b"0123456789abcdef" * 8192  # 128 KiB -> multiple 64 KiB chunks
        digest = hashlib.sha256(payload).hexdigest()
        published = release("0.2.0", "Atom-Lens-0.2.0-Windows-x64-Setup.exe")
        published["body"] = "New zero-dependency CIF & LAMMPS data support"
        published["assets"][0].update(digest=f"sha256:{digest}", size=len(payload))

        with tempfile.TemporaryDirectory() as folder:
            root_dir = Path(folder) / "Atom Lens"
            app_dir = root_dir / "app"
            meta_dir = app_dir / "resources/atom-lens"
            meta_dir.mkdir(parents=True)
            (root_dir / "Uninstall.exe").write_bytes(b"")
            (app_dir / "AtomLens.exe").write_bytes(b"")
            metadata = meta_dir / "desktop-release.json"
            metadata.write_text('{"version":"0.1.0","target":"Windows-x64","build":0}', encoding="utf-8")

            updates = DesktopUpdates(metadata)
            with patch("desktop_updates.sys.platform", "win32"), \
                 patch("desktop_updates.urllib.request.urlopen", return_value=io.BytesIO(json.dumps([published]).encode())):
                checked = updates.check()
            self.assertTrue(checked["update"]["canInstall"])
            self.assertEqual(checked["update"]["size"], len(payload))
            self.assertIn("CIF", checked["update"]["notes"])

            class ChunkedStream:
                def __init__(self, data: bytes, gate: threading.Event | None = None) -> None:
                    self.stream = io.BytesIO(data)
                    self.gate = gate
                    self.calls = 0

                def __enter__(self) -> "ChunkedStream":
                    return self

                def __exit__(self, *args: object) -> None:
                    return None

                def read(self, size: int = -1) -> bytes:
                    self.calls += 1
                    if self.gate is not None and self.calls == 2:
                        self.gate.wait(timeout=5)
                    return self.stream.read(size)

            # 1. Progress download -> staged -> apply spawns detached NSIS updater
            with patch("desktop_updates.sys.platform", "win32"), \
                 patch.dict("os.environ", {"TEMP": folder}), \
                 patch("desktop_updates.urllib.request.build_opener") as opener, \
                 patch("desktop_updates.subprocess.Popen") as popen_mock:
                opener.return_value.open.return_value = ChunkedStream(payload)
                initial = updates.start_install()
                self.assertIn(initial["state"], {"downloading", "verifying", "staging", "staged"})
                updates.worker.join(timeout=5)
                status = updates.install_status()
                self.assertEqual(status["state"], "staged")
                self.assertEqual(status["downloaded"], len(payload))
                self.assertEqual(status["total"], len(payload))
                self.assertEqual(status["percent"], 100.0)
                work_dir = updates.staged["work"]
                self.assertTrue((work_dir / "AtomLens-Update.exe").is_file())
                # Checking updates while staged must preserve the active staged offer
                self.assertEqual(updates.check()["update"]["version"], "0.2.0")
                applied = updates.apply_install()
                self.assertEqual(applied["state"], "applying")
                popen_mock.assert_called_once()
                # Cleanup after apply must NOT delete the updater's directory
                updates.cleanup()
                self.assertTrue(work_dir.exists())

            # 2. Cancellation during download aborts cleanly and deletes temp dir
            updates2 = DesktopUpdates(metadata)
            gate = threading.Event()
            with patch("desktop_updates.sys.platform", "win32"), \
                 patch("desktop_updates.urllib.request.urlopen", return_value=io.BytesIO(json.dumps([published]).encode())):
                updates2.check()
            with patch("desktop_updates.sys.platform", "win32"), \
                 patch.dict("os.environ", {"TEMP": folder}), \
                 patch("desktop_updates.urllib.request.build_opener") as opener:
                opener.return_value.open.return_value = ChunkedStream(payload, gate=gate)
                updates2.start_install()
                deadline = time.monotonic() + 3
                while updates2.install_status()["downloaded"] == 0 and time.monotonic() < deadline:
                    time.sleep(0.01)
                updates2.cancel_install()
                gate.set()
                updates2.worker.join(timeout=5)
                self.assertEqual(updates2.install_status()["state"], "cancelled")
                self.assertIsNone(updates2.staged)


if __name__ == "__main__":
    unittest.main()
