"""Isolated Python child for a single approved analysis on the data host."""
from __future__ import annotations

import json
import struct
import sys
import zlib
from pathlib import Path
from typing import Iterator

# Only the temporary runtime comes before site packages. Never import from the data directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from atomlens_analysis import run_script


def checked_input(value: str, directory: bool = False) -> Path:
    path = Path(value).expanduser()
    if (not path.is_absolute() or "archive" in path.parts or "archive" in path.resolve().parts
            or not (path.is_dir() if directory else path.is_file())):
        raise ValueError("Choose an existing server folder" if directory else "Choose an existing server file")
    return path


def check_versions(job: dict) -> None:
    """Recheck even when a script stops iterating early or uses only its companion."""
    from trajectory import file_version

    for item in job["trajectory"]["files"]:
        path = checked_input(item["path"])
        if file_version(path.stat()) != item["version"]:
            raise ValueError("Trajectory changed. Reopen it before analyzing.")


def snapshot(job: dict) -> Iterator[dict]:
    """Use the viewer's parser and atom remapping without staging a decoded trajectory."""
    from analysis_service import frame_records
    from path_access import StructurePaths
    from structure_discovery import metadata_text

    data = job["trajectory"]
    paths = StructurePaths()
    primary, *others = data["files"]
    # Reuse exactly the files in the open tab. Rediscovery could pair a newly created sibling.
    file = paths.open(primary["path"])["file"]
    file["companions"] = []
    for item in others:
        path = Path(item["path"])
        if item.get("metadata"):
            companion = {"name": path.name + ".metadata.in", "metadataText": metadata_text(path)}
        else:
            companion = paths.open(str(path), companion=True)["file"]
        file["companions"].append(companion)
    request = dict(count=job["count"], selection=job["selection"], initial=data["initial"], **job["range"])
    yield from frame_records({"file": file, "args": {}, "snapshot": request}, paths)


def main() -> None:
    job = json.loads(Path("job.json").read_bytes())
    if job["count"]:
        if "companion" in job:
            job["companion"] = str(checked_input(job["companion"]))
        check_versions(job)
        run_script(job, frame_reader=lambda: snapshot(job))
        check_versions(job)
        return
    job["path"] = str(checked_input(job["path"], job["mode"] == "directory"))
    with Path("index.bin").open("xb") as index, Path("frames.bin").open("xb") as frames:
        def store(text: str) -> None:
            """Independently compress each frame for random access and direct SSH transfer."""
            raw = text.encode("utf-8")
            if len(raw) > job["limit"]:
                raise ValueError("One structure exceeds 64 MiB")
            block = zlib.compress(raw, 1)
            index.write(struct.pack(">QQ", frames.tell(), len(block)))
            frames.write(block)

        run_script(job, store)


if __name__ == "__main__":
    main()
