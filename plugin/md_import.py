"""Versioned reads for MD trajectories and file-picker imports on the plugin host."""
from __future__ import annotations

import base64
from contextlib import nullcontext
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
from pathlib import Path
from itertools import islice
from typing import Any, BinaryIO

from trajectory import file_version, incomplete_row, unfinished_number
from file_snapshot import IncompleteFrame, binary_read_flags, is_snapshot, open_snapshot
from gzip_trajectory import GzipIndex
from xtc_index import read_xtc_index

hidden_console = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def compressed_rows(stream: BinaryIO, count: int, frame: bytearray | None) -> None:
    """Skip rows in buffered blocks, retaining the requested frame on the first pass."""
    start = stream.tell()
    while count:
        block = stream.peek(1)
        if not block:
            raise IncompleteFrame("轨迹末尾存在不完整帧")
        rows = block.count(b"\n")
        length = len(block)
        if rows >= count:
            # Leave the next frame in the buffer, including any partial header.
            length -= len(block.split(b"\n", count)[-1])
            rows = count
        # One frame must fit the existing 64 MiB desktop RPC response.
        # Do not accumulate a corrupt unterminated atom row without bound.
        if stream.tell() + length - start > 60 * 1048576:
            raise ValueError("LAMMPS dump 单帧过大，无法分帧读取。")
        data = stream.read(length)
        if frame is not None:
            frame.extend(data)
        count -= rows


def read_md_index(stream: BinaryIO, fmt: str, offset: int, index_only: bool, frozen: bool = False,
                  frame_limit: int = 64, compressed: GzipIndex | None = None) -> dict[str, Any]:
    """Walk frame boundaries on the data host. Only requested frames cross MCP."""
    if fmt == "xtc":
        return read_xtc_index(stream, offset, index_only, frozen, frame_limit)
    if fmt == "trr":
        return read_trr_index(stream, offset, frozen, frame_limit)
    if type(frame_limit) is not int or not 1 <= frame_limit <= 4096:
        raise ValueError("无效轨迹索引批次大小")
    offsets: list[int] = []
    # Seeking to the end of a gzip stream would decompress the entire file.
    end = None if compressed else stream.seek(0, 2)
    stream.seek(offset)
    text = ""

    def at_end() -> bool:
        return not stream.peek(1) if end is None else stream.tell() == end

    def required() -> bytes:
        row = stream.readline(1048577) if compressed else stream.readline()
        if compressed and len(row) > 1048576:
            raise ValueError("LAMMPS dump 帧头过长。")
        if not row or (frozen and not row.endswith(b"\n")):
            raise IncompleteFrame("轨迹末尾存在不完整帧")
        if frame is not None:
            frame.extend(row)
        return row

    def item(prefix: bytes) -> bytes:
        row = required().strip()
        if not row.startswith(prefix):
            raise ValueError(f"LAMMPS dump 缺少 {prefix.decode()}")
        return row

    while not at_end():
        start = stream.tell()
        frame = bytearray() if compressed and not index_only else None
        try:
            title = required().strip()
            if not title and fmt != "gromacs":
                continue
            if fmt == "gromacs":
                count_line = required()
                count = int(count_line)
            elif fmt == "lammps-dump-text":
                while title in (b"ITEM: UNITS", b"ITEM: TIME"):
                    required()
                    title = required().strip()
                if title != b"ITEM: TIMESTEP":
                    raise ValueError("仅支持 LAMMPS atom/custom 文本 dump")
                required()
                label = required().strip()
                while label in (b"ITEM: UNITS", b"ITEM: TIME"):
                    required()
                    label = required().strip()
                if label != b"ITEM: NUMBER OF ATOMS":
                    raise ValueError("dump 缺少 NUMBER OF ATOMS")
                count = int(required())
                item(b"ITEM: BOX BOUNDS")
                for _ in range(3):
                    required()
                columns = item(b"ITEM: ATOMS ").split()[2:]
            else:
                raise ValueError("Unsupported MD format")
            if not 1 <= count <= 1000000:
                raise ValueError("每帧原子数必须为 1–1000000")
            rows = count + (fmt == "gromacs")
            if compressed:
                # Leave the last atom for the same boundary check as plain dumps.
                compressed_rows(stream, rows - 1, frame)
                last = stream.readline(1048577)
                if len(last) > 1048576:
                    raise ValueError("LAMMPS dump 单帧过大，无法分帧读取。")
                if frame is not None:
                    frame.extend(last)
            else:
                # BufferedReader's iterator skips coordinate lines in C.
                last = next(islice(stream, rows - 1, rows), b"")
            if not last or (frozen and not last.endswith(b"\n") and
                            (fmt == "gromacs" or (compressed and compressed.unfinished))):
                raise IncompleteFrame("轨迹末尾存在不完整帧")
            if fmt == "lammps-dump-text":
                values = last.split()
                if len(values) > len(columns) or last.lstrip().startswith(b"ITEM:"):
                    raise ValueError("LAMMPS dump 原子列数不一致")
                if len(values) < len(columns) or (columns[-1] not in (b"element", b"typelabel")
                                                   and unfinished_number(values[-1])):
                    incomplete_row(stream, "LAMMPS dump 原子列数不一致")
        except IncompleteFrame:
            if not frozen:
                raise
            return dict(offsets=offsets, nextOffset=stream.tell(), eof=True, text=text, incompleteTail=True)
        offsets.append(start)
        if not index_only:
            if frame is not None:
                text = frame.decode("utf-8")
            else:
                finish = stream.tell()
                stream.seek(start)
                text = stream.read(finish - start).decode("utf-8")
            break
        if len(offsets) >= frame_limit or stream.tell() - offset >= (2 if frame_limit <= 16 else 32) * 1048576:
            break
    return dict(offsets=offsets, nextOffset=stream.tell(), eof=at_end(), text=text)


