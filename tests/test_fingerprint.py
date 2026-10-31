"""Fingerprint diagnostic tests, using output captured from a real Galaxy A14
(SM-A145F, Goodix side-key sensor) whose sensor had stopped answering."""
from __future__ import annotations

import unittest

from mofixtool.core.adb import Adb
from mofixtool.core.device import Device, Mode
from mofixtool.core.shell import CmdResult
from mofixtool.diagnostics import fingerprint as fp
from mofixtool.diagnostics.result import Status

# --- captured from the phone (trimmed) ---
FEATURES = ("feature:android.hardware.biometrics.face\n"
            "feature:android.hardware.fingerprint\n")
DEV = "ashmem binder goodix_fp input kmsg null tty"
PS = ("NAME\nvendor.samsung.hardware.biometrics.face-service\n"
      "vendor.samsung.hardware.biometrics.fingerprint-service\n")
DUMPSYS_BROKEN = """Dumping for sensorId: 0, provider: FingerprintProvider
Fps state: 0
{"service":"FingerprintProvider\\/default","prints":[{"id":0,"count":0,"accept":0},{"id":10,"count":0}]}
HAL deaths since last reboot: 0
 daemon version :
 sensor info : None
 SL : 1
 latest sensor status : 0
"""
LOGS_BOOT_BROKEN = """\
10-30 10:30:33.403   878   878 I bauth_FPBAuthService: sensor_type complete :
10-30 10:30:33.555   878   878 E bauth_FPBAuthService: controlOp : common_prepare fail , opcode = 8, cnt = 1
10-30 10:30:33.570   878   878 E bauth_FPBAuthService: controlOp : common_prepare fail , opcode = 8, cnt = 2
10-30 10:30:33.586   878   878 E bauth_FPBAuthService: controlOp : common_prepare fail , opcode = 8, cnt = 3
10-30 10:31:08.288   878   878 E bauth_FPBAuthService: request_enumerate DB error
10-30 10:31:08.294   878   878 E bauth_FPBAuthService: FP Sensor is out of order 1, 1, 0, 0
"""
# what a healthy Samsung reports (sensor identified, prints enrolled)
DUMPSYS_OK = DUMPSYS_BROKEN.replace('"count":0,"accept"', '"count":2,"accept"') \
    .replace(" daemon version : ", " daemon version : 8.0.0.3") \
    .replace(" sensor info : None", " sensor info : GOODIX_GW36H")


def state(features=FEATURES, dev=DEV, ps=PS, dumpsys=DUMPSYS_BROKEN, logs="",
          uptime=600.0) -> fp.FingerprintState:
    st = fp.FingerprintState()
    st.has_feature = fp.parse_features(features)
    st.dev_node, st.vendor = fp.parse_dev_nodes(dev)
    st.hal_running = fp.parse_hal(ps)
    fp.parse_dumpsys(dumpsys, st)
    fp.parse_logs(logs, st)
    st.uptime_h = uptime / 3600
    return st


class ParseTests(unittest.TestCase):
    def test_real_dumpsys(self) -> None:
        st = state()
        self.assertEqual((st.dev_node, st.vendor), ("goodix_fp", "Goodix"))
        self.assertTrue(st.hal_running)
        self.assertEqual((st.hal_deaths, st.enrolled), (0, 0))
        self.assertEqual(st.sensor_info, "None")
        self.assertEqual(st.daemon_version, "")      # must not swallow the next line
        self.assertTrue(st.samsung_unidentified)

    def test_real_boot_logs(self) -> None:
        st = state(logs=LOGS_BOOT_BROKEN)
        self.assertEqual((st.out_of_order, st.prepare_fails), (1, 3))
        self.assertTrue(st.db_corrupted)
        self.assertTrue(st.sensor_type_empty)

    def test_vendors(self) -> None:
        for node, vendor in (("esfp0", "Egis"), ("fpc1020", "FPC"), ("qbt1000", "Qualcomm"),
                             ("silead_fp", "Silead"), ("goodix_fp", "Goodix")):
            with self.subTest(node):
                self.assertEqual(fp.parse_dev_nodes(f"null {node} tty")[1], vendor)
        self.assertEqual(fp.parse_dev_nodes("null tty kmsg"), ("", ""))

    def test_uptime(self) -> None:
        self.assertAlmostEqual(fp.parse_uptime_hours("7200.5 1000.0"), 2.0, places=2)
        self.assertIsNone(fp.parse_uptime_hours(""))


class VerdictTests(unittest.TestCase):
    def test_the_a14_case_is_hardware_fail(self) -> None:
        r = fp.evaluate(state(logs=LOGS_BOOT_BROKEN))
        self.assertEqual(r.status, Status.FAIL)
        self.assertIn("Goodix", r.summary)
        self.assertIn("flex", r.likely_cause)
        self.assertIn("natiijo", r.likely_cause)        # DB wipe explained as a consequence

    def test_no_boot_logs_after_long_uptime_is_warn_restart(self) -> None:
        r = fp.evaluate(state(uptime=29 * 3600))
        self.assertEqual(r.status, Status.WARN)
        self.assertIn("Dib u bilow", r.recommendation)
        self.assertIn("29 saacadood", r.likely_cause)

    def test_healthy(self) -> None:
        r = fp.evaluate(state(dumpsys=DUMPSYS_OK))
        self.assertEqual(r.status, Status.PASS)
        self.assertIn("2 far kaydsan", r.summary)

    def test_no_sensor(self) -> None:
        r = fp.evaluate(state(features="feature:android.hardware.camera\n"))
        self.assertEqual(r.status, Status.SKIP)

    def test_hal_crashing(self) -> None:
        r = fp.evaluate(state(dumpsys=DUMPSYS_OK.replace("reboot: 0", "reboot: 4")))
        self.assertEqual(r.status, Status.WARN)
        self.assertIn("4 jeer", r.summary)

    def test_db_only(self) -> None:
        r = fp.evaluate(state(dumpsys=DUMPSYS_OK,
                              logs="E bauth: request_enumerate DB error\n"))
        self.assertEqual(r.status, Status.WARN)
        self.assertIn("Tirtir faraha", r.recommendation)


class FakeAdb(Adb):
    """Replays the captured A14 output for collect()."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def _run(self, *args, serial=None, timeout=None):
        if args[:3] == ("shell", "dumpsys", "fingerprint"):
            return CmdResult(list(args), 0, DUMPSYS_BROKEN, "")
        return CmdResult(list(args), 1, "", "")

    def shell(self, serial, *args, timeout=None):
        self.calls.append(args)
        out = {("pm", "list", "features"): FEATURES, ("ls", "/dev"): DEV,
               ("ps", "-A", "-o", "NAME"): PS, ("cat", "/proc/uptime"): "600.0 10.0"}
        if args in out:
            return CmdResult(list(args), 0, out[args], "")
        if args and args[0].startswith("logcat"):
            return CmdResult(list(args), 0, LOGS_BOOT_BROKEN, "")
        return CmdResult(list(args), 1, "", "")


class CollectTests(unittest.TestCase):
    def test_run_end_to_end(self) -> None:
        adb = FakeAdb()
        r = fp.run(Device("RF8W", Mode.NORMAL, "samsung", "SM-A145F"), adb)
        self.assertEqual(r.status, Status.FAIL)
        # the log filter runs on the phone, as one remote command line
        log_cmd = next(c for c in adb.calls if c[0].startswith("logcat"))
        self.assertEqual(len(log_cmd), 1)
        self.assertIn("grep -E", log_cmd[0])


if __name__ == "__main__":
    unittest.main()
