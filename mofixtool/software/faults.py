"""Software fault detection and a recommended fix path.

Classifies the common software failures a shop sees and maps each to the
least-destructive fix first (clear cache -> repair without wipe -> reflash
stock -> factory reset). The system aims to fix software faults without
losing the customer's data whenever possible.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from ..core.adb import Adb
from ..core.device import Device, Mode


class Fault(str, Enum):
    NONE = "none"
    BOOTLOOP = "bootloop"              # never reaches home screen
    STUCK_LOGO = "stuck_logo"          # hangs on boot logo
    APP_CRASHES = "app_crashes"        # system/app repeatedly crashing
    LAGGY = "laggy"                    # heavy slowdown
    CORRUPT_SYSTEM = "corrupt_system"  # system partition integrity issue


@dataclass
class FaultReport:
    fault: Fault
    confidence: str          # "low" | "medium" | "high"
    evidence: str
    fix_plan: list[str]      # ordered, least-destructive first


def detect(device: Device, adb: Adb) -> FaultReport:
    # A device stuck in bootloop usually can't be reached in NORMAL mode.
    if device.mode in (Mode.FASTBOOT, Mode.RECOVERY):
        return FaultReport(
            Fault.BOOTLOOP, "medium",
            f"Qalabku wuxuu ku jiraa {device.mode.value} — boot ma dhammaysto.",
            ["Recovery: wipe cache partition (xog ma luma).",
             "Haddii aanay xallin: shub firmware rasmi ah (stock).",
             "Ugu dambeyn, factory reset — kaliya consent + backup kadib."],
        )

    if device.mode != Mode.NORMAL:
        return FaultReport(Fault.NONE, "low",
                           "Lama baari karo mode-kan.", [])

    logcat = adb.logcat_dump(device.serial, lines=3000)
    crash_hits = len(re.findall(r"FATAL EXCEPTION|ANR in|signal 11|signal 6",
                                logcat))
    sys_server = "system_server" in logcat and "FATAL" in logcat

    if sys_server:
        return FaultReport(
            Fault.CORRUPT_SYSTEM, "high",
            "system_server ayaa dhacaya (FATAL) — nidaamka ayaa xumaaday.",
            ["Nadiifi cache (Recovery).",
             "Shub firmware rasmi ah isagoo xog la haynayo (dirty flash) "
             "haddii brand-ku ogolaado.",
             "Factory reset — consent + backup kadib."],
        )
    if crash_hits >= 20:
        return FaultReport(
            Fault.APP_CRASHES, "medium",
            f"{crash_hits} crash marker ayaa logcat-ka ku jira.",
            ["Ogaaw app-ka dhibka keenaya (logcat); nadiifi xogtiisa.",
             "Cusboonaysii app/OS.",
             "Haddii system-wide: dirty flash firmware rasmi ah."],
        )

    return FaultReport(Fault.NONE, "low",
                       "Ma jiraan calaamado software fault oo waaweyn.", [])
