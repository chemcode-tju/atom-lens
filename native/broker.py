"""Route native save requests between independent, active Codex SSH hosts."""
from __future__ import annotations

import ctypes
import hashlib
import os
import secrets
import stat
import uuid
import json
from pathlib import Path
import re
import shlex
import signal
import struct
import subprocess
import sys
import threading
import time

from connection import read_profiles, settings_path, ssh_safety

default_config = str(Path.home() / ".ssh/config")
# Use only this installation's managed backend or an installed plug-in.
# Legacy queues have no device address and must never receive a v2 packet.
auto_queue = r"""
from pathlib import Path
import json, os, re, sys
root=Path(os.getenv('CODEX_HOME') or Path.home()/'.codex')/'plugins/cache/atomic-structure-tools/structure-viewer'
versions=sorted((p for p in root.glob('*') if re.fullmatch(r'\d+\.\d+\.\d+', p.name)),key=lambda p:tuple(map(int,p.name.split('.'))),reverse=True)
for version in versions:
    plugin=version
    backend=Path.home()/'.local/share/atom-lens/backend'
    if (backend/'.atom-lens-managed').is_file() and (version/'.mcp.json').is_file():
        server=json.loads((version/'.mcp.json').read_text())['mcpServers']['structure-viewer']
        if server.get('args')==['-B',str(backend/'plugin/server.py')]:
            plugin=backend/'plugin'
    if not (plugin/'snapshot_queue.py').is_file():
        continue
    sys.path.insert(0,str(plugin))
    import snapshot_queue
    if getattr(snapshot_queue,'protocol',None)!=2:
        sys.exit(42)
    snapshot_queue.watch()
    break
else:
    sys.exit(42)
"""


def process_arguments(pid: int) -> list[str]:
    """Read exact argv from Darwin KERN_PROCARGS2; do not parse environment entries."""
    key = (ctypes.c_int * 3)(1, 49, pid)
    size = ctypes.c_size_t(0)
    sysctl = ctypes.CDLL(None).sysctl
    if sysctl(key, 3, None, ctypes.byref(size), None, 0) or not size.value:
        return []
    data = ctypes.create_string_buffer(size.value)
    if sysctl(key, 3, data, ctypes.byref(size), None, 0):
        return []
    raw = data.raw[:size.value]
    if len(raw)<5 or b"\0" not in raw[4:]:
        return []  # Process exited during inspection.
    count = struct.unpack_from("i", raw)[0]
    start = raw.index(b"\0", 4)
    return [arg.decode(errors="replace") for arg in raw[start:].lstrip(b"\0").split(b"\0", count)[:count]]


def codex_profile(argv: list[str]) -> dict | None:
    """Keep endpoint/auth options only. Never replay tunnels, commands or agent forwarding."""
    keys = {"hostname","port","user","identityfile","identitiesonly","proxyjump","proxycommand",
            "hostkeyalias","userknownhostsfile","globalknownhostsfile","identityagent","certificatefile",
            "addressfamily","canonicalizehostname"}
    options: list[str] = []
    config = default_config
    index = 1
    while index < len(argv) and argv[index].startswith("-"):
        token = argv[index]
        index += 1
        if token == "--":
            break
        flag = token[:2]
        if flag in ("-R","-L","-D","-W","-b","-F","-S","-J","-p","-l","-i","-o"):
            if not token[2:] and index >= len(argv):
                return None
            value = token[2:] or argv[index]
            index += int(not token[2:])
            if flag == "-F":
                config = value
                options.extend([flag,value])
            elif flag in ("-J","-p","-l","-i","-b"):
                options.extend([flag,value])
            elif flag == "-o" and re.split(r"[=\s]+",value,1)[0].lower() in keys:
                options.extend([flag,value])
        elif flag in ("-4","-6"):
            options.append(flag)
        elif not re.fullmatch(r"-[TvqnxNaA]+",token):
            return None
    command = " ".join(argv[index+1:])
    # Require the actual subcommand, not a socket path or a word in a user script.
    if not re.search(r"""(?:^|[\s;&|])["']?(?:[^\s"']*/)?codex["']?\s+app-server(?=[\s"']|$)""", command):
        return None
    host = argv[index]
    if not re.fullmatch(r"[\w.][\w.@:-]*",host):
        return None
    return {"host":host,"config":config,"options":options,"automatic":True}


