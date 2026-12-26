"""Ask a local assistant to choose a bounded setup operation on a preselected target."""
from __future__ import annotations

# Configuration
agent_timeout = 120

from pathlib import Path
from typing import Any
import json
import os
import subprocess
import tempfile
import threading

from diagnostics import version_label
from remote_bootstrap import agy_executable, codex_candidates

_deciding = threading.Lock()
operations = ("install", "repair", "update", "keep", "manual")
plan_schema = {
    "type": "object", "additionalProperties": False,
    "properties": {"operation": {"type": "string", "enum": list(operations)}, "reason": {"type": "string"}},
    "required": ["operation", "reason"],
}


def local_agent(name: str, settings: dict) -> Path:
    """Resolve the controller on this desktop only, never from an SSH profile."""
    if name == "codex":
        paths = [Path(settings["codexPath"])] if settings.get("codexPath") else codex_candidates()
    elif name == "antigravity":
        paths = [Path(agy_executable(settings.get("agyPath", "")))]
    else:
        raise ValueError("请选择本机的 Codex 或 Antigravity")
    for path in paths:
        if path.is_absolute() and path.is_file():
            return path
    raise ValueError("本机未找到所选智能体的命令行工具。请直接安装，或复制配置指令。")


def setup_facts(client: str, remote: bool, status: dict, bundled: str) -> dict:
    """Construct a new allowlisted record. Hostnames, paths and CLI output are never copied."""
    if client not in ("codex", "antigravity", "deepseek"):
        raise ValueError("请选择插件")
    codex = client == "codex"
    flag = status.get({"codex": "codexCliStatus", "antigravity": "agyStatus", "deepseek": "dshStatus"}[client])
    state = flag if flag in ("ready", "unavailable", "unsupported", "not-found", "incomplete") else "unknown"
    value = status.get("codexInstalled" if codex else "pluginInstalled")
    installed = value is True
    managed = status.get("codexManaged" if codex else "pluginManaged") is True
    external = status.get("external") is True or (installed and not managed)
    can_install = not external and (state == "ready" or (client == "antigravity" and state == "not-found"))
    if codex and type(value) is not bool:
        can_install = False
    version = version_label(status.get("codexVersion" if codex else "pluginVersion"))
    current = (installed and managed and version == version_label(bundled)
               and status.get("codexSynced" if codex else "registered") is True
               and status.get("runtimeUpdateAvailable") is not True)
    return {
        "client": client, "location": "ssh" if remote else "local", "environment": state,
        "python": version_label(status.get("pythonVersion")), "available": version_label(bundled),
        "installed": installed, "managed": managed, "installedVersion": version, "external": external,
        "disabled": status.get("codexEnabled" if codex else "pluginEnabled") is False,
        "current": current, "canInstall": can_install,
    }


def choose_plan(assistant: str, executable: Path, facts: dict, english: bool) -> dict[str, Any]:
    """The assistant returns a decision, never credentials, a command or a destination."""
    prompt = (
        "Choose an Atom Lens plugin setup operation. No tool calls, SSH, file access or shell commands. "
        "Atom Lens will perform and verify the requested operation on the already chosen target. "
        "If canInstall=false, choose manual and explain which setting to check. "
        "If current=true, choose keep. For missing plugins choose install. For an older managed version "
        "choose update. For inconsistent registration choose repair. Preserve disabled plugins. "
        "Return JSON only with operation and reason. Give one brief factual explanation in "
        + ("English" if english else "Simplified Chinese") + ", no commands or links. Facts: " + json.dumps(facts)
    )
    if not _deciding.acquire(blocking=False):
        raise ValueError("智能体正在配置，请稍候")
    try:
        with tempfile.TemporaryDirectory(prefix="atom-lens-setup-") as directory:
            schema = json.dumps(plan_schema)
            if assistant == "codex":
                output_schema = Path(directory) / "plan.json"
                output_schema.write_text(schema, encoding="utf-8")
                arguments = ["exec", "--ephemeral", "--ignore-user-config", "--sandbox", "read-only",
                             "--skip-git-repo-check", "--color", "never", "--disable", "shell_tool",
                             "--disable", "unified_exec", "--disable", "plugins", "--disable", "apps",
                             "--output-schema", str(output_schema), "-"]
            elif assistant == "antigravity":
                arguments = ["--no-server", "--mode", "plan", "--disable-slash-commands",
                             "--output-format", "stream-json", "--print-timeout", "100s",
                             "--json-schema", schema, "-p", prompt]
            else:
                raise ValueError("请选择本机的 Codex 或 Antigravity")
            env = {**os.environ, "PATH": str(executable.parent) + os.pathsep + os.environ.get("PATH", "")}
            output = subprocess.run([str(executable), *arguments], cwd=directory, env=env,
                                    input=prompt if assistant == "codex" else "", timeout=agent_timeout,
                                    capture_output=True, check=True, encoding="utf-8", errors="replace",
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            if assistant == "antigravity":
                events = (json.loads(line) for line in output.splitlines() if line.strip())
                result = next(item["result"] for item in events if item.get("event") == "result")
                if result.get("status") != "SUCCESS":
                    raise ValueError("Incomplete plan")
                output = result["response"]
            plan = json.loads(output) if isinstance(output, str) else output
            if not isinstance(plan, dict) or set(plan) != {"operation", "reason"} or plan["operation"] not in operations:
                raise ValueError("Invalid plan")
            reason = plan["reason"]
            if not isinstance(reason, str) or len(reason) > 600 or not reason.strip():
                raise ValueError("Invalid response")
            if not facts["canInstall"] and plan["operation"] != "manual":
                raise ValueError("Unsafe plan")
            if plan["operation"] == "keep" and not facts["current"]:
                raise ValueError("Unverified status")
            return {"operation": plan["operation"], "reason": " ".join(reason.split())[:300]}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration, subprocess.SubprocessError) as error:
        raise ValueError("智能体未返回有效方案，未执行安装。请检查登录状态，或使用一键安装。") from error
    finally:
        _deciding.release()
