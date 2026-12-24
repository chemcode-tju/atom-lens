"""Local SSH profile discovery and installation for Structure Snapshot Saver."""
from __future__ import annotations

# Configuration
default_queue = "~/.local/share/structure-viewer/snapshot-queue.pyz"

# Always establish an independent, non-interactive channel to an already trusted host.
ssh_safety = ("-o", "BatchMode=yes", "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no",
              "-o", "ForwardX11=no", "-o", "PermitLocalCommand=no", "-o", "StrictHostKeyChecking=yes",
              "-o", "ControlMaster=no", "-o", "ControlPath=none")

import glob
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import zipfile


def settings_path() -> Path:
    return Path.home() / "Library/Application Support/Structure Viewer/connection.json"


def split_ssh_values(text: str) -> list[str]:
    """Split OpenSSH config values without treating backslashes as escapes."""
    values: list[str] = []
    for match in re.finditer(r'#.*|"([^"]*)"|(\S+)', text):
        if match.group(0).startswith("#"):
            break
        values.append(match.group(1) if match.group(1) is not None else match.group(2))
    return values


def host_aliases(config: Path) -> list[str]:
    """Suggest literal Host aliases. OpenSSH itself resolves the selected host."""
    aliases: set[str] = set()
    visited: set[Path] = set()

    def read(path: Path) -> None:
        path = path.resolve()
        if path in visited or not path.is_file():
            return
        visited.add(path)
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            match = re.match(r"^\s*(Host|Include)(?:\s*=\s*|\s+)(.*)$", line, re.IGNORECASE)
            if not match:
                continue
            directive = match.group(1).lower()
            values = split_ssh_values(match.group(2))
            if not values:
                continue
            if directive == "host":
                aliases.update(item for item in values if re.fullmatch(r"[\w.][\w.-]*", item))
            if directive == "include":
                for item in values:
                    if not item:
                        continue
                    pattern = Path(item).expanduser()
                    if not pattern.is_absolute():
                        pattern = Path.home() / ".ssh" / pattern
                    for match_path in sorted(glob.glob(str(pattern))):
                        read(Path(match_path))
    read(config)
    return sorted(aliases)


def ssh_args(config: str, host: str) -> list[str]:
    path = Path(config).expanduser()
    if not path.is_absolute() or not path.is_file():
        raise ValueError("请选择可读取的 SSH 配置文件")
    if not re.fullmatch(r"[A-Za-z0-9_.][A-Za-z0-9_.-]*", host):
        raise ValueError("请输入 SSH Host 别名或主机名")
    return ["/usr/bin/ssh", *ssh_safety, "-F", str(path), "-o", "ConnectTimeout=15",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2", host]


def queue_bundle(source: Path) -> bytes:
    """Ship the queue and its import dependency as one atomic, versioned unit."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.comment = b"Structure Viewer snapshot queue"
        bundle.writestr("protocol", "2")
        bundle.write(source / "snapshot_queue.py", "__main__.py")
        bundle.write(source / "local_export.py", "local_export.py")
    return buffer.getvalue()


# Executed by the remote Python. Only replace an existing Structure Viewer bundle.
remote_install = """
import os, pathlib, sys, tempfile, zipfile
target = pathlib.Path(sys.argv[1]).expanduser()
if sys.version_info < (3, 9): raise ValueError("Python 3.9+ required")
if not target.is_absolute() or target.suffix != '.pyz': raise ValueError("absolute or ~/... .pyz path required")
target.parent.mkdir(parents=True, exist_ok=True)
if target.is_symlink(): raise ValueError("refusing to replace a symlink")
if target.exists():
    with zipfile.ZipFile(target) as old:
        if old.comment != b'Structure Viewer snapshot queue': raise ValueError("destination belongs to another file")
with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
    temp = pathlib.Path(output.name)
try:
    temp.write_bytes(sys.stdin.buffer.read())
    with zipfile.ZipFile(temp) as bundle:
        if bundle.testzip() or bundle.comment != b'Structure Viewer snapshot queue': raise ValueError("invalid queue bundle")
    temp.replace(target)
finally:
    if temp.exists(): temp.unlink()
print(target)
"""


def read_profiles(path: Path) -> list[dict]:
    """Also read a 0.13.0 single-host profile without requiring a migration step."""
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    return data["profiles"] if "profiles" in data else [data]


def update_profile(config: str, host: str, profile: dict | None) -> None:
    import fcntl  # Only the macOS snapshot helper writes this profile store.

    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / "profiles.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        profiles = [p for p in read_profiles(path) if (p["config"],p["host"])!=(config,host)]
        if profile is not None:
            profiles.append(profile)
        with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as temporary:
            json.dump({"profiles":profiles},temporary,ensure_ascii=False)
        Path(temporary.name).replace(path)


def configure(request: dict, source: Path) -> dict:
    config = str(Path(request["config"]).expanduser())
    host = request["host"].strip()
    remote_path = request["queue"].strip()
    if not remote_path.startswith(("/", "~/")) or not remote_path.endswith(".pyz") or any(ord(c) < 32 for c in remote_path):
        raise ValueError("远程路径须以 / 或 ~/ 开头，以 .pyz 结尾")
    command = shlex.join(["python3", "-I", "-B", "-c", remote_install, remote_path])
    result = subprocess.run([*ssh_args(config, host), command], input=queue_bundle(source),
                            capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip() or "SSH 安装失败")
    lines = result.stdout.decode().splitlines()
    absolute = lines[-1] if lines else ""
    if not absolute.startswith("/"):
        raise ValueError("服务器未返回脚本的绝对路径")
    settings = {"host": host, "config": config, "queue": remote_path, "installed": absolute}
    update_profile(config, host, settings)
    return settings


def main() -> None:
    request = json.load(sys.stdin)
    if request["action"] == "aliases":
        config = Path(request["config"]).expanduser()
        if not config.is_file():
            raise ValueError("找不到 SSH 配置文件")
        result = host_aliases(config)
    elif request["action"] == "remove":
        update_profile(request["config"],request["host"],None)
        result = {}
    elif request["action"] == "install":
        result = configure(request, Path(__file__).resolve().parent)
    else:
        raise ValueError("未知操作")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
