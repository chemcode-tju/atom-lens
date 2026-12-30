"""Desktop-only reviewed scripts. The MCP and structure readers cannot dispatch analyses."""
from __future__ import annotations

# Configuration
max_source_bytes = 256 * 1024
run_timeout = 120
idle_timeout = 300

import ast
import ctypes
import hashlib
import json
import math
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable
from remote_analysis import RemoteRun, max_result_bytes


def describe(source: str, bundled: bool = False) -> dict:
    """Extract literal metadata and parameter defaults without importing Python code."""
    if not isinstance(source, str) or len(source.encode()) > max_source_bytes:
        raise ValueError("Expected a Python script up to 256 KiB")
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError) as error:
        raise ValueError(f"Cannot parse script: {error}") from error
    fields = {}
    functions = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                fields[node.targets[0].id] = node.value.value
        if isinstance(node, ast.FunctionDef) and node.name == "analyze":
            functions.append(node)
    metadata = {}
    for key in ("analysis_id", "title", "version", "mode", "description"):
        value = fields.get(key, "").strip()
        if not value or len(value) > (480 if key == "description" else 120):
            raise ValueError(f"Specify a short string literal for {key}")
        metadata[key] = value
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", metadata["analysis_id"]):
        raise ValueError("Use a lowercase analysis_id, e.g. my.co-distance")
    if metadata["mode"] not in ("trajectory", "file", "directory"):
        raise ValueError("mode must be trajectory, file or directory")
    if "remote_files" in fields:
        names = fields["remote_files"].split()
        if (metadata["mode"] != "directory" or not 1 <= len(names) <= 24
                or len({name.casefold() for name in names}) != len(names)
                or any(not re.fullmatch(r"(?:#/)?[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}", name)
                       or name.endswith(".") for name in names)):
            raise ValueError("Declare filenames separated by spaces, e.g. 'neb.dat #/POSCAR'")
        metadata["remote_files"] = names
    if "companion" in fields:
        label = fields["companion"].strip()
        if metadata["mode"] != "trajectory" or not 1 <= len(label) <= 48 or not label.isprintable():
            raise ValueError("Use a short companion file label for a trajectory script")
        metadata["companion"] = label
    if "file_patterns" in fields:
        # Suggestions only. They never authorize sibling reads or script execution.
        patterns = fields["file_patterns"].split()
        if (not (metadata["mode"] == "file" or metadata.get("companion"))
                or not 1 <= len(patterns) <= 16
                or any(not re.fullmatch(r"[\w.-]{1,100}|\*[\w.-]{1,99}|[\w.-]{1,99}\*", pattern)
                       or pattern in {".", ".."} for pattern in patterns)):
            raise ValueError("Use file_patterns with filenames or one leading/trailing *, e.g. 'OUTCAR *.outcar'")
        metadata["file_patterns"] = patterns
    if len(functions) != 1:
        raise ValueError("Define one analyze(ctx, ...) function")
    args = functions[0].args
    if (args.kwonlyargs or args.vararg or args.kwarg or args.posonlyargs
            or len(args.args) != 1 + len(args.defaults) or len(args.defaults) > 16):
        raise ValueError("Use analyze(ctx, bins=20, ...) with up to 16 numeric defaults")
    params = []
    for arg, default in zip(args.args[1:], args.defaults):
        try:
            value = ast.literal_eval(default)
        except (ValueError, TypeError, RecursionError):
            value = None
        if type(value) not in (int, float) or abs(value) > 2**53 - 1 or not math.isfinite(value):
            raise ValueError(f"Expected a finite numeric default for {arg.arg}")
        field = dict(name=arg.arg, default=value, integer=type(value) is int)
        for key in ("label", "label_zh"):
            label = fields.get(f"{key}_{arg.arg}", "").strip()
            if label and label.isprintable() and len(label) <= 64:
                field[key] = label
        params.append(field)
    digest = hashlib.sha256(source.encode()).hexdigest()
    for key in ("title_zh", "description_zh"):
        if key in fields and len(fields[key]) <= 480:
            metadata[key] = fields[key]
    return dict(**metadata, digest=digest, bundled=bundled, parameters=params)


