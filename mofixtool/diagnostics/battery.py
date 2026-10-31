"""Battery health & charging diagnostic.

Reads `dumpsys battery` and, where exposed, the kernel power-supply nodes
under /sys/class/power_supply/. Reports charge level, voltage, temperature,
and an estimated health from design vs. full-charge capacity when available.
"""
from __future__ import annotations

import re

from ..core.adb import Adb
from ..core.device import Device
from .result import DiagResult, Status


def _int(text: str, key: str) -> int | None:
    m = re.search(rf"^\s*{re.escape(key)}:\s*(-?\d+)", text, re.MULTILINE)
    return int(m.group(1)) if m else None


def run(device: Device, adb: Adb) -> DiagResult:
    dump = adb.dumpsys(device.serial, "battery")
    if not dump:
        return DiagResult("battery", "Batteriga", Status.SKIP,
                          "Ma helin xogta batteriga (mode/permission).")

    level = _int(dump, "level")                 # percent
    voltage_mv = _int(dump, "voltage")          # millivolts
    temp_tenths = _int(dump, "temperature")     # tenths of a degree C
    health_code = _int(dump, "health")          # android BatteryManager code

    temp_c = temp_tenths / 10 if temp_tenths is not None else None
    voltage_v = voltage_mv / 1000 if voltage_mv is not None else None

    # Try kernel nodes for real capacity (microamp-hours). Not all devices expose.
    design = _read_sys_int(adb, device.serial, "charge_full_design")
    full = _read_sys_int(adb, device.serial, "charge_full")
    health_pct = None
    if design and full and design > 0:
        health_pct = round(full / design * 100)

    health_map = {1: "unknown", 2: "good", 3: "overheat", 4: "dead",
                  5: "over-voltage", 6: "failure", 7: "cold"}
    health_word = health_map.get(health_code or 1, "unknown")

    status = Status.PASS
    causes: list[str] = []
    recs: list[str] = []

    if health_pct is not None and health_pct < 80:
        status = Status.WARN if health_pct >= 70 else Status.FAIL
        causes.append(f"Awoodda batteriga waxay hoostimid {health_pct}% "
                      f"(design {design}, hadda {full}).")
        recs.append("La tali macmiilka beddelka batteriga.")
    if temp_c is not None and temp_c >= 40:
        status = Status.FAIL if temp_c >= 45 else max(status, Status.WARN, key=_rank)
        causes.append(f"Heerkulku waa sarreeyaa ({temp_c:.1f}°C).")
        recs.append("Hubi charger-ka iyo in app xun uu kululeeyo.")
    if health_word in ("dead", "failure", "over-voltage"):
        status = Status.FAIL
        causes.append(f"Nidaamku wuxuu sheegayaa xaalad: {health_word}.")
        recs.append("Beddel batteriga.")

    summary = (f"{level}% · {voltage_v:.2f}V" if voltage_v else f"{level}%")
    if health_pct is not None:
        summary += f" · caafimaad {health_pct}%"

    return DiagResult(
        "battery", "Batteriga", status, summary,
        likely_cause=" ".join(causes),
        recommendation=" ".join(recs),
        metrics={"level": level, "voltage_v": voltage_v, "temp_c": temp_c,
                 "health_pct": health_pct, "health": health_word,
                 "charge_full_design": design, "charge_full": full},
    )


def _rank(s: Status) -> int:
    return {Status.PASS: 0, Status.SKIP: 0, Status.WARN: 1, Status.FAIL: 2}[s]


def _read_sys_int(adb: Adb, serial: str, node: str) -> int | None:
    res = adb.shell(serial, "cat", f"/sys/class/power_supply/battery/{node}")
    if res.ok:
        txt = res.stdout.strip()
        if txt.lstrip("-").isdigit():
            return int(txt)
    return None
