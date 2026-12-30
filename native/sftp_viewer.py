"""Optional read-only SFTP v3 fallback over the same system OpenSSH and trust settings."""
from __future__ import annotations

# Configuration
block_size = 32768
read_window = 16
max_packet = 1024 * 1024
max_entries = 2000
page_size = 200
confirm_bytes = 128 * 1024 * 1024
analysis_max_files = 512

from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Iterator
import errno
import io
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import threading
import time

from ssh_transport import connection_error, ssh_command, ssh_environment

# https://www.openssh.org/txt/draft-ietf-secsh-filexfer-02.txt
INIT, VERSION, OPEN, CLOSE, READ = 1, 2, 3, 4, 5
OPENDIR, READDIR, REALPATH, STAT = 11, 12, 16, 17
STATUS, HANDLE, DATA, NAME, ATTRS = 101, 102, 103, 104, 105
invalid = "服务器返回了无效的 SFTP 数据"


def number(value: int) -> bytes:
    return struct.pack(">I", value)


def string(value: bytes | str) -> bytes:
    data = value.encode() if isinstance(value, str) else value
    return number(len(data)) + data


def exact(stream: BinaryIO, size: int) -> bytes:
    if size > max_packet:
        raise ValueError(invalid)
    data = stream.read(size)
    if len(data) != size:
        raise EOFError(invalid)
    return data


class Packet(io.BytesIO):
    def uint(self) -> int:
        return int.from_bytes(exact(self, 4), "big")

    def string(self) -> bytes:
        return exact(self, self.uint())

    def attributes(self) -> tuple[int | None, int]:
        flags = self.uint()
        size = int.from_bytes(exact(self, 8), "big") if flags & 1 else None
        if flags & 2:
            exact(self, 8)
        mode = self.uint() if flags & 4 else 0
        if flags & 8:
            exact(self, 8)
        if flags & 0x80000000:
            for _ in range(self.uint()):
                self.string()
                self.string()
        return size, mode


def checked_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (not path.is_absolute() or ".." in path.parts or "archive" in path.parts
            or any(ord(c) < 32 for c in value)):
        raise ValueError("请输入文件或目录的绝对路径")
    return path


