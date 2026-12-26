"""Verify bounded agent choices, both CLI protocols and independence from SSH credentials."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from agent_setup import choose_plan, setup_facts
from desktop_host import DesktopHost
from desktop_profiles import ProfileStore


class SetupTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.profiles = ProfileStore(Path(directory.name) / "profiles.json")
        self.server = SimpleNamespace(profiles=self.profiles, sync=Mock())
        self.report = {"dshStatus": "ready", "pluginInstalled": False, "pluginManaged": False,
                       "pythonVersion": "3.9.6", "dshHome": "/home/PRIVATE", "nodePath": "PRIVATE",
                       "host": "PRIVATE", "pluginPath": "/tmp/PRIVATE"}
        self.facts = setup_facts("deepseek", True, self.report, "0.13.7")
        self.request = {"integration": "deepseek", "assistant": "antigravity", "confirmed": True,
                        "install": True, "location": "ssh", "profile": {"host": "user@my-cluster", "dshProfile": "acp",
                        "agyPath": "/remote/agy", "password": "PRIVATE"}, "remember": True}

    def test_agent_never_receives_paths_or_cli_messages(self) -> None:
        self.assertNotIn("PRIVATE", json.dumps(self.facts))
        malicious = {**self.report, "pythonVersion": "3.11; PRIVATE", "pluginVersion": "PRIVATE", "dshStatus": "PRIVATE"}
        self.assertNotIn("PRIVATE", json.dumps(setup_facts("deepseek", True, malicious, "0.13.7")))
        plan = {"operation": "install", "reason": "Missing plugin"}
        for cli in ("codex", "antigravity"):
            reply = json.dumps(plan)
            if cli == "antigravity":
                reply = '{"event":"start"}\n' + json.dumps({"event": "result", "result": {
                    "status": "SUCCESS", "response": reply}})
            with patch("agent_setup.subprocess.run", return_value=SimpleNamespace(stdout=reply)) as process:
                self.assertEqual(choose_plan(cli, Path("/app/agent"), self.facts, True), plan)
                args = process.call_args.args[0]
                self.assertNotIn("PRIVATE", str(args) + process.call_args.kwargs["input"])
                self.assertNotIn("--dangerously-skip-permissions", args)
                if cli == "codex":
                    self.assertIn("read-only", args)
                    self.assertIn("--ignore-user-config", args)
                else:
                    self.assertIn("plan", args)

    def test_malformed_or_untrusted_decisions_cannot_install(self) -> None:
        for reply in ("echo done", '{"operation":"shell","reason":"try","command":"x"}',
                      '{"operation":"keep","reason":"already installed"}',
                      '{"operation":"install","reason":"ok","target":"somewhere-else"}'):
            with patch("agent_setup.subprocess.run", return_value=SimpleNamespace(stdout=reply)), self.assertRaises(ValueError):
                choose_plan("codex", Path("/app/codex"), self.facts, False)
        with patch("agent_setup.subprocess.run", side_effect=subprocess.TimeoutExpired("agent", 1)), self.assertRaises(ValueError):
            choose_plan("codex", Path("/app/codex"), self.facts, False)
        for name, state in (("deepseek", {"dshStatus": "incomplete"}),
                            ("codex", {"codexCliStatus": "ready", "codexInstalled": None}),
                            ("antigravity", {"agyStatus": "ready", "external": True})):
            facts = setup_facts(name, True, state, "0.13.7")
            self.assertFalse(facts["canInstall"])
            with patch("agent_setup.subprocess.run", return_value=SimpleNamespace(
                    stdout='{"operation":"install","reason":"override"}')), self.assertRaises(ValueError):
                choose_plan("codex", Path("/app/codex"), facts, False)

    def test_same_version_with_changed_runtime_is_not_current(self) -> None:
        state = {"dshStatus": "ready", "pluginInstalled": True, "registered": True,
                 "pluginManaged": True, "pluginVersion": "0.13.7"}
        self.assertTrue(setup_facts("deepseek", True, state, "0.13.7")["current"])
        state["runtimeUpdateAvailable"] = True
        self.assertFalse(setup_facts("deepseek", True, state, "0.13.7")["current"])

    def test_explicit_consent_required_before_any_probe(self) -> None:
        with patch("desktop_host.bootstrap") as bootstrap, patch("desktop_host.local_agent") as controller:
            for change in ({"confirmed": False}, {"confirmed": "yes"}, {"install": False}):
                with self.assertRaises(ValueError):
                    DesktopHost.integration(self.server, {**self.request, **change})
            bootstrap.assert_not_called()
            controller.assert_not_called()

    def test_agent_install_bound_to_one_location(self) -> None:
        self.profiles.remember_plugin(None, "antigravity", {"agyPath": "/local/agy"})
        with patch("desktop_host.bootstrap", side_effect=[self.report, {"pluginVerified": True}]) as bootstrap, \
                patch("desktop_host.local_agent", return_value=Path("/local/agy")) as local, \
                patch("desktop_host.choose_plan", return_value={"operation": "install", "reason": "ok"}) as choose:
            result = DesktopHost.integration(self.server, self.request)
        self.assertTrue(result["pluginVerified"])
        self.assertEqual(result["plan"]["operation"], "install")
        local.assert_called_once_with("antigravity", {"agyPath": "/local/agy"})
        self.assertNotIn("user@my-cluster", str(choose.call_args))
        self.assertNotIn("PRIVATE", str(choose.call_args))
        check, install = bootstrap.call_args_list
        self.assertFalse(check.kwargs.get("install"))
        self.assertTrue(install.kwargs["install"])
        self.assertEqual(check.args[0], install.args[0])
        self.assertEqual(check.args[0]["host"], "user@my-cluster")
        self.assertEqual(install.kwargs["integration"], "deepseek")
        self.assertEqual(self.profiles.list()[0]["dshProfile"], "acp")
        self.assertFalse(self.profiles.reconnect_profiles())
        self.assertNotIn("PRIVATE", self.profiles.path.read_text())

    def test_ambiguous_profiles_never_use_model_quota_or_save_a_host(self) -> None:
        choices = {"chooseProfile": True, "dshStatus": "incomplete", "dshProfiles": ["acp", "lab"]}
        with patch("desktop_host.bootstrap", return_value=choices), \
                patch("desktop_host.local_agent", return_value=Path("/bin/agy")), \
                patch("desktop_host.choose_plan") as plan, \
                patch.object(self.profiles, "remember_plugin") as remember:
            for assistant in (None, "codex"):
                result = DesktopHost.integration(self.server, {**self.request, "assistant": assistant, "remember": True})
                self.assertTrue(result["chooseProfile"])
            plan.assert_not_called()
            remember.assert_not_called()

    def test_manual_result_does_not_mutate_target(self) -> None:
        with patch("desktop_host.bootstrap", return_value=self.report) as bootstrap, \
                patch("desktop_host.local_agent", return_value=Path("/local/agy")), \
                patch("desktop_host.choose_plan", return_value={"operation": "manual", "reason": "Choose profile"}):
            result = DesktopHost.integration(self.server, self.request)
        self.assertEqual(bootstrap.call_count, 1)
        self.assertEqual(result["plan"]["operation"], "manual")
        self.assertFalse(self.profiles.path.exists())


if __name__ == "__main__":
    unittest.main()
