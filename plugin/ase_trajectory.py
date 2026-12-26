"""Read modern ASE ULM trajectories without importing ASE or executing pickle data."""

from __future__ import annotations

from typing import Any, BinaryIO
import json
import math
import struct

symbols = "X H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og".split()


def read_at(stream: BinaryIO, offset: int, size: int) -> bytes:
    if offset < 0 or size < 0 or size > 8388608:
        raise ValueError("无效或过大的 ASE 轨迹数据块")
    stream.seek(offset)
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("ASE 轨迹不完整")
    return data


def metadata(stream: BinaryIO, table: int, index: int) -> dict[str, Any]:
    offset = struct.unpack("<q", read_at(stream, table + index * 8, 8))[0]
    size = struct.unpack("<q", read_at(stream, offset, 8))[0]
    return json.loads(read_at(stream, offset + 8, size))


def array(stream: BinaryIO, data: dict[str, Any], key: str) -> list[Any]:
    shape, dtype, offset = data[f"{key}."]["ndarray"]
    formats = {"int64": "q", "int32": "i", "float64": "d", "float32": "f"}
    if dtype not in formats or not shape or any(type(n) is not int or n <= 0 for n in shape):
        raise ValueError(f"不支持的 ASE 数组类型：{key} {dtype}")
    count = math.prod(shape)
    fmt = ("<" if data.get("_little_endian", True) else ">") + formats[dtype]
    values = [item[0] for item in struct.iter_unpack(fmt, read_at(stream, offset, count * struct.calcsize(fmt)))]
    if len(shape) == 1:
        return values
    if len(shape) != 2:
        raise ValueError("ASE 结构数组维度无效")
    return [values[i:i + shape[1]] for i in range(0, count, shape[1])]


def analysis_columns(stream: BinaryIO, data: dict[str, Any], count: int) -> tuple[str, str, list[list[Any]]]:
    """Read only numerical result arrays. Never import or reconstruct a calculator."""
    calculator = data.get("calculator.") or {}
    columns: list[list[Any]] = []
    properties = ""
    attributes = ""
    for source, key, name, unit in (
        (data, "charges", "initial_charges", "e"),
        (data, "magmoms", "initial_magmoms", "μB"),
        (data, "tags", "tags", ""),
        (data, "momenta", "momenta", ""),
        (calculator, "forces", "forces", "eV/Å"),
        (calculator, "charges", "charge", "e"),
        (calculator, "magmoms", "magmoms", "μB"),
        (calculator, "energies", "energies", "eV"),
    ):
        if f"{key}." not in source:
            continue
        shape = source[f"{key}."]["ndarray"][0]
        if shape not in ([count], [count, 3]):
            raise ValueError(f"Invalid ASE property shape: {key}")
        columns.append(array(stream, {**source, "_little_endian": data.get("_little_endian", True)}, key))
        properties += f":{name}:R:{1 if len(shape) == 1 else 3}"
        if unit:
            attributes += f' {name}_unit="{unit}"'
    info = data.get("info", {})
    for source, key in ((calculator, "energy"), (calculator, "free_energy"), (info, "time"), (info, "step")):
        value = source.get(key)
        if type(value) in (int, float) and math.isfinite(value):
            attributes += f" {key}={value}"
            if source is calculator:
                attributes += f" {key}_unit=eV"
    if info.get("time_unit") in ("fs", "ps", "ns", "μs", "ms", "s"):
        attributes += f" time_unit={info['time_unit']}"
    return properties, attributes, columns


