"""Fingerprint sensor diagnostic — "why the fingerprint stopped working".

Read-only. Combines:
  * pm list features            -> does the phone have a fingerprint sensor at all
  * /dev nodes                  -> kernel driver loaded + sensor vendor (Goodix, Egis ...)
  * ps                          -> fingerprint HAL process running
  * dumpsys fingerprint         -> HAL deaths, enrolled count, and on Samsung the
                                   sensor info / daemon version the HAL read from the chip
  * logcat (main, system)       -> the HAL's own verdict at boot / on use:
        "FP Sensor is out of order"   chip did not answer -> HAL disabled it
        "common_prepare fail"         chip init retries failing (SPI / flex)
        "Finger DB is Corrupted"      stored prints unreadable -> Settings wipes them

Typical hardware fault (seen on a Galaxy A14, Goodix side-key sensor): the
driver loads and powers the chip, but it never answers on SPI; the HAL marks
it out of order and Settings deletes the user's fingerprints. A restart does
not help; the side-key / fingerprint flex or its connector is the fix.

Logcat only covers recent minutes/hours, and the decisive lines are written at
boot. Without them the result is a WARN asking for a restart + re-run.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..core.adb import Adb
from ..core.device import Device
from .result import DiagResult, Status

TITLE = "Fingerprint (faraha)"

# /dev node name -> sensor vendor
_VENDORS = (
    (re.compile(r"goodix"), "Goodix"),
    (re.compile(r"^(esfp|etsp|egis)"), "Egis"),
    (re.compile(r"^fpc"), "FPC"),
    (re.compile(r"^qbt"), "Qualcomm"),
    (re.compile(r"silead"), "Silead"),
    (re.compile(r"chipone"), "Chipone"),
    (re.compile(r"focal"), "FocalTech"),
    (re.compile(r"(fingerprint|_fp$|^fp_)"), ""),
)

LOG_PATTERN = ("FP Sensor is out of order|common_prepare fail|Finger DB is Corrupted"
               "|request_enumerate DB error|sensor_type complete")
STALE_LOG_HOURS = 2.0       # older boot -> boot-time lines have likely rotated out


@dataclass
class FingerprintState:
    has_feature: bool = False
    dev_node: str = ""
    vendor: str = ""
    hal_running: bool = False
    hal_deaths: int | None = None
    enrolled: int | None = None          # prints for user 0
    sensor_info: str | None = None       # Samsung: None = line absent
    daemon_version: str | None = None
    out_of_order: int = 0
    prepare_fails: int = 0
    db_corrupted: bool = False
    sensor_type_empty: bool = False
    uptime_h: float | None = None
    log_lines: list[str] = field(default_factory=list)

    @property
    def samsung_unidentified(self) -> bool:
        """Samsung HAL could not read the chip's identity."""
        return (self.sensor_info is not None
                and self.sensor_info.strip().lower() in ("", "none")
                and not (self.daemon_version or "").strip())


# --- parsers (pure, unit-tested with real device output) ---
def parse_features(text: str) -> bool:
    return "android.hardware.fingerprint" in text


def parse_dev_nodes(text: str) -> tuple[str, str]:
    """`ls /dev` -> (node, vendor). First matching node wins."""
    for name in text.split():
        low = name.lower()
        for pattern, vendor in _VENDORS:
            if pattern.search(low):
                return name, vendor
    return "", ""


def parse_hal(ps_text: str) -> bool:
    return any("biometrics.fingerprint" in line or "fingerprintd" in line
               for line in ps_text.splitlines())


def parse_dumpsys(text: str, state: FingerprintState) -> None:
    m = re.search(r"HAL deaths since last reboot:\s*(\d+)", text)
    if m:
        state.hal_deaths = int(m.group(1))
    # [ \t]* not \s*: an empty value must not swallow the next line
    m = re.search(r"^[ \t]*sensor info[ \t]*:[ \t]*(.*)$", text, re.MULTILINE)
    if m:
        state.sensor_info = m.group(1).strip()
    m = re.search(r"^[ \t]*daemon version[ \t]*:[ \t]*(.*)$", text, re.MULTILINE)
    if m:
        state.daemon_version = m.group(1).strip()
    # {"service": ..., "prints": [{"id": 0, "count": N, ...}, ...]}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{") and '"prints"' in line:
            try:
                prints = json.loads(line).get("prints", [])
            except ValueError:
                continue
            for p in prints:
                if isinstance(p, dict) and p.get("id") == 0:
                    state.enrolled = int(p.get("count", 0))
            break


def parse_logs(text: str, state: FingerprintState) -> None:
    for line in text.splitlines():
        if "FP Sensor is out of order" in line:
            state.out_of_order += 1
        elif "common_prepare fail" in line:
            state.prepare_fails += 1
        elif "Finger DB is Corrupted" in line or "request_enumerate DB error" in line:
            state.db_corrupted = True
        elif re.search(r"sensor_type complete\s*:\s*$", line):
            state.sensor_type_empty = True
        else:
            continue
        if len(state.log_lines) < 8:
            state.log_lines.append(line.strip()[-160:])


def parse_uptime_hours(text: str) -> float | None:
    try:
        return float(text.split()[0]) / 3600
    except (IndexError, ValueError):
        return None


