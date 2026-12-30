"""Private loopback host for the Mac window; stdout emits one startup URL."""
from __future__ import annotations

# Configuration
port = 0
max_request_bytes = 48 * 1048576

from pathlib import Path, PurePosixPath
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import base64
import json
import secrets
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from connection import host_aliases
from ssh_profiles import codex_hosts, default_config, local_path
from desktop_backend import DesktopSessions, bootstrap, root
from desktop_profiles import ProfileStore, ViewerPreferences, connection_key, normalize_profile, local_plugins, plugin_fields
from desktop_recents import RecentStructures
from analysis_library import AnalysisLibrary
from desktop_updates import DesktopUpdates
from diagnostics import DiagnosticLog, report_prompt
from agent_setup import choose_plan, local_agent, setup_facts
from update_sync import UpdateSync
from remote_bootstrap import codex_plugin_installed, find_codex, plugin_needs_link
sys.path.insert(0, str(root / "plugin"))
from server import localization_js, plugin_version, widget_html
from path_access import is_structure_name
from desktop_link import SharedTabs, bridge_route, request_limit


def annotate_directory(page: dict) -> None:
    """Give the desktop the same routing hints for SSH workers and read-only SFTP."""
    if page.get("file"):
        page["structure"] = is_structure_name(PurePosixPath(page["file"]).name)
    for entry in page.get("entries", []):
        if not entry.get("directory"):
            entry["structure"] = is_structure_name(entry["name"])


def local_analysis_file(value: str) -> bool:
    """macOS allows selecting a directory and a file from the same native picker."""
    path = Path(value).expanduser()
    return (path.is_absolute() and not is_structure_name(path.name) and "archive" not in path.parts
            and "archive" not in path.resolve().parts and path.is_file())


