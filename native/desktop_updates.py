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
import time
import urllib.request
from collections.abc import Callable


class UpdateCancelled(Exception):
    """Raised when the user cancels an in-progress update download."""


def version_key(value: object) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"v?([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})", value)
    if not match:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


supported_targets = {
    "macOS-arm64": r"\.dmg",
    "macOS-x86_64": r"\.dmg",
    "Windows-x64": r"-Setup\.exe",
    "Windows-arm64": r"-Setup\.exe",
}


def find_update(releases: list, current: tuple[int, int, int], target: str, current_build: int = 0) -> dict[str, Any] | None:
    """Search public release tags, excluding drafts, prereleases and other installers."""
    suffix = supported_targets[target]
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
                raw_body = release.get("body")
                notes = raw_body.strip()[:1800] if isinstance(raw_body, str) and raw_body.strip() else ""
                best = (rank, {"version": version, "filename": name, "url": url, "build": build,
                               "target": target,
                               "sha256": sha256[1] if verified else None, "size": size if verified else None,
                               "notes": notes})
    return best[1] if best else None


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destination = urlsplit(newurl)
        if destination.scheme != "https" or destination.netloc not in {
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        }:
            raise ValueError("Unexpected installer download host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_installer(
    offer: dict[str, Any],
    path: Path,
    *,
    on_progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    digest = hashlib.sha256()
    written = 0
    total = offer["size"]
    opener = urllib.request.build_opener(ReleaseRedirect())
    request = urllib.request.Request(offer["url"], headers={"User-Agent": "Atom-Lens-Desktop"})
    with opener.open(request, timeout=30) as response, path.open("xb") as output:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise UpdateCancelled("已取消下载")
            chunk = response.read(65536)
            if not chunk:
                break
            written += len(chunk)
            if written > total:
                raise ValueError("安装包校验失败")
            digest.update(chunk)
            output.write(chunk)
            if on_progress is not None:
                on_progress(written, total)
    if cancel_event is not None and cancel_event.is_set():
        raise UpdateCancelled("已取消下载")
    if written != total or digest.hexdigest() != offer["sha256"]:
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
            metadata.get("build", 0) != offer["build"] or
            (offer.get("target") and metadata.get("target") != offer["target"])):
        raise ValueError("安装包校验失败")
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(candidate)],
                   check=True, timeout=90, capture_output=True)


