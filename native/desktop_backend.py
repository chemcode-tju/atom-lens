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
import shlex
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
from desktop_profiles import connection_key, endpoint_fields, maximum_remote_connections, normalize_profile, local_plugins, plugin_fields, plugin_python
from remote_bootstrap import runtime_digest, runtime_files, standalone_digest
from sftp_viewer import ReadOnlySFTP, SFTPViewer, stage_analysis
from ssh_transport import bootstrap_command, bootstrap_program, connection_error, ssh_command, ssh_environment


def runtime_bundle(source: Path = root) -> bytes:
    """Transfer only program files and a tiny fixture; no trajectories or SSH secrets."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in runtime_files(source):
            bundle.write(path, path.relative_to(source).as_posix())
    return output.getvalue()


def release_info() -> dict[str, Any]:
    release = root / "desktop-release.json"
    if not release.is_file():
        return {}
    metadata = json.loads(release.read_text(encoding="utf-8"))
    return {"version": metadata.get("version"), "build": metadata.get("build")}


def installation_payload() -> dict[str, Any]:
    payload = runtime_bundle()
    return {"bundle": base64.b64encode(payload).decode("ascii"), "sha256": hashlib.sha256(payload).hexdigest(),
            "release": release_info()}


def bootstrap(profile: dict[str, Any], install: bool = False, codex: bool = False,
              *, timeout: int = rpc_timeout_seconds, inspect_codex: bool = False,
              managed_only: bool = False, interactive: bool = False, integration: str = "",
              local: bool = False) -> dict[str, Any]:
    """Only a deliberate plugin action may inspect an assistant runtime or change its files."""
    if codex or inspect_codex:
        integration = "codex"
    if (local or integration) and integration not in plugin_fields:
        raise ValueError("未知的插件")
    profile = local_plugins(profile) if local else normalize_profile(profile)
    if profile.get("sftp") and not integration:
        if install:
            return {"skipped": True}
        source = ReadOnlySFTP(profile, interactive=interactive, timeout=timeout)
        source.close()
        return {"sftp": True}
    request: dict[str, Any] = {"action": "install" if install else "check", "viewerOnly": not integration,
                               "integration": integration, "local": local,
                               "codex": integration == "codex" and install and not managed_only}
    for key in plugin_fields.get(integration, ()):
        request[key] = profile.get(key, "")
    if install and not local:
        request.update(refresh=True, managedOnly=managed_only, **installation_payload())
    line = json.dumps(request) + "\n"
    if local:
        command = [sys.executable, "-X", "utf8", "-B", str(root / "native/remote_bootstrap.py")]
        environment = os.environ.copy()
    else:
        if integration:
            profile["python"] = profile.get(plugin_python[integration]) or profile["python"]
        command = [*ssh_command(profile, interactive=interactive), bootstrap_command(profile)]
        line = bootstrap_program() + line
        environment = ssh_environment(interactive)
    try:
        result = subprocess.run(command, input=line, env=environment, encoding="utf-8", errors="replace",
                                capture_output=True, timeout=timeout, creationflags=hidden_console)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("本机插件检查超时" if local else "服务器连接超时") from error
    if result.returncode:
        raise RuntimeError(connection_error(result.stderr) if not local else
                           result.stderr.rsplit("ATOM_LENS_ERROR: ", 1)[-1].strip()[-4000:])
    try:
        state = json.loads(result.stdout.strip().splitlines()[-1])
        if "runtimeHash" in state:
            state["runtimeUpdateAvailable"] = bool(state.get("version") and state["runtimeHash"] != runtime_digest(root))
        if "standaloneHash" in state:
            fingerprint = state.pop("standaloneHash")
            state["runtimeUpdateAvailable"] = (not fingerprint or fingerprint != standalone_digest(root)
                                               or state.get("launchNeedsUpdate") is True
                                               or state.get("registered") is False)
        return state
    except (ValueError, IndexError) as error:
        raise RuntimeError("未收到有效的检查结果，请检查环境设置") from error


class RPCClient:
    """Keep one foreground request and one background index in flight per worker."""

    def __init__(self, command: list[str], *, ssh: bool = False, interactive: bool = False) -> None:
        self.ssh = ssh
        environment = ssh_environment(interactive) if ssh else dict(os.environ)
        environment.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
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
        self.error_reader = threading.Thread(target=self.read_errors, daemon=True)
        self.error_reader.start()
        threading.Thread(target=self.read_replies, daemon=True).start()

    def send_bootstrap(self) -> None:
        """Supply only the loader first. Transfer the runtime after a digest mismatch."""
        self.process.stdin.write(bootstrap_program())
        self.process.stdin.flush()

    def read_replies(self) -> None:
        try:
            waiting_for_ssh = self.ssh
            while line := self.process.stdout.readline(64 * 1048576):
                if not line.endswith("\n"):
                    raise ValueError("后端返回的数据过大")
                if waiting_for_ssh:
                    # Ignore login banners until the bootstrap acknowledges this channel.
                    if "ATOM_LENS_READY" not in line:
                        continue
                    waiting_for_ssh = False
                    continue
                response = json.loads(line)
                with self.send_lock:
                    reply = self.replies.get(response.get("id"))
                    if reply is not None:
                        reply.put(response)
        except Exception as error:
            self.errors.append(str(error))
        finally:
            if self.ssh and self.process.poll() is not None:
                self.error_reader.join(timeout=0.3)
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
    program = "from pathlib import Path; import runpy; runpy.run_path(str(Path.home()/'.local/share/atom-lens/viewer/native/desktop_worker.py'), run_name='__main__')"
    return [*ssh_command(profile), shlex.join([python, "-X", "utf8", "-B", "-u", "-c", program])]


def open_remote(profile: dict[str, Any], *, restore: bool) -> RPCClient | SFTPViewer:
    """Reuse one login for the version check, optional deployment and all later requests."""
    timeout = reconnect_timeout_seconds if restore else rpc_timeout_seconds
    if profile.get("sftp"):
        source = ReadOnlySFTP(profile, interactive=not restore, timeout=timeout)
        worker = None
        try:
            worker = RPCClient(local_worker_command())
            return SFTPViewer(source, worker)
        except BaseException:
            source.close()
            if worker:
                worker.close()
            raise
    command = [*ssh_command(profile, interactive=not restore), bootstrap_command(profile)]
    client = RPCClient(command, ssh=True, interactive=not restore)
    try:
        client.send_bootstrap()
        manifest = root / "plugin/.codex-plugin/plugin.json"
        options = {"restore": restore, "version": json.loads(manifest.read_text(encoding="utf-8"))["version"],
                   "release": release_info(), "runtimeHash": "" if restore else runtime_digest(root)}
        response = client.call("atomlens/prepare", options, timeout=timeout)
        if response.get("upload"):
            if restore:
                raise RuntimeError("请重新点击连接以配置服务器")
            client.call("atomlens/install-viewer", installation_payload())
        return client
    except BaseException as error:
        client.close()
        if isinstance(error, (RuntimeError, OSError)) and client.errors:
            raise RuntimeError(connection_error("\n".join(client.errors))) from error
        raise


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

    connection_key = staticmethod(connection_key)

    def connection_slot(self, key: tuple[str, ...]) -> str | None:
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
        candidate = open_remote(profile, restore=reconnect) if remote else RPCClient(local_worker_command())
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

    def remember(self, identifier: str, saved: dict[str, Any]) -> dict[str, Any]:
        """Attach the saved ID only after the SSH handshake has succeeded."""
        with self.lock:
            item = self.connections.get(identifier)
            if not item or item["key"] != connection_key(saved):
                raise ValueError("连接已关闭，请重新连接服务器")
            item["profile"] = dict(saved)
            return self.state(identifier)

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
                           and all(item["profile"][field] == profile[field] for field in endpoint_fields)]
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

    def analysis_connection(self, identifier: str) -> tuple[dict, dict, RPCClient | SFTPViewer]:
        """Resolve a live session here. Scripts cannot supply a host, command or credentials."""
        with self.lock:
            item = self.connections.get(identifier)
            if not item or not item["remote"] or item["client"].process.poll() is not None:
                raise ValueError("连接已关闭，请重新连接服务器")
            return item, dict(item["profile"]), item["client"]

    def analysis_profile(self, identifier: str) -> dict:
        _, profile, client = self.analysis_connection(identifier)
        if profile.get("sftp") or isinstance(client, SFTPViewer):
            raise ValueError("只读 SFTP 连接不能在服务器上运行脚本")
        return profile

    def analysis_input(self, identifier: str, path: str, destination: Path,
                       names: list[str], cancelled: threading.Event) -> Path:
        item, profile, client = self.analysis_connection(identifier)
        shared = isinstance(client, SFTPViewer)
        source = client.source if shared else ReadOnlySFTP(profile, interactive=True, timeout=60)
        try:
            with source.transaction(timeout=180):
                result = stage_analysis(source, path, destination, names, cancelled)
            with self.lock:
                if self.connections.get(identifier) is not item:
                    raise ValueError("连接已关闭，请重新连接服务器")
            return result
        finally:
            if not shared:
                source.close()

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
            result["structuredContent"]["desktopLocal"] = not connection["remote"] or isinstance(client, SFTPViewer)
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
