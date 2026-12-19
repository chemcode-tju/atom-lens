"""Reload a managed POSIX MCP between requests without dropping the client's pipes.

Only the process that owns the stream may replace itself. The update request
contains a nonce and a digest, never a command, interpreter, PID or path.
"""
from __future__ import annotations

# Configuration
poll_seconds = 0.8
ack_timeout = 6.0

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO
import hashlib
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid


def managed(root: Path) -> bool:
    return os.name == "posix" and (root / "native/remote_bootstrap.py").is_file() and (
        (root / ".atom-lens-managed").is_file() or (root / "desktop-release.json").is_file())


def state_dir(root: Path) -> Path:
    """Keep update signals separate across installations and cluster login nodes."""
    identity = f"{socket.gethostname()}\n{root.resolve()}"
    key = hashlib.sha256(identity.encode()).hexdigest()[:24]
    directory = Path.home() / ".cache/atom-lens/mcp" / key
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if directory.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OSError("MCP status directory is not private")
    return directory


def ticket(directory: Path) -> tuple[str, str]:
    try:
        with (directory / "reload").open("rb") as stream:
            text = stream.read(100).decode("ascii")
        match = re.fullmatch(r"([0-9a-f]{32}) ([0-9a-f]{64})", text)
        if match:
            return match[1], match[2]
    except (OSError, UnicodeError):
        pass
    return "", ""


def sessions(directory: Path) -> dict[int, dict]:
    """A locked file is a live acknowledgement. Ignore and prune expired leases."""
    import fcntl
    active = {}
    for path in directory.glob("*.lease"):
        if not re.fullmatch(r"[0-9]+-[0-9a-f]{32}\.lease", path.name) or path.is_symlink() or not path.is_file():
            continue
        try:
            with path.open("r+b") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    info = json.loads(handle.read(1024))
                    if type(info["pid"]) is int and info["pid"] > 1 and path.name == f"{info['pid']}-{info['boot']}.lease":
                        active[info["pid"]] = info
                else:
                    path.unlink(missing_ok=True)
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return active