class DesktopUpdates:
    def __init__(self, metadata: Path) -> None:
        self.metadata = metadata
        self.offer: dict[str, Any] | None = None
        self.last_check: dict[str, Any] | None = None
        self.lock = threading.Lock()
        self.installing = False
        self.state = "idle"
        self.downloaded = 0
        self.total = 0
        self.percent = 0.0
        self.speed = 0.0
        self.error = ""
        self.active_version = ""
        self.active_filename = ""
        self.cancel_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.staged: dict[str, Any] | None = None
        self.applied = False

    def _status_unlocked(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "downloaded": self.downloaded,
            "total": self.total,
            "percent": round(self.percent, 1),
            "speed": int(self.speed),
            "version": self.active_version,
            "filename": self.active_filename,
            "error": self.error,
        }

    def install_status(self) -> dict[str, Any]:
        with self.lock:
            return self._status_unlocked()

    def _cleanup_staged_unlocked(self) -> None:
        if self.staged is not None and not self.applied:
            shutil.rmtree(self.staged["work"], ignore_errors=True)
            self.staged = None

    def cleanup(self) -> None:
        with self.lock:
            self.cancel_event.set()
            self._cleanup_staged_unlocked()

    def check(self) -> dict[str, Any]:
        """Fetch public releases without disturbing an active update download."""
        with self.lock:
            if self.state in {"downloading", "verifying", "staging", "staged", "applying"} and self.last_check is not None:
                return dict(self.last_check)
            self.offer = None
            try:
                build = json.loads(self.metadata.read_text(encoding="utf-8"))
                version, target = build["version"], build["target"]
                revision = build.get("build", 0)
                current = version_key(version)
                if (current is None or target not in supported_targets or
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
            result: dict[str, Any] = {"currentVersion": version, "preview": build.get("preview"), "build": revision}
            if self.offer:
                result["update"] = {key: self.offer[key] for key in ("version", "filename", "build", "size", "notes")}
                result["update"]["canInstall"] = self.offer["sha256"] is not None and self.install_location() is not None
            self.last_check = dict(result)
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

    def _run_install(self, offer: dict[str, Any], location: Path, cancel_event: threading.Event) -> None:
        work = None
        staged_ready = False
        started_at = time.monotonic()
        last_time = started_at
        last_bytes = 0

        def on_progress(written: int, total: int) -> None:
            nonlocal last_time, last_bytes
            now = time.monotonic()
            dt = now - last_time
            with self.lock:
                self.downloaded = written
                self.total = total
                self.percent = min(100.0, (written * 100.0 / total) if total > 0 else 0.0)
                if dt >= 0.2:
                    inst_speed = (written - last_bytes) / dt
                    self.speed = inst_speed if self.speed <= 0 else self.speed * 0.65 + inst_speed * 0.35
                    last_time = now
                    last_bytes = written
                elif now > started_at:
                    self.speed = written / (now - started_at)

        try:
            work_parent = location.parent if sys.platform == "darwin" else os.environ.get("TEMP")
            work = Path(tempfile.mkdtemp(prefix="atomlens-update-", dir=work_parent))
            installer = work / ("update.dmg" if sys.platform == "darwin" else "AtomLens-Update.exe")
            download_installer(offer, installer, on_progress=on_progress, cancel_event=cancel_event)
            if cancel_event.is_set():
                raise UpdateCancelled("已取消下载")
            with self.lock:
                self.state = "verifying"
                self.downloaded = offer["size"]
                self.total = offer["size"]
                self.percent = 100.0
                self.speed = 0.0
            if cancel_event.is_set():
                raise UpdateCancelled("已取消下载")
            with self.lock:
                self.state = "staging"
            if sys.platform == "darwin":
                candidate = work / location.name
                stage_mac_app(installer, candidate, offer)
                installer.unlink()
                updater = work / "MacUpdater"
                shutil.copy2(self.metadata.parent / "native/MacUpdater", updater)
                command: Any = [str(updater), str(os.getppid()), str(location), str(candidate)]
                options: dict[str, Any] = {"start_new_session": True}
            else:
                command = subprocess.list2cmdline([str(installer), "/S", f"/UPDATE={os.getppid()}"])
                command += f" /D={location}"  # NSIS requires the unquoted /D parameter last.
                options = {"executable": str(installer),
                           "creationflags": getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
            if cancel_event.is_set():
                raise UpdateCancelled("已取消下载")
            with self.lock:
                self.staged = {"work": work, "command": command, "options": options, "offer": offer}
                self.state = "staged"
                self.percent = 100.0
                self.installing = False
            staged_ready = True
        except UpdateCancelled:
            with self.lock:
                self.state = "cancelled"
                self.speed = 0.0
                self.error = ""
                self.installing = False
        except ValueError as error:
            with self.lock:
                self.state = "error"
                self.speed = 0.0
                self.error = str(error)
                self.installing = False
        except (OSError, subprocess.SubprocessError):
            with self.lock:
                self.state = "error"
                self.speed = 0.0
                self.error = "无法准备更新，请重试或手动下载安装包。"
                self.installing = False
        finally:
            if not staged_ready and work is not None:
                shutil.rmtree(work, ignore_errors=True)

    def start_install(self) -> dict[str, Any]:
        with self.lock:
            if self.state in {"downloading", "verifying", "staging", "applying"}:
                return self._status_unlocked()
            offer = self.offer
            if self.state == "staged" and self.staged is not None and self.staged["offer"] == offer:
                return self._status_unlocked()
            location = self.install_location()
            if offer is None or offer["sha256"] is None or location is None:
                raise ValueError("此更新需要手动安装。")
            self._cleanup_staged_unlocked()
            self.installing = True
            self.applied = False
            self.state = "downloading"
            self.downloaded = 0
            self.total = offer["size"]
            self.percent = 0.0
            self.speed = 0.0
            self.error = ""
            self.active_version = offer["version"]
            self.active_filename = offer["filename"]
            self.cancel_event = threading.Event()
            worker = threading.Thread(target=self._run_install, args=(dict(offer), location, self.cancel_event), daemon=True)
            self.worker = worker
            status = self._status_unlocked()
        worker.start()
        return status

    def cancel_install(self) -> dict[str, Any]:
        with self.lock:
            if self.state in {"downloading", "verifying", "staging"}:
                self.cancel_event.set()
            elif self.state == "staged" and not self.applied:
                self._cleanup_staged_unlocked()
                self.state = "cancelled"
                self.speed = 0.0
                self.error = ""
            return self._status_unlocked()

    def apply_install(self) -> dict[str, Any]:
        with self.lock:
            if self.applied:
                return self._status_unlocked()
            if self.state != "staged" or self.staged is None:
                raise ValueError("更新安装包尚未准备完成。")
            staged = self.staged
            self.state = "applying"
            self.applied = True
        try:
            subprocess.Popen(staged["command"], cwd=staged["work"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **staged["options"])
        except (OSError, subprocess.SubprocessError) as error:
            shutil.rmtree(staged["work"], ignore_errors=True)
            with self.lock:
                self.staged = None
                self.applied = False
                self.state = "error"
                self.error = "无法启动更新安装程序，请重试或手动下载安装包。"
            raise ValueError("无法启动更新安装程序，请重试或手动下载安装包。") from error
        return self.install_status()

    def install(self) -> None:
        self.start_install()
        worker = self.worker
        if worker is not None:
            worker.join()
        status = self.install_status()
        if status["state"] == "error":
            raise ValueError(status["error"] or "无法准备更新，请重试或手动下载安装包。")
        if status["state"] != "staged":
            raise ValueError("更新已取消。")
        self.apply_install()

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
