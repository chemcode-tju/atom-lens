"""Short-lived SSH endpoint. One analysis, then read-only access to its numbered frames."""
from __future__ import annotations

# Configuration
idle_seconds = 3600
poll_seconds = 0.2

from pathlib import Path
import base64
import json
import os
import select
import signal
import struct
import subprocess
import sys
import tempfile
import zlib


def send(kind: str, body: bytes) -> None:
    """The body is already compressed, including frames read straight from the cache."""
    sys.stdout.buffer.write(f"ATOM_LENS_1 {kind} {len(body)}\n".encode("ascii"))
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


def compute(folder: Path) -> None:
    """Keep the script's stdio separate. A closed SSH pipe cancels just this job."""
    with tempfile.TemporaryFile(dir=folder) as errors, subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "compute.py"], cwd=folder,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, start_new_session=True,
    ) as child:
        try:
            while child.poll() is None:
                if select.select([sys.stdin.buffer], [], [], poll_seconds)[0]:
                    raise EOFError
            if child.returncode:
                errors.seek(max(0, errors.tell() - 2600))
                raise ValueError(errors.read().decode("utf-8", "replace").strip() or "Server analysis failed")
        finally:
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def serve(folder: Path) -> None:
    """All executable files come from the desktop's reviewed snapshot, never the input directory."""
    packet = json.loads(zlib.decompress(base64.b64decode(sys.stdin.buffer.readline())))
    limit = packet["limit"]
    for name, text in packet["files"].items():
        target = folder / name
        if not target.is_relative_to(folder) or ".." in target.parts:
            raise ValueError("Invalid runtime path")
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(text, encoding="utf-8")
    (folder / "job.json").write_text(json.dumps(packet["job"]), encoding="utf-8")
    del packet
    compute(folder)
    report = folder / "result.json"
    if report.is_symlink() or not report.is_file() or report.stat().st_size > limit:
        raise ValueError("Missing plot data or plot data exceeds 64 MiB")
    send("plot", zlib.compress(report.read_bytes(), 2))
    index = folder / "index.bin"
    if not index.exists():
        return
    with index.open("rb") as offsets, (folder / "frames.bin").open("rb") as frames:
        count = index.stat().st_size // 16
        while select.select([sys.stdin.buffer], [], [], idle_seconds)[0]:
            line = sys.stdin.buffer.readline(32)
            if not line:
                return
            number = int(line)
            if not 1 <= number <= count:
                raise ValueError("Frame out of range")
            offsets.seek((number - 1) * 16)
            start, length = struct.unpack(">QQ", offsets.read(16))
            frames.seek(start)
            send("frame", frames.read(length))


def hangup(signum: int, frame: object) -> None:
    raise EOFError


def main() -> None:
    os.umask(0o077)
    signal.signal(signal.SIGHUP, hangup)
    signal.signal(signal.SIGTERM, hangup)
    try:
        with tempfile.TemporaryDirectory(prefix="atom-lens-compute-") as temporary:
            serve(Path(temporary))
    except (EOFError, BrokenPipeError):
        return
    except Exception as error:
        send("error", zlib.compress(str(error).encode("utf-8")[:4096]))


if __name__ == "__main__":
    main()
