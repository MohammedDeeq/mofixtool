"""Helper-app protocol + guided evaluation tests. No phone needed."""
from __future__ import annotations

import base64
import json
import unittest

from mofixtool.core.adb import Adb
from mofixtool.core.device import Device, Mode
from mofixtool.core.shell import CmdResult
from mofixtool.diagnostics import guided, helper, runner
from mofixtool.diagnostics.helper import (HelperClient, HelperError,
                                          HelperProtocolError, HelperResult,
                                          HelperTimeout)
from mofixtool.diagnostics.result import Status

DEV = Device("SER1", Mode.NORMAL, "samsung", "SM-A546E")


def result_json(test: str, data: dict, session: str = "abc123", status: str = "pass",
                **extra) -> str:
    return json.dumps({"protocol": 1, "session": session, "test": test,
                       "status": status, "started": 100.0, "finished": 112.5,
                       "data": data, "errors": [], **extra})


def hr(test: str, data: dict, status: str = "pass") -> HelperResult:
    return helper.parse_result(result_json(test, data, status=status))


class ParseTests(unittest.TestCase):
    def test_valid(self) -> None:
        r = helper.parse_result(result_json("touch", {"cols": 1}), "abc123", "touch")
        self.assertEqual((r.test, r.status, r.duration), ("touch", "pass", 12.5))

    def test_rejects(self) -> None:
        bad = {
            "not json": "{nope",
            "not object": "[1, 2]",
            "protocol": result_json("touch", {}, protocol=2),
            "status": result_json("touch", {}, status="great"),
            "data type": result_json("touch", []),   # type: ignore[arg-type]
            "too big": result_json("touch", {"x": "a" * (helper.MAX_RESULT_BYTES + 1)}),
        }
        for name, text in bad.items():
            with self.subTest(name), self.assertRaises(HelperProtocolError):
                helper.parse_result(text)

    def test_session_and_test_must_match(self) -> None:
        with self.assertRaises(HelperProtocolError):
            helper.parse_result(result_json("touch", {}), session="other")
        with self.assertRaises(HelperProtocolError):
            helper.parse_result(result_json("touch", {}), test="camera")

    def test_logcat_chunks(self) -> None:
        payload = base64.b64encode(result_json("sensors", {"a": 1}).encode()).decode()
        a, b = payload[:30], payload[30:]
        log = (f"MOFIX_RESULT abc123 2/2 {b}\n"
               f"MOFIX_RESULT zzz999 1/1 AAAA\n"            # another session
               f"MOFIX_RESULT abc123 1/2 {a}\n")
        r = helper.parse_logcat(log, "abc123", "sensors")
        self.assertEqual((r.test, r.source, r.data), ("sensors", "logcat", {"a": 1}))
        self.assertIsNone(helper.parse_logcat(f"MOFIX_RESULT abc123 1/2 {a}\n", "abc123"))

    def test_package_version(self) -> None:
        st = helper.parse_package_version(
            "Packages:\n  Package [so.mofix.helper]\n    versionCode=3 minSdk=24\n"
            "    versionName=0.3.0\n")
        self.assertTrue(st.compatible)
        self.assertEqual((st.version_code, st.version_name), (3, "0.3.0"))
        self.assertFalse(helper.parse_package_version("Unable to find package").installed)


