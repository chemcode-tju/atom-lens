"""Build the standalone Mac viewer with optional local and remote Codex plugins."""
from __future__ import annotations

# Configuration
mac_bundle_revision = 14
python_build = "20261026"
python_version = "3.11.18"
signing_identity = "-"
architectures = {
    "arm64": {
        "python_url": f"https://github.com/astral-sh/python-build-standalone/releases/download/{python_build}/cpython-{python_version}%2B{python_build}-aarch64-apple-darwin-install_only_stripped.tar.gz",
        "python_sha256": "f3e1cd83a7f1d70e58b0d69102c18bd6867d2f973068dc5cbfd5822e445c66df",
    },
    "x86_64": {
        "python_url": f"https://github.com/astral-sh/python-build-standalone/releases/download/{python_build}/cpython-{python_version}%2B{python_build}-x86_64-apple-darwin-install_only_stripped.tar.gz",
        "python_sha256": "d38edc2df25e7e7f886c802bf2fa552422b097c509dbdcbae828827470356095",
    },
}

from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import plistlib
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

from desktop_version import preview_revision, release_metadata, release_version


def run(command: list[str]) -> None:
    subprocess.run(command, check=True)


def runtime_archive(cache: Path, arch: str) -> Path:
    """Download the pinned official archive and verify it before extraction."""
    spec = architectures[arch]
    archive = cache / f"python-macos-{arch}-{python_build}.tar.gz"
    if not archive.exists():
        pending = archive.with_suffix(".download")
        with urllib.request.urlopen(spec["python_url"], timeout=120) as source, pending.open("wb") as output:
            shutil.copyfileobj(source, output)
        pending.rename(archive)
    with archive.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1048576), b""):
            digest.update(chunk)
    if digest.hexdigest() != spec["python_sha256"]:
        raise ValueError(f"Python archive checksum mismatch; remove and download again: {archive}")
    return archive


def extract_runtime(archive: Path, resources: Path) -> None:
    """Keep the official runtime, shared libraries and their included license texts."""
    with tarfile.open(archive) as bundle:
        for member in bundle.getmembers():
            if not member.name.startswith("python/") or ".." in Path(member.name).parts:
                raise ValueError(f"Unexpected archive path: {member.name}")
            if member.issym() or member.islnk():
                parent = posixpath.dirname(member.name) if member.issym() else ""
                target = posixpath.normpath(posixpath.join(parent, member.linkname))
                if not target.startswith("python/"):
                    raise ValueError(f"Unexpected archive link: {member.name}")
            if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
                raise ValueError(f"Unsupported archive entry: {member.name}")
        bundle.extractall(resources)


def create_icon(image: Path, small_image: Path, contents: Path, staging: Path) -> None:
    """Use heavier atom orbits at 16/32 pt so the icon survives downsampling."""
    iconset = staging / "AtomLens.iconset"
    iconset.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            suffix = "@2x" if scale == 2 else ""
            destination = iconset / f"icon_{size}x{size}{suffix}.png"
            source = small_image if size <= 32 else image
            subprocess.run(["sips", "-z", str(size * scale), str(size * scale), str(source),
                            "--out", str(destination)], stdout=subprocess.DEVNULL, check=True)
    run(["iconutil", "-c", "icns", str(iconset), "-o", str(contents / "Resources/AtomLens.icns")])


def compile_program(source: Path, destination: Path, arch: str, extra_framework: str = "") -> None:
    command = ["xcrun", "clang", "-arch", arch, "-mmacosx-version-min=12.0",
               "-fobjc-arc", "-fblocks", str(source), "-o", str(destination), "-framework", "Cocoa"]
    if extra_framework:
        command.extend(["-framework", extra_framework])
    run(command)


