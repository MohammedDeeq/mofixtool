"""Software-fault detection + repair runner tests. No phone needed."""
from __future__ import annotations

import unittest

from mofixtool.core.adb import Adb
from mofixtool.core.consent import ConsentRecord, ProofKind
from mofixtool.core.device import Device, Mode
from mofixtool.core.jobs import State
from mofixtool.core.shell import CmdResult
from mofixtool.software import faults
from mofixtool.software.faults import Fault, FixAction, RepairRunner

NORMAL = Device("R1", Mode.NORMAL, "samsung", "SM-A145F")
RECOVERY = Device("R2", Mode.RECOVERY, "samsung", "SM-A145F")

DF_FULL = "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/dm-5 100 99 1 99% /data"
DF_OK = "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/dm-5 100 40 60 40% /data"


class FakeAdb(Adb):
    def __init__(self, logcat="", pstore="", tombstones="", df=DF_OK,
                 cmd_ok=True) -> None:
        self._logcat = logcat
        self._pstore = pstore
        self._tombstones = tombstones
        self._df = df
        self._cmd_ok = cmd_ok
        self.ran: list[tuple] = []

    def logcat_dump(self, serial, lines=2000):
        return self._logcat

    def shell(self, serial, *args, timeout=None):
        self.ran.append(args)
        rc = 0 if self._cmd_ok else 1
        if args[:2] == ("ls", "/sys/fs/pstore"):
            return CmdResult(list(args), 0, self._pstore, "")
        if args[:2] == ("ls", "/data/tombstones"):
            return CmdResult(list(args), 0, self._tombstones, "")
        if args[:3] == ("df", "-k", "/data"):
            return CmdResult(list(args), 0, self._df, "")
        return CmdResult(list(args), rc, "", "" if rc == 0 else "err")


def consent() -> ConsentRecord:
    return ConsentRecord("T-1", "R1", "Axmed", "Cali", ProofKind.SHOP_SOLD,
                         data_wipe_accepted=True, customer_signature="Cali")


class DetectTests(unittest.TestCase):
    def test_bootloop_in_recovery(self) -> None:
        r = faults.detect(RECOVERY, FakeAdb())
        self.assertEqual(r.fault, Fault.BOOTLOOP)
        self.assertEqual(r.steps[0].action, FixAction.WIPE_CACHE)
        self.assertFalse(r.steps[0].destructive)       # cache wipe keeps data

    def test_kernel_panic(self) -> None:
        r = faults.detect(NORMAL, FakeAdb(pstore="dmesg-ramoops-0 console-ramoops-0"))
        self.assertEqual(r.fault, Fault.KERNEL_PANIC)
        self.assertTrue(r.metrics["kernel_crash_log"])

    def test_corrupt_system(self) -> None:
        r = faults.detect(NORMAL, FakeAdb(logcat="... system_server ... FATAL ..."))
        self.assertEqual(r.fault, Fault.CORRUPT_SYSTEM)

    def test_storage_full(self) -> None:
        r = faults.detect(NORMAL, FakeAdb(df=DF_FULL))
        self.assertEqual(r.fault, Fault.STORAGE_FULL)
        self.assertEqual(r.metrics["data_used_pct"], 99)
        self.assertEqual(r.steps[0].action, FixAction.TRIM_CACHES)

    def test_app_crashes_by_markers(self) -> None:
        r = faults.detect(NORMAL, FakeAdb(logcat="FATAL EXCEPTION\n" * 25))
        self.assertEqual(r.fault, Fault.APP_CRASHES)
        self.assertGreaterEqual(r.metrics["crash_markers"], 25)

    def test_app_crashes_by_tombstones(self) -> None:
        tombs = " ".join(f"tombstone_{i:02d}" for i in range(6))
        r = faults.detect(NORMAL, FakeAdb(tombstones=tombs))
        self.assertEqual(r.fault, Fault.APP_CRASHES)

    def test_healthy(self) -> None:
        r = faults.detect(NORMAL, FakeAdb())
        self.assertEqual(r.fault, Fault.NONE)
        self.assertEqual(r.steps, [])


class RepairRunnerTests(unittest.TestCase):
    def test_storage_full_auto_runs_trim(self) -> None:
        report = faults.detect(NORMAL, FakeAdb(df=DF_FULL))
        adb = FakeAdb(df=DF_FULL)
        out = RepairRunner().run(report, NORMAL, adb)
        self.assertIn(("pm", "trim-caches", "9999999999"), adb.ran)
        self.assertTrue(any("OK" in s for s in out.done_steps))
        # next step is MANUAL -> stops there, nothing destructive
        self.assertTrue(out.stopped_at)

    def test_destructive_step_blocks_without_consent(self) -> None:
        report = faults.detect(RECOVERY, FakeAdb())   # wipe_cache -> stock_flash(dest)
        # force the device to NORMAL-less path: run on recovery, cache wipe ok
        adb = FakeAdb()
        out = RepairRunner().run(report, RECOVERY, adb, consent=None)
        self.assertEqual(out.stopped_at, "Shub firmware rasmi ah (stock)")
        self.assertIn("consent", out.message.lower())
        self.assertEqual(out.job.state, State.VERIFYING)   # stopped cleanly, not failed

    def test_destructive_step_handoff_with_consent(self) -> None:
        report = faults.detect(RECOVERY, FakeAdb())
        out = RepairRunner().run(report, RECOVERY, FakeAdb(), consent=consent())
        self.assertIn("Shub firmware", out.stopped_at)
        self.assertIn("Flasher", out.needs)
        # the cache wipe ran first
        self.assertTrue(any("Wipe cache" in s for s in out.done_steps))

    def test_auto_failure_fails_job(self) -> None:
        report = faults.detect(NORMAL, FakeAdb(df=DF_FULL))
        out = RepairRunner().run(report, NORMAL, FakeAdb(df=DF_FULL, cmd_ok=False))
        self.assertEqual(out.job.state, State.FAILED)

    def test_healthy_does_nothing(self) -> None:
        report = faults.detect(NORMAL, FakeAdb())
        out = RepairRunner().run(report, NORMAL, FakeAdb())
        self.assertEqual(out.done_steps, [])
        self.assertIn("lama fulin", out.message)


if __name__ == "__main__":
    unittest.main()