class EvaluateTests(unittest.TestCase):
    def test_touch(self) -> None:
        ok = guided.evaluate_touch(hr("touch", {"cols": 4, "rows": 6, "hit": list(range(24))}))
        self.assertEqual(ok.status, Status.PASS)
        bad = guided.evaluate_touch(hr("touch", {"cols": 4, "rows": 6, "hit": list(range(23))}))
        self.assertEqual(bad.status, Status.FAIL)
        self.assertEqual(bad.metrics["missed"], [23])
        self.assertIn("hoose-midig", bad.summary)
        # several dead cells in one area are grouped, not repeated
        top = guided.evaluate_touch(hr("touch", {"cols": 4, "rows": 6, "hit": list(range(4, 24)),
                                                 "ended": "volume"}))
        self.assertEqual(top.status, Status.FAIL)
        self.assertIn("sare-bidix, sare-dhexe ×2, sare-midig", top.summary)
        # time ran out with no volume-down: unfinished, not a proven dead zone
        late = guided.evaluate_touch(hr("touch", {"cols": 4, "rows": 6, "hit": list(range(9)),
                                                  "ended": "timeout"}))
        self.assertEqual(late.status, Status.WARN)
        # out-of-range / junk indexes from the device are ignored
        junk = guided.evaluate_touch(hr("touch", {"cols": 2, "rows": 1, "hit": [0, 1, 99, "x"]}))
        self.assertEqual(junk.status, Status.PASS)

    def test_aborted_is_skip(self) -> None:
        r = guided.evaluate_touch(hr("touch", {}, status="aborted"))
        self.assertEqual(r.status, Status.SKIP)

    def _sensors(self, **over) -> dict:
        d = {"accelerometer": {"present": True, "samples": 200, "magnitude_mean": 9.79},
             "gyroscope": {"present": True, "samples": 200, "max_abs": 3.1},
             "proximity": {"present": True, "near": True, "far": True, "max_range": 5}}
        d.update(over)
        return d

    def test_sensors(self) -> None:
        self.assertEqual(guided.evaluate_sensors(hr("sensors", self._sensors())).status,
                         Status.PASS)
        cases = {
            "gyro stuck": ({"gyroscope": {"present": True, "samples": 200, "max_abs": 0.01}},
                           Status.FAIL),
            "no gyro hw": ({"gyroscope": {"present": False}}, Status.PASS),
            "prox never near": ({"proximity": {"present": True, "near": False, "far": True}},
                                Status.FAIL),
            "accel off": ({"accelerometer": {"present": True, "samples": 200,
                                             "magnitude_mean": 4.2}}, Status.WARN),
            "accel silent": ({"accelerometer": {"present": True, "samples": 0}}, Status.FAIL),
        }
        for name, (over, want) in cases.items():
            with self.subTest(name):
                self.assertEqual(
                    guided.evaluate_sensors(hr("sensors", self._sensors(**over))).status, want)

    def test_camera(self) -> None:
        good = {"id": "0", "facing": "back", "opened": True, "captured": True,
                "focus_ms": 400, "mean_luma": 120}
        cases = {
            "ok": ([good], Status.PASS),
            "slow af": ([{**good, "focus_ms": 3500}], Status.WARN),
            "black": ([{**good, "mean_luma": 2}], Status.WARN),
            "no open": ([good, {"id": "1", "facing": "front", "opened": False,
                                "error": "CAMERA_ERROR"}], Status.FAIL),
            "none": ([], Status.FAIL),
        }
        for name, (cams, want) in cases.items():
            with self.subTest(name):
                self.assertEqual(guided.evaluate_camera(hr("camera", {"cameras": cams})).status,
                                 want)

    def test_audio_loop(self) -> None:
        def path(det, snr):
            return {"output": "speaker", "input": "mic_bottom", "tone_hz": 1000,
                    "detected_hz": det, "snr_db": snr, "peak_dbfs": -10}
        for (det, snr), want in {(1001, 30): Status.PASS, (995, 10): Status.WARN,
                                 (1000, 3): Status.FAIL, (0, 0): Status.FAIL,
                                 (1500, 30): Status.FAIL}.items():
            with self.subTest(det=det, snr=snr):
                r = guided.evaluate_audio_loop(hr("audio_loop", {"paths": [path(det, snr)]}))
                self.assertEqual(r.status, want)


class FakeAdb(Adb):
    """Simulates the phone side: the result file appears after `delay` polls."""

    def __init__(self, installed: bool = True, results: dict | None = None,
                 delay: int = 2, via_logcat: bool = False) -> None:
        self.installed = installed
        self.results = results or {}
        self.delay = delay
        self.via_logcat = via_logcat
        self.calls: list[tuple] = []
        self.sessions: dict[str, str] = {}      # session -> test
        self.cats = 0

    def _run(self, *args, serial=None, timeout=None):
        return CmdResult(list(args), 1, "", "not on a real phone")

    def shell(self, serial, *args, timeout=None):
        self.calls.append(args)
        ok = lambda out="": CmdResult(list(args), 0, out, "")
        if args[:2] == ("dumpsys", "package"):
            return ok("    versionCode=1 minSdk=24\n    versionName=0.1.0\n"
                      if self.installed else "")
        if args[:2] == ("am", "start"):
            a = list(args)
            self.sessions[a[a.index("mofix.session") + 1]] = a[a.index("mofix.test") + 1]
            return ok("Starting: Intent { cmp=so.mofix.helper/.RunTestActivity }\nStatus: ok")
        if args[0] == "cat":
            self.cats += 1
            session = args[1].rsplit("/", 1)[1][:-5]
            if self.via_logcat or self.cats < self.delay:
                return CmdResult(list(args), 1, "", "No such file or directory")
            return ok(result_json(self.sessions[session], self.results[self.sessions[session]],
                                  session=session))
        if args[0] == "logcat":
            lines = []
            for session, test in self.sessions.items():
                b64 = base64.b64encode(result_json(test, self.results[test],
                                                   session=session).encode()).decode()
                lines.append(f"MOFIX_RESULT {session} 1/1 {b64}")
            return ok("\n".join(lines) if self.via_logcat else "")
        return ok()


