"""Exercise installation without a real host or personal SSH configuration."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
import connection
import broker


class HelperConnectionTests(unittest.TestCase):
    def test_aliases_include_patterns_and_cycle(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            config = folder / "ssh config"
            extra = folder / "extra.conf"
            config.write_text(f'Include "{extra}"\nHost = user-host *.example !excluded\n', encoding="utf-8", newline="\n")
            extra.write_text(f'Include "{config}"\nHost=second third\nHost *\n', encoding="utf-8", newline="\n")
            self.assertEqual(connection.host_aliases(config), ["second", "third", "user-host"])

    def test_aliases_preserve_windows_backslashes_and_comments(self) -> None:
        self.assertEqual(
            connection.split_ssh_values(r'C:\Users\yangl\.ssh\conf.d\*.conf'),
            [r'C:\Users\yangl\.ssh\conf.d\*.conf'],
        )
        self.assertEqual(
            connection.split_ssh_values(r'''"C:\Users\O'Brien\my dir\extra.conf" C:\alt\*.conf # trailing "comment'''),
            [r"C:\Users\O'Brien\my dir\extra.conf", r'C:\alt\*.conf'],
        )
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            conf_dir = folder / "conf.d"
            conf_dir.mkdir()
            included = conf_dir / "win.conf"
            included.write_text("Host win-included-host # inline comment\n", encoding="utf-8", newline="\n")
            quoted_dir = folder / "O'Brien dir"
            quoted_dir.mkdir()
            quoted = quoted_dir / "extra.conf"
            quoted.write_text("Host quoted-host\n", encoding="utf-8", newline="\n")
            config = folder / "config"
            config.write_text(
                f'Include {conf_dir / "*.conf"}\n'
                f'Include="{quoted}" ""\n'
                "Host direct-host\n",
                encoding="utf-8",
                newline="\n",
            )
            self.assertEqual(
                connection.host_aliases(config),
                ["direct-host", "quoted-host", "win-included-host"],
            )

    def test_manual_legacy_zipapp_cannot_claim_an_old_inbox(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.pyz"
            with zipfile.ZipFile(path, "w") as bundle:
                bundle.comment = b"Structure Viewer snapshot queue"
                bundle.writestr("__main__.py", "raise SystemExit(99)")
            worker = subprocess.run([sys.executable, "-I", "-B", "-c", broker.manual_queue, str(path)],
                                    env={"HOME": directory}, capture_output=True, timeout=5)
            self.assertEqual(worker.returncode, 42)

    def test_deploy_and_run_in_path_with_shell_characters(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / "folder with ' quotes; and $" / "queue.pyz"
            config = folder / "config"
            config.touch()
            settings = folder / "connection.json"
            args = {"config": str(config), "host": "test", "queue": str(path)}
            # Execute the actual remote shell command locally in an isolated home.
            with patch.object(connection, "settings_path", return_value=settings), patch.object(
                connection, "ssh_args", return_value=["/bin/sh", "-c"]
            ):
                connection.configure(args, root / "plugin")
                connection.configure(args, root / "plugin")
                identity = {"protocol": 2, "model": "Mac mini", "receiver": "a" * 64, "pairHash": "b" * 64}
                worker = subprocess.run([sys.executable, "-I", "-B", "-c", broker.manual_queue, str(path)], env={"HOME": str(folder)},
                                        input=(json.dumps(identity) + "\n").encode(), capture_output=True, timeout=5, check=True)
                self.assertIn(b'"kind": "ready"', worker.stdout)
                other = folder / "other.pyz"
                other.write_text("keep")
                saved = settings.read_bytes()
                with self.assertRaises(ValueError):
                    connection.configure(dict(args, queue=str(other)), root / "plugin")
                self.assertEqual(other.read_text(), "keep")
                self.assertEqual(settings.read_bytes(), saved)


if __name__ == "__main__":
    unittest.main()
