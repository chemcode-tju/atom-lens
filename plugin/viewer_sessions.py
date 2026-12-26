"""Bounded, in-memory command mailbox for mounted MCP Apps.

The stdio server never waits for an iframe while processing a command. A ticket
becomes applied only after the corresponding widget acknowledges the result.
"""
from __future__ import annotations

# Configuration
max_sessions = 32
max_tickets = 24
inactive_seconds = 3600
max_preview_bytes = 3_500_000

from collections import OrderedDict
from dataclasses import dataclass, field
from threading import RLock
from time import monotonic
from typing import Any
import base64
import json
import secrets

from analysis_service import analyze_path, resolve_file
from path_access import StructurePaths
from viewer_schema import by_name, validate

Data = dict[str, Any]


def reply(data: Data, image: str = "") -> Data:
    content = [{"type": "text", "text": json.dumps(data, ensure_ascii=False, allow_nan=False)}]
    if image:
        content.append({"type": "image", "mimeType": "image/png", "data": image})
    return {"structuredContent": data, "content": content}


def bounded(data: Any, maximum: int) -> None:
    if not isinstance(data, dict) or len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode()) > maximum:
        raise ValueError("Malformed or oversized viewer message.")


def check_args(name: str, args: Data) -> Data:
    """Validate the public input, then share one atom-selection representation across both hosts."""
    validate(args, by_name[name]["inputSchema"])
    if name in {"inspect_structure", "analyze_structure"}:
        if bool(args.get("path")) == bool(args.get("session")):
            raise ValueError("Supply exactly one path or session.")
        if args.get("companions") and "path" not in args:
            raise ValueError("Companions require a path.")
        if args.get("path") and ("expectedRevision" in args or args.get("show")):
            raise ValueError("A mounted session is required for a revision or live plot.")
    analysis = args.get("analysis", {})
    if analysis.get("kind") == "geometry" and "pairs" in analysis:
        if "selection" in args or len(analysis["pairs"]) != 1:
            raise ValueError("Geometry accepts one distance pair [[i,j]] or selection.indices for 2–4 atoms, never both.")
        analysis = analysis.copy()
        pair = analysis.pop("pairs")[0]
        if pair[0] == pair[1]:
            raise ValueError("A distance requires two different atom indices.")
        args = {**args, "selection": {"indices": pair}, "analysis": analysis}
    if "path" in args and "selected" in {analysis.get("scope"), analysis.get("align")} and "selection" not in args:
        raise ValueError("A selected group requires an explicit selection in a path query.")
    if analysis.get("kind") == "property" and not analysis.get("field"):
        raise ValueError("Property analysis requires a field.")
    if "filter" in analysis and analysis["kind"] != "property":
        raise ValueError("analysis.filter applies to a property series. Use selection.filter to select atoms.")
    if analysis.get("kind") == "property" and analysis["field"].startswith("@frame/"):
        if ("selection" in args or analysis.get("scope", "all") != "all"
                or any(key in analysis for key in ("filter", "op", "category"))):
            raise ValueError("A per-frame field already has one value per frame. Omit atom selection, filter and op.")
    if "category" in analysis and (analysis["kind"] != "property" or analysis.get("op", "count") != "count"):
        raise ValueError("Use category with a property count.")
    if "referencePath" in analysis and "reference" in analysis:
        raise ValueError("Supply a reference frame or a reference path.")
    if "pbcMode" in analysis and (analysis["kind"] not in {"rmsd", "rmsf"} or "periodic" in analysis):
        raise ValueError("Use pbcMode only for RMSD/F and omit periodic.")
    if "pairs" in analysis and analysis["kind"] != "alignment":
        raise ValueError("Use pairs for alignment or a single geometry distance.")
    if any(key in analysis for key in ("first", "last", "step")):
        if analysis["kind"] == "sasa":
            raise ValueError("Use frame for a single SASA calculation or sasaSeries for a frame range.")
        if analysis["kind"] not in {"property", "geometry", "trails", "rdf", "rmsd", "rmsf", "sasaSeries"}:
            raise ValueError(f"{analysis['kind']} uses one frame. Specify frame instead of a range.")
        if "last" in analysis and analysis.get("first", 1) > analysis["last"]:
            raise ValueError("analysis.first cannot exceed analysis.last.")
    if "coordinateSpace" in analysis:
        if analysis["kind"] != "section":
            raise ValueError("Use coordinateSpace only for sections.")
        if "path" in args and analysis["coordinateSpace"] == "display":
            raise ValueError("Display coordinates require a mounted viewer session.")
    scene = args.get("scene", {})
    if name == "control_structure" and not scene:
        raise ValueError("An empty scene patch has no effect.")
    for item in scene.get("overlays", []):
        if ("frame" in item) == ("path" in item):
            raise ValueError("Each reference needs a frame or path.")
    if any(scene.get(f"clear{layer.capitalize()}") and layer in scene for layer in ("section", "trails", "surface")):
        raise ValueError("Choose either set or clear for a layer.")
    if len(scene.get("camera", [])) == 9:
        raise ValueError("Use an 8- or 10-number camera returned by the viewer.")
    if "exportSettings" in scene:
        export = scene["exportSettings"]
        if "exportDialog" not in scene:
            raise ValueError("Specify exportDialog with exportSettings.")
        if scene["exportDialog"] == "image":
            if export.get("format", "png") not in {"png", "jpeg", "pdf"} or set(export) - {"format", "dpi", "legend", "crop", "transparent"}:
                raise ValueError("Use image export settings for an image dialog.")
        elif export.get("format", "mp4") not in {"mp4", "mov", "gif"} or set(export) & {"dpi", "crop", "transparent"}:
            raise ValueError("Use animation export settings for an animation dialog.")
    bounded(args, 262144)
    return args