# --- verdict ---
def evaluate(state: FingerprintState) -> DiagResult:
    metrics = {k: v for k, v in state.__dict__.items() if k != "log_lines"}
    metrics["log_evidence"] = state.log_lines
    who = f" · {state.vendor}" if state.vendor else ""

    if not state.has_feature:
        return DiagResult("fingerprint", TITLE, Status.SKIP,
                          "Qalabkan fingerprint sensor ma laha.", metrics=metrics)

    enrolled = (f" · {state.enrolled} far kaydsan" if state.enrolled
                else " · far lama kaydin" if state.enrolled == 0 else "")
    db_note = (" Faraha kaydsanaa lama akhrin karo (DB), sidaas darteed system-ku "
               "wuu tirtiray — taasi waa natiijo, ma aha sababta."
               if state.db_corrupted else "")

    hw_evidence = state.out_of_order > 0 or state.prepare_fails >= 3
    if hw_evidence or (not state.dev_node and not state.hal_running):
        if state.out_of_order:
            what = "HAL-ku wuxuu sensor-ka u calaamadeeyay 'out of order'"
        elif state.prepare_fails >= 3:
            what = f"chip-ka lama diyaarin karo ({state.prepare_fails} isku day oo fashilmay)"
        else:
            what = "driver-ka iyo HAL-ka sensor-ka midna ma jiro"
        return DiagResult(
            "fingerprint", TITLE, Status.FAIL,
            f"Sensor-ku ma jawaabo{who}{enrolled}",
            likely_cause=(f"{what}. Chip-ku korontada wuu helaa laakiin xiriirka (SPI) "
                          "kama jawaabo — flex-ka/connector-ka badhanka (ama sensor-ka) "
                          f"ayaa xun, ama biyo/dhicid.{db_note}"),
            recommendation=("Dib u bilow teleefanka oo ku celi baaritaanka. Haddii ay sii "
                            "jirto: fur teleefanka, dib u fadhiisi connector-ka flex-ka "
                            "fingerprint-ka; haddii kale beddel flex-ka/sensor-ka (model "
                            "sax ah). Kadib far cusub ku dar."),
            metrics=metrics)

    if state.hal_deaths:
        return DiagResult(
            "fingerprint", TITLE, Status.WARN,
            f"HAL-ku wuu dhintay {state.hal_deaths} jeer{who}{enrolled}",
            likely_cause="Adeegga fingerprint-ku wuu burburay tan iyo restart-kii u dambeeyay "
                         f"— software/firmware ama sensor aan degganayn.{db_note}",
            recommendation="Cusboonaysii software-ka; haddii ay sii socoto, baar flex-ka.",
            metrics=metrics)

    if state.samsung_unidentified or state.sensor_type_empty:
        stale = state.uptime_h is not None and state.uptime_h > STALE_LOG_HOURS
        return DiagResult(
            "fingerprint", TITLE, Status.WARN,
            f"Sensor-ka lama aqoonsan{who}{enrolled}",
            likely_cause=("HAL-ku ma akhrin karin magaca/version-ka chip-ka "
                          "(sensor info: None) — calaamad sensor aan jawaabin."
                          + (f" Teleefanku {state.uptime_h:.0f} saacadood ayuu shidnaa, "
                             "log-gii boot-ka waa la waayay." if stale else "") + db_note),
            recommendation="Dib u bilow teleefanka, kadib ku celi baaritaanka si loo xaqiijiyo "
                           "(log-ga boot-ka ayaa go'aanka bixiya).",
            metrics=metrics)

    if state.db_corrupted:
        return DiagResult(
            "fingerprint", TITLE, Status.WARN,
            f"Kaydka faraha waa xumaaday{who}{enrolled}",
            likely_cause="Faraha kaydsan lama akhrin karo; sensor-ku wuu jawaabayaa.",
            recommendation="Tirtir faraha oo dib u ku dar. Haddii ay soo noqoto, "
                           "cusboonaysii firmware-ka.",
            metrics=metrics)

    return DiagResult("fingerprint", TITLE, Status.PASS,
                      f"Sensor-ku wuu jawaabayaa{who}{enrolled}", metrics=metrics)


def collect(device: Device, adb: Adb) -> FingerprintState:
    s = device.serial
    st = FingerprintState()
    st.has_feature = parse_features(adb.shell(s, "pm", "list", "features").stdout)
    if not st.has_feature:
        return st
    st.dev_node, st.vendor = parse_dev_nodes(adb.shell(s, "ls", "/dev").stdout)
    st.hal_running = parse_hal(adb.shell(s, "ps", "-A", "-o", "NAME").stdout)
    parse_dumpsys(adb.dumpsys(s, "fingerprint"), st)
    # one remote command line: adb joins argv, the device shell runs the pipe
    logs = adb.shell(s, f"logcat -d -b main,system | grep -E '{LOG_PATTERN}'", timeout=90)
    parse_logs(logs.stdout, st)
    st.uptime_h = parse_uptime_hours(adb.shell(s, "cat", "/proc/uptime").stdout)
    return st


def run(device: Device, adb: Adb) -> DiagResult:
    return evaluate(collect(device, adb))
