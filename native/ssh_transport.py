"""OpenSSH argv and the remote Python launcher shared by setup, updates and viewing."""
from __future__ import annotations

from pathlib import Path
from typing import Any
import base64
import os
import shlex
import shutil
import sys
import zlib

from desktop_profiles import normalize_profile

native_directory = Path(__file__).resolve().parent
askpass = native_directory / ("SSHAskPass.exe" if sys.platform == "win32" else "SSHAskPass")


def ssh_environment(interactive: bool) -> dict[str, str]:
    environment = dict(os.environ)
    if interactive and askpass.is_file():
        environment.update(SSH_ASKPASS=str(askpass), SSH_ASKPASS_REQUIRE="force")
        environment.setdefault("DISPLAY", ":0")
    else:
        environment["SSH_ASKPASS_REQUIRE"] = "never"
    return environment


def ssh_executable() -> str:
    if sys.platform != "win32":
        return "/usr/bin/ssh"
    # Prefer Windows' own OpenSSH even when Git is first on PATH.
    system = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32/OpenSSH/ssh.exe"
    if system.is_file():
        return str(system)
    found = shutil.which("ssh.exe")
    if found:
        return found
    for name in ("ProgramFiles", "ProgramW6432"):
        git = Path(os.environ.get(name) or r"C:\Program Files") / "Git/usr/bin/ssh.exe"
        if git.is_file():
            return str(git)
    raise ValueError("未找到 SSH 客户端。请在 Windows 可选功能中添加 OpenSSH 客户端。")


def ssh_command(profile: dict[str, Any], *, interactive: bool = False) -> list[str]:
    """Use the system client and honor its host configuration without extra forwarding."""
    fields = normalize_profile(profile)
    config = Path(fields["config"])
    options: list[str] = []
    if config != Path.home() / ".ssh/config":
        if not config.is_file():
            raise ValueError("找不到所选 SSH 配置文件")
        options.extend(["-F", str(config)])
    if fields["identity"] and not Path(fields["identity"]).is_file():
        raise ValueError("找不到所选 SSH 私钥文件，请检查本地路径")
    for field, flag in (("port", "-p"), ("identity", "-i"), ("jump", "-J")):
        if fields[field]:
            options.extend([flag, fields[field]])
    prompts = interactive and askpass.is_file()
    settings = [
        "BatchMode=no" if prompts else "BatchMode=yes",
        "StrictHostKeyChecking=ask" if prompts else "StrictHostKeyChecking=yes",
        "NumberOfPasswordPrompts=2", "ConnectTimeout=15", "ServerAliveInterval=15",
        "ServerAliveCountMax=2", "ClearAllForwardings=yes", "ForwardAgent=no",
        "ForwardX11=no", "PermitLocalCommand=no", "RemoteCommand=none",
    ]
    return [ssh_executable(), "-T", *options, *(arg for item in settings for arg in ("-o", item)),
            "--", fields["host"]]


# Fixed shell code. The interpreter override is a positional argument, never executable shell text.
# Send the Python program over stdin so neither Windows nor the login shell has to quote a large script.
launcher = r"""
try_python() {
    command -v "$1" >/dev/null 2>&1 || return 1
    version=$("$1" -B -c 'import sys;print("%d.%d"%sys.version_info[:2]);sys.exit(sys.version_info<(3,9))' </dev/null 2>/dev/null)
    if [ "$?" = 0 ]; then
        exec "$1" -X utf8 -B -u -c 'import sys,base64,zlib;exec(compile(zlib.decompress(base64.b64decode(sys.stdin.buffer.readline())), "atom-lens-setup", "exec"))'
    fi
    if [ -z "$old" ] && [ -n "$version" ]; then old="$1 ($version)"; fi
}
old=
if [ "$1" != python3 ]; then
    candidate=$1
    case "$candidate" in "~/"*) candidate="$HOME/${candidate#??}" ;; esac
    try_python "$candidate"
    printf 'ATOM_LENS_ERROR: 请检查指定的服务器 Python 路径和版本，需要 Python 3.9+。%s\n' "$old" >&2
else
    for candidate in python3 python python3.14 python3.13 python3.12 python3.11 python3.10 python3.9 \
        "$HOME"/.local/bin/python3 "$HOME"/.venv/bin/python "$HOME"/.pyenv/shims/python3 \
        "$HOME"/miniconda3/bin/python "$HOME"/anaconda3/bin/python "$HOME"/miniforge3/bin/python \
        "$HOME"/software/miniconda3/bin/python "$HOME"/software/anaconda3/bin/python \
        /opt/conda/bin/python /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        try_python "$candidate"
    done
    printf 'ATOM_LENS_ERROR: 当前 SSH 环境未检测到可用的 Python 3.9+。请在高级设置指定服务器 Python 路径。%s\n' "$old" >&2
fi
exit 1
""".strip()


def bootstrap_command(profile: dict[str, Any]) -> str:
    return shlex.join(["sh", "-c", launcher, "atom-lens", profile["python"]])


def bootstrap_program() -> str:
    program = (native_directory / "remote_bootstrap.py").read_bytes()
    return base64.b64encode(zlib.compress(program)).decode("ascii") + "\n"


def connection_error(diagnostic: str) -> str:
    marker = "ATOM_LENS_ERROR: "
    if marker in diagnostic:
        return diagnostic.rsplit(marker, 1)[-1].strip()[-4000:]
    details = diagnostic.strip()[-2000:]
    lower = details.lower()
    hints = (
        ("remote host identification has changed", "主机指纹已变更。请先向服务器管理员核对指纹。"),
        ("host key verification failed", "主机指纹未确认。请重新连接并核对指纹。"),
        ("could not resolve hostname", "找不到主机。请检查 SSH 别名、配置文件或 VPN。"),
        ("connection refused", "服务器拒绝连接。请检查 SSH 地址和端口。"),
        ("permission denied", "SSH 登录失败。请检查用户名、私钥或认证方式。"),
        ("timed out", "SSH 连接超时。请检查网络、VPN 或跳板机。"),
        ("no route to host", "无法到达服务器。请检查网络或 VPN。"),
    )
    hint = next((message for key, message in hints if key in lower), "SSH 连接未完成")
    return f"{hint}\n{details}".strip()
