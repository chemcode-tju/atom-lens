"""Zero-dependency pure-Python converters for LAMMPS data and crystal CIF files."""
from __future__ import annotations

import json
import math
import re
from typing import Any

# Standard periodic table (Z = 1..118) and IUPAC/ASE atomic weights.
ELEMENTS: tuple[str, ...] = (
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca",
    "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr",
    "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
    "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd",
    "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb",
    "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
    "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th",
    "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm",
    "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds",
    "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
)
ATOMIC_WEIGHTS: dict[str, float] = dict(zip(ELEMENTS, (
    1.008, 4.002602, 6.94, 9.0121831, 10.81, 12.011, 14.007, 15.999, 18.998403163, 20.1797,
    22.98976928, 24.305, 26.9815385, 28.085, 30.973761998, 32.06, 35.45, 39.948, 39.0983, 40.078,
    44.955908, 47.867, 50.9415, 51.9961, 54.938044, 55.845, 58.933194, 58.6934, 63.546, 65.38,
    69.723, 72.63, 74.921595, 78.971, 79.904, 83.798, 85.4678, 87.62, 88.90584, 91.224,
    92.90637, 95.95, 98.0, 101.07, 102.9055, 106.42, 107.8682, 112.414, 114.818, 118.71,
    121.76, 127.6, 126.90447, 131.293, 132.90545196, 137.327, 138.90547, 140.116, 140.90766, 144.242,
    145.0, 150.36, 151.964, 157.25, 158.92535, 162.5, 164.93033, 167.259, 168.93422, 173.054,
    174.9668, 178.49, 180.94788, 183.84, 186.207, 190.23, 192.217, 195.084, 196.966569, 200.592,
    204.38, 207.2, 208.9804, 209.0, 210.0, 222.0, 223.0, 226.0, 227.0, 232.0377,
    231.03588, 238.02891, 237.0, 244.0, 243.0, 247.0, 247.0, 251.0, 252.0, 257.0,
    258.0, 259.0, 266.0, 267.0, 268.0, 269.0, 270.0, 277.0, 278.0, 281.0,
    282.0, 285.0, 286.0, 289.0, 290.0, 293.0, 294.0, 294.0,
)))
ELEMENT_SET = frozenset(ELEMENTS)
ELEMENT_BY_LOWER = {symbol.lower(): symbol for symbol in ELEMENTS}

MAX_ATOMS = 1_000_000
MAX_OUTPUT_BYTES = 64 * 1048576

# (minimum_columns, type_col, pos_start_col, charge_col)
LAMMPS_ATOM_STYLES: dict[str, tuple[int, int, int, int | None]] = {
    "atomic": (5, 1, 2, None),
    "charge": (6, 1, 3, 2),
    "full": (7, 2, 4, 3),
    "molecular": (6, 2, 3, None),
    "bond": (6, 2, 3, None),
    "angle": (6, 2, 3, None),
    "sphere": (7, 1, 4, None),
    "body": (7, 1, 4, None),
    "ellipsoid": (7, 1, 4, None),
    "dipole": (9, 1, 3, 2),
    "electron": (8, 1, 5, 2),
    "dpd": (6, 1, 3, None),
}


class UnsupportedStaticFormat(Exception):
    """Signal that external ASE conversion should be tried instead."""


def _parse_float(value: str) -> float:
    parsed = float(value.replace("D", "E").replace("d", "e"))
    if not math.isfinite(parsed):
        raise ValueError(f"无效数值：{value}")
    return parsed


def _cell_det(cell: tuple[tuple[float, float, float], ...]) -> float:
    (a0, a1, a2), (b0, b1, b2), (c0, c1, c2) = cell
    return (
        a0 * (b1 * c2 - b2 * c1)
        - a1 * (b0 * c2 - b2 * c0)
        + a2 * (b0 * c1 - b1 * c0)
    )


def _format_num(value: float) -> str:
    if abs(value) < 1e-13:
        value = 0.0
    return f"{value:.12g}"


