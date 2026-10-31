"""Backup encryption tests. No phone needed: adb is replaced by a fake.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from mofixtool.config import Config
from mofixtool.core.device import Device, Mode
from mofixtool.core.jobs import Job, State
from mofixtool.core.shell import CmdResult
from mofixtool.software import backup
from mofixtool.software.backup import BackupError, BackupManager


def _enc(data: bytes, key: bytes, ctx: str = "T-1|SER|data/00000.bin") -> bytes:
    out = io.BytesIO()
    backup.encrypt_stream(io.BytesIO(data), out, key, ctx)
    return out.getvalue()


def _dec(blob: bytes, key: bytes, ctx: str = "T-1|SER|data/00000.bin") -> bytes:
    out = io.BytesIO()
    backup.decrypt_stream(io.BytesIO(blob), out, key, ctx)
    return out.getvalue()


class SmallChunks(unittest.TestCase):
    """Use tiny chunks so multi-chunk paths are exercised with small data."""

    def setUp(self) -> None:
        self._chunk = backup.CHUNK
        backup.CHUNK = 64
        self.key = os.urandom(32)

    def tearDown(self) -> None:
        backup.CHUNK = self._chunk


class StreamRoundTrip(SmallChunks):
    def test_round_trip_sizes(self) -> None:
        for size in (0, 1, 63, 64, 65, 64 * 5, 1000):
            data = os.urandom(size)
            with self.subTest(size=size):
                blob = _enc(data, self.key)
                if size >= 16:
                    self.assertNotIn(data, blob)
                self.assertEqual(_dec(blob, self.key), data)

    def test_returns_plaintext_sha256(self) -> None:
        import hashlib
        data = b"x" * 200
        out = io.BytesIO()
        sha = backup.encrypt_stream(io.BytesIO(data), out, self.key, "c")
        self.assertEqual(sha, hashlib.sha256(data).hexdigest())

    def test_wrong_key_fails(self) -> None:
        blob = _enc(b"secret photo", self.key)
        with self.assertRaises(BackupError):
            _dec(blob, os.urandom(32))

    def test_bound_to_ticket_and_blob(self) -> None:
        blob = _enc(b"secret photo", self.key, "T-1|SER|data/00000.bin")
        for ctx in ("T-2|SER|data/00000.bin", "T-1|OTHER|data/00000.bin",
                    "T-1|SER|data/00001.bin"):
            with self.subTest(ctx=ctx), self.assertRaises(BackupError):
                _dec(blob, self.key, ctx)

    def test_tampered_byte_fails(self) -> None:
        blob = bytearray(_enc(b"A" * 300, self.key))
        blob[-5] ^= 0x01
        with self.assertRaises(BackupError):
            _dec(bytes(blob), self.key)

    def _chunks(self, blob: bytes) -> list[bytes]:
        body, out = blob[len(backup.MAGIC):], []
        while body:
            size = int.from_bytes(body[12:16], "big")
            out.append(body[:16 + size])
            body = body[16 + size:]
        return out

    def test_truncation_detected(self) -> None:
        chunks = self._chunks(_enc(b"B" * 300, self.key))
        self.assertGreater(len(chunks), 2)
        cut = backup.MAGIC + b"".join(chunks[:-1])       # drop the final chunk
        with self.assertRaises(BackupError):
            _dec(cut, self.key)

    def test_reorder_detected(self) -> None:
        chunks = self._chunks(_enc(os.urandom(300), self.key))
        swapped = backup.MAGIC + b"".join([chunks[1], chunks[0]] + chunks[2:])
        with self.assertRaises(BackupError):
            _dec(swapped, self.key)

    def test_not_a_backup(self) -> None:
        with self.assertRaises(BackupError):
            _dec(b"hello world", self.key)


class FakeAdb:
    """Stands in for core.adb.Adb: `pull` writes files, `shell` returns text."""

    def __init__(self, missing: tuple[str, ...] = ()) -> None:
        self.missing = missing
        self.pushed: list[tuple[str, str]] = []

    def pull(self, serial, remote, local, timeout=None):
        name = remote.rsplit("/", 1)[1]
        if name in self.missing:
            return CmdResult(["adb", "pull"], 1, "", f"remote object '{remote}' does not exist")
        d = Path(local) / name
        (d / "Camera").mkdir(parents=True)
        (d / "Camera" / "IMG_0001.jpg").write_bytes(os.urandom(500))
        (d / "note.txt").write_text(f"{name} faylka", "utf-8")
        return CmdResult(["adb", "pull"], 0, "1 file pulled", "")

    def push(self, serial, local, remote, timeout=None):
        self.pushed.append((Path(local).name, remote))
        return CmdResult(["adb", "push"], 0, "", "")

    def shell(self, serial, *args, timeout=None):
        if args[:2] == ("content", "query"):
            out = ("Row: 0 display_name=Cali Axmed, data1=+252 61 1234567\n"
                   "Row: 1 display_name=Dukaan, Xamar, data1=NULL\n")
        elif args == ("pm", "list", "packages", "-3"):
            out = "package:com.whatsapp\npackage:so.hormuud.evc\n"
        elif args == ("pm", "list", "packages"):
            out = "package:android\npackage:com.whatsapp\npackage:so.hormuud.evc\n"
        else:
            return CmdResult(list(args), 1, "", "unknown")
        return CmdResult(list(args), 0, out, "")


class ManagerTests(SmallChunks):
    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(home=Path(self._tmp.name) / "home")
        self.adb = FakeAdb()
        self.mgr = BackupManager(self.cfg, adb=self.adb)
        self.dev = Device("R58W:5555", Mode.NORMAL, "samsung", "SM-A546E")

    def tearDown(self) -> None:
        super().tearDown()
        self._tmp.cleanup()

    def _backup(self, ticket: str = "T-0142", job: Job | None = None):
        res = self.mgr.create(self.dev, ticket, job=job)
        self.assertTrue(res.ok, res.error)
        return res

    def test_create_and_restore_round_trip(self) -> None:
        res = self._backup()
        # stored under backups_dir/<serial>/<timestamp>/ with a safe serial
        self.assertEqual(res.path.parent.parent, self.cfg.backups_dir)
        self.assertEqual(res.path.parent.name, "R58W_5555")
        self.assertFalse((res.path / ".staging").exists(), "plaintext left behind")

        meta = json.loads((res.path / "metadata.json").read_text("utf-8"))
        for k in ("created", "serial", "ticket_id", "key_id", "sha256"):
            self.assertIn(k, meta)
        self.assertEqual(meta["serial"], "R58W:5555")
        self.assertIn("manifest.bin", meta["sha256"])
        self.assertEqual(meta["files"], 3 * 2 + 2)        # 3 media dirs x2 + contacts + apps

        # nothing readable in the encrypted folder
        for f in res.path.rglob("*.bin"):
            self.assertNotIn(b"faylka", f.read_bytes())

        out = Path(self._tmp.name) / "restored"
        rr = self.mgr.restore(res.path, "T-0142", out)
        self.assertTrue(rr.ok, rr.error)
        self.assertEqual(rr.files, meta["files"])
        self.assertEqual((out / "media" / "DCIM" / "note.txt").read_text("utf-8"),
                         "DCIM faylka")
        self.assertEqual(rr.contacts[0], {"name": "Cali Axmed", "number": "+252 61 1234567"})
        self.assertEqual(rr.contacts[1], {"name": "Dukaan, Xamar", "number": ""})
        self.assertEqual(rr.apps, ["com.whatsapp", "so.hormuud.evc"])

    def test_restore_pushes_media(self) -> None:
        res = self._backup()
        rr = self.mgr.restore(res.path, "T-0142", Path(self._tmp.name) / "r",
                              device=self.dev, push_media=True)
        self.assertTrue(rr.ok, rr.error)
        self.assertEqual(sorted(rr.pushed), ["DCIM", "Download", "Pictures"])

    def test_restore_wrong_ticket_or_missing_key(self) -> None:
        res = self._backup("T-1")
        self._backup("T-2")
        rr = self.mgr.restore(res.path, "T-2", Path(self._tmp.name) / "x")
        self.assertFalse(rr.ok)
        self.mgr.keys.delete("T-1")
        rr = self.mgr.restore(res.path, "T-1", Path(self._tmp.name) / "y")
        self.assertFalse(rr.ok)
        self.assertIn("Furaha", rr.error)

    def test_restore_detects_tampered_blob(self) -> None:
        res = self._backup()
        blob = res.path / "data" / "00000.bin"
        data = bytearray(blob.read_bytes())
        data[-1] ^= 0xFF
        blob.write_bytes(bytes(data))
        rr = self.mgr.restore(res.path, "T-0142", Path(self._tmp.name) / "z")
        self.assertFalse(rr.ok)
        self.assertIn("Checksum", rr.error)

    def test_job_moves_to_backup_state(self) -> None:
        job = Job("flash", self.dev.serial, "T-0142")
        job.transition(State.PREFLIGHT)
        res = self._backup(job=job)
        self.assertEqual(job.state, State.BACKUP)
        self.assertEqual(job.data["backup"], str(res.path))
        job.transition(State.EXECUTING)      # the caller can continue

    def test_failed_backup_fails_job(self) -> None:
        job = Job("reset", self.dev.serial, "T-9")
        job.transition(State.PREFLIGHT)
        dev = Device("X", Mode.FASTBOOT)
        res = self.mgr.create(dev, "T-9", job=job)
        self.assertFalse(res.ok)
        self.assertEqual(job.state, State.FAILED)

    def test_ticket_required(self) -> None:
        self.assertFalse(self.mgr.create(self.dev, "").ok)

    def test_partial_media_still_backs_up(self) -> None:
        self.mgr.adb = FakeAdb(missing=("Pictures",))
        res = self._backup()
        pics = next(i for i in res.items if i.name == "Pictures")
        self.assertFalse(pics.ok)
        self.assertIn("does not exist", pics.detail)

    def test_purge_expired(self) -> None:
        old = self._backup("T-OLD").path
        new = self._backup("T-NEW").path
        meta = json.loads((old / "metadata.json").read_text("utf-8"))
        meta["created"] -= (self.cfg.backup_retention_days + 1) * 86400
        (old / "metadata.json").write_text(json.dumps(meta), "utf-8")

        removed = self.mgr.purge_expired()
        self.assertEqual(removed, [old])
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertIsNone(self.mgr.keys.get("T-OLD"), "expired ticket key not shredded")
        self.assertIsNotNone(self.mgr.keys.get("T-NEW"))

    def test_retention_is_configurable(self) -> None:
        self.cfg.backup_retention_days = 0
        b = self._backup().path
        self.assertEqual(self.mgr.purge_expired(now=time.time() + 5), [b])


class ParsingTests(unittest.TestCase):
    def test_packages(self) -> None:
        self.assertEqual(backup.parse_packages("package:b\npackage:a\nnoise\n"), ["a", "b"])

    def test_content_rows_with_commas(self) -> None:
        rows = backup.parse_content_rows(
            "Row: 0 display_name=A, B, data1=123\nNo result found.\n",
            ("display_name", "data1"))
        self.assertEqual(rows, [{"display_name": "A, B", "data1": "123"}])


if __name__ == "__main__":
    unittest.main()
