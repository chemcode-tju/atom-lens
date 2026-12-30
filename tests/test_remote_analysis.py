"""Drive the real server bootstrap over local pipes. No SSH credentials required."""
from __future__ import annotations

from pathlib import Path
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
plugin = root / "plugin"
examples = root / "examples"
sys.path.insert(0, str(root / "native"))
sys.path.insert(0, str(plugin))
from analysis_library import AnalysisLibrary
from trajectory import file_version


@unittest.skipUnless(os.name == "posix", "The data host requires a POSIX shell")
class RemoteTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.authorized = []
        self.library = AnalysisLibrary(plugin, self.folder / "scripts", self.approve,
                                       remote_profile=lambda session: dict(host="hpc", python=sys.executable))
        self.addCleanup(self.library.close)
        self.digests = {s["analysis_id"]: s["digest"] for s in self.library.call(dict(action="list"))["scripts"]}
        for substitute in (patch("remote_analysis.ssh_command", return_value=["/bin/sh", "-c"]),
                           patch.dict(os.environ, TMPDIR=str(self.folder))):
            substitute.start()
            self.addCleanup(substitute.stop)

    def approve(self, description: dict) -> bool:
        self.authorized.append(description.get("remoteHost"))
        return True

    def begin(self, name: str, **params: object) -> dict:
        return self.library.call(dict(action="begin", session="ssh", execution="server",
                                      digest=self.digests[name], **params))

    def install(self, body: str) -> None:
        source = ('analysis_id="test.custom"\ntitle="Test"\ndescription="Analyze data"\nversion="1"\n'
                  'mode="file"\ndef analyze(ctx):\n' + body)
        digest = self.library.call(dict(action="inspect", source=source))["digest"]
        self.library.call(dict(action="install", source=source, reviewed=True, digest=digest))
        self.digests["test.custom"] = digest

    def test_lazy_files_and_folder(self) -> None:
        for name, path, count in (("examples.ionic-steps", "OUTCAR", 8), ("examples.neb-path", "neb", 5)):
            location = str(examples / "analysis" / path)
            local = self.library.call(dict(action="begin", path=location, digest=self.digests[name]))
            expected = self.library.call(dict(action="run", **local))
            task = self.begin(name, path=location)
            result = self.library.call(dict(action="run", **task))
            self.assertNotIn("frames", result)
            self.assertEqual(result["plots"], expected["plots"])
            self.assertEqual(result["frameHandle"], task["job"])
            self.assertEqual(result["source"], {"kind": "current", "count": count})
            request = dict(action="frame", session="ssh", **task)
            with self.assertRaises(ValueError):
                self.library.call(dict(request, session="other", number=1))
            for invalid in (0, count + 1, False, "1"):
                with self.assertRaises(ValueError):
                    self.library.call(dict(request, number=invalid))
            for number in (count, 1, 3, 1):
                frame = self.library.call(dict(request, number=number))
                self.assertEqual(frame["text"], expected["frames"][number-1])
            self.library.call(dict(action="release", session="ssh", **task))
            with self.assertRaises(ValueError):
                self.library.call(dict(request, number=1))
            self.assertFalse(list(self.folder.glob("atom-lens-compute-*")))
        self.assertFalse(self.authorized)

    def test_sparse_input_above_old_limit_and_per_host_approval(self) -> None:
        location = self.folder / "input ; $ value's 结果"
        size = 600 * 1024**2
        with location.open("wb") as file:
            file.truncate(size)
        self.install('    print("ordinary script output")\n'
                     '    frame = ctx.add_frame(["Cu"], [[0,0,0]])\n'
                     '    ctx.line("Size", "Step", "Bytes", [1], [ctx.path.stat().st_size], [frame])\n')
        job = self.begin("test.custom", path=str(location))
        with patch.object(self.library, "approve", return_value=False), self.assertRaisesRegex(ValueError, "cancelled"):
            self.library.call(dict(action="run", **job))
        report = self.library.call(dict(action="run", **self.begin("test.custom", path=str(location))))
        self.assertEqual(self.authorized, [None, "hpc"])
        self.assertEqual(report["plots"][0]["y"], [size])
        self.assertNotIn("frames", report)
        self.library.close("ssh")
        self.assertFalse(self.library.results)
        self.assertFalse(list(self.folder.glob("atom-lens-compute-*")))

    @unittest.skipUnless(shutil.which("node"), "Node.js required for shared trajectory decoder")
    def test_current_trajectory_and_stale_version(self) -> None:
        path = examples / "path-sites.extxyz"
        file = dict(path=str(path), version=file_version(path.stat()))
        snapshot = dict(session="ssh", initial=7, files=[file])
        args = dict(count=61, selection=[37, 39], first=1, last=61, stride=10, trajectory=snapshot)
        with self.assertRaisesRegex(ValueError, "same server"):
            self.begin("examples.co-distance", **dict(args, trajectory=dict(snapshot, session="other")))
        task = self.begin("examples.co-distance", **args)
        report = self.library.call(dict(action="run", **task))
        self.assertNotIn("frameHandle", report)
        self.assertNotIn("frames", report)
        curve = report["plots"][0]
        self.assertEqual(curve["links"], list(range(1, 62, 10)))
        self.assertEqual(curve["links"][curve["y"].index(min(curve["y"]))], 61)
        file["version"] = "stale"
        with self.assertRaisesRegex(ValueError, "Trajectory changed"):
            self.library.call(dict(action="run", **self.begin("examples.co-distance", **args)))

    @unittest.skipUnless(shutil.which("node"), "Node.js required for shared trajectory decoder")
    def test_script_can_revisit_stream_without_decoded_copy(self) -> None:
        path = examples / "path-sites.extxyz"
        snapshot = dict(session="ssh", initial=0, files=[dict(path=str(path), version=file_version(path.stat()))])
        source = ('analysis_id="test.stream"\ntitle="Stream"\ndescription="Read twice"\nversion="1"\n'
                  'mode="trajectory"\ndef analyze(ctx):\n'
                  '    from pathlib import Path\n'
                  '    assert next(ctx.frames())["number"] == 3\n'
                  '    numbers = [f["number"] for f in ctx.frames()]\n'
                  '    assert not Path("frames.jsonl").exists()\n'
                  '    ctx.line("Frames", "Frame", "Index", numbers, numbers, numbers)\n')
        digest = self.library.call(dict(action="inspect", source=source))["digest"]
        self.library.call(dict(action="install", source=source, reviewed=True, digest=digest))
        self.digests["test.stream"] = digest
        task = self.begin("test.stream", count=61, first=3, last=31, stride=7, trajectory=snapshot)
        result = self.library.call(dict(action="run", **task))
        self.assertEqual(result["plots"][0]["links"], [3, 10, 17, 24, 31])
        self.assertFalse(list(self.folder.glob("atom-lens-compute-*")))

    def test_server_failure_does_not_stage_or_run_locally(self) -> None:
        with patch.object(self.library, "remote_input") as copy_input:
            job = self.begin("examples.ionic-steps", path=str(self.folder / "absent"))
            with self.assertRaisesRegex(ValueError, "existing server file"):
                self.library.call(dict(action="run", **job))
            copy_input.assert_not_called()
            self.assertFalse(self.library.results)
            self.assertFalse(list(self.folder.glob("atom-lens-compute-*")))

    def test_cancel_while_running(self) -> None:
        self.install("    import time\n    time.sleep(30)\n")
        job = self.begin("test.custom", path=str(examples / "analysis/OUTCAR"))
        finished = threading.Event()

        def execute() -> None:
            try:
                self.library.call(dict(action="run", **job))
            except ValueError:
                finished.set()

        worker = threading.Thread(target=execute, daemon=True)
        worker.start()
        for _ in range(150):
            if list(self.folder.glob("atom-lens-compute-*/job.json")):
                break
            time.sleep(.02)
        self.library.call(dict(action="cancel", **job))
        self.assertTrue(finished.wait(5))
        worker.join(timeout=1)
        self.assertFalse(self.library.results)
        for _ in range(100):
            if not list(self.folder.glob("atom-lens-compute-*")):
                return
            time.sleep(.02)
        self.fail("Remote scratch space survived cancellation")


if __name__ == "__main__":
    unittest.main()
