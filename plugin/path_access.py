"""Read explicitly selected server-side structure paths without renaming files."""

from __future__ import annotations

# Configuration
max_open_files = 256

from pathlib import Path
from typing import Any
import os
import re
import secrets
import socket
import stat

from file_snapshot import binary_read_flags
from gzip_trajectory import gzip_extensions
from trajectory import file_version


def is_vasp_grid(name: str) -> bool:
    """Names emitted by VASP and common signed difference files."""
    return not name.lower().endswith((".gz", ".bz2", ".xz", ".zip")) and bool(re.search(
        r"^(?:CHGCAR|CHGDIFF|CHG|AECCAR[012]|PARCHG|LOCPOT|ELFCAR)(?:[._-].*)?$"
        r"|\.(?:chgcar|chg|chgdiff|parchg|locpot|elfcar)$", name, re.I))


def is_structure_name(filename: str) -> bool:
    """Check the primary-file name without probing a local or remote filesystem."""
    name = filename.lower()
    if name.endswith(".gz"):
        return name.endswith(gzip_extensions)
    return (name.endswith(".lens.json") or is_vasp_grid(name)
            or name in {"dump", "data", "poscar", "contcar", "xdatcar"}
            or name.startswith(("data.", "dump.", "dump_", "dump-"))
            or Path(filename).suffix.lower() in {
                ".xyz", ".extxyz", ".traj", ".vasp", ".gro", ".lammpstrj", ".dump",
                ".lammps", ".lmp", ".data", ".pdb", ".cif", ".mmcif", ".svtraj", ".trr", ".xtc",
            })


class StructurePaths:
    """Bind bounded reads to opaque handles for paths selected by the user or agent."""

    def __init__(self) -> None:
        self.files: dict[str, Path] = {}

    def open(self, value: str | None, companion: bool = False) -> dict[str, Any]:
        if not value:
            return {"browser": True, "host": socket.gethostname()}
        if not isinstance(value, str) or not Path(value).expanduser().is_absolute():
            raise ValueError("请输入当前主机上的完整绝对路径。")
        path = Path(value).expanduser()
        name = path.name.lower()
        if name.endswith(".gz") and not name.endswith(gzip_extensions):
            raise ValueError("gzip 仅支持 .lammpstrj.gz、.dump.gz、.xyz.gz 和 .extxyz.gz。")
        known_companion = companion and (name in {"in", "log", "data"} or name.startswith(("in.", "log.", "data.", "in_", "log_", "data_", "in-", "log-", "data-")) or path.suffix.lower() in {".in", ".inp", ".init", ".settings", ".log", ".cell", ".tpr", ".top", ".itp"})
        if not known_companion and not is_structure_name(path.name):
            raise ValueError("不支持该结构文件名。")
        try:
            resolved = path.resolve(strict=True)
            info = resolved.stat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("只能打开普通结构文件。")
        except FileNotFoundError as error:
            raise ValueError(f"当前主机 {socket.gethostname()} 上没有此文件：{path}") from error
        token = secrets.token_urlsafe(24)
        self.files[token] = resolved
        if len(self.files) > max_open_files:
            del self.files[next(iter(self.files))]
        return {"host": socket.gethostname(), "file": {"name": path.name, "path": str(path),
                "sourceVersion": file_version(info), "resourceUri": f"structure-viewer://selected/{token}", "token": token}}

    def bind(self, params: dict[str, Any]) -> dict[str, Any]:
        """Only explicit known tokens may replace native host file metadata."""
        token = params.get("arguments", {}).get("token")
        if token is None:
            return params
        if not isinstance(token, str) or token not in self.files:
            raise ValueError("结构文件会话已失效，请重新按路径打开。")
        return {**params, "_meta": {"openai/resource": {"path": str(self.files[token])}}}

    def read_source(self, params: dict[str, Any]) -> dict[str, str]:
        """Compatibility full read; normal VASP viewing uses progressive frame reads."""
        token = params.get("arguments", {}).get("token")
        if not isinstance(token, str) or token not in self.files:
            raise ValueError("结构文件会话已失效，请重新按路径打开。")
        path = self.files[token]
        if path.name.lower().endswith(gzip_extensions):
            raise ValueError("gzip 轨迹请使用分帧读取。")
        descriptor = os.open(path, binary_read_flags)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("只能读取普通结构文件。")
            version = file_version(info)
            data = stream.read()
            if version != file_version(os.fstat(stream.fileno())) or version != file_version(path.stat()):
                raise ValueError("读取时文件已变化，请等待写入完成后重新打开。")
        return {"text": data.decode("utf-8"), "version": version}