def constraint_mask(data: dict[str, Any], header_data: dict[str, Any], count: int) -> list[list[bool]] | None:
    """Decode plain-JSON ASE fixed-atom constraints into per-axis move flags (True=movable)."""
    raw = data.get("constraints") if "constraints" in data else header_data.get("constraints")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, list) or not raw:
        return None
    mask = [[True, True, True] for _ in range(count)]
    found = False
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        kwargs = item.get("kwargs")
        if not isinstance(kwargs, dict):
            continue
        if name == "FixAtoms":
            indices = kwargs.get("indices")
            atom_mask = kwargs.get("mask")
            if isinstance(indices, list):
                for idx in indices:
                    if type(idx) is int and 0 <= idx < count:
                        mask[idx] = [False, False, False]
                        found = True
            elif isinstance(atom_mask, list) and len(atom_mask) == count:
                for idx, fixed in enumerate(atom_mask):
                    if fixed:
                        mask[idx] = [False, False, False]
                        found = True
        elif name in {"FixScaled", "FixCartesian"}:
            axes = kwargs.get("mask")
            targets = kwargs.get("a")
            if isinstance(targets, int) and type(targets) is int:
                targets = [targets]
            if isinstance(targets, list) and isinstance(axes, list) and len(axes) == 3:
                for idx in targets:
                    if type(idx) is int and 0 <= idx < count:
                        for axis in range(3):
                            if axes[axis]:
                                mask[idx][axis] = False
                        found = True
    return mask if found else None


def read_batch(stream: BinaryIO, start: int, limit: int, index_only: bool = False) -> dict[str, Any]:
    """Use ULM's offset table to load just the requested frames."""
    header = read_at(stream, 0, 48)
    if header[:8] not in {b"- of Ulm", b"AFFormat"} or header[8:24].strip() != b"ASE-Trajectory":
        raise ValueError("需要现代 ASE .traj 文件；不读取旧版 pickle 轨迹")
    version, count, table = struct.unpack("<qqq", header[24:])
    if version not in {1, 2, 3} or count < 1 or start >= count:
        raise ValueError("ASE 轨迹版本或帧号无效")
    if index_only:
        # ULM already stores a frame index. Do not read any position arrays.
        return {"supported": True, "text": "", "frameCount": 0, "offsets": [],
                "nextOffset": count, "totalFrames": count, "eof": True, "readOnly": True}
    first = metadata(stream, table, 0)
    blocks: list[str] = []
    size = 0
    for index in range(start, min(count, start + limit)):
        data = metadata(stream, table, index)
        header_data = data if "numbers." in data else first
        numbers = array(stream, header_data, "numbers")
        positions = array(stream, data, "positions")
        masses = array(stream, header_data, "masses") if "masses." in header_data else None
        if masses is not None and (len(masses) != len(numbers) or any(not math.isfinite(m) or m <= 0 for m in masses)):
            raise ValueError("ASE 原子质量无效")
        cell = data.get("cell", [[0.0] * 3 for _ in range(3)])
        pbc = header_data.get("pbc", [False] * 3)
        if not 1 <= len(numbers) <= 1000000 or len(numbers) != len(positions):
            raise ValueError("ASE 原子数与坐标不一致")
        if len(cell) != 3 or any(len(row) != 3 for row in cell) or len(pbc) != 3:
            raise ValueError("ASE 晶胞或周期边界无效")
        lattice = " ".join(str(v) for row in cell for v in row)
        periodic = " ".join("T" if value else "F" for value in pbc)
        properties = "species:S:1:pos:R:3" + (":mass:R:1" if masses is not None else "")
        extra, attributes, columns = analysis_columns(stream, data, len(numbers))
        move_mask = constraint_mask(data, header_data, len(numbers))
        if move_mask is not None:
            extra += ":move_mask:L:3"
        rows = [str(len(numbers)), f'Lattice="{lattice}" Properties={properties}{extra} pbc="{periodic}"{attributes}']
        for atom_index, (number, position) in enumerate(zip(numbers, positions)):
            if type(number) is not int or not 1 <= number < len(symbols) or len(position) != 3 or not all(math.isfinite(v) for v in position):
                raise ValueError("ASE 元素或坐标无效")
            row = [symbols[number], *position]
            if masses is not None:
                row.append(masses[atom_index])
            for column in columns:
                value = column[atom_index]
                row.extend(value if isinstance(value, list) else [value])
            if move_mask is not None:
                row.extend("T" if flag else "F" for flag in move_mask[atom_index])
            rows.append(" ".join(str(v) for v in row))
        block = "\n".join(rows) + "\n"
        blocks.append(block)
        size += len(block)
        if size >= 262144:
            break
    next_index = start + len(blocks)
    return {"supported": True, "text": "".join(blocks), "frameCount": len(blocks),
            "offsets": list(range(start, next_index)), "nextOffset": next_index, "totalFrames": count, "eof": next_index == count, "readOnly": True}
