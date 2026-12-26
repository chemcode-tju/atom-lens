"""Real bootstrap, install, reconnect and read tests with an isolated SSH home."""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from desktop_backend import DesktopSessions, bootstrap, ssh_command
from desktop_profiles import ProfileStore, connection_key, normalize_profile
from ssh_profiles import codex_hosts, parse_connection
from ssh_transport import bootstrap_command, connection_error


class SSHProfiles(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.config = self.folder / "ssh config"
        self.config.write_text("Host lab\n  HostName lab.test\n", encoding="utf-8")
        self.key = self.folder / "lab key"
        self.key.touch()

    def test_address_and_command_variants(self) -> None:
        cases = [
            ("lab", "lab", ""),
            ("ssh lab", "lab", ""),
            ("ssh.exe -p2202 -l my.user lab", "my.user@lab", "2202"),
            ("ssh -o Port=2222 me@host", "me@host", "2222"),
            ("ssh://user@server:2244", "user@server", "2244"),
            ("user@host:2233", "user@host", "2233"),
            ("ssh user@[2001:db8::1]:2345", "user@2001:db8::1", "2345"),
            ("::1", "::1", ""),
        ]
        for address, host, port in cases:
            with self.subTest(address=address):
                item = normalize_profile({"host": address})
                self.assertEqual((item["host"], item["port"]), (host, port))
                self.assertEqual(normalize_profile(item), item)

    def test_paths_and_jump_hosts_are_separate_arguments(self) -> None:
        item = normalize_profile({"host": f'ssh -F "{self.config}" -p 2233 -J me@gateway:22,hop2 -i "{self.key}" lab'})
        command = ssh_command(item)
        for flag, value in (("-F", str(self.config)), ("-i", str(self.key)), ("-p", "2233"), ("-J", "me@gateway:22,hop2")):
            self.assertEqual(command[command.index(flag) + 1], value)
        self.assertEqual(command[-2:], ["--", "lab"])
        for option in ("BatchMode=yes", "StrictHostKeyChecking=yes", "PermitLocalCommand=no", "ForwardAgent=no"):
            self.assertIn(option, command)
        self.assertEqual(parse_connection(r'ssh -i "C:\Users\A B\.ssh\id" test')["identity"], r"C:\Users\A B\.ssh\id")
        self.assertEqual(parse_connection("ssh -i '/tmp/id key' test")["identity"], "/tmp/id key")

    def test_reject_shell_commands_and_unsafe_options(self) -> None:
        for address in ("ssh -p 0 lab", "ssh -p 65536 lab", "ssh host cat file", "ssh -L 8080:h:80 lab",
                        "ssh -o ProxyCommand=bad lab", "ssh -o StrictHostKeyChecking=no lab",
                        "ssh -i", "ssh -p 22 lab:23", "-bad", "ssh://user:password@lab", "host;bad",
                        "host\nanother", "invalid@user@node", "ssh -J bad;name host", "ssh -l -v lab"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                normalize_profile({"host": address})
        for values in ({"python": "python3 -c bad"}, {"codexPath": "~/bin/codex;bad"},
                       {"codexHome": "relative"}, {"identity": "relative"}, {"jump": "-oLocalCommand=bad"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                normalize_profile({"host": "node", **values})
        with self.assertRaisesRegex(ValueError, "私钥"):
            ssh_command({"host": "lab", "identity": str(self.folder / "missing")})

    def test_codex_registry_is_an_optional_source_of_data_only(self) -> None:
        state = self.folder / ".codex-global-state.json"
        default = Path.home() / ".ssh/config"
        records = [
            {"displayName": "Lab", "alias": "cluster", "source": "discovered", "hostname": None,
             "sshPort": None, "identity": None, "command": "ignored", "token": "private"},
            {"displayName": "HPC", "hostname": "compute", "username": "user", "sshPort": 2222,
             "identity": str(self.key), "password": "private"},
            {"alias": "bad;cmd"}, {"hostname": "ssh user@host"}, {"alias": "lab", "sshPort": -1}, None,
        ]
        with patch.dict(os.environ, CODEX_HOME=str(self.folder)):
            for bad in ("", "invalid", "[]", '{"codex-managed-remote-connections": {}}'):
                state.write_text(bad)
                self.assertEqual(codex_hosts(default, []), [])
            state.write_text(json.dumps({"codex-managed-remote-connections": records * 2}))
            profiles = codex_hosts(default, ["cluster"])
            self.assertEqual(profiles, [
                {"name": "Lab", "host": "cluster", "port": "", "identity": ""},
                {"name": "HPC", "host": "user@compute", "port": "2222", "identity": str(self.key)},
            ])
            self.assertEqual(codex_hosts(self.config, []), [])

    def test_endpoint_isolation_and_legacy_settings(self) -> None:
        store = ProfileStore(self.folder / "servers.json")
        first = store.save({"host": "node", "password": "private"})
        store.record(first, True, connected=True)
        store.remember_directory(first, "/first")
        data = json.loads(store.path.read_text())
        for key in ("port", "identity", "jump", "codexPath", "codexHome"):
            del data["profiles"][0][key]
        store.path.write_text(json.dumps(data))
        self.assertEqual(store.directory(first), "/first")
        for option, value in (("port", "2222"), ("identity", str(self.key)), ("jump", "via")):
            other = store.save({"host": "node", option: value})
            self.assertNotEqual(connection_key(first), connection_key(other))
            store.record(other, connected=True)
            self.assertIsNone(store.directory(other))
        self.assertEqual(len(store.reconnect_profiles()), 4)
        updated = store.save({**first, "port": "2233"})
        self.assertIsNone(store.directory(updated))
        self.assertNotIn("private", store.path.read_text())

    def test_connection_hints(self) -> None:
        for error, hint in (("Permission denied (publickey)", "登录"), ("Could not resolve hostname lab", "主机"),
                            ("Host key verification failed", "指纹"), ("Connection refused", "端口"),
                            ("REMOTE HOST IDENTIFICATION HAS CHANGED", "变更")):
            self.assertIn(hint, connection_error(error))
        self.assertEqual(connection_error("banner\nATOM_LENS_ERROR: check failed"), "check failed")


@unittest.skipUnless(os.name == "posix", "Use the server's POSIX shell")
class SSHOnboarding(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.backend = self.home / ".local/share/atom-lens/viewer"
        self.codex = self.home / ".codex"
        self.bin = self.home / "my tools"
        self.bin.mkdir()
        self.python = self.bin / "python"
        self.python.symlink_to(sys.executable)
        self.profile = {"host": "test", "python": "~/my tools/python"}
        environment = patch.dict(os.environ, HOME=str(self.home), PATH="/usr/bin:/bin", CODEX_HOME=str(self.codex))
        environment.start()
        self.addCleanup(environment.stop)
        # Only substitute the SSH hop. The launcher, deployment stream, worker and RPC are real.
        transport = patch("desktop_backend.ssh_command", return_value=["/bin/sh", "-c"])
        self.hop = transport.start()
        self.addCleanup(transport.stop)

    def test_clean_install_reconnect_and_read_without_codex(self) -> None:
        files = [self.home / "two frames.xyz", self.home / "two frames.xyz.gz"]
        content = (root / "examples/water.xyz").read_bytes()
        files[0].write_bytes(content)
        files[1].write_bytes(gzip.compress(content))
        sessions = DesktopSessions()
        self.addCleanup(sessions.close)
        info = bootstrap(self.profile, inspect_codex=False)
        self.assertEqual(info["version"], "")
        self.assertFalse(self.backend.exists())
        self.hop.reset_mock()
        result = sessions.connect(self.profile)
        self.assertEqual(self.hop.call_count, 1, "First use should require exactly one SSH login")
        self.assertTrue((self.backend / ".atom-lens-managed").is_file())
        self.assertFalse(self.codex.exists())
        for path in files:
            opened = sessions.client.call("tools/call", {"name": "open_structure_path", "arguments": {"path": str(path)}})
            token = opened["structuredContent"]["file"]["token"]
            frames = sessions.client.call("tools/call", {"name": "read_trajectory_frames",
                                                        "arguments": {"token": token, "frameLimit": 2}})
            self.assertEqual(frames["structuredContent"]["frameCount"], 2)
        self.assertEqual(result["session"], sessions.connect(self.profile)["session"])
        self.assertEqual(self.hop.call_count, 1)
        sessions.disconnect(result["session"])
        with patch("desktop_backend.runtime_bundle", side_effect=AssertionError("Unnecessary upload")):
            sessions.connect(self.profile)
        self.assertEqual(sessions.client.call("ping"), {})

    def test_restore_never_installs_or_prompts(self) -> None:
        sessions = DesktopSessions()
        self.addCleanup(sessions.close)
        with self.assertRaisesRegex(RuntimeError, "重新点击连接"):
            sessions.connect(self.profile, restore_if=lambda: True)
        self.assertFalse(self.backend.exists())
        self.assertFalse(self.hop.call_args.kwargs["interactive"])

    def test_unmanaged_directories_survive_and_current_session_is_retained(self) -> None:
        self.backend.mkdir(parents=True)
        existing = self.backend / "data"
        existing.write_text("keep")
        sessions = DesktopSessions()
        self.addCleanup(sessions.close)
        before = sessions.identifier
        with self.assertRaisesRegex(RuntimeError, "非本应用"):
            sessions.connect(self.profile)
        self.assertEqual(existing.read_text(), "keep")
        self.assertEqual(sessions.identifier, before)
        self.assertEqual(sessions.client.call("ping"), {})

    def test_python_fallback_and_separate_cli_status(self) -> None:
        old = self.bin / "python3"
        old.write_text("#!/bin/sh\necho 3.7\nexit 1\n")
        old.chmod(0o700)
        override = self.bin / "codex test"
        override.write_text('#!/bin/sh\ncase "$1" in\n'
                            ' --version) echo "codex-cli 1.2.3";;\n'
                            ' plugin) if [ "$2" = list ]; then echo \'{\"installed\": []}\'; fi;;\n'
                            ' *) exit 1;;\nesac\n')
        override.chmod(0o700)
        with patch.dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin"):
            info = bootstrap({"host": "test", "codexPath": str(override), "codexHome": "~/custom config"}, integration="codex")
        self.assertEqual(info["codexCliVersion"], "codex-cli 1.2.3")
        self.assertEqual(info["codexCliStatus"], "ready")
        self.assertFalse(info["codexInstalled"])
        self.assertEqual(info["codexHome"], str(self.home / "custom config"))
        self.assertEqual(info["pythonVersion"].split(".")[:2], list(map(str, sys.version_info[:2])))
        self.assertFalse(self.backend.exists())
        with self.assertRaisesRegex(RuntimeError, "Python"):
            bootstrap({**self.profile, "python": "~/bad path/python"})
        missing = bootstrap({**self.profile, "codexPath": "~/bad path/codex"}, integration="codex")
        self.assertEqual(missing["codexCliStatus"], "not-found")
        self.assertIsNone(missing["codexInstalled"])
        automatic = self.home / ".local/bin/codex"
        automatic.parent.mkdir(parents=True)
        automatic.symlink_to(override)
        self.assertEqual(bootstrap(self.profile, integration="codex")["codexCliPath"], str(automatic))

    def test_legacy_restore_then_viewer_migration_never_probes_codex(self) -> None:
        legacy = self.backend.with_name("backend")
        bootstrap(self.profile, install=True)
        self.backend.rename(legacy)
        stamp = (legacy / "plugin/server.py").stat().st_mtime_ns
        sessions = DesktopSessions()
        self.addCleanup(sessions.close)
        with patch("desktop_backend.runtime_bundle", side_effect=AssertionError("Silent migration")):
            state = sessions.connect(self.profile, restore_if=lambda: True)
        self.assertFalse(self.backend.exists())
        cli = self.home / "bin/codex"
        cli.parent.mkdir()
        cli.write_text('#!/bin/sh\ntouch "$HOME/cli-called"\nexit 1\n')
        cli.chmod(0o700)
        self.assertEqual(bootstrap(self.profile)["codexCliStatus"], "unchecked")
        bootstrap(self.profile, install=True, managed_only=True)
        self.assertTrue(self.backend.is_dir())
        self.assertFalse((self.home / "cli-called").exists())
        self.assertEqual(stamp, (legacy / "plugin/server.py").stat().st_mtime_ns)
        self.assertEqual(sessions.call(state["session"], "ping", {}), {})

    def test_antigravity_standalone_ssh_install_and_entrypoints(self) -> None:
        destination = self.home / ".gemini/config/plugins/atom-lens"
        for _ in range(2):
            state = bootstrap(self.profile, install=True, integration="antigravity")
            self.assertTrue(state["pluginManaged"] and state["pluginVerified"])
            self.assertIsNone(state["registered"], "No CLI cannot mean registration was verified")
        self.assertFalse(bootstrap(self.profile, integration="antigravity")["runtimeUpdateAvailable"])
        (destination / "mcp_config.json").write_text("{}", encoding="utf-8")
        stale = bootstrap(self.profile, integration="antigravity")
        self.assertTrue(stale["runtimeUpdateAvailable"])
        self.assertTrue(stale["launchNeedsUpdate"])
        bootstrap(self.profile, install=True, integration="antigravity")
        self.assertFalse(bootstrap(self.profile, integration="antigravity")["runtimeUpdateAvailable"])
        self.assertFalse(self.backend.exists())
        self.assertFalse(self.backend.with_name("backend").exists())
        self.assertFalse(self.codex.exists())
        self.assertFalse((destination / "plugin/.codex-plugin").exists())
        config = json.loads((destination / "mcp_config.json").read_text())["mcpServers"]["viewer"]
        command = [config["command"], *(arg.replace("${PLUGIN_ROOT}", str(destination)) for arg in config["args"])]
        for app in (False, True):
            extensions = {"io.modelcontextprotocol/ui": {}} if app else {}
            requests = [
                {"method": "initialize", "params": {"capabilities": {"extensions": extensions}}},
                {"method": "tools/list"},
                {"method": "tools/call", "params": {"name": "open_structure_path", "arguments": {}}},
            ]
            stream = "".join(json.dumps({**packet, "jsonrpc": "2.0", "id": i}) + "\n"
                             for i, packet in enumerate(requests))
            out = subprocess.run(command, text=True, input=stream, capture_output=True,
                                 cwd=destination, check=True, timeout=20)
            welcome, listing, launch = [json.loads(line)["result"] for line in out.stdout.splitlines()]
            self.assertEqual(welcome["serverInfo"]["version"], state["pluginVersion"])
            tools = {tool["name"]: tool for tool in listing["tools"]}
            self.assertIn("analyze_structure", tools)
            self.assertNotIn("list_shared_structures", tools)
            self.assertTrue(launch["structuredContent"]["browser"])
            self.assertEqual("open_structure" in tools, app)
            self.assertEqual("read_structure_source" in tools, app)
            if app:
                key = "com.google.antigravity/ui"
                entries = tools["open_structure_path"]["_meta"][key]["entrypoints"]
                self.assertEqual([item["type"] for item in entries], ["aux_pane", "global"])
                entry = tools["open_structure"]["_meta"][key]["entrypoints"][0]
                self.assertEqual(entry["type"], "file")
                self.assertIn(".xyz", entry["extensions"])

    def test_antigravity_refuses_an_existing_unmanaged_plugin(self) -> None:
        destination = self.home / ".gemini/config/plugins/atom-lens"
        destination.mkdir(parents=True)
        (destination / "keep").write_text("external")
        with self.assertRaisesRegex(RuntimeError, "未覆盖"):
            bootstrap(self.profile, install=True, integration="antigravity")
        self.assertEqual((destination / "keep").read_text(), "external")

    def test_plugin_settings_do_not_mutate_the_viewer_endpoint(self) -> None:
        store = ProfileStore(self.home / "servers.json")
        profile = store.save(self.profile)
        store.remember_plugin(profile, "antigravity", {"agyPath": "~/bin/agy", "agyPython": "/env/bin/python"})
        store.remember_plugin(profile, "codex", {"codexPath": "~/bin/codex", "codexHome": "~/config"})
        store.remember_plugin(None, "codex", {"codexPath": "/usr/local/bin/codex"})
        store.save({**self.profile, "id": profile["id"], "name": "new name"})
        saved = store.list()[0]
        self.assertEqual(connection_key(profile), connection_key(saved))
        self.assertEqual(saved["agyPython"], "/env/bin/python")
        self.assertEqual(saved["codexPath"], "~/bin/codex")
        self.assertEqual(saved["agyPath"], "~/bin/agy")
        self.assertFalse(store.reconnect_profiles())
        self.assertEqual(store.read()["localPlugins"]["codexPath"], "/usr/local/bin/codex")

    def test_launcher_does_not_interpolate_the_python_path(self) -> None:
        path = str(self.home / "it's a test")
        command = bootstrap_command({**self.profile, "python": path})
        self.assertEqual(shlex.split(command)[-1], path)
        result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ATOM_LENS_ERROR", result.stderr)


if __name__ == "__main__":
    unittest.main()
