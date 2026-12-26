"""Optional offline check of the installed DeepSeek Harness CLI using a disposable account.

Run python3 tests/verify_deepseek.py on macOS or Linux. The Desktop profile is
reserved for the Electron app. This check never starts a chat or reads user settings.
"""
from __future__ import annotations

# Configuration
profile_names = ("acp", "headless", "web", "project-acp")
timeout_seconds = 20

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "native"))
from desktop_backend import bootstrap
from remote_bootstrap import harness_paths


def compose(cli: str, name: str, home: Path, initialize: bool = False) -> bytes:
    """Ask Harness to merge its own YAML, but do not print its configuration."""
    command = [cli, "--profile", name, "--dump-config"]
    if name == "project-acp" and initialize:
        if Path(os.environ["DSH_HOME"]) != home / ".dsh" or (home / ".dsh/profiles" / name).exists():
            raise ValueError("The custom profile must be new and in the test account.")
        command.extend(["--from-default-profile", "acp"])
    result = subprocess.run(command, cwd=home, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=timeout_seconds, check=True)
    return result.stdout


def verify(cli: str, home: Path) -> None:
    """Check repeated installation and isolation in the actual Harness profile reader."""
    for name in profile_names:
        before = compose(cli, name, home, initialize=True)
        assert b"mcp-atom-lens" not in before
        if name in ("web", "project-acp"):
            # The directory belongs only to this run. Have the real Harness
            # parse both forms before and after merging the managed entry.
            profile = home / ".dsh/profiles" / name / "cordis.patch.yml"
            assert Path(os.environ["DSH_HOME"]) == home / ".dsh" and not profile.is_symlink()
            content = (b"\xef\xbb\xbf# example: []\r\n  [ ] # defaults\r\n" if name == "web"
                       else b"# existing list\n  - insert: []\n")
            profile.write_bytes(content)
            assert b"mcp-atom-lens" not in compose(cli, name, home)
        options = {"dshProfile": name, "dshPath": cli}
        for _ in range(2):
            installed = bootstrap(options, integration="deepseek", local=True, install=True)
            assert installed["pluginVerified"] and installed["registered"]
            assert installed["dshProfile"] == name
            configuration = compose(cli, name, home)
            assert configuration.count(b"- id: mcp-atom-lens") == 1
            assert b"serverName: atom_lens" in configuration
            assert str(home / ".local/share/atom-lens/deepseek" / name).encode() in configuration
        state = bootstrap(options, integration="deepseek", local=True)
        assert state["registered"] and not state["runtimeUpdateAvailable"]
        print(f"{name}: self-test, repeated install and composed configuration passed.")
    selection = bootstrap({}, integration="deepseek", local=True)
    assert selection["chooseProfile"] and set(selection["dshProfiles"]) == set(profile_names)


def main() -> None:
    cli, _ = harness_paths("")
    if not cli:
        raise SystemExit("Install DeepSeek Harness to run this optional integration check.")
    with TemporaryDirectory(prefix="lens-harness-") as temporary:
        home = Path(temporary).resolve()
        env = {"HOME": str(home), "USERPROFILE": str(home), "DSH_HOME": str(home / ".dsh"),
               "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"),
               "PATH": os.environ.get("PATH", ""), "LANG": "en_US.UTF-8", "TMPDIR": str(home)}
        with patch.dict(os.environ, env, clear=True):
            verify(cli, home)


if __name__ == "__main__":
    main()