def read_trr_index(stream: BinaryIO, offset: int, frozen: bool, frame_limit: int) -> dict[str, Any]:
    """Send only XDR header metadata and skip coordinate, velocity and force payloads."""
    if type(frame_limit) is not int or not 1 <= frame_limit <= 64:
        raise ValueError("无效 TRR 索引批次大小")
    end = stream.seek(0, 2)
    frames = []
    for _ in range(frame_limit):
        if offset == end:
            break
        stream.seek(offset)
        header = stream.read(84)
        if len(header) < 84:
            if not frozen:
                raise IncompleteFrame("TRR 帧头不完整")
            offset = end
            break
        if struct.unpack_from(">3i", header) != (1993, 13, 12) or header[12:24] != b"GMX_trn_file":
            raise ValueError(f"无效 TRR 帧头（字节 {offset}）")
        sizes = struct.unpack_from(">10i", header, 24)
        count, step = struct.unpack_from(">2i", header, 64)
        ir, energy, box, virial, pressure, top, sym, coords, velocity, force = sizes
        if not 1 <= count <= 1_000_000:
            raise ValueError("TRR 原子数无效或超过 1,000,000")
        width = box / 9 if box else (coords or velocity or force) / (count * 3)
        if (width not in (4, 8) or min(sizes) < 0 or any((ir, energy, top, sym))
                or any(size and size != 9 * width for size in (box, virial, pressure))
                or any(size and size != count * 3 * width for size in (coords, velocity, force))):
            raise ValueError("不支持的 TRR 数据块布局")
        width = int(width)
        start = offset + 76 + 2 * width
        offset = start + sum(sizes)
        if offset > end:
            if not frozen:
                raise IncompleteFrame("TRR 坐标帧不完整")
            offset = end
            break
        if coords:
            frames.append(dict(step=step, width=width, start=start, box=box,
                               coords=start + box + virial + pressure, n=count,
                               velocity=velocity, force=force))
    return dict(frames=frames, nextOffset=offset, eof=offset == end)


def _safe_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _safe_is_file(path: Path | str | None) -> bool:
    if not path:
        return False
    try:
        return Path(path).is_file()
    except OSError:
        return False


