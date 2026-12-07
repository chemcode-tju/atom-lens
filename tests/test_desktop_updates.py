"""Exercise desktop update selection without contacting GitHub or opening a browser."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
import io
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "native"))
from desktop_updates import DesktopUpdates, find_update, release_downloads, version_key


def release(version: str, *installers: str, **attributes: bool) -> dict:
    tag = f"v{version}"
    return {"tag_name": tag, **attributes, "assets": [
        {"state": "uploaded", "name": name, "browser_download_url": f"{release_downloads}/{tag}/{name}"}
        for name in installers
    ]}


class UpdateTests(unittest.TestCase):
    def test_newest_compatible_public_release_and_numeric_order(self) -> None:
        releases = [
            release("0.10.0", "Atom-Lens-0.10.0-macOS-arm64.dmg"),
            release("0.9.0", "Atom-Lens-0.9.0-macOS-arm64.dmg"),
            release("0.11.0", "Atom-Lens-0.11.0-Windows-x64-preview-2-Setup.exe"),
            release("0.12.0", "Atom-Lens-0.12.0-macOS-arm64.dmg", prerelease=True),
            release("0.13.0", "Atom-Lens-0.13.0-macOS-arm64.dmg", draft=True),
            release("0.14.0", "Atom-Lens-0.14.0-macOS-x64.dmg"),
        ]
        self.assertEqual(find_update(releases, (0, 8, 0), "macOS-arm64")["version"], "0.10.0")
        self.assertEqual(find_update(releases, (0, 8, 0), "Windows-x64")["version"], "0.11.0")
        self.assertIsNone(find_update(releases, (0, 10, 0), "macOS-arm64"))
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


if __name__ == "__main__":
    unittest.main()
