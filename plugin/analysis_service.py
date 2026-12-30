"""Read-only browser-independent queries, using the shared JS analysis engine."""
from __future__ import annotations

# Configuration
job_timeout_seconds = 300
max_response_bytes = 1_048_576
preview_index_bytes = 524_288

from contextlib import closing
from pathlib import Path
from threading import Timer
from typing import Any, Iterator
import json
import os
import shutil
import subprocess
import sys

hidden_console = getattr(subprocess, "CREATE_NO_WINDOW", 0)

from cp2k_cell import attach_cell
from md_import import import_selected
from path_access import StructurePaths
from structure_discovery import open_selection
from trajectory import read_frames
from trajectory_link import resolve_link


def resolve_file(paths: StructurePaths, name: str, companions: list[str] | None = None) -> dict[str, Any]:
    """Resolve a single explicitly named dataset, without guessing between alternatives."""
    if not name:
        raise ValueError("Choose an absolute structure path.")
    result = open_selection(paths, name, companions or [])
    if "file" not in result:
        candidates = [choice["label"] for choice in result.get("choices", [])]
        raise ValueError(f"Choose one dataset or specify companions: {', '.join(candidates)}")
    file = result["file"]
    if file["name"].lower().endswith(".svtraj"):
        file = resolve_link(paths, paths.bind({"arguments": {"token": file["token"]}}))["file"]
    return {key: file[key] for key in ("name", "token", "companions") if key in file}


def preview_index(params: dict[str, Any], first: dict[str, Any]) -> None:
    """Try one bounded index pass after a small, plain XYZ preview. Keep frame 1 usable on bad tails."""
    name = Path(params["_meta"]["openai/resource"]["path"])
    size = first.get("totalBytes")
    if (name.suffix.lower() not in {".xyz", ".extxyz"} or first.get("eof")
            or not isinstance(size, int) or size > preview_index_bytes):
        return
    follow = {"offset": first["nextOffset"], "version": first["version"], "frameLimit": 4096, "indexOnly": True}
    try:
        first["previewIndex"] = read_frames({**params, "arguments": follow})
    except ValueError:
        # Do not suppress a stale snapshot error. Explicit scans still report malformed data.
        read_frames({**params, "arguments": {"version": first["version"], "frameLimit": 1}})


def read_part(paths: StructurePaths, request: dict[str, Any]) -> dict[str, Any]:
    """Only the per-job handles may be read. No exports or path discovery here."""
    args = request["args"]
    if not args.get("token"):
        raise ValueError("An open file handle is required.")
    params = paths.bind({"arguments": args})
    if request["name"] == "read_trajectory_frames":
        batch = read_frames(params)
        if args.get("previewIndex") and args.get("offset") == 0 and batch.get("supported"):
            preview_index(params, batch)
        if "cellToken" in args:
            cell = paths.bind({"arguments": {"token": args["cellToken"]}})
            attach_cell(batch, Path(cell["_meta"]["openai/resource"]["path"]), args.get("cellVersion"))
        return batch
    if request["name"] == "structure_import" and args.get("action") in {"stat", "range", "topology", "frames", "convert"}:
        return import_selected(params)
    raise ValueError("Unsupported reader operation.")


def node_runtime() -> str:
    """Finder-launched clients may not inherit the interactive shell's PATH."""
    configured = os.environ.get("STRUCTURE_VIEWER_NODE")
    node = shutil.which(configured or "node")
    if not node and not configured and os.name == "posix":
        node = shutil.which("node", path="/opt/homebrew/bin:/usr/local/bin")
    if not node and not configured and sys.platform == "win32":
        candidates = (
            Path(os.environ.get("ProgramFiles") or r"C:\Program Files") / "nodejs/node.exe",
            Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Programs/nodejs/node.exe",
        )
        node = next((str(path) for path in candidates if path.is_file()), None)
    if not node:
        raise ValueError("Direct analysis needs Node.js 18.13+. Set STRUCTURE_VIEWER_NODE or open a viewer session.")
    return node


def process_query(job: dict[str, Any], paths: StructurePaths) -> dict[str, Any]:
    """Run a single query and close the reader before returning its result."""
    with closing(_responses(job, paths, streaming=False)) as responses:
        return next(responses)


def frame_records(job: dict[str, Any], paths: StructurePaths) -> Iterator[dict[str, Any]]:
    """Yield one record per selected frame, acknowledging it only when the script asks for more."""
    yield from _responses(job, paths, streaming=True)


def _responses(job: dict[str, Any], paths: StructurePaths, *, streaming: bool) -> Iterator[dict[str, Any]]:
    """Bridge snapshot-aware frame reads without retaining entire trajectories."""
    node = node_runtime()
    worker = Path(__file__).resolve().with_name("analysis_worker.cjs")
    with subprocess.Popen([node, str(worker)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8",
                          creationflags=hidden_console) as process:
        assert process.stdin and process.stdout and process.stderr
        limit = 64 * 1024 * 1024 if streaming else max_response_bytes
        watchdog = Timer(1800 if streaming else job_timeout_seconds, process.kill)
        watchdog.daemon = True
        watchdog.start()
        try:
            payload = job
            while True:
                process.stdin.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
                process.stdin.flush()
                line = process.stdout.readline(limit + 1)
                if not line:
                    if not watchdog.is_alive():
                        raise ValueError("Analysis timed out. Use a shorter range or a larger stride.")
                    diagnostic = process.stderr.read(4096).strip().splitlines()
                    cause = next((line for line in diagnostic if "Error:" in line), "Check the Node.js runtime.")
                    raise ValueError(f"Analysis stopped. {cause[:240]}")
                if len(line.encode("utf-8")) > limit:
                    raise ValueError("Response too large. Reduce limit or the number of requested fields.")
                request = json.loads(line)
                if "result" in request:
                    if not streaming:
                        yield request["result"]
                    return
                if "error" in request:
                    raise ValueError(request["error"])
                if streaming and request.get("name") == "script-record":
                    yield request["args"]
                    payload = {"id": request["id"], "data": {}}
                else:
                    payload = {"id": request["id"], "data": read_part(paths, request)}
        finally:
            watchdog.cancel()
            if process.poll() is None:
                process.terminate()


def analyze_path(args: dict[str, Any]) -> dict[str, Any]:
    """A direct query never shares viewer handles or changes the displayed frame."""
    paths = StructurePaths()
    job = {"file": resolve_file(paths, args["path"], args.get("companions")), "args": args}
    reference = args.get("analysis", {}).get("referencePath")
    if reference:
        job["reference"] = resolve_file(paths, reference)
    return process_query(job, paths)