def _serialize_extxyz(
    rows: list[tuple[str, float, float, float, float, int | None, str | None, float | None]],
    cell: tuple[tuple[float, float, float], ...] | None,
    pbc: tuple[bool, bool, bool],
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> str:
    if not 1 <= len(rows) <= MAX_ATOMS:
        raise ValueError("每帧原子数必须为 1–1000000")
    has_id = all(row[5] is not None for row in rows)
    has_type = all(row[6] is not None for row in rows)
    has_charge = any(row[7] is not None for row in rows)
    props = "species:S:1:pos:R:3:mass:R:1"
    if has_id:
        props += ":id:I:1"
    if has_type:
        props += ":atom_type:S:1"
    if has_charge:
        props += ":charge:R:1"
    header_parts = []
    if cell is not None:
        if any(pbc) and abs(_cell_det(cell)) < 1e-12:
            raise ValueError("周期晶胞退化，无法进行 Wrap 或晶胞显示。")
        lattice = " ".join(_format_num(component) for vec in cell for component in vec)
        header_parts.append(f'Lattice="{lattice}"')
    header_parts.append(f"Properties={props}")
    header_parts.append(f'pbc="{" ".join("T" if flag else "F" for flag in pbc)}"')
    header_parts.append(f'cell_origin="{" ".join(_format_num(v) for v in origin)}"')
    lines = [str(len(rows)), " ".join(header_parts)]
    for symbol, x, y, z, mass, atom_id, atom_type, charge in rows:
        parts = [symbol, _format_num(x), _format_num(y), _format_num(z), _format_num(mass)]
        if has_id:
            parts.append(str(atom_id))
        if has_type:
            parts.append(json.dumps(atom_type))
        if has_charge:
            parts.append(_format_num(0.0 if charge is None else charge))
        lines.append(" ".join(parts))
    output = "\n".join(lines) + "\n"
    if len(output.encode("utf-8")) > MAX_OUTPUT_BYTES:
        raise ValueError("Static conversion exceeds 64 MiB")
    return output


def convert_lammps_data(
    text: str,
    elements: list[str],
    units: str = "metal",
    atom_style: str = "auto",
) -> str:
    if not elements:
        raise ValueError("LAMMPS data 需要明确提供 type 对应的元素，例如 Cu O H。")
    for symbol in elements:
        if symbol not in ELEMENT_SET:
            raise ValueError(f"无法识别元素：{symbol}")
    if units not in {"metal", "real"}:
        raise UnsupportedStaticFormat(f"Unsupported LAMMPS units for built-in parser: {units}")

    lines = text.splitlines()
    if not lines:
        raise ValueError("没有结构帧")

    expected_atoms: int | None = None
    xlo = xhi = ylo = yhi = zlo = zhi = None
    xy = xz = yz = 0.0
    avec = bvec = cvec = abc_origin = None
    section = ""
    atoms_comment = ""
    type_labels: dict[str, int] = {}
    masses: dict[int, float] = {}
    atom_lines: list[list[str]] = []

    for raw in lines[1:]:
        body, _, comment = raw.partition("#")
        line = body.strip()
        if not line:
            continue
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9 ]*", line):
            section = line
            if section == "Atoms":
                atoms_comment = comment.strip().split()[0].lower() if comment.strip() else ""
            continue
        if not section:
            tokens = line.split()
            if len(tokens) == 2 and tokens[1] == "atoms":
                expected_atoms = int(tokens[0])
            elif len(tokens) == 4 and tokens[2:] == ["xlo", "xhi"]:
                xlo, xhi = _parse_float(tokens[0]), _parse_float(tokens[1])
            elif len(tokens) == 4 and tokens[2:] == ["ylo", "yhi"]:
                ylo, yhi = _parse_float(tokens[0]), _parse_float(tokens[1])
            elif len(tokens) == 4 and tokens[2:] == ["zlo", "zhi"]:
                zlo, zhi = _parse_float(tokens[0]), _parse_float(tokens[1])
            elif len(tokens) == 6 and tokens[3:] == ["xy", "xz", "yz"]:
                xy, xz, yz = _parse_float(tokens[0]), _parse_float(tokens[1]), _parse_float(tokens[2])
            elif len(tokens) == 4 and tokens[3] == "avec":
                avec = (_parse_float(tokens[0]), _parse_float(tokens[1]), _parse_float(tokens[2]))
            elif len(tokens) == 4 and tokens[3] == "bvec":
                bvec = (_parse_float(tokens[0]), _parse_float(tokens[1]), _parse_float(tokens[2]))
            elif len(tokens) == 4 and tokens[3] == "cvec":
                cvec = (_parse_float(tokens[0]), _parse_float(tokens[1]), _parse_float(tokens[2]))
            elif len(tokens) == 5 and tokens[3:] == ["abc", "origin"]:
                abc_origin = (_parse_float(tokens[0]), _parse_float(tokens[1]), _parse_float(tokens[2]))
            continue
        tokens = line.split()
        if section == "Atom Type Labels" and len(tokens) >= 2 and tokens[0].isdigit():
            type_labels[tokens[1]] = int(tokens[0])
        elif section == "Masses" and len(tokens) >= 2:
            key = type_labels.get(tokens[0], int(tokens[0]) if tokens[0].isdigit() else None)
            if key is not None:
                mass = _parse_float(tokens[1])
                if mass <= 0:
                    raise ValueError("结构包含非有限坐标、晶胞或质量。")
                masses[key] = mass
        elif section == "Atoms":
            atom_lines.append(tokens)

    if not atom_lines:
        raise ValueError("没有结构帧")

    if avec is not None and bvec is not None and cvec is not None:
        cell = (avec, bvec, cvec)
        origin = abc_origin or (0.0, 0.0, 0.0)
    elif None not in (xlo, xhi, ylo, yhi, zlo, zhi):
        assert xlo is not None and xhi is not None and ylo is not None and yhi is not None and zlo is not None and zhi is not None
        cell = (
            (xhi - xlo, 0.0, 0.0),
            (xy, yhi - ylo, 0.0),
            (xz, yz, zhi - zlo),
        )
        origin = (xlo, ylo, zlo)
    else:
        raise ValueError("LAMMPS data 缺少晶胞边界（xlo/xhi、ylo/yhi、zlo/zhi）。")

    style = (atom_style or "auto").strip().lower()
    if style == "auto" and atoms_comment:
        style = atoms_comment
    if style == "auto":
        width = len(atom_lines[0])
        if width in (5, 8):
            style = "atomic"
        elif width in (7, 10):
            style = "full"
        elif width in (6, 9):
            raise ValueError("请在 LAMMPS data 的 Atoms 段注明原子样式，例如 Atoms # charge。")
        else:
            raise UnsupportedStaticFormat(f"Unrecognized LAMMPS Atoms column count: {width}")
    if style not in LAMMPS_ATOM_STYLES:
        raise UnsupportedStaticFormat(f"Unsupported LAMMPS atom_style for built-in parser: {style}")

    min_cols, type_col, pos_col, charge_col = LAMMPS_ATOM_STYLES[style]
    a_vec, b_vec, c_vec = cell
    parsed_rows: list[tuple[int, str, float, float, float, float, str, float | None]] = []

    for tokens in atom_lines:
        if len(tokens) == min_cols:
            ix = iy = iz = 0
        elif len(tokens) == min_cols + 3:
            ix, iy, iz = int(tokens[-3]), int(tokens[-2]), int(tokens[-1])
        else:
            raise ValueError(f"LAMMPS Atoms 行的列数与样式 {style} 不匹配。")
        atom_id = int(tokens[0])
        raw_type = tokens[type_col]
        type_id = type_labels.get(raw_type, int(raw_type) if raw_type.isdigit() else None)
        if type_id is None or not 1 <= type_id <= len(elements):
            raise ValueError(f"LAMMPS data 中的原子类型 {raw_type} 超出已提供元素映射范围。")
        symbol = elements[type_id - 1]
        mass = masses.get(type_id, ATOMIC_WEIGHTS[symbol])
        x = _parse_float(tokens[pos_col]) - origin[0] + ix * a_vec[0] + iy * b_vec[0] + iz * c_vec[0]
        y = _parse_float(tokens[pos_col + 1]) - origin[1] + ix * a_vec[1] + iy * b_vec[1] + iz * c_vec[1]
        z = _parse_float(tokens[pos_col + 2]) - origin[2] + ix * a_vec[2] + iy * b_vec[2] + iz * c_vec[2]
        charge = _parse_float(tokens[charge_col]) if charge_col is not None else None
        parsed_rows.append((atom_id, symbol, x, y, z, mass, str(type_id), charge))

    if expected_atoms is not None and expected_atoms != len(parsed_rows):
        raise ValueError(f"LAMMPS data 声明 {expected_atoms} 个原子，实际读取到 {len(parsed_rows)} 个。")

    parsed_rows.sort(key=lambda item: item[0])
    formatted = [
        (symbol, x, y, z, mass, atom_id, atom_type, charge)
        for atom_id, symbol, x, y, z, mass, atom_type, charge in parsed_rows
    ]
    return _serialize_extxyz(formatted, cell, (True, True, True), origin)


