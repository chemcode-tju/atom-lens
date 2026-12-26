"""Parse connection details as data. Never run a pasted command or Codex arguments."""
from __future__ import annotations

# Configuration
default_config = "~/.ssh/config"
max_registry_size = 32 * 1024 * 1024

import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
from typing import Any


def port_number(value: object) -> str:
    if value in ("", None):
        return ""
    if not re.fullmatch(r"[0-9]{1,5}", str(value)) or not 1 <= int(value) <= 65535:
        raise ValueError("SSH 端口必须是 1 到 65535 之间的整数")
    return str(int(value))


def endpoint(value: str, *, jump: bool = False) -> tuple[str, str]:
    """Preserve IPv6, including a bracketed address with a separate port."""
    value = value.removeprefix("ssh://").removesuffix("/")
    user, separator, address = value.rpartition("@")
    if separator and not re.fullmatch(r"[\w.][\w.+-]*", user):
        raise ValueError("请检查 SSH 用户名")
    port = ""
    if address.startswith("["):
        match = re.fullmatch(r"\[([0-9a-fA-F:.]+)\](?::([0-9]+))?", address)
        if not match:
            raise ValueError("请检查 IPv6 地址和端口")
        address, port = match[1], port_number(match[2])
    elif address.count(":") == 1:
        address, raw = address.split(":")
        if not raw:
            raise ValueError("请输入 SSH 端口")
        port = port_number(raw)
    if ":" in address:
        try:
            ipaddress.IPv6Address(address)
        except ValueError as error:
            raise ValueError("请检查 IPv6 地址和端口") from error
        if jump:
            address = f"[{address}]"
    elif not re.fullmatch(r"[\w.][\w.-]*", address) or address in {".", ".."}:
        raise ValueError("请选择 SSH 别名，或输入 user@host 和端口")
    if len(value) > 255:
        raise ValueError("SSH 地址过长")
    return f"{user}{separator}{address}", port


def jump_hosts(value: str) -> str:
    if not value:
        return ""
    hops = []
    for item in value.split(","):
        host, port = endpoint(item.strip(), jump=True)
        hops.append(f"{host}:{port}" if port else host)
    return ",".join(hops)


def parse_connection(value: str) -> dict[str, str]:
    """Only accept SSH destination options which have a corresponding editable field."""
    if not isinstance(value, str) or len(value) > 16384 or any(ord(c) < 32 for c in value):
        raise ValueError("请粘贴单行 SSH 地址或命令")
    value = value.strip()
    fields: dict[str, str] = {}
    if re.match(r"(?i)^ssh(?:\.exe)?\s", value):
        lexer = shlex.shlex(value, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        lexer.escape = ""  # Preserve Windows drive paths.
        try:
            tokens = list(lexer)[1:]
        except ValueError as error:
            raise ValueError("请检查 SSH 命令中的引号") from error
        options = {"-p": "port", "-i": "identity", "-F": "config", "-J": "jump", "-l": "user"}
        named = {"port": "port", "identityfile": "identity", "proxyjump": "jump", "user": "user"}
        while tokens and tokens[0].startswith("-"):
            token = tokens.pop(0)
            if token == "--":
                break
            option = token[:2]
            item = token[2:] or (tokens.pop(0) if tokens else "")
            field = options.get(option)
            if option == "-o":
                key, _, item = item.partition("=")
                field = named.get(key.lower())
            if not field or not item or field in fields:
                raise ValueError("仅支持 -p、-i、-J、-F、-l 等连接参数。其他选项请写入 SSH 配置文件。")
            fields[field] = item
        if len(tokens) != 1:
            raise ValueError("请只粘贴 SSH 登录命令，不要包含远程命令")
        value = tokens[0]
    if "user" in fields:
        value = f"{fields.pop('user')}@{value}"
    host, port = endpoint(value)
    fields["host"] = host
    if port:
        if "port" in fields and port_number(fields["port"]) != port:
            raise ValueError("SSH 命令中有两个不同的端口")
        fields["port"] = port
    return fields


def local_path(value: str) -> str:
    """Normalize only a local filename, never read its contents."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    if not value:
        return ""
    if value.startswith("~") and not value.startswith(("~/", "~\\")):
        raise ValueError("请使用绝对路径或 ~/ 开头的路径")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError("SSH 配置文件和私钥须使用绝对路径")
    return str(path)


def codex_hosts(config: Path, aliases: list[str]) -> list[dict[str, str]]:
    """Read only the desktop SSH registry. Do not import commands, tokens or tunnel settings."""
    if config != Path(default_config).expanduser():
        return []
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    registry = home / ".codex-global-state.json"
    try:
        if not registry.is_file() or registry.stat().st_size > max_registry_size:
            return []
        records = json.loads(registry.read_text(encoding="utf-8-sig")).get("codex-managed-remote-connections")
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(records, list):
        return []
    results: list[dict[str, str]] = []
    for item in records[:500]:
        if not isinstance(item, dict):
            continue
        try:
            alias = item.get("alias") or ""
            destination = alias if alias in aliases else item.get("hostname") or alias
            if not isinstance(destination, str) or not destination or "://" in destination:
                continue
            user = item.get("username") or item.get("user")
            if user and "@" not in destination:
                destination = f"{user}@{destination}"
            host, port = endpoint(destination)
            name = item.get("displayName") or host
            identity = item.get("identity") or ""
            if any(not isinstance(text, str) or any(ord(c) < 32 for c in text) for text in (name, identity)):
                continue
            result = {"host": host, "name": name[:80], "port": port_number(item.get("sshPort")) or port,
                      "identity": local_path(identity)}
            if result not in results:
                results.append(result)
        except (RuntimeError, ValueError, OSError):
            continue
    return results
