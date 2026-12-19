"""Run with python3 tests/verify_remote_codex.py on a Mac or Linux host with Codex.

This is a separate acceptance check, so the normal test suite needs no Codex CLI.
Only a disposable local marketplace is created. No chat or model request is sent.
"""
from __future__ import annotations

# Configuration
legacy_version = "0.13.3"

from pathlib import Path
from unittest.mock import patch
import base64
import hashlib
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "native"))
import install as installer
import remote_bootstrap as remote
from desktop_backend import runtime_bundle


def receive(process: subprocess.Popen, request_id: int) -> dict:
    """Ignore notifications while waiting for the corresponding app-server reply."""
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if not select.select([process.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
            break
        line = process.stdout.readline()
        if not line:
            raise RuntimeError("Codex closed the verification connection.")
        message = json.loads(line)
        if message.get("id") == request_id and "method" not in message:
            if "error" in message:
                raise RuntimeError(message["error"])
            return message["result"]
    raise TimeoutError("Codex did not return its MCP inventory.")


def loaded_version(codex: Path, scratch: Path) -> str:
    """Ask a fresh Codex process which MCP server it actually started."""
    init = {"id": 1, "method": "initialize", "params": {
        "clientInfo": {"name": "atom_lens_verification", "version": "1.0"},
        "capabilities": {"experimentalApi": True}}}
    query = {"id": 2, "method": "mcpServerStatus/list", "params": {"detail": "full"}}
    with subprocess.Popen([codex, "app-server"], cwd=scratch, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0) as process:
        try:
            process.stdin.write((json.dumps(init) + "\n").encode())
            receive(process, 1)
            process.stdin.write(b'{"method":"initialized","params":{}}\n')
            process.stdin.write((json.dumps(query) + "\n").encode())
            servers = receive(process, 2)["data"]
            plugin, = [item for item in servers if item.get("pluginId") == remote.plugin_id]
            assert not plugin.get("toolsError") and "inspect_structure" in plugin["tools"]
            return plugin["serverInfo"]["version"]
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()  # Only the private test process, never the user's Codex.


def verify_live_upgrade(codex: Path, scratch: Path, version: str) -> None:
    """Upgrade a managed build under an existing, isolated Codex conversation."""
    def call(method: str, identifier: int, params: dict) -> dict:
        body = {"id": identifier, "method": method, "params": params}
        process.stdin.write((json.dumps(body) + "\n").encode())
        return receive(process, identifier)

    candidate = scratch / "next-release"
    for path in remote.runtime_files(root):
        output = candidate / path.relative_to(root)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, output)
    manifest = candidate / "plugin/.codex-plugin/plugin.json"
    metadata = json.loads(manifest.read_text())
    major, minor, patch_number = version.split(".")
    upcoming = f"{major}.{minor}.{int(patch_number) + 1}"
    manifest.write_text(json.dumps({**metadata, "version": upcoming}))
    payload = runtime_bundle(candidate)
    request = {"codex": False, "bundle": base64.b64encode(payload).decode(), "managedOnly": True,
               "refresh": True, "sha256": hashlib.sha256(payload).hexdigest()}
    with subprocess.Popen([codex, "app-server"], cwd=scratch, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0) as process:
        try:
            call("initialize", 1, {"clientInfo": {"name": "atom_lens_upgrade", "version": "1.0"},
                                   "capabilities": {"experimentalApi": True}})
            process.stdin.write(b'{"method":"initialized","params":{}}\n')
            options = {"cwd": str(scratch), "ephemeral": True, "approvalPolicy": "never", "sandbox": "read-only"}
            thread = call("thread/start", 2, options)["thread"]["id"]
            rows = call("mcpServerStatus/list", 3, {"threadId": thread, "detail": "full"})["data"]
            viewer, = [row for row in rows if row.get("pluginId") == remote.plugin_id]
            probe = {"threadId": thread, "server": viewer["name"], "tool": "list_shared_structures", "arguments": {}}
            assert call("mcpServer/tool/call", 4, probe)["structuredContent"]["runtimeVersion"] == version
            for identifier in (5, 6):
                status = remote.install(request)
                live = status["codexLive"]
                assert live["reloaded"] and not live["needsReconnect"], live
                assert call("mcpServer/tool/call", identifier, probe)["structuredContent"]["runtimeVersion"] == upcoming
            print(f"Live Codex thread verified {version} → {upcoming} and same-version reload without reconnect.")
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()


def verify(codex: Path, scratch: Path, home: Path) -> None:
    """Seed an old snapshot, perform a normal update twice, and retain its cache."""
    source = home / "structure-viewer-source"
    installer.prepare_package(root, source, Path(sys.executable))
    manifest = source / "plugin/.codex-plugin/plugin.json"
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    version = metadata["version"]
    assert legacy_version != version
    metadata["version"] = legacy_version
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    installer.register_plugin(codex, source, home)
    assert loaded_version(codex, scratch) == legacy_version
    previous = remote.cache_directory(home, legacy_version)
    inode = previous.stat().st_ino
    profile = (home / "config.toml").read_bytes()
    payload = runtime_bundle()
    request = {"codex": False, "bundle": base64.b64encode(payload).decode(),
               "sha256": hashlib.sha256(payload).hexdigest()}
    for _ in range(2):
        result = remote.install(request)
        assert result["codexVerified"] and result["codexVersion"] == version
        assert loaded_version(codex, scratch) == version
        assert previous.stat().st_ino == inode and (previous / "server.py").is_file()
        assert (home / "config.toml").read_bytes() == profile
    print(f"Codex loaded {legacy_version} → {version}. Repeat update, old cache and configuration verified.")
    verify_live_upgrade(codex, scratch, version)
    assert (home / "config.toml").read_bytes() == profile


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="atom-lens-codex-test-") as temporary:
        scratch = Path(temporary).resolve()
        home = scratch / ".codex"
        home.mkdir()
        environment = {"HOME": str(scratch), "CODEX_HOME": str(home), "LANG": "C.UTF-8",
                       "PATH": os.environ["PATH"], "PWD": str(scratch),
                       "XDG_CONFIG_HOME": str(scratch / "config"), "XDG_DATA_HOME": str(scratch / "data"),
                       "XDG_CACHE_HOME": str(scratch / "cache")}
        original = Path.cwd()
        try:
            os.chdir(scratch)
            with patch.dict(os.environ, environment, clear=True), \
                    patch.object(remote, "backend_directory", str(scratch / "backend")):
                codex = installer.find_codex(home)
                verify(codex, scratch, home)
        finally:
            os.chdir(original)


if __name__ == "__main__":
    main()
