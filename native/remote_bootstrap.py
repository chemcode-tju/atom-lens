"""Read one installation request from stdin; use only the user's managed backend."""
from __future__ import annotations

# Configuration
codex_directory = "~/.local/share/atom-lens/backend"  # Existing Codex launchers point here.
backend_directory = codex_directory
viewer_directory = "~/.local/share/atom-lens/viewer"
antigravity_directory = "~/.gemini/config/plugins/atom-lens"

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


def codex_candidates() -> list[Path]:
    """Include Codex Desktop's private CLI and non-login Node installations."""
    override = os.environ.get("ATOM_LENS_CODEX_CLI")
    if override:
        return [Path(shutil.which(override) or override).expanduser()]
    home = codex_home()
    paths: list[Path] = []
    if found := shutil.which("codex"):
        paths.append(Path(found))
    for directory in dict.fromkeys([home, Path.home() / ".codex"]):
        paths.append(directory / "bin/codex")
        paths.extend(sorted(directory.glob("bin/*/codex"), reverse=True)[:8])
    for relative in (".local/bin/codex", ".npm-global/bin/codex", ".volta/bin/codex", "bin/codex",
                     "software/codex", ".local/share/pnpm/codex", ".bun/bin/codex"):
        paths.append(Path.home() / relative)
    paths.extend(sorted(Path.home().glob(".nvm/versions/node/*/bin/codex"), reverse=True)[:8])
    if platform.system() == "Darwin":
        for directory in (Path("/Applications"), Path.home() / "Applications"):
            for name in ("Codex.app", "ChatGPT.app"):
                resources = directory / name / "Contents/Resources"
                paths.extend([resources / "codex-cli/bin/codex", resources / "codex"])
    return list(dict.fromkeys(paths))


def find_codex(report: dict | None = None) -> str:
    """Separate finding a CLI from confirming it can manage this plugin."""
    for path in codex_candidates():
        if not path.is_absolute() or not path.is_file():
            continue
        search_path = str(path.parent) + os.pathsep + os.environ.get("PATH", "")
        environment = {**os.environ, "PATH": search_path}
        if report is not None and not report.get("codexCliPath"):
            report.update(codexCliPath=str(path), codexCliStatus="unavailable")
        try:
            supported = subprocess.run([str(path), "plugin", "add", "--help"], stdin=subprocess.DEVNULL,
                                       capture_output=True, timeout=5, env=environment).returncode == 0
            if report is not None and (supported or not report.get("codexCliVersion")):
                try:
                    version = subprocess.run([str(path), "--version"], stdin=subprocess.DEVNULL,
                                             capture_output=True, timeout=4, env=environment, check=True)
                    label = version.stdout.decode("utf-8", errors="replace").strip().splitlines()[-1][:100]
                    report.update(codexCliPath=str(path), codexCliVersion=label, codexCliStatus="unsupported")
                except (OSError, IndexError, subprocess.SubprocessError):
                    pass
            if supported:
                if report is not None:
                    report.update(codexCliPath=str(path), codexCliStatus="ready")
                if __name__ == "__main__":
                    os.environ["PATH"] = search_path
                return str(path)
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


def standalone_digest(package: Path) -> str:
    """Compare the shared files copied by prepare_runtime, even in same-version previews."""
    plugin = package / "plugin"
    if plugin.is_symlink() or not (plugin / "server.py").is_file():
        return ""
    digest = hashlib.sha256()
    try:
        manifest = package / "plugin.json"
        if not manifest.exists() and not manifest.is_symlink():
            manifest = plugin / ".codex-plugin/plugin.json"
        if manifest.is_symlink():
            return ""
        version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
        if not isinstance(version, str) or not version:
            return ""
        digest.update(version.encode("utf-8"))
        for path in runtime_files(package):
            if not path.is_relative_to(plugin):
                continue
            relative = path.relative_to(plugin)
            if {".codex-plugin", ".mcp.json", "antigravity"}.intersection(relative.parts):
                continue
            digest.update(relative.as_posix().encode("utf-8"))
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    except (OSError, KeyError, ValueError, TypeError):
        return ""
    return digest.hexdigest()