class DesktopHost(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, profiles_path: Path | None = None) -> None:
        self.secret = secrets.token_urlsafe(32)
        self.sessions = DesktopSessions()
        self.profiles = ProfileStore(profiles_path)
        self.preferences = ViewerPreferences(self.profiles.path.with_name("viewer.json"))
        self.recents = RecentStructures(self.profiles.path.with_name("recent-structures.json"))
        self.scripts = AnalysisLibrary(root / "plugin", self.profiles.path.with_name("analysis-scripts"),
                                       remote_input=self.sessions.analysis_input,
                                       remote_profile=self.sessions.analysis_profile)
        self.updates = DesktopUpdates(root / "desktop-release.json")
        self.diagnostics = DiagnosticLog(self.updates.metadata, plugin_version)
        self.sync = UpdateSync(root, self.profiles, self.sessions)
        self.startup_lock = threading.Lock()
        self.started = False
        self.widget = widget_html().encode()
        self.localizer = localization_js().encode()
        self.theme_script = (root / "plugin/web/theme.js").read_bytes()
        self.theme_style = (root / "plugin/web/theme.css").read_bytes()
        icons = (root / "plugin/web/ui-icons.svg").read_bytes()
        self.shell = ((root / "native/desktop.html").read_bytes()
                      .replace(b"<!--desktop-icons-->", icons)
                      .replace(b"/*desktop-recents*/", (root / "native/recents.js").read_bytes())
                      .replace(b"/*desktop-locations*/", (root / "native/locations.js").read_bytes())
                      .replace(b"/*desktop-tabs*/", (root / "native/tabs.js").read_bytes())
                      .replace(b"/*desktop-tour*/", (root / "native/tour.js").read_bytes())
                      .replace(b"/*desktop-tab-styles*/", (root / "native/tabs.css").read_bytes())
                      .replace(b"<!--scripts-->", (root / "native/analysis_scripts.html").read_bytes())
                      .replace(b"<!--about-->", (root / "native/about.html").read_bytes())
                      .replace(b"__ATOM_LENS_VERSION__", plugin_version.encode()))
        for client in plugin_fields:
            icon = (root / f"native/brands/{client}.svg").read_bytes()
            self.shell = self.shell.replace(f"brand:{client}".encode(), b"data:image/svg+xml;base64," + base64.b64encode(icon))
        super().__init__(("127.0.0.1", port), DesktopHandler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.shared = SharedTabs(self.server_port, profiles_path.parent / "mcp-tabs" if profiles_path else None)

    def startup_state(self) -> dict:
        """List remembered connections once so the window can restore them independently."""
        with self.startup_lock:
            if self.started:
                return {}
            self.started = True
        return {"sync": self.sync.start(automatic=True), "restoreProfiles": [
            {field: profile[field] for field in ("id", "name")} for profile in self.profiles.reconnect_profiles()
        ]}

    def viewer_preferences(self) -> dict:
        """A delayed file-open permission prompt must not block the first window."""
        values: dict = {}

        def load() -> None:
            values.update(self.preferences.read())

        reader = threading.Thread(target=load, daemon=True)
        reader.start()
        reader.join(timeout=0.25)
        return {} if reader.is_alive() else values

    def integration(self, request: dict) -> dict:
        """Install or check exactly one assistant without switching or closing the viewer."""
        name = request.get("integration")
        if name not in plugin_fields or request.get("location") not in ("local", "ssh"):
            raise ValueError("请选择插件和安装位置")
        local = request["location"] == "local"
        if local:
            self.sync.wait_for({"id": "local"})
            profile = None
            options = local_plugins(request.get("options", {}))
        else:
            raw = request["profile"]
            self.sync.wait_for(raw)
            options = normalize_profile(raw)
            profile = {**options, "id": raw.get("id")}
        install = request.get("install") is True
        assistant = request.get("assistant")
        plan = None
        if assistant is not None:
            if not install or request.get("confirmed") is not True:
                raise ValueError("请确认使用本机智能体配置插件")
            controller = local_agent(assistant, self.profiles.read().get("localPlugins", {}))
            check = bootstrap(options, integration=name, local=local, interactive=not local)
            if check.get("chooseProfile"):
                return check
            facts = setup_facts(name, not local, check, plugin_version)
            plan = choose_plan(assistant, controller, facts, request.get("language") == "en")
            if plan["operation"] == "manual":
                return {**check, "plan": plan}
        if plan and plan["operation"] == "keep":
            result = check
        else:
            result = bootstrap(options, install=install, integration=name, local=local, interactive=not local)
        if plan:
            result["plan"] = plan
        if name == "deepseek" and result.get("dshStatus") == "incomplete":
            return result
        if profile and install and not profile["id"] and request.get("remember") is True:
            existing = next((item for item in self.profiles.list()
                             if connection_key(item) == connection_key(profile)), None)
            profile = existing or self.profiles.save(profile)
            result["saved"] = profile
        self.profiles.remember_plugin(profile, name, options)
        if profile and name == "codex":
            self.profiles.record(profile, result.get("codexManaged") if result.get("codexInstalled") is not None else None)
        return result

    def restore(self, identifier: str) -> dict:
        profile = next((item for item in self.profiles.reconnect_profiles() if item["id"] == identifier), None)
        if profile is None:
            return {}
        self.sync.wait_for(profile)
        key = self.sessions.connection_key(profile)

        def still_wanted() -> bool:
            return any(item["id"] == identifier and self.sessions.connection_key(item) == key
                       for item in self.profiles.reconnect_profiles())

        result = self.sessions.connect(profile, restore_if=still_wanted)
        result.pop("connections", None)
        return {"restoredConnection": result} if result else {}

    def server_close(self) -> None:
        if hasattr(self, "updates"):
            self.updates.cleanup()
        if hasattr(self, "shared"):
            self.shared.close()
        self.scripts.close()
        self.sessions.close()
        super().server_close()

    def opening_directory(self, session: str) -> str:
        connection = self.connection(session)
        try:
            directory = self.profiles.directory(connection["profile"])
        except (ValueError, OSError):
            directory = None
        return directory or "~"

    def connection(self, session: str) -> dict:
        for connection in self.sessions.state()["connections"]:
            if connection["session"] == session:
                return connection
        raise ValueError("连接已关闭，请重新打开文件")

    def analysis_file(self, connection: dict, arguments: dict) -> str | None:
        """Resolve ambiguous single-file picks without opening a structure or copying data."""
        path = arguments["path"]
        if arguments.get("companions"):
            return None
        if not connection["remote"]:
            return path if local_analysis_file(path) else None
        if is_structure_name(PurePosixPath(path).name):
            return None
        # Pasted paths can also name calculation directories. Use the same
        # metadata-only lookup as the server browser, including in SFTP mode.
        page = self.sessions.call(connection["session"], "atomlens/list-directory",
                                  {"path": path, "allowFile": True})
        return page.get("file")

    def remember_opening(self, connection: dict, result: dict) -> None:
        selection = result.get("structuredContent") or {}
        if result.get("isError"):
            return
        directory = selection.get("directory")
        if not directory and (path := (selection.get("file") or {}).get("path")):
            directory = str((PurePosixPath(path) if connection["remote"] else Path(path)).parent)
        if directory:
            try:
                self.profiles.remember_directory(connection["profile"], directory)
            except (ValueError, OSError):
                pass  # Keep opening usable even if the preferences file is unavailable.


class DesktopHandler(BaseHTTPRequestHandler):
    server: DesktopHost

    def log_message(self, format: str, *arguments: object) -> None:
        pass  # URLs contain a per-launch secret.

    def route(self) -> str | None:
        prefix = f"/{self.server.secret}/"
        path = urlsplit(self.path).path
        if self.headers.get("Host") != self.server.origin.removeprefix("http://") or not path.startswith(prefix):
            return None
        if self.headers.get("Origin", self.server.origin) != self.server.origin:
            return None
        return path[len(prefix):]

    def reply(self, body: bytes, mime: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'self'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_reply(self, value: object, status: int = 200) -> None:
        self.reply(json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def do_GET(self) -> None:
        route = self.route()
        if route == "":
            self.reply(self.server.shell, "text/html; charset=utf-8")
        elif route == "app-icon.png":
            self.reply((root / "design/app-icon.png").read_bytes(), "image/png")
        elif route == "widget":
            self.reply(self.server.widget, "text/html; charset=utf-8")
        elif route == "i18n.js":
            self.reply(self.server.localizer, "text/javascript; charset=utf-8")
        elif route == "theme.js":
            self.reply(self.server.theme_script, "text/javascript; charset=utf-8")
        elif route == "theme.css":
            self.reply(self.server.theme_style, "text/css; charset=utf-8")
        else:
            self.json_reply({"error": "Not found"}, 404)

    def shared_call(self) -> None:
        """A separate, tab-only capability. Never forward to desktop RPC."""
        token = self.headers.get("X-Atom-Lens-Tab")
        if (self.headers.get("Host") != self.server.origin.removeprefix("http://") or "Origin" in self.headers
                or self.headers.get("Content-Type") != "application/json" or not token):
            self.json_reply({"error": "Unauthorized"}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= request_limit:
                raise ValueError("Invalid message length.")
            request = json.loads(self.rfile.read(length))
            self.json_reply(self.server.shared.call(request["name"], request["arguments"], token))
        except (ValueError, TypeError, KeyError) as error:
            self.json_reply({"error": str(error)}, 400)

    def do_POST(self) -> None:
        if self.path == bridge_route:
            self.shared_call()
            return
        route = self.route()
        if route is None or self.headers.get("X-Atom-Lens") != "desktop" or not self.headers.get("Content-Type", "").startswith("application/json"):
            self.json_reply({"error": "Unauthorized"}, 403)
            return
        started = time.monotonic()
        request = {}
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= max_request_bytes:
                raise ValueError("请求大小无效")
            request = json.loads(self.rfile.read(length))
            sessions = self.server.sessions
            if route == "state":
                result = {**sessions.state(), "preferences": self.server.viewer_preferences()}
            elif route == "analysis-scripts":
                if self.headers.get("Origin", self.server.origin) != self.server.origin:
                    raise ValueError("Invalid origin")
                result = self.server.scripts.call(request)
            elif route == "recents":
                if request.get("action") == "resolve":
                    result = self.server.recents.resolve(request.get("id"), sessions.state()["connections"],
                                                         self.server.profiles.list)
                else:
                    connection = self.server.connection(request["session"]) if request.get("action") == "record" else None
                    result = self.server.recents.update(request, connection)
            elif route == "diagnostics":
                result = self.server.diagnostics.snapshot()
                result["prompt"] = report_prompt(result["report"], request.get("language") == "en")
            elif route == "project-link":
                self.server.diagnostics.open_project(request["page"], request.get("token", ""))
                result = {}
            elif route == "diagnose-with-codex":
                if request.get("confirmed") is not True:
                    raise ValueError("请先确认将诊断报告发送给本机 Codex")
                try:
                    options = self.server.profiles.read().get("localPlugins", {})
                except (OSError, ValueError):
                    options = {}
                response = self.server.diagnostics.analyze(request["token"], request.get("language") == "en",
                                                          options.get("codexPath", ""))
                result = {"response": response}
            elif route == "automatic-updates":
                result = self.server.preferences.update(automaticUpdates=request["enabled"])
            elif route == "share-tab":
                result = self.server.shared.share()
            elif route == "unshare-tab":
                self.server.shared.revoke(request["session"])
                result = {}
            elif route == "sync-tab":
                result = self.server.shared.sync(request)
            elif route == "player-pin":
                result = self.server.preferences.update(playerPinned=request.get("pinned"))
            elif route == "tab-layout":
                result = self.server.preferences.update(tabPosition=request.get("tabPosition"),
                                                        tabMode=request.get("tabMode"),
                                                        tabGroupByHost=request.get("tabGroupByHost"),
                                                        tabWidth=request.get("tabWidth"))
            elif route == "appearance":
                appearance = {"mode": request.get("mode"), "fontSize": request.get("fontSize")}
                if "uiPalette" in request:
                    appearance["uiPalette"] = request["uiPalette"]
                result = self.server.preferences.update(**appearance)
            elif route == "path-example":
                sample = "aqueous-interface.extxyz" if request.get("example") == "water" else "path-sites.extxyz"
                result = {"path": str(root / "examples" / sample)}
            elif route == "guide":
                marker = self.server.profiles.path.with_name("intro-v1.seen")
                if request.get("dismiss") is True:
                    marker.parent.mkdir(parents=True, exist_ok=True)
                    marker.touch(exist_ok=True)
                result = {"seen": marker.exists()}
            elif route == "startup":
                result = self.server.startup_state()
            elif route == "restore":
                result = self.server.restore(request["id"])
            elif route == "update-sync":
                result = self.server.sync.start(identifier=request.get("id", ""))
            elif route == "update-sync-status":
                result = self.server.sync.status()
            elif route == "update-check":
                result = self.server.updates.check()
            elif route == "update-download":
                self.server.updates.download()
                result = {}
            elif route == "update-install":
                if self.server.sync.status()["running"]:
                    raise ValueError("正在同步插件与后端，请稍候")
                self.server.updates.install()
                result = {}
            elif route == "update-install-start":
                if self.server.sync.status()["running"]:
                    raise ValueError("正在同步插件与后端，请稍候")
                result = self.server.updates.start_install()
            elif route == "update-install-status":
                result = self.server.updates.install_status()
            elif route == "update-install-cancel":
                result = self.server.updates.cancel_install()
            elif route == "update-install-apply":
                result = self.server.updates.apply_install()
            elif route == "local-codex":
                installed = codex_plugin_installed(find_codex())
                result = {"installed": installed, "needsLink": bool(installed and plugin_needs_link(root))}
            elif route == "location":
                result = {"directory": self.server.opening_directory(request["session"])}
            elif route == "profiles":
                action = request.get("action", "list")
                result = {}
                if action == "save":
                    result["saved"] = self.server.profiles.save(request["profile"])
                elif action == "remove":
                    self.server.profiles.remove(request["id"])
                elif action == "forget":
                    self.server.profiles.forget_connection(request["id"])
                elif action != "list":
                    raise ValueError("未知服务器列表操作")
                saved = self.server.profiles.read()
                result.update(profiles=saved["profiles"], reconnectIds=saved["reconnectProfiles"],
                              localPlugins=saved.get("localPlugins", {}))
            elif route == "hosts":
                path = Path(local_path(request.get("config") or default_config))
                aliases = host_aliases(path) if path.is_file() else []
                result = {"hosts": aliases, "codexHosts": codex_hosts(path, aliases), "config": str(path)}
            elif route == "bootstrap":
                self.server.sync.wait_for(request["profile"])
                result = bootstrap(request["profile"], interactive=True)
            elif route == "integration":
                result = self.server.integration(request)
            elif route == "connect":
                profile = request.get("profile", {})
                if request.get("remember") is True:
                    normalized = normalize_profile(profile)
                    if not profile.get("id"):
                        existing = next((item for item in self.server.profiles.list()
                                         if connection_key(item) == connection_key(normalized)), None)
                        if existing:
                            profile = {**profile, "id": existing["id"],
                                       "name": profile.get("name") or existing["name"]}
                self.server.sync.wait_for(profile)
                result = sessions.connect(profile)
                if result["remote"]:
                    if request.get("remember") is True:
                        saved = self.server.profiles.save(profile)
                        result = sessions.remember(result["session"], saved)
                    self.server.profiles.record(result["profile"], result.get("codexInstalled"), connected=True)
            elif route == "activate":
                result = sessions.activate(request["session"])
                if result["remote"]:
                    self.server.profiles.record(result["profile"], connected=True)
            elif route == "disconnect":
                previous = next((item for item in sessions.state()["connections"] if item["session"] == request["session"]), None)
                if previous and not request.get("updating"):
                    self.server.profiles.forget_connection((previous.get("profile") or {}).get("id"))
                result = sessions.disconnect(request["session"])
                self.server.scripts.close(request["session"])
            elif route == "rpc":
                method = request["method"]
                if method not in {"initialize", "ping", "tools/call", "resources/read", "resources/subscribe", "resources/unsubscribe", "atomlens/list-directory"}:
                    raise ValueError("不支持的桌面请求")
                params = request.get("params", {})
                if method == "tools/call" and params.get("name") == "open_structure_path" and params.get("arguments", {}).get("path"):
                    connection = self.server.connection(request["session"])
                    analysis_file = self.server.analysis_file(connection, params["arguments"]) if request.get("offerAnalysis") else None
                    if analysis_file:
                        result = {"structuredContent": {"analysisFile": analysis_file}}
                    else:
                        result = sessions.call(request["session"], method, params)
                        self.server.remember_opening(connection, result)
                else:
                    result = sessions.call(request["session"], method, params)
                    if method == "atomlens/list-directory":
                        annotate_directory(result)
            else:
                self.json_reply({"error": "Not found"}, 404)
                return
            self.server.diagnostics.record(route, request, started, result)
            self.json_reply(result)
        except Exception as error:
            self.server.diagnostics.record(route, request, started, error=error)
            self.json_reply({"error": str(error)}, 400)


def main() -> None:
    host = DesktopHost()

    def watch_parent() -> None:
        sys.stdin.buffer.read()
        host.shutdown()

    threading.Thread(target=watch_parent, daemon=True).start()
    print(f"{host.origin}/{host.secret}/", flush=True)
    try:
        host.serve_forever()
    finally:
        host.server_close()


if __name__ == "__main__":
    main()
