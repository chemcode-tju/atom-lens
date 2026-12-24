"""Verify a relocated Mac bundle and real Codex registration in temporary folders."""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import platform
import shutil
import subprocess
import tempfile

from verify_desktop import verify_deployment, verify_host, verify_signature


def verify_runtime(root: Path, app: Path, folder: Path) -> None:
    """Exercise the installed cache without a Python or Codex executable on PATH."""
    resources = app / "Contents/Resources"
    python = resources / "python/bin/python3"
    home = folder / "codex home"
    environment = {**os.environ, "CODEX_HOME": str(home), "PATH": "/usr/bin:/bin",
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    environment.pop("PYTHONHOME", None)
    environment.pop("PYTHONPATH", None)
    desktop_widget = verify_host(resources, python, environment)
    for _ in range(2):
        subprocess.run([str(python), "-I", "-B", str(resources / "install.py")],
                       env=environment, check=True, capture_output=True, text=True, timeout=90)
    version = json.loads((resources / "plugin/.codex-plugin/plugin.json").read_text())["version"]
    cached = home / "plugins/cache/atomic-structure-tools/structure-viewer" / version
    config = json.loads((cached / ".mcp.json").read_text())["mcpServers"]["structure-viewer"]
    assert config["command"] == str(python), config["command"]
    assert config["args"] == ["-B", str((resources / "plugin/server.py").resolve())]
    assert not (cached / "web").exists()
    request = {"jsonrpc": "2.0", "id": 1, "method": "resources/read",
               "params": {"uri": "ui://structure-viewer/editor.html"}}
    result = subprocess.run([config["command"], *config["args"]], cwd=cached / config["cwd"],
                            env={**environment, **config["env"]}, input=json.dumps(request) + "\n",
                            text=True, check=True, capture_output=True, timeout=30)
    assert json.loads(result.stdout)["result"]["contents"][0]["text"] == desktop_widget
    print("Codex cache starts the app runtime and serves the identical desktop widget.")
    probe = f"""
import sys, ssl, ctypes, fcntl
sys.path.insert(0, {str(resources / 'plugin')!r})
import server
opened = server.dispatch('tools/call', {{'name': 'open_structure_path', 'arguments': {{'path': {str(root / 'examples/water.xyz')!r}}}}})
token = opened['structuredContent']['file']['token']
frames = server.dispatch('tools/call', {{'name': 'read_trajectory_frames', 'arguments': {{'token': token, 'frameLimit': 2}}}})['structuredContent']
assert frames['frameCount'] == 2, frames
sys.path.insert(0, {str(resources / 'native')!r})
import connection, broker
print('Relocated runtime: SSL/ctypes/fcntl, shared viewer, two frames and helper imports passed.')
"""
    subprocess.run([str(python), "-E", "-s", "-B", "-c", probe], env=environment,
                   cwd=folder, check=True, timeout=30)
    ssh_config = folder / "test ssh config"
    ssh_config.write_text("Host test-host\n  HostName example.invalid\n")
    result = subprocess.run([str(python), "-E", "-s", "-B", str(resources / "native/connection.py")],
                            input=json.dumps({"action": "aliases", "config": str(ssh_config)}),
                            env=environment, text=True, capture_output=True, check=True, timeout=30)
    assert json.loads(result.stdout) == ["test-host"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify a relocated macOS Atom Lens bundle.")
    parser.add_argument("--arch", choices=("arm64", "x86_64"), default=platform.machine(),
                        help="Target macOS CPU architecture (defaults to the host Mac architecture).")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    source = root / "dist" / f"macos-{args.arch}" / "Atom Lens.app"
    verify_signature(source)
    with tempfile.TemporaryDirectory(prefix="atom lens relocation ") as directory:
        folder = Path(directory)
        app = folder / "Applications/Atom Lens.app"
        shutil.copytree(source, app, symlinks=True)
        verify_signature(app)
        verify_deployment(app, folder)
        verify_runtime(root, app, folder)
        verify_signature(app)
    print("First install, reinstall, relocation and unchanged app signature passed.")


if __name__ == "__main__":
    main()