def check(inspect_codex: bool = True, *, hash_runtime: bool = False, local: Path | None = None) -> dict:
    target = local or Path(backend_directory).expanduser()
    version = ""
    manifest = target / "plugin/.codex-plugin/plugin.json"
    if (local or (target / ".atom-lens-managed").is_file()) and manifest.is_file():
        try:
            version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # An interrupted install can leave the managed manifest incomplete.
    fingerprint = ""
    if version and (inspect_codex or hash_runtime):
        try:
            fingerprint = runtime_digest(target)
        except OSError:
            pass  # Incomplete installation. The desktop will offer a backend update.
    cli = {"codexCliStatus": "not-found" if inspect_codex else "unchecked", "codexCliPath": "", "codexCliVersion": ""}
    codex = find_codex(cli) if inspect_codex else ""
    registration = codex_registration(codex) if inspect_codex else None
    installed = None if registration is None else bool(registration)
    plugin_version = (registration or {}).get("version") or ""
    home = codex_home()
    managed = bool(registration and managed_registration(home, registration))
    synced = bool(managed and version and version == plugin_version and current_link(home, target, version))
    return {**cli, "python": sys.executable, "pythonVersion": platform.python_version(),
            "codexHome": str(home) if inspect_codex else "",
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


def load_installer(source: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("atomlens_installer", source / "install.py")
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    return installer


def agy_executable(override: str) -> str:
    """The desktop app can load a directory plugin even without the optional agy CLI."""
    name = "agy.exe" if os.name == "nt" else "agy"
    found = shutil.which(override or name)
    if found and Path(found).is_absolute():
        return found
    candidates = [Path(override).expanduser()] if override else [
        Path.home() / folder / name for folder in (".local/bin", "bin", ".antigravity/bin")]
    return next((str(path) for path in candidates if path.is_absolute() and path.is_file()), "")


def run_agy(executable: str, *arguments: str) -> str:
    process = subprocess.run([executable, *arguments], stdin=subprocess.DEVNULL, capture_output=True,
                             encoding="utf-8", errors="replace", timeout=12, check=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return process.stdout.strip()


def antigravity_status(target: Path, cli: str) -> dict:
    marker = target / ".atom-lens-antigravity"
    managed = not (target.is_symlink() or marker.is_symlink()) and marker.is_file()
    version = ""
    if managed:
        try:
            version = json.loads((target / "plugin.json").read_text(encoding="utf-8"))["version"]
        except (OSError, KeyError, TypeError, ValueError):
            pass
    state = {"python": sys.executable, "pythonVersion": platform.python_version(),
             "agyPath": cli, "agyVersion": "", "agyStatus": "not-found",
             "pluginPath": str(target), "pluginVersion": version, "pluginManaged": managed,
             "pluginInstalled": bool(version), "pluginEnabled": None, "registered": None}
    if cli:
        state["agyStatus"] = "unavailable"
        try:
            state["agyVersion"] = run_agy(cli, "--version").splitlines()[0][:80]
            listing = json.loads(run_agy(cli, "plugin", "list", "--json"))
            entry = next((item for item in listing if item.get("name") == "atom-lens"), {})
            if entry:
                if Path(entry.get("path", "")).resolve() != target.resolve():
                    state["external"] = True
                state["pluginEnabled"] = entry.get("enabled")
                state["pluginInstalled"] = True
                state["pluginVersion"] = entry.get("version", "")
            state["registered"] = bool(entry and not state.get("external") and "viewer" in entry.get("mcpServers", []))
            state["agyStatus"] = "ready"
        except (IndexError, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
            pass
    return state


def antigravity(request: dict, local: Path | None) -> dict:
    """Install one self-contained directory. Do not change other plugins or global MCP settings."""
    target = Path(antigravity_directory).expanduser()
    cli = agy_executable(request.get("agyPath", ""))
    if request["action"] == "check":
        state = antigravity_status(target, cli)
        if state["pluginManaged"] and not state.get("external"):
            state["standaloneHash"] = standalone_digest(target)
            try:
                config = json.loads((target / "mcp_config.json").read_text(encoding="utf-8"))
                viewer = config["mcpServers"]["viewer"]
                state["launchNeedsUpdate"] = (
                    viewer.get("command") != sys.executable or
                    viewer.get("args") != ["-X", "utf8", "-B", "${PLUGIN_ROOT}/plugin/server.py"] or
                    viewer.get("env", {}).get("ATOM_LENS_CLIENT") != "antigravity")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                state["launchNeedsUpdate"] = True
        return state
    if request.get("agyPath") and not cli:
        raise ValueError("找不到指定的 agy，请检查路径或留空")
    if target.parent.is_symlink():
        raise ValueError(f"插件目录不能是符号链接：{target.parent}")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Keep staging out of the plugin discovery directory. A disabled plugin stays disabled.
    with (target.parent.parent / ".atom-lens-plugin.lock").open("a") as lock, \
            tempfile.TemporaryDirectory(dir=target.parent.parent, prefix=".atom-lens-") as directory, \
            ExitStack() as rollback:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        before = antigravity_status(target, cli)
        if before.get("external") or target.is_symlink() or (target.exists() and not before["pluginManaged"]):
            raise ValueError(f"检测到其他来源的 Antigravity 插件，未覆盖：{target}")
        if cli and before["agyStatus"] != "ready":
            raise RuntimeError("无法核实 Antigravity 插件列表，请检查 agy 路径和版本")
        temporary = Path(directory)
        source = local or temporary / "runtime"
        if local is None:
            unpack(request, source)
        installer = load_installer(source)
        staged = temporary / "atom-lens"
        installer.prepare_antigravity(source, staged, Path(sys.executable))
        version = json.loads((staged / "plugin.json").read_text(encoding="utf-8"))["version"]
        if newer_backend(target, {}, before["pluginVersion"], version):
            raise ValueError("已安装更新版本的 Antigravity 插件，未降级")
        if cli:
            try:
                run_agy(cli, "plugin", "validate", str(staged), "--strict")
            except (OSError, subprocess.SubprocessError) as error:
                raise RuntimeError("Antigravity 插件校验失败，请检查 agy 版本") from error
        replace_directory(staged, target, temporary / "previous", rollback)
        installer.check_server(target, Path(sys.executable))
        final = antigravity_status(target, cli)
        if (final["pluginVersion"] != version or not final["pluginManaged"]
                or (cli and not final["registered"])
                or (before["pluginEnabled"] is False and final["pluginEnabled"] is not False)):
            raise RuntimeError("Antigravity 未识别新插件，已撤销本次安装")
        rollback.pop_all()
        return {**final, "pluginVerified": True}


# DeepSeek Harness keeps independent Cordis patch lists for the desktop, CLI and ACP.
harness_profiles = ("desktop", "web", "headless", "tui", "acp")
harness_start = "# Atom Lens MCP begin "
harness_end = "# Atom Lens MCP end"


def harness_profile(value: str) -> str:
    """Accept one named profile, never a directory path or a hidden entry."""
    if value and (not isinstance(value, str) or value.casefold() == "archive"
                  or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", value)):
        raise ValueError("请选择 DeepSeek Harness 的运行配置")
    return value


def harness_patches(home: Path) -> dict[str, Path]:
    """List existing Harness configurations, including custom CLI and ACP profiles."""
    parent = home / "profiles"
    if parent.is_symlink():
        raise ValueError("DeepSeek 配置为符号链接或过大，未修改")
    if not parent.is_dir():
        return {}
    patches: dict[str, Path] = {}
    for folder in parent.iterdir():
        try:
            name = harness_profile(folder.name)
        except ValueError:
            continue
        patch = folder / "cordis.patch.yml"
        if not folder.is_symlink() and not patch.is_symlink() and patch.is_file():
            patches[name] = patch
    order = [*harness_profiles, *sorted(patches.keys() - set(harness_profiles))]
    return {name: patches[name] for name in order if name in patches}


def harness_paths(override: str) -> tuple[str, str]:
    """Find the client and a real Node executable, including the desktop distribution."""
    name = "dsh.cmd" if os.name == "nt" else "dsh"
    node_name = "node.exe" if os.name == "nt" else "node"
    home = Path.home()
    folders = [home / suffix for suffix in (".local/bin", "bin", ".npm-global/bin")]
    folders.extend(sorted((home / ".nvm/versions/node").glob("*/bin"), reverse=True))
    if os.name == "nt":
        roots = [Path(os.environ.get("LOCALAPPDATA", home)) / "Programs", Path(os.environ.get("ProgramFiles", "C:/Program Files"))]
        runtimes = [root / folder / "resources/runtime" for root in roots for folder in ("DeepSeek Harness", "dsh-desktop")]
    else:
        runtimes = [root / "DeepSeek Harness.app/Contents/Resources/runtime" for root in (Path("/Applications"), home / "Applications")]
    candidates = [Path(override).expanduser()] if override else [
        *(base / "cli/bin" / name for base in runtimes), *(folder / name for folder in folders)]
    if executable := shutil.which(override or "dsh"):
        candidates.insert(0, Path(executable))
    cli = next((path for path in candidates if path.is_absolute() and path.is_file() and os.access(path, os.X_OK)), None)
    if cli and len(cli.parents) >= 3:
        runtimes.insert(0, cli.parents[2])
        folders.insert(0, cli.parent)
    nodes = [base / "primary-runtime/dependencies/node" / folder / node_name
             for base in runtimes for folder in ("bin", "")]
    if detected := shutil.which(node_name):
        nodes.append(Path(detected))
    nodes.extend(folder / node_name for folder in [*folders, Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    node = next((str(path) for path in nodes if path.is_absolute() and path.is_file() and os.access(path, os.X_OK)), "")
    return str(cli or ""), node


def harness_entry(body: str) -> str:
    """Checksum the exact managed YAML, including any top-level indentation."""
    return harness_start + hashlib.sha256(body.encode()).hexdigest() + "\n" + body + harness_end + "\n"


def harness_block(target: Path, node: str) -> tuple[str, dict]:
    env = {"ATOM_LENS_CLIENT": "deepseek"}
    if node:
        env["STRUCTURE_VIEWER_NODE"] = node
    config = {"serverName": "atom_lens", "transport": "stdio", "command": sys.executable,
              "args": ["-X", "utf8", "-B", str(target / "plugin/server.py")], "env": env}
    entry = {"id": "mcp-atom-lens", "name": "@deepseek-ai/dsh-mcp-client", "config": config}
    body = "- insert:\n    - " + json.dumps(entry, ensure_ascii=False) + "\n"
    return harness_entry(body), env


def harness_merge(raw: bytes, block: str) -> tuple[bytes, bool]:
    """Edit only our checksum-protected list entry. Never evaluate user YAML or !!js."""
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    text = raw[len(bom):].decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    match = None
    other = text
    if "# Atom Lens MCP" in text:
        pattern = re.escape(harness_start) + r"([a-f0-9]{64})\r?\n(.*?)^" + re.escape(harness_end) + r"(?:\r?\n|\Z)"
        match = re.search("^" + pattern, text, re.S | re.M)
        if (not match or text.count("# Atom Lens MCP") != 2 or
                hashlib.sha256(match[2].replace("\r\n", "\n").encode()).hexdigest() != match[1]):
            raise ValueError("DeepSeek 中的 Atom Lens 配置已被编辑，未覆盖")
        other = text[:match.start()] + text[match.end():]
    if re.search(r"(?im)^[^#\n]*(?<![\w-])(?:mcp-atom-lens|atom_lens|atom-lens)(?![\w-])", other):
        raise ValueError("检测到已有的 DeepSeek Atom Lens 配置，未重复添加")
    active = [line for line in other.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not match and len(active) == 1 and re.fullmatch(r" *\[[ \t]*][ \t]*(?:#.*)?", active[0]):
        # Match the list itself, never an example such as "# default: []".
        text = re.sub(r"(?m)^ *\[[ \t]*\][ \t]*(?=#|\r?$)", "", text, count=1)
    elif active:
        indent = active[0][:len(active[0]) - len(active[0].lstrip(" "))]
        if any(not line.startswith((indent + " ", indent + "- ")) and line != indent + "-" for line in active):
            raise ValueError("DeepSeek 配置格式不支持安全合并，未修改原文件")
        if indent:
            body = block.partition("\n")[2].removesuffix(harness_end + "\n")
            block = harness_entry("".join(indent + line for line in body.splitlines(keepends=True)))
    insertion = block.replace("\n", newline)
    if match:
        updated = text[:match.start()] + insertion + text[match.end():]
    else:
        updated = text + (newline if text and not text.endswith("\n") else "") + insertion
    return bom + updated.encode(), match is not None


def save_harness_patch(patch: Path, original: bytes, updated: bytes) -> None:
    """Fail closed if Harness saved settings during the self-test."""
    output = tempfile.NamedTemporaryFile(dir=patch.parent, delete=False)
    temporary = Path(output.name)
    try:
        with output:
            output.write(updated)
            output.flush()
            os.fsync(output.fileno())
        if patch.is_symlink() or patch.parent.is_symlink() or patch.read_bytes() != original:
            raise ValueError("DeepSeek 配置刚刚发生变化，请重新检查")
        temporary.replace(patch)
    finally:
        temporary.unlink(missing_ok=True)


def harness_target(home: Path, name: str) -> Path:
    """The same profile name may be used by several independent Harness homes."""
    parent = Path.home() / ".local/share/atom-lens/deepseek"
    folder = home.resolve()
    if folder == (Path.home() / ".dsh").resolve():
        return parent / name
    suffix = hashlib.sha256(os.fsencode(os.path.normcase(str(folder)))).hexdigest()[:16]
    return parent / f"{name}.{suffix}"


def harness_version(target: Path) -> str:
    """Recheck ownership and version immediately before committing an update."""
    marker = target / ".atom-lens-deepseek"
    manifest = target / "plugin.json"
    if (target.is_symlink() or target.parent.is_symlink() or marker.is_symlink() or manifest.is_symlink()
            or (target.exists() and not marker.is_file())):
        raise ValueError("DeepSeek 插件目录不属于 Atom Lens，未覆盖")
    if marker.is_file():
        try:
            version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
            return version if isinstance(version, str) else ""
        except (OSError, KeyError, TypeError, ValueError):
            pass
    return ""


def deepseek(request: dict, local: Path | None) -> dict:
    """Select an initialized profile. A check never starts a model or creates a profile."""
    home = Path(request.get("dshHome") or os.environ.get("DSH_HOME") or "~/.dsh").expanduser()
    if not home.is_absolute() or "archive" in home.parts:
        raise ValueError("请填写 DeepSeek Harness 的配置目录")
    cli, node = harness_paths(request.get("dshPath", ""))
    paths = harness_patches(home)
    profiles = list(paths)
    name = harness_profile(request.get("dshProfile", ""))
    if not name:
        name = ("desktop" if local and "desktop" in profiles else
                profiles[0] if len(profiles) == 1 else "")
    state = {"python": sys.executable, "pythonVersion": platform.python_version(), "dshPath": cli,
             "dshProfile": name, "dshProfiles": profiles, "dshHome": str(home), "nodePath": node,
             "pluginVersion": "", "pluginManaged": False, "pluginInstalled": False, "registered": False}
    error = ""
    if request.get("dshPath") and not cli:
        error = "找不到指定的 dsh，请检查路径或留空"
    elif not name and len(profiles) > 1:
        # An ambiguous install must offer the choices without saving or probing twice.
        return {**state, "dshStatus": "incomplete", "chooseProfile": True,
                "hint": "发现多个 DeepSeek 配置，请选择智能体实际使用的一项"}
    elif name not in profiles:
        error = "尚未找到该配置。请先启动一次对应的 DeepSeek Harness，或指定 DSH_HOME"
    elif not node:
        error = "未检测到 Node.js，请指定 DeepSeek Harness 的 dsh 路径"
    if error:
        if request["action"] == "install":
            raise ValueError(error)
        return {**state, "dshStatus": "incomplete", "hint": error}
    patch = paths[name]
    if patch.is_symlink() or patch.parent.is_symlink() or patch.stat().st_size > 4 * 1048576:
        raise ValueError("DeepSeek 配置为符号链接或过大，未修改")
    target = harness_target(home, name)
    state["pluginVersion"] = harness_version(target)
    block, env = harness_block(target, node)
    raw = patch.read_bytes()
    updated, existing = harness_merge(raw, block)
    state.update(dshStatus="ready", pluginManaged=existing, pluginPath=str(patch),
                 pluginInstalled=bool(existing and state["pluginVersion"] and (target / "plugin/server.py").is_file()),
                 registered=existing and raw == updated)
    if request["action"] == "check":
        if existing:
            state["standaloneHash"] = standalone_digest(target)
        return state
    target.parent.mkdir(parents=True, exist_ok=True)
    with (target.parent / ".install.lock").open("a") as lock, \
            tempfile.TemporaryDirectory(dir=target.parent, prefix=".install-") as directory, ExitStack() as rollback:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        temporary = Path(directory)
        source = local or temporary / "runtime"
        if local is None:
            unpack(request, source)
        installer = load_installer(source)
        staged = temporary / "atom-lens"
        installer.prepare_runtime(source, staged, {"name": "atom-lens"})
        (staged / ".atom-lens-deepseek").write_text("1\n", encoding="utf-8")
        version = json.loads((staged / "plugin.json").read_text(encoding="utf-8"))["version"]
        # Existing sessions must never see code which failed its self-test.
        installer.check_server(staged, Path(sys.executable), sample=source / "examples/water.xyz", env=env)
        if newer_backend(target, {}, harness_version(target), version):
            raise ValueError("已安装更新版本的 DeepSeek 插件，未降级")
        if harness_patches(home).get(name) != patch or patch.read_bytes() != raw:
            raise ValueError("DeepSeek 配置刚刚发生变化，请重新检查")
        replace_directory(staged, target, temporary / "previous", rollback)
        if raw != updated:
            save_harness_patch(patch, raw, updated)
            rollback.callback(save_harness_patch, patch, updated, raw)
        if patch.is_symlink() or patch.read_bytes() != updated:
            raise ValueError("DeepSeek 配置未能保存，请重新检查")
        rollback.pop_all()
        return {**state, "pluginInstalled": True, "pluginVersion": version,
                "registered": True, "pluginVerified": True, "pluginManaged": True}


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
    home = codex_home()
    if not (home / "structure-viewer-source/.structure-viewer-managed").is_file():
        return {"skipped": True}
    codex = find_codex()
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
        installer = load_installer(target)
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


def legacy_worker() -> Path | None:
    """Existing desktop profiles may reconnect through the old worker without writing to it."""
    shared = Path(codex_directory).expanduser()
    marker, worker = shared / ".atom-lens-managed", shared / "native/desktop_worker.py"
    if not any(path.is_symlink() for path in (shared, marker, worker.parent, worker)) and marker.is_file() and worker.is_file():
        return shared
    return None


def install(request: dict) -> dict:
    target = Path(backend_directory).expanduser()
    if (request.get("managedOnly") and request.get("viewerOnly") and not target.exists()
            and legacy_worker() is not None):
        # An app update may migrate a recorded installation. Never rewrite its Codex runtime.
        request = {**request, "managedOnly": False}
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
        installer = load_installer(staged)
        installer.check_server(staged, Path(sys.executable))
        expected = runtime_digest(staged)
        version = json.loads((staged / "plugin/.codex-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
        home = codex_home()
        viewer_only = request.get("viewerOnly") is True
        before = check(False, hash_runtime=True) if viewer_only else check()
        managed = before["codexManaged"]
        if (viewer_only or request.get("managedOnly")) and newer_backend(target, request, before["version"], version):
            return {**before, "skipped": True, "newer": True}
        # A background sync can refresh an existing managed registration but never create one.
        requested = not viewer_only and request.get("codex") is True
        has_package = not viewer_only and (home / "structure-viewer-source/.structure-viewer-managed").is_file()
        if before["codexInstalled"] is None and (requested or has_package):
            raise RuntimeError("无法核实 Codex 插件状态，请检查高级设置中的 Codex CLI 和 CODEX_HOME。查看结构只需点击连接。")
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
        result = check(False, hash_runtime=True) if viewer_only else check()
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


def start_viewer(first: dict) -> None:
    """Negotiate an optional install and hand the same SSH stream to the worker."""
    import runpy

    request = first
    try:
        options = request["params"]
        restore = options.get("restore") is True
        target = Path(backend_directory).expanduser()
        if target.is_symlink():
            raise ValueError("服务器后端路径是符号链接，请检查安装目录")
        state = check(False, hash_runtime=not restore)
        if restore and not state["version"]:
            legacy = legacy_worker()
            if not legacy or target.exists():
                raise ValueError("服务器后端尚未就绪，请重新点击连接")
            target = legacy
            state = check(False, local=legacy)
            if not state["version"]:
                raise ValueError("服务器后端尚未就绪，请重新点击连接")
        needs_bundle = (not restore and state["runtimeHash"] != options["runtimeHash"]
                        and not newer_backend(target, options, state["version"], options["version"]))
        if needs_bundle:
            print(json.dumps({"id": request["id"], "result": {"upload": True}}), flush=True)
            request = json.loads(sys.stdin.readline())
            if request.get("method") != "atomlens/install-viewer":
                raise ValueError("未收到服务器后端安装包")
            state = install({**request["params"], "viewerOnly": True})
        if not state["version"]:
            raise RuntimeError("服务器后端安装未完成")
    except Exception as error:
        print(json.dumps({"id": request["id"], "error": {"message": str(error)}}), flush=True)
        return
    print(json.dumps({"id": request["id"], "result": {"version": state["version"]}}), flush=True)
    runpy.run_path(str(target / "native/desktop_worker.py"), run_name="__main__")


def main() -> None:
    if sys.version_info < (3, 9):
        raise RuntimeError("服务器需要 Python 3.9+；可在连接设置中指定已有 Python 的绝对路径")
    request = json.loads(sys.stdin.readline())
    global backend_directory
    if request.get("method") == "atomlens/prepare" or request.get("viewerOnly") is True:
        backend_directory = viewer_directory
    if request.get("method") == "atomlens/prepare":
        print("ATOM_LENS_READY", flush=True)
        start_viewer(request)
        return
    local = Path(__file__).resolve().parents[1] if request.get("local") and "__file__" in globals() else None
    if request.get("action") not in ("check", "install"):
        raise ValueError("未知安装操作")
    if request.get("integration") == "antigravity":
        result = antigravity(request, local)
    elif request.get("integration") == "deepseek":
        result = deepseek(request, local)
    elif request.get("viewerOnly") is True:
        result = install(request) if request["action"] == "install" else check(False, hash_runtime=True)
    else:
        result = codex_request(request, local)
    print(json.dumps(result, ensure_ascii=False))


def codex_request(request: dict, local: Path | None) -> dict:
    if request.get("codexPath"):
        os.environ["ATOM_LENS_CODEX_CLI"] = str(Path(request["codexPath"]).expanduser())
    if request.get("codexHome"):
        os.environ["CODEX_HOME"] = str(Path(request["codexHome"]).expanduser())
    if request["action"] == "check":
        return check(local=local)
    if not local:
        return install(request)
    before = check(local=local)
    if before["codexInstalled"] is None:
        raise RuntimeError("无法核实 Codex 插件状态，请检查 Codex CLI 和 CODEX_HOME")
    if before["codexInstalled"] and not before["codexManaged"]:
        raise RuntimeError("检测到其他来源的 Codex 插件，未覆盖")
    if before["codexManaged"]:
        details = sync_local(local)
    else:
        installer = load_installer(local)
        installer.install(local, Path(before["codex"]), codex_home(), Path(sys.executable), shared_runtime=True)
        verify_launcher(codex_home(), before["version"])
        details = {"codexVerified": True}
    result = check(local=local)
    if not result["codexSynced"] or not details.get("codexVerified"):
        raise RuntimeError("Codex 插件更新未通过注册和缓存校验")
    return {**result, **details}


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"ATOM_LENS_ERROR: {error}", file=sys.stderr)
        sys.exit(1)
