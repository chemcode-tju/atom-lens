"""Atom Lens script API v1. No viewer, file-format or plotting-library dependency."""
from __future__ import annotations

import json
import itertools
import math
import re
import sys
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

FORMAT = "atom-lens.analysis/1"


def _number(value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Plot and structure values must be finite")
    return value


def _numbers(values: Iterable[float]) -> list[float]:
    return [_number(value) for value in values]


def _label(value: str) -> str:
    if not isinstance(value, str) or not 0 < len(value.strip()) <= 160:
        raise ValueError("Use a non-empty label of at most 160 characters")
    return value.strip()


def _row(values: Sequence[float]) -> str:
    if len(values) != 3:
        raise ValueError("Expected three components")
    return " ".join(str(_number(v)) for v in values)


def _link(value: Any) -> int | list[int] | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple, range, set)):
        if not value:
            return None
        return list(dict.fromkeys(_index(v) for v in value))
    return _index(value)


def _index(value: Any) -> int:
    if isinstance(value, bool) or int(value) != value or value < 1:
        raise ValueError("Structure links use positive, one-based frame numbers")
    return int(value)


def distance(frame: dict, a: int, b: int) -> float:
    """Minimum-image distance for axis-aligned cells, respecting each periodic axis."""
    x, y = (frame["positions"][_index(index)-1] for index in (a, b))
    delta = [v-w for v, w in zip(x, y)]
    for i, periodic in enumerate(frame["pbc"]):
        if periodic:
            vector = frame["cell"][i]
            if not vector[i] or any(abs(vector[j]) > 1e-9 for j in range(3) if j != i):
                raise ValueError("This example needs an axis-aligned cell. Use an ASE script for skew cells.")
            delta[i] = math.remainder(delta[i], vector[i])
    return math.hypot(*delta)


class Lattice:
    """Row-vector cell and dual basis for standalone scripts, including tilted slabs."""

    def __init__(self, cell: Sequence, pbc: Sequence = (True, True, True)) -> None:
        if cell is None or len(cell) != 3 or any(len(row) != 3 for row in cell) or len(pbc) != 3:
            raise ValueError("Expected three lattice vectors and periodic flags")
        self.cell = [_numbers(row) for row in cell]
        self.pbc = tuple(pbc)
        normals = []
        for i in range(3):
            (a, b, c), (x, y, z) = self.cell[i-2], self.cell[i-1]
            normals.append([b*z-c*y, c*x-a*z, a*y-b*x])
        determinant = sum(a*b for a, b in zip(self.cell[0], normals[0]))
        if abs(determinant) < 1e-10:
            raise ValueError("Singular simulation cell")
        self.volume = abs(determinant)
        self.dual = [[v/determinant for v in row] for row in normals]
        self.heights = [1/math.hypot(*row) for row in self.dual]
        self.orthogonal = all(abs(sum(x*y for x, y in zip(a, b))) < 1e-10
                              for a, b in itertools.combinations(self.cell, 2))

    def fractional(self, point: Sequence[float]) -> list[float]:
        x, y, z = point
        return [x*a+y*b+z*c for a, b, c in self.dual]

    def cartesian(self, point: Sequence[float]) -> list[float]:
        x, y, z = point
        return [x*a+y*b+z*c for a, b, c in zip(*self.cell)]

    def separation(self, a: Sequence[float], b: Sequence[float]) -> float:
        """A shorter image must fit inside the candidate radius along every face normal."""
        delta = self.fractional([x-y for x, y in zip(a, b)])
        reduced = [v-round(v) if p else v for v, p in zip(delta, self.pbc)]
        best = math.hypot(*self.cartesian(reduced))
        if self.orthogonal:
            return best
        ranges = [range(math.ceil(v-best/h), math.floor(v+best/h)+1) if p else range(1)
                  for v, h, p in zip(reduced, self.heights, self.pbc)]
        if math.prod(map(len, ranges)) > 100000:
            raise ValueError("Cell too skewed for image search")
        for shift in itertools.product(*ranges):
            best = min(best, math.hypot(*self.cartesian([v-i for v, i in zip(reduced, shift)])))
        return best