def file_name(name: str) -> str:
    """A remote basename must be safe on both Windows and Mac file systems."""
    if (not name or name in (".", "..", "archive") or name.endswith((".", " "))
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or re.match(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", name, re.I)):
        raise ValueError("文件名无法安全保存到本机")
    if name.lower().endswith(".svtraj"):
        raise ValueError("只读模式请直接选择轨迹及配套文件")
    return name


class ReadOnlySFTP:
    """Only handles for directory listing and file reads can be opened."""

    def __init__(self, profile: dict, *, interactive: bool, timeout: int) -> None:
        command = ssh_command(profile, interactive=interactive)
        command.insert(1, "-s")
        self.process = subprocess.Popen([*command, "sftp"], env=ssh_environment(interactive),
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.serial = 0
        self.mutex = threading.Lock()
        self.error = b""
        self.deadline = 0.0
        self.closed = threading.Event()
        self.timed_out = False
        self.error_reader = threading.Thread(target=self.read_errors, daemon=True, name="sftp-errors")
        self.error_reader.start()
        threading.Thread(target=self.watchdog, daemon=True, name="sftp-timeout").start()
        try:
            with self.transaction(timeout):
                self.send(INIT, number(3))
                packet = self.receive()
                if exact(packet, 1) != bytes([VERSION]) or packet.uint() != 3:
                    raise RuntimeError("服务器不支持 SFTP v3")
                self.home = self.realpath(".")
        except BaseException:
            self.close()
            raise

    def read_errors(self) -> None:
        try:
            while chunk := self.process.stderr.read1(4096):
                self.error = (self.error + chunk)[-4096:]
        except (ValueError, OSError):
            if not self.closed.is_set():
                raise

    def watchdog(self) -> None:
        while not self.closed.wait(1):
            deadline = self.deadline
            if deadline and time.monotonic() > deadline and deadline == self.deadline:
                self.timed_out = True
                if self.process.poll() is None:
                    self.process.kill()
                return

    @contextmanager
    def transaction(self, timeout: int = 90) -> Iterator[None]:
        with self.mutex:
            self.deadline = time.monotonic() + timeout
            try:
                yield
            except (EOFError, BrokenPipeError, OSError) as error:
                if self.timed_out:
                    raise RuntimeError("SFTP 连接超时") from error
                if isinstance(error, OSError):
                    if error.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}:
                        raise ValueError("本机磁盘空间不足，无法临时下载") from error
                    if error.filename or error.errno in {errno.EACCES, errno.EROFS, errno.EIO}:
                        raise ValueError("本机临时文件写入失败，请检查磁盘空间和访问权限") from error
                self.error_reader.join(timeout=.1)
                if self.error:
                    raise RuntimeError(connection_error(self.error.decode(errors="replace"))) from error
                raise RuntimeError("SFTP 连接中断，请重新连接") from error
            finally:
                self.deadline = 0.0

    def send(self, kind: int, body: bytes) -> int:
        self.serial = (self.serial + 1) & 0xFFFFFFFF
        data = bytes([kind]) + (b"" if kind == INIT else number(self.serial)) + body
        self.process.stdin.write(number(len(data)) + data)
        self.process.stdin.flush()
        return self.serial

    def receive(self) -> Packet:
        size = int.from_bytes(exact(self.process.stdout, 4), "big")
        packet = Packet(exact(self.process.stdout, size))
        self.deadline = time.monotonic() + 90
        return packet

    def response(self, expected: int, *, eof: bool = False) -> tuple[int, Packet | None]:
        packet = self.receive()
        kind = exact(packet, 1)[0]
        identifier = packet.uint()
        if kind == STATUS:
            status = packet.uint()
            if eof and status == 1:
                return identifier, None
            if status == 2:
                raise ValueError("路径不存在或无法读取")
            if status == 3:
                raise ValueError("服务器拒绝读取此路径")
            if status or expected != STATUS:
                raise ValueError("服务器无法完成 SFTP 读取")
        elif kind != expected:
            raise ValueError(invalid)
        return identifier, packet

    def request(self, kind: int, body: bytes, expected: int, *, eof: bool = False) -> Packet | None:
        serial = self.send(kind, body)
        received, reply = self.response(expected, eof=eof)
        if received != serial:
            raise ValueError(invalid)
        return reply

    def realpath(self, value: str) -> PurePosixPath:
        if value != ".":
            if value == "~" or value.startswith("~/"):
                value = str(self.home / value[2:])
            checked_path(value)
        reply = self.request(REALPATH, string(value), NAME)
        if reply.uint() != 1:
            raise ValueError(invalid)
        return checked_path(reply.string().decode())

    def info(self, path: PurePosixPath) -> tuple[int | None, int]:
        return self.request(STAT, string(str(path)), ATTRS).attributes()

    @contextmanager
    def handle(self, path: PurePosixPath, directory: bool) -> Iterator[bytes]:
        # SSH_FXF_READ only, no create, append or truncate flags.
        body = string(str(path)) + (b"" if directory else number(1) + number(0))
        token = string(self.request(OPENDIR if directory else OPEN, body, HANDLE).string())
        try:
            yield token
        finally:
            if self.process.poll() is None:
                self.request(CLOSE, token, STATUS)

    def directory(self, params: dict) -> dict:
        offset = int(params.get("offset", 0))
        if not 0 <= offset < max_entries:
            raise ValueError("目录页码超出范围")
        path = self.realpath(params.get("path") or "~")
        if params.get("allowFile") and stat.S_ISREG(self.info(path)[1]):
            return {"file": str(path)}
        entries, count = [], 0
        with self.handle(path, True) as token:
            while count < max_entries:
                page = self.request(READDIR, token, NAME, eof=True)
                if page is None:
                    break
                limit = page.uint()
                if not limit:
                    break
                for _ in range(min(limit, max_entries - count)):
                    count += 1
                    name = page.string().decode(errors="replace")
                    page.string()  # longname
                    size, mode = page.attributes()
                    if (name.startswith(".") or name == "archive" or "/" in name
                            or any(ord(c) < 32 for c in name) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))):
                        continue
                    entries.append({"name": name, "directory": stat.S_ISDIR(mode),
                                    "size": size, "path": str(path / name)})
        entries.sort(key=lambda item: (not item["directory"], item["name"].casefold()))
        return {"path": str(path), "parent": str(path.parent), "entries": entries[offset:offset + page_size],
                "next": offset + page_size if offset + page_size < len(entries) else None,
                "truncated": count >= max_entries}

    def download(self, path: PurePosixPath, output: Path, size: int) -> None:
        """Pipeline bounded reads, accepting short and out-of-order SFTP replies."""
        with self.handle(path, False) as token, output.open("xb") as stream:
            pending: dict[int, tuple[int, int]] = {}
            start = 0

            def queue(offset: int, length: int) -> None:
                packet = token + struct.pack(">QI", offset, length)
                pending[self.send(READ, packet)] = (offset, length)

            while pending or start < size:
                while start < size and len(pending) < read_window:
                    count = min(size-start, block_size)
                    queue(start, count)
                    start += count
                try:
                    serial, reply = self.response(DATA)
                    if serial not in pending:
                        raise ValueError(invalid)
                    offset, length = pending.pop(serial)
                    data = reply.string()
                    if not 0 < len(data) <= length:
                        raise ValueError(invalid)
                    stream.seek(offset)
                    stream.write(data)
                    if len(data) < length:
                        queue(offset + len(data), length - len(data))
                except BaseException:
                    # Do not reuse a stream that still has unread replies for this handle.
                    if pending:
                        self.process.kill()
                        self.process.wait()
                    raise

    def close(self) -> None:
        self.closed.set()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.error_reader.join(timeout=1)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            try:
                stream.close()
            except BrokenPipeError:
                pass


