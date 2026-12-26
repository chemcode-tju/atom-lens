"""Session-scoped diagnostics. Raw requests, command output and paths never enter the log."""
from __future__ import annotations

# Configuration
project = "https://github.com/chemcode-tju/atom-lens"
gallery = "https://chemcode-tju.github.io/atom-lens/"
maximum_events = 32

from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time

from remote_bootstrap import codex_candidates

tracked_routes = {"connect", "disconnect", "restore", "bootstrap", "integration", "hosts", "profiles",
                  "update-check", "update-install-start", "update-install-apply", "update-sync", "rpc"}
rpc_operations = {"inspect_structure", "analyze_structure", "open_structure_path", "read_structure_source",
                  "read_trajectory_frames", "save_structure_snapshot", "structure_media_export"}
sources = {"desktop_host.py", "desktop_backend.py", "desktop_profiles.py", "desktop_updates.py",
           "agent_setup.py", "sftp_viewer.py",
           "remote_bootstrap.py", "ssh_profiles.py", "ssh_transport.py", "update_sync.py", "trajectory.py",
           "ase_trajectory.py", "server.py", "paths.py", "desktop_worker.py", "analysis_service.py"}
error_patterns = (
    ("SSH_FINGERPRINT", ("主机指纹", "host key verification", "host identification has changed")),
    ("SSH_AUTH", ("ssh 登录失败", "permission denied (publickey", "authentication failed")),
    ("SSH_HOST", ("找不到主机", "could not resolve", "name or service not known")),
    ("SSH_NETWORK", ("服务器拒绝", "connection refused", "no route to host", "无法到达")),
    ("TIMEOUT", ("超时", "timed out")),
    ("SSH_CONFIG", ("ssh 地址", "ssh 命令", "配置文件", "服务器配置", "跳板机", "端口", "私钥")),
    ("SSH_CLIENT", ("openssh", "ssh 客户端")),
    ("PYTHON_VERSION", ("genericalias", "python 3.9", "python 路径")),
    ("UNMANAGED", ("非本应用", "非本安装器", "其他来源", "符号链接")),
    ("DISK_SPACE", ("no space left", "磁盘空间", "disk quota")),
    ("ACCESS", ("permission denied", "read-only file system", "没有权限", "拒绝访问")),
    ("MCP_CHECK", ("插件自检", "工具自检", "插件启动", "缓存校验")),
    ("AGENT_SETUP", ("智能体未返回", "智能体的命令行", "智能体正在配置")),
    ("DEEPSEEK_PROFILE", ("deepseek", "dsh ", "cordis.patch")),
    ("CODEX_CLI", ("codex",)),
    ("AGY_CLI", ("antigravity", "agy ")),
    ("RUNTIME", ("后端", "环境设置", "登录脚本")),
    ("SFTP", ("sftp", "临时下载")),
    ("SSH_SESSION", ("ssh", "连接已关闭", "重新点击连接")),
)


def version_label(value: object) -> str:
    match = re.fullmatch(r"(?:codex-cli |v)?(\d{1,6}\.\d{1,6}(?:\.\d{1,6})?)", str(value))
    return match.group(1) if match else ""


def failure_code(error: Exception) -> str:
    message = str(error).lower()
    for code, fragments in error_patterns:
        if any(fragment in message for fragment in fragments):
            return code
    if isinstance(error, PermissionError):
        return "ACCESS"
    if isinstance(error, FileNotFoundError):
        return "FILE_MISSING"
    return "INVALID_INPUT" if isinstance(error, ValueError) else "REQUEST_FAILED"


def source_location(error: Exception) -> str:
    """Only name application modules from this process, never remote tracebacks."""
    trace = error.__traceback__
    result = ""
    while trace:
        filename = Path(trace.tb_frame.f_code.co_filename).name
        if filename in sources:
            result = f"{filename}:{trace.tb_lineno}"
        trace = trace.tb_next
    return result


def describe_operation(route: str, request: dict[str, Any]) -> str:
    if route in {"connect", "bootstrap"} and isinstance(request.get("profile"), dict) and request["profile"].get("sftp"):
        return "sftp.check" if route == "bootstrap" else "sftp.connect"
    if route == "integration":
        client = request.get("integration")
        if client not in ("codex", "antigravity", "deepseek"):
            client = "unknown"
        target = "local" if request.get("location") == "local" else "ssh"
        action = "assist" if request.get("assistant") else "install" if request.get("install") is True else "check"
        return f"{target}.{client}.{action}"
    if route == "rpc":
        data = request.get("params")
        tool = data.get("name") if isinstance(data, dict) else None
        if isinstance(tool, str) and tool in rpc_operations:
            return tool
        return "browse" if request.get("method") == "atomlens/list-directory" else "viewer"
    return "ssh.check" if route == "bootstrap" else route


