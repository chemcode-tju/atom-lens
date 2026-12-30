"""Time-align a PLUMED-style COLVAR with an already open trajectory."""
from __future__ import annotations

# Configuration
analysis_id = "examples.colvar"
title = "PLUMED · COLVAR"
title_zh = "增强采样 · COLVAR"
version = "1.0"
mode = "trajectory"
companion = "COLVAR"
file_patterns = "COLVAR COLVAR.* COLVAR_* *.colvar *.colvar.gz"
description = "Choose two columns numbered from 1 after time. Set fs per time unit (ps = 1000, fs = 1). Frame interval 0 reads time_fs. Otherwise enter the saved frame interval and first frame time in fs."
description_zh = "从 time 后第 1 列起选两个变量。时间单位填每单位的 fs 数（ps 填 1000）。帧间隔为 0 时读取 time_fs，否则按首帧时间和保存间隔匹配。"
label_first_cv = "First CV column"
label_zh_first_cv = "第一变量列"
label_second_cv = "Second CV column"
label_zh_second_cv = "第二变量列"
label_fs_per_unit = "fs per time unit"
label_zh_fs_per_unit = "时间单位（fs）"
label_bins = "Bins"
label_zh_bins = "分箱数"
label_frame_interval_fs = "Frame interval (fs)"
label_zh_frame_interval_fs = "保存间隔（fs）"
label_first_time_fs = "First frame (fs)"
label_zh_first_time_fs = "首帧时间（fs）"
input_path = "atoms.traj"
companion_path = "COLVAR"
output_path = "colvar.lens.json"

import gzip
import math
from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory


def read_columns(path: Path, first: int, second: int) -> tuple:
    labels, columns, times, values = [], [], [], []
    compressed = path.suffix.lower() == ".gz"
    source = gzip.open(path, "rt", encoding="utf-8") if compressed else path.open(encoding="utf-8")
    with source as stream:
        for line_number, line in enumerate(stream, 1):
            tokens = line.split()
            if tokens[:2] == ["#!", "FIELDS"]:
                fields = tokens[2:]
                if fields == labels:
                    continue
                if labels or not fields or fields[0] != "time" or len(set(fields)) != len(fields):
                    raise ValueError(f"Check time and consistent #! FIELDS at line {line_number}")
                labels = fields
                if not 1 <= first < len(fields) or not 0 <= second < len(fields):
                    raise ValueError(f"Choose columns 1–{len(fields)-1} after time, or 0 to omit the second")
                columns = list(dict.fromkeys([first]+([second] if second else [])+
                                             [i for i, name in enumerate(labels) if name.endswith(".bias")][:4]))
                values = [[] for _ in columns]
            if not tokens or tokens[0].startswith("#"):
                continue
            if not labels or len(tokens) != len(labels):
                raise ValueError(f"Expected #! FIELDS time … and complete rows. Check line {line_number}")
            row = [float(tokens[i]) for i in [0, *columns]]
            if not all(map(math.isfinite, row)) or (times and row[0] <= times[-1]):
                raise ValueError(f"Check nonfinite data or overlapping restart times at line {line_number}")
            times.append(row[0])
            for series, value in zip(values, row[1:]):
                series.append(value)
    if not times:
        raise ValueError("No COLVAR samples")
    return times, [labels[i] for i in columns], values


def analyze(ctx: Analysis, first_cv: int = 1, second_cv: int = 2, fs_per_unit: float = 1.,
            frame_interval_fs: float = 0., first_time_fs: float = 0., bins: int = 24) -> None:
    if ctx.companion is None or fs_per_unit <= 0 or frame_interval_fs < 0:
        raise ValueError("Choose COLVAR and check the time settings")
    times, names, values = read_columns(ctx.companion, first_cv, second_cv)
    times = [t*fs_per_unit for t in times]
    matched, links = ctx.match_times(times, frame_interval_fs, first_time_fs, 1e-6*fs_per_unit)
    x = [times[i] for i in matched]
    for name, series in zip(names, values):
        ctx.line(f"{name} · {len(links)} matched frames", "Time (fs)", name, x, [series[i] for i in matched], links)
    if second_cv and second_cv != first_cv:
        ctx.histogram2d("Matched frames · raw biased counts", names[0], names[1],
                        [values[0][i] for i in matched], [values[1][i] for i in matched], links, bins)
    if len(matched) != len(times):
        all_links = [None] * len(times)
        for index, number in zip(matched, links):
            all_links[index] = number
        ctx.line(f"{names[0]} · all {len(times)} samples", "Time (fs)", names[0], times, values[0], all_links)
    ctx.warnings.append(f"{len(links)} of {len(times)} samples matched. Raw COLVAR units except time. No reweighting.")


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path), companion=Path(companion_path))
