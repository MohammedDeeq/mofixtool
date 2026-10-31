"""Display diagnostic — "why the screen restarts / crashes on its own".

A screen that blacks out and the phone reboots is usually one of:
  * SurfaceFlinger / GPU driver crash (software) -> seen in tombstones/logcat
  * kernel panic / watchdog reboot (last_kmsg / pstore)
  * overheating throttle -> ties in with the battery/thermal check
  * failing display panel / flex (hardware) -> correlates with physical tests
This diagnostic reads the crash evidence and classifies the most likely layer.
"""
from __future__ import annotations

import re

from ..core.adb import Adb
from ..core.device import Device
from .result import DiagResult, Status


def run(device: Device, adb: Adb) -> DiagResult:
    causes: list[str] = []
    recs: list[str] = []
    metrics: dict = {}
    status = Status.PASS

    logcat = adb.logcat_dump(device.serial, lines=3000)
    sf_crash = logcat.count("SurfaceFlinger") and (
        "FATAL" in logcat or "signal 11" in logcat)
    gpu_hang = bool(re.search(r"(GPU|adreno|mali).*(hang|fault|timeout)",
                              logcat, re.IGNORECASE))
    reboots = logcat.count("Boot completed") + logcat.count("ActivityManager: "
                                                            "System now ready")
    metrics["reboot_markers"] = reboots

    # Kernel-side crash evidence
    pstore = adb.shell(device.serial, "ls", "/sys/fs/pstore").stdout
    last_kmsg = "dmesg-ramoops" in pstore or "console-ramoops" in pstore
    metrics["kernel_crash_log_present"] = last_kmsg

    # tombstones (native crashes)
    tombs = adb.shell(device.serial, "ls", "/data/tombstones").stdout
    tomb_count = len([x for x in tombs.split() if x.startswith("tombstone")])
    metrics["tombstones"] = tomb_count

    if sf_crash or gpu_hang:
        status = Status.WARN
        causes.append("SurfaceFlinger/GPU driver crash ayaa muuqda logcat-ka — "
                      "waa software/driver.")
        recs.append("Nadiifi cache, cusboonaysii/firmware dib u shub; "
                    "haddii sii socoto, baar GPU/panel.")
    if last_kmsg:
        status = _worse(status, Status.WARN)
        causes.append("Kernel crash log (ramoops) wuu jiraa — reboot-yada "
                      "qaarkood waa kernel panic.")
        recs.append("Akhri /sys/fs/pstore si loo arko sababta saxda ah.")
    if status == Status.PASS:
        summary = "Ma jiraan calaamado software crash oo shaashad ah"
        if tomb_count:
            summary += f" · {tomb_count} tombstone (app crash guud)"
    else:
        summary = "Calaamado crash la helay — eeg sababaha"
        if tomb_count:
            causes.append(f"{tomb_count} tombstone (native crash) ayaa jira.")

    return DiagResult("display", "Shaashadda & crash-ka", status, summary,
                      likely_cause=" ".join(causes),
                      recommendation=" ".join(recs), metrics=metrics)


_ORDER = {Status.PASS: 0, Status.SKIP: 0, Status.WARN: 1, Status.FAIL: 2}


def _worse(a: Status, b: Status) -> Status:
    return a if _ORDER[a] >= _ORDER[b] else b