def desktop_transport(parent: int, processes: dict[int, tuple[int, str]]) -> bool:
    """Exclude SSH launched by a shell, terminal or task under a desktop session."""
    ancestors: list[Path] = []
    while parent in processes and len(ancestors) < 12:
        parent, executable = processes[parent]
        path = Path(executable)
        if not path.is_absolute():
            return False
        if executable.endswith(("/ChatGPT.app/Contents/MacOS/ChatGPT", "/Codex.app/Contents/MacOS/Codex")):
            contents = path.parents[1]
            return all(contents in ancestor.parents for ancestor in ancestors)
        ancestors.append(path)
    return False


def active_profiles() -> list[dict]:
    """Inspect only SSH processes launched by the desktop app or its own helpers."""
    listing = subprocess.check_output(["/bin/ps","-axo","pid=,ppid=,comm="],text=True)
    processes = {}
    for line in listing.splitlines():
        fields = line.strip().split(None, 2)
        if len(fields) == 3:
            pid, parent, executable = fields
            processes[int(pid)] = int(parent), executable
    hosts = []
    for pid,(parent,executable) in processes.items():
        if executable != "/usr/bin/ssh" or not desktop_transport(parent, processes):
            continue
        profile = codex_profile(process_arguments(pid))
        if profile:
            hosts.append(profile)
    return hosts


def profile_key(profile: dict) -> tuple[str, str]:
    return profile["config"], profile["host"]


def desired_profiles(active: list[dict], saved: list[dict]) -> dict:
    targets = {profile_key(p):p for p in active}
    for p in saved:
        key = profile_key(p)
        # Retain the desktop connection's endpoint and authentication overrides.
        targets[key] = {**targets.get(key,{}),**p,"automatic":False}
    return targets


# Do not execute a manually installed legacy zipapp. It might claim another Mac's old inbox.
manual_queue = r"""
from pathlib import Path
import runpy, sys, zipfile
path=Path(sys.argv[1])
if not path.is_absolute() or path.is_symlink() or not path.is_file():
    sys.exit(42)
with zipfile.ZipFile(path) as bundle:
    if (bundle.comment!=b"Structure Viewer snapshot queue" or "protocol" not in bundle.namelist()
            or bundle.read("protocol")!=b"2"):
        sys.exit(42)
runpy.run_path(str(path),run_name="__main__")
"""


def worker_command(profile: dict) -> list[str]:
    remote = (shlex.join(["python3","-I","-B","-u","-c",manual_queue,profile["installed"]]) if profile.get("installed")
              else shlex.join(["python3","-I","-B","-u","-c",auto_queue]))
    options = profile.get("options")
    if options is None:
        options = ["-F",profile["config"]]
    return ["/usr/bin/ssh", *ssh_safety, *options, "-o", "ConnectTimeout=12", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=2", "--", profile["host"], remote]


def device_id() -> str:
    """Installation-local random ID. No hostname, username or hardware serial is sent."""
    folder = settings_path().parent
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / "save-device-id"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, encoding="ascii") as file:
            info = os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise ValueError("无效的保存助手设备文件")
            identifier = file.read(65)
            if not re.fullmatch(r"[0-9a-f]{64}", identifier):
                raise ValueError("无效的保存助手设备标识")
    else:
        identifier = secrets.token_hex(32)
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(identifier)
    return identifier


def machine_model() -> str:
    """Only publish a generic product family and a short public device tag."""
    try:
        result = subprocess.run(["/usr/sbin/system_profiler", "SPHardwareDataType", "-json"],
                                capture_output=True, timeout=8, check=True)
        name = json.loads(result.stdout)["SPHardwareDataType"][0]["machine_name"]
        if name in {"Mac mini", "Mac Studio", "Mac Pro", "MacBook", "MacBook Air", "MacBook Pro", "iMac", "iMac Pro"}:
            return name
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError, TypeError):
        pass
    return "Mac"


