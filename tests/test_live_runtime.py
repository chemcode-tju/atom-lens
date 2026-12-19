"""Real stdio clients should survive an in-place managed runtime update."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
import io
import json
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
sys.path.insert(0, str(root / "plugin"))
import live_runtime
from desktop_backend import runtime_bundle
from remote_bootstrap import runtime_digest


@unittest.skipUnless(os.name == "posix", "Managed stdio reload uses POSIX exec")
class LiveRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        work = tempfile.TemporaryDirectory(prefix="Atom Lens test ")
        self.addCleanup(work.cleanup)
        home = Path(work.name).resolve()
        environment = patch.dict(os.environ, HOME=str(home), CODEX_HOME=str(home / ".codex"))
        environment.start()
        self.addCleanup(environment.stop)
        self.target = home / "managed backend"
        with zipfile.ZipFile(io.BytesIO(runtime_bundle())) as bundle:
            bundle.extractall(self.target)
        (self.target / ".atom-lens-managed").touch()
        self.directory = live_runtime.state_dir(self.target)

    def launch(self) -> subprocess.Popen:
        process = subprocess.Popen([sys.executable, "-B", str(self.target / "plugin/server.py")],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   bufsize=0)
        self.addCleanup(self.shutdown, process)
        process.stdin.write(self.message(1))
        self.assertEqual(self.read(process)["result"]["serverInfo"]["name"], "structure-viewer")
        self.assertIn(process.pid, live_runtime.sessions(self.directory))
        return process

    @staticmethod
    def message(identifier: int, method: str = "initialize", params: dict | None = None) -> bytes:
        return (json.dumps({"id": identifier, "jsonrpc": "2.0", "method": method,
                            "params": params or {}}) + "\n").encode()

    def read(self, process: subprocess.Popen) -> dict:
        self.assertTrue(select.select([process.stdout], [], [], 8)[0], "MCP stdout timed out")
        text = process.stdout.readline()
        if not text:
            self.fail(process.stderr.read(1000).decode())
        return json.loads(text)

    def shutdown(self, process: subprocess.Popen) -> None:
        process.stdin.close()
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
            self.fail("MCP failed to stop after EOF")
        finally:
            process.stdout.close()
            process.stderr.close()
        self.assertEqual(process.returncode, 0)

    def test_two_existing_clients_execute_new_code_without_replacing_pipes(self) -> None:
        clients = [self.launch(), self.launch()]
        old = live_runtime.sessions(self.directory)
        manifest = self.target / "plugin/.codex-plugin/plugin.json"
        manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "version": "19.2.1"}))
        digest = runtime_digest(self.target)
        status = live_runtime.request_reload(self.target, digest)
        self.assertEqual(status["reloaded"], 2)
        self.assertEqual(status["pending"], 0)
        new = live_runtime.sessions(self.directory)
        for client in clients:
            self.assertNotEqual(old[client.pid]["boot"], new[client.pid]["boot"])
            self.assertEqual(new[client.pid]["digest"], digest)
            # No new initialize or MCP connection is sent after the swap.
            client.stdin.write(self.message(2, "tools/call", {"name": "list_shared_structures", "arguments": {}}))
            response = self.read(client)
            self.assertEqual(response["result"]["structuredContent"]["runtimeVersion"], "19.2.1")
        same = live_runtime.request_reload(self.target, digest)
        self.assertEqual(same["reloaded"], 2, "Same-version repair must reload too")

    def test_partial_line_defers_reload_and_preserves_pipelined_requests(self) -> None:
        client = self.launch()
        record = live_runtime.sessions(self.directory)[client.pid]
        packet = self.message(21, "ping")
        client.stdin.write(packet[:-2])
        time.sleep(0.1)
        status = live_runtime.request_reload(self.target, runtime_digest(self.target), timeout=1.1)
        self.assertTrue(status["needsReconnect"])
        self.assertEqual(status["pending"], 1)
        client.stdin.write(packet[-2:] + self.message(22, "ping"))
        self.assertEqual([self.read(client)["id"] for _ in range(2)], [21, 22])
        end = time.monotonic() + 5
        while time.monotonic() < end:
            new = live_runtime.sessions(self.directory).get(client.pid)
            if new and new["boot"] != record["boot"]:
                break
            time.sleep(0.05)
        else:
            self.fail("Reload did not resume after a complete request")
        client.stdin.write(self.message(23, "ping"))
        self.assertEqual(self.read(client)["id"], 23)

    def test_never_claim_success_for_wrong_digest_or_unknown_legacy_process(self) -> None:
        client = self.launch()
        original = live_runtime.sessions(self.directory)[client.pid]
        with patch.object(live_runtime, "direct_launchers", return_value={client.pid, 123456789}):
            result = live_runtime.request_reload(self.target, "0" * 64, timeout=1.1)
        self.assertEqual((result["reloaded"], result["pending"], result["legacy"]), (0, 1, 1))
        self.assertEqual(live_runtime.sessions(self.directory)[client.pid], original)
        self.assertTrue(result["needsReconnect"])
        client.stdin.write(self.message(9, "ping"))
        self.assertEqual(self.read(client)["id"], 9)

    def test_short_connection_has_a_receipt_even_after_the_lease_is_gone(self) -> None:
        # Two clients exited between updater polls. Only the first confirmed the correct code.
        before = {122: {"boot": "1" * 32}, 123: {"boot": "2" * 32}}
        fingerprint = runtime_digest(self.target)

        def finish(_: float) -> None:
            nonce, expected = live_runtime.ticket(self.directory)
            self.assertEqual(expected, fingerprint)
            lease = self.directory / f"122-{'a' * 32}.lease"
            live_runtime.acknowledge(self.directory, lease, nonce, fingerprint)
            wrong = self.directory / f"123-{'b' * 32}.lease"
            live_runtime.acknowledge(self.directory, wrong, nonce, "0" * 64)

        with patch.object(live_runtime, "sessions", side_effect=[before, before, {}]), \
                patch.object(live_runtime, "direct_launchers", return_value=set(before)), \
                patch.object(live_runtime.time, "sleep", side_effect=finish), \
                patch.object(live_runtime.time, "monotonic", side_effect=[0, 0.01, 0.1]):
            status = live_runtime.request_reload(self.target, fingerprint, timeout=0.05)
        self.assertEqual((status["reloaded"], status["closed"], status["pending"]), (1, 1, 0))
        self.assertFalse(list(self.directory.glob("*.acks")))

    def test_detects_codex_with_per_host_config_but_excludes_unrelated_launchers(self) -> None:
        uid = os.getuid()
        table = f""" {uid} 101 1 /Applications/ChatGPT.app/Contents/MacOS/codex -c features.code_mode_host=true app-server
 {uid} 102 101 /opt/bin/python3 -B {self.target}/plugin/server.py
 {uid} 103 101 /opt/bin/python3 -B /different/plugin/server.py
 {uid} 104 1 /bin/zsh
 {uid} 105 104 /opt/bin/python3 -B {self.target}/plugin/server.py
 {uid} 106 1 /opt/bin/codex app-server --listen unix://
 {uid} 107 106 /opt/bin/python3 -B {self.target}/plugin/server.py
 {uid + 1} 108 106 /opt/bin/python3 -B {self.target}/plugin/server.py"""
        with patch("live_runtime.subprocess.run", return_value=subprocess.CompletedProcess([], 0, table)):
            self.assertEqual(live_runtime.direct_launchers(self.target), {102, 107})

    def test_untrusted_or_stale_state_is_not_acknowledged(self) -> None:
        stale = self.directory / f"2-{'a'*32}.lease"
        stale.write_text("{}")
        self.assertFalse(live_runtime.sessions(self.directory))
        self.assertFalse(stale.exists())
        (self.directory / "reload").write_text("rm -r ~")
        self.assertEqual(live_runtime.ticket(self.directory), ("", ""))
        self.directory.chmod(0o755)
        with self.assertRaises(OSError):
            live_runtime.state_dir(self.target)


if __name__ == "__main__":
    unittest.main()
