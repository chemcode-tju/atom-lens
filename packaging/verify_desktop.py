"""Verify a shipping desktop installer and run a real trajectory through its own host."""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import urllib.request

from desktop_version import release_metadata, release_version


def verify_signature(app: Path) -> None:
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)


def verify_deployment(app: Path, folder: Path) -> None:
    """Build and install the SSH payload using only the relocated app's resources."""
    resources = app / "Contents/Resources"
    environment = {**os.environ, "CODEX_HOME": str(folder / "deployment codex home"),
                   "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    probe = f"""
import base64, hashlib, sys
from pathlib import Path
sys.path.insert(0, {str(resources / 'native')!r})
from desktop_backend import RPCClient, runtime_bundle
import remote_bootstrap
payload = runtime_bundle()
target = Path({str(folder / 'deployment backend')!r})
remote_bootstrap.backend_directory = str(target)
request = {{'bundle': base64.b64encode(payload).decode(), 'sha256': hashlib.sha256(payload).hexdigest(), 'codex': False}}
for _ in range(2):
    result = remote_bootstrap.install(request)
    assert result['version'] and not result['codexInstalled'], result
assert (target / 'LICENSE').read_bytes() == Path({str(resources / 'LICENSE')!r}).read_bytes()
client = RPCClient([sys.executable, '-B', '-u', str(target / 'native/desktop_worker.py')])
try:
    client.call('initialize')
    opened = client.call('tools/call', {{'name': 'open_structure_path', 'arguments': {{'path': str(target / 'examples/water.xyz')}}}})
    frames = client.call('tools/call', {{'name': 'read_trajectory_frames', 'arguments': {{'token': opened['structuredContent']['file']['token'], 'frameLimit': 2}}}})
    assert frames['structuredContent']['frameCount'] == 2, frames
finally:
    client.close()
assert not Path({environment['CODEX_HOME']!r}).exists()
print('Relocated app deployment payload: license, fresh install, reinstall and two-frame worker passed.')
"""
    subprocess.run([str(resources / "python/bin/python3"), "-I", "-B", "-c", probe],
                   env=environment, cwd=folder, check=True, timeout=90)


def verify_host(resources: Path, python: Path, environment: dict[str, str]) -> str:
    """Open the bundled viewer and read both frames using the same RPC as the app."""
    home = Path(environment["CODEX_HOME"])
    host = subprocess.Popen([str(python), "-I", "-X", "utf8", "-B", "-u", str(resources / "native/desktop_host.py")],
                            env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    try:
        address = host.stdout.readline().strip()
        assert address.startswith("http://127.0.0.1:"), host.stderr.read() if host.poll() is not None else address
        def desktop_request(route: str, payload: dict) -> dict:
            request = urllib.request.Request(address + route, data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "X-Atom-Lens": "desktop"})
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        state = desktop_request("state", {})
        with urllib.request.urlopen(address + "widget", timeout=30) as response:
            desktop_widget = response.read().decode("utf-8")
        opened = desktop_request("rpc", {"session": state["session"], "method": "tools/call", "params": {
            "name": "open_structure_path", "arguments": {"path": str(resources / "examples/water.xyz")}}})
        frames = desktop_request("rpc", {"session": state["session"], "method": "tools/call", "params": {
            "name": "read_trajectory_frames", "arguments": {"token": opened["structuredContent"]["file"]["token"], "frameLimit": 2}}})
        assert frames["structuredContent"]["frameCount"] == 2
        assert not home.exists(), "Standalone viewer must not install or configure Codex"
    finally:
        host.stdin.close()
        host.wait(timeout=15)
        host.stdout.close()
        host.stderr.close()
    print("Standalone host opened two frames without creating Codex configuration.")
    return desktop_widget


def verify_install(resources: Path, target: str, folder: Path) -> None:
    """Require the packaged version, runtime and examples to match the selected release."""
    metadata = json.loads((resources / "desktop-release.json").read_text(encoding="utf-8"))
    if metadata != release_metadata(target) or metadata["preview"] is not None or metadata["build"] != 0:
        raise ValueError(f"Unexpected {target} installer metadata: {metadata}")
    is_windows = target.startswith("Windows-")
    for component in ("agent_setup.py", "diagnostics.py", "about.html", "ssh_profiles.py", "sftp_viewer.py",
                      "ssh_transport.py", "brands/LICENSE", "brands/antigravity.svg", "brands/codex.svg",
                      "brands/deepseek.svg", "SSHAskPass.exe" if is_windows else "SSHAskPass"):
        if not (resources / "native" / component).is_file():
            raise ValueError(f"Missing desktop component {component}")
    python = resources / ("python/python.exe" if is_windows else "python/bin/python3")
    if is_windows:
        expected_platform = {"Windows-x64": "win-amd64", "Windows-arm64": "win-arm64"}[target]
        detected_platform = subprocess.check_output(
            [str(python), "-I", "-B", "-c", "import sysconfig; print(sysconfig.get_platform())"],
            text=True, timeout=30,
        ).strip().lower()
        if detected_platform != expected_platform:
            raise ValueError(f"Expected bundled Python platform {expected_platform} for {target}, got {detected_platform}")
    else:
        expected_machine = {"macOS-arm64": "arm64", "macOS-x86_64": "x86_64"}[target]
        detected_machine = subprocess.check_output(
            [str(python), "-I", "-B", "-c", "import platform; print(platform.machine())"],
            text=True, timeout=30,
        ).strip().lower()
        if detected_machine != expected_machine:
            raise ValueError(f"Expected bundled Python arch {expected_machine} for {target}, got {detected_machine}")
    environment = {**os.environ, "CODEX_HOME": str(folder / "codex home"),
                   "LOCALAPPDATA": str(folder / "local"), "HOME": str(folder), "USERPROFILE": str(folder),
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    environment.pop("PYTHONHOME", None)
    environment.pop("PYTHONPATH", None)
    verify_host(resources, python, environment)
    print(f"Verified Atom Lens {metadata['version']} on {target}.")


def default_arch() -> str:
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        return "arm64" if machine == "arm64" else "x86_64"
    if sys.platform == "win32":
        return "arm64" if machine in {"arm64", "aarch64"} else "x64"
    return machine


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify a packaged Atom Lens desktop installer.")
    parser.add_argument("--arch", default=None, help="Target architecture (macOS: arm64/x86_64; Windows: x64/arm64).")
    args = parser.parse_args()
    arch = args.arch or default_arch()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="atom lens verification ") as directory:
        folder = Path(directory)
        if sys.platform == "darwin":
            if arch not in {"arm64", "x86_64"}:
                raise SystemExit(f"Unsupported macOS architecture: {arch}")
            sys.path.insert(0, str(root / "native"))
            from desktop_updates import stage_mac_app

            target = f"macOS-{arch}"
            image = root / f"dist/macos-{arch}/Atom-Lens-{release_version}-{target}.dmg"
            app = folder / "Atom Lens.app"
            subprocess.run(["hdiutil", "verify", str(image)], check=True, timeout=120)
            stage_mac_app(image, app, {"version": release_version, "build": 0, "target": target})
            for binary in (app / "Contents/MacOS/AtomLens",
                           app / "Contents/Resources/native/SnapshotSaver",
                           app / "Contents/Resources/native/MacUpdater"):
                archs = subprocess.check_output(["lipo", "-archs", str(binary)], text=True).strip().split()
                if archs != [arch]:
                    raise ValueError(f"Expected {binary.name} arch [{arch}], got {archs}")
            verify_install(app / "Contents/Resources", target, folder)
            verify_deployment(app, folder)
            verify_signature(app)
        elif sys.platform == "win32":
            if arch not in {"x64", "arm64"}:
                raise SystemExit(f"Unsupported Windows architecture: {arch}")
            target = f"Windows-{arch}"
            app = Path(os.environ["ATOM_LENS_TEST_INSTALL"]) / "app"
            shell = app / "resources/app"
            manifest = json.loads((shell / "package.json").read_text(encoding="utf-8"))
            if manifest["version"] != release_version or not (app / "AtomLens.exe").is_file():
                raise ValueError("Windows app is missing or has the wrong version.")
            electron_env = {**os.environ, "ELECTRON_RUN_AS_NODE": "1"}
            for script in ("main.cjs", "preload.cjs", "structure-save.cjs", "window-helpers.cjs"):
                subprocess.run([str(app / "AtomLens.exe"), "--check", str(shell / script)],
                               env=electron_env, check=True)
            exe_path = str(app / "AtomLens.exe")
            version_info = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "$v = (Get-Item -LiteralPath $env:ATOM_LENS_EXE).VersionInfo; "
                 "Write-Output \"$($v.ProductName)|$($v.FileDescription)\""],
                env={**os.environ, "ATOM_LENS_EXE": exe_path},
                text=True, timeout=30,
            ).strip()
            if version_info != "Atom Lens|Atom Lens":
                raise ValueError(f"Expected AtomLens.exe VersionInfo 'Atom Lens|Atom Lens', got {version_info!r}")
            detected_arch = subprocess.check_output(
                [str(app / "AtomLens.exe"), "-p", "process.arch"],
                env=electron_env, text=True, timeout=30,
            ).strip()
            if detected_arch != arch:
                raise ValueError(f"Expected Electron arch {arch}, got {detected_arch}")
            # Exercise the installed modules on the target file system, including non-ASCII exports.
            electron_env["ATOM_LENS_TEST_RESOURCES"] = str(app / "resources")
            for test in ("test_windows_shell.cjs", "test_structure_downloads.cjs"):
                subprocess.run([exe_path, str(root / "tests" / test)], cwd=folder,
                               env=electron_env, check=True, timeout=90)
            verify_install(app / "resources/atom-lens", target, folder)
        else:
            raise SystemExit("Run the installer check on a Mac or Windows host.")


if __name__ == "__main__":
    main()
