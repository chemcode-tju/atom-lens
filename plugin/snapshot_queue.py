"""One authenticated SSH stdio channel per Mac. No network listener or shared inbox."""
from __future__ import annotations

# Configuration
poll_interval = 2
protocol = 2

from pathlib import Path
import fcntl
import json
import os
import secrets
import select
import stat
import sys
import threading
import time

from local_export import (device_models, export_folder, private_directory, read_private, request_lifetime,
                          request_name, status_lifetime, valid_hex, write_private)


def cleanup(folder: Path, session: str) -> None:
    """Remove stranded packets after a reconnect, never replay an old dialog."""
    now = time.time()
    for entry in folder.iterdir():
        match = request_name.fullmatch(entry.name)
        if match is None:
            if entry.name.startswith(".stage-"):
                try:
                    if now - entry.lstat().st_mtime > status_lifetime:
                        entry.unlink()
                except FileNotFoundError:
                    pass
            continue
        connection, _, kind = match.groups()
        try:
            age = now - entry.lstat().st_mtime
            if kind == "request" and (session != connection or age > request_lifetime):
                entry.unlink()
                write_private(entry.with_suffix(".status"), "expired")
            elif kind == "status" and age > status_lifetime:
                entry.unlink()
        except FileNotFoundError:
            continue


def claim(folder: Path, receiver: str, session: str) -> str | None:
    def queued_at(path: Path) -> tuple[int, str]:
        try:
            return path.lstat().st_mtime_ns, path.name
        except FileNotFoundError:
            return 0, path.name

    for path in sorted(folder.glob(f"{session}.*.request"), key=queued_at):
        match = request_name.fullmatch(path.name)
        if not match:
            continue
        identifier = match[2]
        status = path.with_suffix(".status")
        try:
            if time.time() - path.lstat().st_mtime > request_lifetime:
                write_private(status, "expired")
                continue
            payload = json.loads(read_private(path))
            if (not isinstance(payload, dict) or payload.get("id") != identifier or payload.get("receiver") != receiver
                    or payload.get("session") != session or read_private(status, 32) != "pending"):
                raise ValueError("Mismatched save request")
        except FileNotFoundError:
            continue
        except (ValueError, OSError):
            write_private(status, "error")
            continue
        finally:
            path.unlink(missing_ok=True)
        write_private(status, "choosing")
        payload.update(kind="snapshot", protocol=2)
        print(json.dumps(payload), flush=True)
        return identifier
    return None


def read_stdin_line(fd: int, inbox: bytearray, timeout: float, limit: int = 2048) -> str | None:
    """Read one UTF-8 line directly from stdin fd so select() never misses buffered lines."""
    def take_line() -> str | None:
        newline = inbox.find(b"\n")
        if newline < 0:
            return None
        if newline + 1 > limit:
            raise ValueError("Oversized stdin message")
        raw = bytes(inbox[:newline + 1])
        del inbox[:newline + 1]
        return raw.decode("utf-8")

    ready = take_line()
    if ready is not None:
        return ready
    deadline = time.monotonic() + timeout
    while True:
        remaining = max(0.0, deadline - time.monotonic())
        readable, _, _ = select.select([fd], [], [], remaining)
        if not readable:
            return ""
        chunk = os.read(fd, 4096)
        if not chunk:
            return None
        inbox.extend(chunk)
        ready = take_line()
        if ready is not None:
            return ready
        if len(inbox) > limit:
            raise ValueError("Oversized stdin message")
        if time.monotonic() >= deadline:
            return ""


def serve(folder: Path, identity: dict, inbox: bytearray | None = None) -> None:
    receiver, session = identity["receiver"], secrets.token_hex(16)
    fd = sys.stdin.fileno()
    inbox = bytearray() if inbox is None else inbox
    online = folder / "online.json"
    stop = threading.Event()

    def heartbeat() -> None:
        # SSH backpressure on a large movie must not make this Mac appear offline.
        while not stop.wait(poll_interval):
            try:
                os.utime(online, follow_symlinks=False)
            except OSError:
                stop.set()

    cleanup(folder, session)
    write_private(online, json.dumps({**identity, "session": session}))
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    pending = None
    sweep = time.monotonic()
    try:
        print(json.dumps({"kind": "ready", "protocol": 2, "receiver": receiver, "session": session}), flush=True)
        while not stop.is_set():
            line = read_stdin_line(fd, inbox, poll_interval, 2048)
            if line is None:
                break
            eof = False
            while line:
                reply = json.loads(line)
                if (pending and reply.get("id") == pending and reply.get("receiver") == receiver
                        and reply.get("session") == session and reply.get("status") in {"saved", "cancelled", "error"}):
                    write_private(folder / f"{session}.{pending}.status", reply["status"])
                    pending = None
                line = read_stdin_line(fd, inbox, 0.0, 2048)
                if line is None:
                    eof = True
                    break
            if eof:
                break
            if time.monotonic() - sweep > 60:
                cleanup(folder, session)
                sweep = time.monotonic()
            if pending is None:
                pending = claim(folder, receiver, session)
    finally:
        stop.set()
        thread.join(timeout=2)
        online.unlink(missing_ok=True)
        if pending:
            write_private(folder / f"{session}.{pending}.status", "error")
        cleanup(folder, "")


def watch() -> None:
    """Require a v2 handshake. Old helpers must never take a request from another Mac."""
    fd = sys.stdin.fileno()
    inbox = bytearray()
    handshake = read_stdin_line(fd, inbox, 10.0, 2048)
    if not handshake:
        raise SystemExit(42)
    identity = json.loads(handshake)
    if (not isinstance(identity, dict) or set(identity) != {"protocol", "receiver", "model", "pairHash"}
            or identity["protocol"] != 2 or not valid_hex(identity["receiver"], 64)
            or not valid_hex(identity["pairHash"], 64) or identity["model"] not in device_models):
        raise SystemExit(42)
    folder = private_directory(export_folder(create=True) / identity["receiver"], create=True)
    fd_lock = os.open(folder / "receiver.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd_lock, "r+b") as lock:
        info = os.fstat(fd_lock)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
            raise ValueError("Invalid receiver lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        serve(folder, identity, inbox)


def main() -> None:
    try:
        watch()
    except (BrokenPipeError, KeyboardInterrupt):
        pass


if __name__ == "__main__":
    main()