def health_code(route: str, result: dict) -> str:
    if result.get("isError"):
        return "VIEWER_ERROR"
    if route != "integration":
        return "OK"
    if result.get("codexCliStatus") in ("not-found", "unavailable", "unsupported"):
        return "CODEX_CLI"
    if result.get("codexCliStatus") == "ready" and result.get("codexInstalled") is None:
        return "CODEX_REGISTRY"
    if result.get("agyStatus") == "unavailable":
        return "AGY_CLI"
    if result.get("dshStatus") not in (None, "ready") or result.get("external") and result.get("dshProfile"):
        return "DEEPSEEK_PROFILE"
    if result.get("external"):
        return "UNMANAGED"
    if isinstance(result.get("plan"), dict) and result["plan"].get("operation") == "manual":
        return "AGENT_SETUP"
    if result.get("codexEnabled") is False or result.get("pluginEnabled") is False:
        return "PLUGIN_DISABLED"
    return "OK"


def report_prompt(report: str, english: bool) -> str:
    """Only the reviewed report is supplied, independently of the plugin being diagnosed."""
    if english:
        task = ("Diagnose this Atom Lens report. Use only the report. No tools, files, SSH or changes. "
                "Explain the likely cause, give two safe verification steps and draft a short GitHub issue "
                "with expected vs observed behavior. State what is uncertain. Never ask for passwords or keys.")
    else:
        task = ("请用中文诊断 Atom Lens。仅依据下面的报告，不调用工具、不读取文件、不连接 SSH、不修改配置。"
                "说明可能原因，给出两步安全的检查方法，再生成一份简短的 GitHub 问题草稿，写清预期和实际结果。"
                "标出不确定的信息，不要索要密码或密钥。")
    context = ("Atom Lens uses OpenSSH and Python >=3.9 on the server for its managed viewer. "
               "An SSH command may not inherit the interactive PATH. An optional SFTP mode needs no remote Python. "
               "Viewing is independent of Codex, Antigravity and DeepSeek Harness plugins. The Python version in the "
               "header is local. Only py= on an ssh event identifies a verified remote interpreter. "
               "FAIL means an operation failed, WARN means a check reported a problem, OK means success.")
    return f"{task}\n\n{context}\n\n{report}"


