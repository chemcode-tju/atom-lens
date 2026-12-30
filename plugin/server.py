"""Shared MCP server for Atom Lens, Codex and Antigravity."""

# Configuration
resource_uri = "ui://structure-viewer/editor.html"

from pathlib import Path
from typing import Any
import base64
import json
import os
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cp2k_cell import attach_cell
from trajectory import read_frames
from gzip_trajectory import gzip_extensions
from md_import import import_selected
from snapshot import save_snapshot, snapshot_context
from local_export import online_receivers, prepare_local_snapshot, snapshot_save_status
from path_access import StructurePaths
from structure_discovery import open_selection
from trajectory_link import create_link, resolve_link
from media_export import MediaExports
import viewer_schema
from viewer_sessions import ViewerSessions
import desktop_link

media_exports = MediaExports()

selected_paths = StructurePaths()
viewer_sessions = ViewerSessions(selected_paths)

plugin_root = Path(__file__).resolve().parent
manifest = plugin_root / ".codex-plugin/plugin.json"
if not manifest.is_file():
    manifest = plugin_root.parent / "plugin.json"
plugin_version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
antigravity_client = (os.environ.get("ATOM_LENS_CLIENT") == "antigravity"
                      or (plugin_root.parent / ".atom-lens-antigravity").is_file())
antigravity_ui = "com.google.antigravity/ui"
path_only = (os.environ.get("ATOM_LENS_CLIENT") == "deepseek"
             or (plugin_root.parent / ".atom-lens-deepseek").is_file())
receiver_fields = {"receiver": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                   "session": {"type": "string", "pattern": "^[0-9a-f]{32}$"}}


def localization_js() -> str:
    return (plugin_root / "web/i18n.js").read_text(encoding="utf-8").replace(
        "/*__LOCALES__*/{}", (plugin_root / "web/locales.json").read_text(encoding="utf-8"))


