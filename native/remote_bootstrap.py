"""Read one installation request from stdin; use only the user's managed backend."""
from __future__ import annotations

# Configuration
backend_directory = "~/.local/share/atom-lens/backend"

from contextlib import ExitStack
from pathlib import Path
from types import ModuleType
import base64
import hashlib
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

plugin_id = "structure-viewer@atomic-structure-tools"


def find_codex() -> str:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    candidates = [shutil.which("codex"), str(home / "bin/codex")]
    candidates.extend(str(path) for path in home.glob("bin/*/codex"))
    if platform.system() == "Darwin":
        for directory in (Path("/Applications"), Path.home() / "Applications"):
            for name in ("Codex.app", "ChatGPT.app"):
                resources = directory / name / "Contents/Resources"
                candidates.extend(str(resources / name) for name in ("codex-cli/bin/codex", "codex"))
    for executable in dict.fromkeys(candidates):
        if not executable or not Path(executable).is_file():
            continue
        try:
            result = subprocess.run([executable, "plugin", "add", "--help"], capture_output=True, timeout=10)
            if result.returncode == 0:
                return executable
        except (OSError, subprocess.TimeoutExpired):
            continue
    return ""


def codex_registration(executable: str) -> dict | None:
    """Return this marketplace's entry, {} for missing and None for an unreadable registry."""
    if not executable:
        return None
    try:
        result = subprocess.run([executable, "plugin", "list", "--marketplace", "atomic-structure-tools", "--json"],
                                capture_output=True, text=True, timeout=15, check=True)
        installed = json.loads(result.stdout)["installed"]
        if not isinstance(installed, list):
            return None
        return next((item for item in installed if item.get("pluginId") == plugin_id), {})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return None


def codex_plugin_installed(executable: str) -> bool | None:
    registration = codex_registration(executable)
    return None if registration is None else bool(registration)


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().absolute()


def managed_registration(home: Path, registration: dict) -> bool:
    """Do not take over a different local marketplace or another structure viewer."""
    source = home / "structure-viewer-source"
    origin = registration.get("marketplaceSource") or {}
    plugin = registration.get("source") or {}
    marker = source / ".structure-viewer-managed"
    if (not isinstance(origin, dict) or not isinstance(plugin, dict)
            or origin.get("sourceType") != "local" or plugin.get("source") != "local"
            or source.is_symlink() or (source / "plugin").is_symlink()
            or marker.is_symlink() or not marker.is_file()):
        return False
    # Codex may canonicalize CODEX_HOME (e.g. /var -> /private/var on Mac).
    # Only canonicalize the trusted parent, never follow a registered location.
    for parent in (home, home.resolve()):
        expected = parent / "structure-viewer-source"
        if origin.get("source") == str(expected) and plugin.get("path") == str(expected / "plugin"):
            return True
    return False


def cache_directory(home: Path, version: str) -> Path:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+(?:[-+][a-zA-Z0-9.-]+)?", version):
        raise ValueError("无效的 Codex 插件版本")
    return home / "plugins/cache/atomic-structure-tools/structure-viewer" / version


