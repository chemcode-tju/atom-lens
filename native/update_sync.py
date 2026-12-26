"""Synchronize the managed Atom Lens runtimes once the replacement Mac app starts."""
from __future__ import annotations

# Configuration
maximum_parallel_updates = 3

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
import hashlib
import json
import sys
import threading

from desktop_backend import DesktopSessions, bootstrap
from desktop_profiles import LocalSettingsFile, ProfileStore
from desktop_updates import version_key
from remote_bootstrap import runtime_digest, sync_local


def installed_release(resources: Path) -> str:
    """Do not deploy from disk images, preview builds, test hosts or the source tree."""
    if sys.platform == "darwin":
        app = resources.resolve().parents[1]
        if (app.parent not in (Path("/Applications"), Path.home() / "Applications")
                or app.suffix != ".app" or not (app / "Contents/MacOS/AtomLens").is_file()):
            return ""
        target_prefix = "macOS-"
    elif sys.platform == "win32":
        install = resources.resolve().parents[2]
        if (not (install / "Uninstall.exe").is_file()
                or not (install / "app/AtomLens.exe").is_file()):
            return ""
        target_prefix = "Windows-"
    else:
        return ""
    try:
        release = json.loads((resources / "desktop-release.json").read_text(encoding="utf-8"))
        build = release.get("build")
        if (not version_key(release.get("version")) or release.get("preview") is not None
                or type(build) is not int or build < 0
                or not release.get("target", "").startswith(target_prefix)):
            return ""
        return f"{release['version']}+{build}/{runtime_digest(resources)}"
    except (OSError, ValueError, AttributeError):
        return ""


def target_profiles(store: ProfileStore) -> dict[str, dict | None]:
    """Only contact hosts with a recorded deployment or an existing restore preference."""
    saved = store.read()
    targets: dict[str, dict | None] = {"local": None} if sys.platform == "darwin" else {}
    seen = set()
    for profile in saved["profiles"]:
        if profile.get("sftp") and not profile.get("codexInstalled"):
            continue
        if not (profile.get("backendInstalled") or profile.get("codexInstalled")
                or profile["id"] in saved["reconnectProfiles"]):
            continue
        key = DesktopSessions.connection_key(profile)
        if key not in seen:
            targets[profile["id"]] = profile
            seen.add(key)
    return targets


def target_id(profile: dict | None) -> str:
    if not profile:
        return "local"
    key = json.dumps(DesktopSessions.connection_key(profile)).encode()
    return hashlib.sha256(key).hexdigest()


