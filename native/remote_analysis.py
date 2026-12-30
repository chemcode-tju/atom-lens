"""Own one short-lived SSH analysis process per live results tab."""
from __future__ import annotations

# Configuration
analysis_timeout = 1800
frame_timeout = 90
max_result_bytes = 64 * 1024 * 1024

from collections import deque
from pathlib import Path
import base64
import json
import subprocess
import threading
import zlib

from ssh_transport import bootstrap_command, connection_error, ssh_command, ssh_environment

native = Path(__file__).resolve().parent


def reader_files(plugin: Path, trajectory: dict) -> dict[str, str]:
    """Ship only reader dependencies. Never pick up unrelated files next to the viewer."""
    modules = (
        "analysis_service ase_convert ase_trajectory cp2k_cell file_snapshot gmx_topology gzip_trajectory "
        "md_import path_access static_convert structure_discovery trajectory trajectory_link vasp_trajectory xtc_index"
    )
    scripts = (
        "appearance ase-traj context coordination-events density fields geometry gzip-file host-files i18n "
        "import lammps-metadata layers linked-data md-stream metrics paired parser paths protein protein-bonds "
        "sasa selection series spatial structure-query topology trajectory-store vasp-stream water-ions xtc"
    )
    paths = [plugin / "analysis_worker.cjs", plugin / "web/locales.json", plugin / "web/vendor/xtc-decoder.js"]
    paths.extend(plugin / f"{name}.py" for name in modules.split())
    paths.extend(plugin / "web" / f"{name}.js" for name in scripts.split())
    if any(Path(item["path"]).suffix.lower() in {".pdb", ".mmcif", ".cif"} for item in trajectory["files"]):
        paths.append(plugin / "web/vendor/3Dmol-min.js")
    return {path.relative_to(plugin).as_posix(): path.read_text(encoding="utf-8") for path in paths
            if not path.is_symlink() and path.is_file()}


def packet(plugin: Path, script: str, config: dict) -> bytes:
    files = reader_files(plugin, config["trajectory"]) if config["count"] else {}
    files["atomlens_analysis.py"] = (plugin / "atomlens_analysis.py").read_text(encoding="utf-8")
    files["compute.py"] = (native / "analysis_compute.py").read_text(encoding="utf-8")
    files["script.py"] = script
    payload = dict(files=files, job=dict(config, limit=max_result_bytes), limit=max_result_bytes)
    code = (native / "analysis_executor.py").read_bytes()
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return base64.b64encode(zlib.compress(code)) + b"\n" + base64.b64encode(zlib.compress(data)) + b"\n"


class RemoteRun:
    def __init__(self, profile: dict) -> None:
        self.profile = profile
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.process: subprocess.Popen | None = None
        self.diagnostic: deque[str] = deque(maxlen=5)
        self.count = 0

    def start(self, plugin: Path, source: str, config: dict) -> dict:
        """Use the configured interpreter and SSH policy. No data path ever enters the shell."""
        payload = packet(plugin, source, config)
        if self.closed.is_set():
            raise ValueError("Analysis cancelled")
        command = [*ssh_command(self.profile, interactive=True), bootstrap_command(self.profile)]
        process = self.process = subprocess.Popen(
            command, env=ssh_environment(True), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        def drain() -> None:
            with process.stderr as errors:
                for line in iter(lambda: errors.readline(2048), b""):
                    self.diagnostic.append(line.decode("utf-8", "replace").strip())

        threading.Thread(target=drain, daemon=True).start()
        data = json.loads(self.exchange(payload, "plot", analysis_timeout))
        if (not isinstance(data, dict) or data.get("format") != "atom-lens.analysis/1" or "frames" in data
                or not isinstance(data.get("source"), dict) or data["source"].get("kind") != "current"):
            raise ValueError("Unexpected server analysis result")
        self.count = data["source"].get("count")
        if type(self.count) is not int or not 1 <= self.count < 2**53 or config["count"] not in (0, self.count):
            raise ValueError("Unexpected server frame count")
        return data

    def frame(self, number: int) -> str:
        if type(number) is not int or not 1 <= number <= self.count:
            raise ValueError("Frame out of range")
        return self.exchange(f"{number}\n".encode("ascii"), "frame", frame_timeout).decode("utf-8")

    def exchange(self, request: bytes, kind: str, timeout: int) -> bytes:
        with self.lock:
            process = self.process
            if self.closed.is_set() or not process:
                raise ValueError("Server analysis closed. Run it again.")
            timer = threading.Timer(timeout, process.kill)
            timer.daemon = True
            timer.start()
            try:
                process.stdin.write(request)
                process.stdin.flush()
                header = process.stdout.readline(512)
                for _ in range(12):  # tolerate SSH login banners
                    if not header or header.startswith(b"ATOM_LENS_1 "):
                        break
                    header = process.stdout.readline(512)
                if not header:
                    raise EOFError
                marker, response, size = header.split()
                if (marker != b"ATOM_LENS_1" or response not in (kind.encode(), b"error")
                        or not 0 < int(size) <= max_result_bytes + 1048576):
                    raise ValueError("Invalid server response")
                block = process.stdout.read(int(size))
                if len(block) != int(size):
                    raise EOFError
                stream = zlib.decompressobj()
                data = stream.decompress(block, max_result_bytes + 1)
                if not stream.eof or stream.unused_data or len(data) > max_result_bytes:
                    raise ValueError("Invalid or oversized analysis response")
                if response == b"error":
                    raise ValueError(data[:4096].decode("utf-8", "replace"))
                return data
            except (EOFError, OSError) as error:
                if not timer.is_alive():
                    raise ValueError("Server analysis timed out") from error
                if kind == "frame":
                    raise ValueError("Server result expired or disconnected. Run the analysis again.") from error
                raise ValueError(connection_error("\n".join(self.diagnostic))) from error
            finally:
                timer.cancel()

    def close(self) -> None:
        """EOF releases the temporary server directory. Never signal the viewer or other SSH jobs."""
        self.closed.set()
        process = self.process
        if process:
            with self.lock:
                if self.process is None:
                    return
                self.process = None
                try:
                    process.stdin.close()
                except OSError:
                    pass
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stdout.close()

    def cancel(self) -> None:
        self.closed.set()
        process = self.process
        if process and process.poll() is None:
            # Let the controller see EOF while its child is still running. It owns
            # the process group and can remove its cache before the SSH link ends.
            timer = threading.Timer(3, process.kill)
            timer.daemon = True
            timer.start()
            try:
                process.stdin.close()
            except OSError:
                pass