def populate_app(root: Path, app: Path, archive: Path, staging: Path, arch: str) -> None:
    spec = architectures[arch]
    contents = app / "Contents"
    resources = contents / "Resources"
    (contents / "MacOS").mkdir(parents=True)
    resources.mkdir()
    extract_runtime(archive, resources)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "archive")
    shutil.copytree(root / "plugin", resources / "plugin", ignore=ignore)
    catalog = resources / ".agents/plugins/marketplace.json"
    catalog.parent.mkdir(parents=True)
    shutil.copy2(root / ".agents/plugins/marketplace.json", catalog)
    shutil.copy2(root / "install.py", resources / "install.py")
    shutil.copy2(root / "LICENSE", resources / "LICENSE")
    native = resources / "native"
    native.mkdir()
    shutil.copytree(root / "native/brands", native / "brands", ignore=ignore)
    for filename in ("install_helper.py", "connection.py", "broker.py", "desktop_host.py", "desktop_backend.py",
                     "ssh_profiles.py", "ssh_transport.py", "sftp_viewer.py", "diagnostics.py", "agent_setup.py", "analysis_scripts.html", "analysis_library.py", "about.html",
                     "remote_analysis.py", "analysis_executor.py", "analysis_compute.py",
                     "desktop_worker.py", "desktop_profiles.py", "desktop_recents.py", "recents.js",
                     "tabs.js", "locations.js", "tour.js", "tabs.css", "desktop_updates.py", "update_sync.py", "remote_bootstrap.py", "desktop.html"):
        shutil.copy2(root / "native" / filename, native / filename)
    (resources / "design").mkdir(exist_ok=True)
    shutil.copy2(root / "design/app-icon.png", resources / "design/app-icon.png")
    metadata = release_metadata(f"macOS-{arch}")
    (resources / "desktop-release.json").write_text(json.dumps(metadata) + "\n", encoding="utf-8")
    (resources / "examples").mkdir()
    for sample in ("water.xyz", "path-sites.extxyz", "aqueous-interface.extxyz"):
        shutil.copy2(root / "examples" / sample, resources / "examples" / sample)
    run(["xcrun", "clang", "-arch", arch, "-mmacosx-version-min=12.0", "-fobjc-arc", "-fblocks",
         str(root / "native/Desktop.m"), str(root / "native/Installer.m"), str(root / "native/PlaybackPanel.m"),
         str(root / "native/StructureSave.m"),
         "-o", str(contents / "MacOS/AtomLens"),
         "-framework", "Cocoa", "-framework", "WebKit"])
    compile_program(root / "native/SnapshotSaver.m", native / "SnapshotSaver", arch, "UniformTypeIdentifiers")
    compile_program(root / "native/MacUpdater.m", native / "MacUpdater", arch)
    compile_program(root / "native/SSHAskPass.m", native / "SSHAskPass", arch)
    create_icon(root / "design/app-icon.png", root / "design/app-icon-small.png", contents, staging)
    info = {"CFBundleName": "Atom Lens", "CFBundleDisplayName": "Atom Lens",
            "CFBundleIdentifier": "org.atom-lens.installer", "CFBundleExecutable": "AtomLens",
            "CFBundlePackageType": "APPL", "CFBundleShortVersionString": release_version,
            "CFBundleVersion": str(preview_revision if preview_revision is not None else mac_bundle_revision),
            "CFBundleIconFile": "AtomLens",
            "LSMinimumSystemVersion": "12.0", "NSHighResolutionCapable": True,
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "CFBundleDocumentTypes": [{"CFBundleTypeName": "Atomic structures", "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate", "CFBundleTypeExtensions": [
                    "xyz", "extxyz", "traj", "vasp", "gro", "lammpstrj", "dump", "trr", "xtc", "cif",
                    "xyz.gz", "extxyz.gz", "lammpstrj.gz", "dump.gz",
                    "mmcif", "pdb", "svtraj", "chg", "chgcar", "chgdiff", "parchg", "locpot", "elfcar"]}]}
    if preview_revision is not None:
        info["AtomLensPreviewRevision"] = preview_revision
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    edition = f" Preview {preview_revision}" if preview_revision is not None else ""
    (resources / "RUNTIME-NOTICE.txt").write_text(
        f"Atom Lens {release_version}{edition} (macOS-{arch})\n"
        f"Python runtime: python-build-standalone (Astral)\n{spec['python_url']}\n"
        f"SHA256: {spec['python_sha256']}\nAll bundled Python licenses are retained under python/.\n"
        "Atom Lens: MIT (LICENSE). 3Dmol: plugin/web/vendor/LICENSE-3Dmol.txt.\n"
        "Mol* XTC decoder: MIT (plugin/web/vendor/LICENSE-Molstar.txt).\n",
        encoding="utf-8")
    # Check the actual bundled resources before producing a distributable artifact.
    probe = f"import sys; sys.path.insert(0, {str(native)!r}); from desktop_backend import runtime_bundle; runtime_bundle()"
    run([str(resources / "python/bin/python3"), "-I", "-B", "-c", probe])
    # Ad-hoc signing is for local review. Distribution signing/notarization is a separate release step.
    run(["codesign", "--force", "--deep", "--sign", signing_identity, str(app)])
    run(["codesign", "--verify", "--deep", "--strict", str(app)])