def confirm_import(metadata: dict) -> bool:
    """Require a real OS interaction before authorizing new executable content."""
    name = f"{metadata['analysis_id']} · {metadata['digest'][:12]}"
    remote = metadata.get("remoteHost")
    if remote:
        message = (f"{name}\n\n在 {remote} 运行此脚本？它拥有你在该服务器上的文件和网络权限。\n"
                   f"Run this script on {remote} with your account's file and network access?")
    else:
        message = f"{name}\n\n仅添加已审阅并信任的脚本。运行时可访问本机文件与网络。\nOnly trust reviewed scripts. They run with your file and network access."
    if sys.platform == "darwin":
        prompt = ('on run argv\n display alert "Atom Lens · 分析脚本 / Trust script?" message '
                  '(item 1 of argv) buttons {"Cancel", "Trust"} default button "Cancel" cancel button "Cancel"\nend run')
        result = subprocess.run(["/usr/bin/osascript", "-", message], input=prompt, text=True,
                                capture_output=True, timeout=180)
        return result.returncode == 0 and "Trust" in result.stdout
    if sys.platform == "win32":
        return ctypes.windll.user32.MessageBoxW(None, message, "Atom Lens · Trust script?", 0x134) == 6
    return False


def parameters_for(metadata: dict, supplied: dict) -> dict:
    if not isinstance(supplied, dict):
        raise ValueError("Expected script parameters")
    params = {}
    for field in metadata["parameters"]:
        key = field["name"]
        value = supplied.get(key, field["default"])
        if (type(value) not in (int, float) or abs(value) > 2**53 - 1 or not math.isfinite(value)
                or (field["integer"] and int(value) != value)):
            raise ValueError(f"Check {key}")
        params[key] = int(value) if field["integer"] else float(value)
    if supplied.keys() - params.keys():
        raise ValueError("Unknown script parameter")
    return params