def stage_analysis(source: ReadOnlySFTP, path: str, destination: Path, names: list[str],
                   cancelled: threading.Event) -> Path:
    """Stage one file or a literal allowlist, at most one level of numbered folders deep."""
    def check() -> None:
        if cancelled.is_set():
            raise ValueError("Analysis cancelled")

    def entries(directory: PurePosixPath) -> Iterator[dict]:
        offset = 0
        while True:
            check()
            page = source.directory({"path": str(directory), "offset": offset})
            if page["path"] != str(directory) or page.get("truncated"):
                raise ValueError("Choose a smaller, non-linked analysis folder")
            yield from page["entries"]
            offset = page["next"]
            if offset is None:
                return

    check()
    root = source.realpath(path)
    size, mode = source.info(root)
    destination.mkdir(mode=0o700)
    files = []
    if not names:
        if not stat.S_ISREG(mode):
            raise ValueError("Select one regular file")
        result = destination / file_name(root.name)
        files.append((root, result, size))
    else:
        if not stat.S_ISDIR(mode):
            raise ValueError("Select the directory containing all images")
        result = destination
        top = {file_name(name) for name in names if not name.startswith("#/")}
        nested = {file_name(name[2:]) for name in names if name.startswith("#/")}
        for item in entries(root):
            name = item["name"]
            if not item["directory"] and name in top:
                files.append((root / name, destination / name, item["size"]))
            elif nested and item["directory"] and re.fullmatch(r"[0-9]+", name):
                target = destination / name
                target.mkdir()
                for child in entries(root / name):
                    leaf = child["name"]
                    if not child["directory"] and leaf in nested:
                        files.append((root / name / leaf, target / leaf, child["size"]))
            if len(files) > analysis_max_files:
                raise ValueError("Select at most 512 analysis files")
        if not files:
            raise ValueError("No declared input files found in the selected folder")
    if any(type(n) is not int or n < 0 for _, _, n in files):
        raise ValueError("Unknown analysis file size")
    total = sum(n for _, _, n in files)
    if total > shutil.disk_usage(destination).free:
        raise ValueError("Not enough free space for the local analysis copy")
    for remote, local, length in files:
        check()
        if source.realpath(str(remote)) != remote or source.info(remote)[0] != length:
            raise ValueError(f"Input changed during analysis: {remote.name}")
        source.download(remote, local, length)
    return result


class SFTPViewer:
    """The normal local parser receives only private temporary copies of explicitly selected files."""

    def __init__(self, source: ReadOnlySFTP, worker: Any) -> None:
        self.source, self.worker = source, worker
        self.process = source.process
        self.cache = tempfile.TemporaryDirectory(prefix="atom-lens-sftp-")

    def fetch(self, arguments: dict) -> tuple[dict, dict[str, str]]:
        values = arguments.get("companions", [])
        if not isinstance(values, list) or len(values) > 31:
            raise ValueError("请选择 1–32 个结构及配套文件")
        files = {}
        total = 0
        for value in [arguments.get("path"), *values]:
            if not isinstance(value, str) or not value:
                raise ValueError("请直接选择要读取的结构文件")
            path = self.source.realpath(value)
            name = file_name(path.name)
            size, mode = self.source.info(path)
            if size is None or not stat.S_ISREG(mode):
                raise ValueError("请直接选择要读取的结构文件")
            if name.casefold() in files:
                raise ValueError("请选择名称不同的配套文件")
            files[name.casefold()] = (path, size)
            total += size
        if total >= confirm_bytes and arguments.get("confirmedSize") != total:
            return {"confirmBytes": total}, {}
        if total + 32 * 1048576 > shutil.disk_usage(self.cache.name).free:
            raise ValueError("本机磁盘空间不足，无法临时下载")
        folder = Path(tempfile.mkdtemp(dir=self.cache.name))
        mapping = {}
        try:
            for path, size in files.values():
                local = folder / path.name
                self.source.download(path, local, size)
                mapping[str(local.resolve())] = str(path)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        main, *other = mapping
        return {"path": main, "companions": other}, mapping

    def call(self, method: str, params: dict | None = None, *, timeout: int = 180) -> dict:
        params = params or {}
        if method == "atomlens/list-directory":
            with self.source.transaction():
                return self.source.directory(params)
        if method == "tools/call" and params.get("name") == "open_structure_path":
            with self.source.transaction():
                inputs, mapping = self.fetch(params.get("arguments", {}))
            if not mapping:
                return {"structuredContent": inputs}
            result = self.worker.call(method, {"name": "open_structure_path", "arguments": inputs}, timeout=timeout)
            details = result["structuredContent"]
            main = details.get("file", {})
            for item in [main, *main.get("companions", [])]:
                if item.get("path") in mapping:
                    item["path"] = mapping[item["path"]]
            details["directory"] = str(PurePosixPath(next(iter(mapping.values()))).parent)
            return result
        return self.worker.call(method, params, timeout=timeout)

    def close(self) -> None:
        try:
            self.source.close()
        finally:
            try:
                self.worker.close()
            finally:
                self.cache.cleanup()
