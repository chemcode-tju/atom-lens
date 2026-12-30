"""Build standalone Windows x64 or ARM64 installers with NSIS and pinned runtimes."""
from __future__ import annotations

# Configuration
electron_version = "45.4.1"
python_build = "20261026"
python_version = "3.11.18"
rcedit_version = "2.0.0"
rcedit_url = f"https://github.com/electron/rcedit/releases/download/v{rcedit_version}/rcedit-x64.exe"
rcedit_sha256 = "3e7801db1a5edbec91b49a24a094aad776cb4515488ea5a4ca2289c400eade2a"
architectures = {
    "x64": {
        "electron_arch": "x64",
        "electron_sha256": "2ba6223afa9121f42831fefe92c434334907540165294fc56697449d12e7cfe9",
        "python_triple": "x86_64-pc-windows-msvc",
        "python_sha256": "67215a7bf1643e33d01b17ee3f1e91a8b0b39163746855ee02594bf0608f68b4",
    },
    "arm64": {
        "electron_arch": "arm64",
        "electron_sha256": "5ad2f09093cba71ad7dc8ddb2ef7261978c9130aa07e492556efe802f6ca74e9",
        "python_triple": "aarch64-pc-windows-msvc",
        "python_sha256": "fd1a672de25934236a53d149dd512b2694d6f9bc82e90a58aeea6d9549298922",
    },
}

from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

from desktop_version import preview_revision, release_metadata, release_version


def sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def download(path: Path, url: str, expected: str) -> Path:
    """Keep verified downloads in the build cache for reproducible offline rebuilds."""
    if path.is_file() and sha256(path) == expected:
        return path
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        with urllib.request.urlopen(url, timeout=120) as source, temporary.open("wb") as output:
            shutil.copyfileobj(source, output)
        if sha256(temporary) != expected:
            raise ValueError(f"Download checksum mismatch: {url}")
        temporary.replace(path)
        return path
    finally:
        temporary.unlink(missing_ok=True)


def default_arch() -> str:
    if sys.platform == "win32" and platform.machine().lower() in {"arm64", "aarch64"}:
        return "arm64"
    return "x64"


