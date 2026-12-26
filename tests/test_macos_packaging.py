"""Regression tests for detaching temporary DMGs on macOS build workers."""
from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import plistlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
from build_macos import detach_volume


class MacImageTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.mount = root / "mount"
        self.mount.mkdir()
        self.image = root / "rw.dmg"
        self.busy = subprocess.CompletedProcess(["hdiutil", "detach"], 1, "", "Resource busy")
        self.done = subprocess.CompletedProcess(["hdiutil", "detach"], 0)
        mocks = ExitStack()
        self.addCleanup(mocks.close)
        self.detach = mocks.enter_context(patch("build_macos.subprocess.run"))
        self.info = mocks.enter_context(patch("build_macos.subprocess.check_output"))
        mocks.enter_context(patch("build_macos.time.sleep"))
        mocks.enter_context(patch.object(Path, "is_mount", return_value=False))

    def attached(self, *disks: str) -> bytes:
        """Include another image with the same filename and a different device."""
        entries = [{"image-path": str(self.image.parent / "other/rw.dmg"),
                    "system-entities": [{"dev-entry": "/dev/disk99"}]}]
        for disk in disks:
            entries.append({"image-path": str(self.image.resolve()),
                            "system-entities": [{"dev-entry": f"{disk}s1"}, {"dev-entry": disk}]})
        return plistlib.dumps({"images": entries})

    def test_success_skips_disk_lookup(self) -> None:
        self.detach.return_value = self.done
        detach_volume(self.mount, self.image)
        self.info.assert_not_called()

    def test_ejected_but_mount_directory_remains(self) -> None:
        self.detach.return_value = self.busy
        self.info.return_value = self.attached()
        detach_volume(self.mount, self.image)
        self.assertTrue(self.mount.is_dir())
        self.assertEqual(self.detach.call_count, 1)

    def test_retry_after_partial_unmount_uses_the_whole_disk(self) -> None:
        self.detach.side_effect = [self.busy, self.done]
        self.info.return_value = self.attached("/dev/disk5")
        detach_volume(self.mount, self.image)
        self.assertEqual(self.detach.call_args.args[0], ["/usr/bin/hdiutil", "detach", "/dev/disk5"])

    def test_never_force_eject_a_reused_device(self) -> None:
        self.detach.return_value = self.busy
        self.info.side_effect = [self.attached("/dev/disk5")] * 5 + [self.attached()]
        detach_volume(self.mount, self.image)
        self.assertEqual(self.detach.call_count, 6)
        self.assertFalse(any("-force" in call.args[0] for call in self.detach.call_args_list))

    def test_unidentified_or_ambiguous_device_stops_retries(self) -> None:
        for disks in (("/dev/disk5s1",), ("/dev/disk4", "/dev/disk5")):
            with self.subTest(disks=disks):
                self.detach.reset_mock()
                self.detach.return_value = self.busy
                self.info.return_value = self.attached(*disks)
                with self.assertRaises(RuntimeError):
                    detach_volume(self.mount, self.image)
                self.assertEqual(self.detach.call_count, 1)

    def test_mount_still_active_but_image_missing_fails_closed(self) -> None:
        self.detach.return_value = self.busy
        self.info.return_value = self.attached()
        with patch.object(Path, "is_mount", return_value=True), self.assertRaises(subprocess.CalledProcessError):
            detach_volume(self.mount, self.image)
        self.assertEqual(self.detach.call_count, 1)

    def test_persistent_failure_is_not_ignored(self) -> None:
        self.detach.return_value = self.busy
        self.info.return_value = self.attached("/dev/disk6")
        with self.assertRaises(subprocess.CalledProcessError):
            detach_volume(self.mount, self.image)
        self.assertEqual(self.detach.call_args.args[0], ["/usr/bin/hdiutil", "detach", "-force", "/dev/disk6"])

    def test_force_can_finish_asynchronously(self) -> None:
        self.detach.return_value = self.busy
        self.info.side_effect = [self.attached("/dev/disk6")] * 6 + [self.attached()]
        detach_volume(self.mount, self.image)
        self.assertEqual(self.detach.call_count, 7)


if __name__ == "__main__":
    unittest.main()
