"""Desktop session transport and SSH deployment, independent of Codex."""
from __future__ import annotations

# Configuration
rpc_timeout_seconds = 180
reconnect_timeout_seconds = 20

from pathlib import Path
from typing import Any
from collections import deque
from collections.abc import Callable
import base64
import hashlib
import io
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile

root = Path(__file__).resolve().parents[1]
hidden_console = getattr(subprocess, "CREATE_NO_WINDOW", 0)
sys.path.insert(0, str(root / "plugin"))
from snapshot import save_file
from trajectory import is_trajectory_index
from desktop_profiles import maximum_remote_connections, normalize_profile
from remote_bootstrap import runtime_digest, runtime_files


def ssh_command(profile: dict[str, Any]) -> list[str]:
    host = str(profile.get("host", "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9_.][A-Za-z0-9_.@:-]*", host):
        raise ValueError("请选择 SSH Host 别名或填写 user@host")
    config = Path(profile.get("config") or "~/.ssh/config").expanduser()
    if not config.is_absolute():
        raise ValueError("SSH 配置文件须使用绝对路径")
    if not config.is_file() and config != Path.home() / ".ssh/config":
        raise ValueError("找不到所选 SSH 配置文件")
    if sys.platform == "win32":
        ssh = shutil.which("ssh.exe")
        if not ssh:
            fallback = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32/OpenSSH/ssh.exe"
            if fallback.is_file():
                ssh = str(fallback)
        if not ssh:
            raise ValueError("未找到 Windows OpenSSH 客户端")
        options = ["-F", str(config)] if config.is_file() else []
    else:
        ssh = "/usr/bin/ssh"
        options = ["-F", str(config) if config.is_file() else "/dev/null"]
    return [ssh, *options, "-o", "BatchMode=yes", "-o", "ConnectTimeout=12", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=2", "-o", "ClearAllForwardings=yes", "--", host]


def remote_python(profile: dict[str, Any]) -> str:
    value = str(profile.get("python") or "python3").strip()
    if not value or value.startswith("-") or any(ord(char) < 32 for char in value):
        raise ValueError("无效的 Python 路径")
    return value


def runtime_bundle(source: Path = root) -> bytes:
    """Transfer only program files and a tiny fixture; no trajectories or SSH secrets."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in runtime_files(source):
            bundle.write(path, path.relative_to(source).as_posix())
    return output.getvalue()


def bootstrap(profile: dict[str, Any], install: bool = False, codex: bool = False,
              *, timeout: int = rpc_timeout_seconds, inspect_codex: bool = True,
              managed_only: bool = False) -> dict[str, Any]:
    request: dict[str, Any] = {"action": "install" if install else "check", "codex": codex,
                               "inspectCodex": inspect_codex}
    if install:
        request.update(refresh=True, managedOnly=managed_only)
        release = root / "desktop-release.json"
        if release.is_file():
            metadata = json.loads(release.read_text(encoding="utf-8"))
            request["release"] = {"version": metadata.get("version"), "build": metadata.get("build")}
        payload = runtime_bundle()
        request.update(bundle=base64.b64encode(payload).decode("ascii"), sha256=hashlib.sha256(payload).hexdigest())
    program = (root / "native/remote_bootstrap.py").read_text(encoding="utf-8")
    command = shlex.join([remote_python(profile), "-X", "utf8", "-B", "-c", program])
    try:
        result = subprocess.run([*ssh_command(profile), command], input=json.dumps(request),
                                encoding="utf-8", errors="replace", capture_output=True, timeout=timeout,
                                creationflags=hidden_console)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("服务器连接超时") from error
    if result.returncode:
        if "ATOM_LENS_ERROR: " in result.stderr:
            raise RuntimeError(result.stderr.rsplit("ATOM_LENS_ERROR: ", 1)[-1].strip()[-4000:])
        message = result.stderr.strip()[-4000:] or "SSH 操作未完成"
        raise RuntimeError(f"{message}\n请确认此主机已能通过 SSH 密钥或 SSH agent 登录；首次连接需先确认主机指纹。")
    try:
        state = json.loads(result.stdout.strip().splitlines()[-1])
        if inspect_codex:
            state["runtimeUpdateAvailable"] = bool(state["version"] and state.get("runtimeHash") != runtime_digest(root))
        return state
    except (ValueError, IndexError) as error:
        raise RuntimeError("服务器没有返回有效检查结果，请检查登录脚本是否改写了标准输出") from error


class RPCClient:
    """Keep one foreground request and one background index in flight per worker."""

    def __init__(self, command: list[str]) -> None:
        environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
        environment.pop("PYTHONHOME", None)
        environment.pop("PYTHONPATH", None)
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, encoding="utf-8", env=environment,
                                        creationflags=hidden_console)
        self.replies: dict[int, queue.Queue] = {}
        self.errors: deque[str] = deque(maxlen=20)
        self.foreground = threading.Lock()
        self.background = threading.Lock()
        self.send_lock = threading.Lock()
        self.disconnected = threading.Event()
        self.sequence = 0
        threading.Thread(target=self.read_replies, daemon=True).start()
        threading.Thread(target=self.read_errors, daemon=True).start()

    def read_replies(self) -> None:
        try:
            while line := self.process.stdout.readline(64 * 1048576):
                if not line.endswith("\n"):
                    raise ValueError("后端返回的数据过大")
                response = json.loads(line)
                with self.send_lock:
                    reply = self.replies.get(response.get("id"))
                    if reply is not None:
                        reply.put(response)
        except Exception as error:
            self.errors.append(str(error))
        finally:
            with self.send_lock:
                self.disconnected.set()
                for reply in self.replies.values():
                    reply.put(None)

    def read_errors(self) -> None:
        try:
            for line in iter(lambda: self.process.stderr.readline(4096), ""):
                self.errors.append(line.strip())
        except (ValueError, OSError):
            pass  # The owner is closing a terminated process.

    def call(self, method: str, params: dict[str, Any] | None = None, *, timeout: int = rpc_timeout_seconds) -> dict[str, Any]:
        arguments = params or {}
        lock = self.background if is_trajectory_index(method, arguments) else self.foreground
        with lock:
            identifier = None
            try:
                with self.send_lock:
                    if self.process.poll() is not None or self.disconnected.is_set():
                        raise RuntimeError("连接已断开，请重新连接服务器或切回本地。" + "\n".join(self.errors))
                    self.sequence += 1
                    identifier = self.sequence
                    reply = self.replies[identifier] = queue.Queue()
                    self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": identifier,
                                                         "method": method, "params": arguments}) + "\n")
                    self.process.stdin.flush()
                response = reply.get(timeout=timeout)
                if response is None:
                    raise RuntimeError("后端连接中断：" + "\n".join(self.errors))
            except (queue.Empty, OSError, ValueError) as error:
                self.close()
                raise RuntimeError("后端响应超时或连接中断，请重新连接") from error
            finally:
                if identifier is not None:
                    with self.send_lock:
                        self.replies.pop(identifier, None)
            if "error" in response:
                raise RuntimeError(response["error"]["message"])
            return response["result"]

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            if stream and not stream.closed:
                stream.close()


def local_worker_command() -> list[str]:
    return [sys.executable, "-B", "-u", str(root / "native/desktop_worker.py")]


def remote_worker_command(profile: dict[str, Any], python: str) -> list[str]:
    program = "from pathlib import Path; import runpy; runpy.run_path(str(Path.home()/'.local/share/atom-lens/backend/native/desktop_worker.py'), run_name='__main__')"
    return [*ssh_command(profile), shlex.join([python, "-X", "utf8", "-B", "-u", "-c", program])]


class DesktopSessions:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.connections: dict[str, dict[str, Any]] = {}
        self.identifier = ""
        self.closed = False
        self.connect({})

    @property
    def client(self) -> RPCClient:
        return self.connections[self.identifier]["client"]

    @staticmethod
    def connection_key(profile: dict[str, Any]) -> tuple[str, str, str]:
        return (profile.get("host", ""), profile.get("config", ""), profile.get("python", ""))

    def connection_slot(self, key: tuple[str, str, str]) -> str | None:
        if self.closed:
            raise ValueError("连接已关闭，请重新连接服务器")
        existing = next((identifier for identifier, item in self.connections.items() if item["key"] == key), None)
        if key[0] and existing is None and sum(item["remote"] for item in self.connections.values()) >= maximum_remote_connections:
            raise ValueError(f"已保留 {maximum_remote_connections} 台服务器连接，请先断开一台再连接新服务器")
        return existing

    def reuse(self, identifier: str | None, profile: dict[str, Any], activate: bool) -> dict[str, Any] | None:
        if identifier is None or self.connections[identifier]["client"].process.poll() is not None:
            return None
        if activate:
            self.identifier = identifier
            self.connections[identifier]["profile"] = dict(profile) if profile else None
        return self.state(identifier)

    def connect(self, profile: dict[str, Any], *, restore_if: Callable[[], bool] | None = None) -> dict[str, Any]:
        """Run the SSH check and worker handshake outside the lock so hosts can connect independently."""
        remote = bool(profile.get("host"))
        reconnect = restore_if is not None
        profile_id = profile.get("id")
        profile = normalize_profile(profile) if remote else {}
        if remote and profile_id:
            profile["id"] = profile_id
        key = self.connection_key(profile)
        with self.lock:
            reused = self.reuse(self.connection_slot(key), profile, not reconnect)
            if reused:
                return reused
        if remote:
            result = bootstrap(profile, timeout=reconnect_timeout_seconds, inspect_codex=False) if reconnect else bootstrap(profile)
            if not result["version"]:
                raise ValueError("服务器尚未安装 Atom Lens 后端，请先点击“安装／更新”")
            command = remote_worker_command(profile, result["python"])
        else:
            command = local_worker_command()
        candidate: RPCClient | None = RPCClient(command)
        try:
            capabilities = candidate.call("initialize", timeout=reconnect_timeout_seconds if reconnect else rpc_timeout_seconds)
            with self.lock:
                if restore_if is not None and not restore_if():
                    return {}
                replaced = self.connection_slot(key)
                reused = self.reuse(replaced, profile, not reconnect)
                if reused:
                    return reused
                if replaced is not None:
                    self.connections.pop(replaced)["client"].close()
                identifier = uuid.uuid4().hex
                if not reconnect or self.identifier == replaced:
                    self.identifier = identifier
                self.connections[identifier] = {
                    "session": identifier, "client": candidate, "key": key,
                    "host": profile["host"] if remote else "本地",
                    "remote": remote, "profile": dict(profile) if remote else None,
                    "concurrentIndex": capabilities.get("atomLensConcurrentIndex") is True,
                }
                if remote and type(result.get("codexInstalled")) is bool:
                    self.connections[identifier]["codexInstalled"] = result["codexInstalled"]
                candidate = None
                return self.state(identifier)
        finally:
            if candidate is not None:
                candidate.close()

    def state(self, identifier: str | None = None) -> dict[str, Any]:
        with self.lock:
            items = [{key: value for key, value in item.items() if key not in {"client", "key"}}
                     for item in self.connections.values()]
            active = next(item for item in items if item["session"] == (identifier or self.identifier))
            return {**active, "connections": items}

    def activate(self, identifier: str) -> dict[str, Any]:
        with self.lock:
            if identifier not in self.connections:
                raise ValueError("连接已关闭，请重新连接服务器")
            self.identifier = identifier
            return self.state()

    def disconnect(self, identifier: str) -> dict[str, Any]:
        with self.lock:
            item = self.connections.get(identifier)
            if item and not item["remote"]:
                raise ValueError("本地会话无需断开")
            if item:
                del self.connections[identifier]
                if self.identifier == identifier:
                    self.identifier = next(key for key, value in self.connections.items() if not value["remote"])
        if item:
            item["client"].close()
        return self.state()

    def refresh_backend(self, profile: dict[str, Any], python: str) -> None:
        """On a manual retry, replace an already connected worker only after the new handshake."""
        key = self.connection_key(profile)
        with self.lock:
            item = next((row for row in self.connections.values() if row["key"] == key), None)
            if not item:
                return
            old = item["client"]
        candidate = RPCClient(remote_worker_command(profile, python))
        try:
            capabilities = candidate.call("initialize", timeout=reconnect_timeout_seconds)
            with self.lock:
                if self.closed or self.connections.get(item["session"]) is not item or item["client"] is not old:
                    return
                item["client"] = candidate
                item["concurrentIndex"] = capabilities.get("atomLensConcurrentIndex") is True
                candidate = None
            old.close()
        finally:
            if candidate is not None:
                candidate.close()

    def prepare_update(self, profile: dict[str, Any]) -> None:
        """Close only workers whose backend is about to be replaced."""
        profile = normalize_profile(profile)
        with self.lock:
            identifiers = [key for key, item in self.connections.items() if item["remote"]
                           and item["profile"]["host"] == profile["host"]
                           and item["profile"]["config"] == profile["config"]]
        for identifier in identifiers:
            self.disconnect(identifier)

    def _recover_local_worker(self, identifier: str, old: RPCClient) -> RPCClient:
        """Restart only on a new local open. Never replay an old token or an export."""
        candidate = RPCClient(local_worker_command())
        try:
            capabilities = candidate.call("initialize", timeout=reconnect_timeout_seconds)
            with self.lock:
                item = self.connections.get(identifier)
                if self.closed or not item or item["remote"]:
                    raise ValueError("连接已关闭，请重新打开文件")
                if item["client"] is not old:
                    return item["client"]
                item["client"] = candidate
                item["concurrentIndex"] = capabilities.get("atomLensConcurrentIndex") is True
                candidate = None
            old.close()
            return item["client"]
        finally:
            if candidate is not None:
                candidate.close()

    def call(self, identifier: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            connection = self.connections.get(identifier)
            if not connection:
                raise ValueError("连接已关闭，请重新打开文件")
            client = connection["client"]
        if (not connection["remote"] and method == "tools/call" and params.get("name") == "open_structure_path"
                and (client.disconnected.is_set() or client.process.poll() is not None)):
            client = self._recover_local_worker(identifier, client)
        # An inactive server's slow request must not block the local worker.
        if method == "tools/call" and params.get("name") == "structure_media_export":
            arguments = params.get("arguments", {})
            if arguments.get("action") == "save" and arguments.get("destination") == "native":
                return {"structuredContent": self.save_to_desktop(arguments, client), "content": []}
        result = client.call(method, params)
        if method == "tools/call" and params.get("name") == "snapshot_context":
            result["structuredContent"]["desktopPicker"] = True
            result["structuredContent"]["desktopLocal"] = not connection["remote"]
        return result

    def save_to_desktop(self, arguments: dict[str, Any], client: RPCClient) -> dict[str, Any]:
        directory = arguments.get("directory", "")
        if not directory or not Path(directory).is_absolute():
            raise ValueError("请先选择本机上的保存目录")
        with tempfile.TemporaryDirectory(prefix="atomlens-export-") as temporary:
            part = client.call("atomlens/export-read", {"id": arguments["id"], "offset": 0})
            from snapshot import validate_name
            validate_name(part["name"])
            output = Path(temporary) / part["name"]
            with output.open("wb") as stream:
                while True:
                    stream.write(base64.b64decode(part["data"], validate=True))
                    if part["next"] == part["size"]:
                        break
                    if not part["data"]:
                        raise ValueError("导出传输中断")
                    part = client.call("atomlens/export-read", {"id": arguments["id"], "offset": part["next"]})
            return save_file(output, output.name, {"arguments": {"destination": "server", "directory": directory}})

    def close(self) -> None:
        with self.lock:
            self.closed = True
            clients = [item["client"] for item in self.connections.values()]
            self.connections.clear()
        for client in clients:
            client.close()
