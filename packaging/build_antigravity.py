"""Package the shared viewer for Antigravity without a machine-specific interpreter."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from install import check_server, prepare_antigravity


def main() -> None:
    output = root / "dist/antigravity"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as folder:
        package = Path(folder) / "atom-lens"
        prepare_antigravity(root, package)
        check_server(package, Path(sys.executable))
        if agy := shutil.which("agy"):
            subprocess.run([agy, "plugin", "validate", str(package), "--strict"], check=True, timeout=30)
        target = output / "Atom-Lens-Antigravity.zip"
        pending = Path(folder) / target.name
        with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as bundle:
            for path in sorted(package.rglob("*")):
                if path.is_file():
                    bundle.write(path, path.relative_to(package).as_posix())
        pending.replace(target)
    print(target)


if __name__ == "__main__":
    main()
