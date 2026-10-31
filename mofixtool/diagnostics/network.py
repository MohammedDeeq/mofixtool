"""Network diagnostic: why Wi-Fi / mobile data / signal are not working.

Inspects Wi-Fi state and RSSI, mobile-data registration and signal, SIM
state, airplane mode, and runs a reachability ping. Each failing layer is
reported with a concrete likely cause so the technician knows where to look.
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

    # Airplane mode
    airplane = adb.shell(device.serial, "settings", "get", "global",
                         "airplane_mode_on").stdout.strip()
    metrics["airplane_mode"] = airplane
    if airplane == "1":
        causes.append("Airplane mode waa shid — dhammaan radios way xiran yihiin.")
        recs.append("Dami airplane mode.")
        status = Status.FAIL

    # --- Wi-Fi ---
    wifi = adb.dumpsys(device.serial, "wifi")
    wifi_enabled = "Wi-Fi is enabled" in wifi or "mWifiEnabled=true" in wifi
    rssi = _first_int(r"RSSI:\s*(-?\d+)", wifi) or _first_int(r"rssi=(-?\d+)", wifi)
    if rssi is not None and rssi <= _INVALID_RSSI:
        rssi = None        # WifiInfo.INVALID_RSSI: enabled but not connected
    metrics["wifi_enabled"] = wifi_enabled
    metrics["wifi_rssi"] = rssi
    metrics["wifi_connected"] = rssi is not None
    if not wifi_enabled:
        causes.append("Wi-Fi radio-gu waa damay ama wuu soo kici waayay "
                      "(laga yaabo driver/firmware ama hardware).")
        recs.append("Shid Wi-Fi; haddii aanu kicin, baar Wi-Fi chip/antenna.")
        status = _worse(status, Status.WARN)
    elif rssi is not None and rssi < -80:
        causes.append(f"Signal-ka Wi-Fi aad buu u liitaa ({rssi} dBm).")
        recs.append("Baar antenna-ga Wi-Fi/coax connector-ka.")
        status = _worse(status, Status.WARN)

    # --- Mobile data / telephony ---
    tele = adb.dumpsys(device.serial, "telephony.registry")
    sim_state = adb.prop(device.serial, "gsm.sim.state") or ""
    metrics["sim_state"] = sim_state
    data_reg = _first_int(r"mDataRegState=(\d+)", tele)
    signal_dbm = _first_int(r"rsrp[=:]?\s*(-?\d+)", tele) or \
        _first_int(r"mSignalStrength.*?(-?\d{2,3})", tele)
    metrics["data_reg_state"] = data_reg
    metrics["cell_signal_dbm"] = signal_dbm

    if "ABSENT" in sim_state.upper():
        causes.append("SIM lama helin (ABSENT) — tray/connector ama SIM xun.")
        recs.append("Dib u saar SIM-ka; nadiifi connector-ka SIM.")
        status = _worse(status, Status.WARN)
    elif data_reg is not None and data_reg not in (0,):  # 0 = in service
        causes.append("Mobile data kuma diiwaangashan shabakadda "
                      "(APN, SIM, ama antenna).")
        recs.append("Hubi APN settings iyo in SIM-ku firfircoon yahay.")
        status = _worse(status, Status.WARN)

    # --- Reachability ping (only meaningful if some link is up) ---
    ping = adb.shell(device.serial, "ping", "-c", "3", "-W", "2", "8.8.8.8",
                     timeout=20)
    loss = _first_int(r"(\d+)% packet loss", ping.text)
    metrics["ping_loss_pct"] = loss
    if loss is not None and loss == 100 and status == Status.PASS:
        causes.append("Link wuu jiraa laakiin internet ma gaaro (DNS/APN/gateway).")
        recs.append("Baar APN/DNS iyo xaalada shabakadda macmiilka.")
        status = _worse(status, Status.WARN)

    if status == Status.PASS:
        summary = "Wi-Fi, SIM iyo data way shaqeeyaan"
    else:
        summary = "Dhibaato shabakadeed la helay — eeg sababaha"

    return DiagResult("network", "Wi-Fi · Data · Network", status, summary,
                      likely_cause=" ".join(causes),
                      recommendation=" ".join(recs), metrics=metrics)


_INVALID_RSSI = -127


def _first_int(pattern: str, text: str) -> int | None:
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


_ORDER = {Status.PASS: 0, Status.SKIP: 0, Status.WARN: 1, Status.FAIL: 2}


def _worse(a: Status, b: Status) -> Status:
    return a if _ORDER[a] >= _ORDER[b] else b