def prepare(paths: StructurePaths, args: Data) -> Data:
    """Resolve only user-supplied paths. The app receives file capabilities."""
    data = {k: v for k, v in args.items() if k not in {"session", "expectedRevision"}}
    if "scene" in data and "overlays" in data["scene"]:
        refs = []
        for original in data["scene"]["overlays"]:
            item = original.copy()
            if "path" in item:
                item["file"] = resolve_file(paths, item.pop("path"))
            refs.append(item)
        data["scene"] = {**data["scene"], "overlays": refs}
    if "referencePath" in data.get("analysis", {}):
        spec = data["analysis"].copy()
        data["referenceFile"] = resolve_file(paths, spec.pop("referencePath"))
        data["analysis"] = spec
    return data


@dataclass
class Session:
    touched: float = field(default_factory=monotonic)
    client: str = ""
    revision: int = 0
    state: Data = field(default_factory=dict)
    jobs: OrderedDict[str, Data] = field(default_factory=OrderedDict)
    closed: bool = False
    preview: tuple[str, str] = ("", "")

    def enqueue(self, paths: StructurePaths, name: str, args: Data) -> Data:
        if self.closed:
            raise ValueError("The viewer was closed. Reopen the structure.")
        if args.get("expectedRevision", self.revision) != self.revision:
            raise ValueError(f"Viewer revision changed. Current revision: {self.revision}")
        while len(self.jobs) >= max_tickets:
            first = next(iter(self.jobs))
            if self.jobs[first]["status"] in {"queued", "running"}:
                raise ValueError("Viewer command queue is full. Wait for an acknowledgement.")
            del self.jobs[first]
        command = prepare(paths, args)
        ticket = secrets.token_urlsafe(12)
        self.jobs[ticket] = {"name": name, "args": command, "expected": args.get("expectedRevision"), "status": "queued"}
        return {"session": args["session"], "ticket": ticket, "status": "queued", "revision": self.revision}

    def acknowledge(self, ack: Data) -> None:
        if not isinstance(ack, dict) or not isinstance(ack.get("ticket"), str):
            raise ValueError("Malformed acknowledgement.")
        ticket = ack.get("ticket")
        job = self.jobs.get(ticket)
        if not job:
            raise ValueError("Unknown viewer ticket.")
        if job["status"] in {"applied", "failed"}:
            return  # Idempotent retry after a lost sync response.
        if job["status"] != "running":
            raise ValueError("Unexpected acknowledgement.")
        if "error" in ack:
            job.update(status="failed", error=str(ack["error"])[:1000])
        else:
            result = ack.get("result", {})
            bounded(result, 1048576)
            if job["name"] == "render_structure":
                data = ack.get("png", "")
                if not isinstance(data, str) or len(data) > max_preview_bytes * 4 // 3 + 4:
                    raise ValueError("Preview exceeds transfer limit.")
                raw = base64.b64decode(data, validate=True)
                if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) > max_preview_bytes:
                    raise ValueError("Invalid preview.")
                self.preview = (ticket, data)
            job.update(status="applied", result=result)
        job.pop("args", None)
        job["finishedRevision"] = self.revision

    def sync(self, args: Data) -> Data:
        client = args.get("client")
        if not isinstance(client, str) or not 8 <= len(client) <= 128 or self.closed:
            raise ValueError("Invalid or closed viewer.")
        if self.client and client != self.client:
            raise ValueError("Another viewer owns this session.")
        state = args.get("state")
        if state is not None:
            bounded(state, 196608)
        self.client = client
        self.touched = monotonic()
        if state is not None and state != self.state:
            self.state = state
            self.revision += 1
        if args.get("ack") is not None:
            self.acknowledge(args["ack"])
        result = {"revision": self.revision}
        if args.get("close") or self.state.get("error"):
            self.closed = True
            for job in self.jobs.values():
                if job["status"] in {"queued", "running"}:
                    job.update(status="failed", error=self.state.get("error") or "Viewer closed before acknowledgement.")
                    job.pop("args", None)
            self.preview = ("", "")
            return result
        if not self.state.get("ready"):
            return result
        for ticket, job in self.jobs.items():
            if job["status"] not in {"queued", "running"}:
                continue
            if job["status"] == "queued" and job["expected"] not in {None, self.revision}:
                job.update(status="failed", error="Viewer changed while the command was queued.")
                job.pop("args", None)
                continue
            # Redeliver an unacknowledged command only to its owner. The app
            # serializes calls and caches the ack until the next successful sync.
            job["status"] = "running"
            result["command"] = {"ticket": ticket, "name": job["name"], "args": job["args"]}
            break
        return result

    def report(self, session_id: str, ticket: str | None) -> Data:
        age = monotonic() - self.touched
        connection = "closed" if self.closed else "pending" if not self.client else "stale" if age > 20 else "connected"
        response = {"session": session_id, "connection": connection, "revision": self.revision,
                    "ageSeconds": round(age, 2), "state": self.state}
        image = ""
        if ticket is not None:
            job = self.jobs.get(ticket)
            if not job:
                raise ValueError("Unknown or expired ticket for this session.")
            response["ticket"] = ticket
            response.update({key: job[key] for key in ("status", "result", "error", "finishedRevision") if key in job})
            if job["name"] == "render_structure" and job["status"] == "applied":
                if self.preview[0] == ticket:
                    image = self.preview[1]
                else:
                    response["previewExpired"] = True
        return reply(response, image)