def _conda_env_roots() -> list[Path]:
    home = Path.home()
    roots = [Path(sys.prefix)]
    for base_name in ("miniconda3", "miniforge3", "anaconda3", "micromamba", "software/miniconda3", "software/miniforge3", ".conda"):
        base = home / base_name
        if _safe_is_dir(base):
            roots.append(base)
            envs_dir = base / "envs"
            if _safe_is_dir(envs_dir):
                try:
                    with os.scandir(envs_dir) as entries:
                        for index, entry in enumerate(entries):
                            if index >= 64:
                                break
                            if entry.is_dir():
                                roots.append(Path(entry.path))
                except OSError:
                    pass
    return list(dict.fromkeys(roots))


def ase_python_candidates() -> list[Path | str | None]:
    if sys.platform == "win32":
        envs = [
            Path(sys.prefix) / "envs/work",
            Path.home() / "miniconda3",
            Path.home() / "miniforge3",
            Path.home() / "anaconda3",
            Path.home() / "miniconda3/envs/work",
            Path.home() / "miniforge3/envs/work",
            Path.home() / "anaconda3/envs/work",
            Path.home() / ".conda/envs/work",
            Path.home() / "software/miniconda3/envs/work",
            *_conda_env_roots(),
        ]
        return [os.getenv("STRUCTURE_VIEWER_ASE_PYTHON"), sys.executable, shutil.which("python"),
                *(env / "python.exe" for env in envs)]
    return [os.getenv("STRUCTURE_VIEWER_ASE_PYTHON"), sys.executable,
            Path(sys.prefix) / "envs/work/bin/python",
            Path.home() / "miniconda3/envs/work/bin/python",
            Path.home() / ".conda/envs/work/bin/python",
            Path.home() / "software/miniconda3/envs/work/bin/python",
            *(env / "bin/python" for env in _conda_env_roots())]


def convert_static(args: dict[str, Any]) -> dict[str, str]:
    """Convert static LAMMPS data/CIF natively, falling back to ASE when needed."""
    if args.get("format") not in {"lammps-data", "proteindatabank", "cif"}:
        raise ValueError("Unsupported conversion format")
    if not isinstance(args.get("text"), str) or len(args["text"].encode()) > 32 * 1048576:
        raise ValueError("Static structure conversion requires a text file of at most 32 MiB")
    if args.get("format") in {"lammps-data", "cif"}:
        from static_convert import UnsupportedStaticFormat, convert
        try:
            return {"text": convert(args)}
        except UnsupportedStaticFormat:
            pass
    environment = {**os.environ, "PYTHONUTF8": "1"}
    for executable in dict.fromkeys(str(p) for p in ase_python_candidates() if _safe_is_file(p)):
        result = subprocess.run([executable, str(Path(__file__).with_name("ase_convert.py"))],
                                input=json.dumps(args), text=True, encoding="utf-8", errors="replace",
                                capture_output=True, timeout=120, env=environment, creationflags=hidden_console)
        if result.returncode == 42:
            continue
        if result.returncode:
            raise ValueError(result.stderr.strip() or "Structure conversion failed")
        return {"text": result.stdout}
    raise ValueError("CIF/PDB/LAMMPS data 需要 ASE。请设置 STRUCTURE_VIEWER_ASE_PYTHON 指向已安装 ASE 的 Python。")


def original_bytes(path: Path, args: dict[str, Any]) -> dict[str, Any]:
    """Freeze the selected *physical* file at download start, including gzip headers."""
    version = args.get("version")
    offset, length = args.get("offset", 0), args.get("length", 0)
    if (type(length) is not int or type(offset) is not int or not 0 <= length <= 1048576
            or offset < 0 or (version is None and (offset or length))
            or (version is not None and not is_snapshot(version))):
        raise ValueError("无效的导出分块")
    # Reject replacement between viewing and saving. Appends are fine. The
    # new version pins the byte count at transfer start, not at first frame.
    previous = args.get("openedVersion") if version is None else None
    if previous and not is_snapshot(previous) and previous != file_version(path.stat()):
        raise ValueError("文件会话已改变；请重新打开。")
    guard = open_snapshot(path, previous, original=True) if is_snapshot(previous) else nullcontext()
    with guard, open_snapshot(path, version, original=True) as (stream, snapshot):
        if offset > snapshot.size:
            raise ValueError("无效文件偏移。")
        stream.seek(offset)
        data = stream.read(length)
        return {"size": snapshot.size, "version": snapshot.version, "offset": offset,
                "data": base64.b64encode(data).decode("ascii"), "supported": True}


