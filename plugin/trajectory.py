"""Progressive structure reads from the file selected by the native host."""

from __future__ import annotations

from itertools import repeat
from pathlib import Path
from typing import Any, BinaryIO
import hashlib
import os
import re
import stat
from ase_trajectory import read_batch
from vasp_trajectory import read_vasp_batch
from file_snapshot import IncompleteFrame, content_stamp, is_snapshot, open_snapshot
from gzip_trajectory import GzipIndex, trajectory_suffix


def is_trajectory_index(method: str, params: dict[str, Any]) -> bool:
    """Identify read-only index requests that can run beside foreground reads."""
    if method != "tools/call" or not isinstance(params, dict):
        return False
    arguments = params.get("arguments")
    if not isinstance(arguments, dict) or arguments.get("indexOnly") is not True:
        return False
    name = params.get("name")
    return name == "read_trajectory_frames" or (name == "structure_import" and arguments.get("action") == "frames")


def file_version(info: Any) -> str:
    """Detect replacement, truncation and in-place writes between requests."""
    signature = (info.st_dev, info.st_ino, info.st_size, *content_stamp(info))
    return hashlib.sha256(repr(signature).encode()).hexdigest()


def read_line(stream: BinaryIO, remaining: int) -> bytes:
    line = stream.readline(remaining + 1)
    if len(line) > remaining:
        raise ValueError("单帧超过 8 MiB 分段预览上限，请使用完整文件模式。")
    return line


_attributes = re.compile(rb"""(?:^|[^\w.-])([A-Za-z_][\w.-]*)\s*=\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\{[^}]*\}|\[[^\]]*\]|\S+)""")
_tokens = re.compile(rb""""(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\S+""")
_partial_number = re.compile(rb"[+-]|[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eEdD][+-]?")


def unfinished_number(value: bytes) -> bool:
    """Detect a writer stopped after the sign or inside an exponent."""
    return value.endswith((b"+", b"-", b"e", b"E", b"d", b"D")) and _partial_number.fullmatch(value) is not None


def incomplete_row(stream: BinaryIO, error: str) -> None:
    """Retain a partial last frame, but surface a broken row before other data."""
    for _ in range(128):
        extra = stream.read(65536)
        if not extra:
            raise IncompleteFrame("轨迹末尾存在不完整帧")
        if extra.strip():
            raise ValueError(error)
    raise ValueError(error)


def xyz_shape(header: bytes) -> tuple[int, bool]:
    """Read only the row width and final column type. The renderer validates the full schema."""
    if b"roperties" in header:
        for attribute in _attributes.finditer(header):
            if attribute[1] not in (b"Properties", b"properties"):
                continue
            value = attribute[2]
            fields = (value[1:-1] if value[:1] in b"\"'[{" else value).split(b":")
            widths = fields[2::3]
            if not widths or len(fields) % 3 or any(not w.isdigit() or len(w) > 8 or not int(w) for w in widths):
                break
            return sum(map(int, widths)), fields[-2].upper() in (b"R", b"I")
    return 4, True


def short_xyz_row(row: bytes, width: int, numeric_end: bool, final: bool) -> bool:
    """A quoted site name is one column. An unfinished exponent is not a numeric value."""
    if 34 in row or 39 in row:  # double or single quote
        tokens = _tokens.findall(row)
    else:
        tokens = row.split(None, width)
    return len(tokens) < width or (final and numeric_end and len(tokens) == width and unfinished_number(tokens[-1]))


def first_short_row(atoms: list[bytes], header: bytes, quoted: bool) -> int | None:
    """Return the first incomplete atom row, keeping the common bulk scan in C."""
    width, numeric_end = xyz_shape(header)
    if not quoted:
        columns = map(bytes.split, atoms, repeat(None), repeat(width - 1))
        if min(map(len, columns)) >= width:
            if numeric_end and short_xyz_row(atoms[-1], width, True, True):
                return len(atoms) - 1
            return None
    for index, row in enumerate(atoms):
        if short_xyz_row(row, width, numeric_end, index == len(atoms) - 1):
            return index
    return None