class UpdateSync:
    """Schedule independent deployments and persist only validated per-target receipts."""

    def __init__(self, resources: Path, profiles: ProfileStore, sessions: DesktopSessions) -> None:
        self.resources = resources
        self.profiles = profiles
        self.sessions = sessions
        self.receipts = LocalSettingsFile(profiles.path.with_name("update-sync.json"))
        self.release = installed_release(resources)
        self.lock = threading.RLock()
        self.results: dict[str, dict] = {}
        self.jobs: dict[str, threading.Event] = {}

    def status(self) -> dict:
        with self.lock:
            has_targets = bool(self.results)
        if not has_targets and self.release:
            try:
                has_targets = bool(target_profiles(self.profiles))
            except (OSError, ValueError):
                has_targets = False
        with self.lock:
            return {"supported": bool(self.release), "running": bool(self.jobs),
                    "hasTargets": has_targets,
                    "targets": [dict(row) for row in self.results.values()]}

    def completed(self) -> set[str]:
        try:
            data = json.loads(self.receipts.path.read_text())
            if data.get("release") == self.release:
                return set(data["completed"])
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            pass
        return set()

    def start(self, *, automatic: bool = False, identifier: str = "") -> dict:
        """An explicit retry is resolved against the saved list, never caller-supplied SSH data."""
        with self.lock:
            if not self.release or self.jobs:
                return self.status()
            targets = target_profiles(self.profiles)
            if identifier:
                if identifier not in targets:
                    raise ValueError("此服务器配置已移除，请作为新配置保存")
                targets = {identifier: targets[identifier]}
            else:
                self.results.clear()
            done = self.completed() if automatic else set()
            tasks = {key: item for key, item in targets.items() if target_id(item) not in done}
            if not tasks:
                return self.status()
            for key, profile in tasks.items():
                self.results[key] = {"id": key, "name": profile["name"] if profile else "Local",
                                     "status": "running"}
                self.jobs[key] = threading.Event()
            threading.Thread(target=self.run, args=(tasks, automatic), daemon=True, name="runtime-sync").start()
            return self.status()

    def wait_for(self, profile: dict) -> None:
        """Let unrelated hosts and local file opens proceed while this host upgrades."""
        with self.lock:
            event = self.jobs.get(profile.get("id"))
        if event:
            event.wait()

    def run(self, tasks: dict, automatic: bool) -> None:
        """A second window launching simultaneously must not trigger a second restart."""
        try:
            with self.receipts.locked():
                completed = self.completed()
                if not automatic:
                    completed.difference_update(map(target_id, tasks.values()))
                    self.receipts.write({"release": self.release, "completed": sorted(completed)})
                with ThreadPoolExecutor(max_workers=maximum_parallel_updates) as pool:
                    queued = {}
                    for key, item in tasks.items():
                        if target_id(item) in completed:
                            self.finish(key, {"status": "current"})
                        else:
                            queued[pool.submit(self.update, item)] = key
                    for future in as_completed(queued):
                        key = queued[future]
                        try:
                            row = future.result()
                            completed.add(target_id(tasks[key]))
                            self.receipts.write({"release": self.release, "completed": sorted(completed)})
                        except Exception as error:
                            # Do not persist SSH messages, usernames or paths.
                            row = {"status": "failed", "error": str(error)[:500]}
                        self.finish(key, row)
        except Exception as error:
            for key in tasks:
                self.finish(key, {"status": "failed", "error": str(error)[:500]})

    def finish(self, key: str, row: dict) -> None:
        with self.lock:
            event = self.jobs.pop(key, None)
            if event:
                self.results[key].update(row)
                event.set()

    def update(self, profile: dict | None) -> dict[str, Any]:
        if profile is None:
            result = sync_local(self.resources)
        else:
            viewer = not profile.get("sftp") and (profile.get("backendInstalled") or not profile.get("codexInstalled"))
            result = {"skipped": True}
            if viewer:
                result = bootstrap(profile, install=True, managed_only=True)
                if not result.get("skipped"):
                    if result.get("runtimeHash") != self.release.split("/")[-1]:
                        raise RuntimeError("服务器后端更新校验失败")
                    self.profiles.record(profile, backend_installed=True)
                    if result.get("backendChanged"):
                        self.sessions.refresh_backend(profile, result["python"])
            if profile.get("codexInstalled"):
                plugin = bootstrap(profile, install=True, managed_only=True, integration="codex")
                if not plugin.get("skipped"):
                    self.profiles.record(profile, plugin.get("codexManaged") if plugin.get("codexInstalled") is not None else None)
                    result = plugin
                elif result.get("skipped"):
                    result = plugin
        if result.get("skipped"):
            return {"status": "newer" if result.get("newer") else "skipped"}
        if result.get("runtimeHash") != self.release.split("/")[-1]:
            raise RuntimeError("服务器后端更新校验失败")
        if (profile is None or result.get("codexManaged")) and not (
                result.get("codexSynced") and result.get("codexVerified")):
            raise RuntimeError("Codex 插件更新未通过注册和缓存校验")
        live = result.get("codexLive", {})
        return {"status": "reconnect" if live.get("needsReconnect") else "verified",
                "version": result["version"], "plugin": bool(result.get("codexVerified")),
                "external": result.get("codexInstalled") is True and not result.get("codexManaged"),
                "disabled": result.get("codexEnabled") is False, "live": live}
