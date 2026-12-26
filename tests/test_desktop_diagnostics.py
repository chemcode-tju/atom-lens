"""Privacy, opt-in model analysis and GitHub draft regression tests."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from diagnostics import DiagnosticLog, failure_code, maximum_events, report_prompt
from desktop_profiles import ViewerPreferences


class DiagnosticTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        release = self.directory / "desktop-release.json"
        release.write_text(json.dumps({"version": "0.0.5", "preview": 1}))
        self.log = DiagnosticLog(release, "0.13.7")

    def test_unknown_fields_credentials_paths_and_ssh_banners_are_excluded(self) -> None:
        payload = {"host": "proprietary@reserved.test", "identity": "secret-id", "token": "abc123",
                   "password": "do-not-share", "config": "/Users/private/.ssh/config"}
        self.log.record("connect", {"profile": payload}, time.monotonic(),
                        error=RuntimeError(f"Permission denied (publickey) {payload}"))
        self.log.record("integration", {"location": "ssh", "integration": "codex"}, time.monotonic(),
                        {"pythonVersion": "3.9.6", "codexCliVersion": "codex-cli 0.177.3",
                         "codexVersion": "0.13.7\npassword=do-not-share", "other": payload})
        self.log.record("rpc", {"params": {"name": payload["password"]}}, time.monotonic(),
                        error=ValueError(f"{payload} data"))
        self.log.record("unsafe-route", payload, time.monotonic(), error=RuntimeError(str(payload)))
        info = self.log.snapshot()
        report = info["report"]
        self.assertIn("Atom Lens 0.0.5 preview", report)
        self.assertIn("SSH_AUTH", report)
        self.assertIn("py=3.9.6 codex=0.177.3", report)
        self.assertNotIn("unsafe-route", report)
        for value in payload.values():
            self.assertNotIn(value, json.dumps(info))
            self.assertNotIn(value, report_prompt(report, False))
            self.assertNotIn(value, self.log.project_url("issue", info["token"]))

    def test_bounded_log_and_exact_reviewed_snapshot_for_issue(self) -> None:
        self.log.record("bootstrap", {}, time.monotonic(), error=RuntimeError("Python 3.9+"))
        for _ in range(maximum_events - 1):
            self.log.record("connect", {}, time.monotonic(), {})
        first = self.log.snapshot()
        self.log.record("connect", {}, time.monotonic(), error=ValueError("SSH 登录失败"))
        second = self.log.snapshot()
        self.assertEqual(len(second["report"].splitlines()), maximum_events + 2)
        page = urlsplit(self.log.project_url("issue", first["token"]))
        self.assertEqual((page.scheme, page.netloc, page.path), ("https", "github.com", "/chemcode-tju/atom-lens/issues/new"))
        self.assertLess(len(page.geturl()), 2000)
        query = parse_qs(page.query)
        self.assertIn("PYTHON_VERSION", query["title"][0])
        self.assertIn("PYTHON_VERSION", query["body"][0])
        self.assertNotIn("SSH_AUTH", query["body"][0])
        self.assertEqual(second["code"], "SSH_AUTH")
        with self.assertRaises(ValueError):
            self.log.project_url("issue", "unreviewed")
        with self.assertRaises(ValueError):
            self.log.project_url("https://example.org")
        self.assertNotIn("body", self.log.project_url("feature"))

    def test_issue_only_opens_the_browser_and_never_posts(self) -> None:
        info = self.log.snapshot()
        with patch("diagnostics.sys.platform", "darwin"), patch("diagnostics.subprocess.run") as opened:
            self.log.open_project("issue", info["token"])
            opened.assert_called_once()
            command = opened.call_args.args[0]
            self.assertEqual(command[0], "/usr/bin/open")
            self.assertEqual(command[1], self.log.project_url("issue", info["token"]))
        with patch("diagnostics.sys.platform", "win32"), patch("diagnostics.os.startfile", create=True) as opened:
            self.log.open_project("source")
            opened.assert_called_once_with("https://github.com/chemcode-tju/atom-lens")

    def test_error_categories_and_frame_reads(self) -> None:
        self.assertEqual(failure_code(RuntimeError("SSH 登录失败")), "SSH_AUTH")
        self.assertEqual(failure_code(RuntimeError("主机指纹已变更")), "SSH_FINGERPRINT")
        self.assertEqual(failure_code(RuntimeError("找不到主机")), "SSH_HOST")
        self.assertEqual(failure_code(RuntimeError("GenericAlias")), "PYTHON_VERSION")
        self.assertEqual(failure_code(RuntimeError("No space left")), "DISK_SPACE")
        for _ in range(100):
            self.log.record("rpc", {"params": {"name": "read_trajectory_frames"}}, time.monotonic(), {})
        self.assertEqual(len(self.log.events), 0)
        self.log.record("integration", {"integration": "codex"}, time.monotonic(), {"codexCliStatus":"not-found"})
        self.assertEqual(self.log.snapshot()["code"], "CODEX_CLI")
        self.log.record("integration", {"integration": "deepseek", "location": "local"},
                        time.monotonic(), {"dshStatus": "incomplete"})
        self.assertEqual(self.log.snapshot()["code"], "DEEPSEEK_PROFILE")
        self.log.record("integration", {"integration": "deepseek", "assistant": "codex"},
                        time.monotonic(), {"plan": {"operation": "manual"}})
        report = self.log.snapshot()
        self.assertEqual(report["code"], "AGENT_SETUP")
        self.assertIn("ssh.deepseek.assist", report["report"])
        self.log.record("integration", {"integration": "antigravity"}, time.monotonic(), {"pluginEnabled":False})
        self.assertEqual(self.log.snapshot()["code"], "PLUGIN_DISABLED")

    def test_codex_prompt_is_reviewed_read_only_and_temporary(self) -> None:
        first = self.log.snapshot()
        self.log.record("connect", {}, time.monotonic(), error=RuntimeError("SSH 登录失败"))
        with patch("diagnostics.codex_candidates", return_value=[Path(sys.executable)]), \
                patch("diagnostics.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "analysis")) as run:
            with self.assertRaises(ValueError):
                self.log.analyze("made up", False)
            run.assert_not_called()
            self.assertEqual(self.log.analyze(first["token"], True), "analysis")
            command = run.call_args.args[0]
            self.assertIn("read-only", command)
            self.assertIn("--ephemeral", command)
            self.assertIn("--ignore-user-config", command)
            self.assertNotIn("SSH_AUTH", run.call_args.kwargs["input"])
            self.assertEqual(run.call_args.kwargs["input"], report_prompt(first["report"], True))
            self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())
        with patch("diagnostics.codex_candidates", return_value=[]):
            with self.assertRaisesRegex(ValueError, "复制诊断指令"):
                self.log.analyze(first["token"], False)

    def test_automatic_check_preference_survives_a_theme_change(self) -> None:
        path = self.directory / "viewer.json"
        settings = ViewerPreferences(path)
        settings.update(automaticUpdates=False)
        settings.update(mode="dark", fontSize=14)
        self.assertFalse(ViewerPreferences(path).read()["automaticUpdates"])
        with self.assertRaises(ValueError):
            settings.update(automaticUpdates="false")


if __name__ == "__main__":
    unittest.main()
