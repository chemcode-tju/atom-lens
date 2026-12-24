"""Route user-approved exports to one live Mac. Never consume the legacy shared inbox."""
from __future__ import annotations

# Configuration
heartbeat_timeout = 15
request_lifetime = 600
status_lifetime = 3600

from pathlib import Path
from typing import Any
import base64
import json
import os
import re
import stat
import tempfile
import time
import uuid

device_models = {"Mac", "Mac mini", "Mac Studio", "Mac Pro", "MacBook", "MacBook Air", "MacBook Pro", "iMac", "iMac Pro"}
offline = "目标 Mac 已离线或重新连接，请刷新并重新选择"
invalid_target = "请先配对此 Mac，或明确选择一台在线 Mac"
request_name = re.compile(r"([0-9a-f]{32})\.([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\.(request|status)")


def valid_hex(value: object, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and re.fullmatch("[0-9a-f]+", value) is not None


def private_directory(path: Path, create: bool = False) -> Path:
    """Reject links and shared inboxes, including pre-created paths."""
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("保存队列目录权限不安全")
    return path


def export_folder(create: bool = False) -> Path:
    parent = Path.home() / ".cache" / "structure-viewer"
    if create:
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError("保存队列目录权限不安全")
    return private_directory(parent / "mac-receivers-v2", create)


def write_private(path: Path, text: str) -> None:
    """Publish a complete, owner-only message on the same filesystem."""
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".stage-", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(text)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def read_private(path: Path, limit: int | None = None) -> str:
    for attempt in range(3):
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, encoding="utf-8") as file:
            info = os.fstat(file.fileno())
            if info.st_nlink == 0 and attempt < 2:
                # write_private() atomically replaced this path between open() and fstat().
                continue
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or info.st_mode & 0o077 or (limit is not None and info.st_size > limit)):
                raise ValueError("无效的保存队列文件")
            return file.read()
    raise ValueError("无效的保存队列文件")


def receiver_info(folder: Path) -> dict[str, str] | None:
    """Only return fixed model names and public routing identifiers to the widget."""
    try:
        heartbeat = private_directory(folder) / "online.json"
        if not -heartbeat_timeout < time.time() - heartbeat.lstat().st_mtime < heartbeat_timeout:
            return None
        info = json.loads(read_private(heartbeat, 1024))
        if (not isinstance(info, dict) or info.get("protocol") != 2 or info.get("receiver") != folder.name
                or not valid_hex(folder.name, 64) or not valid_hex(info.get("session"), 32)
                or not valid_hex(info.get("pairHash"), 64) or info.get("model") not in device_models):
            return None
        return {key: info[key] for key in ("receiver", "session", "model", "pairHash")}
    except (OSError, ValueError, TypeError):
        return None


def online_receivers() -> list[dict[str, str]]:
    if os.name != "posix":
        return []
    try:
        folders = list(export_folder().iterdir())
    except FileNotFoundError:
        return []
    devices = [item for folder in folders if valid_hex(folder.name, 64) and (item := receiver_info(folder))]
    return sorted(devices, key=lambda device: (device["model"], device["receiver"]))


def target_folder(receiver: str, session: str, *, live: bool = True) -> Path:
    if not valid_hex(receiver, 64) or not valid_hex(session, 32) or os.name != "posix":
        raise ValueError(invalid_target)
    try:
        folder = private_directory(export_folder() / receiver)
    except FileNotFoundError as error:
        raise ValueError(offline) from error
    if live and (receiver_info(folder) or {}).get("session") != session:
        raise ValueError(offline)
    return folder


def prepare_local_snapshot(arguments: dict[str, Any]) -> dict[str, str]:
    from snapshot import validate_name
    name = arguments.get("name", "")
    if not isinstance(name, str):
        raise ValueError("无效的文件名")
    validate_name(name)
    with tempfile.TemporaryDirectory(prefix="structure-stage-") as temporary:
        path = Path(temporary) / name
        path.write_bytes(base64.b64decode(arguments.get("data", ""), validate=True))
        return prepare_local_file(path, name, arguments)


def prepare_local_file(path: Path, name: str, arguments: dict[str, Any]) -> dict[str, str]:
    """Bind each export to both the physical receiver and its current SSH connection."""
    from snapshot import validate_file
    validate_file(path, name)
    receiver, session = arguments.get("receiver", ""), arguments.get("session", "")
    folder = target_folder(receiver, session)
    ticket = {"id": str(uuid.uuid4()), "receiver": receiver, "session": session}
    prefix = f"{session}.{ticket['id']}"
    data = folder / f"{prefix}.request"
    status = folder / f"{prefix}.status"
    message = dict(ticket, name=name, language="en" if arguments.get("language") == "en" else "zh-CN",
                   data=base64.b64encode(path.read_bytes()).decode("ascii"))
    write_private(status, "pending")
    try:
        write_private(data, json.dumps(message, ensure_ascii=False))
        target_folder(receiver, session)  # A reconnect during a large write invalidates the request.
    except Exception:
        data.unlink(missing_ok=True)
        status.unlink(missing_ok=True)
        raise
    return ticket


def snapshot_save_status(arguments: dict[str, Any]) -> dict[str, str]:
    identifier = arguments.get("id")
    if not isinstance(identifier, str) or str(uuid.UUID(identifier)) != identifier:
        raise ValueError("无效的保存请求")
    session = arguments.get("session", "")
    folder = target_folder(arguments.get("receiver", ""), session, live=False)
    path = folder / f"{session}.{identifier}.status"
    try:
        status = read_private(path, 32)
    except FileNotFoundError as error:
        raise ValueError("快照请求不存在或已过期") from error
    if status in {"pending", "choosing"} and (receiver_info(folder) or {}).get("session") != session:
        status = "disconnected"
    if status not in {"pending", "choosing", "saved", "cancelled", "error", "expired", "disconnected"}:
        raise ValueError("无效的保存请求")
    return {"status": status}
