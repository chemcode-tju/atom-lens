"""Select desktop updates and stage verified packages before shutting down."""
from __future__ import annotations

# Configuration
release_api = "https://api.github.com/repos/chemcode-tju/atom-lens/releases?per_page=30"
release_downloads = "https://github.com/chemcode-tju/atom-lens/releases/download"
check_timeout_seconds = 10
max_release_response_bytes = 2 * 1048576
max_installer_bytes = 512 * 1048576

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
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


def find_update(releases: list, current: tuple[int, int, int], target: str, current_build: int = 0) -> dict[str, Any] | None:
    """Search public release tags, excluding drafts, prereleases and other installers."""
    suffix = {"macOS-arm64": r"\.dmg", "Windows-x64": r"-Setup\.exe"}[target]
    best = None
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name")
        key = version_key(tag)
        assets = release.get("assets")
        if key is None or key < current or not isinstance(assets, list):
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
            label = asset.get("label")
            label_pattern = re.escape(name) + r" · Build ([1-9][0-9]{0,8})"
            build_label = re.fullmatch(label_pattern, label) if isinstance(label, str) else None
            build = int(build_label[1]) if build_label and match[1] is None else 0
            if key == current and build <= current_build:
                continue
            digest = asset.get("digest")
            sha256 = re.fullmatch(r"sha256:([a-f0-9]{64})", digest) if isinstance(digest, str) else None
            size = asset.get("size")
            verified = sha256 and type(size) is int and 0 < size <= max_installer_bytes
            rank = (key, build, match[1] is None, int(match[1] or 0))
            if best is None or rank > best[0]:
                best = (rank, {"version": version, "filename": name, "url": url, "build": build,
                               "sha256": sha256[1] if verified else None, "size": size if verified else None})
    return best[1] if best else None


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destination = urlsplit(newurl)
        if destination.scheme != "https" or destination.netloc not in {
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        }:
            raise ValueError("Unexpected installer download host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_installer(offer: dict[str, Any], path: Path) -> None:
    digest = hashlib.sha256()
    written = 0
    opener = urllib.request.build_opener(ReleaseRedirect())
    request = urllib.request.Request(offer["url"], headers={"User-Agent": "Atom-Lens-Desktop"})
    with opener.open(request, timeout=30) as response, path.open("xb") as output:
        while chunk := response.read(1048576):
            written += len(chunk)
            if written > offer["size"]:
                raise ValueError("安装包校验失败")
            digest.update(chunk)
            output.write(chunk)
    if written != offer["size"] or digest.hexdigest() != offer["sha256"]:
        raise ValueError("安装包校验失败")


def stage_mac_app(installer: Path, candidate: Path, offer: dict[str, Any]) -> None:
    """Copy a verified DMG's app to the same filesystem as the installed app."""
    mount = Path(tempfile.mkdtemp(prefix="atomlens-mount-"))
    try:
        subprocess.run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen",
                        "-mountpoint", str(mount), str(installer)], check=True, timeout=90, capture_output=True)
        try:
            subprocess.run(["/usr/bin/ditto", str(mount / "Atom Lens.app"), str(candidate)],
                           check=True, timeout=90, capture_output=True)
        finally:
            subprocess.run(["/usr/bin/hdiutil", "detach", str(mount)], check=True, timeout=30, capture_output=True)
    finally:
        try:
            mount.rmdir()  # Never traverse a mount that could not be detached.
        except OSError:
            pass
    contents = candidate / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    metadata = json.loads((contents / "Resources/desktop-release.json").read_text(encoding="utf-8"))
    if (info.get("CFBundleIdentifier") != "org.atom-lens.installer" or
            version_key(info.get("CFBundleShortVersionString")) != version_key(offer["version"]) or
            metadata.get("build", 0) != offer["build"]):
        raise ValueError("安装包校验失败")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(candidate)],
                   check=True, timeout=90, capture_output=True)


class DesktopUpdates:
    def __init__(self, metadata: Path) -> None:
        self.metadata = metadata
        self.offer: dict[str, Any] | None = None
        self.lock = threading.Lock()
        self.installing = False

    def check(self) -> dict[str, Any]:
        """Fetch once on demand, without inspecting the remote SSH session."""
        with self.lock:
            self.offer = None
            try:
                build = json.loads(self.metadata.read_text(encoding="utf-8"))
                version, target = build["version"], build["target"]
                revision = build.get("build", 0)
                current = version_key(version)
                if (current is None or target not in {"macOS-arm64", "Windows-x64"} or
                        type(revision) is not int or revision < 0):
                    raise ValueError("Invalid desktop release metadata")
            except (OSError, ValueError, TypeError, KeyError) as error:
                raise ValueError("此构建未配置桌面发布版本。") from error
            request = urllib.request.Request(release_api, headers={
                "Accept": "application/vnd.github+json", "User-Agent": "Atom-Lens-Desktop",
                "Cache-Control": "no-cache",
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
            self.offer = find_update(releases, current, target, revision)
            result = {"currentVersion": version, "preview": build.get("preview"), "build": revision}
            if self.offer:
                result["update"] = {key: self.offer[key] for key in ("version", "filename", "build")}
                result["update"]["canInstall"] = self.offer["sha256"] is not None and self.install_location() is not None
            return result

    def install_location(self) -> Path | None:
        """Allow in-place updates only from an installed, writable application."""
        if sys.platform == "darwin":
            location = self.metadata.parents[2]
            if (location.suffix != ".app" or not (location / "Contents/MacOS/AtomLens").is_file() or
                    location.is_relative_to("/Volumes") or "AppTranslocation" in location.parts):
                return None
        elif sys.platform == "win32":
            location = self.metadata.parents[3]
            if not (location / "Uninstall.exe").is_file() or not (location / "app/AtomLens.exe").is_file():
                return None
        else:
            return None
        writable = location.parent if sys.platform == "darwin" else location
        return location if os.access(writable, os.W_OK) else None

    def install(self) -> None:
        with self.lock:
            if self.installing:
                raise ValueError("正在安装更新…")
            offer = self.offer
            location = self.install_location()
            if offer is None or offer["sha256"] is None or location is None:
                raise ValueError("此更新需要手动安装。")
            self.installing = True
        work = None
        started = False
        try:
            work_parent = location.parent if sys.platform == "darwin" else os.environ.get("TEMP")
            work = Path(tempfile.mkdtemp(prefix="atomlens-update-", dir=work_parent))
            installer = work / ("update.dmg" if sys.platform == "darwin" else "AtomLens-Update.exe")
            download_installer(offer, installer)
            if sys.platform == "darwin":
                candidate = work / location.name
                stage_mac_app(installer, candidate, offer)
                installer.unlink()
                updater = work / "MacUpdater"
                shutil.copy2(self.metadata.parent / "native/MacUpdater", updater)
                command = [str(updater), str(os.getppid()), str(location), str(candidate)]
                options = {"start_new_session": True}
            else:
                command = subprocess.list2cmdline([str(installer), "/S", f"/UPDATE={os.getppid()}"])
                command += f" /D={location}"  # NSIS requires the unquoted /D parameter last.
                options = {"executable": str(installer),
                           "creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
            subprocess.Popen(command, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, **options)
            started = True
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError("无法准备更新，请重试或手动下载安装包。") from error
        finally:
            if not started:
                if work is not None:
                    shutil.rmtree(work, ignore_errors=True)
                with self.lock:
                    self.installing = False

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
