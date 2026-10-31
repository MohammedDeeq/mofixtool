"""FirmwareLibrary.add() copy-into-library test. No phone needed."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mofixtool.config import Config
from mofixtool.core.device import Device, Mode
from mofixtool.software.firmware import FirmwareLibrary, sha256_of


class AddTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(home=Path(self._tmp.name) / "home")
        self.lib = FirmwareLibrary(self.cfg)
        self.src = Path(self._tmp.name) / "A145FXXS6BXI2.zip"
        self.src.write_bytes(b"official-firmware-bytes" * 100)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_add_copies_into_firmware_dir_and_records(self) -> None:
        fw = self.lib.add(self.src, model="SM-A145F", version="A145FXXS6BXI2",
                          region="XSG", android="14")
        dest = self.cfg.firmware_dir / "A145FXXS6BXI2.zip"
        self.assertTrue(dest.exists(), "file copied into library")
        self.assertEqual(fw.sha256, sha256_of(self.src))
        self.assertEqual(fw.size_bytes, self.src.stat().st_size)
        self.assertEqual([f.file for f in self.lib.load()], ["A145FXXS6BXI2.zip"])

    def test_matches_device(self) -> None:
        self.lib.add(self.src, model="SM-A145F", version="v", region="", android="14")
        got = self.lib.for_device(Device("R1", Mode.FASTBOOT, model="SM-A145F"))
        self.assertEqual(len(got), 1)

    def test_readd_replaces_not_duplicates(self) -> None:
        for _ in range(2):
            self.lib.add(self.src, model="SM-A145F", version="v", region="", android="14")
        self.assertEqual(len(self.lib.load()), 1)

    def test_no_copy_when_already_in_dir(self) -> None:
        inside = self.cfg.firmware_dir / "x.zip"
        self.cfg.firmware_dir.mkdir(parents=True, exist_ok=True)
        inside.write_bytes(b"abc")
        fw = self.lib.add(inside, model="SM-X", version="v", region="", android="")
        self.assertEqual(fw.file, "x.zip")


if __name__ == "__main__":
    unittest.main()
