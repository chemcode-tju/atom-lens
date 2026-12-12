"""Local, opt-in control of one already open Atom Lens desktop tab.

Only a random tab handle, an independent capability and a loopback port are
registered. Coordinates, commands and previews stay in memory. No entry is
created by opening a file, installing the plugin, or listing shared tabs.
"""
from __future__ import annotations

# Configuration
bridge_route = "/atom-lens/shared-tab"
request_limit = 262144
reply_limit = 8 * 1024 * 1024

from http.client import HTTPConnection, HTTPException
from pathlib import Path
from threading import RLock
from typing import Any
import json
import os
import re
import secrets
import sys

from path_access import StructurePaths
from viewer_schema import by_name, descriptor, record, validate
from viewer_sessions import ViewerSessions, check_args, reply

Data = dict[str, Any]
prefix = "desktop-"
key_pattern = re.compile(r"desktop-[a-zA-Z0-9_-]{32}")
list_tool = descriptor(
    "list_shared_structures", "List shared Atom Lens tabs",
    "List only desktop tabs the user explicitly shared with local Codex. Use the returned session with inspect_structure, analyze_structure, control_structure, render_structure or get_structure_state. Desktop references use frame numbers, not additional file paths.",
    record({}),
)


def directory() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path.home() / ".local/state"
    return base / "Atom Lens/mcp-tabs"


def check_directory(folder: Path) -> None:
    info = folder.lstat()
    if folder.is_symlink() or not folder.is_dir() or (os.name == "posix" and
            (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise ValueError("A private Atom Lens session directory is required.")


def check_shared(name: str, args: Data) -> str:
    """A tab grants access to its current document, never a second path."""
    if not isinstance(name, str) or name not in by_name or not isinstance(args, dict):
        raise ValueError("Unknown shared tab operation.")
    check_args(name, args)
    key = args.get("session")
    if not isinstance(key, str) or not key_pattern.fullmatch(key):
        raise ValueError("Invalid shared tab.")
    if "path" in args or "referencePath" in args.get("analysis", {}) or any(
        "path" in item for item in args.get("scene", {}).get("overlays", [])
    ):
        raise ValueError("Shared tabs accept references from the same trajectory. Use a sidebar session to open other files.")
    return key


class SharedTabs:
    """One bounded mailbox per shared tab, independent of local/SSH workers."""

    def __init__(self, port: int, folder: Path | None = None) -> None:
        self.port = port
        self.folder = folder or directory()
        self.sessions = ViewerSessions(StructurePaths())
        self.secrets: dict[str, str] = {}
        self.lock = RLock()

    def share(self) -> Data:
        with self.lock:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            check_directory(self.folder)
            info = self.sessions.create(prefix=prefix)
            key = info["session"]
            token = secrets.token_urlsafe(32)
            with (self.folder / key).open("x", encoding="utf-8") as stream:
                if os.name == "posix":
                    os.fchmod(stream.fileno(), 0o600)
                json.dump({"port": self.port, "capability": token}, stream)
            self.secrets[key] = token
            for expired in set(self.secrets) - set(self.sessions.store):
                self.revoke(expired)
            return info

    def revoke(self, key: str) -> None:
        with self.lock:
            if self.secrets.pop(key, None) is not None:
                self.sessions.store.pop(key, None)
                (self.folder / key).unlink(missing_ok=True)

    def close(self) -> None:
        with self.lock:
            for key in list(self.secrets):
                self.revoke(key)

    def sync(self, args: Data) -> Data:
        with self.lock:
            key = args.get("session")
            if key not in self.secrets:
                raise ValueError("Tab is no longer shared.")
            result = self.sessions.call("structure_session_sync", args)
            if self.sessions.store[key].closed:
                self.revoke(key)
            return result

    def call(self, name: str, args: Data, capability: str) -> Data:
        with self.lock:
            key = check_shared(name, args)
            token = self.secrets.get(key)
            if not token or not isinstance(capability, str) or not capability.isascii() or not secrets.compare_digest(token, capability):
                raise ValueError("Tab is no longer shared.")
            return self.sessions.call(name, args)


def exchange(folder: Path, name: str, args: Data) -> Data:
    key = check_shared(name, args)
    entry = folder / key
    try:
        check_directory(folder)
        if entry.is_symlink() or not entry.is_file() or entry.stat().st_size > 512:
            raise ValueError("Unknown shared tab.")
        data = json.loads(entry.read_text(encoding="utf-8"))
        port, token = data["port"], data["capability"]
        if type(port) is not int or not 1024 <= port <= 65535 or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
            raise ValueError("Invalid local session record.")
        payload = json.dumps({"name": name, "arguments": args}, ensure_ascii=False, allow_nan=False).encode()
        if len(payload) > request_limit:
            raise ValueError("Shared command too large.")
        connection = HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            connection.request("POST", bridge_route, body=payload, headers={
                "Content-Type": "application/json", "X-Atom-Lens-Tab": token})
            response = connection.getresponse()
            body = response.read(reply_limit + 1)
            if len(body) > reply_limit:
                raise ValueError("Desktop reply too large.")
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError("Invalid desktop reply.")
            if response.status != 200:
                raise ValueError(result.get("error", "Tab is no longer shared."))
            return result
        finally:
            connection.close()
    except (OSError, TypeError, KeyError, HTTPException, json.JSONDecodeError) as error:
        raise ValueError("Desktop tab is unavailable. Ask the user to share it again.") from error


def shared_list(args: Data, folder: Path | None = None) -> Data:
    """Discover only active, explicitly linked viewers on this machine."""
    validate(args, list_tool["inputSchema"])
    folder = folder or directory()
    tabs = []
    if folder.exists():
        check_directory(folder)
        for entry in sorted(folder.iterdir()):
            if not key_pattern.fullmatch(entry.name):
                continue
            try:
                report = exchange(folder, "get_structure_state", {"session": entry.name})["structuredContent"]
            except (KeyError, ValueError):
                continue  # Stale registration from an interrupted desktop process.
            if report.get("connection") not in {"connected", "stale"}:
                continue
            state = report["state"]
            tabs.append({"session": entry.name, "revision": report["revision"], "connection": report["connection"],
                         **{key: state.get(key) for key in ("name", "frame", "atomCount", "visible", "selectionCount")}})
    return reply({"tabs": tabs})