class Analysis:
    """A report builder. A frame number refers to the input or an added frame, never x."""

    def __init__(self, title: str, path: Path, *, count: int = 0, selection: Sequence[int] = (),
                 companion: Path | None = None, frame_sink: Callable[[str], None] | None = None,
                 frame_reader: Callable[[], Iterator[dict]] | None = None) -> None:
        self.title = _label(title)
        self.path = Path(path)
        self.companion = companion
        self.count = count
        self.selection = tuple(selection)
        self._frames: list[str] = []
        self._frame_sink = frame_sink
        self._frame_reader = frame_reader
        self._frame_count = 0
        self.frame_labels: list[str] = []
        self.plots: list[dict] = []
        self.warnings: list[str] = []

    def frames(self) -> Iterator[dict]:
        """Iterate an indexed trajectory snapshot, in source order, with one-based numbers."""
        if not self.count:
            raise ValueError("frames() requires a trajectory input")
        if self._frame_reader:
            yield from self._frame_reader()
            return
        with self.path.open(encoding="utf-8") as stream:
            previous = 0
            for line in stream:
                record = json.loads(line)
                if not previous < record["number"] <= self.count:
                    raise ValueError("Unexpected frame order")
                previous = record["number"]
                yield record

    def match_times(self, times: Sequence[float], frame_interval_fs: float = 0., first_time_fs: float = 0.,
                    tolerance_fs: float = 1e-6) -> tuple[list[int], list[int]]:
        """Return zero-based table rows and original one-based frames. No interpolation."""
        from bisect import bisect_left

        if (not times or not all(map(math.isfinite, times)) or frame_interval_fs < 0 or tolerance_fs < 0
                or any(a >= b for a, b in zip(times, times[1:]))):
            raise ValueError("Use strictly increasing sample times and check the frame interval")
        frame_count = 0
        matched, links = [], []
        previous = -math.inf
        for frame_count, frame in enumerate(self.frames(), 1):
            number = frame["number"]
            if frame_interval_fs:
                target = first_time_fs + (number-1)*frame_interval_fs
            else:
                if frame["info"].get("time_fs") is None:
                    raise ValueError("Missing time_fs. Enter the saved frame interval and first time in fs.")
                target = float(frame["info"]["time_fs"])
            if not math.isfinite(target) or target <= previous:
                raise ValueError("Expected strictly increasing frame times")
            previous = target
            index = bisect_left(times, target)
            hits = [k for k in (index-1, index) if 0 <= k < len(times) and
                    math.isclose(times[k], target, rel_tol=1e-12, abs_tol=tolerance_fs)]
            if not hits:
                continue
            if len(hits) > 1 or (matched and hits[0] == matched[-1]):
                raise ValueError("Ambiguous frame times. Check units and precision.")
            matched.append(hits[0])
            links.append(number)
        if not links or (len(links) == 1 and len(times) > 1 and frame_count > 1):
            raise ValueError("Too few matching times. Check fs per unit, first frame time and interval.")
        if len(links) < frame_count:
            self.warnings.append(f"Only {len(links)} of {frame_count} frames have matching timestamps.")
        return matched, links

    def add_frame(self, symbols: Sequence[str], positions: Sequence, cell: Sequence | None = None,
                  pbc: Sequence[bool] | None = None, *, forces: Sequence | None = None,
                  **scalars: float) -> int:
        """Embed a portable structure and return its one-based link."""
        if self.count:
            raise ValueError("A trajectory report links to the original frames")
        size = len(symbols)
        if not size or size != len(positions) or (forces is not None and size != len(forces)):
            raise ValueError("Different atom, position or force counts")
        fields = ["Properties=species:S:1:pos:R:3" + (":forces:R:3" if forces is not None else "")]
        if cell is not None:
            if len(cell) != 3:
                raise ValueError("Expected a 3×3 cell")
            fields.append('Lattice="' + " ".join(_row(vector) for vector in cell) + '"')
        if pbc is None:
            pbc = [cell is not None] * 3
        if len(pbc) != 3 or (any(pbc) and cell is None):
            raise ValueError("Check the cell and periodic axes")
        fields.append('pbc="' + " ".join("T" if axis else "F" for axis in pbc) + '"')
        for key, value in scalars.items():
            if not re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*", key) or key.lower() in ("properties", "lattice", "pbc"):
                raise ValueError("Invalid frame field")
            fields.append(f"{key}={_number(value)}")
        lines = [str(size), " ".join(fields)]
        for index, symbol in enumerate(symbols):
            if not re.fullmatch("[A-Z][a-z]?", symbol):
                raise ValueError(f"Invalid element {symbol}")
            force = "" if forces is None else " " + _row(forces[index])
            lines.append(f"{symbol} {_row(positions[index])}{force}")
        text = "\n".join(lines) + "\n"
        if self._frame_sink is None:
            self._frames.append(text)
        else:
            self._frame_sink(text)
        self._frame_count += 1
        return self._frame_count

    def add_atoms(self, atoms: Any, **scalars: float) -> int:
        """Accept ASE Atoms when running in a scientific Python environment."""
        cell = atoms.cell if atoms.cell.rank == 3 else None
        return self.add_frame(atoms.get_chemical_symbols(), atoms.positions, cell, atoms.pbc, **scalars)

    def _plot(self, kind: str, title: str, x_label: str, y_label: str, x: Iterable, y: Iterable,
              links: Iterable, **options: Any) -> None:
        xs, ys = _numbers(x), _numbers(y)
        refs = [_link(entry) for entry in links]
        if not refs or (kind != "heatmap" and not len(xs) == len(ys) == len(refs)):
            raise ValueError("Provide one link per point or heatmap cell")
        self.plots.append(dict(kind=kind, title=_label(title), xLabel=_label(x_label), yLabel=_label(y_label),
                               x=xs, y=ys, links=refs, **options))

    def line(self, title: str, x_label: str, y_label: str, x: Iterable, y: Iterable, links: Iterable) -> None:
        self._plot("line", title, x_label, y_label, x, y, links)

    def scatter(self, title: str, x_label: str, y_label: str, x: Iterable, y: Iterable, links: Iterable) -> None:
        self._plot("scatter", title, x_label, y_label, x, y, links)

    def heatmap(self, title: str, x_label: str, y_label: str, color_label: str, x_edges: Iterable,
                y_edges: Iterable, values: Iterable, links: Iterable) -> None:
        """Use increasing edges and flat rows, starting at the bottom left, x varying fastest."""
        xs, ys, data, refs = _numbers(x_edges), _numbers(y_edges), _numbers(values), list(links)
        for axis in (xs, ys):
            if len(axis) < 2 or any(a >= b for a, b in zip(axis, axis[1:])):
                raise ValueError("Heatmap edges must be strictly increasing")
        if not (len(data) == len(refs) == (len(xs) - 1) * (len(ys) - 1)):
            raise ValueError("Heatmap grid, values and links have different sizes")
        self._plot("heatmap", title, x_label, y_label, xs, ys, refs, colorLabel=_label(color_label), values=data)

    def histogram2d(self, title: str, x_label: str, y_label: str, x: Iterable, y: Iterable,
                    links: Iterable, bins: int = 24) -> None:
        """Count observations and retain all contributing structures, including boundary points."""
        xs, ys, refs = _numbers(x), _numbers(y), list(links)
        if not xs or not len(xs) == len(ys) == len(refs) or not 2 <= bins <= 256:
            raise ValueError("Provide matching observations and links, with 2–256 bins")

        def edges(values: list[float]) -> list[float]:
            low, high = min(values), max(values)
            if high == low:
                low, high = low - 0.5, high + 0.5
            return [low + (high - low) * i / bins for i in range(bins)] + [high]

        from bisect import bisect_right
        xe, ye = edges(xs), edges(ys)
        hits: list[list[int]] = [[] for _ in range(bins * bins)]
        for a, b, link in zip(xs, ys, refs):
            col = min(bins - 1, bisect_right(xe, a) - 1)
            row = min(bins - 1, bisect_right(ye, b) - 1)
            hits[row * bins + col].append(link)
        self.heatmap(title, x_label, y_label, "Count", xe, ye, map(len, hits), hits)

    def result(self) -> dict:
        total = self.count or self._frame_count
        if not total or not self.plots:
            raise ValueError("Analysis requires structures and at least one plot")
        for plot in self.plots:
            for entry in plot["links"]:
                if entry is not None and (max(entry) if isinstance(entry, list) else entry) > total:
                    raise ValueError(f"Frame link outside 1–{total}")
        source = {"kind": "current" if self.count or self._frame_sink else "embedded", "count": total}
        result = dict(format=FORMAT, title=self.title, source=source, plots=self.plots, warnings=self.warnings)
        if self.frame_labels:
            if len(self.frame_labels) != total:
                raise ValueError("Provide one display label per source frame")
            result["frameLabels"] = [_label(name) for name in self.frame_labels]
        if source["kind"] == "embedded":
            result["frames"] = self._frames
        return result