class ViewerSessions:
    def __init__(self, paths: StructurePaths) -> None:
        self.paths = paths
        self.store: OrderedDict[str, Session] = OrderedDict()
        self.lock = RLock()

    def prune(self) -> None:
        for key, session in list(self.store.items()):
            if monotonic() - session.touched > inactive_seconds:
                del self.store[key]

    def create(self, scene: Data | None = None, *, prefix: str = "") -> Data:
        with self.lock:
            self.prune()
            session_id = prefix + secrets.token_urlsafe(24)
            session = Session()
            info = {"session": session_id}
            if scene is not None:
                args = {"session": session_id, "scene": scene}
                check_args("control_structure", args)
                info.update(session.enqueue(self.paths, "control_structure", args))
            if len(self.store) >= max_sessions:
                expired = next((key for key, value in self.store.items() if value.closed), None)
                if not expired:
                    expired = next((key for key, value in self.store.items() if not value.client), None)
                if not expired:
                    raise ValueError("Viewer session limit reached. Close an existing viewer first.")
                del self.store[expired]
            self.store[session_id] = session
            return info

    def call(self, name: str, args: Data) -> Data:
        if not isinstance(args, dict):
            raise ValueError("Expected object arguments.")
        if name != "structure_session_sync":
            args = check_args(name, args)
            if args.get("path"):
                return reply(analyze_path(args))
        with self.lock:
            self.prune()
            key = args.get("session")
            if not isinstance(key, str) or key not in self.store:
                raise ValueError("Unknown or expired viewer session. Reopen with open_structure_path.")
            session = self.store[key]
            self.store.move_to_end(key)
            if name == "structure_session_sync":
                return {"content": [], "structuredContent": session.sync(args)}
            if name == "get_structure_state":
                return session.report(key, args.get("ticket"))
            return reply(session.enqueue(self.paths, name, args))