GOOD = {
    "touch": {"cols": 4, "rows": 6, "hit": list(range(24))},
    "sensors": {"accelerometer": {"present": True, "samples": 50, "magnitude_mean": 9.8},
                "gyroscope": {"present": True, "samples": 50, "max_abs": 2.0},
                "proximity": {"present": True, "near": True, "far": True}},
    "camera": {"cameras": [{"id": "0", "facing": "back", "opened": True,
                            "captured": True, "focus_ms": 300, "mean_luma": 100}]},
    "audio_loop": {"paths": [{"output": "speaker", "input": "mic", "tone_hz": 1000,
                              "detected_hz": 1000, "snr_db": 25}]},
}


class ClientTests(unittest.TestCase):
    def client(self, adb: FakeAdb) -> HelperClient:
        self.t = 0.0

        def sleep(s):
            self.t += s
        return HelperClient(adb, sleep=sleep, clock=lambda: self.t)

    def test_run_test_reads_file_and_cleans_up(self) -> None:
        adb = FakeAdb(results=GOOD, delay=3)
        r = self.client(adb).run_test(DEV, "touch", {"cols": 4, "rows": 6})
        self.assertEqual((r.test, r.source), ("touch", "file"))
        start = next(c for c in adb.calls if c[:2] == ("am", "start"))
        self.assertIn("--ei", start)
        self.assertTrue(any(c[:2] == ("rm", "-f") for c in adb.calls))

    def test_logcat_fallback(self) -> None:
        adb = FakeAdb(results=GOOD, via_logcat=True)
        r = self.client(adb).run_test(DEV, "camera")
        self.assertEqual(r.source, "logcat")
        self.assertTrue(any(c[:2] == ("rm", "-f") for c in adb.calls))

    def test_timeout(self) -> None:
        adb = FakeAdb(results=GOOD, delay=10_000)
        with self.assertRaises(HelperTimeout):
            self.client(adb).run_test(DEV, "touch", timeout=5)
        self.assertIn(("am", "force-stop", helper.PACKAGE), adb.calls)

    def test_unsafe_params_rejected(self) -> None:
        c = self.client(FakeAdb(results=GOOD))
        for bad in ({"x": "a b; rm -rf /"}, {"bad key": 1}, {"x": [1]}):
            with self.subTest(bad), self.assertRaises(HelperError):
                c.run_test(DEV, "touch", bad)
        with self.assertRaises(HelperError):
            c.run_test(DEV, "touch;reboot")


class GuidedRunnerTests(unittest.TestCase):
    class _FakeTime:
        """Replaces the helper module's clock only (not the global `time`)."""
        def __init__(self) -> None:
            self.now = 0.0

        def sleep(self, s: float) -> None:
            self.now += s

        def monotonic(self) -> float:
            return self.now

    def setUp(self) -> None:
        self._time = helper.time
        helper.time = self._FakeTime()

    def tearDown(self) -> None:
        helper.time = self._time

    def test_not_installed_is_single_skip(self) -> None:
        res = guided.run_guided(DEV, FakeAdb(installed=False))
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].status, Status.SKIP)
        self.assertIn("helper install", res[0].recommendation)

    def test_all_guided_tests(self) -> None:
        res = guided.run_guided(DEV, FakeAdb(results=GOOD, delay=1))
        self.assertEqual([r.check for r in res], list(guided.DEFAULT_ORDER))
        self.assertTrue(all(r.status == Status.PASS for r in res), [r.summary for r in res])

    def test_runner_guided_mode(self) -> None:
        adb = FakeAdb(results=GOOD, delay=1)
        calls = []
        res = runner.run_all(DEV, adb, guided=True, guided_tests=("touch",),
                             progress=lambda *a: calls.append(a))
        n = len(runner._SUITE) + 1
        self.assertEqual(len(calls), 2 * n)                   # start + end per check
        self.assertEqual(calls[0][:3], (1, n, "Batteriga"))
        self.assertIsNone(calls[0][3])
        self.assertEqual(calls[-1][:3], (n, n, "Taabashada"))
        self.assertEqual(calls[-1][3].check, "touch")
        checks = [r.check for r in res]
        self.assertEqual(checks[-1], "touch")
        self.assertIn("battery", checks)        # normal suite still runs first

    def test_wrong_mode(self) -> None:
        res = guided.run_guided(Device("X", Mode.FASTBOOT), FakeAdb(results=GOOD))
        self.assertEqual(res[0].status, Status.SKIP)


if __name__ == "__main__":
    unittest.main()
