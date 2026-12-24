"""Build/register the Mac helper and install its user-approved login agent."""
# Configuration
application_name = "Atom Lens Helper.app"
legacy_application_name = "Structure Snapshot Saver.app"
helper_label = "org.atom-lens.helper"
legacy_helper_label = "org.structure-viewer.snapshot-saver"

from pathlib import Path
import os
import platform
import plistlib
import shutil
import tempfile
import subprocess
import sys


def install_app_icon(root: Path, resources: Path, staging: Path) -> bool:
    bundled = root.parent / "AtomLens.icns"
    if bundled.is_file():
        shutil.copy2(bundled, resources / "AtomLens.icns")
        return True
    large = root.parent / "design/app-icon.png"
    small = root.parent / "design/app-icon-small.png"
    if not large.is_file():
        return False
    iconset = staging / "AtomLens.iconset"
    iconset.mkdir()
    try:
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                suffix = "@2x" if scale == 2 else ""
                source = small if size <= 32 and small.is_file() else large
                subprocess.run(["/usr/bin/sips", "-z", str(size * scale), str(size * scale), str(source),
                                "--out", str(iconset / f"icon_{size}x{size}{suffix}.png")],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        subprocess.run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(resources / "AtomLens.icns")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def main() -> None:
    if platform.system() != "Darwin":
        raise SystemExit("保存助手只安装在 Mac 上；服务器只需运行 python3 install.py。")
    root = Path(__file__).resolve().parent
    prebuilt = root / "SnapshotSaver"
    if not prebuilt.is_file():
        compiler = subprocess.run(["/usr/bin/xcrun", "--find", "clang"], capture_output=True, check=False)
        if compiler.returncode:
            raise SystemExit("源码安装保存助手需要 Apple Command Line Tools。请先运行 xcode-select --install，\n"
                             "或使用内置保存助手的 Mac 图形安装包。")
    app = Path.home() / "Applications" / application_name
    legacy_app = Path.home() / "Applications" / legacy_application_name
    label = helper_label
    domain = f"gui/{os.getuid()}"
    agent = Path.home() / "Library/LaunchAgents" / f"{label}.plist"
    legacy_agent = Path.home() / "Library/LaunchAgents" / f"{legacy_helper_label}.plist"
    app.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=app.parent) as staging:
        staged = Path(staging) / application_name
        contents = staged / "Contents"
        executable = contents / "MacOS/AtomLensHelper"
        executable.parent.mkdir(parents=True)
        resources = contents / "Resources"
        resources.mkdir()
        for filename in ("connection.py", "broker.py"):
            shutil.copy2(root / filename, resources)
        for filename in ("snapshot_queue.py", "local_export.py"):
            shutil.copy2(root.parent / "plugin" / filename, resources)
        (resources / "python-executable.txt").write_text(sys.executable, encoding="utf-8")
        if prebuilt.is_file():
            shutil.copy2(prebuilt, executable)
        else:
            subprocess.run(["/usr/bin/xcrun", "clang", "-fobjc-arc", "-fblocks", str(root / "SnapshotSaver.m"), "-o", str(executable), "-framework", "Cocoa", "-framework", "UniformTypeIdentifiers"], check=True)
        info = {"CFBundleName": "Atom Lens Helper", "CFBundleDisplayName": "Atom Lens Helper",
                "CFBundleIdentifier": label, "CFBundleExecutable": executable.name,
                "CFBundlePackageType": "APPL", "CFBundleVersion": "11", "LSUIElement": True}
        if install_app_icon(root, resources, Path(staging)):
            info["CFBundleIconFile"] = "AtomLens"
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(staged)], check=True)
        agent.parent.mkdir(parents=True, exist_ok=True)
        program = app / "Contents/MacOS/AtomLensHelper"
        new_agent = plistlib.dumps({"Label": label, "ProgramArguments": [str(program)],
                                   "RunAtLoad": True, "LimitLoadToSessionType": "Aqua"})
        backup = Path(staging) / "previous.app"
        old_agent = agent.read_bytes() if agent.exists() else None
        subprocess.run(["launchctl", "bootout", f"{domain}/{legacy_helper_label}"], capture_output=True, check=False)
        subprocess.run(["launchctl", "bootout", f"{domain}/{label}"], capture_output=True, check=False)
        if app.exists():
            app.rename(backup)
        try:
            staged.rename(app)
            subprocess.run(["/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister", "-f", str(app)], check=True)
            agent.write_bytes(new_agent)
            subprocess.run(["launchctl", "bootstrap", domain, str(agent)], check=True)
        except Exception:
            if app.exists():
                app.rename(staged)
            if backup.exists():
                backup.rename(app)
            if old_agent is None:
                agent.unlink(missing_ok=True)
            else:
                agent.write_bytes(old_agent)
                subprocess.run(["launchctl", "bootstrap", domain, str(agent)], check=False)
            if legacy_agent.exists():
                subprocess.run(["launchctl", "bootstrap", domain, str(legacy_agent)], check=False)
            raise
        if legacy_agent.is_file() and not legacy_agent.is_symlink():
            legacy_agent.unlink(missing_ok=True)
        if legacy_app.is_dir() and not legacy_app.is_symlink():
            shutil.rmtree(legacy_app, ignore_errors=True)
    print(f"Installed helper: {app}\nLogin agent: {agent}\n菜单栏 Atom Lens 图标 → 远程保存")


if __name__ == "__main__":
    main()