def _cif_tokens(text: str) -> list[str]:
    """Tokenize CIF 1.1 text, preserving multiline semicolon blocks and quotes."""
    tokens: list[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith(";"):
            block = [line[1:]]
            index += 1
            while index < len(lines) and not lines[index].startswith(";"):
                block.append(lines[index])
                index += 1
            tokens.append("\n".join(block))
            index += 1
            continue
        pos = 0
        length = len(line)
        while pos < length:
            while pos < length and line[pos].isspace():
                pos += 1
            if pos >= length or line[pos] == "#":
                break
            ch = line[pos]
            if ch in ("'", '"'):
                quote = ch
                end = pos + 1
                while end < length:
                    if line[end] == quote and (end + 1 == length or line[end + 1].isspace()):
                        break
                    end += 1
                if end < length and line[end] == quote:
                    tokens.append(line[pos + 1:end])
                    pos = end + 1
                else:
                    tokens.append(line[pos + 1:])
                    pos = length
            else:
                start = pos
                while pos < length and not line[pos].isspace():
                    pos += 1
                tokens.append(line[start:pos])
        index += 1
    return tokens


def _cif_tag(tag: str) -> str:
    return tag.lower().replace(".", "_")


def _cif_blocks(text: str) -> list[tuple[dict[str, str], list[tuple[list[str], list[list[str]]]]]]:
    tokens = _cif_tokens(text)
    blocks: list[tuple[dict[str, str], list[tuple[list[str], list[list[str]]]]]] = []
    tags: dict[str, str] = {}
    loops: list[tuple[list[str], list[list[str]]]] = []
    in_block = False
    in_save = False
    i = 0
    n = len(tokens)
    while i < n:
        token = tokens[i]
        lower = token.lower()
        if lower.startswith("data_"):
            if in_block:
                blocks.append((tags, loops))
            tags, loops = {}, []
            in_block = True
            in_save = False
            i += 1
            continue
        if lower.startswith("save_"):
            in_save = lower != "save_"
            i += 1
            continue
        if in_save or lower in ("global_", "stop_"):
            i += 1
            continue
        if not in_block:
            in_block = True
        if lower == "loop_":
            i += 1
            headers: list[str] = []
            while i < n and tokens[i].startswith("_"):
                headers.append(_cif_tag(tokens[i]))
                i += 1
            rows: list[list[str]] = []
            width = len(headers)
            if width:
                while i < n:
                    peek = tokens[i]
                    peek_low = peek.lower()
                    if peek.startswith("_") or peek_low == "loop_" or peek_low.startswith(("data_", "save_")) or peek_low in ("global_", "stop_"):
                        break
                    if i + width > n:
                        break
                    rows.append(tokens[i:i + width])
                    i += width
                loops.append((headers, rows))
            continue
        if token.startswith("_"):
            key = _cif_tag(token)
            if i + 1 < n and not tokens[i + 1].startswith("_") and tokens[i + 1].lower() not in ("loop_", "global_", "stop_") and not tokens[i + 1].lower().startswith(("data_", "save_")):
                tags[key] = tokens[i + 1]
                i += 2
            else:
                i += 1
            continue
        i += 1
    if in_block:
        blocks.append((tags, loops))
    return blocks


def _cif_float(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned or cleaned in (".", "?"):
        return None
    cleaned = re.sub(r"\([^)]*\)$", "", cleaned)
    return _parse_float(cleaned)


def _cif_element(type_symbol: str | None, label: str | None) -> tuple[str, float]:
    for raw in (type_symbol, label):
        if not raw or raw in (".", "?"):
            continue
        match = re.match(r"^\s*([A-Za-z]+)", raw)
        if not match:
            continue
        letters = match.group(1)
        if letters in ("D", "d") or (
            raw.strip().startswith("D")
            and (len(letters) == 1 or letters[:2].lower() not in ELEMENT_BY_LOWER)
        ):
            return ("H", 2.014101778)
        if len(letters) >= 2 and letters[:2] in ELEMENT_SET:
            sym = letters[:2]
            return (sym, ATOMIC_WEIGHTS[sym])
        if len(letters) == 1 and letters.upper() in ELEMENT_SET:
            sym = letters.upper()
            return (sym, ATOMIC_WEIGHTS[sym])
        if len(letters) == 2 and letters.lower() in ELEMENT_BY_LOWER:
            sym = ELEMENT_BY_LOWER[letters.lower()]
            return (sym, ATOMIC_WEIGHTS[sym])
        if letters[0] in ELEMENT_SET:
            sym = letters[0]
            return (sym, ATOMIC_WEIGHTS[sym])
        if letters[0].upper() in ELEMENT_SET:
            sym = letters[0].upper()
            return (sym, ATOMIC_WEIGHTS[sym])
    raise ValueError(f"无法识别 CIF 原子元素：{type_symbol or label}")


def _cellpar_to_cell(a: float, b: float, c: float, alpha: float, beta: float, gamma: float) -> tuple[tuple[float, float, float], ...]:
    if not all(v > 0 for v in (a, b, c)) or not all(0 < ang < 180 for ang in (alpha, beta, gamma)):
        raise ValueError("CIF 晶胞参数无效。")
    rad = math.pi / 180.0
    cos_a = math.cos(alpha * rad)
    cos_b = math.cos(beta * rad)
    cos_g = math.cos(gamma * rad)
    sin_g = math.sin(gamma * rad)
    if sin_g <= 0:
        raise ValueError("CIF 晶胞参数无效。")
    cx = c * cos_b
    cy = c * (cos_a - cos_b * cos_g) / sin_g
    cz2 = c * c - cx * cx - cy * cy
    if cz2 <= 0:
        raise ValueError("CIF 晶胞退化，无法构建三维晶格。")
    return (
        (a, 0.0, 0.0),
        (b * cos_g, b * sin_g, 0.0),
        (cx, cy, math.sqrt(cz2)),
    )


def _parse_symop_axis(expr: str) -> tuple[float, float, float, float]:
    compact = re.sub(r"\s+", "", expr.lower())
    if not compact:
        raise UnsupportedStaticFormat(f"Empty CIF symmetry expression: {expr}")
    terms = re.findall(r"[+-]?[^+-]+", compact)
    if "".join(terms) != compact:
        raise UnsupportedStaticFormat(f"Unsupported CIF symmetry expression: {expr}")
    coeffs = {"x": 0.0, "y": 0.0, "z": 0.0}
    offset = 0.0
    for term in terms:
        var_match = re.fullmatch(r"([+-]?)(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)?\*?([xyz])(?:/(\d+(?:\.\d+)?))?", term)
        if var_match:
            sign = -1.0 if var_match.group(1) == "-" else 1.0
            factor_str = var_match.group(2)
            if factor_str is None:
                factor = 1.0
            elif "/" in factor_str:
                num, den = factor_str.split("/", 1)
                factor = float(num) / float(den)
            else:
                factor = float(factor_str)
            if var_match.group(4):
                factor /= float(var_match.group(4))
            coeffs[var_match.group(3)] += sign * factor
            continue
        frac_match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", term)
        if frac_match:
            offset += float(frac_match.group(1)) / float(frac_match.group(2))
            continue
        num_match = re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", term)
        if num_match:
            offset += float(term)
            continue
        raise UnsupportedStaticFormat(f"Unsupported CIF symmetry term: {term}")
    return (coeffs["x"], coeffs["y"], coeffs["z"], offset)


def _parse_symop(expr: str) -> tuple[tuple[float, float, float, float], ...]:
    parts = [part.strip() for part in expr.split(",")]
    if len(parts) != 3:
        raise UnsupportedStaticFormat(f"Unsupported CIF symmetry operation: {expr}")
    return tuple(_parse_symop_axis(part) for part in parts)


def _is_p1_spacegroup(tags: dict[str, str]) -> bool:
    number_raw = tags.get("_space_group_it_number") or tags.get("_symmetry_int_tables_number")
    if number_raw and number_raw not in (".", "?"):
        num = _cif_float(number_raw)
        if num is not None and abs(num - 1.0) > 1e-6:
            return False
    for key in (
        "_space_group_name_h-m_alt",
        "_symmetry_space_group_name_h-m",
        "_space_group_name_hall",
        "_symmetry_space_group_name_hall",
    ):
        value = tags.get(key)
        if not value or value in (".", "?"):
            continue
        normalized = re.sub(r"[\s_-]+", "", value).lower()
        if normalized not in ("p1",):
            return False
    return True


def _convert_cif_block(
    tags: dict[str, str],
    loops: list[tuple[list[str], list[list[str]]]],
) -> str | None:
    atom_loop: tuple[list[str], list[list[str]]] | None = None
    symop_exprs: list[str] = []
    symop_tags = {"_space_group_symop_operation_xyz", "_symmetry_equiv_pos_as_xyz"}
    for headers, rows in loops:
        header_set = set(headers)
        if {"_atom_site_fract_x", "_atom_site_fract_y", "_atom_site_fract_z"} <= header_set or {
            "_atom_site_cartn_x", "_atom_site_cartn_y", "_atom_site_cartn_z"
        } <= header_set:
            atom_loop = (headers, rows)
        for tag in symop_tags:
            if tag in header_set:
                col = headers.index(tag)
                for row in rows:
                    if row[col] not in (".", "?"):
                        symop_exprs.append(row[col])
    for tag in symop_tags:
        if not symop_exprs and tag in tags and tags[tag] not in (".", "?"):
            symop_exprs.append(tags[tag])

    if atom_loop is None:
        return None

    headers, rows = atom_loop
    if not rows:
        return None
    index = {name: pos for pos, name in enumerate(headers)}
    has_fract = "_atom_site_fract_x" in index and "_atom_site_fract_y" in index and "_atom_site_fract_z" in index
    has_cartn = "_atom_site_cartn_x" in index and "_atom_site_cartn_y" in index and "_atom_site_cartn_z" in index

    cell_values = [
        _cif_float(tags.get(tag))
        for tag in (
            "_cell_length_a", "_cell_length_b", "_cell_length_c",
            "_cell_angle_alpha", "_cell_angle_beta", "_cell_angle_gamma",
        )
    ]
    cell = None
    if all(v is not None for v in cell_values):
        a, b, c, alpha, beta, gamma = cell_values  # type: ignore[misc]
        cell = _cellpar_to_cell(a, b, c, alpha, beta, gamma)
    elif has_fract:
        raise ValueError("CIF 缺少完整晶胞参数（_cell_length_* / _cell_angle_*）。")

    type_col = index.get("_atom_site_type_symbol")
    label_col = index.get("_atom_site_label")
    occ_col = index.get("_atom_site_occupancy")

    sites: list[tuple[str, float, float, float, float]] = []
    for row in rows:
        if occ_col is not None:
            occ = _cif_float(row[occ_col])
            if occ is not None and occ <= 0:
                continue
        elem, mass = _cif_element(
            row[type_col] if type_col is not None else None,
            row[label_col] if label_col is not None else None,
        )
        if has_fract:
            fx = _cif_float(row[index["_atom_site_fract_x"]])
            fy = _cif_float(row[index["_atom_site_fract_y"]])
            fz = _cif_float(row[index["_atom_site_fract_z"]])
            if fx is None or fy is None or fz is None:
                continue
            sites.append((elem, mass, fx, fy, fz))
        elif has_cartn:
            cx = _cif_float(row[index["_atom_site_cartn_x"]])
            cy = _cif_float(row[index["_atom_site_cartn_y"]])
            cz = _cif_float(row[index["_atom_site_cartn_z"]])
            if cx is None or cy is None or cz is None:
                continue
            sites.append((elem, mass, cx, cy, cz))

    if not sites:
        return None

    if not has_fract:
        out_rows = [(elem, x, y, z, mass, None, None, None) for elem, mass, x, y, z in sites]
        pbc = (True, True, True) if cell is not None else (False, False, False)
        return _serialize_extxyz(out_rows, cell, pbc)

    assert cell is not None
    identity_op = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))
    if symop_exprs:
        symops = [_parse_symop(expr) for expr in symop_exprs]
        if len(symops) == 1 and symops[0] == identity_op and not _is_p1_spacegroup(tags):
            raise UnsupportedStaticFormat("CIF lists only identity symmetry operation for a non-P1 space group.")
    elif _is_p1_spacegroup(tags):
        symops = [identity_op]
    else:
        raise UnsupportedStaticFormat("CIF declares a non-P1 space group without explicit symmetry operations.")

    a_vec, b_vec, c_vec = cell
    dedup = len(symops) > 1
    tol_sq = 0.05 * 0.05
    seen_by_elem: dict[str, list[tuple[float, float, float]]] = {}
    expanded: list[tuple[str, float, float, float, float, int | None, str | None, float | None]] = []

    for elem, mass, fx, fy, fz in sites:
        bucket = seen_by_elem.setdefault(elem, []) if dedup else []
        for op_x, op_y, op_z in symops:
            ux = (op_x[0] * fx + op_x[1] * fy + op_x[2] * fz + op_x[3]) % 1.0
            uy = (op_y[0] * fx + op_y[1] * fy + op_y[2] * fz + op_y[3]) % 1.0
            uz = (op_z[0] * fx + op_z[1] * fy + op_z[2] * fz + op_z[3]) % 1.0
            if ux >= 1.0 - 1e-12:
                ux = 0.0
            if uy >= 1.0 - 1e-12:
                uy = 0.0
            if uz >= 1.0 - 1e-12:
                uz = 0.0
            if dedup:
                duplicate = False
                for px, py, pz in bucket:
                    dfx = ((ux - px + 0.5) % 1.0) - 0.5
                    dfy = ((uy - py + 0.5) % 1.0) - 0.5
                    dfz = ((uz - pz + 0.5) % 1.0) - 0.5
                    dx = dfx * a_vec[0] + dfy * b_vec[0] + dfz * c_vec[0]
                    dy = dfx * a_vec[1] + dfy * b_vec[1] + dfz * c_vec[1]
                    dz = dfx * a_vec[2] + dfy * b_vec[2] + dfz * c_vec[2]
                    if dx * dx + dy * dy + dz * dz < tol_sq:
                        duplicate = True
                        break
                if duplicate:
                    continue
                bucket.append((ux, uy, uz))
            x = ux * a_vec[0] + uy * b_vec[0] + uz * c_vec[0]
            y = ux * a_vec[1] + uy * b_vec[1] + uz * c_vec[1]
            z = ux * a_vec[2] + uy * b_vec[2] + uz * c_vec[2]
            expanded.append((elem, x, y, z, mass, None, None, None))
            if len(expanded) > MAX_ATOMS:
                raise ValueError("每帧原子数必须为 1–1000000")

    return _serialize_extxyz(expanded, cell, (True, True, True))


def convert_cif(text: str) -> str:
    frames: list[str] = []
    total_bytes = 0
    for tags, loops in _cif_blocks(text):
        frame = _convert_cif_block(tags, loops)
        if frame is not None:
            total_bytes += len(frame.encode("utf-8"))
            if total_bytes > MAX_OUTPUT_BYTES:
                raise ValueError("Static conversion exceeds 64 MiB")
            frames.append(frame)
    if not frames:
        raise ValueError("没有结构帧")
    return "".join(frames)


def convert(args: dict[str, Any]) -> str:
    fmt = args.get("format")
    if fmt == "lammps-data":
        return convert_lammps_data(
            args["text"],
            args.get("elements") or [],
            args.get("units") or "metal",
            args.get("atomStyle") or "auto",
        )
    if fmt == "cif":
        return convert_cif(args["text"])
    raise UnsupportedStaticFormat(f"Unsupported format for built-in converter: {fmt}")