def import_selected(params: dict[str, Any]) -> dict[str, Any]:
    args = params["arguments"]
    action = args["action"]
    if action == "topology":
        from gmx_topology import topology_request
        return topology_request(params)
    if action == "convert" and "text" in args:
        return convert_static(args)
    path = params.get("_meta", {}).get("openai/resource", {}).get("path")
    if not isinstance(path, str) or not Path(path).is_absolute():
        return {"supported": False}
    if action == "original":
        return original_bytes(Path(path), args)
    if action == "stat" or is_snapshot(args.get("version")):
        with open_snapshot(Path(path), None if action == "stat" else args["version"],
                           indexing=args.get("indexOnly") is True) as (stream, snapshot):
            if action == "stat":
                return {"size": snapshot.size, "version": snapshot.version, "supported": True,
                        "frozen": True, "trrIndex": True,
                        **({"compression": "gzip"} if snapshot.gzip else {})}
            offset = args.get("offset", 0)
            snapshot.check_offset(offset)
            if action == "frames":
                if snapshot.gzip and args["format"] != "lammps-dump-text":
                    raise ValueError("gzip 轨迹请使用分帧读取。")
                result = read_md_index(stream, args["format"], offset, args.get("indexOnly", False),
                                       frozen=True, frame_limit=args.get("frameLimit", 64),
                                       compressed=snapshot.gzip)
                if snapshot.gzip and result["eof"] and snapshot.gzip.unfinished:
                    result["incompleteGzip"] = True
                return result
            if action == "range":
                length = args["length"]
                if type(length) is not int or not 0 <= length <= 1048576:
                    raise ValueError("Invalid chunk size")
                stream.seek(offset)
                return {"data": base64.b64encode(stream.read(length)).decode("ascii")}
            if action == "convert":
                if snapshot.gzip:
                    raise ValueError("gzip 轨迹请使用分帧读取。")
                if snapshot.size > 32 * 1048576:
                    raise ValueError("Static structure conversion is limited to 32 MiB")
                return convert_static({**args, "text": stream.read().decode("utf-8-sig")})
            raise ValueError("Unsupported import action")
    if Path(path).suffix.lower() == ".gz":
        raise ValueError("gzip 轨迹请使用分帧读取。")
    with os.fdopen(os.open(path, binary_read_flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("只能读取普通结构文件。")
        version = file_version(info)
        if action == "stat":
            return {"size": info.st_size, "version": version, "supported": True}
        if args.get("version") != version:
            raise ValueError("加载期间文件已改变；请重新打开，避免混合不同版本的帧。")
        offset = args.get("offset", 0)
        if type(offset) is not int or not 0 <= offset <= info.st_size:
            raise ValueError("无效文件偏移。")
        if action == "frames":
            result = read_md_index(stream, args["format"], offset, args.get("indexOnly", False), frame_limit=args.get("frameLimit", 64))
        elif action == "convert":
            if info.st_size > 32 * 1048576:
                raise ValueError("Static structure conversion is limited to 32 MiB")
            result = convert_static({**args, "text": stream.read().decode("utf-8-sig")})
        elif action == "range":
            length = args["length"]
            if type(length) is not int or not 0 <= length <= 1048576:
                raise ValueError("Invalid chunk size")
            stream.seek(offset)
            result = {"data": base64.b64encode(stream.read(length)).decode("ascii")}
        else:
            raise ValueError("Unsupported import action")
        if file_version(os.fstat(stream.fileno())) != version or file_version(os.stat(path)) != version:
            raise ValueError("读取期间文件已改变，请重新打开。")
        return result
