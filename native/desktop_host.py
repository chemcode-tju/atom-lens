"""Private loopback host for the Mac window; stdout emits one startup URL."""
from __future__ import annotations

# Configuration
port = 0
max_request_bytes = 48 * 1048576

from pathlib import Path, PurePosixPath
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import sys
import threading
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from connection import host_aliases
from desktop_backend import DesktopSessions, bootstrap, root
from desktop_profiles import ProfileStore, ViewerPreferences, normalize_profile
from desktop_updates import DesktopUpdates
from update_sync import UpdateSync
from remote_bootstrap import codex_plugin_installed, find_codex, plugin_needs_link
sys.path.insert(0, str(root / "plugin"))
from server import localization_js, plugin_version, widget_html
from desktop_link import SharedTabs, bridge_route, request_limit


class DesktopHost(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, profiles_path: Path | None = None) -> None:
        self.secret = secrets.token_urlsafe(32)
        self.sessions = DesktopSessions()
        self.profiles = ProfileStore(profiles_path)
        self.preferences = ViewerPreferences(self.profiles.path.with_name("viewer.json"))
        self.updates = DesktopUpdates(root / "desktop-release.json")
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
                      .replace(b"__ATOM_LENS_VERSION__", plugin_version.encode()))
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
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= max_request_bytes:
                raise ValueError("请求大小无效")
            request = json.loads(self.rfile.read(length))
            sessions = self.server.sessions
            if route == "state":
                result = {**sessions.state(), "preferences": self.server.viewer_preferences()}
            elif route == "share-tab":
                result = self.server.shared.share()
            elif route == "unshare-tab":
                self.server.shared.revoke(request["session"])
                result = {}
            elif route == "sync-tab":
                result = self.server.shared.sync(request)
            elif route == "player-pin":
                result = self.server.preferences.update(playerPinned=request.get("pinned"))
            elif route == "appearance":
                result = self.server.preferences.update(mode=request.get("mode"), fontSize=request.get("fontSize"))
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
                result.update(profiles=saved["profiles"], reconnectIds=saved["reconnectProfiles"])
            elif route == "hosts":
                path = Path(request.get("config") or "~/.ssh/config").expanduser()
                result = {"hosts": host_aliases(path) if path.is_file() else [], "config": str(path)}
            elif route == "bootstrap":
                self.server.sync.wait_for(request["profile"])
                if request.get("install", False):
                    sessions.prepare_update(request["profile"])
                result = bootstrap(request["profile"], request.get("install", False), request.get("codex", False))
                self.server.profiles.record({**normalize_profile(request["profile"]), "id": request["profile"].get("id")},
                                            result.get("codexInstalled"), backend_installed=bool(result.get("version")))
            elif route == "connect":
                self.server.sync.wait_for(request.get("profile", {}))
                result = sessions.connect(request.get("profile", {}))
                if result["remote"]:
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
            elif route == "rpc":
                method = request["method"]
                if method not in {"initialize", "ping", "tools/call", "resources/read", "resources/subscribe", "resources/unsubscribe", "atomlens/list-directory"}:
                    raise ValueError("不支持的桌面请求")
                params = request.get("params", {})
                if method == "tools/call" and params.get("name") == "open_structure_path" and params.get("arguments", {}).get("path"):
                    connection = self.server.connection(request["session"])
                    result = sessions.call(request["session"], method, params)
                    self.server.remember_opening(connection, result)
                else:
                    result = sessions.call(request["session"], method, params)
            else:
                self.json_reply({"error": "Not found"}, 404)
                return
            self.json_reply(result)
        except Exception as error:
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
