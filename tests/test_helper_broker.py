"""Verify SSH session discovery, legacy settings and simultaneous save routing."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"native"))
import broker
import connection


class BrokerTests(unittest.TestCase):
    def test_reuses_endpoint_not_existing_forwards(self) -> None:
        args = ["ssh","-T","-o","ControlMaster=no","-o","ControlPath=none","-R","forward",
                "-F","/tmp/custom config","-Jjump","-p","2222","lab","codex app-server"]
        host = broker.codex_profile(args)
        command = broker.worker_command(host)
        self.assertEqual(host["host"], "lab")
        self.assertEqual(host["config"], "/tmp/custom config")
        self.assertIn("jump", command)
        self.assertIn("2222", command)
        self.assertNotIn("forward", command)
        for flag in ("ClearAllForwardings=yes", "ForwardAgent=no", "ForwardX11=no",
                     "StrictHostKeyChecking=yes", "ControlPath=none", "PermitLocalCommand=no"):
            self.assertIn(flag, command)
        self.assertIsNone(broker.codex_profile(["ssh","lab","unrelated command"]))
        self.assertIn("snapshot_queue", command[-1])
        self.assertIsNone(broker.codex_profile(["ssh", "lab", "python3 -c 'print(\"app-server\")'"]))
        self.assertIsNone(broker.codex_profile(["ssh", "lab", "cat /tmp/app-server-proxy.sock"]))
        wrapped = broker.codex_profile(["ssh","-S","/tmp/shared","-o","ControlPath=/tmp/shared","lab",
                                        "sh -c 'cd /tmp && exec codex app-server proxy'"])
        self.assertEqual(wrapped["host"], "lab")
        self.assertEqual(wrapped["options"], [])

    def test_ssh_from_agent_tasks_is_never_auto_connected(self) -> None:
        listing = """10 1 /Applications/ChatGPT.app/Contents/MacOS/ChatGPT
11 10 /Applications/ChatGPT.app/Contents/Frameworks/Codex (Aperitif)
12 11 /usr/bin/ssh
13 11 /bin/zsh
14 13 /usr/bin/ssh
15 10 /some-other-app/Codex
16 15 /usr/bin/ssh
17 10
18 10 /usr/bin/ssh"""
        with patch.object(broker.subprocess, "check_output", return_value=listing), patch.object(
            broker, "process_arguments", side_effect=lambda pid: ["ssh", f"host-{pid}", "exec codex app-server proxy"]
        ) as read:
            self.assertEqual([p["host"] for p in broker.active_profiles()], ["host-12","host-18"])
            self.assertEqual([call.args[0] for call in read.call_args_list], [12,18])

    def test_legacy_and_independent_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"settings"
            a = {"config":"/a","host":"lab","installed":"/queue/a"}
            b = {"config":"/b","host":"lab","installed":"/queue/b"}
            path.write_text(json.dumps(a))
            with patch.object(connection,"settings_path",return_value=path):
                connection.update_profile("/b","lab",b)
                auto = dict(a,automatic=True,options=["-p","2222"])
                merged = broker.desired_profiles([auto],connection.read_profiles(path))
                self.assertEqual(len(merged),2)
                self.assertEqual(merged[("/a","lab")]["options"],["-p","2222"])
                connection.update_profile("/a","lab",None)
                self.assertEqual(connection.read_profiles(path),[b])
                targets=broker.desired_profiles([auto],connection.read_profiles(path))
                self.assertTrue(targets[("/a","lab")]["automatic"])

    def test_public_identity_persists_but_pair_code_is_only_local(self) -> None:
        import hashlib
        with tempfile.TemporaryDirectory() as tmp, patch.object(broker, "settings_path", return_value=Path(tmp)/"settings"), \
                patch.object(broker, "machine_model", return_value="Mac mini"):
            relay = broker.Broker()
            with patch.object(relay, "send") as send:
                relay.identify()
                code = send.call_args.args[0]["code"]
                receiver = relay.identity["receiver"]
                self.assertEqual(relay.identity["pairHash"], hashlib.sha256(f"atom-lens-v2:{code}".encode()).hexdigest())
                self.assertNotIn(code, json.dumps(relay.identity))
                relay.identify()
                self.assertEqual(relay.identity["receiver"], receiver)
                self.assertNotEqual(code, send.call_args.args[0]["code"])
                self.assertEqual((Path(tmp)/"save-device-id").stat().st_mode & 0o777, 0o600)

    def test_old_messages_wrong_devices_and_stale_sessions_never_reach_appkit(self) -> None:
        relay = broker.Broker()
        relay.identity = {"protocol": 2, "receiver": "a"*64, "model": "Mac", "pairHash": "b"*64}
        ready = {"protocol": 2, "kind": "ready", "receiver": "a"*64, "session": "c"*32}
        packet = {**ready, "kind": "snapshot", "id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"}
        for messages in (
            [{"kind":"ready"}, packet], [packet],
            [ready, {**packet, "session":"d"*32}], [ready, {**packet, "receiver":"d"*64}],
            [ready, {**packet,"id":"../../invalid"}], [ready, ready, packet],
        ):
            with self.subTest(messages=messages), patch.object(relay, "send") as ui:
                stream = "".join(f"{json.dumps(m)}\n" for m in messages)
                child = subprocess.Popen([sys.executable, "-I", "-B", "-c",
                                          f"import sys; input(); sys.stdout.write({stream!r})"],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
                relay.relay(("test", "workbench"), child)
                ui.assert_not_called()
                self.assertEqual(relay.ready, set())
                self.assertEqual(relay.requests, {})

    def test_two_live_workers_acknowledge_only_the_origin(self) -> None:
        relay=broker.Broker()
        relay.identity={"protocol":2,"receiver":"a"*64,"model":"Mac","pairHash":"b"*64}
        arrivals = threading.Event()
        messages=[]
        def collect(message: dict) -> None:
            messages.append(message)
            if len(messages)==2:
                arrivals.set()
        with tempfile.TemporaryDirectory() as folder, patch.object(relay,"send",collect):
            readers=[]
            for host in ("alpha","beta"):
                code="""import json,sys,pathlib
mac=json.loads(input())
route={'receiver':mac['receiver'],'session':'f'*32,'protocol':2}
print(json.dumps({**route,'kind':'ready'}),flush=True)
print(json.dumps({**route,'kind':'snapshot','id':'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'}),flush=True)
pathlib.Path(sys.argv[1]).write_text(input())
"""
                process=subprocess.Popen([sys.executable,"-c",code,str(Path(folder)/host)],
                                         stdin=subprocess.PIPE,stdout=subprocess.PIPE)
                thread=threading.Thread(target=relay.relay,args=(("config",host),process))
                thread.start()
                readers.append(thread)
            self.assertTrue(arrivals.wait(5))
            outcomes={"alpha":"saved","beta":"cancelled"}
            replies=[dict(id=m["id"],route=m["route"],session=m["session"],receiver=m["receiver"],
                          status=outcomes[m["route"][1]]) for m in messages]
            replies.append(dict(replies[0],session="0"*32,status="error"))
            stream=io.TextIOWrapper(io.BufferedReader(io.BytesIO(
                b"".join((json.dumps(r)+"\n").encode() for r in reversed(replies)))))
            with patch.object(sys,"stdin",stream):
                relay.acknowledgments()
            for reader in readers:
                reader.join(5)
                self.assertFalse(reader.is_alive())
            for host,status in outcomes.items():
                self.assertEqual(json.loads((Path(folder)/host).read_text())["status"],status)

if __name__ == "__main__":
    unittest.main()