def launch_spec(plugin: Path) -> dict:
    return json.loads((plugin / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["structure-viewer"]


def current_link(home: Path, target: Path, version: str) -> bool:
    """Check both the marketplace and the cached launcher used by new sessions."""
    try:
        source = home / "structure-viewer-source/plugin"
        cache = cache_directory(home, version)
        for plugin in (source, cache):
            manifest = json.loads((plugin / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
            if (manifest["name"] != "structure-viewer" or manifest["version"] != version
                    or manifest.get("mcpServers") != "./.mcp.json"):
                return False
        spec = launch_spec(source)
        return (spec == launch_spec(cache) and spec.get("command") == sys.executable
                and spec.get("cwd", ".") == "." and isinstance(spec.get("env", {}), dict)
                and spec.get("args") == ["-B", str(target / "plugin/server.py")])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def plugin_needs_link(source: Path) -> bool:
    """Flag an older managed snapshot without changing the user's Codex settings."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    package = home / "structure-viewer-source"
    if not (package / ".structure-viewer-managed").is_file():
        return False
    try:
        config = json.loads((package / "plugin/.mcp.json").read_text(encoding="utf-8"))
        server = config["mcpServers"]["structure-viewer"]
        return server["args"][-1] != str((source / "plugin/server.py").absolute())
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return False


def runtime_files(source: Path) -> list[Path]:
    """List the shared viewer and its worker in a stable cross-platform order."""
    files = [source / name for name in ("LICENSE", "install.py", ".agents/plugins/marketplace.json",
                                       "native/desktop_worker.py", "native/remote_bootstrap.py", "examples/water.xyz")]
    for directory, folders, filenames in os.walk(source / "plugin"):
        folders[:] = sorted(name for name in folders if name not in {"archive", "__pycache__"})
        for name in sorted(filenames):
            path = Path(directory) / name
            if not path.is_symlink() and path.suffix != ".pyc" and path.name != ".DS_Store":
                files.append(path)
    return files


def runtime_digest(source: Path) -> str:
    """Detect changes to scripts and widget assets even within one version."""
    digest = hashlib.sha256()
    for path in runtime_files(source):
        digest.update(path.relative_to(source).as_posix().encode("utf-8"))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def check(inspect_codex: bool = True) -> dict:
    target = Path(backend_directory).expanduser()
    version = ""
    manifest = target / "plugin/.codex-plugin/plugin.json"
    if (target / ".atom-lens-managed").is_file() and manifest.is_file():
        try:
            version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # An interrupted install can leave the managed manifest incomplete.
    fingerprint = ""
    if version and inspect_codex:
        try:
            fingerprint = runtime_digest(target)
        except OSError:
            pass  # Incomplete installation. The desktop will offer a backend update.
    codex = find_codex() if inspect_codex else ""
    registration = codex_registration(codex) if inspect_codex else None
    installed = None if registration is None else bool(registration)
    plugin_version = (registration or {}).get("version") or ""
    home = codex_home()
    managed = bool(registration and managed_registration(home, registration))
    synced = bool(managed and version and version == plugin_version and current_link(home, target, version))
    return {"python": sys.executable, "pythonVersion": platform.python_version(),
            "system": platform.system(), "architecture": platform.machine(),
            "codex": codex, "codexInstalled": installed, "codexVersion": plugin_version,
            "codexEnabled": (registration or {}).get("enabled"), "codexManaged": managed,
            "codexNeedsLink": managed and not synced, "codexSynced": synced,
            "backend": str(target), "version": version, "runtimeHash": fingerprint}


def unpack(request: dict, destination: Path) -> None:
    payload = base64.b64decode(request["bundle"], validate=True)
    if len(payload) > 32 * 1048576 or hashlib.sha256(payload).hexdigest() != request["sha256"]:
        raise ValueError("安装包校验失败")
    with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
        total = 0
        for entry in bundle.infolist():
            path = Path(entry.filename)
            total += entry.file_size
            if path.is_absolute() or ".." in path.parts or "archive" in path.parts or total > 128 * 1048576:
                raise ValueError("无效的安装包路径或大小")
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("安装包不能包含符号链接")
        bundle.extractall(destination)


def replace_directory(staged: Path, destination: Path, backup: Path, rollback: ExitStack) -> None:
    """Keep the previous installation until the registry and MCP checks have passed."""
    if destination.is_symlink():
        raise ValueError(f"安装目录不能是符号链接：{destination}")
    if destination.exists():
        destination.rename(backup)
        rollback.callback(backup.rename, destination)
    staged.rename(destination)
    rollback.callback(destination.rename, staged)


def refresh_registration(installer: ModuleType, codex: Path, home: Path, target: Path,
                         version: str, staging: ExitStack, rollback: ExitStack) -> None:
    """Use the real CLI in isolation. Live plugin add can evict an active older cache."""
    temporary = Path(staging.enter_context(tempfile.TemporaryDirectory(prefix=".atom-lens-sync-", dir=home)))
    package = installer.install(target, codex, temporary, Path(sys.executable), shared_runtime=True)
    if not current_link(temporary, target, version):
        raise RuntimeError("Codex 未生成有效的新插件缓存")
    cache = cache_directory(home, version)
    if any(p.is_symlink() for p in (cache, *cache.parents) if p.is_relative_to(home) and p != home):
        raise RuntimeError("Codex 插件缓存指向其他位置，未修改")
    cache.parent.mkdir(parents=True, exist_ok=True)
    replace_directory(package, home / "structure-viewer-source", temporary / "old-source", rollback)
    generated = cache_directory(temporary, version)
    if not cache.exists():
        replace_directory(generated, cache, temporary / "old-cache", rollback)
        return
    # Same-version repair: keep the directory inode and any files being used
    # by sessions that still run a copied server.py from this cache.
    for name in (".codex-plugin/plugin.json", ".mcp.json"):
        path = cache / name
        if path.is_symlink() or path.parent.is_symlink():
            raise RuntimeError("Codex 插件缓存指向其他位置，未修改")
        path.parent.mkdir(exist_ok=True)
        if path.exists():
            backup = temporary / ("saved-" + path.name)
            shutil.copy2(path, backup)
            rollback.callback(backup.replace, path)
        else:
            rollback.callback(path.unlink, missing_ok=True)
        (generated / name).replace(path)


def verify_launcher(home: Path, version: str) -> None:
    """Check a fresh process first, before asking any live instance to switch."""
    cache = cache_directory(home, version)
    spec = launch_spec(cache)
    request = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    try:
        process = subprocess.run([spec["command"], *spec["args"]], cwd=cache, input=json.dumps(request) + "\n",
                                 env={**os.environ, **spec.get("env", {})}, capture_output=True,
                                 text=True, encoding="utf-8", timeout=30, check=True)
        identity = json.loads(process.stdout)["result"]["serverInfo"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise RuntimeError("Codex 插件启动验证失败，请检查服务器上的 Python 环境") from error
    if identity.get("name") != "structure-viewer" or identity.get("version") != version:
        raise RuntimeError("Codex 插件实际启动版本与后端不一致")


def reload_live(target: Path, expected: str) -> dict:
    """Signal only the verified Atom Lens runtime, after registration has committed."""
    try:
        spec = importlib.util.spec_from_file_location("atom_lens_live", target / "plugin/live_runtime.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.request_reload(target, expected)
    except (OSError, ImportError, ValueError, subprocess.SubprocessError):
        return {"needsReconnect": True, "unverified": True, "reloaded": 0, "legacy": 0, "pending": 0}


def sync_local(target: Path) -> dict:
    """Repair a managed local launcher without replacing Codex settings or unrelated plugins."""
    codex = find_codex()
    home = codex_home()
    registration = codex_registration(codex)
    if registration is None:
        if (home / "structure-viewer-source/.structure-viewer-managed").is_file():
            raise RuntimeError("无法核实 Codex 插件状态，未更新。请检查本机的 Codex CLI")
        return {"skipped": True}
    if not registration or not managed_registration(home, registration):
        return {"skipped": True, "external": bool(registration)}
    version = json.loads((target / "plugin/.codex-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    expected = runtime_digest(target)
    with ExitStack() as staging, ExitStack() as rollback:
        spec = importlib.util.spec_from_file_location("atomlens_installer", target / "install.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        refresh_registration(installer, Path(codex), home, target, version, staging, rollback)
        final = codex_registration(codex)
        if (not final or not managed_registration(home, final) or final.get("version") != version or
                final.get("enabled") != registration.get("enabled") or not current_link(home, target, version)):
            raise RuntimeError("Codex 插件更新未通过注册和缓存校验")
        verify_launcher(home, version)
        rollback.pop_all()
    return {"version": version, "runtimeHash": expected, "codexVerified": True, "codexSynced": True,
            "codexEnabled": final.get("enabled"), "codexLive": reload_live(target, expected)}


def release_key(release: dict) -> tuple[int, ...]:
    """Only numeric public releases participate in cross-Mac downgrade protection."""
    if (not isinstance(release, dict) or type(release.get("build")) is not int
            or not re.fullmatch(r"\d{1,9}\.\d{1,9}\.\d{1,9}", str(release.get("version")))):
        return ()
    return (*map(int, release["version"].split(".")), release["build"])


def newer_backend(target: Path, request: dict, installed: str, incoming: str) -> bool:
    old = release_key({"version": installed, "build": 0})
    new = release_key({"version": incoming, "build": 0})
    if old and new and old > new:
        return True
    try:
        release = json.loads((target / ".atom-lens-managed").read_text())
    except (OSError, ValueError):
        return False
    key = release_key(request.get("release"))
    return bool(key and release_key(release) > key)


def install(request: dict) -> dict:
    target = Path(backend_directory).expanduser()
    if request.get("managedOnly") and not (target / ".atom-lens-managed").is_file():
        return {"skipped": True, "version": "", "runtimeHash": ""}
    target.parent.mkdir(parents=True, exist_ok=True)
    with (target.parent / ".atom-lens-install.lock").open("a") as lock:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        return install_locked(request, target)


def install_locked(request: dict, target: Path) -> dict:
    if request.get("managedOnly") and not (target / ".atom-lens-managed").is_file():
        return {"skipped": True, "version": "", "runtimeHash": ""}
    if target.is_symlink() or (target.exists() and not (target / ".atom-lens-managed").is_file()):
        raise ValueError(f"目录已有非本应用管理的内容，未修改：{target}")
    with ExitStack() as staging, ExitStack() as rollback:
        temporary = Path(staging.enter_context(tempfile.TemporaryDirectory(prefix=".install-", dir=target.parent)))
        staged = temporary / "package"
        staged.mkdir()
        unpack(request, staged)
        spec = importlib.util.spec_from_file_location("atomlens_installer", staged / "install.py")
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        installer.check_server(staged, Path(sys.executable))
        expected = runtime_digest(staged)
        version = json.loads((staged / "plugin/.codex-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
        home = codex_home()
        before = check()
        managed = before["codexManaged"]
        if request.get("managedOnly") and newer_backend(target, request, before["version"], version):
            return {**before, "skipped": True, "newer": True}
        # The saved checkbox is first-install consent. A previous managed
        # registration must follow updates even when that box was never checked.
        requested = request.get("codex") is True
        has_package = (home / "structure-viewer-source/.structure-viewer-managed").is_file()
        if before["codexInstalled"] is None and (requested or has_package):
            raise RuntimeError("无法核实 Codex 插件状态，未更新。请检查服务器上的 Codex CLI")
        if requested and before["codexInstalled"] and not managed:
            raise RuntimeError("检测到其他来源的 Codex 插件，未覆盖")
        sync = managed or requested
        if before["runtimeHash"] != expected:
            release = request.get("release")
            (staged / ".atom-lens-managed").write_text(json.dumps(release) if release_key(release) else "1\n")
            replace_directory(staged, target, temporary / "previous", rollback)
        if managed and (before["codexNeedsLink"] or before["codexVersion"] != version or request.get("refresh")):
            refresh_registration(installer, Path(before["codex"]), home, target, version, staging, rollback)
        elif requested and not managed:
            installer.install(target, Path(before["codex"]), home, Path(sys.executable), shared_runtime=True)
        result = check()
        if result["runtimeHash"] != expected or result["version"] != version:
            raise RuntimeError("服务器后端更新校验失败")
        if sync:
            if not result["codexSynced"] or (managed and result["codexEnabled"] != before["codexEnabled"]):
                raise RuntimeError("Codex 插件更新未通过注册和缓存校验")
            verify_launcher(home, version)
            result["codexVerified"] = True
        rollback.pop_all()
    result["backendChanged"] = before["runtimeHash"] != expected
    if sync and request.get("refresh") is True:
        result["codexLive"] = reload_live(target, expected)
    return result


def main() -> None:
    if sys.version_info < (3, 9):
        raise RuntimeError("服务器需要 Python 3.9+；可在连接设置中指定已有 Python 的绝对路径")
    request = json.load(sys.stdin)
    if request.get("action") == "check":
        result = check(inspect_codex=request.get("inspectCodex", True))
    elif request.get("action") == "install":
        result = install(request)
    else:
        raise ValueError("未知安装操作")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"ATOM_LENS_ERROR: {error}", file=sys.stderr)
        sys.exit(1)
