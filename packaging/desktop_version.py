"""Shared public version and update metadata for both desktop installers."""
from __future__ import annotations

# Configuration
release_version = "0.0.5"
preview_revision = None

import re


def release_metadata(target: str) -> dict[str, str | int | None]:
    """Older clients resolve an installer without an asset label to revision zero."""
    return {"version": release_version, "target": target, "preview": preview_revision, "build": 0}


def main() -> None:
    """Print the plain version for release automation, rejecting local previews."""
    if preview_revision is not None or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", release_version):
        raise SystemExit("A public desktop release requires X.Y.Z with no preview suffix.")
    if any(int(number) > 65535 for number in release_version.split(".")):
        raise SystemExit("Version components must fit the Windows installer version fields.")
    print(release_version)


if __name__ == "__main__":
    main()
