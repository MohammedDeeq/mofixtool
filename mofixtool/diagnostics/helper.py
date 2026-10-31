"""Talking to the on-device helper app (so.mofix.helper) over adb.

Stock Android exposes no shell command for a touch grid, live sensor
readings, a camera capture or a speaker->mic loop, so a small helper app runs
those tests on the phone. This module is the PC side of that contract:

  launch   adb shell am start -W -n so.mofix.helper/.RunTestActivity
               --es mofix.test <test> --es mofix.session <id> [--ei/--es params]
  result   the app writes  /sdcard/Android/data/so.mofix.helper/files/results/<id>.json
           and also logs it, base64 in chunks, to logcat tag MofixHelper:
               MOFIX_RESULT <id> <n>/<total> <base64>
  read     we poll the file (adb shell cat); logcat is the fallback when the
           file cannot be read (some OEM builds block /sdcard/Android/data).

Result JSON (protocol 1):
  {"protocol": 1, "session": "<id>", "test": "touch",
   "status": "pass" | "fail" | "warn" | "skip" | "aborted",
   "started": <epoch s>, "finished": <epoch s>,
   "data": {...test specific...}, "errors": ["..."]}

Everything read back is device output, so it is size-limited and validated
here before any diagnostic looks at it.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..config import Config, CONFIG
from ..core.adb import Adb
from ..core.device import Device
from ..core.logbus import LogBus

PACKAGE = "so.mofix.helper"
ACTIVITY = f"{PACKAGE}/.RunTestActivity"
PROTOCOL = 1
MIN_VERSION_CODE = 1
RESULT_DIR = f"/sdcard/Android/data/{PACKAGE}/files/results"
LOG_TAG = "MofixHelper"
LOG_PREFIX = "MOFIX_RESULT"

STATUSES = ("pass", "fail", "warn", "skip", "aborted")
MAX_RESULT_BYTES = 256 * 1024
_SAFE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class HelperError(RuntimeError):
    pass


class HelperProtocolError(HelperError, ValueError):
    """The device sent something that is not a valid protocol-1 result."""


class HelperTimeout(HelperError):
    pass


@dataclass
class HelperStatus:
    installed: bool
    version_name: str = ""
    version_code: int = 0

    @property
    def compatible(self) -> bool:
        return self.installed and self.version_code >= MIN_VERSION_CODE


@dataclass
class HelperResult:
    session: str
    test: str
    status: str                    # one of STATUSES (the app's own verdict)
    started: float = 0.0
    finished: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    source: str = "file"           # "file" | "logcat"

    @property
    def duration(self) -> float:
        return max(0.0, self.finished - self.started)


# --- parsing (pure functions, no device needed) ---
def parse_result(text: str, session: str | None = None,
                 test: str | None = None, source: str = "file") -> HelperResult:
    if len(text.encode("utf-8", "replace")) > MAX_RESULT_BYTES:
        raise HelperProtocolError("Natiijada helper-ka aad bay u weyn tahay.")
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise HelperProtocolError(f"JSON khaldan: {exc}") from None
    if not isinstance(raw, dict):
        raise HelperProtocolError("Natiijadu waa inay ahaato JSON object.")
    if raw.get("protocol") != PROTOCOL:
        raise HelperProtocolError(f"Protocol aan la taageerin: {raw.get('protocol')!r}")
    if session is not None and raw.get("session") != session:
        raise HelperProtocolError("Session-ka natiijadu iskuma mid aha.")
    if test is not None and raw.get("test") != test:
        raise HelperProtocolError(f"Tijaabo kale ayaa la helay: {raw.get('test')!r}")
    status = raw.get("status")
    if status not in STATUSES:
        raise HelperProtocolError(f"Status aan la aqoon: {status!r}")
    data = raw.get("data", {})
    if not isinstance(data, dict):
        raise HelperProtocolError("'data' waa inuu ahaado object.")
    errors = raw.get("errors", [])
    if not isinstance(errors, list):
        errors = [str(errors)]
    return HelperResult(
        session=str(raw.get("session", "")), test=str(raw.get("test", "")),
        status=status, started=_num(raw.get("started")),
        finished=_num(raw.get("finished")), data=data,
        errors=[str(e)[:500] for e in errors[:20]], source=source)


def parse_logcat(text: str, session: str, test: str | None = None
                 ) -> Optional[HelperResult]:
    """Reassemble `MOFIX_RESULT <session> <n>/<total> <b64>` lines.
    Returns None until every chunk of this session has been seen."""
    parts: dict[int, str] = {}
    total = 0
    pat = re.compile(rf"{LOG_PREFIX} {re.escape(session)} (\d+)/(\d+) ([A-Za-z0-9+/=]+)")
    for line in text.splitlines():
        m = pat.search(line)
        if not m:
            continue
        idx, tot = int(m.group(1)), int(m.group(2))
        if not 1 <= idx <= tot <= 512:
            continue
        total = tot
        parts[idx] = m.group(3)
    if not total or len(parts) < total:
        return None
    try:
        payload = base64.b64decode("".join(parts[i] for i in range(1, total + 1)),
                                   validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, KeyError) as exc:
        raise HelperProtocolError(f"logcat chunk-yada waa khaldan yihiin: {exc}") from None
    return parse_result(payload, session, test, source="logcat")


def parse_package_version(dumpsys: str) -> HelperStatus:
    """`dumpsys package so.mofix.helper` -> installed / versionName / versionCode."""
    code = re.search(r"versionCode=(\d+)", dumpsys)
    name = re.search(r"versionName=(\S+)", dumpsys)
    if not code:
        return HelperStatus(False)
    return HelperStatus(True, name.group(1) if name else "", int(code.group(1)))


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# --- the client ---
class HelperClient:
    def __init__(self, adb: Adb, cfg: Config = CONFIG, log: LogBus | None = None,
                 sleep: Callable[[float], None] | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        self.adb = adb
        self.cfg = cfg
        self.log = log
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic

    def _log(self, level: str, msg: str, job_id: str | None) -> None:
        if self.log:
            self.log.emit(level, msg, job_id)

    def status(self, serial: str) -> HelperStatus:
        res = self.adb.shell(serial, "dumpsys", "package", PACKAGE)
        return parse_package_version(res.stdout if res.ok else "")

    def install(self, serial: str, apk_path: str) -> tuple[bool, str]:
        """adb install -r -g: replace + grant the runtime permissions (camera,
        mic) up front so no permission dialog interrupts a test."""
        res = self.adb.install(serial, apk_path, replace=True, grant=True)
        ok = res.ok and "Success" in res.text
        return ok, (res.stdout or res.stderr).strip()[-300:]

    def run_test(self, device: Device, test: str, params: dict[str, Any] | None = None,
                 timeout: float = 90, poll: float = 1.0,
                 job_id: str | None = None) -> HelperResult:
        """Launch one test on the phone and wait for its result."""
        if not _SAFE.match(test):
            raise HelperError(f"Magac tijaabo khaldan: {test!r}")
        serial = device.serial
        session = uuid.uuid4().hex[:12]
        result_file = f"{RESULT_DIR}/{session}.json"

        args = ["am", "start", "-W", "-n", ACTIVITY,
                "--es", "mofix.test", test, "--es", "mofix.session", session]
        for key, val in (params or {}).items():
            args += self._extra(key, val)
        res = self.adb.shell(serial, *args, timeout=30)
        if not res.ok or "Error" in res.text:
            raise HelperError(f"Helper-ka lama furi karo: {res.text.strip()[-200:]}")
        self._log("ADB", f"helper · {test} · session {session}", job_id)

        deadline = self._clock() + timeout
        polls = 0
        while self._clock() < deadline:
            self._sleep(poll)
            polls += 1
            out = self.adb.shell(serial, "cat", result_file)
            if out.ok and out.stdout.strip().startswith("{"):
                result = parse_result(out.stdout, session, test, "file")
                self.adb.shell(serial, "rm", "-f", result_file)
                return result
            if polls % 3 == 0:          # fallback channel
                lc = self.adb.shell(serial, "logcat", "-d", "-v", "raw",
                                    "-s", f"{LOG_TAG}:I")
                found = parse_logcat(lc.stdout, session, test) if lc.ok else None
                if found:
                    self.adb.shell(serial, "rm", "-f", result_file)
                    return found
        self.adb.shell(serial, "am", "force-stop", PACKAGE)
        raise HelperTimeout(f"Tijaabada '{test}' kama jawaabin {timeout:.0f}s gudahood.")

    @staticmethod
    def _extra(key: str, val: Any) -> list[str]:
        # adb shell re-joins argv into one remote command line, so only plain
        # tokens are passed; anything else is rejected instead of quoted.
        if not _SAFE.match(key):
            raise HelperError(f"Param khaldan: {key!r}")
        name = f"mofix.{key}"
        if isinstance(val, bool):
            return ["--ez", name, "true" if val else "false"]
        if isinstance(val, int):
            return ["--ei", name, str(val)]
        if isinstance(val, float):
            return ["--ef", name, repr(val)]
        if isinstance(val, str) and _SAFE.match(val):
            return ["--es", name, val]
        raise HelperError(f"Qiimaha param-ka '{key}' lama gudbin karo: {val!r}")