def image_device(image: Path) -> str | None:
    """Identify the whole disk for this build's temporary HFS+ image, even after unmount."""
    info = plistlib.loads(subprocess.check_output(["/usr/bin/hdiutil", "info", "-plist"]))
    paths = {str(image.absolute()), str(image.resolve())}
    matches = [entry for entry in info["images"] if entry.get("image-path") in paths]
    if not matches:
        return None
    devices = [item["dev-entry"] for item in matches[0]["system-entities"]
               if re.fullmatch(r"/dev/disk[0-9]+", item.get("dev-entry", ""))]
    if len(matches) != 1 or len(devices) != 1:
        raise RuntimeError(f"Cannot uniquely identify the disk for {image}")
    return devices[0]


def detach_volume(mount: Path, image: Path) -> None:
    """Retry busy volumes and handle a detach that finished after hdiutil returned."""
    target = str(mount)
    for attempt in range(7):
        force = attempt == 6
        command = ["/usr/bin/hdiutil", "detach", *(["-force"] if force else []), target]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0:
            return
        if not force:
            time.sleep(2 if attempt < 4 else 3)
        # A pre-created mount directory survives ejection. Only retry against the
        # disk still owned by this image, never a stale path or a reused disk ID.
        device = image_device(image)
        if device is None:
            if mount.is_mount():
                result.check_returncode()
            return
        if force:
            result.check_returncode()
        target = device