def direct_launchers(root: Path) -> set[int] | None:
    """Count legacy Codex children without sending any signal to a discovered PID."""
    if os.name != "posix":
        return set()
    try:
        table = subprocess.run(["/bin/ps", "-axww", "-o", "uid=,pid=,ppid=,command="],
                               capture_output=True, text=True, errors="replace", timeout=6, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    own = {}
    for row in table.stdout.splitlines():
        fields = row.strip().split(None, 3)
        if len(fields) == 4 and fields[0] == str(os.getuid()) and fields[1].isdecimal() and fields[2].isdecimal():
            own[int(fields[1])] = (int(fields[2]), fields[3])
    suffix = f" -B {root / 'plugin/server.py'}"
    return {pid for pid, (parent, command) in own.items()
            if command.endswith(suffix) and re.search(r"(?:^|/)codex(?:\s+(?:-c|--config)\s+\S+)*\s+app-server(?:\s|$)", own.get(parent, (0, ""))[1])}


def acknowledge(directory: Path, lease: Path, generation: str, digest: str) -> None:
    """Leave one receipt even if a short-lived client finishes before the next poll."""
    if not generation or ticket(directory) != (generation, digest):
        return
    try:
        (directory / f"{generation}.acks" / lease.name).touch(mode=0o600, exist_ok=False)
    except OSError:
        # The updater may already be gone. Its absence must never block startup.
        pass


def request_reload(root: Path, digest: str, *, timeout: float = ack_timeout) -> dict:
    """Commit one generation and wait for the same live PIDs to acknowledge new code."""
    if not managed(root) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid Atom Lens runtime")
    directory = state_dir(root)
    before = sessions(directory)
    launched = direct_launchers(root)
    # A process started between inventory and publication must also see the request.
    before.update(sessions(directory))
    generation = uuid.uuid4().hex
    receipts = directory / f"{generation}.acks"
    receipts.mkdir(mode=0o700)
    ready: set[int] = set()
    try:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as pending:
            pending.write(f"{generation} {digest}".encode("ascii"))
        Path(pending.name).replace(directory / "reload")
        deadline = time.monotonic() + timeout
        while ready != before.keys():
            for path in receipts.iterdir():
                match = re.fullmatch(r"([0-9]{1,12})-([0-9a-f]{32})\.lease", path.name)
                if match and (pid := int(match[1])) in before and before[pid].get("boot") != match[2]:
                    ready.add(pid)
            if ready == before.keys() or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        after = sessions(directory)
        # A locked, current lease also works on filesystems where the receipt could not be written.
        ready.update(pid for pid, old in before.items() if pid in after
                     and after[pid].get("boot") != old.get("boot")
                     and after[pid].get("generation") == generation and after[pid].get("digest") == digest)
    finally:
        shutil.rmtree(receipts, ignore_errors=True)
    legacy = len((launched or set()) - before.keys() - after.keys())
    deferred = len((before.keys() & after.keys()) - ready)
    closed = len(before.keys() - ready - after.keys())
    return {"reloaded": len(ready), "pending": deferred, "legacy": legacy, "closed": closed,
            "unverified": launched is None, "needsReconnect": bool(legacy or deferred or closed or launched is None)}


def _lease(directory: Path, generation: str, digest: str) -> tuple[BinaryIO, Path]:
    """Publish a locked, non-inheritable lease only after imports have succeeded."""
    import fcntl
    pid, boot = os.getpid(), uuid.uuid4().hex
    path = directory / f"{pid}-{boot}.lease"
    handle = path.with_suffix(".starting").open("xb")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.write(json.dumps(dict(pid=pid, boot=boot, generation=generation, digest=digest)).encode())
        handle.flush()
        Path(handle.name).replace(path)
        return handle, path
    except BaseException:
        handle.close()
        Path(handle.name).unlink(missing_ok=True)
        raise


def managed_lines(root: Path, busy: Callable[[], bool]) -> Iterator[str]:
    """Consume raw stdin so exec cannot lose queued bytes in TextIOWrapper's read-ahead."""
    if not managed(root):
        yield from sys.stdin
        return
    sys.path.insert(0, str(root / "native"))
    from remote_bootstrap import runtime_digest
    try:
        directory = state_dir(root)
        generation, _ = ticket(directory)
        digest = runtime_digest(root)
        handle, path = _lease(directory, generation, digest)
        acknowledge(directory, path, generation, digest)
    except OSError:
        # A read-only HOME must never make the structure viewer unusable.
        yield from sys.stdin
        return
    descriptor = sys.stdin.fileno()
    pending = bytearray()
    next_check = time.monotonic() + poll_seconds
    try:
        while True:
            if time.monotonic() >= next_check and not pending:
                requested, expected = ticket(directory)
                if requested and requested != generation and not busy():
                    try:
                        if runtime_digest(root) != expected:
                            # A rollback or an invalid ticket must not cause a full hash on every poll.
                            generation = requested
                        else:
                            sys.stdout.flush()
                            os.execv(sys.executable, [sys.executable, "-B", str(root / "plugin/server.py")])
                    except OSError:
                        # Continue serving if the executable is temporarily unavailable.
                        pass
                next_check = time.monotonic() + poll_seconds
            delay = None if pending else max(0.0, next_check - time.monotonic())
            if not select.select([descriptor], [], [], delay)[0]:
                continue
            block = os.read(descriptor, 65536)
            if not block:
                if pending:
                    yield pending.decode("utf-8", errors="replace")
                break
            pending.extend(block)
            if b"\n" not in block:
                continue
            *lines, tail = pending.split(b"\n")
            pending = bytearray(tail)
            for line in lines:
                yield line.decode("utf-8", errors="replace")
    finally:
        handle.close()
        path.unlink(missing_ok=True)
