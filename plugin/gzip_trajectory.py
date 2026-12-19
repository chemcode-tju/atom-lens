"""Seekable gzip trajectories with in-memory, snapshot-local inflate checkpoints."""
from __future__ import annotations

# Configuration
compressed_chunk = 32 * 1024
read_buffer = 128 * 1024
initial_spacing = 4 * 1024 * 1024
max_checkpoints = 768
gzip_extensions = (".lammpstrj.gz", ".dump.gz", ".xyz.gz", ".extxyz.gz")

from bisect import bisect_right
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple
import io
import threading
import weakref
import zlib


class GzipError(ValueError):
    """Invalid compressed content, distinct from access and snapshot errors."""


def trajectory_suffix(path: Path) -> str:
    """Only unwrap known trajectory names. Never treat every .gz as a structure."""
    if path.name.lower().endswith(gzip_extensions):
        return Path(path.stem).suffix.lower()
    return path.suffix.lower()


def gzip_prefix(stream: BinaryIO, limit: int) -> bytes:
    """Read just enough of a header for discovery, even for concatenated members."""
    reader = GzipReader(stream, GzipIndex(), False)
    with io.BufferedReader(reader, buffer_size=min(limit, 8192)) as buffered:
        return buffered.read(limit)


class _Point(NamedTuple):
    offset: int
    compressed: int
    inflater: Any


# Desktop indexing and playback may be simultaneous. Each reader has its own
# physical file descriptor and inflater. Only copies of immutable checkpoints
# cross threads. Share the checkpoint budget even across many tabs.
_lock = threading.Lock()
_live: weakref.WeakSet[GzipIndex] = weakref.WeakSet()


class GzipIndex:
    """Retain sparse restart points, plus one cursor each for scanning and playback."""

    def __init__(self) -> None:
        self.points: list[_Point] = []
        self.cursors: dict[bool, _Point] = {}
        self.spacing = initial_spacing
        self.reached = 0
        self.size: int | None = None
        self.unfinished = False

    def resume(self, offset: int) -> _Point:
        with _lock:
            if not 0 <= offset <= self.reached:
                raise ValueError("无效文件偏移。")
            position = bisect_right(self.points, (offset, float("inf")))
            best = self.points[position - 1] if position else _Point(0, 0, None)
            for point in self.cursors.values():
                if best.offset < point.offset <= offset:
                    best = point
            return best

    def remember(self, reader: GzipReader) -> None:
        with _lock:
            self.reached = max(self.reached, reader.position)
            previous = self.points[-1].offset if self.points else 0
            if reader.position < previous + self.spacing:
                return
            self.points.append(reader.point())
            _live.add(self)
            # Thin the largest table first. Do not evict a whole long trajectory
            # or require playback to replay the entire file after switching tabs.
            if sum(len(index.points) for index in _live) > max_checkpoints:
                largest = max(_live, key=lambda index: len(index.points))
                largest.points = largest.points[1::2]
                largest.spacing *= 2

    def finish(self, position: int, unfinished: bool) -> None:
        with _lock:
            self.size = position
            self.unfinished = unfinished


class GzipReader(io.RawIOBase):
    """Expose uncompressed offsets over a bounded, hash-checked compressed file.

    Never trust the footer size (modulo 2**32 and per member). A live writer
    may not yet have written a trailer. zlib still checks CRC/size whenever
    one exists. A complete member can be followed by another member.
    """

    def __init__(self, source: BinaryIO, index: GzipIndex, indexing: bool) -> None:
        self.source = source
        self.index = index
        self.indexing = indexing
        self.position = 0
        self.inflater = None
        self.pending = b""
        self.recent: _Point | None = None

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.position

    def point(self) -> _Point:
        # Reread unconsumed input through the snapshot on resume. A physical
        # file position alone would skip these bytes when max_length was hit.
        state = self.inflater.copy() if self.inflater is not None else None
        return _Point(self.position, self.source.tell() - len(self.pending), state)

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 1:
            offset += self.position
        elif whence != 0:
            raise ValueError("无效文件偏移。")
        if offset == self.position:
            return offset
        point = self.index.resume(offset)
        if self.position > offset or point.offset > self.position:
            self.source.seek(point.compressed)
            self.inflater = point.inflater.copy() if point.inflater is not None else None
            self.pending = b""
            self.position = point.offset
            self.recent = None
        while self.position < offset:
            if not self._read(min(read_buffer, offset - self.position)):
                raise ValueError("无效文件偏移。")
        return offset

    def _read(self, size: int) -> bytes:
        if self.position == self.index.size:
            return b""
        start = self.source.tell()
        while True:
            data = self.pending or self.source.read(compressed_chunk)
            if self.inflater is None:
                if not data:
                    if not self.source.tell():
                        raise GzipError("gzip 文件为空或格式不正确。")
                    self.index.finish(self.position, False)
                    return b""
                if self.source.tell() > len(data):
                    data = data.lstrip(b"\x00")  # padding after a member
                if data:
                    self.inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
            self.pending = b""
            if self.inflater is not None:
                try:
                    result = self.inflater.decompress(data, size)
                except zlib.error as error:
                    raise GzipError("gzip 文件损坏或校验失败，请检查原始轨迹。") from error
                if self.inflater.eof:
                    self.pending = self.inflater.unused_data
                    self.inflater = None
                else:
                    self.pending = self.inflater.unconsumed_tail
                if result:
                    self.position += len(result)
                    self.index.remember(self)
                    return result
                if not data:
                    self.index.finish(self.position, True)
                    return b""
            if self.source.tell() - start > 1048576:
                raise GzipError("gzip 文件头过长或没有有效数据。")

    def readinto(self, output: Any) -> int:
        if not len(output):
            return 0
        if self.recent is None or self.position - self.recent.offset >= read_buffer:
            self.recent = self.point()
        data = self._read(min(len(output), read_buffer))
        output[:len(data)] = data
        return len(data)

    def close(self) -> None:
        if not self.closed and self.recent is not None:
            with _lock:
                self.index.cursors[self.indexing] = self.recent
        super().close()
