"""Check the public desktop releases and open a verified installer URL."""
from __future__ import annotations

# Configuration
release_api = "https://api.github.com/repos/chemcode-tju/atom-lens/releases?per_page=30"
release_downloads = "https://github.com/chemcode-tju/atom-lens/releases/download"
check_timeout_seconds = 10
max_release_response_bytes = 2 * 1048576

from pathlib import Path
from typing import Any
import json
import os
import re
import subprocess
import sys
import threading
import urllib.request


def version_key(value: object) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"v?([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})", value)
    if not match:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def find_update(releases: list, current: tuple[int, int, int], target: str) -> dict[str, str] | None:
    """Search public release tags, excluding drafts, prereleases and other installers."""
    suffix = {"macOS-arm64": r"\.dmg", "Windows-x64": r"-Setup\.exe"}[target]
    best = None
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name")
        key = version_key(tag)
        assets = release.get("assets")
        if key is None or key <= current or not isinstance(assets, list):
            continue
        version = tag.removeprefix("v")
        stem = re.escape(f"Atom-Lens-{version}-{target}")
        for asset in assets:
            if not isinstance(asset, dict) or asset.get("state") != "uploaded":
                continue
            name = asset.get("name")
            if not isinstance(name, str):
                continue
            match = re.fullmatch(stem + r"(?:-preview-([0-9]{1,9}))?" + suffix, name)
            url = f"{release_downloads}/{tag}/{name}"
            if not match or asset.get("browser_download_url") != url:
                continue
            rank = (key, match[1] is None, int(match[1] or 0))
            if best is None or rank > best[0]:
                best = (rank, {"version": version, "filename": name, "url": url})
    return best[1] if best else None


class DesktopUpdates:
    def __init__(self, metadata: Path) -> None:
        self.metadata = metadata
        self.offer: dict[str, str] | None = None
        self.lock = threading.Lock()

    def check(self) -> dict[str, Any]:
        """Fetch once on demand, without inspecting the remote SSH session."""
        with self.lock:
            self.offer = None
            try:
                build = json.loads(self.metadata.read_text(encoding="utf-8"))
                version, target = build["version"], build["target"]
                current = version_key(version)
                if current is None or target not in {"macOS-arm64", "Windows-x64"}:
                    raise ValueError("Invalid desktop release metadata")
            except (OSError, ValueError, TypeError, KeyError) as error:
                raise ValueError("此构建未配置桌面发布版本。") from error
            request = urllib.request.Request(release_api, headers={
                "Accept": "application/vnd.github+json", "User-Agent": "Atom-Lens-Desktop",
            })
            try:
                with urllib.request.urlopen(request, timeout=check_timeout_seconds) as response:
                    content = response.read(max_release_response_bytes + 1)
                if len(content) > max_release_response_bytes:
                    raise ValueError("Oversized release response")
                releases = json.loads(content)
                if not isinstance(releases, list):
                    raise ValueError("Invalid release response")
            except (OSError, ValueError) as error:
                raise ValueError("无法检查更新，请检查网络后重试。") from error
            self.offer = find_update(releases, current, target)
            result = {"currentVersion": version, "preview": build.get("preview")}
            if self.offer:
                result["update"] = {key: self.offer[key] for key in ("version", "filename")}
            return result

    def download(self) -> None:
        """Open only the asset selected by a successful update check."""
        with self.lock:
            offer = self.offer
        if offer is None:
            raise ValueError("请先检查更新。")
        try:
            if sys.platform == "win32":
                os.startfile(offer["url"])
            else:
                subprocess.run(["/usr/bin/open", offer["url"]], check=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError("无法打开下载链接，请重试。") from error