def xyz_window(stream: BinaryIO, remaining: int | None, limit: int) -> bytes:
    """Size a bounded index read from one complete frame, without guessing its layout."""
    maximum = min(8 * 1048576, remaining) if remaining is not None else 8 * 1048576
    if maximum <= 65536 or (limit == 4096 and maximum <= 524288):
        return stream.read(maximum)
    prefix = stream.read(65536)
    # Include blank separators in the estimate. If the first frame itself is
    # large or its header is malformed, let the normal 8 MiB reader handle it.
    content = prefix.lstrip()
    count = content.partition(b"\n")[0].strip()
    if count.isdigit() and len(count) <= 7 and 1 <= int(count) <= 1000000:
        lines = int(count) + 2
        parts = content.split(b"\n", lines)
        if len(parts) == lines + 1:
            size = len(prefix) - len(parts[-1])
            maximum = min(maximum, max(len(prefix), size * limit * 5 // 4))
    if maximum <= len(prefix):
        return prefix
    return prefix + stream.read(maximum - len(prefix))


def xyz_index(stream: BinaryIO, offset: int, end: int | None, limit: int, frozen: bool = False) -> dict[str, Any]:
    """Count complete XYZ records within a bounded block, preserving byte offsets."""
    stream.seek(offset)
    data = xyz_window(stream, None if end is None else end - offset, limit)
    eof = not stream.peek(1) if end is None else offset + len(data) == end
    if end is None and eof:
        end = offset + len(data)
    rows = data.split(b"\n")
    # The last item is either a partial line, a final unterminated line,
    # or the empty sentinel produced by a trailing newline.
    if not eof or not rows[-1]:
        rows.pop()
    incomplete = False
    cursor = offset
    i = 0
    offsets = []
    while i < len(rows) and len(offsets) < limit:
        start = cursor
        while i < len(rows) and not rows[i].strip():
            cursor += len(rows[i]) + 1
            i += 1
        if i == len(rows):
            if not eof:
                cursor = start  # Let the next frame own its leading blank lines.
            break
        count = rows[i].strip()
        if not count.isdigit() or not 1 <= int(count) <= 1000000:
            if frozen and eof and i == len(rows) - 1 and not data.endswith(b"\n"):
                incomplete = True
                cursor = end
                break
            if offsets:
                cursor = start
                break
            raise ValueError(f"字节 {cursor} 处不是有效的原子数。")
        next_frame = i + int(count) + 2
        if next_frame > len(rows):
            if frozen and eof:
                incomplete = True
                cursor = end
                break
            if offsets:
                cursor = start
                break
            if not eof:
                raise ValueError("单帧超过 8 MiB 分段预览上限。")
            raise ValueError("轨迹末尾存在不完整帧。")
        atoms = rows[i + 2:next_frame]
        header_bytes = len(rows[i]) + len(rows[i + 1]) + 2
        frame_bytes = header_bytes + sum(map(len, atoms)) + len(atoms)
        if frozen:
            left = cursor - offset + header_bytes
            right = cursor - offset + frame_bytes
            quoted = data.find(b'"', left, right) >= 0 or data.find(b"'", left, right) >= 0
            bad = first_short_row(atoms, rows[i + 1], quoted)
            if bad is not None:
                if eof and not any(row.strip() for row in rows[i + 3 + bad:]):
                    incomplete = True
                    cursor = end
                    break
                raise ValueError("XYZ 原子属性或坐标列不完整")
        elif b"" in atoms or any(map(bytes.isspace, atoms)):
            if offsets:
                cursor = start
                break
            raise ValueError("轨迹末尾存在不完整帧。")
        offsets.append(start)
        cursor += frame_bytes
        i = next_frame
    if frozen and eof and i >= len(rows):
        cursor = end
    if end is not None:
        cursor = min(cursor, end)
    if not offsets and not eof:
        raise ValueError("单帧超过 8 MiB 分段预览上限。")
    return {"supported": True, "text": "", "frameCount": len(offsets), "offsets": offsets,
            "nextOffset": cursor, "totalBytes": end, "eof": cursor == end, "incompleteTail": incomplete and cursor == end}


def read_frames(params: dict[str, Any]) -> dict[str, Any]:
    """Read complete frames only; the UI cannot nominate a filesystem path."""
    host_path = params.get("_meta", {}).get("openai/resource", {}).get("path")
    if not isinstance(host_path, str) or not Path(host_path).is_absolute():
        return {"supported": False, "reason": "host-path-unavailable"}
    path = Path(host_path)
    vasp = path.name.upper() in {"POSCAR", "CONTCAR", "XDATCAR"} or path.suffix.lower() == ".vasp"
    if not vasp and trajectory_suffix(path) not in {".xyz", ".extxyz", ".traj"}:
        raise ValueError("分段读取支持 XYZ/extxyz/ASE traj 和 VASP。")
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("只能读取普通结构文件。")
    arguments = params.get("arguments", {})
    offset = arguments.get("offset", 0)
    frame_limit = arguments.get("frameLimit", 32)
    index_only = arguments.get("indexOnly", False)
    if type(index_only) is not bool:
        raise ValueError("无效索引请求")
    if type(offset) is not int or offset < 0:
        raise ValueError("无效文件偏移。")
    maximum = 4096 if index_only else 32
    if type(frame_limit) is not int or not 1 <= frame_limit <= maximum:
        raise ValueError(f"每次读取帧数必须为 1–{maximum}。")
    version = arguments.get("version")
    if path.suffix.lower() == ".gz" and version is not None and not is_snapshot(version):
        raise ValueError("文件会话已改变；请重新打开。")
    if path.suffix.lower() != ".traj" and (version is None or is_snapshot(version)):
        if offset and version is None:
            raise ValueError("文件会话已改变；请重新打开。")
        return frozen_frames(path, arguments, offset, frame_limit, index_only, vasp)
    blocks: list[bytes] = []
    offsets: list[int] = []
    frame_count = 0
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("只能读取普通结构文件。")
        version = file_version(info)
        if offset > info.st_size or ((offset or arguments.get("version") is not None) and arguments.get("version") != version):
            raise ValueError("加载期间文件已改变；请重新打开，避免混合不同版本的帧。")
        if vasp:
            batch = read_vasp_batch(stream, offset, frame_limit, path.name.upper() == "XDATCAR", index_only, arguments.get("headerOffset", 0))
            if file_version(os.fstat(stream.fileno())) != version or file_version(path.stat()) != version:
                raise ValueError("读取期间文件已改变，请重新打开。")
            return {**batch, "version": version, "totalBytes": info.st_size,
                    "eof": batch["nextOffset"] == info.st_size}
        if path.suffix.lower() == ".traj":
            batch = read_batch(stream, offset, frame_limit, index_only)
            if file_version(os.fstat(stream.fileno())) != version or file_version(path.stat()) != version:
                raise ValueError("读取期间文件已改变，请重新打开。")
            return {**batch, "version": version}
        if index_only:
            batch = xyz_index(stream, offset, info.st_size, frame_limit)
            if file_version(os.fstat(stream.fileno())) != version or file_version(path.stat()) != version:
                raise ValueError("读取期间文件已改变，请重新打开。")
            return {**batch, "version": version}
        stream.seek(offset)
        size = 0
        while frame_count < frame_limit and size < 262144:
            start = stream.tell()
            frame = bytearray()
            frame_size = 0
            while True:
                line = read_line(stream, 8388608 - frame_size)
                frame_size += len(line)
                frame.extend(line)
                if line.strip() or not line:
                    break
            if not line:
                blocks.append(bytes(frame))
                break
            if not line.strip().isdigit():
                raise ValueError(f"字节 {stream.tell() - len(line)} 处不是原子数。")
            atom_count = int(line.strip())
            if not 1 <= atom_count <= 1000000:
                raise ValueError("原子数必须在 1–1000000 范围内。")
            for row in range(atom_count + 1):
                line = read_line(stream, 8388608 - frame_size)
                if not line or (row > 0 and not line.strip()):
                    raise ValueError("轨迹末尾存在不完整帧；请等待写入完成后重新打开。")
                frame_size += len(line)
                frame.extend(line)
            offsets.append(start)
            blocks.append(bytes(frame))
            size += frame_size
            frame_count += 1
        next_offset = stream.tell()
        if file_version(os.fstat(stream.fileno())) != version or file_version(path.stat()) != version:
            raise ValueError("读取期间文件已改变，请重新打开。")
    return {"supported": True, "text": b"".join(blocks).decode("utf-8"),
            "frameCount": frame_count, "offsets": offsets, "nextOffset": next_offset,
            "totalBytes": info.st_size, "eof": next_offset == info.st_size,
            "version": version}


def frozen_frames(path: Path, arguments: dict[str, Any], offset: int, frame_limit: int,
                  index_only: bool, vasp: bool) -> dict[str, Any]:
    """Read only complete records within the opening boundary; ignore append."""
    with open_snapshot(path, arguments.get("version"), indexing=index_only) as (stream, snapshot):
        snapshot.check_offset(offset)
        if vasp:
            batch = read_vasp_batch(stream, offset, frame_limit, path.name.upper() == "XDATCAR",
                                    index_only, arguments.get("headerOffset", 0), frozen=True)
        else:
            batch = frozen_xyz(stream, offset, frame_limit, index_only, snapshot.logical_size, snapshot.gzip)
            if snapshot.gzip:
                stream.peek(1)  # Discover an exact frame/member boundary without a full scan.
                if snapshot.gzip.unfinished and batch["nextOffset"] == snapshot.logical_size:
                    batch["incompleteGzip"] = True
        if not batch["frameCount"] and offset == 0:
            raise ValueError("文件尚无完整结构帧，请等待当前帧写完后重新打开（不完整帧）。")
        return {**batch, "supported": True, "version": snapshot.version,
                "totalBytes": snapshot.logical_size, "eof": batch["nextOffset"] == snapshot.logical_size, "frozen": True}


def frozen_xyz(stream: BinaryIO, offset: int, limit: int, index_only: bool, end: int | None,
               compressed: GzipIndex | None = None) -> dict[str, Any]:
    """Index/read complete XYZ frames while retaining valid frames before a tail."""
    if index_only and compressed is None:
        return xyz_index(stream, offset, end, limit, frozen=True)
    stream.seek(offset)
    offsets: list[int] = []
    blocks: list[bytes] = []
    incomplete = False

    def at_end() -> bool:
        return not stream.peek(1) if end is None else stream.tell() == end

    # For gzip, consume only the requested records. Repeated 8 MiB lookahead
    # would keep decompressing the same bytes for files with small frames.
    while len(offsets) < limit and stream.tell() - offset < (8388608 if index_only else 262144):
        start = stream.tell()
        rows = []
        size = 0
        while True:
            line = read_line(stream, 8388608 - size)
            size += len(line)
            if not index_only:
                rows.append(line)
            if line.strip() or not line:
                break
        if not line:
            blocks.extend(rows)
            break
        if not line.strip().isdigit() or not 1 <= int(line) <= 1000000:
            if at_end() and not line.endswith(b"\n"):
                incomplete = True
                break
            raise ValueError(f"字节 {start} 处不是有效的原子数。")
        try:
            count = int(line)
            for atom in range(count + 1):
                row = read_line(stream, 8388608 - size)
                if compressed is not None and compressed.unfinished and not row.endswith(b"\n"):
                    raise IncompleteFrame("轨迹末尾存在不完整帧")
                if not row:
                    raise IncompleteFrame("轨迹末尾存在不完整帧")
                if atom == 0:
                    width, numeric_end = xyz_shape(row)
                elif short_xyz_row(row, width, numeric_end, atom == count):
                    incomplete_row(stream, "XYZ 原子属性或坐标列不完整")
                if not index_only:
                    rows.append(row)
                size += len(row)
        except IncompleteFrame:
            incomplete = True
            break
        offsets.append(start)
        blocks.extend(rows)
    return {"text": b"".join(blocks).decode("utf-8"), "frameCount": len(offsets),
            "offsets": offsets, "nextOffset": stream.tell(), "incompleteTail": incomplete}