def widget_html() -> str:
    """Inline all assets: no CDN, HTTP server or filesystem access in the UI."""
    html = (plugin_root / "web/index.html").read_text(encoding="utf-8")
    # Expand only the template. Rescanning the growing document for every
    # script copies the renderer and the locale catalog dozens of times.
    assets: dict[str, str] = {}
    for placeholder, filename in [
        ("/*__THEME_JS__*/", "theme.js"),
        ("/*__THEME_CSS__*/", "theme.css"),
        ("/*__SHELL_THEME__*/", "shell-theme.css"),
        ("/*__CHOICES_CSS__*/", "choices.css"),
        ("/*__ANALYSIS_CSS__*/", "analysis.css"),
        ("/*__WORKBENCH_CSS__*/", "workbench.css"),
        ("<!--__WORKBENCH__-->", "workbench.html"),
        ("/*__CHOICES_JS__*/", "choices.mjs"),
        ("<!--__ICON_SPRITE__-->", "ui-icons.svg"),
        ("/*__LAMMPS__*/", "lammps-metadata.js"),
        ("/*__MD__*/", "md-stream.js"),
        ("/*__XTC_DECODER__*/", "vendor/xtc-decoder.js"),
        ("/*__XTC__*/", "xtc.js"),
        ("/*__PAIRED__*/", "paired.js"),
        ("/*__PROTEIN__*/", "protein.js"),
        ("/*__GZIP_FILE__*/", "gzip-file.js"),
        ("/*__LINKED_DATA__*/", "linked-data.js"),
        ("/*__IMPORT__*/", "import.js"),
        ("/*__HOST_FILES__*/", "host-files.js"),
        ("/*__METRIC_PANEL__*/", "metric-panel.js"),
        ("/*__VOLUME_PANEL__*/", "volume-panel.js"),
        ("/*__ENERGY_VIEW__*/", "energy-view.js"),
        ("/*__LINKED_PLOTS__*/", "linked-plots.js"),
        ("/*__ANALYSIS__*/", "analysis.js"),
        ("/*__STYLE__*/", "style.css"),
        ("/*__I18N__*/", "i18n.js"),
        ("/*__3DMOL__*/", "vendor/3Dmol-min.js"),
        ("/*__PARSER__*/", "parser.js"),
        ("/*__APPEARANCE__*/", "appearance.js"),
        ("/*__GEOMETRY__*/", "geometry.js"),
        ("/*__SPATIAL__*/", "spatial.js"),
        ("/*__METRICS__*/", "metrics.js"),
        ("/*__WATER_IONS__*/", "water-ions.js"),
        ("/*__SOLVENT__*/", "solvent.js"),
        ("/*__ASE_TRAJ__*/", "ase-traj.js"),
        ("/*__VASP_STREAM__*/", "vasp-stream.js"),
        ("/*__TRAJECTORY_STORE__*/", "trajectory-store.js"),
        ("/*__DENSITY__*/", "density.js"),
        ("/*__ISOSURFACE__*/", "isosurface.js"),
        ("/*__SNAPSHOT__*/", "snapshot.js"),
        ("/*__SELECTION__*/", "selection.js"),
        ("/*__CONTEXT__*/", "context.js"),
        ("/*__PROTEIN_BONDS__*/", "protein-bonds.js"),
        ("/*__TOPOLOGY__*/", "topology.js"),
        ("/*__FIELDS__*/", "fields.js"),
        ("/*__LAYERS__*/", "layers.js"),
        ("/*__SASA__*/", "sasa.js"),
        ("/*__SURFACE_MESH__*/", "surface-mesh.js"),
        ("/*__PATHS__*/", "paths.js"),
        ("/*__COORDINATION_EVENTS__*/", "coordination-events.js"),
        ("/*__SERIES__*/", "series.js"),
        ("/*__FIELD_RENDER__*/", "field-render.js"),
        ("/*__LAB_CHARTS__*/", "lab-charts.js"),
        ("/*__MOTION_SURFACE__*/", "motion-surface.js"),
        ("/*__WORKBENCH_JS__*/", "workbench.js"),
        ("/*__QUERY__*/", "structure-query.js"),
        ("/*__VIEWER_SYNC__*/", "viewer-sync.js"),
        ("/*__REPEAT__*/", "repeat.js"),
        ("/*__SCENE__*/", "scene.js"),
        ("/*__SCENE_CONTROLS__*/", "scene-controls.js"),
        ("/*__VIEWPORT__*/", "viewport.js"),
        ("/*__CONTROLS__*/", "controls.js"),
        ("/*__INSPECTOR__*/", "inspector.js"),
        ("/*__STRUCTURE_DOWNLOADS__*/", "structure-downloads.js"),
        ("/*__APP__*/", "app.js"),
        ("/*__ANIMATION__*/", "animation.js"),
        ("/*__STRUCTURE_EXPORT__*/", "structure-export.js"),
    ]:
        asset = localization_js() if filename == "i18n.js" else (plugin_root / "web" / filename).read_text(encoding="utf-8")
        if filename == "ui-icons.svg":
            asset = asset.replace("<svg ", '<svg aria-hidden="true" style="display:none" ', 1)
        if filename == "choices.css":
            strip = (plugin_root / "web/lighting-previews.png").read_bytes()
            asset = asset.replace("lighting-previews.png", "data:image/png;base64," + base64.b64encode(strip).decode("ascii"))
        if filename == "app.js":
            asset = asset.replace("__ATOM_LENS_VERSION__", plugin_version)
        if filename == "vendor/3Dmol-min.js":
            from renderer_adapter import resize_safe_renderer, lighting_renderer, transparent_renderer, periodic_renderer
            asset = periodic_renderer(transparent_renderer(lighting_renderer(resize_safe_renderer(asset))))
        assets[placeholder] = asset.replace("</script", "<\\/script")
    return re.sub(r"/\*__[A-Z0-9_]+__\*/|<!--__[A-Z0-9_]+__-->", lambda match: assets[match[0]], html)