def export(analyze: Callable, input_path: Path, output_path: Path, **parameters: Any) -> None:
    """Create a standalone data file from a local file/directory without launching Atom Lens."""
    report = Analysis(analyze.__globals__.get("title", "Analysis"), Path(input_path))
    analyze(report, **parameters)
    _save(report.result(), analyze, parameters, output_path)


def export_trajectory(analyze: Callable, input_path: Path, output_path: Path, *,
                      selection: Sequence[int] = (), companion: Path | None = None, **parameters: Any) -> None:
    """Offline alternative for agents using ASE. Only for trajectories in stable atom order."""
    from io import StringIO
    from tempfile import TemporaryDirectory

    from ase.io import iread, write

    with TemporaryDirectory(prefix="lens-frames-") as folder:
        snapshot = Path(folder) / "frames.jsonl"
        frames = []
        identity = None
        with snapshot.open("w", encoding="utf-8") as stream:
            for number, atoms in enumerate(iread(input_path, index=":"), 1):
                elements = atoms.get_chemical_symbols()
                ids = atoms.arrays.get("id")
                identifiers = ids.tolist() if ids is not None else [None] * len(elements)
                if identity is None:
                    identity = elements, identifiers
                if identity != (elements, identifiers):
                    raise ValueError("Keep atom order stable for offline ASE export")
                if any(_index(i) > len(elements) for i in selection):
                    raise ValueError("Selected atom is missing")
                fields = {}
                info = dict(atoms.info)
                arrays = dict(atoms.arrays)
                if atoms.calc is not None:
                    for key, value in atoms.calc.results.items():
                        if getattr(value, "ndim", 0) == 0:
                            info[key] = value
                        elif key in {"forces", "charges", "magmoms", "stresses", "energies"}:
                            arrays[key] = value
                for key, array in arrays.items():
                    if key in ("positions", "numbers") or len(array) != len(elements):
                        continue
                    kind = {"f": "R", "i": "I", "u": "I", "b": "L"}.get(array.dtype.kind, "S")
                    fields[key] = dict(data=array.ravel().tolist(), type=kind, width=array.size // len(elements))
                record = dict(number=number, selection=list(selection), positions=atoms.positions.tolist(),
                              elements=elements, ids=identifiers, cell=atoms.cell.tolist(), pbc=atoms.pbc.tolist(),
                              fields=fields, info=info)
                stream.write(json.dumps(record, allow_nan=False, default=lambda v: v.tolist()) + "\n")
                buffer = StringIO()
                write(buffer, atoms, format="extxyz")
                frames.append(buffer.getvalue())
        if not frames:
            raise ValueError("No input frames")
        report = Analysis(analyze.__globals__.get("title", "Analysis"), snapshot, count=len(frames),
                          selection=selection, companion=companion)
        analyze(report, **parameters)
        data = report.result()
        data["source"]["kind"] = "embedded"
        data["frames"] = frames
        _save(data, analyze, parameters, output_path, selection)


def _save(data: dict, analyze: Callable, parameters: dict, output_path: Path, selection: Sequence[int] = ()) -> None:
    import hashlib
    import inspect
    source = inspect.getsourcefile(analyze)
    namespace = analyze.__globals__
    data["provenance"] = dict(analysis_id=namespace.get("analysis_id"), version=namespace.get("version"),
                              selection=list(selection))
    values = inspect.signature(analyze).bind(None, **parameters)
    values.apply_defaults()
    data["provenance"]["parameters"] = dict(list(values.arguments.items())[1:])
    if source and Path(source).is_file():
        data["provenance"]["digest"] = hashlib.sha256(Path(source).read_bytes()).hexdigest()
    encoded = json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > 64 * 1024 * 1024:
        raise ValueError("Report exceeds 64 MiB. Sample fewer frames.")
    with Path(output_path).open("xb") as output:
        output.write(encoded)


def run_script(job: dict, frame_sink: Callable[[str], None] | None = None, *,
               frame_reader: Callable[[], Iterator[dict]] | None = None) -> None:
    """Run a reviewed snapshot. A server-side sink can keep linked frames out of the plot payload."""
    import runpy
    sys.modules["atomlens_analysis"] = sys.modules[__name__]
    script = runpy.run_path("script.py", run_name="atom_lens_user")
    report = Analysis(script["title"], Path(job["path"]), count=job["count"], selection=job["selection"],
                      companion=Path(job["companion"]) if "companion" in job else None,
                      frame_sink=frame_sink, frame_reader=frame_reader)
    script["analyze"](report, **job["parameters"])
    with Path("result.json").open("w", encoding="utf-8") as stream:
        json.dump(report.result(), stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


if __name__ == "__main__":
    run_script(json.load(sys.stdin))