class DiagnosticLog:
    """Keep an allowlisted ring buffer in RAM and a handful of exact, reviewable snapshots."""

    def __init__(self, metadata: Path, engine: str) -> None:
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.events: deque[tuple[str, str]] = deque(maxlen=maximum_events)
        self.snapshots: dict[str, str] = {}
        self.analyzing = threading.Lock()
        self.engine = version_label(engine)
        try:
            release = json.loads(metadata.read_text(encoding="utf-8"))
            self.version = version_label(release.get("version"))
            self.preview = type(release.get("preview")) is int
        except (OSError, ValueError, AttributeError):
            self.version, self.preview = "", False

    def record(self, route: str, request: dict, started: float, result: object = None,
               error: Exception | None = None) -> None:
        if route not in tracked_routes:
            return
        values = result if isinstance(result, dict) else {}
        code = failure_code(error) if error else health_code(route, values)
        operation = describe_operation(route, request if isinstance(request, dict) else {})
        if code == "OK" and (route in {"profiles", "hosts"} or operation in {
                "viewer", "read_trajectory_frames", "read_structure_source", "browse"}):
            return
        now = time.monotonic()
        elapsed = max(0, round((now - started) * 1000))
        status = "FAIL" if error else "WARN" if code != "OK" else "OK"
        parts = [f"+{int(now - self.started)}s", operation, status]
        if code != "OK":
            parts.append(code)
        parts.append(f"{elapsed}ms")
        if code == "PYTHON_VERSION":
            parts.append("required=Python>=3.9")
            if error and (match := re.search(r"\((\d{1,2}\.\d{1,2})\)\s*$", str(error))):
                parts.append(f"firstCandidate={match.group(1)}")
        if error:
            if location := source_location(error):
                parts.append(location)
        elif route in {"bootstrap", "integration"}:
            for key, label in (("pythonVersion", "py"), ("codexCliVersion", "codex"), ("agyVersion", "agy"),
                               ("codexVersion", "plugin"), ("pluginVersion", "plugin"), ("version", "runtime")):
                if version := version_label(values.get(key)):
                    parts.append(f"{label}={version}")
        with self.lock:
            self.events.append((code, " ".join(parts)))

    def snapshot(self) -> dict[str, Any]:
        system = platform.system()
        version = platform.mac_ver()[0] if system == "Darwin" else platform.release()
        os_name = {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}.get(system, "Other")
        architecture = platform.machine().lower()
        if architecture not in {"arm64", "aarch64", "amd64", "x86_64", "i386", "x86"}:
            architecture = "other"
        desktop = self.version or "dev"
        if self.preview:
            desktop += " preview"
        heading = (f"Atom Lens {desktop} | engine {self.engine}\n"
                   f"{os_name} {version_label(version)} {architecture} | local Python {platform.python_version()}")
        with self.lock:
            recent = list(self.events)
            code = next((name for name, _ in reversed(recent) if name != "OK"), "")
            report = "\n".join([heading, *[line for _, line in recent]])
            token = hashlib.sha256(report.encode()).hexdigest()
            self.snapshots[token] = report
            while len(self.snapshots) > 5:
                self.snapshots.pop(next(iter(self.snapshots)))
        return {"version": desktop, "engine": self.engine, "report": report, "code": code, "token": token}

    def reviewed(self, token: str) -> str:
        with self.lock:
            if token not in self.snapshots:
                raise ValueError("请重新打开诊断报告")
            return self.snapshots[token]

    def project_url(self, page: str, token: str = "") -> str:
        pages = {"source": project, "gallery": gallery, "releases": f"{project}/releases",
                 "feature": f"{project}/issues/new?title=Feature+request%3A+"}
        if page in pages:
            return pages[page]
        if page != "issue":
            raise ValueError("未知的项目链接")
        lines = self.reviewed(token).splitlines()
        events = lines[2:]
        error = next((item for item in reversed(events) if " OK " not in item), "")
        title = f"[Atom Lens] {error.split()[3] if error else 'Bug report'}"
        # Keep URLs short even on Windows. Include the newest failure if older events are omitted.
        excerpt = events[-8:]
        if error and error not in excerpt:
            excerpt.insert(0, error)
        report = "\n".join([*lines[:2], *excerpt])
        body = ("### Steps to reproduce\n\n1. \n\n### Expected\n\n\n### Actual\n\n\n"
                f"### Atom Lens diagnostics (recent events)\n\n```text\n{report}\n```")
        return f"{project}/issues/new?{urlencode({'title': title, 'body': body})}"

    def open_project(self, page: str, token: str = "") -> None:
        url = self.project_url(page, token)
        if sys.platform == "darwin":
            subprocess.run(["/usr/bin/open", url], stdin=subprocess.DEVNULL, capture_output=True,
                           check=True, timeout=10)
        elif sys.platform == "win32":
            os.startfile(url)
        else:
            raise ValueError("请在桌面应用中打开 GitHub")

    def analyze(self, token: str, english: bool, executable: str = "") -> str:
        """User-triggered CLI analysis in a fresh directory. No plugin or SSH dependency."""
        prompt = report_prompt(self.reviewed(token), english)
        candidates = [Path(executable)] if executable else codex_candidates()
        cli = next((path for path in candidates if path.is_absolute() and path.is_file()), None)
        if cli is None:
            raise ValueError("本机未找到 Codex CLI。请复制诊断指令，粘贴到 Codex 对话中。")
        if not self.analyzing.acquire(blocking=False):
            raise ValueError("Codex 正在分析，请稍候")
        try:
            with tempfile.TemporaryDirectory(prefix="atom-lens-report-") as work:
                command = [str(cli), "exec", "--ephemeral", "--ignore-user-config", "--sandbox", "read-only",
                           "--skip-git-repo-check", "--color", "never", "--disable", "shell_tool",
                           "--disable", "unified_exec", "--disable", "plugins", "--disable", "apps", "-"]
                environment = {**os.environ, "PATH": str(cli.parent) + os.pathsep + os.environ.get("PATH", "")}
                result = subprocess.run(command, input=prompt, cwd=work, env=environment, capture_output=True,
                                        encoding="utf-8", errors="replace", timeout=120,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if result.returncode or not result.stdout.strip():
                    raise ValueError("Codex 未返回分析。请检查本机登录状态，或复制诊断指令到对话中。")
                return result.stdout.strip()[:12000]
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError("Codex 未返回分析。请检查本机登录状态，或复制诊断指令到对话中。") from error
        finally:
            self.analyzing.release()


if __name__ == "__main__":
    print(DiagnosticLog(Path("desktop-release.json"), "0.0.0").snapshot()["report"])