def tool_descriptor() -> dict[str, Any]:
    return {
        "name": "open_structure", "title": "Atom Lens",
        "description": "Native read-only file viewer for atomic structures and trajectories.",
        "inputSchema": {
            "type": "object", "properties": {"file": {
                "type": "object", "properties": {
                    "name": {"type": "string"}, "resourceUri": {"type": "string"}},
                "required": ["name", "resourceUri"]}}, "required": ["file"]},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "_meta": {
            "ui": {"resourceUri": resource_uri, "visibility": ["app"]},
            antigravity_ui: {"entrypoints": [{"type": "file", "title": "Atom Lens", "extensions": [
                ".extxyz", ".xyz", ".traj", ".vasp", ".gro", ".lammpstrj", ".dump", ".lmp", ".lammps",
                ".pdb", ".cif", ".mmcif", ".chg", ".chgcar", ".chgdiff", ".parchg", ".locpot", ".elfcar",
                *gzip_extensions]}]},
            "openai/ui": {"entrypoints": [{"type": "file", "extensions": [
                ".extxyz", ".xyz", ".traj", ".vasp", ".gro", ".lammpstrj", ".dump", ".data", ".lmp", ".lammps", ".pdb", ".cif", ".mmcif", ".svtraj", ".trr", ".xtc",
                ".chg", ".chgcar", ".chgdiff", ".parchg", ".locpot", ".elfcar", *gzip_extensions]}]},
        },
    }


def path_request(method: str, params: dict[str, Any]) -> dict[str, Any]:
    """A client without MCP Apps gets direct queries only, including at the dispatch boundary."""
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "atom_lens", "version": plugin_version},
                "instructions": "Use absolute file paths on this computer. Atom and frame indices start at 1."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": viewer_schema.path_tools()}
    if method == "tools/call" and params.get("name") in {"inspect_structure", "analyze_structure"}:
        args = params.get("arguments")
        if (not isinstance(args, dict) or not isinstance(args.get("path"), str)
                or not Path(args["path"]).is_absolute() or {"session", "show", "expectedRevision"}.intersection(args)):
            raise ValueError("Supply an absolute path on the host running DeepSeek Harness.")
        return viewer_sessions.call(params["name"], args)
    raise ValueError("Only direct structure inspection and analysis are available in DeepSeek Harness.")