class AnalysisLibrary:
    def __init__(self, plugin: Path, library: Path, approve: Callable = confirm_import,
                 *, remote_input: Callable | None = None, remote_profile: Callable | None = None) -> None:
        self.plugin = plugin.resolve()
        self.library = library
        self.approve = approve
        self.remote_input = remote_input
        self.remote_profile = remote_profile
        self.results: dict[str, tuple[str, RemoteRun]] = {}
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}

    def entries(self) -> list[tuple[dict, str]]:
        entries = []
        for directory, pattern, bundled in [(self.plugin / "recipes", "*.py", True), (self.library, "*.py.txt", False)]:
            for path in sorted(directory.glob(pattern)):
                if not path.is_file() or path.is_symlink() or path.stat().st_size > max_source_bytes:
                    continue
                try:
                    source = path.read_bytes().decode("utf-8")
                    metadata = describe(source, bundled)
                except (ValueError, OSError):
                    continue
                if bundled or path.name == metadata["digest"] + ".py.txt":
                    entries.append((metadata, source))
        return sorted(entries, key=lambda entry: (entry[0]["bundled"], entry[0]["mode"] != "trajectory",
                                                  entry[0]["title"]))

    def call(self, request: dict) -> dict:
        action = request["action"]
        if action == "inspect":
            return describe(request["source"])
        if action == "install":
            source = request["source"]
            metadata = describe(source)
            if metadata["digest"] != request["digest"] or request.get("reviewed") is not True:
                raise ValueError("Review this script before adding it")
            if any(item["digest"] == metadata["digest"] for item, _ in self.entries()):
                return metadata
            if not self.approve(metadata):
                raise ValueError("Script not added")
            self.library.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self.library / (metadata["digest"] + ".py.txt")
            with target.open("xb") as stream:
                stream.write(source.encode())
            return metadata
        if action == "run":
            return self.run(request["job"])
        if action in ("frame", "release"):
            key = request["job"]
            with self.lock:
                result = self.results.get(key)
                if not result or result[0] != request.get("session"):
                    if action == "release":
                        return {}
                    raise ValueError("Server result closed. Run the analysis again.")
                if action == "release":
                    self.results.pop(key)
            session, remote = result
            if action == "release":
                remote.close()
                return {}
            self.remote_profile(session)
            return {"text": remote.frame(request["number"])}
        with self.lock:
            for key, state in list(self.jobs.items()):
                if not state.get("running") and time.monotonic() - state["updated"] > idle_timeout:
                    self.discard(key)
            if action == "cancel":
                self.discard(request["job"])
                return {}
            if action == "append":
                return self.append(request["job"], request["frames"])
            entries = self.entries()
            if action == "list":
                return {"scripts": [item for item, _ in entries]}
            for metadata, source in entries:
                if metadata["digest"] != request.get("digest"):
                    continue
                if action == "source":
                    return {"source": source}
                if action == "remove" and not metadata["bundled"]:
                    (self.library / (metadata["digest"] + ".py.txt")).unlink()
                    return {}
                if action == "begin":
                    return self.begin(metadata, source, request)
            raise ValueError("Select a script from the library")

    def begin(self, metadata: dict, source: str, request: dict) -> dict:
        if len(self.jobs) >= 3:
            raise ValueError("Finish or cancel an analysis first")
        parameters = parameters_for(metadata, request.get("parameters", {}))
        selection = request.get("selection", [])
        count = request.get("count", 0)
        if metadata["mode"] == "trajectory":
            if type(count) is not int or count <= 0 or not isinstance(selection, list) or any(
                    type(index) is not int or index < 1 for index in selection):
                raise ValueError("Select an indexed trajectory")
            first, last, stride = request.get("first", 1), request.get("last", count), request.get("stride", 1)
            if (not all(type(v) is int for v in (first, last, stride)) or
                    not 1 <= first <= last <= count <= 2**53 - 1 or not 1 <= stride <= 2**53 - 1):
                raise ValueError("Check the first frame, last frame and stride")
            samples = range(first, last + 1, stride)
        else:
            count, selection, samples = 0, [], range(0)
        config = dict(path="frames.jsonl", parameters=parameters, selection=selection, count=count)
        session = request.get("session", "")
        location = request.get("execution", "local")
        if not isinstance(session, str) or location not in ("local", "server"):
            raise ValueError("Check the remote input session")
        remote = None
        if location == "server":
            if not session or not self.remote_profile:
                raise ValueError("Select a connected SSH server")
            remote = RemoteRun(self.remote_profile(session))
            config["mode"] = metadata["mode"]
            if count:
                data = request.get("trajectory")
                if (not isinstance(data, dict) or data.get("session") != session
                        or not isinstance(data.get("files"), list) or not data["files"]
                        or any(not isinstance(item, dict) or not isinstance(item.get("path"), str)
                               or not isinstance(item.get("version"), str) for item in data["files"])
                        or type(data.get("initial")) is not int or not 0 <= data["initial"] < count):
                    raise ValueError("Open the trajectory and its companion on the same server")
                config["trajectory"] = data
                config["range"] = {"first": first, "last": last, "stride": stride}
        elif session and (not self.remote_input or (count and not metadata.get("companion"))):
            raise ValueError("Check the remote input session")
        if not count or metadata.get("companion"):
            kind = "file" if count else metadata["mode"]
            key = "companion" if count else "path"
            path = request.get("path")
            if not isinstance(path, str) or not path.strip():
                raise ValueError(f"Choose a {kind}")
            if session:
                if not remote and kind == "directory" and not metadata.get("remote_files"):
                    raise ValueError("Declare remote_files to use a server folder")
                config[key] = path
            else:
                local = Path(path).expanduser()
                if not local.is_absolute() or not (local.is_file() if kind == "file" else local.is_dir()):
                    raise ValueError(f"Choose an existing local {kind}")
                config[key] = str(local)
        temporary = tempfile.TemporaryDirectory(prefix="atom-lens-analysis-")
        folder = Path(temporary.name)
        (folder / "script.py").write_bytes(source.encode())
        token = secrets.token_urlsafe(24)
        self.jobs[token] = dict(temp=temporary, config=config, metadata=metadata, samples=samples, remote=remote,
                                session=session, cancelled=threading.Event(), updated=time.monotonic(), received=0)
        return {"job": token}

    def append(self, key: str, frames: list[dict]) -> dict:
        job = self.jobs.get(key)
        if not job or job.get("remote") or job.get("running") or not isinstance(frames, list) or not frames:
            raise ValueError("Invalid or expired frame transfer")
        start = job["received"]
        samples = job["samples"]
        if start + len(frames) > len(samples) or any(
                not isinstance(f, dict) or f.get("number") != samples[start + i] for i, f in enumerate(frames)):
            raise ValueError("Incomplete or out-of-order frames")
        with (Path(job["temp"].name) / "frames.jsonl").open("a", encoding="utf-8") as stream:
            for frame in frames:
                stream.write(json.dumps(frame, allow_nan=False, separators=(",", ":")) + "\n")
        job.update(received=start + len(frames), updated=time.monotonic())
        return {"received": job["received"]}

    def run(self, key: str) -> dict:
        with self.lock:
            job = self.jobs.get(key)
            if not job or job.get("running") or (not job["remote"] and job["received"] != len(job["samples"])):
                raise ValueError("Incomplete or expired analysis")
            job["running"] = True
        remote = job["remote"]
        keep = False
        try:
            if remote:
                metadata = job["metadata"]
                if not metadata["bundled"] and not self.approve(dict(metadata, remoteHost=remote.profile["host"])):
                    raise ValueError("Server analysis cancelled")
                self.remote_profile(job["session"])
                source = (Path(job["temp"].name) / "script.py").read_bytes().decode("utf-8")
                report = remote.start(self.plugin, source, job["config"])
            else:
                report = self.execute(key, job)
            self.add_provenance(report, job)
            with self.lock:
                if key not in self.jobs:
                    raise ValueError("Analysis cancelled")
                if remote and not job["config"]["count"]:
                    self.results[key] = (job["session"], remote)
                    report["frameHandle"] = key
                    keep = True
            return report
        finally:
            with self.lock:
                self.jobs.pop(key, None)
            if remote and not keep:
                remote.close()
            job["temp"].cleanup()

    def execute(self, key: str, job: dict) -> dict:
        folder = Path(job["temp"].name)
        config, metadata = job["config"], job["metadata"]
        if job["session"]:
            field = "companion" if config["count"] else "path"
            config[field] = str(self.remote_input(job["session"], config[field], folder / "input",
                                                  metadata.get("remote_files", []), job["cancelled"]))
        environment = {k: v for k, v in os.environ.items() if k.upper() in
                       ("PATH", "HOME", "TEMP", "TMP", "TMPDIR", "SYSTEMROOT", "WINDIR", "USERPROFILE", "LANG")}
        runner = [sys.executable, "-I", "-B", "-X", "utf8", str(self.plugin / "atomlens_analysis.py")]
        with tempfile.TemporaryFile(dir=folder) as errors:
            with self.lock:
                if key not in self.jobs:
                    raise ValueError("Analysis cancelled")
                process = job["process"] = subprocess.Popen(
                    runner, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors, cwd=folder,
                    env=environment, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            with process:
                try:
                    process.communicate(json.dumps(config).encode(), timeout=run_timeout)
                except subprocess.TimeoutExpired as exc:
                    process.kill()
                    raise ValueError(f"Analysis exceeded {run_timeout} s") from exc
            if process.returncode:
                errors.seek(max(0, errors.tell() - 1800))
                raise ValueError(errors.read().decode("utf-8", "replace").strip() or "Analysis cancelled")
        result = folder / "result.json"
        if not result.is_file() or result.is_symlink() or result.stat().st_size > max_result_bytes:
            raise ValueError("Missing result or result exceeds 64 MiB")
        report = json.loads(result.read_bytes())
        expected = "current" if config["count"] else "embedded"
        if not isinstance(report, dict) or report.get("source", {}).get("kind") != expected:
            raise ValueError("Unexpected analysis source")
        return report

    @staticmethod
    def add_provenance(report: dict, job: dict) -> None:
        metadata, config = job["metadata"], job["config"]
        report.pop("frameHandle", None)
        report["provenance"] = {k: metadata[k] for k in ("analysis_id", "version", "digest")}
        report["provenance"].update(parameters=config["parameters"], selection=config["selection"])
        samples = job["samples"]
        if samples:
            report["provenance"].update(first=samples.start, last=samples.stop-1, stride=samples.step)

    def discard(self, key: str) -> None:
        job = self.jobs.pop(key, None)
        if job:
            job["cancelled"].set()
            if job["remote"]:
                job["remote"].cancel()
            process = job.get("process")
            if process and process.poll() is None:
                process.kill()
            if not job.get("running"):
                job["temp"].cleanup()

    def close(self, session: str | None = None) -> None:
        with self.lock:
            for key, job in list(self.jobs.items()):
                if session is None or job["session"] == session:
                    self.discard(key)
            results = [self.results.pop(key)[1] for key, (owner, _) in list(self.results.items())
                       if session is None or owner == session]
        for remote in results:
            remote.close()
