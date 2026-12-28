"""Match a selected, versioned CELL file on the trajectory host."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import math
import re

from trajectory import file_version, xyz_attributes
from file_snapshot import is_snapshot, open_snapshot
from contextlib import contextmanager
from typing import Iterator
import io

_units = re.compile(r"\bAx\s*\[([^\]]+)\]", re.I)


@lru_cache(maxsize=2)
def _cells(path: Path, version: str) -> dict[int, str]:
    result: dict[int, str] = {}
    scale = 1.0
    with cell_stream(path, version) as stream:
        for line in stream:
            if is_snapshot(version) and not line.endswith("\n"):
                break
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                match = _units.search(line)
                if match:
                    unit = match[1].lower()
                    if unit not in {"angstrom", "bohr", "a.u."}:
                        raise ValueError(f"Unsupported CELL length unit: {unit}")
                    scale = 1.0 if unit == "angstrom" else 0.529177210903
                continue
            fields = [float(v.replace("D", "e").replace("d", "e")) for v in line.split()]
            if len(fields) < 11 or not all(map(math.isfinite, fields)) or not fields[0].is_integer():
                raise ValueError("Invalid CP2K CELL row")
            step = int(fields[0])
            if step in result:
                raise ValueError(f"Duplicate CP2K CELL step: {step}")
            result[step] = " ".join(str(v * scale) for v in fields[2:11])
    if not is_snapshot(version) and version != file_version(path.stat()):
        raise ValueError("CELL changed; reopen both files.")
    return result


def paired_header(header: str, table: dict[int, str]) -> str:
    """Reject conflicting cells before duplicate Lattice keys can mask a mismatched file."""
    info = dict(xyz_attributes(header.encode("utf-8")))
    marker = info.get(b"i", info.get(b"I", b"")).partition(b",")[0].strip()
    if not re.fullmatch(rb"-?\d+", marker):
        raise ValueError("Missing CP2K XYZ step (i = ...)")
    step = int(marker)
    if step not in table:
        raise ValueError(f"No CELL row for CP2K XYZ step {step}")
    additions = []
    if b"Lattice" in info:
        # Match paired.js after unit conversion, allowing rounded extxyz output.
        try:
            embedded = [float(v.replace(b"D", b"e").replace(b"d", b"e"))
                        for v in info[b"Lattice"].split(None, 9)]
        except ValueError:
            embedded = []
        if len(embedded) != 9 or not all(
            math.isclose(x, float(y), rel_tol=1e-8, abs_tol=1e-6)
            for x, y in zip(embedded, table[step].split())
        ):
            raise ValueError(f"XYZ Lattice conflicts with CP2K CELL at step {step}. "
                             "Check the CELL file or open XYZ alone.")
    else:
        additions.append(f'Lattice="{table[step]}"')
    if b"pbc" not in info:
        additions.append('pbc="T T T"')
    if b"step" not in info:
        additions.append(f"step={step}")
    return " ".join([*additions, header])


def attach_cell(batch: dict, path: Path, version: str) -> None:
    if path.suffix.lower() != ".cell" or (not is_snapshot(version) and file_version(path.stat()) != version):
        raise ValueError("Invalid or changed CP2K CELL file; reopen both files.")
    if not batch.get("text"):
        return
    if is_snapshot(version):
        with open_snapshot(path, version):
            pass
    table = _cells(path, version)
    lines = batch["text"].splitlines(keepends=True)
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        count = int(lines[i])
        lines[i + 1] = paired_header(lines[i + 1], table)
        i += count + 2
    if not is_snapshot(version) and version != file_version(path.stat()):
        raise ValueError("CELL changed; reopen both files.")
    batch["text"] = "".join(lines)


@contextmanager
def cell_stream(path: Path, version: str) -> Iterator:
    """CELL appends must not invalidate a frozen XYZ/CELL pair."""
    if is_snapshot(version):
        with open_snapshot(path, version) as (stream, _):
            # Detach so the snapshot context retains ownership of its stream.
            text = io.TextIOWrapper(stream, encoding="utf-8")
            try:
                yield text
            finally:
                text.detach()
    else:
        with path.open(encoding="utf-8") as stream:
            yield stream