def dispatch(method: str, params: dict[str, Any]) -> dict[str, Any]:
    """Serve the UI, bounded structure reads, and explicit snapshot exports."""
    if path_only:
        return path_request(method, params)
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-11-25"),
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "structure-viewer", "version": plugin_version},
                "instructions": (
                    "For numeric results use inspect_structure or analyze_structure with an absolute path. "
                    "For interactive work use the session from open_structure_path. "
                    "Inspect field names and units before mapping. Atom and frame numbers start at 1. "
                    "Use control_structure for scene edits and render_structure for a PNG. "
                    "Poll get_structure_state with session and ticket until applied or failed. "
                    "Queued commands have not yet run. Inspect indexComplete and result pagination. "
                    "Opening an export dialog does not save a file."
                )}
    if method in {"ping", "resources/subscribe", "resources/unsubscribe"}:
        return {}
    if method == "tools/list":
        return {"tools": [tool_descriptor(), {
            "name": "structure_media_export", "title": "Export structure images and animations",
            "description": "User-requested chunked PNG/JPEG/PDF and GIF/MOV/MP4 export, with native Mac or server saving.",
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
                "language": {"type": "string", "enum": ["zh-CN", "en"]},
                "action": {"type": "string", "enum": ["begin", "append", "finish", "status", "save", "download", "cancel"]},
                "id": {"type": "string"}, "kind": {"type": "string", "enum": ["image", "animation"]},
                "name": {"type": "string"}, "fps": {"type": "number", "exclusiveMinimum": 0},
                "chunk": {"type": "integer", "minimum": 0}, "data": {"type": "string"}, "last": {"type": "boolean"},
                **receiver_fields, "destination": {"type": "string", "enum": ["native", "server", "helper"]},
                "directory": {"type": "string"}, "token": {"type": "string"}}, "required": ["action"]},
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": "open_structure_path", "title": "Atom Lens",
            "description": "Open a structure file OR a calculation directory directly in the sidebar. Prefer passing the user's directory: automatically identifies trajectories and matching LAMMPS data/input metadata, CP2K XYZ + CELL, GRO + TOP, and TRR/XTC + TPR (XTC can also use GRO or a matching PDB). Opens .lammpstrj.gz, .dump.gz, .xyz.gz and .extxyz.gz directly, without extracting a full copy. Supports protein PDB/mmCIF, VASP charge, potential and ELF grids, coordination and RMSD/RMSF views. Uses bounded reads, including nearby LAMMPS metadata for continuation runs. If several datasets match, the viewer offers a choice. Optional companions override automatic pairing. Accepts absolute paths or ~/. Omit path to open the browser. Returns a session for control_structure, analyze_structure and render_structure. An optional initial scene is queued until the widget opens.",
            "inputSchema": {"type": "object", "additionalProperties": False,
                            "properties": {"path": {"type": "string"}, "companions": {"type":"array","items":{"type":"string"},"maxItems":31},
                                           "scene": viewer_schema.scene}},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"resourceUri": resource_uri, "visibility": ["app", "model"]},
                      antigravity_ui: {"entrypoints": [
                          {"type": "aux_pane", "title": "Atom Lens", "tabKey": "resourceUri"},
                          {"type": "global", "title": "Atom Lens"}]},
                      "openai/ui": {"entrypoints": [{"type": "thread"}]}},
        }, {
            "name": "create_lammps_link", "title": "Create a clickable LAMMPS trajectory link",
            "description": "Only when the user explicitly wants a reusable manifest file on disk (for ordinary multi-file viewing call open_structure_path directly), pass the absolute dump path and explicit data/input/log files from the same run and directory on this host. Creates a small reusable .svtraj beside the dump, without copying or rewriting trajectories. Return its absolute path as a Markdown file link in this host’s chat.",
            "inputSchema": {"type": "object", "additionalProperties": False, "required": ["path", "companions"],
                            "properties": {"path": {"type": "string"}, "companions": {"type": "array", "maxItems": 31, "items": {"type": "string"}}}},
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
        }, {
            "name": "resolve_lammps_link", "title": "Read selected trajectory link",
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"token": {"type": "string"}}},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": "structure_import", "title": "Read scientific structure",
            "inputSchema": {"type":"object","additionalProperties":False,"required":["action"],"properties":{
                "action":{"enum":["stat","range","frames","convert","topology","original"]},"token":{"type":"string"},
                "openedVersion":{"type":"string"},
                "version":{"type":"string"},"offset":{"type":"integer","minimum":0},"length":{"type":"integer","minimum":0,"maximum":1048576},
                "indexOnly":{"type":"boolean"},"frameLimit":{"type":"integer","minimum":1,"maximum":4096},"format":{"type":"string"},"text":{"type":"string"},
                "elements":{"type":"array","items":{"type":"string"}},"units":{"type":"string"},"atomStyle":{"type":"string"},"files":{"type":"array","maxItems":32,"items":{"type":"object","required":["name","data"],"properties":{"name":{"type":"string"},"data":{"type":"string"}}}}}},
            "annotations":{"readOnlyHint":True,"openWorldHint":False},"_meta":{"ui":{"visibility":["app"]}},
        }, {
            "name": "read_structure_source", "title": "Read selected VASP structure",
            "description": "Read the structure already selected through the path browser.",
            "inputSchema": {"type": "object", "additionalProperties": False,
                            "properties": {"token": {"type": "string"}}, "required": ["token"]},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": "read_trajectory_frames", "title": "Read trajectory frames",
            "description": "Read a bounded batch of complete XYZ, ASE or VASP trajectory frames from the host-selected file.",
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
                "token": {"type": "string"},
                "cellToken": {"type": "string"}, "cellVersion": {"type": "string"},
                "offset": {"type": "integer", "minimum": 0},
                "frameLimit": {"type": "integer", "minimum": 1, "maximum": 4096},
                "indexOnly": {"type": "boolean"}, "headerOffset": {"type":"integer","minimum":0},
                "version": {"type": "string"}}},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": "snapshot_save_status", "title": "Mac snapshot save status",
            "inputSchema": {"type": "object", "additionalProperties": False,
                            "properties": {"id": {"type": "string"}, **receiver_fields}, "required": ["id", "receiver", "session"]},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": "prepare_local_snapshot", "title": "Prepare Mac snapshot save",
            "description": "Stage a user-requested image for the installed Mac snapshot saver to retrieve over SSH.",
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {**receiver_fields, "language": {"type": "string", "enum": ["zh-CN", "en"]},
                            "name": {"type": "string"}, "data": {"type": "string"}}, "required": ["name", "data", "receiver", "session"]},
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": "snapshot_context", "title": "Snapshot destinations",
            "description": "Identify the plugin host and the opened structure directory for snapshot saving.",
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"token": {"type": "string"}}},
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, {
            "name": "save_structure_snapshot", "title": "Save structure snapshot",
            "description": "Save a user-requested PNG/JPEG/PDF in a chosen directory; use the native macOS folder chooser locally. Never overwrite existing files.",
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
                "token": {"type": "string"}, "destination": {"type": "string", "enum": ["native", "server"]}, "directory": {"type": "string"}, "name": {"type": "string"}, "data": {"type": "string"}}, "required": ["name", "data"]},
            "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
            "_meta": {"ui": {"visibility": ["app"]}},
        }, *viewer_schema.tools, *([] if antigravity_client else [desktop_link.list_tool]), viewer_schema.sync_tool]}
    if method == "resources/list":
        return {"resources": [{"uri": resource_uri, "name": "Atom Lens",
                               "mimeType": "text/html;profile=mcp-app"}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read" and params.get("uri") == resource_uri:
        return {"contents": [{"uri": resource_uri, "mimeType": "text/html;profile=mcp-app",
                              "text": widget_html(), "_meta": {"ui": {
                                  "prefersBorder": False,
                                  "csp": {"connectDomains": [], "resourceDomains": []}}}}]}
    if not antigravity_client and method == "tools/call" and params.get("name") == "list_shared_structures":
        result = desktop_link.shared_list(params.get("arguments", {}))
        # A read-only health check must report the code executing inside this conversation.
        result["structuredContent"]["runtimeVersion"] = plugin_version
        return result
    if method == "tools/call" and (params.get("name") in viewer_schema.by_name or params.get("name") == "structure_session_sync"):
        args = params.get("arguments", {})
        if isinstance(args, dict) and str(args.get("session", "")).startswith(desktop_link.prefix):
            if antigravity_client:
                raise ValueError("This tab was shared with Codex only.")
            return desktop_link.exchange(desktop_link.directory(), params["name"], args)
        return viewer_sessions.call(params["name"], args)
    if method == "tools/call" and params.get("name") == "open_structure":
        file = params.get("arguments", {}).get("file", {})
        if not isinstance(file.get("name"), str) or not isinstance(file.get("resourceUri"), str):
            raise ValueError("A host-provided file name and resource URI are required.")
        return {"content": [{"type": "text", "text": f"Opening {file['name']}"}],
                "structuredContent": {"file": file}}
    if method == "tools/call" and params.get("name") == "open_structure_path":
        args = params.get("arguments", {})
        companions = args.get("companions", [])
        if not isinstance(companions,list) or len(companions)>31:
            raise ValueError("请选择 1–32 个结构及配套文件")
        result = open_selection(selected_paths, args.get("path"), companions)
        info = viewer_sessions.create(args.get("scene"))
        result.update(info)
        return {"content": [{"type": "text", "text": f"Atom Lens on {result['host']} · {json.dumps(info)}"}],
                "structuredContent": result}
    if method == "tools/call" and params.get("name") == "create_lammps_link":
        args = params["arguments"]
        result = create_link(args["path"], args["companions"])
        return {"structuredContent": result, "content": [{"type": "text", "text": result["path"]}]}
    if method == "tools/call" and params.get("name") == "resolve_lammps_link":
        result = resolve_link(selected_paths, selected_paths.bind(params))
        return {"structuredContent": result, "content": [{"type": "text", "text": "Opened trajectory link"}]}
    if method == "tools/call" and params.get("name") == "structure_import":
        result = import_selected(selected_paths.bind(params))
        return {"content":[{"type":"text","text":"Read selected structure"}],"structuredContent":result}
    if method == "tools/call" and params.get("name") == "read_structure_source":
        result = selected_paths.read_source(params)
        return {"content": [{"type": "text", "text": "Read selected structure"}], "structuredContent": result}
    if method == "tools/call" and params.get("name") == "read_trajectory_frames":
        batch = read_frames(selected_paths.bind(params))
        args = params.get("arguments", {})
        if "cellToken" in args:
            cell = selected_paths.bind({"arguments": {"token": args["cellToken"]}})
            attach_cell(batch, Path(cell["_meta"]["openai/resource"]["path"]), args.get("cellVersion"))
        return {"content": [{"type": "text", "text": f"Read {batch.get('frameCount', 0)} frames"}],
                "structuredContent": batch}
    if method == "tools/call" and params.get("name") == "structure_media_export":
        arguments = params.get("arguments", {})
        action = arguments.get("action")
        if action not in {"begin", "append", "finish", "status", "save", "download", "cancel"}:
            raise ValueError("未知导出操作")
        result = media_exports.save(selected_paths.bind(params)) if action == "save" else getattr(media_exports, action)(arguments)
        return {"content": [], "structuredContent": result}
    if method == "tools/call" and params.get("name") == "snapshot_save_status":
        result = snapshot_save_status(params.get("arguments", {}))
        return {"content": [{"type": "text", "text": json.dumps(result)}], "structuredContent": result}
    if method == "tools/call" and params.get("name") == "prepare_local_snapshot":
        result = prepare_local_snapshot(params.get("arguments", {}))
        return {"content": [], "structuredContent": result}
    if method == "tools/call" and params.get("name") == "snapshot_context":
        result = snapshot_context(selected_paths.bind(params))
        if not result["nativePicker"]:
            try:
                result["receivers"] = online_receivers()
            except (OSError, ValueError):
                result.update(receivers=[], receiverError="无法安全读取在线 Mac 列表")
        return {"content": [], "structuredContent": result}
    if method == "tools/call" and params.get("name") == "save_structure_snapshot":
        result = save_snapshot(selected_paths.bind(params))
        return {"content": [{"type": "text", "text": "Cancelled" if result.get("cancelled") else f"Saved {result['path']}"}], "structuredContent": result}
    raise ValueError(f"Unsupported method or resource: {method}")


def main() -> None:
    """MCP STDIO uses one UTF-8 JSON-RPC message per line; stdout is protocol only."""
    from live_runtime import managed_lines

    interactive = True
    for line in managed_lines(plugin_root.parent, lambda: bool(media_exports.jobs)):
        request: dict[str, Any] = {}
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            method = request["method"]
            params = request.get("params") or {}
            if method == "initialize" and antigravity_client:
                extensions = (params.get("capabilities") or {}).get("extensions") or {}
                interactive = "io.modelcontextprotocol/ui" in extensions or antigravity_ui in extensions
            result = dispatch(method, params)
            if not interactive and method == "tools/list":
                # The CLI does not honor app-only visibility. Hide IPC and host-only file tools.
                result["tools"] = [item for item in result["tools"]
                                   if "model" in item.get("_meta", {}).get("ui", {}).get("visibility", ["model"])]
            response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
        except Exception as error:
            response = {"jsonrpc": "2.0", "id": request.get("id"),
                        "error": {"code": -32602, "message": str(error)}}
        print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
