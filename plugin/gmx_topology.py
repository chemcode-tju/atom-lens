"""Extract ordered atom metadata with GROMACS or an isolated MDAnalysis reader."""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

hidden_console = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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
    roots: list[Path] = []
    for base_name in (
        "miniconda3",
        "miniforge3",
        "anaconda3",
        "micromamba",
        "software/miniconda3",
        "software/miniforge3",
        ".conda",
    ):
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
    return roots


def environments() -> list[Path]:
    subdirs = (
        "miniconda3/envs/gmx-md",
        "software/miniconda3/envs/gmx-analysis",
        ".conda/envs/gmx-analysis",
    )
    if sys.platform == "win32":
        subdirs = (
            "miniconda3",
            "miniforge3",
            "anaconda3",
            "miniconda3/envs/gmx-md",
            "miniconda3/envs/gmx-analysis",
            "miniforge3/envs/gmx-md",
            "miniforge3/envs/gmx-analysis",
            "software/miniconda3/envs/gmx-analysis",
            ".conda/envs/gmx-analysis",
        )
    return list(dict.fromkeys([Path(sys.prefix), *(Path.home() / subdir for subdir in subdirs), *_conda_env_roots()]))


def gmx_candidates() -> list[Path | str | None]:
    names = ("gmx", "gmx_mpi", "gmx_d", "gmx_mpi_d")
    if sys.platform == "win32":
        return [
            os.getenv("STRUCTURE_VIEWER_GMX"),
            *(p / rel for p in environments() for name in names for rel in (f"Library/bin/{name}.exe", f"bin/{name}.exe")),
            *(shutil.which(name) for name in names),
        ]
    system_dirs = (
        Path("/usr/local/gromacs/bin"),
        Path("/opt/gromacs/bin"),
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    )
    return [
        os.getenv("STRUCTURE_VIEWER_GMX"),
        *(p / "bin" / name for p in environments() for name in names),
        *(shutil.which(name) for name in names),
        *(directory / name for directory in system_dirs for name in names),
    ]


def find_gmx() -> str | None:
    return next((str(p) for p in gmx_candidates() if _safe_is_file(p)), None)


def mda_python_candidates() -> list[Path | str | None]:
    if sys.platform == "win32":
        return [os.getenv("STRUCTURE_VIEWER_MDA_PYTHON"), sys.executable, shutil.which("python"),
                *(p / "python.exe" for p in environments())]
    return [os.getenv("STRUCTURE_VIEWER_MDA_PYTHON"), sys.executable, *(p / "bin/python" for p in environments())]


def has_mdanalysis() -> bool:
    configured = os.getenv("STRUCTURE_VIEWER_MDA_PYTHON")
    if _safe_is_file(configured):
        return True
    if importlib.util.find_spec("MDAnalysis") is not None:
        return True
    for env in environments():
        if sys.platform == "win32":
            if _safe_is_dir(env / "Lib/site-packages/MDAnalysis"):
                return True
        else:
            lib = env / "lib"
            if _safe_is_dir(lib):
                try:
                    if any(_safe_is_dir(path) for path in lib.glob("python*/site-packages/MDAnalysis")):
                        return True
                except OSError:
                    pass
    return False


def tpr_metadata(path: Path) -> dict:
    executable = find_gmx()
    if not executable:
        raise ValueError("当前主机未检测到 GROMACS（gmx），无法读取 TPR。请改配同目录的 GRO 文件打开，或在服务器设置中指定含 GROMACS 的 Python 环境（或设置 STRUCTURE_VIEWER_GMX）。")
    result = subprocess.run([executable, "dump", "-sys", "-s", str(path)], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=120, creationflags=hidden_console)
    if result.returncode:
        raise ValueError(f"GROMACS could not read the TPR: {result.stderr[-1500:]}")
    return parse_tpr_dump(result.stdout)


def parse_tpr_dump(text: str) -> dict:
    """Retain ordered source types, atom names and residues from gmx dump -sys."""
    atoms = []
    residue_indices = []
    for match in re.finditer(r"^\s*atom\[\s*(\d+)\]=\{(type=[^\n]+)\}", text, re.M):
        if int(match[1]) != len(atoms):
            raise ValueError("Unexpected TPR atom order")
        fields = dict(re.findall(r"(\w+)\s*=\s*([^,}]+)", match[2]))
        atoms.append(dict(number=int(fields["atomnumber"]), mass=float(fields["m"]),
                          type=fields["type"].strip(), charge=float(fields["q"])))
        residue_indices.append(int(fields["resind"]))
    if not atoms:
        raise ValueError("No atomic metadata in TPR")
    names = {int(m[1]): m[2] for m in re.finditer(r'^\s*atom\[\s*(\d+)\]=\{name="([^"]*)"', text, re.M)}
    types = {int(m[1]): m[2] for m in re.finditer(r'^\s*type\[\s*(\d+)\]=\{name="([^"]*)"', text, re.M)}
    residues = {int(m[1]): (m[2], int(m[3])) for m in re.finditer(r'^\s*residue\[\s*(\d+)\]=\{name="([^"]*)",\s*nr=\s*(-?\d+)', text, re.M)}
    for index, atom in enumerate(atoms):
        if index in names:
            atom["name"] = names[index]
        if index in types:
            atom["typeName"] = types[index]
        if residue_indices[index] in residues:
            atom["residue"], atom["resid"] = residues[residue_indices[index]]
    match = re.search(r"^\s*pbc\s*=\s*(\S+)", text, re.M)
    boundaries = {"xyz": [True]*3, "xy": [True, True, False], "no": [False]*3}
    if not match or match[1].lower() not in boundaries:
        raise ValueError("Unsupported or missing TPR periodic boundary mode")
    return {"atoms": atoms, "pbc": boundaries[match[1].lower()]}


