"""Device-local recent structures. No file grants, SSH credentials or atom data."""

from __future__ import annotations

# Configuration
maximum_records = 20
maximum_preview_chars = 98304
maximum_store_bytes = 6 * 1024 * 1024
maximum_paths_chars = 32768

import base64
import hashlib
import json
import re
import struct
from typing import Any, Callable

from desktop_profiles import LocalSettingsFile, endpoint_fields, valid_directory


def fingerprint(parts: list[Any]) -> str:
    """Build a stable identifier without storing SSH settings in the history file."""
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def source_key(profile: dict[str, Any] | None) -> str:
    if not profile:
        return "local"
    # A display name change or Python upgrade does not change a remote path.
    return fingerprint([*(profile.get(key, "") for key in endpoint_fields), bool(profile.get("sftp"))])


def valid_preview(value: object) -> str:
    """Only allow small, bounded PNGs. A missing thumbnail must not prevent reopening."""
    if not isinstance(value, str) or len(value) > maximum_preview_chars or not value.startswith("data:image/png;base64,"):
        return ""
    try:
        image = base64.b64decode(value.partition(",")[2], validate=True)
    except ValueError:
        return ""
    if (len(image) < 57 or not image.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            or not image.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")):
        return ""
    width, height = struct.unpack(">II", image[16:24])
    return value if 0 < width <= 400 and 0 < height <= 240 else ""


def normalized_record(source: str, label: str, path: str, companions: list[str], preview: str,
                      auto_paired: bool = False) -> dict[str, Any]:
    """Validate names syntactically only. In particular never stat an offline volume."""
    remote = source != "local"
    if remote and (not isinstance(source, str) or not re.fullmatch(r"[a-f0-9]{64}", source)):
        raise ValueError("无效的结构路径")
    if not isinstance(label, str) or len(label) > 320 or (remote and not label):
        raise ValueError("无效的结构路径")
    if not isinstance(companions, list) or len(companions) > 31:
        raise ValueError("无效的结构路径")
    paths = [path, *companions]
    if (not all(valid_directory(item, remote=remote) for item in paths)
            or sum(map(len, paths)) > maximum_paths_chars):
        raise ValueError("无效的结构路径")
    record = {"id": fingerprint([source, *paths]), "source": source, "label": label if remote else "",
              "path": path, "companions": companions, "preview": valid_preview(preview)}
    if auto_paired is True and companions:
        record["autoPaired"] = True
    return record


class RecentStructures(LocalSettingsFile):
    """Bounded MRU, updated under the same interprocess lock as desktop profiles."""

    def read_unlocked(self) -> dict[str, Any]:
        defaults = {"enabled": True, "layout": "grid", "items": []}
        unavailable = {**defaults, "enabled": False, "unavailable": True}
        try:
            if self.path.is_symlink() or self.path.stat().st_size > maximum_store_bytes or not self.path.is_file():
                return unavailable
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return defaults
        except (OSError, ValueError, RecursionError):
            return unavailable
        if (not isinstance(data, dict) or not isinstance(data.get("enabled"), bool)
                or not isinstance(data.get("items"), list)):
            return unavailable
        defaults["enabled"] = data.get("enabled") is not False
        defaults["layout"] = "list" if data.get("layout") == "list" else "grid"
        items = data.get("items")
        if not defaults["enabled"]:
            return defaults
        seen = set()
        for item in items[:maximum_records]:
            if not isinstance(item, dict):
                continue
            try:
                record = normalized_record(item.get("source"), item.get("label"), item.get("path"),
                                           item.get("companions"), item.get("preview"), item.get("autoPaired"))
            except ValueError:
                continue
            if record["id"] not in seen:
                defaults["items"].append(record)
                seen.add(record["id"])
        return defaults

    def update(self, request: dict[str, Any], connection: dict[str, Any] | None = None) -> dict[str, Any]:
        """Mutations never read, modify or delete any of the referenced structures."""
        action = request.get("action", "list")
        with self.locked():
            data = self.read_unlocked()
            items = data["items"]
            if action == "list":
                return data
            if data.get("unavailable"):
                if action not in ("clear", "enable") or self.path.is_symlink():
                    raise ValueError("无法读取最近记录")
                del data["unavailable"]
            if action == "record":
                if not data["enabled"]:
                    return {"enabled": False}
                if not connection or (connection["remote"] and not connection.get("profile")):
                    raise ValueError("连接已关闭，请重新打开文件")
                profile = connection.get("profile") or {}
                record = normalized_record(source_key(profile), profile.get("name") or profile.get("host", ""),
                                           request.get("path"), request.get("companions", []), request.get("preview"),
                                           request.get("autoPaired"))
                previous = next((item for item in items if item["id"] == record["id"]), None)
                if previous and not record["preview"]:
                    record["preview"] = previous["preview"]
                data["items"] = [record, *(item for item in items if item is not previous)][:maximum_records]
                self.write(data)
                return {"item": record}
            if action == "preview":
                # A hidden tab may paint after the history was cleared in another window.
                # Never create a record or disturb the user's most-recent order here.
                item = next((row for row in items if row["id"] == request.get("id")), None)
                preview = valid_preview(request.get("preview"))
                if item and not item["preview"] and preview:
                    item["preview"] = preview
                    self.write(data)
                return {"item": item}
            if action == "remove":
                data["items"] = [item for item in items if item["id"] != request.get("id")]
            elif action == "clear":
                data["items"] = []
            elif action == "layout" and request.get("layout") in ("grid", "list"):
                data["layout"] = request["layout"]
            elif action == "enable" and type(request.get("enabled")) is bool:
                data["enabled"] = request["enabled"]
                if not data["enabled"]:
                    data["items"] = []
            else:
                raise ValueError("不支持的桌面请求")
            self.write(data)
            return data

    def resolve(self, identifier: str, connections: list[dict[str, Any]],
                profiles: list[dict[str, Any]] | Callable[[], list[dict[str, Any]]]) -> dict[str, Any]:
        """Resolve only against the original endpoint; never substitute the active host."""
        items = self.update({})["items"]
        record = next((item for item in items if item["id"] == identifier), None)
        if not record:
            raise ValueError("结构记录已移除")
        result = {"path": record["path"], "companions": record["companions"]}
        if record.get("autoPaired"):
            result["autoPaired"] = True
        for connection in connections:
            if bool(connection["remote"]) != (record["source"] != "local"):
                continue
            if source_key(connection.get("profile")) == record["source"]:
                return {**result, "session": connection["session"]}
        for profile in profiles() if callable(profiles) else profiles:
            if source_key(profile) == record["source"] and profile.get("id"):
                return {**result, "profile": profile}
        raise ValueError("原服务器配置已更改或移除，请重新连接并打开文件。")
