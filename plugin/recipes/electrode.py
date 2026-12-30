"""Constant-potential MD diagnostics aligned with saved structures."""
from __future__ import annotations

# Configuration
analysis_id = "examples.electrode-trace"
title = "Electrode potential"
title_zh = "电极电势与电子数"
version = "1.0"
mode = "trajectory"
companion = "trace.csv"
file_patterns = "trace.csv electrode.csv potential.csv"
description = "Match time_fs, U_V and electron to the open trajectory. For frames without time_fs, enter the saved interval and first time in fs. Optional energy and temperature columns are detected."
description_zh = "读取 time_fs、U_V 和 electron，自动识别能量与温度列。轨迹没有 time_fs 时填写相邻保存帧的时间间隔和首帧时间。"
label_frame_interval_fs = "Frame interval (fs)"
label_zh_frame_interval_fs = "保存间隔（fs）"
label_first_time_fs = "First frame (fs)"
label_zh_first_time_fs = "首帧时间（fs）"
input_path = "atoms.traj"
companion_path = "trace.csv"
output_path = "potential.lens.json"

import csv
from pathlib import Path
from atomlens_analysis import Analysis, export_trajectory


def analyze(ctx: Analysis, frame_interval_fs: float = 0., first_time_fs: float = 0.) -> None:
    if ctx.companion is None:
        raise ValueError("Choose a trace.csv file")
    with ctx.companion.open(encoding="utf-8-sig", newline="") as stream:
        table = csv.DictReader(stream)
        fields = table.fieldnames or []
        if len(set(fields)) != len(fields) or not {"time_fs", "U_V", "electron"} <= set(fields):
            raise ValueError("Expected unique columns including time_fs, U_V, electron")
        names = {"U_V": "Potential (V)", "electron": "Electron (e)", "model_eV": "Model energy (eV)",
                 "bias_eV": "Bias (eV)", "T_K": "Temperature (K)"}
        series = {name: [] for name in names if name in fields}
        times = []
        for row in table:
            try:
                times.append(float(row["time_fs"]))
                for key, data in series.items():
                    data.append(float(row[key]))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Check numeric columns in row {table.line_num}") from exc
    rows, links = ctx.match_times(times, frame_interval_fs, first_time_fs)
    x = [times[i] for i in rows]
    for name, data in series.items():
        ctx.line(names[name], "Time (fs)", names[name], x, [data[i] for i in rows], links)
    ctx.scatter("Electron vs. potential", "Potential (V)", "Electron (e)",
                [series["U_V"][i] for i in rows], [series["electron"][i] for i in rows], links)


if __name__ == "__main__":
    export_trajectory(analyze, Path(input_path), Path(output_path), companion=Path(companion_path))