def read_top(path: Path) -> list[dict]:
    import MDAnalysis as mda
    from MDAnalysis.topology import ITPParser
    roots = [Path(sys.prefix) / "share/gromacs/top", *(p / "share/gromacs/top" for p in environments())]
    if sys.platform == "win32":
        roots.extend([Path(sys.prefix) / "Library/share/gromacs/top",
                      *(p / "Library/share/gromacs/top" for p in environments())])
    if os.getenv("GMXLIB"):
        roots.insert(0, Path(os.environ["GMXLIB"]))
    library = next((p.resolve() for p in roots if p.is_dir()), path.parent)
    directory = path.parent.resolve()

    class ScopedIncludes(ITPParser.GmxTopIterator):
        def find_path(self, name):
            if hasattr(name, "name"):  # The already opened root TOP.
                return str(path)
            relative = Path(name)
            if relative.is_absolute() or relative.suffix.lower() != ".itp":
                raise ValueError(f"Unsupported topology include: {name}")
            current = Path(getattr(self.current_file, "name", str(self.current_file))).parent
            for base in (current, library):
                candidate = (base / relative).resolve()
                if (candidate.is_relative_to(directory) or candidate.is_relative_to(library)) and candidate.is_file():
                    return str(candidate)
            raise ValueError(f"Missing topology include {name}. Select its ITP file as well, or open the TOP by path.")
    ITPParser.GmxTopIterator = ScopedIncludes  # Only inside this short-lived worker.
    u = mda.Universe(str(path), topology_format="ITP", include_dir=str(library), infer_system=False)
    return [dict(name=a.name, residue=a.resname, resid=int(a.resid), type=str(a.type),
                 mass=float(a.mass), charge=float(a.charge)) for a in u.atoms]


def metadata(path: Path) -> dict:
    if path.suffix.lower() == ".tpr":
        return tpr_metadata(path)
    if path.suffix.lower() != ".top":
        raise ValueError("Select a TOP or TPR file")
    environment = {**os.environ, "PYTHONUTF8": "1"}
    for executable in dict.fromkeys(str(p) for p in mda_python_candidates() if _safe_is_file(p)):
        result = subprocess.run([executable, __file__], input=str(path), text=True, encoding="utf-8",
                                errors="replace", capture_output=True, timeout=120, env=environment,
                                creationflags=hidden_console)
        if result.returncode == 42:
            continue
        if result.returncode:
            raise ValueError((result.stderr.strip().splitlines() or ["TOP conversion failed"])[-1])
        return {"atoms": json.loads(result.stdout)}
    raise ValueError("当前主机未检测到 MDAnalysis，无法解析 TOP 拓扑。可直接打开 GRO 文件，或在服务器设置中指定含 MDAnalysis 的 Python 环境（或设置 STRUCTURE_VIEWER_MDA_PYTHON）。")


def topology_request(params: dict[str, Any]) -> dict:
    args = params["arguments"]
    if args.get("token"):
        path = Path(params["_meta"]["openai/resource"]["path"])
        from trajectory import file_version
        from file_snapshot import is_snapshot, open_snapshot
        version = args.get("version")
        if is_snapshot(version):
            with open_snapshot(path, version) as (_, snapshot):
                if path.stat().st_size != snapshot.size:
                    raise ValueError("Topology changed; reopen it.")
                result = metadata(path)
                if path.stat().st_size != snapshot.size:
                    raise ValueError("Topology changed; reopen it.")
                return result
        if file_version(path.stat()) != version:
            raise ValueError("Topology changed; reopen it.")
        result = metadata(path)
        if file_version(path.stat()) != version:
            raise ValueError("Topology changed; reopen it.")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            primary = None
            for item in args.get("files", []):
                name = item["name"]
                if Path(name).name != name or Path(name).suffix.lower() not in {".tpr", ".top", ".itp"}:
                    raise ValueError("Invalid topology filename")
                candidate = Path(tmp)/name
                with candidate.open("xb") as f:
                    f.write(base64.b64decode(item["data"], validate=True))
                if candidate.suffix.lower() != ".itp":
                    if primary is not None:
                        raise ValueError("Select one topology")
                    primary = candidate
            if primary is None:
                raise ValueError("Missing TOP/TPR")
            result = metadata(primary)
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(read_top(Path(sys.stdin.read())), allow_nan=False))
    except ImportError:
        sys.exit(42)