def populate_application(root: Path, app: Path, python_archive: Path, arch: str) -> None:
    resources = app / "resources"
    viewer = resources / "atom-lens"
    viewer.mkdir(parents=True)
    with tarfile.open(python_archive) as bundle:
        bundle.extractall(viewer, filter="data")
    if not (viewer / "python/python.exe").is_file():
        raise ValueError("The bundled Python executable is missing")

    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "archive")
    shutil.copytree(root / "plugin", viewer / "plugin", ignore=ignore)
    shutil.copytree(root / "native/brands", viewer / "native/brands", ignore=ignore)
    for filename in ("LICENSE", "install.py", ".agents/plugins/marketplace.json", "examples/water.xyz",
                     "examples/path-sites.extxyz", "examples/aqueous-interface.extxyz",
                     "native/connection.py", "native/desktop_host.py", "native/desktop_backend.py",
                     "native/remote_analysis.py", "native/analysis_executor.py", "native/analysis_compute.py",
                     "native/ssh_profiles.py", "native/ssh_transport.py", "native/sftp_viewer.py",
                     "native/desktop_worker.py", "native/desktop_profiles.py", "native/desktop_recents.py", "native/recents.js",
                     "native/tabs.js", "native/locations.js", "native/tour.js", "native/tabs.css", "native/desktop_updates.py", "native/update_sync.py", "native/remote_bootstrap.py",
                     "native/desktop.html", "native/diagnostics.py", "native/agent_setup.py", "native/analysis_scripts.html", "native/analysis_library.py", "native/about.html", "design/app-icon.png"):
        destination = viewer / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / filename, destination)

    shell = resources / "app"
    shell.mkdir()
    for filename in ("main.cjs", "preload.cjs", "structure-save.cjs", "window-helpers.cjs"):
        shutil.copy2(root / "native/windows" / filename, shell)
    shutil.copy2(root / "native/windows/AtomLens.ico", viewer)
    manifest = {"name": "atom-lens", "productName": "Atom Lens", "version": release_version, "main": "main.cjs"}
    (shell / "package.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    metadata = release_metadata(f"Windows-{arch}")
    (viewer / "desktop-release.json").write_text(json.dumps(metadata) + "\n", encoding="utf-8")
    edition = f" Preview {preview_revision}" if preview_revision is not None else ""
    (viewer / "RUNTIME-NOTICE.txt").write_text(
        f"Atom Lens {release_version}{edition} for Windows ({arch})\n"
        f"Electron {electron_version} (win32-{arch}). See LICENSE and LICENSES.chromium.html in the app directory.\n"
        f"Python {python_version} (Astral python-build-standalone {python_build}, {architectures[arch]['python_triple']}). "
        "See the notices in the python directory.\n"
        "Atom Lens: MIT (LICENSE). Third-party viewer licenses are in plugin/web/vendor.\n",
        encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the standalone Windows Atom Lens setup.")
    parser.add_argument("--arch", choices=sorted(architectures), default=default_arch(),
                        help="Target Windows CPU architecture (x64 or arm64).")
    args = parser.parse_args()
    arch = args.arch
    spec = architectures[arch]

    compiler = shutil.which("makensis")
    if not compiler:
        raise SystemExit("Install NSIS 3 and make makensis available on PATH.")
    root = Path(__file__).resolve().parents[1]
    output = root / f"dist/windows-{arch}"
    cache = root / "dist/build-cache"
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)

    electron_name = f"electron-v{electron_version}-win32-{spec['electron_arch']}.zip"
    electron = download(cache / electron_name,
                        f"https://github.com/electron/electron/releases/download/v{electron_version}/{electron_name}",
                        spec["electron_sha256"])
    python_name = f"cpython-{python_version}%2B{python_build}-{spec['python_triple']}-install_only_stripped.tar.gz"
    python = download(cache / f"python-windows-{arch}-{python_build}.tar.gz",
                      f"https://github.com/astral-sh/python-build-standalone/releases/download/{python_build}/{python_name}",
                      spec["python_sha256"])

    edition = f"-preview-{preview_revision}" if preview_revision is not None else ""
    name = f"Atom-Lens-{release_version}-Windows-{arch}{edition}-Setup.exe"
    with tempfile.TemporaryDirectory(prefix="atomlens-windows-") as temporary:
        staging = Path(temporary)
        app = staging / "app"
        with zipfile.ZipFile(electron) as bundle:
            bundle.extractall(app)
        (app / "electron.exe").rename(app / "AtomLens.exe")
        (app / "resources/default_app.asar").unlink()
        populate_application(root, app, python, arch)
        icon = app / "resources/atom-lens/AtomLens.ico"
        if sys.platform == "win32":
            rcedit = download(cache / f"rcedit-{rcedit_version}-x64.exe", rcedit_url, rcedit_sha256)
            subprocess.run([
                str(rcedit), str(app / "AtomLens.exe"),
                "--set-icon", str(icon),
                "--set-file-version", f"{release_version}.0",
                "--set-product-version", release_version,
                "--set-version-string", "ProductName", "Atom Lens",
                "--set-version-string", "FileDescription", "Atom Lens",
                "--set-version-string", "InternalName", "AtomLens",
                "--set-version-string", "OriginalFilename", "AtomLens.exe",
                "--set-version-string", "CompanyName", "Atom Lens",
                "--set-version-string", "LegalCopyright", "Atom Lens contributors (MIT)",
            ], check=True)
        switch = "/" if sys.platform == "win32" else "-"
        helper = app / "resources/atom-lens/native/SSHAskPass.exe"
        subprocess.run([compiler, f"{switch}INPUTCHARSET", "UTF8", f"{switch}DOUTPUT_FILE={helper}",
                        str(root / "native/windows/SSHAskPass.nsi")], cwd=staging, check=True)
        installer = staging / name
        # NSIS on Windows needs native separators in recursive wildcards.
        subprocess.run([compiler, f"{switch}INPUTCHARSET", "UTF8",
                        f"{switch}DTARGET_ARCH={arch}",
                        f"{switch}DAPP_FILES={app / '*'}", f"{switch}DAPP_ICON={icon}",
                        f"{switch}DOUTPUT_FILE={installer}", f"{switch}DRELEASE_VERSION={release_version}",
                        str(root / "packaging/windows.nsi")],
                       cwd=staging, check=True)
        pending = output / f"{name}.pending"
        shutil.copyfile(installer, pending)
        os.replace(pending, output / name)
    (output / "SHA256SUMS.txt").write_text(f"{sha256(output / name)}  {name}\n", encoding="utf-8")
    print(f"Built: {output / name}")


if __name__ == "__main__":
    main()