def create_styled_dmg(root: Path, app: Path, staging: Path, dmg: Path) -> None:
    """Build a Retina-styled UDZO DMG using hdiutil + ds_store/mac_alias (CI-safe, no Finder AppleScript)."""
    try:
        from ds_store import DSStore
        from mac_alias import Alias
    except ImportError as error:
        raise SystemExit(
            "Install DMG layout packages first: python3 -m pip install ds-store mac-alias"
        ) from error

    bg_1x = root / "design/dmg-background.png"
    bg_2x = root / "design/dmg-background@2x.png"
    if not bg_1x.is_file() or not bg_2x.is_file():
        raise FileNotFoundError("Missing design/dmg-background.png or design/dmg-background@2x.png")

    image_root = staging / "image"
    image_root.mkdir()
    run(["/usr/bin/ditto", str(app), str(image_root / app.name)])
    (image_root / "Applications").symlink_to("/Applications")

    rw_dmg = staging / "rw.dmg"
    # Give HFS+ plenty of free headroom for .DS_Store, HiDPI .background.tiff, and .VolumeIcon.icns.
    size_mb = max(160, sum(p.stat().st_size for p in image_root.rglob("*") if p.is_file() and not p.is_symlink()) // 1048576 + 64)
    run(["/usr/bin/hdiutil", "create", "-volname", "Atom Lens", "-srcfolder", str(image_root),
         "-fs", "HFS+", "-format", "UDRW", "-size", f"{size_mb}m", "-ov", str(rw_dmg)])

    mount = staging / "mount"
    mount.mkdir()
    run(["/usr/bin/hdiutil", "attach", "-readwrite", "-noverify", "-noautoopen", "-nobrowse",
         "-mountpoint", str(mount), str(rw_dmg)])
    try:
        bg_target = mount / ".background.tiff"
        run(["/usr/bin/tiffutil", "-cathidpicheck", str(bg_1x), str(bg_2x), "-out", str(bg_target)])

        vol_icon = mount / ".VolumeIcon.icns"
        shutil.copyfile(app / "Contents/Resources/AtomLens.icns", vol_icon)
        setfile = shutil.which("SetFile") or "/usr/bin/SetFile"
        if Path(setfile).is_file():
            run([setfile, "-a", "C", str(mount)])

        alias = Alias.for_file(str(bg_target))
        bwsp = {
            "ShowStatusBar": False,
            "WindowBounds": "{{200, 140}, {660, 388}}",
            "ContainerShowSidebar": False,
            "PreviewPaneVisibility": False,
            "SidebarWidth": 180,
            "ShowTabView": False,
            "ShowToolbar": False,
            "ShowPathbar": False,
            "ShowSidebar": False,
        }
        icvp = {
            "viewOptionsVersion": 1,
            "backgroundType": 2,
            "backgroundColorRed": 0.96,
            "backgroundColorGreen": 0.97,
            "backgroundColorBlue": 0.985,
            "backgroundImageAlias": alias.to_bytes(),
            "gridOffsetX": 0.0,
            "gridOffsetY": 0.0,
            "gridSpacing": 100.0,
            "arrangeBy": "none",
            "showIconPreview": False,
            "showItemInfo": False,
            "labelOnBottom": True,
            "textSize": 13.0,
            "iconSize": 112.0,
            "scrollPositionX": 0.0,
            "scrollPositionY": 0.0,
        }
        with DSStore.open(str(mount / ".DS_Store"), "w+") as store:
            store["."]["vSrn"] = ("long", 1)
            store["."]["bwsp"] = bwsp
            store["."]["icvp"] = icvp
            store["."]["icvl"] = (b"type", b"icnv")
            store[app.name]["Iloc"] = (176, 234)
            store["Applications"]["Iloc"] = (484, 234)

        shutil.rmtree(mount / ".Trashes", ignore_errors=True)
        shutil.rmtree(mount / ".fseventsd", ignore_errors=True)
        shutil.rmtree(mount / ".Spotlight-V100", ignore_errors=True)
        run(["/bin/sync"])
    finally:
        detach_volume(mount, rw_dmg)

    run(["/usr/bin/hdiutil", "convert", str(rw_dmg), "-format", "UDZO",
         "-imagekey", "zlib-level=9", "-ov", "-o", str(dmg)])


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the standalone macOS Atom Lens DMG.")
    parser.add_argument("--arch", choices=sorted(architectures), default=platform.machine(),
                        help="Target macOS CPU architecture (defaults to the host Mac architecture).")
    args = parser.parse_args()
    arch = args.arch
    if platform.system() != "Darwin" or platform.machine() != arch:
        raise SystemExit(f"Build macOS-{arch} on a matching Mac host (current: {platform.system()} {platform.machine()}).")
    root = Path(__file__).resolve().parents[1]
    output = root / "dist" / f"macos-{arch}"
    output.mkdir(parents=True, exist_ok=True)
    cache = root / "dist/build-cache"
    cache.mkdir(parents=True, exist_ok=True)
    archive = runtime_archive(cache, arch)
    with tempfile.TemporaryDirectory(prefix="atomlens-build-", dir=output) as temporary:
        staging = Path(temporary)
        app = staging / "Atom Lens.app"
        populate_app(root, app, archive, staging, arch)
        edition = f"-preview-{preview_revision}" if preview_revision is not None else ""
        dmg_name = f"Atom-Lens-{release_version}-macOS-{arch}{edition}.dmg"
        dmg = staging / dmg_name
        create_styled_dmg(root, app, staging, dmg)
        # Replace only these generated artifacts, never the working repository or user installations.
        destination = output / app.name
        if destination.exists():
            shutil.rmtree(destination)
        shutil.move(str(app), destination)
        os.replace(dmg, output / dmg_name)
        checksum = hashlib.sha256((output / dmg_name).read_bytes()).hexdigest()
        (output / "SHA256SUMS.txt").write_text(f"{checksum}  {dmg_name}\n")
    print(f"Built: {output / dmg_name}\nApp preview: {output / 'Atom Lens.app'}")


if __name__ == "__main__":
    main()