class Broker:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.workers = {}
        self.requests = {}
        self.ready = set()
        self.last_status = None
        self.stop = threading.Event()
        self.identity = {}

    def send(self, message: dict) -> None:
        with self.lock:
            print(json.dumps(message, ensure_ascii=False), flush=True)

    def identify(self) -> None:
        code = secrets.token_hex(16)
        self.identity = {"protocol": 2, "receiver": device_id(), "model": machine_model(),
                         "pairHash": hashlib.sha256(f"atom-lens-v2:{code}".encode()).hexdigest()}
        # Only the local native menu receives the code. The server sees a digest.
        self.send({"kind": "identity", "code": code, "model": self.identity["model"],
                   "tag": self.identity["receiver"][:6].upper()})

    def relay(self, key: tuple, process: subprocess.Popen) -> None:
        session = None
        try:
            process.stdin.write(json.dumps(self.identity).encode() + b"\n")
            process.stdin.flush()
            for line in process.stdout:
                message = json.loads(line)
                if (not isinstance(message, dict) or message.get("protocol") != 2
                        or message.get("receiver") != self.identity["receiver"]):
                    break
                with self.lock:
                    if message.get("kind") == "ready" and session is None:
                        session = message.get("session")
                        if not isinstance(session, str) or not re.fullmatch(r"[0-9a-f]{32}", session):
                            break
                        self.ready.add(key)
                    elif (message.get("kind") == "snapshot" and session and message.get("session") == session
                          and not any(p is process for p in self.requests.values())):
                        identifier = message["id"]
                        if not isinstance(identifier, str) or str(uuid.UUID(identifier)) != identifier:
                            break
                        self.requests[(*key, session, identifier)] = process
                        self.send({**message, "route": list(key)})
                    else:
                        break
        except (OSError, ValueError, KeyError, TypeError):
            pass
        finally:
            with self.lock:
                self.ready.discard(key)
                for request in [k for k, p in self.requests.items() if p is process]:
                    del self.requests[request]
            process.stdout.close()
            if process.poll() is None:
                process.terminate()
            process.wait()
            process.stdin.close()

    def acknowledgments(self) -> None:
        try:
            for line in iter(sys.stdin.buffer.raw.readline, b""):
                reply = json.loads(line)
                if (reply.get("receiver") != self.identity["receiver"]
                        or reply.get("status") not in {"saved", "cancelled", "error"}):
                    continue
                with self.lock:
                    process = self.requests.pop((*reply.pop("route", []), reply["session"], reply["id"]), None)
                    if process and process.poll() is None:
                        try:
                            process.stdin.write(json.dumps(reply).encode() + b"\n")
                            process.stdin.flush()
                        except OSError:
                            pass
        finally:
            self.stop.set()

    def run(self) -> None:
        self.identify()
        threading.Thread(target=self.acknowledgments,daemon=True).start()
        retry_at = {}
        active = []
        unavailable = set()
        try:
            while not self.stop.is_set():
                try:
                    active = active_profiles()
                except (OSError, subprocess.SubprocessError):
                    pass  # Preserve existing workers through a failed process listing.
                targets = desired_profiles(active,read_profiles(settings_path()))
                with self.lock:
                    for key,(profile,process,reader) in list(self.workers.items()):
                        if profile != targets.get(key) and process.poll() is None and process not in self.requests.values():
                            process.terminate()
                        if not reader.is_alive():
                            del self.workers[key]
                            if process.returncode == 42:
                                unavailable.add(key)
                            delay = 60 if process.returncode == 42 else 5
                            retry_at[key] = time.monotonic()+(delay if profile==targets.get(key) else 0)
                    for key,profile in targets.items():
                        if key in self.workers or time.monotonic()<retry_at.get(key,0):
                            continue
                        process = subprocess.Popen(worker_command(profile),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                                   stderr=subprocess.DEVNULL)
                        reader = threading.Thread(target=self.relay,args=(key,process),daemon=True)
                        self.workers[key] = profile,process,reader
                        reader.start()
                    unavailable.difference_update(self.ready)
                    state = [{k:v for k,v in {**p,"ready":key in self.ready,
                                               "missing":key in unavailable}.items() if k!="options"}
                             for key,p in sorted(targets.items())]
                    if state!=self.last_status:
                        self.send({"kind":"hosts","hosts":state})
                        self.last_status=state
                self.stop.wait(2)
        finally:
            for _,process,_ in self.workers.values():
                if process.poll() is None:
                    process.terminate()
            for _,process,_ in self.workers.values():
                process.wait()


if __name__ == "__main__":
    broker = Broker()
    signal.signal(signal.SIGTERM, lambda *_: broker.stop.set())
    broker.run()
